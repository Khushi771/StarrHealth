"""Officer actions on saved evidence. Never submit to the core or call an LLM."""

import asyncio
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from pydantic import ValidationError

from app.db.claims import register_bills
from app.schemas.claim import EligibilityFact, PageExtraction
from app.schemas.policy import Policy
from app.schemas.review import Approve, Correct
from app.services.clauses import citations
from app.services.eligibility_facts import parse_fact
from app.services.fraud import fingerprints
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate
from app.services.rules.m7 import VERSION, hospital_network
from app.services.rules.money import money
from app.services.wordings import registry

PAGE_FIELDS = {
    "patient_name",
    "hospital_name",
    "bill_number",
    "admission_date",
    "discharge_date",
    "diagnosis",
    "procedure",
    "age",
    "total_billed",
    "room_type",
    "days",
    "daily_room_rent",
    "stay_label",
}
LINE_FIELDS = {"description", "amount", "category"}
BILL_KEYS = {"bill_number", "hospital_name", "total_billed", "discharge_date"}


def correct_eligibility(page, edit):
    fact = EligibilityFact(field=edit.field, value=edit.value, quote=edit.quote)
    try:
        parse_fact(fact)
    except (ValueError, InvalidOperation):
        raise HTTPException(422, "Invalid eligibility evidence") from None
    if [item for item in page.eligibility if item.field == edit.field] == [fact]:
        raise HTTPException(422, "Eligibility evidence unchanged")
    page.eligibility = [item for item in page.eligibility if item.field != edit.field] + [fact]


def correct(packet, changes):
    changed = []
    for edit in changes:
        page = edit.target != "line"
        rows = packet.pages if page else packet.lines
        if edit.index > len(rows) or (
            edit.target != "eligibility"
            and edit.field not in (PAGE_FIELDS if page else LINE_FIELDS)
        ):
            raise HTTPException(422, "Invalid correction target")
        row = rows[edit.index - 1]
        if page and row.duplicate_of:
            raise HTTPException(422, "Correct the original page instead of its duplicate")
        path = f"{edit.target}:{edit.index}.{edit.field}"
        if path in changed:
            raise HTTPException(422, "Repeated correction target")
        if edit.target == "eligibility":
            correct_eligibility(row, edit)
            changed.append(path)
            continue
        value = edit.value
        if edit.field in {"admission_date", "discharge_date"} and value is not None:
            if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
                raise HTTPException(422, "Use YYYY-MM-DD dates")
        if isinstance(value, str) and not 0 < len(value) <= 500:
            raise HTTPException(422, "Invalid correction value")
        try:
            updated = type(row).model_validate({**row.model_dump(), edit.field: value})
        except ValidationError:
            raise HTTPException(422, "Invalid correction value") from None
        parsed = getattr(updated, edit.field)
        if parsed == getattr(row, edit.field):
            raise HTTPException(422, "Correction does not change the value")
        if isinstance(parsed, Decimal) and (
            parsed < 0 or parsed >= 10**12 or parsed.as_tuple().exponent < -2
        ):
            raise HTTPException(422, "Expected nonnegative rupees with at most two decimal places")
        rows[edit.index - 1] = updated
        changed.append(path)
    for index, page in enumerate(packet.pages):
        if page.duplicate_of:
            packet.pages[index] = packet.pages[page.duplicate_of - 1].model_copy(
                update={"page_number": page.page_number, "duplicate_of": page.duplicate_of}
            )
    return changed


def price_with_citations(claim, policy, checks, network):
    if network is None:
        network = hospital_network(checks["reconciliation"]["fields"]["hospital_name"]["value"])
    ruling = adjudicate(claim, policy, checks, network=network)
    try:
        clauses = registry(ruling.get("plan"), ruling.get("wording_sha256"))
        evidence = dict(**citations(ruling, clauses), status="rules_only")
    except (ValueError, OSError):
        evidence = dict(status="unverified_wording", requires_review=True)
    return ruling, evidence


