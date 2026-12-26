import unittest

import httpx

from evaluations.hook import poll, validate_result
from evaluations.metrics import evaluate, latency
from evaluations.score_rules import rounding_comparison

FIELDS = dict(
    patient_name="Example Member",
    admission_date="2026-01-01",
    discharge_date="2026-01-03",
    diagnosis="Dengue",
    total_billed=100,
)
GOLD = [dict(claim_id="A", **FIELDS, decision="query", payable_amount=70)]


class MetricTests(unittest.TestCase):
    def test_extraction_only(self):
        report = evaluate(GOLD, {"A": {"fields": FIELDS}})
        self.assertEqual(report["macro_f1"], 1)
        self.assertIsNone(report["adjudication"])

    def test_missing_and_wrong(self):
        values = dict(FIELDS, patient_name=None, diagnosis="Other")
        report = evaluate(GOLD, {"A": {"fields": values}})
        self.assertEqual(report["fields"]["patient_name"]["fp"], 0)
        self.assertEqual(report["fields"]["patient_name"]["fn"], 1)
        self.assertEqual(report["fields"]["diagnosis"]["fp"], 1)
        self.assertEqual(report["fields"]["diagnosis"]["fn"], 1)

    def test_failed_claim_kept_in_denominator(self):
        gold = GOLD + [dict(GOLD[0], claim_id="B")]
        report = evaluate(
            gold, {"A": dict(fields=FIELDS, decision="query", payable_amount=70)}, adjudicated=True
        )
        self.assertEqual(report["failed"], 1)
        self.assertAlmostEqual(report["macro_f1"], 2 / 3)
        self.assertEqual(report["adjudication"]["decision_accuracy"], 0.5)
        self.assertEqual(report["adjudication"]["amounts_scored"], 1)
        self.assertEqual(report["adjudication"]["exact_amounts"], 1)

    def test_query_keeps_payable(self):
        result = dict(fields=FIELDS, decision="partial", payable_amount=69.95)
        metrics = evaluate(GOLD, {"A": result}, adjudicated=True)["adjudication"]
        self.assertEqual(metrics["mae_inr"], 0.05)
        self.assertEqual(metrics["confusion_matrix"]["query"]["partial"], 1)

    def test_rounding_diagnostic_excludes_later_caps(self):
        line = dict(
            billed="10", prorated="4.40", payable="5.60", annual_limit="0", sub_limit="0", copay="0"
        )
        ruling = dict(lines=[line, line], room_factor="0.56", payable_amount="11.20")
        capped = dict(ruling, lines=[dict(line, sub_limit="1")])
        gold = [dict(claim_id=key, payable_amount=12) for key in ("A", "B")]
        counts = rounding_comparison(gold, {"A": ruling, "B": capped})
        self.assertEqual(counts, dict(eligible=1, paise=0, whole_claim=0, prorated_lines=1))

    def test_percentiles(self):
        self.assertEqual(latency(range(1, 21)), dict(samples=20, p50=10.5, p95=19))


class HookTests(unittest.TestCase):
    def test_poll(self):
        result = dict(
            fields=FIELDS, decision="query", payable_amount=70, claim_type="daycare", fraud_flags=[]
        )
        replies = iter(
            [
                {"status_url": "/status/A"},
                {"status": "queued", "result": None},
                {"status": "processing", "result": None},
                {"status": "ready", "result": result},
            ]
        )

        def handler(request):
            return httpx.Response(200, json=next(replies))

        with httpx.Client(
            base_url="https://example.org", transport=httpx.MockTransport(handler)
        ) as client:
            self.assertEqual(poll(client, {}, interval=0), result)

    def test_invalid_results(self):
        valid = dict(
            fields=FIELDS,
            decision="partial",
            payable_amount=70,
            claim_type="inpatient",
            fraud_flags=[],
        )
        for change in (
            {"claim_type": "unknown"},
            {"decision": "approved"},
            {"payable_amount": True},
            {"payable_amount": float("nan")},
            {"payable_amount": -1},
            {"fraud_flags": "duplicate_bill"},
            {"fields": dict(FIELDS, total_billed="100")},
            {"fields": {}},
            {"extra": 1},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_result(dict(valid, **change))
        del valid["claim_type"]
        with self.assertRaises(ValueError):
            validate_result(valid)

    def test_terminal_and_malformed_status(self):
        for status in ("failed", "unknown", "processing"):
            replies = iter([{"status_url": "/status/A"}, {"status": status, "result": {}}])
            transport = httpx.MockTransport(
                lambda request, replies=replies: httpx.Response(200, json=next(replies))
            )
            with httpx.Client(base_url="https://example.org", transport=transport) as client:
                with self.assertRaises(ValueError):
                    poll(client, {}, interval=0)

    def test_reject_foreign_status_url(self):
        def handler(request):
            return httpx.Response(202, json={"status_url": "https://other.example/status"})

        with httpx.Client(
            base_url="https://example.org", transport=httpx.MockTransport(handler)
        ) as client:
            with self.assertRaises(ValueError):
                poll(client, {})
