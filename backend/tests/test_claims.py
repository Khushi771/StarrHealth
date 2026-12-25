import unittest
from datetime import date
from unittest.mock import AsyncMock

import pymupdf

from app.schemas.claim import Extraction
from app.schemas.policy import Policy
from app.services.documents import prepare
from app.services.reconciliation import reconcile
from app.worker import handle


class ClaimTests(unittest.IsolatedAsyncioTestCase):
    def test_pdf_mapping(self):
        with pymupdf.open() as doc:
            doc.new_page()
            doc.new_page()
            pages, sources = prepare([("test.pdf", doc.tobytes())])
        self.assertEqual(len(pages), 2)
        self.assertEqual(sources[1]["page"], 2)

    def test_invalid_document(self):
        with self.assertRaises(ValueError):
            prepare([("not.pdf", b"invalid")])

    def test_conflicts_and_invalid_source(self):
        result = Extraction(
            patient_name=None,
            diagnosis=None,
            admission_date="2026-10-16",
            discharge_date="2026-10-14",
            total_billed=900,
            sources={"total_billed": 1, "admission_date": 1, "discharge_date": 1},
            lines=[dict(amount=800, description="Room", page=2)],
        )
        checks = reconcile(
            result, Policy.model_construct(member_name="Example", date_of_birth=date(1980, 1, 1))
        )
        self.assertEqual(checks["fraud_flags"], ["impossible_dates", "total_mismatch"])
        with self.assertRaises(ValueError):
            result.validate_pages(1)
        result.validate_pages(2)

    async def test_key_missing(self):
        pool = AsyncMock()
        await handle(pool, dict(claim_id="A", attempts=1), None, None, None)
        self.assertEqual(pool.execute.await_args.args[3], "failed")


class UploadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import httpx
        from fastapi import FastAPI

        from app.api.audit import officer_connection
        from app.api.claims import fingerprint, router

        api = FastAPI()
        api.dependency_overrides[officer_connection] = lambda: self.pool
        api.include_router(router)
        self.pool = api.state.pool = AsyncMock()
        self.pool.fetchval.return_value = fingerprint("P1", None, [("bill.pdf", b"same")])
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api), base_url="http://test"
        )
        self.addAsyncCleanup(self.client.aclose)

    async def send(self, content):
        return await self.client.post(
            "/api/claims/upload",
            data={"claim_id": "C1", "policy_number": "P1"},
            files={"files": ("bill.pdf", content)},
        )

    async def test_duplicate_skips_render_and_requeue(self):
        response = await self.send(b"same")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"status_url": "/api/claims/C1"})
        self.pool.fetchval.assert_awaited_once()

    async def test_conflicting_claim_is_rejected(self):
        self.assertEqual((await self.send(b"changed")).status_code, 409)

    async def test_new_invalid_document(self):
        self.pool.fetchval.return_value = None
        self.assertEqual((await self.send(b"invalid")).status_code, 422)

    async def test_ready_response(self):
        self.pool.fetchrow.return_value = {
            "status": "ready",
            "pages": "[]",
            "result": '{"lines":[]}',
        }
        response = await self.client.get("/api/claims/C1")
        self.assertEqual(response.json(), {"status": "ready", "pages": [], "result": {"lines": []}})
        self.assertEqual(response.headers["cache-control"], "no-store")

    async def test_manual_retry(self):
        self.pool.fetchval.side_effect = ["C1", None, "digest", None, None]
        url = "/api/claims/C1/retry"
        response = await self.client.post(url)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"status_url": "/api/claims/C1"})
        self.assertEqual((await self.client.post(url)).status_code, 409)
        self.assertEqual((await self.client.post(url)).status_code, 404)
