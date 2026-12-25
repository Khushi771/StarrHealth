"""Build a plan-scoped clause registry from a byte-pinned policy PDF."""

import os
import re
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import pymupdf

from app.core.clause_constants import CLAUSE_IDS, TERMS
from app.core.policy_rules import PLANS


def parse_page(text):
    # Numbered headings start their own lines. Several clauses share one line.
    text = re.sub(r"(?m)^\d\. [^\n]*", "", text)
    text = " ".join(text.split())
    parts = re.split(r"(?:^|(?<= ))([1-7]\.\d) (?=[A-Z])", text)
    if tuple(parts[1::2]) != CLAUSE_IDS:
        raise ValueError("Unexpected policy sections")
    clauses = dict(zip(parts[1::2], (part.strip() for part in parts[2::2]), strict=True))
    if any(term not in clauses[key] for key, terms in TERMS.items() for term in terms):
        raise ValueError("Unverified interpretation vocabulary")
    return clauses


@lru_cache(maxsize=3)
def parse_pdf(raw, digest):
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Policy hash mismatch")
    with pymupdf.open(stream=raw, filetype="pdf") as document:
        if len(document) != 1:
            raise ValueError("Unexpected policy pagination")
        return parse_page(document[0].get_text())


def registry(plan, digest):
    if plan not in PLANS or PLANS[plan].sha256 != digest:
        raise ValueError("Policy version mismatch")
    path = Path(os.getenv("POLICY_DIR", "/policies")) / f"{plan.lower()}_policy_wording.pdf"
    return parse_pdf(path.read_bytes(), digest)
