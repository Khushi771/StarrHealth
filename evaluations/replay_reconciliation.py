"""Replay saved packets inside the backend image. No provider or database calls."""

import json
from pathlib import Path

from app.schemas.claim import Extraction
from app.schemas.policy import Policy
from app.services.reconciliation import reconcile


def replay(result):
    extraction = Extraction.model_validate(result["extraction"])
    checks = reconcile(extraction, Policy.model_validate(result["policy"]))
    report = checks["reconciliation"]
    if result["duplicate_bills"]:
        checks["fraud_flags"].append("duplicate_bill")
        report["requires_review"] = True
    return dict(
        fields={name: field["value"] for name, field in report["fields"].items()},
        fraud_flags=checks["fraud_flags"],
        review=report["requires_review"],
    )


if __name__ == "__main__":
    records = {}
    for path in sorted(Path("/batch").glob("CLM*.json")):
        records[path.stem] = replay(json.loads(path.read_text())["job"]["result"])
    if len(records) != 60:
        raise ValueError("Expected 60 completed claims")
    print(json.dumps(records))
