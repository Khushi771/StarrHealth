"""One optional live synthetic extraction using generated document text."""

import asyncio
import os

import httpx
import pymupdf

from app.services.extraction import extract_unique
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate
from tests.test_m7 import packet


def page(text):
    with pymupdf.open() as doc:
        sheet = doc.new_page()
        sheet.insert_text((42, 72), text, fontsize=14)
        return sheet.get_pixmap().tobytes("png")


async def main():
    images = [
        page("""FINAL HOSPITAL BILL
Patient: Test
Admission: 01 May 2026
Discharge: 02 May 2026
Medicines INR 50000
Total INR 50000"""),
        page("""DISCHARGE SUMMARY
Patient: Test
Diagnosis: Fever
Admission: 01 May 2026 at 16:00
Discharge: 02 May 2026 at 09:00
Illness onset: 29 April 2026
Accident related: No"""),
    ]
    async with httpx.AsyncClient() as http:
        claim, _, _ = await extract_unique(http, os.environ["GEMINI_KEY"], images)
    _, policy = packet()
    checks = reconcile(claim, policy)
    facts = checks["reconciliation"]["eligibility"]
    print(facts)
    result = adjudicate(claim, policy, checks)
    print(result["decision"], result["review"])
    assert facts["values"]["stay_hours"] == "17"
    assert facts["values"]["illness_onset"] == "2026-04-29"
    assert facts["values"]["accident"] is False
    assert result["decision"] == "query"


if __name__ == "__main__":
    asyncio.run(main())
