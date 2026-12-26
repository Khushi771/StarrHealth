import unittest
from datetime import date

from app.schemas.claim import PageExtraction
from app.schemas.policy import Policy
from app.services.reconciliation import age_at, compare_names, reconcile


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy.model_construct(member_name="Asha Roy", date_of_birth=date(1980, 5, 2))
        self.packet = PageExtraction.model_validate(
            {
                "pages": [
                    dict(
                        page_number=1,
                        document_type="bill",
                        patient_name="ASHA ROY",
                        age=45,
                        admission_date="2026-05-01",
                        total_billed=150,
                    ),
                    dict(
                        page_number=2,
                        document_type="discharge",
                        patient_name="Asha Roy",
                        age=45,
                        admission_date="2026-05-01",
                        discharge_date="2026-05-02",
                        diagnosis="Fever",
                    ),
                ],
                "lines": [dict(page=1, description="Room", amount=150)],
            }
        )

    def check_packet(self):
        return reconcile(self.packet.consolidate(2), self.policy)

    def test_authority_and_birthday(self):
        report = self.check_packet()["reconciliation"]
        fields = report["fields"]
        self.assertEqual(fields["patient_name"]["page"], 2)
        self.assertEqual(fields["total_billed"]["page"], 1)
        self.assertEqual(fields["age"]["value"], 45)
        self.assertEqual(age_at(self.policy.date_of_birth, date(2026, 5, 2)), 46)
        self.assertFalse(report["requires_review"])

    def test_age_conflict(self):
        self.packet.pages[1].age = 54
        result = self.check_packet()
        self.assertEqual(result["fraud_flags"], ["name_age_mismatch"])
        report = result["reconciliation"]
        self.assertTrue(report["requires_review"])
        self.assertEqual(report["conflicts"], ["age"])
        self.assertEqual(report["fields"]["age"]["evidence"][1]["value"], 54)

    def test_ambiguous_names(self):
        for name in ("A. Roy", "AashA Roy", "आशा रॉय"):
            self.packet.pages[0].patient_name = name
            result = self.check_packet()
            self.assertEqual(result["fraud_flags"], [])
            self.assertIn("patient_name", result["reconciliation"]["uncertain"])
        self.assertEqual(compare_names("Roy, Asha", "ASHA ROY"), "match")

    def test_policy_name_disagrees(self):
        self.policy.member_name = "Different Person"
        result = self.check_packet()
        self.assertIn("name_age_mismatch", result["fraud_flags"])
        self.assertEqual(result["reconciliation"]["fields"]["patient_name"]["value"], "Asha Roy")

    def test_missing_and_partial_lines(self):
        self.packet.pages[1].diagnosis = None
        self.packet.lines[0].amount = None
        result = self.check_packet()
        self.assertIsNone(result["line_total"])
        self.assertEqual(result["reconciliation"]["missing_required"], ["diagnosis"])
        self.assertTrue(result["reconciliation"]["requires_review"])

    def test_alternate_dates_and_totals(self):
        self.packet.pages[0].discharge_date = date(2026, 4, 29)
        self.packet.pages[1].total_billed = 200
        self.packet.lines[0].amount = 125
        result = self.check_packet()
        report = result["reconciliation"]
        self.assertEqual(report["impossible_date_pages"], [1])
        self.assertEqual(report["billed_minus_lines"], "25")
        self.assertEqual(report["conflicts"], ["discharge_date", "total_billed"])

    def test_matching_documents_can_still_be_impossible(self):
        for page in self.packet.pages:
            page.discharge_date = date(2026, 4, 29)
        self.packet.pages[0].days = 1
        self.packet.lines[0].amount = 125
        result = self.check_packet()
        report = result["reconciliation"]
        self.assertEqual(report["fields"]["discharge_date"]["value"], "2026-04-29")
        self.assertEqual(report["impossible_date_pages"], [1, 2])
        self.assertEqual(report["fields"]["total_billed"]["value"], "150")
        self.assertEqual(result["line_total"], "125")
        self.assertEqual(report["billed_minus_lines"], "25")
        self.assertCountEqual(result["fraud_flags"], ["total_mismatch", "impossible_dates"])
        self.assertTrue(report["requires_review"])

    def test_copies_excluded(self):
        result = self.packet.consolidate(2)
        result.pages.append(
            result.pages[0].model_copy(update={"page_number": 3, "duplicate_of": 1})
        )
        report = reconcile(result, self.policy)["reconciliation"]
        self.assertEqual(len(report["fields"]["total_billed"]["evidence"]), 1)

    def test_external_lab_is_not_an_admitting_hospital(self):
        self.packet.pages[0].hospital_name = "Hospital"
        self.packet.pages[1].document_type = "other"
        self.packet.pages[1].subtype = "lab_report"
        self.packet.pages[1].hospital_name = "External lab"
        field = self.check_packet()["reconciliation"]["fields"]["hospital_name"]
        self.assertEqual(field["status"], "single_source")
        self.assertEqual(field["evidence"][1]["comparison"], "context")
        self.packet.pages[1].document_type = "discharge"
        self.assertIn("hospital_name", self.check_packet()["reconciliation"]["conflicts"])

    def test_punctuation_only_names_are_uncertain(self):
        self.assertEqual(compare_names("---", "..."), "uncertain")

    def test_age_offset_requires_corroboration(self):
        self.policy.age = 46
        for page in self.packet.pages:
            page.age = 46
        result = self.check_packet()
        age = result["reconciliation"]["fields"]["age"]
        self.assertEqual(age["value"], 45)
        self.assertEqual(age["evidence"][0]["comparison"], "within_tolerance")
        self.assertFalse(result["fraud_flags"])
        self.assertFalse(result["reconciliation"]["requires_review"])
        self.packet.pages[0].age = 45
        self.assertIn("name_age_mismatch", self.check_packet()["fraud_flags"])
        self.packet.pages[0].age = None
        self.assertIn("name_age_mismatch", self.check_packet()["fraud_flags"])

    def test_larger_offset_or_policy_disagreement(self):
        for page in self.packet.pages:
            page.age = 47
        self.policy.age = 47
        self.assertIn("name_age_mismatch", self.check_packet()["fraud_flags"])
        for page in self.packet.pages:
            page.age = 46
        self.assertIn("name_age_mismatch", self.check_packet()["fraud_flags"])

    def test_diagnosis_preserves_source(self):
        self.packet.pages[0].diagnosis = "Cataract"
        self.packet.pages[1].diagnosis = "Catarat (H25.9)"
        field = self.check_packet()["reconciliation"]["fields"]["diagnosis"]
        self.assertEqual(field["value"], "Cataract")
        self.assertEqual(field["raw_value"], "Catarat (H25.9)")
        self.assertEqual(field["code"], "H25.9")
        self.assertEqual(field["page"], 2)
        self.assertEqual(field["status"], "consistent")
        self.assertEqual(self.packet.pages[1].diagnosis, "Catarat (H25.9)")

    def test_diagnosis_keeps_qualifiers_and_code_conflicts(self):
        self.packet.pages[1].diagnosis = "Fever (suspected)"
        self.assertEqual(
            self.check_packet()["reconciliation"]["fields"]["diagnosis"]["value"],
            "Fever (suspected)",
        )
        self.packet.pages[0].diagnosis = "Cataract (H25.9)"
        self.packet.pages[1].diagnosis = "Cataract (H26.9)"
        self.assertIn("diagnosis", self.check_packet()["reconciliation"]["conflicts"])

    def test_inpatient_registration_is_not_an_invoice(self):
        self.packet.pages[0].bill_number = "BILL/123"
        self.packet.pages[1].bill_number = "IP548552"
        field = self.check_packet()["reconciliation"]["fields"]["bill_number"]
        self.assertEqual(field["evidence"][1]["comparison"], "context")
        self.packet.pages[1].bill_number = "BILL/456"
        self.assertIn("bill_number", self.check_packet()["reconciliation"]["conflicts"])
