"""Exercise the evaluation API and worker in a disposable PostgreSQL schema."""

import json
import os
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import httpx
from fastapi import FastAPI

from app.api import evaluation
from app.db import claims
from app.schemas.claim import PageExtraction
from app.schemas.policy import Policy
from app.services.deduplication import identify_pages
from app.worker import handle
from tests.database import DatabaseTest

DATA = Path("/fixtures")


class HookReplay(DatabaseTest):
    async def test_packets(self):
        archive = self.enterContext(ZipFile(DATA / "starr_claims_v1.zip"))
        rows = json.loads(archive.read("claims_index.json"))
        self.assertEqual(len({row["claim_id"] for row in rows}), 60)
        api = FastAPI()
        api.include_router(evaluation.router)
        api.state.pool = self.pool
        client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test")
        )

        async def download(_, url, remaining):
            name = url.path.lstrip("/")
            raw = archive.read(name)
            self.assertLessEqual(len(raw), remaining)
            return Path(name).name, raw

        self.enterContext(patch.object(evaluation, "download", download))
        self.enterContext(patch.dict(os.environ, ENABLE_CLAUSE_LLM="false"))
        self.enterContext(
            patch("app.services.checkpoints.worker_settings")
        ).return_value.model = "replay"
        extract = self.enterContext(patch("app.services.checkpoints.extract_unique"))
        policies = AsyncMock()
        for row in rows:
            key = row["claim_id"]
            saved = json.loads((DATA / "evaluations/day2" / f"{key}.json").read_text())["job"][
                "result"
            ]
            policies.lookup.return_value = Policy.model_validate(saved["policy"])
            self.assertEqual(policies.lookup.return_value.policy_number, row["policy_number"])
            packet = dict(
                row,
                network=True,
                files=[f"https://fixtures.example/claims/{key}/{name}" for name in row["files"]],
            )
            response = await client.post("/api/eval/claims", json=packet)
            self.assertEqual(response.status_code, 202)
            url = f"/api/eval/claims/{key}"
            self.assertEqual(response.json(), {"status_url": url})
            self.assertEqual((await client.get(url)).json(), {"status": "queued", "result": None})
            job = await claims.acquire(self.pool)
            self.assertEqual(job["claim_id"], key)
            self.assertEqual(
                (await client.get(url)).json(), {"status": "processing", "result": None}
            )
            mapping = identify_pages(job["pages"])
            self.assertEqual(mapping.summary(), saved["deduplication"])
            extract.return_value = (
                PageExtraction.model_validate(saved["extraction"]).consolidate(len(job["pages"])),
                saved["usage"],
                mapping,
            )
            await handle(self.pool, job, policies, None, "replay")
            status = (await client.get(url)).json()
            self.assertEqual(status["status"], "ready", key)
            print(json.dumps([key, status["result"]]), flush=True)


if __name__ == "__main__":
    unittest.main()
