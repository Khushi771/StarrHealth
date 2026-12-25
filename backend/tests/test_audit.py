import asyncio
import json

import asyncpg
import httpx
from fastapi import FastAPI

from app.api import audit, queue
from app.api import claims as intake
from app.db import claims
from tests.database import DatabaseTest


class AuditTests(DatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        api = FastAPI()
        api.state.pool = self.pool
        for router in (audit.router, intake.router, queue.router):
            api.include_router(router)
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api), base_url="http://test"
        )
        self.addAsyncCleanup(self.http.aclose)
        self.url = "/api/claims/A/audit"
        self.args = (
            "A",
            "private-policy",
            False,
            "digest",
            [b"private-image"],
            [{"file": "private.pdf"}],
        )
        await claims.enqueue(self.pool, *self.args)

    async def events(self):
        return (await self.http.get(self.url)).json()["events"]

    async def test_lifecycle_and_pagination(self):
        await claims.initialize(self.pool)
        await claims.enqueue(self.pool, *self.args)
        job = await claims.acquire(self.pool)
        await claims.save_step(
            self.pool,
            job,
            "extraction",
            dict(model="test", extraction_version="v5", patient_name="private"),
        )
        await claims.finish(self.pool, job, "queued", error="timeout")
        await self.pool.execute("UPDATE claim_jobs SET available_at=now()")
        retry = await claims.acquire(self.pool)
        result = dict(
            extraction={"patient_name": "private"},
            policy={"token": "private"},
            fraud_flags=["total_mismatch"],
            adjudication=dict(decision="query", payable_amount="100.00", version="v1"),
            policy_evidence=dict(status="complete", version="clauses-v1"),
        )
        await claims.finish(self.pool, retry, "ready", result)
        events = await self.events()
        self.assertEqual(
            [e["event_type"] for e in events],
            [
                "claim_queued",
                "processing_started",
                "checkpoint_saved",
                "retry_scheduled",
                "processing_started",
                "evidence_checked",
                "recommendation_ready",
            ],
        )
        self.assertEqual(events[4]["after_state"]["available_steps"], ["extraction"])
        self.assertEqual(events[-1]["attempt"], 2)
        self.assertEqual(events[-1]["after_state"]["payable_amount"], "100.00")
        self.assertEqual(events[-2]["after_state"]["fraud_flags"], ["total_mismatch"])
        self.assertEqual(len(events[-1]["after_state"]["result_sha256"]), 64)
        self.assertNotIn("private", json.dumps(events))
        first = await self.http.get(self.url + "?limit=3")
        self.assertEqual(first.headers["cache-control"], "no-store")
        page = first.json()
        next_page = (await self.http.get(self.url, params={"after": page["next_after"]})).json()
        self.assertEqual(page["correlation_id"], next_page["correlation_id"])
        self.assertEqual(page["events"] + next_page["events"], events)
        self.assertIsNone(next_page["next_after"])
        self.assertEqual((await self.http.get("/api/claims/B/audit")).status_code, 404)
        self.assertEqual((await self.http.get(self.url + "?limit=101")).status_code, 422)

    async def test_rollback_and_expired_attempt(self):
        async with self.pool.acquire() as conn:
            with self.assertRaises(RuntimeError):
                async with conn.transaction():
                    await claims.acquire(conn)
                    raise RuntimeError("abort")
        self.assertEqual(len(await self.events()), 1)
        stale = await claims.acquire(self.pool)
        await self.pool.execute("UPDATE claim_jobs SET available_at=now()")
        await claims.acquire(self.pool)
        await claims.save_step(self.pool, stale, "policy", {})
        await claims.finish(self.pool, stale, "failed", error="timeout")
        events = await self.events()
        self.assertEqual(len(events), 3)
        self.assertEqual(events[-1]["reason"], "Expired lease reclaimed")

    async def test_officer_identity_scope(self):
        job = await claims.acquire(self.pool)
        await claims.finish(self.pool, job, "failed", error="timeout")
        response = await self.http.post(
            "/api/claims/A/retry",
            headers={"X-Officer-ID": "agent-2", "X-Action-Reason": "Service restored"},
        )
        self.assertEqual(response.status_code, 202)
        await self.http.patch(
            "/api/claims/A/owner", json={"owner": "agent-3", "expected_owner": None}
        )
        retry, assigned = (await self.events())[-2:]
        self.assertEqual(retry["actor_id"], "agent-2")
        self.assertEqual(retry["reason"], "Service restored")
        self.assertIsNone(assigned["actor_id"])
        self.assertEqual(assigned["before_state"], {"owner": None})
        self.assertEqual(assigned["after_state"], {"owner": "agent-3"})

    async def test_concurrent_assignments(self):
        await asyncio.gather(
            *(
                self.http.patch(
                    "/api/claims/A/owner", json={"owner": owner, "expected_owner": None}
                )
                for owner in ("one", "two")
            )
        )
        self.assertEqual(
            [e["event_type"] for e in await self.events()], ["claim_queued", "owner_changed"]
        )

    async def test_immutable(self):
        for sql in (
            "UPDATE claim_events SET reason='changed'",
            "DELETE FROM claim_events",
            "TRUNCATE claim_events",
            "INSERT INTO claim_events DEFAULT VALUES",
        ):
            with self.assertRaises(asyncpg.InsufficientPrivilegeError):
                await self.pool.execute(sql)
        self.assertEqual(len(await self.events()), 1)
