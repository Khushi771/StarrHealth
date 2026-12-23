import unittest

from evaluations.gemini_run import payload
from evaluations.gemini_score import line_hits, matches, timing


class GeminiTests(unittest.TestCase):
    def test_input_has_one_prompt_and_all_images(self):
        parts = payload([b"first", b"second"])["contents"][0]["parts"]
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[1]["inlineData"]["mimeType"], "image/png")
        self.assertNotEqual(parts[1], parts[2])

    def test_selection_is_stricter_than_text_presence(self):
        self.assertTrue(matches("diagnosis", "Dengue FEVER.", "Dengue fever"))
        self.assertFalse(matches("diagnosis", "Possible dengue fever", "Dengue fever"))
        self.assertFalse(matches("admission_date", None, "2026-12-23"))

    def test_money_is_exact(self):
        self.assertTrue(matches("total_billed", 1200.0, 1200))
        self.assertFalse(matches("total_billed", 1200.01, 1200))

    def test_counts_only_sampled_page_and_preserves_duplicates(self):
        lines = [{"page": 1, "amount": 20}, {"page": 2, "amount": 20}]
        self.assertEqual(line_hits(lines, 1, [20, 20]), 1)
        self.assertEqual(line_hits(lines * 2, 1, [20, 20]), 2)

    def test_percentile(self):
        self.assertEqual(timing(range(1, 21)), "10.50 / 19.00")

    def test_zero_quota_stops_without_retry(self):
        import httpx

        from evaluations.gemini_run import MODEL, extract

        def blocked(request):
            self.assertIn(MODEL, request.url.path)
            return httpx.Response(429, text=f"limit: 0, model: {MODEL}")

        with httpx.Client(transport=httpx.MockTransport(blocked)) as client:
            with self.assertRaisesRegex(RuntimeError, "No generation quota"):
                extract(client, {}, MODEL)

    def test_configurable_model_and_timeout(self):
        from backend.app.core.gemini import GeminiSettings

        settings = GeminiSettings.from_env(
            {"GEMINI_MODEL": "gemini-test", "GEMINI_TIMEOUT_SECONDS": "45"}
        )
        self.assertEqual(settings.model, "gemini-test")
        self.assertEqual(settings.timeout_seconds, 45)
        for invalid in (
            {"GEMINI_MODEL": "../invalid"},
            {"GEMINI_MODEL": "gemini-test", "GEMINI_TIMEOUT_SECONDS": "0"},
        ):
            with self.assertRaises(ValueError):
                GeminiSettings.from_env(invalid)

    def test_required_model(self):
        from backend.app.core.gemini import GeminiSettings

        for env in ({}, {"GEMINI_MODEL": ""}, {"GEMINI_MODEL": "  "}):
            with self.assertRaisesRegex(ValueError, "GEMINI_MODEL is required"):
                GeminiSettings.from_env(env)
