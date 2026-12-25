"""Offline evaluation of local pipeline results. No gold fields enter the worker."""

import json
from collections import Counter, defaultdict
from decimal import Decimal
from zipfile import ZipFile

from evaluations.batch import OUTPUT
from evaluations.cache import save_json
from evaluations.dataset import LINES, PACK
from evaluations.gemini_score import INPUT_RATE, OUTPUT_RATE
from evaluations.metrics import evaluate, latency

INR_PER_USD = 90  # Illustrative conversion, consistent with the offline benchmark.
FLAGS = ("duplicate_bill", "impossible_dates", "total_mismatch", "name_age_mismatch")
# Only these two positive signals are explicitly identified by the gold reasons.
KNOWN = {"CLM008": "total_mismatch", "CLM016": "impossible_dates"}


def age_only(report):
    if "age" not in report["conflicts"] or "patient_name" in report["conflicts"]:
        return False
    age = report["fields"]["age"]
    observed = {item["value"] for item in age["evidence"] if item["comparison"] != "derived"}
    return len(observed) == 1 and abs(observed.pop() - age["value"]) == 1


def summarize(records, gold):
    predictions = {}
    flagged = {flag: [] for flag in FLAGS}
    timings = defaultdict(list)
    failures, retries, age_deltas, reviews = [], [], [], []
    input_tokens = output_tokens = pages = unique = 0
    versions = set()
    for key, record in sorted(records.items()):
        job = record["job"]
        if job["status"] != "ready":
            failures.append(key)
            continue
        result = job["result"]
        if result["model"] != "gemini-3.1-flash-lite":
            raise ValueError("Check rates for this model")
        versions.add(result["extraction_version"])
        predictions[key] = {"fields": result["extraction"]}
        pages += result["deduplication"]["input_pages"]
        unique += result["deduplication"]["unique_pages"]
        if result["reconciliation"]["requires_review"]:
            reviews.append(key)
        if age_only(result["reconciliation"]):
            age_deltas.append(key)
        for flag in result["fraud_flags"]:
            flagged[flag].append(key)
        timings["end_to_end"].append(record["seconds"])
        if job["attempts"] > 1:
            retries.append(key)
        else:
            for step, seconds in result["step_seconds"].items():
                timings[step].append(seconds)
        usage = result["usage"]
        input_tokens += usage["promptTokenCount"]
        output_tokens += usage["candidatesTokenCount"] + usage.get("thoughtsTokenCount", 0)
    if len(versions) != 1:
        raise ValueError("Expected one extraction version")
    cost = (input_tokens * INPUT_RATE + output_tokens * OUTPUT_RATE) / 1_000_000
    return dict(
        ready=len(predictions),
        failures=failures,
        retries=retries,
        pages=pages,
        unique=unique,
        version=versions.pop(),
        extraction=evaluate(gold, predictions),
        flags=flagged,
        flagged_claims=len(set().union(*flagged.values())),
        known_positive_hits={key: key in flagged[flag] for key, flag in KNOWN.items()},
        one_year_age_only=age_deltas,
        review=reviews,
        seconds={name: latency(values) for name, values in timings.items()},
        cost=dict(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            usd=cost,
            inr=cost * INR_PER_USD,
            inr_per_ready=cost * INR_PER_USD / len(predictions),
        ),
    )


def sample_lines(records):
    """Compare page-local amount multisets against three manually transcribed bills."""
    matched = predicted = 0
    for (key, filename), expected in LINES.items():
        job = records[key]["job"]
        if job["status"] != "ready":
            continue
        pages = [source["file"] for source in job["pages"]]
        page = pages.index(filename) + 1
        lines = [line for line in job["result"]["extraction"]["lines"] if line["page"] == page]
        amounts = Counter(
            Decimal(str(line["amount"])) for line in lines if line["amount"] is not None
        )
        matched += sum((amounts & Counter(expected)).values())
        predicted += len(lines)
    return dict(matched=matched, predicted=predicted, expected=sum(map(len, LINES.values())))


def main():
    with ZipFile(PACK) as archive:
        index = json.loads(archive.read("claims_index.json"))
        gold = json.loads(archive.read("gold_set_20.json"))
    records = {}
    for row in index:
        key = row["claim_id"]
        record = json.loads((OUTPUT / f"{key}.json").read_text())
        job = record["job"]
        if job["claim_id"] != f"day2-{key}" or (
            job["status"] == "ready"
            and job["result"]["policy"]["policy_number"] != row["policy_number"]
        ):
            raise ValueError(f"Claim or policy mismatch for {key}")
        records[key] = record
    report = summarize(records, gold)
    report["sample_lines"] = sample_lines(records)
    save_json(OUTPUT / "report.json", report)
    print(
        json.dumps(
            {
                **report,
                "extraction": {k: v for k, v in report["extraction"].items() if k != "cases"},
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
