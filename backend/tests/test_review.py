import asyncio
import json

import asyncpg
import httpx
from fastapi import FastAPI

from app.api import audit, network, queue, review
from app.db import claims
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate
from tests.database import DatabaseTest
from tests.test_fraud import png
from tests.test_m7 import packet


class ReviewTests(DatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        app = FastAPI()
        app.state.pool = self.pool
        for router in (review.router, audit.router, queue.router, network.router):
            app.include_router(router)
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://local/api/claims/"
        )
        self.addAsyncCleanup(self.http.aclose)
        await claims.enqueue(self.pool, "A", "P", True, "digest", [png(), png()], [])
        job = await claims.acquire(self.pool)
        claim, policy = packet(plan="SENIOR")
        checks = reconcile(claim, policy)
        self.result = dict(
            extraction=claim.model_dump(mode="json"),
            policy=policy.model_dump(mode="json"),
            adjudication=adjudicate(claim, policy, checks, network=True),
            **checks,
        )
        await claims.complete(self.pool, job, self.result)

    async def send(self, action, revision=0, officer="one", **kwargs):
        return await self.http.post(
            "A/review",
            headers={"X-Officer-ID": officer},
            json=dict(revision=revision, action=action, **kwargs),
        )

    async def test_acceptance_race(self):
        responses = await asyncio.gather(self.send("approve"), self.send("approve", officer="two"))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        data = (await self.http.get("A/details")).json()
        self.assertEqual(data["revision"], 1)
        self.assertEqual(data["review_status"], "approved")
        self.assertEqual(data["final_decision"], "partial")
        self.assertEqual(data["final_payable_amount"], 40000)
        self.assertEqual((await self.send("approve", revision=1)).status_code, 409)
        self.assertEqual(
            (await self.http.get("A/audit")).json()["events"][-1]["event_type"], "approve"
        )

    async def test_override_and_audit(self):
        for decision, amount in [
            ("partial", 50000),
            ("approve", 40000),
            ("reject", 1),
            ("partial", -1),
            ("partial", "10.011"),
        ]:
            response = await self.send(
                "override", decision=decision, payable_amount=amount, reason="checked"
            )
            self.assertEqual(response.status_code, 422)
        for reason in ("", "  "):
            self.assertEqual(
                (
                    await self.send("override", decision="reject", payable_amount=0, reason=reason)
                ).status_code,
                422,
            )
        response = await self.send(
            "override", decision="partial", payable_amount=36000, reason="Reviewed adjustment"
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = (await self.http.get("A/details")).json()
        self.assertEqual(data["payable_amount"], 40000)
        self.assertEqual(data["final_payable_amount"], 36000)
        event = (await self.http.get("A/audit")).json()["events"][-1]
        self.assertEqual(event["actor_id"], "one")
        self.assertEqual(event["before_state"]["payable_amount"], "40000.00")
        self.assertEqual(event["after_state"]["final_amount"], "36000.00")
        self.assertEqual(event["reason"], "Reviewed adjustment")
        self.assertEqual((await self.http.get("metrics/summary")).json()["override_rate"], 1)

    async def test_correction_and_replay(self):
        edits = [
            dict(target="page", index=1, field="total_billed", value="45000.00"),
            dict(target="line", index=1, field="amount", value="45000.00"),
        ]
        response = await self.send("correct", reason="Checked source", changes=edits)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["adjudication"]["payable_amount"], "36000.00")
        for version, amount in [(0, "40000.00"), (1, "36000.00")]:
            snapshot = (await self.http.get(f"A/revisions/{version}")).json()
            self.assertEqual(snapshot["result"]["adjudication"]["payable_amount"], amount)
        self.assertEqual((await self.send("approve")).status_code, 409)
        self.assertEqual((await self.send("approve", revision=1)).status_code, 200)
        with self.assertRaises(asyncpg.InsufficientPrivilegeError):
            await self.pool.execute("DELETE FROM claim_revisions")

    async def test_request_and_conflict(self):
        self.assertEqual(
            (await self.send("request_evidence", reason="Need invoice")).status_code, 200
        )
        self.assertEqual((await self.send("approve", revision=1)).status_code, 409)
        edits = [dict(target="page", index=1, field="total_billed", value=70000)]
        response = await self.send("correct", revision=1, reason="Checked total", changes=edits)
        self.assertEqual(response.json()["adjudication"]["decision"], "query")
        self.assertEqual((await self.send("approve", revision=2)).status_code, 409)
        self.assertEqual(
            (
                await self.send(
                    "override",
                    revision=2,
                    decision="reject",
                    payable_amount=0,
                    reason="Confirmed inconsistency",
                )
            ).status_code,
            200,
        )

    async def test_invalid_edit_and_identity(self):
        self.assertEqual(
            (await self.http.post("A/review", json=dict(action="approve", revision=0))).status_code,
            422,
        )
        for field, value in [
            ("page_number", 2),
            ("total_billed", -1),
            ("discharge_date", "invalid"),
        ]:
            edits = [dict(target="page", index=1, field=field, value=value)]
            self.assertEqual(
                (await self.send("correct", changes=edits, reason="test")).status_code, 422
            )
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM claim_revisions"), 0)
        await self.http.patch("A/owner", json={"owner": "two", "expected_owner": None})
        self.assertEqual((await self.send("approve")).status_code, 409)

    async def test_legacy_claim(self):
        del self.result["adjudication"]
        await self.pool.execute("UPDATE claim_jobs SET result=$1", json.dumps(self.result))
        self.assertEqual((await self.send("approve")).status_code, 409)
        response = await self.send("recalculate", reason="Prepare legacy claim")
        self.assertEqual(response.json()["adjudication"]["payable_amount"], "40000.00")

    async def test_resolve_and_eligibility(self):
        self.assertEqual(
            (await self.send("resolve_evidence", reason="No request")).status_code, 409
        )
        await self.send("request_evidence", reason="Verify discharge summary")
        self.assertEqual(
            (await self.send("recalculate", revision=1, reason="Run again")).status_code, 409
        )
        resolved = await self.send("resolve_evidence", revision=1, reason="Checked signed copy")
        self.assertEqual(resolved.status_code, 200)
        change = dict(
            target="eligibility", index=2, field="stay_hours", value="26", quote="Duration 26 hours"
        )
        response = await self.send("correct", revision=2, changes=[change], reason="Checked stay")
        self.assertEqual(response.json()["adjudication"]["decision"], "query")

    async def test_revision_and_audit_rollback(self):
        await self.pool.execute("""ALTER TABLE claim_events ADD CONSTRAINT reject_review
                                  CHECK(event_type!='override')""")
        with self.assertRaises(asyncpg.CheckViolationError):
            await self.send("override", decision="reject", payable_amount=0, reason="Test failure")
        self.assertEqual(await self.pool.fetchval("SELECT revision FROM claim_jobs"), 0)
        self.assertEqual(await self.pool.fetchval("SELECT count(*) FROM claim_revisions"), 0)
