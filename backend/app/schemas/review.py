"""The officer identifies the exact recommendation they saw and explains changes."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    active_seconds: int | None = Field(default=None, ge=0, le=86400, strict=True)
    revision: int = Field(ge=0, strict=True)
    reason: str = Field(min_length=1, max_length=240)


class Approve(Action):
    action: Literal["approve"]
    reason: str = Field(default="Accepted recommendation", min_length=1, max_length=240)


class Override(Action):
    action: Literal["override"]
    decision: Literal["approve", "partial", "reject"]
    payable_amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)


class RequestEvidence(Action):
    action: Literal["request_evidence"]


class ResolveEvidence(Action):
    action: Literal["resolve_evidence"]


class Recalculate(Action):
    action: Literal["recalculate"]


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    target: Literal["page", "line"]
    index: int = Field(ge=1, strict=True)
    field: str
    value: str | int | Decimal | None


class EligibilityChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    target: Literal["eligibility"]
    index: int = Field(ge=1, strict=True)
    field: str
    value: str = Field(min_length=1, max_length=80)
    quote: str = Field(min_length=1, max_length=500)


class Correct(Action):
    action: Literal["correct"]
    changes: list[Annotated[Change | EligibilityChange, Field(discriminator="target")]] = Field(
        min_length=1, max_length=50
    )


ReviewAction = Annotated[
    Approve | Override | RequestEvidence | ResolveEvidence | Recalculate | Correct,
    Field(discriminator="action"),
]
