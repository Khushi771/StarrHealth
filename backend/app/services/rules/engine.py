"""Provisional inpatient benefits. No model calls or settlement side effects."""

import re
from decimal import Decimal

from fastapi.encoders import jsonable_encoder

from app.core.policy_rules import (
    ICU_ROOMS,
    NON_PAYABLE,
    NORMAL_ROOMS,
    PLANS,
    PRORATED,
    RULES_VERSION,
)
from app.services.reconciliation import age_at, normalized
from app.services.rules import m7
from app.services.rules.eligibility import Evidence, eligibility
from app.services.rules.money import allocate, money


def decision(payable, billed, review):
    if review or billed is None:
        return "query"
    if not payable:
        return "reject"
    return "approve" if payable == billed else "partial"


def room_factor(packet, plan, insured, review):
    rooms = [line for line in packet.lines if line.category == "room_rent"]
    if not rooms:
        return Decimal(1)
    if len(rooms) != 1:
        review.append("4.2 Allocate multiple room segments before proration")
        return Decimal(1)
    room = rooms[0]
    page = next((p for p in packet.pages if p.page_number == room.page), None)
    kind = normalized(page.room_type or "") if page else ""
    if (
        kind not in NORMAL_ROOMS | ICU_ROOMS
        or not page.daily_room_rent
        or page.daily_room_rent <= 0
    ):
        review.append("4.1 Verify room type and daily rate")
        return Decimal(1)
    if not page.days or page.daily_room_rent * page.days != room.amount:
        review.append("4.1 Reconcile daily rent, days and room charge")
        return Decimal(1)
    limit = plan.daily_limit(insured, kind in ICU_ROOMS)
    return min(Decimal(1), limit / page.daily_room_rent)


def price_lines(packet, factor, exclusion, review):
    rows, weights = [], []
    for line in packet.lines:
        billed = money(line.amount or 0)
        if line.amount is None or line.amount < 0 or billed != line.amount:
            review.append(f"2.1 Verify charge on page {line.page}")
            billed = max(billed, money(0))
        value = billed
        reasons = []
        description = normalized(line.description)
        if exclusion:
            value = Decimal(0)
            reasons.append(exclusion)
        elif any(f" {item} " in f" {description} " for item in NON_PAYABLE):
            value = Decimal(0)
            reasons.append("5.1 Non-payable item")
        elif line.category in {"other", "non_payable"}:
            review.append(f"2.1 Verify category on page {line.page}")
            reasons.append("2.1 Unclassified charge pending review")
        elif factor < 1 and line.category in PRORATED | {"room_rent"}:
            value *= factor
            reasons.append(
                "4.1 Daily room limit"
                if line.category == "room_rent"
                else "4.2 Proportional deduction"
            )
        else:
            reasons.append("2.1 Covered charge")
        weights.append(value)
        rows.append(
            dict(
                page=line.page,
                description=line.description,
                category=line.category,
                billed=billed,
                reasons=reasons,
            )
        )
    # Round the affected group once, leaving unaffected whole-paise lines intact.
    paid = allocate(weights, sum(weights))
    for row, amount in zip(rows, paid, strict=True):
        row["allowed"] = amount
        reduction = row["billed"] - amount
        row["prorated"] = reduction if row["reasons"][0].startswith("4.") else money(0)
        row["excluded"] = reduction - row["prorated"]
    return rows, paid


def apply_limit(rows, paid, target, field, reason):
    adjusted = allocate(paid, target)
    for row, before, after in zip(rows, paid, adjusted, strict=True):
        row[field] = before - after
        if before != after:
            row["reasons"].append(reason)
    return adjusted


