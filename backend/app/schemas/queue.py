"""Public query parameters shared by queue and aggregate endpoints."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    q: str | None = Field(None, min_length=1, max_length=120)
    status: Literal["queued", "processing", "ready", "failed"] | None = None
    decision: Literal["approve", "partial", "reject", "query"] | None = None
    final_decision: Literal["approve", "partial", "reject"] | None = None
    claim_type: Literal["daycare", "inpatient"] | None = None
    review_status: (
        Literal[
            "pending",
            "failed",
            "needs_review",
            "awaiting_approval",
            "approved",
            "overridden",
            "evidence_requested",
        ]
        | None
    ) = None
    owner: str | None = Field(None, min_length=1, max_length=80)
    unassigned: bool | None = None
    flagged: bool | None = None
    fraud_flag: (
        Literal["duplicate_bill", "impossible_dates", "total_mismatch", "name_age_mismatch"] | None
    ) = None
    network: bool | None = None


class QueueQuery(Filters):
    page: int = Field(1, ge=1, le=1_000_000)
    page_size: int = Field(25, ge=1, le=100)
    sort: Literal[
        "created_at", "claim_id", "patient_name", "total_billed", "payable_amount", "finished_at"
    ] = "created_at"
    order: Literal["asc", "desc"] = "desc"


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    owner: str | None = Field(min_length=1, max_length=80)
    expected_owner: str | None = Field(min_length=1, max_length=80)
