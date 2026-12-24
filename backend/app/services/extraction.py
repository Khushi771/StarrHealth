import asyncio
import json
from decimal import Decimal

import httpx

from app.core.gemini import page_payload, worker_settings
from app.core.gemini_constants import GEMINI_URL
from app.schemas.claim import Extraction, PageExtraction
from app.services.deduplication import PageMap, identify_pages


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


def restore_sources(result: Extraction, mapping: PageMap) -> Extraction:
    """Expand observations to the original packet, without duplicating any charges."""
    originals = mapping.originals
    by_number = {}
    for number, page in zip(originals, result.pages, strict=True):
        by_number[number] = page.model_copy(update={"page_number": number, "duplicate_of": None})
    for number, first in mapping.duplicates.items():
        by_number[number] = by_number[first].model_copy(
            update={"page_number": number, "duplicate_of": first}
        )
    pages = [by_number[number] for number in sorted(by_number)]
    sources = {field: originals[n - 1] if n else None for field, n in result.sources.items()}
    lines = [line.model_copy(update={"page": originals[line.page - 1]}) for line in result.lines]
    return result.model_copy(update={"pages": pages, "sources": sources, "lines": lines})


async def extract_unique(
    http: httpx.AsyncClient, key: str, pages: list[bytes]
) -> tuple[Extraction, dict, PageMap]:
    mapping = await asyncio.to_thread(identify_pages, pages)
    unique = [pages[number - 1] for number in mapping.originals]
    result, usage = await extract(http, key, unique)
    return restore_sources(result, mapping), usage, mapping
