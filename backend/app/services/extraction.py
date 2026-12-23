import json
from decimal import Decimal

import httpx

from app.core.gemini import MODEL, URL, payload
from app.schemas.claim import Extraction


async def extract(http: httpx.AsyncClient, key: str, pages: list[bytes]) -> tuple[Extraction, dict]:
    response = await http.post(
        URL.format(model=MODEL), headers={"x-goog-api-key": key}, json=payload(pages), timeout=90
    )
    response.raise_for_status()
    body = response.json()
    text = body["candidates"][0]["content"]["parts"][-1]["text"]
    result = Extraction.model_validate(json.loads(text, parse_float=Decimal))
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
