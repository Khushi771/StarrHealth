import json
from decimal import Decimal

import httpx

from app.core.gemini import page_payload, worker_settings
from app.core.gemini_constants import GEMINI_URL
from app.schemas.claim import Extraction, PageExtraction


async def extract(http: httpx.AsyncClient, key: str, pages: list[bytes]) -> tuple[Extraction, dict]:
    settings = worker_settings()
    response = await http.post(
        GEMINI_URL.format(model=settings.model),
        headers={"x-goog-api-key": key},
        json=page_payload(pages),
        timeout=settings.timeout_seconds,
    )
    response.raise_for_status()
    body = response.json()
    text = body["candidates"][0]["content"]["parts"][-1]["text"]
    packet = PageExtraction.model_validate(json.loads(text, parse_float=Decimal))
    result = packet.consolidate(len(pages))
    result.validate_pages(len(pages))
    return result, body["usageMetadata"]


def reconcile(result: Extraction) -> dict:
    flags = []
    if (
        result.admission_date
        and result.discharge_date
        and result.discharge_date < result.admission_date
    ):
        flags.append("impossible_dates")
    total = None
    if result.lines and all(line.amount is not None for line in result.lines):
        total = sum(line.amount for line in result.lines)
        if result.total_billed is not None and total != result.total_billed:
            flags.append("total_mismatch")
    return {"line_total": str(total) if total is not None else None, "fraud_flags": flags}
