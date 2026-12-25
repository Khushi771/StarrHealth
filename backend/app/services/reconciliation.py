"""Compare independent page evidence without changing what the documents say."""

import unicodedata
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher

from fastapi.encoders import jsonable_encoder

from app.core.gemini_constants import FIELDS
from app.core.reconciliation_constants import (
    AGE_TOLERANCE_YEARS,
    IDENTITY_FIELDS,
    MIN_AGE_DOCUMENT_TYPES,
    NAME_SIMILARITY_THRESHOLD,
    REVIEW_FIELDS,
)
from app.schemas.claim import Extraction, comparable_source, preferred_document, select_page
from app.schemas.policy import Policy
from app.services.diagnosis import resolve_diagnosis, split_diagnosis
from app.services.eligibility_facts import resolve_eligibility


def normalized(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    # Preserve combining marks in names written in Indian scripts.
    cleaned = "".join(
        char if char.isalnum() or unicodedata.category(char).startswith("M") else " "
        for char in text
    )
    return " ".join(cleaned.split())


def compare_names(left: str, right: str) -> str:
    a, b = normalized(left), normalized(right)
    if not a or not b:
        return "uncertain"
    left_words, right_words = a.split(), b.split()
    if sorted(left_words) == sorted(right_words):
        return "match"
    initials = len(left_words) == len(right_words) and all(
        x == y or (min(len(x), len(y)) == 1 and x[0] == y[0])
        for x, y in zip(left_words, right_words, strict=True)
    )
    if (
        initials
        or not (a.isascii() and b.isascii())
        or SequenceMatcher(None, a, b).ratio() >= NAME_SIMILARITY_THRESHOLD
    ):
        return "uncertain"
    return "conflict"


def compare(field, selected, observed):
    if field == "patient_name":
        return compare_names(selected, observed)
    if field == "diagnosis":
        selected, _ = split_diagnosis(selected)
        observed, _ = split_diagnosis(observed)
    if isinstance(selected, str):
        selected, observed = normalized(selected), normalized(observed)
    return "match" if selected == observed else "conflict"


def age_at(birth: date, admission: date) -> int:
    return (
        admission.year - birth.year - ((admission.month, admission.day) < (birth.month, birth.day))
    )


def field_status(selected, evidence: list[dict]) -> str:
    if selected is None:
        return "missing"
    comparisons = [item["comparison"] for item in evidence if item["comparison"] != "context"]
    if "conflict" in comparisons:
        return "conflict"
    if "uncertain" in comparisons:
        return "uncertain"
    return "single_source" if len(comparisons) == 1 else "consistent"


def corroborated_age(pages, policy_age, admission_age):
    """A birthday can separate reported age from age on the admission date."""
    return (
        policy_age is not None
        and abs(policy_age - admission_age) == AGE_TOLERANCE_YEARS
        and len({page.document_type for page in pages}) >= MIN_AGE_DOCUMENT_TYPES
        and all(page.age == policy_age for page in pages)
    )


def resolve(field: str, result: Extraction, policy: Policy) -> dict:
    pages = [p for p in result.pages if p.duplicate_of is None and getattr(p, field) is not None]
    preferred = preferred_document(field)
    source = select_page(pages, field)
    selected = getattr(source, field, None)
    reason = "missing"
    if source:
        reason = "preferred_document" if source.document_type == preferred else "first_available"
    if field == "age" and result.admission_date and policy.date_of_birth <= result.admission_date:
        selected = age_at(policy.date_of_birth, result.admission_date)
        source = None
        reason = "policy_dob_at_admission"

    evidence = []
    for page in pages:
        value = getattr(page, field)
        evidence.append(
            dict(
                page=page.page_number,
                source=page.document_type,
                value=value,
                comparison=compare(field, selected, value)
                if comparable_source(page, field)
                else "context",
            )
        )
    if field == "patient_name":
        evidence.append(
            dict(
                page=None,
                source="policy.member_name",
                value=policy.member_name,
                comparison=compare_names(selected, policy.member_name)
                if selected
                else "unverified",
            )
        )
    if reason == "policy_dob_at_admission":
        policy_age = getattr(policy, "age", None)
        if corroborated_age(pages, policy_age, selected):
            for item in evidence:
                item["comparison"] = "within_tolerance"
            evidence.append(
                dict(
                    page=None, source="policy.age", value=policy_age, comparison="within_tolerance"
                )
            )
        evidence.append(
            dict(
                page=result.sources.get("admission_date"),
                source="policy.date_of_birth",
                value=policy.date_of_birth,
                comparison="derived",
            )
        )
    return dict(
        value=selected,
        page=source.page_number if source else None,
        reason=reason,
        status=field_status(selected, evidence),
        evidence=evidence,
    )


def bill_totals(result: Extraction) -> tuple[Decimal | None, Decimal | None]:
    """Return the line sum and signed discrepancy only when the amounts are available."""
    if not result.lines or any(line.amount is None for line in result.lines):
        return None, None
    total = sum(line.amount for line in result.lines)
    difference = None if result.total_billed is None else result.total_billed - total
    return total, difference


def reconcile(result: Extraction, policy: Policy) -> dict:
    fields = {field: resolve(field, result, policy) for field in REVIEW_FIELDS}
    fields["diagnosis"] = resolve_diagnosis(fields["diagnosis"])
    conflicts = [f for f, v in fields.items() if v["status"] == "conflict"]
    uncertain = [f for f, v in fields.items() if v["status"] == "uncertain"]
    missing = [f for f in FIELDS if fields[f]["status"] == "missing"]
    flags = []
    impossible = [
        p.page_number
        for p in result.pages
        if p.duplicate_of is None
        and p.admission_date
        and p.discharge_date
        and p.discharge_date < p.admission_date
    ]
    if impossible or (
        result.admission_date
        and result.discharge_date
        and result.discharge_date < result.admission_date
    ):
        flags.append("impossible_dates")
    if IDENTITY_FIELDS.intersection(conflicts):
        flags.append("name_age_mismatch")

    total, difference = bill_totals(result)
    if difference:
        flags.append("total_mismatch")
    supplemental = resolve_eligibility(result)
    review = bool(
        supplemental["unresolved"] or conflicts or uncertain or missing or flags or total is None
    )
    report = dict(
        eligibility=supplemental,
        fields=fields,
        conflicts=conflicts,
        uncertain=uncertain,
        missing_required=missing,
        impossible_date_pages=impossible,
        billed_minus_lines=difference,
        requires_review=review,
    )
    return dict(
        line_total=str(total) if total is not None else None,
        fraud_flags=flags,
        reconciliation=jsonable_encoder(report, custom_encoder={Decimal: str}),
    )
