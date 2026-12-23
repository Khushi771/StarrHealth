"""Score selected fields and, when available, final claim decisions."""

from collections import Counter
from decimal import Decimal, InvalidOperation
from math import ceil
from statistics import median

from evaluations.dataset import FIELDS
from evaluations.gemini_score import matches

DECISIONS = ("approve", "partial", "reject", "query")


def money(value):
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def field_metrics(tp, fp, fn):
    def ratio(a, b):
        return a / b if b else 0

    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
    )


def latency(values):
    if not values:
        return None
    return {
        "samples": len(values),
        "p50": median(values),
        "p95": sorted(values)[ceil(0.95 * len(values)) - 1],
    }


def evaluate(gold, predictions, *, adjudicated=False):
    """Missing predictions remain in the denominator. All gold fields are populated."""
    counts = {field: Counter() for field in FIELDS}
    matrix = {label: Counter() for label in DECISIONS}
    errors = []
    cases = []
    for expected in gold:
        key = expected["claim_id"]
        result = predictions.get(key) or {}
        fields = result.get("fields") or {}
        case = {"claim_id": key, "missing": [], "wrong": []}
        for field in FIELDS:
            value = fields.get(field)
            if value is None or value == "":
                case["missing"].append(field)
                counts[field]["fn"] += 1
                continue
            valid = money(value) is not None if field == "total_billed" else isinstance(value, str)
            if valid and matches(field, value, expected[field]):
                counts[field]["tp"] += 1
            else:
                case["wrong"].append(field)
                counts[field].update(["fp", "fn"])
        case["status"] = "ready" if result else "failed"
        if adjudicated:
            decision = result.get("decision")
            label = decision if decision in DECISIONS else "missing_or_invalid"
            matrix[expected["decision"]][label] += 1
            case["decision_correct"] = label == expected["decision"]
            amount = money(result.get("payable_amount"))
            if amount is not None:
                error = abs(amount - Decimal(str(expected["payable_amount"])))
                errors.append(error)
                case["absolute_error_inr"] = float(error)
            else:
                case["absolute_error_inr"] = None
        cases.append(case)

    metrics = {f: field_metrics(c["tp"], c["fp"], c["fn"]) for f, c in counts.items()}
    report = {
        "claims": len(gold),
        "failed": sum(c["status"] == "failed" for c in cases),
        "complete_matches": sum(not c["missing"] and not c["wrong"] for c in cases),
        "fields": metrics,
        "macro_f1": sum(m["f1"] for m in metrics.values()) / len(metrics),
        "adjudication": None,
        "cases": cases,
    }
    if adjudicated:
        report["adjudication"] = {
            "decision_accuracy": sum(c["decision_correct"] for c in cases) / len(cases),
            "confusion_matrix": matrix,
            "amounts_scored": len(errors),
            "exact_amounts": errors.count(0),
            "mae_inr": float(sum(errors) / len(errors)) if errors else None,
            "worst_error_inr": float(max(errors)) if errors else None,
        }
    return report
