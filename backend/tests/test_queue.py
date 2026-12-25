import asyncio

import httpx
from fastapi import FastAPI

from app.api import claims as intake
from app.api import queue
from app.db import claims
from tests.database import DatabaseTest
from tests.test_fraud import png


class QueueTests(DatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        app = FastAPI()
        app.state.pool = self.pool
        app.include_router(intake.router)
        app.include_router(queue.router)
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/claims/"
        )
        self.addAsyncCleanup(self.http.aclose)
        for key in ("A_1", "AB1", "C", "D"):
            await claims.enqueue(
                self.pool,
                key,
                "POL-" + key,
                None,
                key,
                [png(), png()],
                [dict(file="scan.pdf", file_index=1, page=i) for i in (1, 2)],
            )
            if key == "D":
                break
            job = await claims.acquire(self.pool)
            if key == "C":
                await claims.finish(self.pool, job, "failed", error="timeout")
                continue
            result = dict(
                extraction=dict(
                    patient_name="Jane" if key == "A_1" else "Ali",
                    total_billed="900.00" if key == "A_1" else "10000.00",
                ),
                reconciliation=dict(fields=dict(hospital_name=dict(value="City Clinic"))),
                adjudication=dict(
                    decision="query" if key == "A_1" else "partial",
                    network=key != "A_1",
                    claim_type="daycare",
                ),
                fraud_flags=["total_mismatch"] if key == "A_1" else [],
            )
            await claims.finish(self.pool, job, "ready", result)

    async def test_search_and_filters(self):
        for query in (
            "q=jANE",
            "q=A_1",
            "q=pol-a_1",
            "fraud_flag=total_mismatch",
            "flagged=true",
            "network=false",
            "review_status=needs_review",
            "decision=query&claim_type=daycare",
        ):
            response = await self.http.get("?" + query)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual([r["claim_id"] for r in response.json()["items"]], ["A_1"])
        self.assertEqual((await self.http.get("?q=city")).json()["total"], 2)
        self.assertEqual((await self.http.get("?q=%25")).json()["total"], 0)

    async def test_paging_and_sort(self):
        for page, key in [(1, "AB1"), (2, "A_1")]:
            data = (
                await self.http.get(f"?page_size=1&page={page}&sort=total_billed&status=ready")
            ).json()
            self.assertEqual(data["total"], 2)
            self.assertEqual(data["items"][0]["claim_id"], key)
            self.assertNotIn("result", data["items"][0])
        empty = (await self.http.get("?page=10")).json()
        self.assertEqual((empty["total"], empty["items"]), (4, []))
        for query in ("page_size=101", "page=0", "sort=invalid", "order=invalid", "status=wrong"):
            self.assertEqual((await self.http.get("?" + query)).status_code, 422)

    async def test_detail_and_image(self):
        data = (await self.http.get("A_1/details")).json()
        self.assertEqual(data["pages"][1]["page"], 2)
        self.assertEqual(data["result"]["extraction"]["patient_name"], "Jane")
        response = await self.http.get("http://test" + data["pages"][1]["url"])
        self.assertEqual(response.content, png())
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual((await self.http.get("A_1/pages/0")).status_code, 422)
        self.assertEqual((await self.http.get("A_1/pages/3")).status_code, 404)
        self.assertEqual((await self.http.get("missing/details")).status_code, 404)
        self.assertEqual((await self.http.get("metrics")).status_code, 404)

    async def test_metrics_ignore_historical_jobs(self):
        await self.pool.execute("""UPDATE claim_jobs SET
            created_at=now()-interval '20 seconds', started_at=now()-interval '15 seconds',
            finished_at=now()-interval '2 seconds' WHERE claim_id='AB1'""")
        await self.pool.execute(
            "UPDATE claim_jobs SET started_at=NULL,finished_at=NULL WHERE claim_id='A_1'"
        )
        data = (await self.http.get("metrics/summary")).json()
        self.assertEqual(
            (data["ready"], data["queued"], data["failed"], data["timed_ready"]), (2, 1, 1, 1)
        )
        self.assertEqual(
            (
                data["mean_queue_seconds"],
                data["mean_processing_seconds"],
                data["p95_turnaround_seconds"],
            ),
            (5, 13, 18),
        )
        data = (await self.http.get("metrics/summary?flagged=true")).json()
        self.assertEqual(data["total"], 1)
        self.assertIsNone(data["mean_turnaround_seconds"])

    async def test_atomic_assignment(self):
        responses = await asyncio.gather(
            *(
                self.http.patch("A_1/owner", json={"owner": name, "expected_owner": None})
                for name in ("one", "two")
            )
        )
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        winner = next(r.json()["owner"] for r in responses if r.status_code == 200)
        self.assertEqual((await self.http.get("?owner=" + winner)).json()["total"], 1)
        response = await self.http.patch(
            "A_1/owner", json={"owner": None, "expected_owner": winner}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await self.http.get("?unassigned=true")).json()["total"], 4)

    async def test_retry_preserves_start_and_replaces_failure_time(self):
        first = (await self.http.get("C/details")).json()
        self.assertIsNotNone(first["started_at"])
        self.assertIsNotNone(first["finished_at"])
        await claims.retry_failed(self.pool, "C")
        retry = (await self.http.get("C/details")).json()
        self.assertIsNone(retry["finished_at"])
        job = await claims.acquire(self.pool)
        self.assertEqual(job["claim_id"], "C")
        await claims.finish(self.pool, job, "ready", result={})
        ready = (await self.http.get("C/details")).json()
        self.assertEqual(ready["started_at"], first["started_at"])
        self.assertGreater(ready["finished_at"], first["finished_at"])
        self.assertGreaterEqual(ready["turnaround_seconds"], ready["processing_seconds"])
