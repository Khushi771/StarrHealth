import os
import unittest
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from app.schemas.claim import PageExtraction
from app.schemas.policy import Policy
from app.services.reconciliation import reconcile
from app.services.rules import m7
from app.services.rules.eligibility import Evidence
from app.services.rules.engine import adjudicate

CUTOFF = date(2027, 1, 1)


def packet(
    plan="FAMILY",
    admission=CUTOFF,
    days=0,
    treatment="Dialysis",
    label=None,
    rent=False,
    start="2021-01-01",
    birth="1966-01-01",
):
    policy = Policy(
        policy_number="P",
        plan=plan,
        age=61,
        member_name="Test",
        gender="F",
        first_policy_start_date=start,
        date_of_birth=birth,
        sum_insured=500000,
    )
    discharge = admission + timedelta(days=days)
    pages = [
        dict(
            page_number=1,
            document_type="bill",
            patient_name="Test",
            total_billed=50000,
            room_type="Single room",
            daily_room_rent=10000,
            days=1,
        ),
        dict(
            page_number=2,
            document_type="discharge",
            patient_name="Test",
            admission_date=admission,
            discharge_date=discharge,
            diagnosis=treatment,
            procedure=treatment,
            stay_label=label,
        ),
    ]
    charges = [("room_rent", 10000), ("doctor", 40000)] if rent else [("pharmacy", 50000)]
    lines = [dict(category=cat, amount=amount, page=1, description=cat) for cat, amount in charges]
    return PageExtraction(pages=pages, lines=lines).consolidate(2), policy


def price(network=True, **kwargs):
    claim, policy = packet(**kwargs)
    return adjudicate(claim, policy, reconcile(claim, policy), network=network)


CASES = [
    ("Same-day dialysis", {}, "approve", "50000.00"),
    ("Marked day-care", dict(days=1, label="Day-care", rent=True), "approve", "50000.00"),
    ("Family non-network", dict(days=2, network=False), "partial", "42500.00"),
    ("Senior non-network", dict(days=2, network=False, plan="SENIOR"), "partial", "35000.00"),
    ("Smart age 61 day-care", dict(plan="SMART", network=False), "partial", "37500.00"),
    (
        "Senior cataract day-care",
        dict(plan="SENIOR", treatment="Cataract surgery", network=False),
        "partial",
        "21000.00",
    ),
    (
        "Smart age 60 non-network",
        dict(plan="SMART", network=False, birth="1966-01-02", days=2),
        "partial",
        "42500.00",
    ),
    (
        "December admission",
        dict(plan="SENIOR", admission=date(2026, 12, 31), days=2, network=False),
        "partial",
        "40000.00",
    ),
]


