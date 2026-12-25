import unittest
from datetime import date, timedelta
from decimal import Decimal

from app.schemas.claim import PageExtraction
from app.schemas.policy import Policy
from app.services.reconciliation import reconcile
from app.services.rules.eligibility import Evidence, anniversary
from app.services.rules.engine import adjudicate
from app.services.rules.money import allocate


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy(
            policy_number="P",
            plan="FAMILY",
            age=60,
            member_name="A",
            gender="F",
            first_policy_start_date="2024-05-01",
            date_of_birth="1965-05-02",
            sum_insured=500000,
        )
        self.page = dict(
            page_number=1,
            document_type="bill",
            patient_name="A",
            diagnosis="Fever",
            admission_date=date(2026, 5, 1),
            discharge_date=date(2026, 5, 3),
            room_type="Single room",
            daily_room_rent=8000,
            days=2,
        )

    def price(self, lines=None, **evidence):
        lines = lines or [("pharmacy", "Medicines", 50000)]
        self.page["total_billed"] = sum(amount for _, _, amount in lines)
        packet = PageExtraction(
            pages=[self.page],
            lines=[dict(category=c, description=d, amount=a, page=1) for c, d, a in lines],
        ).consolidate(1)
        result = adjudicate(
            packet, self.policy, reconcile(packet, self.policy), Evidence(**evidence)
        )
        for line in result["lines"]:
            self.assertTrue(line["reasons"])
            deductions = sum(
                Decimal(line[key])
                for key in ("excluded", "prorated", "sub_limit", "copay", "annual_limit")
            )
            self.assertEqual(Decimal(line["billed"]) - deductions, Decimal(line["payable"]))
        self.assertEqual(
            sum(Decimal(line["payable"]) for line in result["lines"]),
            Decimal(result["payable_amount"]),
        )
        return result

    def test_room_and_icu(self):
        lines = [
            ("room_rent", "Room", 16000),
            ("nursing", "Nursing", 4000),
            ("pharmacy", "Medicine", 2000),
        ]
        self.assertEqual(self.price(lines)["payable_amount"], "17000.00")
        self.page["room_type"] = "ICU"
        self.assertEqual(self.price(lines)["decision"], "approve")
        self.policy.plan = "SMART"
        self.assertEqual(self.price(lines)["payable_amount"], "22000.00")
        self.page["room_type"] = "Normal"
        self.assertEqual(self.price(lines)["payable_amount"], "14500.00")

    def test_uncertain_room(self):
        room = ("room_rent", "Room", 16000)
        self.assertEqual(self.price([room, room])["decision"], "query")
        self.page["daily_room_rent"] = 0
        self.assertEqual(self.price([room])["decision"], "query")

    def test_exclusions(self):
        lines = [
            ("consumables", "Patient diet", 100),
            ("consumables", "Gloves", 30),
            ("other", "Diet charges for attendant", 20),
        ]
        self.assertEqual(self.price(lines)["payable_amount"], "100.00")
        self.assertEqual(self.price(outside_india=True)["decision"], "reject")

    def test_cataract_before_copay_and_balance(self):
        self.policy.plan = "SENIOR"
        self.page["diagnosis"] = "Catarat (H25.9)"
        self.assertEqual(self.price()["payable_amount"], "24000.00")
        self.assertEqual(self.price(eyes=2)["payable_amount"], "40000.00")
        self.assertEqual(self.price(remaining_cover=12500)["payable_amount"], "12500.00")

    def test_age_threshold(self):
        self.policy.plan = "SMART"
        self.assertEqual(self.price()["decision"], "approve")
        self.page["admission_date"] = date(2026, 5, 2)
        self.assertEqual(self.price()["payable_amount"], "45000.00")

    def test_initial_wait(self):
        admission = self.page["admission_date"]
        self.policy.first_policy_start_date = admission - timedelta(days=29)
        self.assertEqual(self.price()["decision"], "query")
        self.assertEqual(self.price(illness_onset=admission, accident=False)["decision"], "reject")
        self.assertEqual(self.price(accident=True)["decision"], "approve")
        self.policy.first_policy_start_date -= timedelta(days=1)
        self.assertEqual(self.price(illness_onset=admission, accident=False)["decision"], "approve")

    def test_specific_wait(self):
        self.page["diagnosis"] = "Inguinal hernia"
        self.assertEqual(self.price()["decision"], "approve")
        self.assertEqual(self.price(continuous_from=date(2024, 5, 2))["decision"], "reject")
        self.assertEqual(anniversary(date(2024, 2, 29)), date(2026, 2, 28))

    def test_short_stay(self):
        self.page["discharge_date"] = self.page["admission_date"]
        self.assertEqual(self.price()["decision"], "query")
        self.assertEqual(self.price(listed_day_care=True)["decision"], "approve")
        self.assertEqual(self.price(stay_hours=10, listed_day_care=False)["decision"], "reject")

    def test_paise_order(self):
        self.assertEqual(
            allocate([Decimal(1)] * 3, Decimal("0.02")), [Decimal("0.01"), Decimal("0.01"), 0]
        )
