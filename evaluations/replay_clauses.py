"""Offline rule citation audit. Optional live interpretation of one synthetic packet."""

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock

import httpx

from app.services.checkpoints import process
from app.services.clauses import citations
from app.services.wordings import registry


def audit():
    rules = json.loads(Path("/reports/rules-m7.json").read_text())
    count = 0
    for ruling in rules.values():
        clauses = registry(ruling["plan"], ruling["wording_sha256"])
        report = citations(ruling, clauses)
        for index, row in enumerate(ruling["lines"], 1):
            keys = report["line_clauses"][f"line:{index}"]
            assert keys and all(report["clauses"][key] in clauses.values() for key in keys)
            assert len(keys) == len(row["reasons"])
            count += 1
    print("Cited claims", len(rules), "lines", count)


async def live():
    result = json.loads(Path("/reports/day2/CLM012.json").read_text())["job"]["result"]
    extraction = {
        key: result[key]
        for key in ("extraction", "model", "extraction_version", "usage", "deduplication")
    }
    job = dict(
        claim_id="synthetic",
        attempts=1,
        checkpoints=dict(policy=result["policy"], extraction=extraction),
    )
    async with httpx.AsyncClient() as http:
        output = await process(AsyncMock(), job, None, http, os.environ["GEMINI_KEY"])
    report = output["policy_evidence"]
    print(report["status"], output["adjudication"]["payable_amount"], report.get("findings"))
    assert report["status"] == "complete"


if __name__ == "__main__":
    audit()
    if os.environ.get("LIVE_CLAUSE_EXAMPLE") == "1":
        asyncio.run(live())
