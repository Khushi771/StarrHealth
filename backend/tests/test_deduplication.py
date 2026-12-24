import io
import json
import unittest
from datetime import date
from unittest.mock import patch

import httpx
from PIL import Image

from app.schemas.policy import Policy
from app.services.deduplication import identify_pages
from app.services.extraction import extract_unique
from app.services.reconciliation import reconcile


def png(value=0, compression=6):
    image = Image.new("RGB", (32, 32), "white")
    image.putpixel((0, 0), (value, 0, 0))
    output = io.BytesIO()
    image.save(output, "PNG", compress_level=compression)
    return output.getvalue()


class DeduplicationTests(unittest.IsolatedAsyncioTestCase):
    def test_same_pixels_different_encoding(self):
        first, second = png(compression=0), png(compression=9)
        self.assertNotEqual(first, second)
        mapping = identify_pages([first, second, png(1), first])
        self.assertEqual(mapping.originals, [1, 3])
        self.assertEqual(mapping.duplicates, {2: 1, 4: 1})

    def test_no_cross_claim_suppression(self):
        for _ in range(2):
            self.assertEqual(identify_pages([png()]).duplicates, {})

    @patch.dict("os.environ", {"GEMINI_MODEL": "gemini-test"})
    async def test_worker_maps_fields_and_lines_to_first_original(self):
        packet = {
            "pages": [
                dict(page_number=1, document_type="id"),
                dict(page_number=2, document_type="bill", total_billed=200),
                dict(page_number=3, document_type="discharge", patient_name="Example"),
            ],
            "lines": [dict(page=2, amount=100, description=x) for x in ("Room", "Nursing")],
        }

        def respond(request):
            parts = json.loads(request.content)["contents"][0]["parts"]
            self.assertEqual(len(parts), 4)
            content = {"parts": [{"text": json.dumps(packet)}]}
            return httpx.Response(
                200, json={"candidates": [{"content": content}], "usageMetadata": {}}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            result, _, mapping = await extract_unique(
                client, "fake", [png(), png(), png(1), png(2), png(1)]
            )
        self.assertEqual(mapping.summary()["unique_pages"], 3)
        self.assertEqual([p.page_number for p in result.pages], [1, 2, 3, 4, 5])
        self.assertEqual([p.duplicate_of for p in result.pages], [None, 1, None, None, 3])
        self.assertEqual(result.sources["total_billed"], 3)
        self.assertEqual(result.sources["patient_name"], 4)
        self.assertEqual([line.page for line in result.lines], [3, 3])
        checks = reconcile(
            result, Policy.model_construct(member_name="Example", date_of_birth=date(1980, 1, 1))
        )
        self.assertEqual(checks["line_total"], "200")
        self.assertEqual(checks["fraud_flags"], [])
