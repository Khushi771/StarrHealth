"""Versioned officer review of a completed synthetic claim."""

import json
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response

from app.api.audit import OfficerConnection
from app.schemas.review import (
    Approve,
    Correct,
    Override,
    Recalculate,
    ResolveEvidence,
    ReviewAction,
)
from app.services.review import final_values, recalculate

router = APIRouter(prefix="/api/claims", tags=["Officer review"])


@router.post("/{claim_id}/review")
async def review(claim_id: str, action: ReviewAction, conn: OfficerConnection, response: Response):
    response.headers["Cache-Control"] = "no-store"
    officer = await conn.fetchval("SELECT nullif(current_setting('starr.officer_id',true),'')")
    if not officer:
        raise HTTPException(422, "X-Officer-ID is required")
    row = await conn.fetchrow(
        """
        SELECT claim_id,status,revision,owner,network,result
        FROM claim_jobs WHERE claim_id=$1 FOR UPDATE
    """,
        claim_id,
    )
    if not row:
        raise HTTPException(404, "Unknown claim")
    if row["owner"] and row["owner"] != officer:
        raise HTTPException(409, "Claim assigned to another officer")
    if row["status"] != "ready" or row["revision"] != action.revision:
        raise HTTPException(409, "Claim unavailable or stale revision. Refresh details.")
    result = json.loads(row["result"])
    if not isinstance(result, dict):
        raise HTTPException(409, "Claim result unavailable")
    prior = result.get("review", {})
    if prior.get("decision"):
        raise HTTPException(409, "This claim has a final decision")
    waiting = prior.get("action") == "request_evidence"
    if isinstance(action, ResolveEvidence) and not waiting:
        raise HTTPException(409, "No open evidence request")
    if waiting and isinstance(action, (Approve, Recalculate)):
        raise HTTPException(409, "Address the outstanding evidence request first")
    record = dict(
        action=action.action,
        reason=action.reason,
        officer=officer,
        reviewed_at=datetime.now(UTC).isoformat(),
    )
    if action.active_seconds is not None:
        record["active_seconds"] = action.active_seconds
    if (
        isinstance(action, Approve)
        and result.get("policy_evidence", {}).get("requires_review")
        and "reason" not in action.model_fields_set
    ):
        raise HTTPException(422, "Explain resolution of the policy evidence warning")
    if isinstance(action, (Correct, Recalculate)):
        if not result.get("extraction", {}).get("pages") or not result.get("policy"):
            raise HTTPException(409, "Source evidence unavailable for recalculation")
        record["changed_fields"] = await recalculate(conn, row, result, action)
    elif isinstance(action, (Approve, Override)):
        record.update(final_values(result, action))
    result["review"] = record
    # Use the validated body reason in both the revision and the audit event.
    await conn.execute("SELECT set_config('starr.action_reason',$1,true)", action.reason)
    revision = await conn.fetchval(
        """
        UPDATE claim_jobs SET revision=revision+1,result=$2
        WHERE claim_id=$1 RETURNING revision
    """,
        claim_id,
        json.dumps(result),
    )
    return dict(
        claim_id=claim_id, revision=revision, review=record, adjudication=result.get("adjudication")
    )


@router.get("/{claim_id}/revisions/{revision}")
async def snapshot(claim_id: str, revision: int, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    result = await request.app.state.pool.fetchval(
        """
        SELECT result FROM claim_revisions WHERE claim_id=$1 AND revision=$2
        UNION ALL
        SELECT result FROM claim_jobs WHERE claim_id=$1 AND revision=$2 AND status='ready'
        LIMIT 1
    """,
        claim_id,
        revision,
    )
    if not result:
        raise HTTPException(404, "Unknown claim revision")
    return dict(claim_id=claim_id, revision=revision, result=json.loads(result))
