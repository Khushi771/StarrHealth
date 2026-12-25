import json
import os
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import AsyncMock, patch

import httpx

from app.core.policy_rules import PLANS
from app.services.clauses import citations, evidence, verify
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate
from app.services.wordings import parse_pdf, registry
from tests.test_m7 import packet


class CitationTests(unittest.TestCase):
    def test_wrong_hash_or_plan(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "policy.pdf"
            path.write_bytes(b"modified")
            with self.assertRaises(ValueError):
                parse_pdf(path.read_bytes(), PLANS["SMART"].sha256)
        with self.assertRaises(ValueError):
            registry("SMART", PLANS["FAMILY"].sha256)

    def test_unsupported_evidence(self):
        items = {"line:1": dict(text="Gloves", page=2, allowed=["5.1"])}
        source = {"5.1": "Non-payable items. gloves"}
        finding = dict(observation="line:1", quote="gloves", clause="5.1", uncertain=False)
        for bad in (
            dict(quote="Gloves"),
            dict(clause="2.1"),
            dict(observation="line:2"),
            dict(payable=1),
        ):
            with self.assertRaises(ValueError):
                verify(json.dumps([{**finding, **bad}]), items, source)
        for bad in ([], [finding, finding]):
            with self.assertRaises(ValueError):
                verify(json.dumps(bad), items, source)

    def test_real_quote_unrelated_to_charge(self):
        items = {"line:1": dict(text="Patient's own dinner", page=2, allowed=["2.1", "5.1"])}
        for key, term in [("2.1", "room rent"), ("5.1", "diet charges for attendant")]:
            text = json.dumps([dict(observation="line:1", quote=term, clause=key, uncertain=False)])
            result = verify(text, items, {key: term})[0]
            self.assertEqual(result["status"], "uncertain")
            self.assertNotIn("quote", result)

    def test_three_wordings(self):
        for plan, settings in PLANS.items():
            clauses = registry(plan, settings.sha256)
            self.assertEqual(len(clauses), 16)
            self.assertIn(f"{settings.cataract:,}", clauses["4.3"])
            claim, policy = packet(plan=plan)
            ruling = adjudicate(claim, policy, reconcile(claim, policy), network=False)
            report = citations(ruling, clauses)
            self.assertEqual(report["page"], 1)
            self.assertIn("M7", report["amendment"]["source"])
            self.assertIn("6.1", report["line_clauses"]["line:1"])


class InterpretationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENABLE_CLAUSE_LLM="true"))
        self.enterContext(patch("app.services.clauses.worker_settings")).return_value.model = "test"
        self.provider = self.enterContext(patch("app.services.clauses.interpret"))
        self.pool = AsyncMock()
        self.job = {"claim_id": "test", "attempts": 1, "checkpoints": {}}
        claim, policy = packet(treatment="Cataract surgery")
        self.checks = reconcile(claim, policy)
        self.checks["adjudication"] = adjudicate(claim, policy, self.checks, network=False)

    async def run_stage(self):
        return await evidence(
            self.pool, self.job, self.checks, object(), "fake", perf_counter() + 2
        )

    async def test_valid_checkpoint(self):
        original = deepcopy(self.checks)
        self.provider.return_value = (
            json.dumps(
                [
                    dict(
                        observation="procedure",
                        quote="Cataract surgery",
                        clause="4.3",
                        uncertain=False,
                    ),
                    dict(observation="diagnosis", quote="cataract", clause="3.2", uncertain=False),
                ]
            ),
            {},
        )
        result = await self.run_stage()
        self.assertEqual(result["status"], "complete")
        self.assertFalse(result["requires_review"])
        self.assertEqual(result["findings"][0]["source_page"], 2)
        self.assertIn("Cataract surgery", result["clauses"]["4.3"])
        self.job["checkpoints"] = json.loads(self.pool.fetchval.await_args.args[-1])
        self.assertEqual(await self.run_stage(), result)
        self.provider.assert_awaited_once()
        self.assertEqual(original, self.checks)

    async def test_outage_and_invalid_response(self):
        self.provider.side_effect = httpx.ReadTimeout("timeout")
        result = await self.run_stage()
        self.assertEqual(result["status"], "unavailable")
        self.assertTrue(result["requires_review"])
        self.assertIn("4.3", result["clauses"])
        self.provider.side_effect = None
        self.provider.return_value = ("[]", {})
        self.assertEqual((await self.run_stage())["status"], "invalid_response")
        self.pool.fetchval.assert_not_awaited()
