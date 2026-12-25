"""Normalize only explicit spelling aliases and parenthesized code suffixes."""

import re

from app.core.reconciliation_constants import DIAGNOSIS_ALIASES, DIAGNOSIS_CODE_SUFFIX


def split_diagnosis(text: str) -> tuple[str, str | None]:
    label = text.strip()
    code = None
    suffix = re.search(DIAGNOSIS_CODE_SUFFIX, label, re.IGNORECASE)
    if suffix and suffix.start() > 0:
        code = suffix.group(1).upper()
        label = label[: suffix.start()].strip()
    return DIAGNOSIS_ALIASES.get(label.casefold(), label), code


def resolve_diagnosis(field: dict) -> dict:
    if not field["value"]:
        return field
    raw = field["value"]
    label, code = split_diagnosis(raw)
    codes = set()
    for item in field["evidence"]:
        value, observed_code = split_diagnosis(item["value"])
        item.update(normalized_value=value, code=observed_code)
        if observed_code:
            codes.add(observed_code)
    if len(codes) > 1:
        field["status"] = "conflict"
    field.update(value=label, raw_value=raw, code=code)
    return field
