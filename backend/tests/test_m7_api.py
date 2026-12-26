from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

from app.api import evaluation, network
from app.db import claims
from app.services.deduplication import PageMap
from app.worker import handle
from tests.database import DatabaseTest
from tests.test_fraud import png
from tests.test_m7 import packet


class IntegrationTests(DatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        api = FastAPI()
        api.include_router(evaluation.router)
        api.include_router(network.router)
        api.state.pool = self.pool
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api), base_url="http://local"
        )
        self.addAsyncCleanup(self.http.aclose)
        self.claim, self.policy = packet(plan="SENIOR")
        self.client = AsyncMock()
        self.client.lookup.return_value = self.policy
        self.enterContext(
            patch("app.services.checkpoints.worker_settings")
        ).return_value.model = "gemini-test"
        self.extract = self.enterContext(patch("app.services.checkpoints.extract_unique"))
        self.extract.return_value = (self.claim, {}, PageMap([1, 2], {}))

    async def run_job(self):
        job = await claims.acquire(self.pool)
        await handle(self.pool, job, self.client, None, "fake")

    async def test_exact_hook(self):
        body = dict(
            claim_id="A",
            policy_number="P",
            network=False,
            files=["https://example.org/1", "https://example.org/2"],
        )
        with patch("app.api.evaluation.download", return_value=("scan.png", png())):
            response = await self.http.post("/api/eval/claims", json=body)
        self.assertEqual(response.json(), {"status_url": "/api/eval/claims/A"})
        url = response.json()["status_url"]
        self.assertEqual((await self.http.get(url)).json()["status"], "queued")
        await self.run_job()
        result = (await self.http.get(url)).json()["result"]
        self.assertEqual(
            set(result), {"claim_type", "decision", "payable_amount", "fields", "fraud_flags"}
        )
        self.assertEqual(
            set(result["fields"]),
            {"patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed"},
        )
        self.assertEqual((result["claim_type"], result["payable_amount"]), ("daycare", 35000))
        self.assertEqual(
            (await self.http.patch("/api/claims/A/network", json={"network": True})).status_code,
            409,
        )

    async def test_legacy_preview_is_read_only(self):
        job = dict(
            status="ready",
            network=False,
            pages=[{}, {}],
            result=dict(
                extraction=self.claim.model_dump(mode="json"),
                policy=self.policy.model_dump(mode="json"),
                fraud_flags=["duplicate_bill"],
            ),
        )
        with patch("app.api.evaluation.get_status", return_value=job):
            response = await self.http.get("/api/eval/claims/legacy")
        result = response.json()["result"]
        self.assertEqual(result["payable_amount"], 35000)
        self.assertEqual(result["decision"], "query")
        self.assertEqual(result["fraud_flags"], ["duplicate_bill"])
        self.assertNotIn("adjudication", job["result"])
        job["result"].update(review={"action": "request_evidence"}, fraud_flags=[])
        with patch("app.api.evaluation.get_status", return_value=job):
            pending = await self.http.get("/api/eval/claims/legacy")
        self.assertEqual(pending.json()["result"]["decision"], "query")
        self.assertNotIn("adjudication", job["result"])
        self.client.lookup.assert_not_called()
        self.extract.assert_not_called()

    async def test_sequential_duplicate_and_retries(self):
        body = dict(
            claim_id="A",
            policy_number="P",
            network=True,
            files=["https://example.org/1", "https://example.org/2"],
        )
        endpoint = "/api/eval/claims"
        with patch("app.api.evaluation.download", return_value=("scan.png", png())):
            for key, flags, decision in (("A", [], "partial"), ("B", ["duplicate_bill"], "query")):
                body["claim_id"] = key
                url = (await self.http.post(endpoint, json=body)).json()["status_url"]
                await self.run_job()
                result = (await self.http.get(url)).json()["result"]
                self.assertEqual(result["fraud_flags"], flags)
                self.assertEqual(result["decision"], decision)
                self.assertEqual(result["payable_amount"], 40000)
                self.assertEqual((await self.http.post(endpoint, json=body)).status_code, 202)
                self.assertIsNone(await claims.acquire(self.pool))
                changed = dict(body, network=False)
                self.assertEqual((await self.http.post(endpoint, json=changed)).status_code, 409)
        self.assertEqual(self.extract.await_count, 2)

    async def test_officer_reprice(self):
        await claims.enqueue(self.pool, "A", "P", None, "hash", [png(), png()], [])
        await self.run_job()
        prior = (await claims.get_status(self.pool, "A"))["result"]["adjudication"]
        self.assertEqual(prior["claim_type"], "daycare")
        self.assertIsNone(prior["network"])
        response = await self.http.patch("/api/claims/A/network", json={"network": False})
        self.assertEqual(response.json()["payable_amount"], "35000.00")
        job = await claims.get_status(self.pool, "A")
        self.assertEqual(job["result"]["previous_adjudication"]["decision"], "query")
        self.assertIs(job["network"], False)
        event = await self.pool.fetchrow("""
            SELECT before_state->>'payable_amount' AS previous,after_state->>'payable_amount' AS revised,
                   after_state #>> '{deductions,copay}' AS copay
            FROM claim_events WHERE claim_id='A' AND event_type='network_confirmed'
        """)
        self.assertEqual(event["copay"], "15000.00")
        self.assertEqual((event["previous"], event["revised"]), ("40000.00", "35000.00"))
        self.extract.assert_awaited_once()
        self.client.lookup.assert_awaited_once()

    async def test_private_download_rejected(self):
        response = await self.http.post(
            "/api/eval/claims",
            json=dict(
                claim_id="A", policy_number="P", network=False, files=["http://127.0.0.1/secrets"]
            ),
        )
        self.assertEqual(response.status_code, 422)

    async def test_old_checkpoint_recovery(self):
        from datetime import date

        for key, day, expected in (
            ("old", date(2026, 12, 31), "inpatient"),
            ("new", date(2027, 1, 1), "daycare"),
        ):
            packet_data, policy = packet(plan="SENIOR", admission=day)
            await claims.enqueue(self.pool, key, "P", False, key, [png(), png()], [])
            old = await claims.acquire(self.pool)
            await claims.save_step(self.pool, old, "policy", policy.model_dump(mode="json"))
            data = packet_data.model_dump(mode="json")
            for page in data["pages"]:
                page.pop("stay_label")
            await claims.save_step(
                self.pool,
                old,
                "extraction",
                dict(
                    model="gemini-test",
                    extraction_version="pages-v3",
                    extraction=data,
                    usage={},
                    deduplication={},
                ),
            )
            await self.pool.execute(
                "UPDATE claim_jobs SET available_at=now() WHERE claim_id=$1", key
            )
            await self.run_job()
            job = await claims.get_status(self.pool, key)
            self.assertEqual(job["result"]["adjudication"]["claim_type"], expected)
            self.assertEqual(job["attempts"], 2)
            if key == "old":
                self.extract.assert_not_awaited()
        self.extract.assert_awaited_once()
        self.client.lookup.assert_not_awaited()
