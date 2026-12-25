"""Eligibility evidence beyond the page schema can be supplied after officer review."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.core.policy_rules import INITIAL_WAIT_DAYS, SPECIFIC_CONDITIONS, SPECIFIC_WAIT_YEARS


class Evidence(BaseModel):
    illness_onset: date | None = None
    accident: bool | None = None
    listed_day_care: bool | None = None
    stay_hours: Decimal | None = Field(None, ge=0)
    continuous_from: date | None = None
    eyes: int | None = Field(None, ge=1, le=2)
    remaining_cover: Decimal | None = Field(None, ge=0, decimal_places=2)
    cosmetic_treatment: bool = False
    self_inflicted: bool = False
    outside_india: bool = False


def anniversary(start):
    year = start.year + SPECIFIC_WAIT_YEARS
    try:
        return start.replace(year=year)
    except ValueError:  # February 29 in a non-leap year
        return date(year, 2, 28)


def eligibility(packet, policy, clinical, evidence, review, assumptions):
    if evidence.cosmetic_treatment or evidence.self_inflicted or evidence.outside_india:
        return "5.2 Excluded treatment"
    admission, discharge = packet.admission_date, packet.discharge_date
    start = policy.first_policy_start_date
    if not admission or not discharge or discharge < admission:
        review.append("1.1 Missing or inconsistent stay dates")
    elif not evidence.listed_day_care:
        hours = evidence.stay_hours
        if hours is None and discharge == admission:
            review.append("1.1 Verify day-care eligibility")
        elif hours is not None and hours < 24:
            if evidence.listed_day_care is False:
                return "1.1 Stay under 24 hours without day-care exception"
            review.append("1.1 Verify day-care eligibility")
        elif hours is None and (discharge - admission).days == 1:
            assumptions.append(
                "1.1 Overnight stay assumed to meet 24 hours pending time verification"
            )
    if not admission:
        return None
    if admission < start:
        review.append("3.1 Admission predates coverage")
        return None
    if not evidence.accident:
        onset = evidence.illness_onset
        if onset is None:
            assumptions.append("3.1 Admission used as illness onset proxy")
        if onset and not start <= onset <= admission:
            review.append("3.1 Verify illness onset")
        elif ((onset or admission) - start).days < INITIAL_WAIT_DAYS:
            if onset and evidence.accident is False:
                return "3.1 Illness within initial waiting period"
            review.append("3.1 Confirm onset and accident exception")
    if any(f" {condition} " in f" {clinical} " for condition in SPECIFIC_CONDITIONS):
        continuous = evidence.continuous_from or start
        if continuous < start or continuous > admission:
            review.append("3.2 Invalid continuity evidence")
        elif admission < anniversary(continuous):
            return "3.2 Specific waiting period incomplete"
        elif not evidence.continuous_from:
            assumptions.append("3.2 Continuous coverage assumed from first policy start")
    return None
