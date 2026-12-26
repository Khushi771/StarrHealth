"""Run an offline extraction replay or evaluate the claims API."""

import argparse
import hashlib
import json
import subprocess
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from evaluations.cache import save_json
from evaluations.dataset import PACK, cohort
from evaluations.gemini_run import MODEL, OUTPUT
from evaluations.gemini_score import INPUT_RATE, OUTPUT_RATE
from evaluations.hook import run_live
from evaluations.metrics import evaluate, latency, money


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(index):
    predictions, seconds, costs, hashes = {}, {}, {}, {}
    for item in index:
        key = item["claim_id"]
        path = OUTPUT / f"{key}.json"
        if not path.exists():
            continue
        record = json.loads(path.read_text())
        if record["files"] != item["files"] or record["version"] != MODEL:
            raise ValueError(f"Unexpected page order or model for {key}")
        hashes[key] = digest(path)
        predictions[key] = {"fields": record["result"]}
        seconds[key] = record["seconds"]
        usage = record["usage"]
        output = usage["candidatesTokenCount"] + usage.get("thoughtsTokenCount", 0)
        costs[key] = (usage["promptTokenCount"] * INPUT_RATE + output * OUTPUT_RATE) / 1_000_000
    if not predictions:
        raise SystemExit("No cached Flash-Lite results. See README for benchmark setup.")
    return predictions, seconds, costs, hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", default="gold_set_20.json", help="Gold JSON or member of the synthetic pack"
    )
    parser.add_argument("--endpoint", help="Live API base URL")
    parser.add_argument("--inputs", type=Path, help="Private URL and network manifest")
    parser.add_argument("--rules-version", help="Declared live deployment version")
    parser.add_argument("--inr-per-usd", type=Decimal, help="Explicit conversion rate for replay")
    args = parser.parse_args()
    if any((args.endpoint, args.inputs, args.rules_version)) and not all(
        (args.endpoint, args.inputs, args.rules_version)
    ):
        parser.error("Live runs require --endpoint, --inputs and --rules-version together")
    if args.inr_per_usd is not None and (args.endpoint or not money(args.inr_per_usd)):
        parser.error("Use a positive conversion rate for offline replay only")

    started = datetime.now(UTC)
    with zipfile.ZipFile(PACK) as archive:
        index = cohort(archive)
        path = Path(args.dataset)
        labels = path.read_bytes() if path.is_file() else archive.read(args.dataset)
        gold = json.loads(labels)
    if sorted(g["claim_id"] for g in gold) != sorted(row["claim_id"] for row in index):
        parser.error("Expected the same 20 unique claim IDs as the benchmark")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    manifest = {
        "started_utc": started.isoformat(),
        "commit": commit or None,
        "scorer_sha256": {p.name: digest(p) for p in sorted(Path("evaluations").glob("*.py"))},
        "pack_sha256": digest(PACK),
        "gold_sha256": hashlib.sha256(labels).hexdigest(),
        "mode": "live" if args.endpoint else "cached_extraction",
    }
    failures = {}
    costs = {}
    if args.endpoint:
        manifest.update(inputs_sha256=digest(args.inputs), rules_version=args.rules_version)
        predictions, seconds, failures = run_live(
            args.endpoint, index, json.loads(args.inputs.read_text())
        )
    else:
        predictions, seconds, costs, hashes = replay(index)
        manifest.update(
            model=MODEL,
            cache_sha256=hashes,
            usd_per_million={"input": INPUT_RATE, "output": OUTPUT_RATE},
            inr_per_usd=str(args.inr_per_usd) if args.inr_per_usd else None,
        )

    report = evaluate(gold, predictions, adjudicated=bool(args.endpoint))
    report["manifest"] = manifest
    report["seconds"] = {"end_to_end" if args.endpoint else "extraction": latency(seconds.values())}
    report["estimated_usd"] = round(sum(costs.values()), 8) if costs else None
    report["mean_inr_per_claim"] = None
    if args.inr_per_usd:
        report["mean_inr_per_claim"] = (
            float(args.inr_per_usd) * report["estimated_usd"] / len(costs)
        )
    for case in report["cases"]:
        key = case["claim_id"]
        case.update(seconds=seconds.get(key), estimated_usd=costs.get(key))
        if key in failures:
            case["failure"] = failures[key]
        if key in costs and args.inr_per_usd:
            case["estimated_inr"] = costs[key] * float(args.inr_per_usd)

    directory = Path("data/evaluations")
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / started.strftime("%Y%m%dT%H%M%S%fZ.json")
    save_json(destination, report)
    for field, values in report["fields"].items():
        print(f"{field:20} F1 {values['f1']:.2%}")
    print(
        f"Macro F1 {report['macro_f1']:.2%} | complete {report['complete_matches']}/{len(gold)} | failed {report['failed']}"
    )
    print("Adjudication", report["adjudication"] or "unavailable in extraction replay")
    print(destination)
    if report["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