class EndorsementTests(unittest.TestCase):
    def test_scenarios(self):
        for name, kwargs, decision, amount in CASES:
            with self.subTest(name=name):
                result = price(**kwargs)
                self.assertEqual((result["decision"], result["payable_amount"]), (decision, amount))
                self.assertEqual(
                    sum(Decimal(x["payable"]) for x in result["lines"]), Decimal(amount)
                )
                self.assertIn(result["claim_type"], result["reason"])

    def test_cutoff(self):
        old = price(admission=date(2026, 12, 31), network=False, rent=True)
        self.assertEqual(
            (old["claim_type"], old["decision"], old["payable_amount"]),
            ("inpatient", "query", "30000.00"),
        )
        new = price(network=False, rent=True)
        self.assertEqual((new["claim_type"], new["payable_amount"]), ("daycare", "42500.00"))

    def test_list_and_marker(self):
        for treatment in (
            "Cataract surgery",
            "Dialysis",
            "Chemotherapy",
            "Lithotripsy",
            "Tonsillectomy",
            "Endoscopic procedure",
        ):
            result = price(treatment=treatment, days=1, label="DAY CARE")
            self.assertEqual(result["claim_type"], "daycare")
            self.assertFalse(result["review"])
        self.assertEqual(price(treatment="Unlisted")["decision"], "query")
        self.assertEqual(price(days=2, label="Day-care")["decision"], "query")

    def test_wait_and_exclusions(self):
        self.assertEqual(price(treatment="Lithotripsy", start="2026-01-01")["decision"], "reject")
        claim, policy = packet()
        claim.lines[0].description = "Gloves"
        result = adjudicate(claim, policy, reconcile(claim, policy), network=False)
        self.assertEqual(result["payable_amount"], "0.00")

    def test_remaining_cover_and_copay_order(self):
        for admission, network, expected in (
            (CUTOFF - timedelta(days=1), False, "30000.00"),
            (CUTOFF, True, "24000.00"),
            (CUTOFF, False, "21000.00"),
        ):
            with self.subTest(admission=admission, network=network):
                claim, policy = packet(plan="SENIOR", admission=admission, days=2)
                ruling = adjudicate(
                    claim,
                    policy,
                    reconcile(claim, policy),
                    Evidence(remaining_cover=30000),
                    network=network,
                )
                self.assertEqual(ruling["payable_amount"], expected)
                row = ruling["lines"][0]
                clauses = [reason.split()[0] for reason in row["reasons"]]
                self.assertEqual(
                    clauses[-2:], ["1.3", "6.1"] if admission >= CUTOFF else ["6.1", "1.3"]
                )

    def test_insured_cap_with_daycare_and_multiple_lines(self):
        claim, policy = packet(plan="SENIOR", rent=True, treatment="Cataract surgery")
        policy.sum_insured = Decimal("20000.01")
        result = adjudicate(claim, policy, reconcile(claim, policy), network=False)
        self.assertEqual(result["payable_amount"], "14000.01")
        for key, expected in (
            ("prorated", "0"),
            ("sub_limit", "20000"),
            ("annual_limit", "9999.99"),
            ("copay", "6000"),
            ("payable", "14000.01"),
        ):
            self.assertEqual(sum(Decimal(row[key]) for row in result["lines"]), Decimal(expected))
        for row in result["lines"]:
            self.assertEqual(
                Decimal(row["billed"]) - Decimal(row["deduction"]), Decimal(row["payable"])
            )

    def test_exhausted_cover(self):
        claim, policy = packet(plan="SENIOR")
        result = adjudicate(
            claim, policy, reconcile(claim, policy), Evidence(remaining_cover=0), network=False
        )
        self.assertEqual((result["decision"], result["payable_amount"]), ("reject", "0.00"))
        self.assertEqual(result["lines"][0]["copay"], "0.00")

    def test_marked_overnight_duration_boundary(self):
        claim, policy = packet(days=1, label="Day‑care")
        for hours, decision in (("23.99", "approve"), ("24", "query"), ("24.01", "query")):
            with self.subTest(hours=hours):
                result = adjudicate(
                    claim,
                    policy,
                    reconcile(claim, policy),
                    Evidence(stay_hours=hours),
                    network=True,
                )
                self.assertEqual(result["claim_type"], "daycare")
                self.assertEqual(result["decision"], decision)

    def test_procedure_alias_keeps_waiting_period_and_limit(self):
        treatment = "Phacoemulsification"
        self.assertEqual(price(treatment=treatment, start="2026-01-01")["decision"], "reject")
        self.assertEqual(
            price(treatment=treatment, plan="SENIOR", network=False)["payable_amount"], "21000.00"
        )

    def test_discharge_marker_only(self):
        claim, policy = packet(days=1)
        claim.pages[0].stay_label = "Day care"
        self.assertFalse(m7.is_daycare(claim))
        claim.pages[1].diagnosis = "Day care dialysis"
        self.assertTrue(m7.is_daycare(claim))

    def test_unknown(self):
        self.assertEqual(price(network=None)["decision"], "query")
        with patch.dict(os.environ, HOSPITAL_NETWORK_JSON='{"City Hospital":false}'):
            self.assertIs(m7.hospital_network("CITY HOSPITAL"), False)
            self.assertIsNone(m7.hospital_network("Other"))


if __name__ == "__main__":
    for name, kwargs, _decision, _amount in CASES:
        with patch.object(m7, "EFFECTIVE", date.max):
            before = price(**kwargs)
        after = price(**kwargs)
        print(
            name,
            before["decision"],
            before["payable_amount"],
            after["decision"],
            after["payable_amount"],
        )
