"""Run inside the worker image with the saved batch mounted read-only at /batch."""

import json
from decimal import Decimal
from pathlib import Path

from app.schemas.claim import Extraction
from app.schemas.policy import Policy
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate


def replay(result):
    packet = Extraction.model_validate(result["extraction"])
    policy = Policy.model_validate(result["policy"])
    checks = reconcile(packet, policy)
    if result["duplicate_bills"]:
        checks["fraud_flags"].append("duplicate_bill")
    output = adjudicate(packet, policy, checks)
    assert sum(Decimal(row["payable"]) for row in output["lines"]) == Decimal(
        output["payable_amount"]
    )
    return output


if __name__ == "__main__":
    records = {}
    for path in sorted(Path("/batch").glob("CLM*.json")):
        records[path.stem] = replay(json.loads(path.read_text())["job"]["result"])
    if len(records) != 60:
        raise ValueError("Expected all 60 claims")
    print(json.dumps(records))
