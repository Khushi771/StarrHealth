"""Synthetic interpretation checks. Run in the worker container with the PDF mount."""

import asyncio
import os

import httpx

from app.core.gemini import worker_settings
from app.core.policy_rules import PLANS
from app.services.clauses import interpret, request_data, verify
from app.services.wordings import registry

# Expected terms are scorer-only and never included with their observations.
EXAMPLES = [
    ("line:1", "Diet for the patient's attendant", "5.1", "diet charges for attendant"),
    ("line:2", "Patient's own dinner", None, None),
    ("line:3", "Surgical hand gloves", "5.1", "gloves"),
    ("line:4", "Diagnostic laboratory tests", "2.1", "diagnostics"),
    ("line:5", "Miscellaneous service", None, None),
    ("line:6", "Admission welcome kit", "5.1", "admission kit"),
    ("procedure", "Phacoemulsification with intraocular lens", "4.3", "Cataract surgery"),
    ("diagnosis", "Renal calculi", "3.2", "kidney stones"),
]


async def main():
    clauses = registry("SMART", PLANS["SMART"].sha256)
    items = {
        key: dict(
            text=text,
            page=1,
            allowed=["2.1", "5.1"] if key.startswith("line:") else ["3.2", "4.3", "5.2"],
        )
        for key, text, _, _ in EXAMPLES
    }
    async with httpx.AsyncClient() as http:
        text, usage = await interpret(
            http, os.environ["GEMINI_KEY"], worker_settings().model, request_data(items, clauses)
        )
    links = {x["observation"]: x for x in verify(text, items, clauses)}
    hits = 0
    for key, _, expected, term in EXAMPLES:
        actual = links[key]
        correct = (actual.get("clause"), actual.get("quote")) == (expected, term)
        hits += correct
        print(key, actual["status"], actual.get("clause"), actual.get("quote"), correct)
    print("Matches", hits, "of", len(EXAMPLES), "Tokens", usage.get("totalTokenCount"))


if __name__ == "__main__":
    asyncio.run(main())
