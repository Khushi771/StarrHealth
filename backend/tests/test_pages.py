import json
import unittest
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from app.schemas.claim import PageExtraction
from app.services.extraction import extract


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
