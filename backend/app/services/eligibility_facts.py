"""Resolve explicit document evidence without converting missing values to denials."""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.core.gemini_constants import ELIGIBILITY_DATES, ELIGIBILITY_FLAGS, ELIGIBILITY_TIMES


def parse_fact(fact):
    value = fact.value.strip()
    if not fact.quote.strip():
        raise ValueError("Missing supporting text")
    if fact.field in ELIGIBILITY_DATES:
        return date.fromisoformat(value)
    if fact.field in ELIGIBILITY_TIMES:
        return datetime.strptime(value, "%H:%M").time()
    if fact.field in ELIGIBILITY_FLAGS and value in {"true", "false"}:
        return value == "true"
    if fact.field == "eyes" and value in {"1", "2"}:
        return int(value)
    if fact.field == "stay_hours":
        hours = Decimal(value)
        if hours.is_finite() and hours >= 0:
            return hours
    raise ValueError("Invalid eligibility observation")


def duration(packet, facts, issues):
    start, end = packet.admission_date, packet.discharge_date
    if not start or not end or end < start:
        return
    days = (end - start).days
    stated = facts.get("stay_hours")
    if all(key in facts for key in ELIGIBILITY_TIMES):
        admitted = datetime.combine(start, facts["admission_time"])
        discharged = datetime.combine(end, facts["discharge_time"])
        delta = discharged - admitted
        hours = Decimal(delta.days * 86400 + delta.seconds) / 3600
        if hours < 0 or (stated is not None and hours != stated):
            issues.add("stay_hours")
        elif "stay_hours" not in issues:
            facts["stay_hours"] = hours
    elif stated is None and days == 1 and any(key in facts for key in ELIGIBILITY_TIMES):
        issues.add("stay_hours")
    elif stated is not None and not ((days - 1) * 24 < stated < (days + 1) * 24):
        issues.add("stay_hours")
    if "stay_hours" in issues:
        facts.pop("stay_hours", None)


def resolve_eligibility(packet):
    facts = {}
    issues = set()
    sources = defaultdict(list)
    for page in packet.pages:
        if page.duplicate_of is not None:
            continue
        for fact in page.eligibility:
            key = fact.field
            sources[key].append(dict(page=page.page_number, quote=fact.quote, value=fact.value))
            try:
                value = parse_fact(fact)
            except (ValueError, InvalidOperation):
                issues.add(key)
                continue
            if key in facts and facts[key] != value:
                issues.add(key)
            facts[key] = value
    for key in issues:
        facts.pop(key, None)
    duration(packet, facts, issues)
    for key in ELIGIBILITY_TIMES:
        facts.pop(key, None)
    return dict(values=facts, sources=dict(sources), unresolved=sorted(issues))
