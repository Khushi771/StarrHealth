import asyncio
from unittest.mock import AsyncMock, patch

import httpx

from app.db import claims
from app.schemas.claim import PageExtraction
from app.schemas.policy import Policy
from app.services.checkpoints import process
from app.services.deduplication import PageMap
from app.services.soap import CoreError
from app.worker import handle
from tests.database import DatabaseTest


class RecoveryTests(DatabaseTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await claims.enqueue(self.pool, "A", "P", True, "digest", [b"page"], [])
        self.policy = Policy(
            policy_number="P",
            plan="Basic",
            member_name="Test",
            age=30,
            gender="F",
            date_of_birth="1996-01-01",
            sum_insured=50000,
            first_policy_start_date="2020-01-01",
        )
        self.client = AsyncMock()
        self.client.lookup.return_value = self.policy
        self.extract = self.enterContext(patch("app.services.checkpoints.extract_unique"))
        self.enterContext(
            patch("app.services.checkpoints.worker_settings")
        ).return_value.model = "gemini-test"
        result = PageExtraction(
            pages=[dict(page_number=1, document_type="id")], lines=[]
        ).consolidate(1)
        self.extract.return_value = (result, {"tokens": 1}, PageMap([1], {}))

    async def run_attempt(self):
        await self.pool.execute("UPDATE claim_jobs SET available_at=now()")
        job = await claims.acquire(self.pool)
        await handle(self.pool, job, self.client, None, "fake")
        return await claims.get_status(self.pool, "A")

    async def test_soap_failure_reuses_extraction(self):
        self.client.lookup.side_effect = [CoreError("UNAVAILABLE"), self.policy]
        first = await self.run_attempt()
        self.assertEqual(first["saved_steps"], ["extraction"])
        self.assertEqual(first["status"], "queued")
        ready = await self.run_attempt()
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["saved_steps"], [])
        self.assertEqual(ready["result"]["usage"], {"tokens": 1})
        self.extract.assert_awaited_once()

    async def test_extraction_failure_reuses_policy(self):
        self.extract.side_effect = [httpx.ReadTimeout("test"), self.extract.return_value]
        self.assertEqual((await self.run_attempt())["saved_steps"], ["policy"])
        self.assertEqual((await self.run_attempt())["status"], "ready")
        self.client.lookup.assert_awaited_once()

    async def test_lease_recovery(self):
        old = await claims.acquire(self.pool)

        await process(self.pool, old, self.client, None, "fake")
        await self.pool.execute("UPDATE claim_jobs SET available_at=now()")
        new = await claims.acquire(self.pool)
        self.assertFalse(await claims.save_step(self.pool, old, "policy", {}))
        await handle(self.pool, new, self.client, None, None)
        self.assertEqual((await claims.get_status(self.pool, "A"))["status"], "ready")
        self.client.lookup.assert_awaited_once()
        self.extract.assert_awaited_once()

    async def test_manual_recovery_after_limit(self):
        self.client.lookup.side_effect = CoreError("UNAVAILABLE")
        for status in ("queued", "queued", "failed"):
            self.assertEqual((await self.run_attempt())["status"], status)
        self.assertEqual(await claims.retry_failed(self.pool, "A"), "A")
        self.assertIsNone(await claims.retry_failed(self.pool, "A"))
        self.client.lookup.side_effect = None
        ready = await self.run_attempt()
        self.assertEqual(ready["attempts"], 4)
        self.assertEqual(ready["status"], "ready")
        self.extract.assert_awaited_once()

    async def test_changed_version_invalidates_extraction(self):
        self.client.lookup.side_effect = [CoreError("POLICY_NOT_FOUND"), self.policy]
        self.assertEqual((await self.run_attempt())["status"], "failed")
        await claims.retry_failed(self.pool, "A")
        with patch("app.services.checkpoints.EXTRACTION_VERSION", "new"):
            self.assertEqual((await self.run_attempt())["status"], "ready")
        self.assertEqual(self.extract.await_count, 2)

    async def test_worker_timeout_preserves_policy(self):
        async def stall(*args):
            await asyncio.Event().wait()

        self.extract.side_effect = stall
        with patch("app.worker.PROCESS_TIMEOUT_SECONDS", 0.5):
            first = await self.run_attempt()
        self.assertEqual(first["error"], "timeout")
        self.assertEqual(first["saved_steps"], ["policy"])
        self.extract.side_effect = None
        self.assertEqual((await self.run_attempt())["status"], "ready")
        self.client.lookup.assert_awaited_once()