def preview(item, *, include_pending=False):
    """Price older extraction-only packets without creating an officer revision."""
    result = item.get("result") or {}
    review = result.get("review") or {}
    pending = review.get("action") == "request_evidence" and not review.get("decision")
    if review and not (include_pending and pending):
        return None
    if item["status"] != "ready" or result.get("adjudication"):
        return None
    try:
        claim = PageExtraction.model_validate(result.get("extraction")).consolidate(
            len(item["pages"])
        )
        policy = Policy.model_validate(result.get("policy"))
        checks = reconcile(claim, policy)
        checks["fraud_flags"] = sorted(set(checks["fraud_flags"]) | set(item["fraud_flags"]))
        if pending:
            checks["reconciliation"]["requires_review"] = True
        ruling, evidence = price_with_citations(claim, policy, checks, item["network"])
    except (ValueError, ArithmeticError):
        return None
    return dict(adjudication=ruling, policy_evidence=evidence, **checks)


async def recalculate(conn, row, result, action):
    packet = PageExtraction.model_validate(result["extraction"])
    policy = Policy.model_validate(result["policy"])
    edits = action.changes if isinstance(action, Correct) else []
    changed = correct(packet, edits)
    claim = packet.consolidate(len(packet.pages))
    checks = reconcile(claim, policy)
    matches = result.get("duplicate_bills", [])
    if any(
        edit.field in BILL_KEYS and packet.pages[edit.index - 1].document_type == "bill"
        for edit in edits
    ):
        images = await conn.fetchval(
            "SELECT pages FROM claim_jobs WHERE claim_id=$1", row["claim_id"]
        )
        keys = await asyncio.to_thread(fingerprints, claim.model_dump(mode="json")["pages"], images)
        await conn.execute(
            "DELETE FROM bill_fingerprints WHERE claim_id=$1 AND kind='hospital_bill'",
            row["claim_id"],
        )
        matches = await register_bills(conn, row["claim_id"], keys)
    if matches:
        checks["fraud_flags"].append("duplicate_bill")
        checks["reconciliation"]["requires_review"] = True
    ruling, evidence = price_with_citations(claim, policy, checks, row["network"])
    result.update(
        **checks,
        extraction=claim.model_dump(mode="json"),
        adjudication=ruling,
        duplicate_bills=matches,
        policy_evidence=evidence,
    )
    return changed


def final_values(result, action):
    ruling = result.get("adjudication")
    if not ruling or not ruling.get("plan"):
        raise HTTPException(409, "A valid recommendation is required")
    if isinstance(action, Approve):
        if ruling["decision"] == "query" or ruling.get("review") or result.get("fraud_flags"):
            raise HTTPException(409, "Resolve outstanding checks or provide a reasoned override")
        decision = ruling["decision"]
        amount = Decimal(ruling["payable_amount"])
    else:
        decision = action.decision
        amount = action.payable_amount
        if decision == ruling["decision"] and amount == Decimal(ruling["payable_amount"]):
            raise HTTPException(422, "Use approve to accept the existing recommendation")
    if ruling["version"] == VERSION and ruling.get("network") is None and amount:
        raise HTTPException(409, "Confirm hospital network before authorizing payment")
    billed = result["extraction"].get("total_billed")
    if decision == "reject":
        if amount:
            raise HTTPException(422, "Rejection requires zero payment")
    else:
        if billed is None or not 0 < amount <= min(
            Decimal(billed), Decimal(result["policy"]["sum_insured"])
        ):
            raise HTTPException(
                422, "Payment must be positive and within billed and insured amounts"
            )
        if (decision == "approve") != (amount == Decimal(billed)):
            raise HTTPException(
                422, "Full payment requires approve and reduced payment requires partial"
            )
    return dict(decision=decision, payable_amount=str(money(amount)))
