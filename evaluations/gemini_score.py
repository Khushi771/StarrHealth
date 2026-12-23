"""Offline scoring for Gemini 3.1 Flash-Lite. Never send gold answers to a model."""

import json
import math
import re
import statistics
import zipfile
from collections import Counter, defaultdict
from decimal import Decimal

from evaluations.dataset import FIELDS, PACK, cohort
from evaluations.gemini_run import MODEL, OUTPUT

# Manually transcribed line amounts from three synthetic bills, excluding totals.
LINES = {
    ("CLM001", "scan_01.pdf"): [30000, 4800, 7200, 5300, 2800, 1200, 400, 250],
    ("CLM002", "scan_04.pdf"): [10800, 1600, 2400, 4500, 7000, 3600, 1200, 1200, 600],
    ("CLM003", "scan_03.pdf"): [108000, 4800, 7200, 11100, 4800, 1200, 1200, 400, 600],
}


# USD per million tokens, standard tier.
INPUT_RATE = 0.25
OUTPUT_RATE = 1.50


def matches(field, actual, expected):
    if actual is None:
        return False
    if field == "total_billed":
        return Decimal(str(actual)) == Decimal(str(expected))
    if field.endswith("_date"):
        return actual == expected
    return re.findall(r"\w+", actual.casefold()) == re.findall(r"\w+", expected.casefold())


def line_hits(lines, page, expected):
    amounts = Counter(line["amount"] for line in lines if line["page"] == page)
    return sum((amounts & Counter(expected)).values())


def summarize(gold, records):
    counts = Counter()
    misses = defaultdict(list)
    for expected in gold:
        key = expected["claim_id"]
        record = records[key]
        result = record["result"]
        files = record["files"]
        correct = 0
        for field in FIELDS:
            hit = matches(field, result[field], expected[field])
            counts[field] += hit
            correct += hit
            if not hit:
                misses[key].append(field)
            source = result["sources"][field]
            counts["valid source indices"] += source is not None and 1 <= source <= len(files)
        counts["all field values"] += correct
        counts["complete claims"] += correct == len(FIELDS)
        for page, name in enumerate(files, 1):
            if (key, name) in LINES:
                counts["sample line amounts"] += line_hits(result["lines"], page, LINES[key, name])
        usage = record["usage"]
        counts["input"] += usage["promptTokenCount"]
        counts["output"] += usage["candidatesTokenCount"] + usage.get("thoughtsTokenCount", 0)
    return counts, misses


def timing(times):
    return f"{statistics.median(times):.2f} / {sorted(times)[math.ceil(0.95 * len(times)) - 1]:.2f}"


def main():
    with zipfile.ZipFile(PACK) as archive:
        gold = json.loads(archive.read("gold_set_20.json"))
        index = cohort(archive)
    records = {}
    for item in index:
        key = item["claim_id"]
        path = OUTPUT / f"{key}.json"
        if not path.exists():
            raise SystemExit(f"Incomplete {MODEL} run. Missing {key}.")
        record = json.loads(path.read_text())
        if record["files"] != item["files"]:
            raise ValueError("Page order changed")
        records[key] = record
    counts, misses = summarize(gold, records)
    print(f"| Measure | {MODEL} |")
    print("|---|---:|")
    for field in (*FIELDS, "all field values", "sample line amounts"):
        print(f"| {field} | {counts[field]} |")
    times = timing([r["seconds"] for r in records.values()])
    print(f"| Seconds per claim (median / p95) | {times} |")
    cost = (counts["input"] * INPUT_RATE + counts["output"] * OUTPUT_RATE) / 1_000_000
    print(
        f"\nGemini matched all five fields on {counts['complete claims']}/20 claims. "
        f"{counts['valid source indices']}/100 source indices were in range."
    )
    print(
        f"\n{counts['input']:,} input tokens and {counts['output']:,} output tokens. "
        f"Estimated standard cost ${cost:.4f} total, ${cost / len(gold):.5f} per claim."
    )
    for key, fields in misses.items():
        print(f"\n- {key} — {', '.join(fields)}")


if __name__ == "__main__":
    main()
