"""Score the offline rules replay, retaining queries in the amount denominator."""

import json
from decimal import ROUND_HALF_UP, Decimal
from zipfile import ZipFile

from evaluations.cache import save_json
from evaluations.dataset import DATA, PACK
from evaluations.metrics import evaluate


def rounding_comparison(gold, predictions):
    """Compare rounding hypotheses offline. Never change the adjudication result."""
    counts = {"eligible": 0, "paise": 0, "whole_claim": 0, "prorated_lines": 0}
    for expected in gold:
        ruling = predictions[expected["claim_id"]]
        # Isolate room proration before any later caps or co-pay allocations.
        lines = ruling["lines"]
        if not any(Decimal(line["prorated"]) for line in lines):
            continue
        if any(
            Decimal(line[key]) for line in lines for key in ("sub_limit", "annual_limit", "copay")
        ):
            continue
        counts["eligible"] += 1
        target = Decimal(str(expected["payable_amount"]))
        payable = Decimal(ruling["payable_amount"])
        alternative = Decimal(0)
        for line in lines:
            value = Decimal(line["payable"])
            if Decimal(line["prorated"]) > 0:
                value = (Decimal(line["billed"]) * Decimal(ruling["room_factor"])).quantize(
                    Decimal(1), ROUND_HALF_UP
                )
            alternative += value
        counts["paise"] += payable == target
        counts["whole_claim"] += payable.quantize(Decimal(1), ROUND_HALF_UP) == target
        counts["prorated_lines"] += alternative == target
    return counts


def main():
    folder = DATA / "evaluations"
    predictions = json.loads((folder / "rules.json").read_text())
    with ZipFile(PACK) as archive:
        gold = json.loads(archive.read("gold_set_20.json"))
    scores = evaluate(gold, predictions, adjudicated=True)
    report = dict(scores["adjudication"])
    report["rounding_exact_matches"] = rounding_comparison(gold, predictions)
    print("Rounding comparison", report["rounding_exact_matches"])
    report["cases"] = [
        {k: case[k] for k in ("claim_id", "decision_correct", "absolute_error_inr")}
        for case in scores["cases"]
    ]
    save_json(folder / "rules-score.json", report)
    print(json.dumps(scores["adjudication"], indent=2))


if __name__ == "__main__":
    main()
