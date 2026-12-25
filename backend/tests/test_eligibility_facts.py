import unittest
from datetime import date

from app.schemas.claim import EligibilityFact
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate
from tests.test_m7 import packet


def fact(field, value, quote="Recorded in document"):
    return EligibilityFact(field=field, value=value, quote=quote)


class EligibilityFactsTests(unittest.TestCase):
    def setUp(self):
        self.claim, self.policy = packet(admission=date(2026, 5, 1), days=1, treatment="Fever")
        self.bill, self.summary = self.claim.pages

    def price(self):
        checks = reconcile(self.claim, self.policy)
        self.report = checks["reconciliation"]["eligibility"]
        return adjudicate(self.claim, self.policy, checks)

    def test_wait_uses_actual_onset(self):
        self.policy.first_policy_start_date = date(2026, 3, 1)
        self.summary.eligibility = [fact("illness_onset", "2026-03-30"), fact("accident", "false")]
        self.assertEqual(self.price()["decision"], "reject")
        self.assertIs(self.report["values"]["accident"], False)
        self.summary.eligibility[1].value = "true"
        self.assertEqual(self.price()["decision"], "approve")
        self.summary.eligibility.pop()
        self.assertEqual(self.price()["decision"], "query")

    def test_duration_across_midnight(self):
        self.bill.eligibility = [fact("admission_time", "15:00")]
        self.summary.eligibility = [fact("discharge_time", "14:59")]
        self.assertEqual(self.price()["decision"], "query")
        self.assertEqual(self.report["sources"]["admission_time"][0]["page"], 1)
        self.summary.eligibility[0].value = "15:00"
        self.assertEqual(self.price()["decision"], "approve")
        self.assertEqual(self.report["values"]["stay_hours"], "24")
        self.summary.eligibility.append(fact("stay_hours", "25"))
        self.assertEqual(self.price()["decision"], "query")
        self.assertIn("stay_hours", self.report["unresolved"])

    def test_disagreement_and_duplicate(self):
        self.bill.eligibility = [fact("accident", "true")]
        self.summary.eligibility = [fact("accident", "false")]
        self.assertEqual(self.price()["decision"], "query")
        self.assertNotIn("accident", self.report["values"])
        self.summary.duplicate_of = 1
        self.price()
        self.assertIs(self.report["values"]["accident"], True)
        self.assertEqual(len(self.report["sources"]["accident"]), 1)

    def test_unsupported_evidence(self):
        for observation in (
            fact("remaining_cover", "0"),
            fact("accident", "true", ""),
            fact("admission_time", "25:00"),
            fact("stay_hours", "NaN"),
            fact("eyes", "3"),
        ):
            self.summary.eligibility = [observation]
            self.assertEqual(self.price()["decision"], "query")
            self.assertEqual(self.report["values"], {})

    def test_coverage_and_eyes(self):
        self.summary.diagnosis = "Cataract"
        self.summary.procedure = "Cataract surgery"
        self.summary.eligibility = [fact("eyes", "2"), fact("continuous_from", "2024-05-01")]
        self.assertEqual(self.price()["payable_amount"], "50000.00")
        self.summary.eligibility[1].value = "2024-05-02"
        self.assertEqual(self.price()["decision"], "reject")

    def test_exclusion_needs_confirmation(self):
        self.summary.eligibility = [fact("outside_india", "true")]
        result = self.price()
        self.assertEqual(result["decision"], "query")
        self.assertEqual(result["payable_amount"], "0.00")

    def test_provider_map_and_incomplete_overnight_time(self):
        from app.schemas.claim import Page

        self.claim.pages[1] = Page.model_validate(
            {
                **self.summary.model_dump(),
                "eligibility": {
                    "admission_time": {"value": "16:00", "quote": "Admitted 16:00"},
                    "accident": None,
                },
            }
        )
        self.assertEqual(self.price()["decision"], "query")
        self.assertIn("stay_hours", self.report["unresolved"])
        self.assertNotIn("accident", self.report["values"])
