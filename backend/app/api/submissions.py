"""Explicit submission authorization is separate from officer review."""

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.audit import OfficerConnection
from app.db import submissions

router = APIRouter(prefix="/api/claims", tags=["Core submission"])


class Authorization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=1)


async def authorize(conn, claim_id, revision):
    actor = await conn.fetchval("SELECT nullif(current_setting('starr.officer_id',true),'')")
    if not actor:
        raise HTTPException(422, "X-Officer-ID required")
    row = await conn.fetchrow(
        """
        SELECT revision,owner,status,result #>> '{review,officer}' AS officer
        FROM claim_jobs WHERE claim_id=$1 FOR UPDATE
    """,
        claim_id,
    )
    if not row:
        raise HTTPException(404, "Unknown claim")
    if row["revision"] != revision or row["status"] != "ready":
        raise HTTPException(409, "Refresh the claim before submitting")
    if row["officer"] != actor or row["owner"] not in (None, actor):
        raise HTTPException(409, "Only the final reviewing officer may authorize submission")
    return actor


@router.post("/{claim_id}/submission", status_code=202)
async def submit(claim_id: str, body: Authorization, conn: OfficerConnection, response: Response):
    response.headers["Cache-Control"] = "no-store"
    actor = await authorize(conn, claim_id, body.revision)
    job = await submissions.enqueue(conn, claim_id, body.revision, actor)
    if not job or job["revision"] != body.revision:
        raise HTTPException(409, "A finalized officer decision is required")
    return job


@router.get("/{claim_id}/submission")
async def status(claim_id: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    job = await submissions.get(request.app.state.pool, claim_id)
    if not job:
        raise HTTPException(404, "No core submission")
    return job


@router.post("/{claim_id}/submission/reconcile", status_code=202)
async def recheck(claim_id: str, body: Authorization, conn: OfficerConnection, response: Response):
    response.headers["Cache-Control"] = "no-store"
    await authorize(conn, claim_id, body.revision)
    queued = await conn.fetchval(
        """
        UPDATE core_submissions SET check_only=true,state='queued',available_at=now(),updated_at=now()
        WHERE claim_id=$1 AND revision=$2 AND state IN ('conflict','failed','reconciled')
        RETURNING true
    """,
        claim_id,
        body.revision,
    )
    if not queued:
        raise HTTPException(409, "No completed submission available for reconciliation")
    return await submissions.get(conn, claim_id)
