import unittest

from evaluations.batch_score import age_only, summarize


class BatchScoreTests(unittest.TestCase):
    def test_concordant_age_offset(self):
        report = {
            "conflicts": ["age"],
            "fields": {
                "age": {
                    "value": 40,
                    "evidence": [
                        {"value": 41, "comparison": "conflict"},
                        {"value": 41, "comparison": "conflict"},
                        {"value": "1985-01-01", "comparison": "derived"},
                    ],
                }
            },
        }
        self.assertTrue(age_only(report))
        report["fields"]["age"]["evidence"][0]["value"] = 40
        self.assertFalse(age_only(report))

    def test_count_flags_once_and_keep_retry_latency(self):
        result = dict(
            model="gemini-3.1-flash-lite",
            extraction_version="test",
            extraction={},
            deduplication={"input_pages": 5, "unique_pages": 4},
            fraud_flags=["total_mismatch", "impossible_dates"],
            reconciliation={"conflicts": [], "requires_review": True},
            usage={"promptTokenCount": 1000, "candidatesTokenCount": 90, "thoughtsTokenCount": 10},
            step_seconds={"policy": 3},
        )
        records = {
            "CLM008": dict(seconds=110, job=dict(status="ready", attempts=2, result=result)),
            "CLM016": dict(job=dict(status="failed")),
        }
        report = summarize(records, [{"claim_id": key} for key in records])
        self.assertEqual(report["flagged_claims"], 1)
        self.assertEqual(report["known_positive_hits"], {"CLM008": True, "CLM016": False})
        self.assertEqual(report["failures"], ["CLM016"])
        self.assertEqual(report["seconds"]["end_to_end"]["p95"], 110)
        self.assertNotIn("policy", report["seconds"])
        self.assertAlmostEqual(report["cost"]["usd"], 0.0004)
