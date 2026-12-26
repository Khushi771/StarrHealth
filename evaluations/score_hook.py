"""Validate the complete hook replay, then score only the labelled claims."""

import argparse
import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from evaluations.cache import save_json
from evaluations.dataset import DATA, PACK
from evaluations.hook import validate_result
from evaluations.metrics import evaluate


def score(path):
    with ZipFile(PACK) as archive:
        expected = [row["claim_id"] for row in json.loads(archive.read("claims_index.json"))]
        gold = json.loads(archive.read("gold_set_20.json"))
    records = [json.loads(line) for line in path.read_text().splitlines()]
    if [key for key, _ in records] != expected:
        raise ValueError("Expected one result per claim in index order")
    predictions = {key: validate_result(result) for key, result in records}
    report = evaluate(gold, predictions, adjudicated=True)
    report["replay"] = {
        "network": True,
        "validated": len(records),
        "claim_types": Counter(row["claim_type"] for _, row in records),
        "flag_counts": Counter(flag for _, row in records for flag in row["fraud_flags"]),
        "flagged_claims": sum(bool(row["fraud_flags"]) for _, row in records),
    }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    report = score(parser.parse_args().results)
    save_json(DATA / "evaluations/hook-score.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, indent=2))