def adjudicate(packet, policy, checks, evidence=None, *, network=None):
    supplemental = checks["reconciliation"].get("eligibility", {})
    facts = supplemental.get("values", {})
    overrides = evidence.model_dump(exclude_unset=True) if evidence else {}
    evidence = Evidence.model_validate({**facts, **overrides})
    current = bool(packet.admission_date and packet.admission_date >= m7.EFFECTIVE)
    daycare = current and m7.is_daycare(packet)
    claim_type = "daycare" if daycare else "inpatient"
    version = m7.VERSION if current else RULES_VERSION
    plan = PLANS.get(policy.plan)
    review = list(checks["fraud_flags"])
    report = checks["reconciliation"]
    if report["requires_review"]:
        review.append("7.2 Resolve outstanding document checks")
    for name in supplemental.get("unresolved", []):
        review.append(f"7.2 Verify conflicting or invalid {name}")
    if any(
        facts.get(key) and key not in overrides
        for key in ("cosmetic_treatment", "self_inflicted", "outside_india")
    ):
        review.append("5.2 Confirm document-reported exclusion before denial")
    assumptions = []
    if not plan:
        return dict(
            version=version,
            claim_type=claim_type,
            decision="query",
            reason=f"{claim_type} — unknown policy plan",
            payable_amount=None,
            review=["Unknown policy plan"],
            lines=[],
        )
    if not packet.lines or packet.total_billed is None or packet.total_billed <= 0:
        review.append("2.1 Verify final bill and itemized charges")
    fields = report["fields"]
    clinical = normalized(" ".join(fields[k]["value"] or "" for k in ("diagnosis", "procedure")))
    if daycare:
        evidence = m7.check_daycare(packet, clinical, evidence, review)
    if current:
        clinical = m7.policy_terms(clinical)
    exclusion = eligibility(packet, policy, clinical, evidence, review, assumptions)
    factor = Decimal(1) if daycare else room_factor(packet, plan, policy.sum_insured, review)
    rows, paid = price_lines(packet, factor, exclusion, review)
    target = sum(paid)
    if re.search(r"\bcataract\b", clinical) and target:
        eyes = evidence.eyes
        if eyes is None:
            if "bilateral" in clinical or "both eyes" in clinical:
                review.append("4.3 Confirm number of operated eyes")
            assumptions.append("4.3 One operated eye assumed")
        target = min(target, plan.cataract * (eyes or 1))
    paid = apply_limit(rows, paid, target, "sub_limit", "4.3 Cataract limit")
    rate = plan.copay
    if plan.minimum_age:
        if not packet.admission_date or policy.date_of_birth > packet.admission_date:
            review.append("6.1 Verify age at admission")
            rate = Decimal(0)
        elif age_at(policy.date_of_birth, packet.admission_date) < plan.minimum_age:
            rate = Decimal(0)
    base_rate = rate
    if current:
        rate = m7.apply_network(rate, network, review)
    copay_reason = "6.1 Co-payment"
    if current and network is False:
        copay_reason += " + M7 non-network (30% combined ceiling)"
    balance = evidence.remaining_cover
    if balance is None:
        assumptions.append("1.3 Full annual cover assumed. Verify before settlement.")
        balance = policy.sum_insured
    # Preserve the original order for admissions before the endorsement.
    order = ("annual_limit", "copay") if current else ("copay", "annual_limit")
    for field in order:
        total = sum(paid)
        if field == "annual_limit":
            target = min(total, balance, policy.sum_insured)
            reason = "1.3 Annual limit"
        else:
            target = total * (1 - rate)
            reason = copay_reason
        paid = apply_limit(rows, paid, target, field, reason)
    payable = money(sum(paid))
    for row, amount in zip(rows, paid, strict=True):
        row["payable"] = amount
        row["deduction"] = row["billed"] - amount
        if not 0 <= amount <= row["billed"]:
            raise ArithmeticError("Invalid line allocation")
    outcome = decision(payable, packet.total_billed, review)
    reason = [claim_type, outcome]
    if daycare:
        reason.append("M7 room limits and proportional deductions waived")
    if current and network is False:
        reason.append("M7 non-network +15 percentage points, capped at 30% total")
    reason.append(f"Co-pay {rate:.0%}")
    if exclusion:
        reason.append(exclusion)
    reason.extend(review)
    result = dict(
        reason=" · ".join(reason),
        network=network,
        base_copay_rate=base_rate,
        version=version,
        claim_type=claim_type,
        plan=policy.plan,
        wording_sha256=plan.sha256,
        wording_page=1,
        decision=outcome,
        payable_amount=payable,
        room_factor=factor,
        copay_rate=rate,
        exclusion=exclusion,
        assumptions=assumptions,
        review=list(dict.fromkeys(review)),
        lines=rows,
    )
    if current:
        result["deduction_order"] = ["excluded", "prorated", "sub_limit", *order]
    return jsonable_encoder(result, custom_encoder={Decimal: str})
