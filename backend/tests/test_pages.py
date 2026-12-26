import json
import unittest
from unittest.mock import patch

import httpx
import pymupdf
from pydantic import ValidationError

from app.schemas.claim import PageExtraction
from app.services.documents import prepare
from app.services.extraction import extract, extract_unique


def packet():
    return {
        "pages": [
            dict(
                page_number=1,
                document_type="bill",
                patient_name="A",
                age=45,
                total_billed=105,
                hospital_name="Clinic",
                bill_number="B1",
                room_type="ICU",
                daily_room_rent=100,
                days=1,
            ),
            dict(
                page_number=2,
                document_type="discharge",
                patient_name="B",
                age=54,
                diagnosis="Cataract",
                procedure="Surgery",
                total_billed=100,
            ),
            dict(page_number=3, document_type="id"),
            dict(page_number=4, document_type="prescription"),
            dict(page_number=5, document_type="other", subtype="lab_report"),
        ],
        "lines": [dict(page=1, amount=100, category="room_rent", description="Room")],
    }


class PageTests(unittest.IsolatedAsyncioTestCase):
    @patch.dict("os.environ", {"GEMINI_MODEL": "gemini-test"})
    async def test_one_call_preserves_conflicts(self):
        requests = []

        def respond(request):
            requests.append(request)
            parts = json.loads(request.content)["contents"][0]["parts"]
            self.assertEqual(len(parts), 6)
            content = {"parts": [{"text": json.dumps(packet())}]}
            return httpx.Response(
                200, json={"candidates": [{"content": content}], "usageMetadata": {}}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            result, _ = await extract(client, "fake", [b"image"] * 5)
        self.assertEqual(len(requests), 1)
        self.assertEqual([p.age for p in result.pages[:2]], [45, 54])
        self.assertEqual(result.patient_name, "B")
        self.assertEqual(result.sources["patient_name"], 2)
        self.assertEqual(result.total_billed, 105)
        self.assertEqual(result.sources["total_billed"], 1)
        self.assertIsNone(result.sources["admission_date"])
        self.assertEqual(result.pages[4].subtype, "lab_report")
        self.assertEqual(result.lines[0].category, "room_rent")

    def test_missing_repeated_or_reordered_page(self):
        for numbers in ([1, 2, 3, 4], [1, 1, 3, 4, 5], [2, 1, 3, 4, 5]):
            data = packet()
            data["pages"] = [data["pages"][i - 1] for i in numbers]
            with self.assertRaises(ValueError):
                PageExtraction.model_validate(data).consolidate(5)

    def test_invalid_charge_source(self):
        for page in (0, 2, 6):
            data = packet()
            data["lines"][0]["page"] = page
            with self.assertRaises(ValueError):
                PageExtraction.model_validate(data).consolidate(5)

    def test_unknown_labels(self):
        for key, field in (("pages", "document_type"), ("lines", "category")):
            data = packet()
            data[key][0][field] = "unknown"
            with self.assertRaises(ValidationError):
                PageExtraction.model_validate(data)

    def test_blank_preferred_values_and_secondary_receipt(self):
        data = packet()
        data["pages"][1].update(patient_name="  ", discharge_date="", total_billed=None)
        data["pages"][0].update(total_billed=None)
        data["pages"][3].update(total_billed=800, bill_number="RX123")
        result = PageExtraction.model_validate(data).consolidate(5)
        self.assertEqual((result.patient_name, result.sources["patient_name"]), ("A", 1))
        self.assertIsNone(result.total_billed)
        self.assertIsNone(result.sources["total_billed"])
        self.assertEqual(result.pages[3].total_billed, 800)

    def test_bill_dates_precede_incidental_dates(self):
        data = packet()
        data["pages"][0], data["pages"][3] = data["pages"][3], data["pages"][0]
        data["pages"][0].update(page_number=1, discharge_date="2026-05-15")
        data["pages"][3].update(page_number=4, discharge_date="2026-05-03")
        data["lines"][0]["page"] = 4
        result = PageExtraction.model_validate(data).consolidate(5)
        self.assertEqual(result.sources["discharge_date"], 4)

    @patch.dict("os.environ", {"GEMINI_MODEL": "gemini-test"})
    async def test_validation_retry_and_token_accounting(self):
        for count in (10, 40):
            with self.subTest(count=count):
                await self.check_retry(count)

    async def check_retry(self, count):
        data = packet()
        data["pages"].extend(
            dict(page_number=i, document_type="other") for i in range(6, count + 1)
        )
        with pymupdf.open() as pdf:
            for i in range(count):
                page = pdf.new_page(width=240, height=180)
                page.insert_text((20, 30), f"Synthetic claim page {i + 1}")
            pages, sources = prepare([("packet.pdf", pdf.tobytes())])
        self.assertEqual(sources[-1]["page"], count)
        requests = []

        def respond(request):
            parts = json.loads(request.content)["contents"][0]["parts"]
            requests.append(parts[0]["text"])
            self.assertEqual(len(parts), count + 1)
            content = {"parts": [{"text": json.dumps(packet() if len(requests) == 1 else data)}]}
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": content}],
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 50},
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            result, usage, mapping = await extract_unique(client, "fake", pages)
        self.assertEqual(len(mapping.originals), count)
        self.assertEqual(len(result.pages), count)
        self.assertEqual(len(requests), 2)
        self.assertIn(f"all {count} input images", requests[1])
        self.assertEqual(usage["promptTokenCount"], 200)
        self.assertEqual(usage["candidatesTokenCount"], 100)

    @patch.dict("os.environ", {"GEMINI_MODEL": "gemini-test"})
    async def test_malformed_output_stops_after_one_retry(self):
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "{"}]}}], "usageMetadata": {}},
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with self.assertRaises(ValueError):
                await extract(client, "fake", [b"image"])
        self.assertEqual(len(requests), 2)
