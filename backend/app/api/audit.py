"""Claim-local event history and transaction-scoped attribution for the synthetic pilot."""

import json
from typing import Annotated

from asyncpg import Connection
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

router = APIRouter(prefix="/api/claims", tags=["Audit history"])


async def officer_connection(
    request: Request,
    officer: Annotated[
        str | None, Header(alias="X-Officer-ID", pattern=r"^[A-Za-z0-9_-]{1,64}$")
    ] = None,
    reason: Annotated[
        str | None, Header(alias="X-Action-Reason", min_length=1, max_length=240)
    ] = None,
):
    """Headers are self-reported until replaced with authenticated officer identity."""
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        await conn.execute(
            """
            SELECT set_config('starr.officer_id',$1,true),
                   set_config('starr.action_reason',$2,true)
        """,
            officer or "",
            (reason or "").strip(),
        )
        yield conn


OfficerConnection = Annotated[Connection, Depends(officer_connection)]


@router.get("/{claim_id}/audit")
async def history(
    claim_id: str,
    request: Request,
    response: Response,
    after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Chronological events after an exclusive event ID. Historical jobs may have no events."""
    response.headers["Cache-Control"] = "no-store"
    pool = request.app.state.pool
    correlation = await pool.fetchval(
        "SELECT correlation_id FROM claim_jobs WHERE claim_id=$1", claim_id
    )
    if correlation is None:
        raise HTTPException(404, "Unknown claim")
    rows = await pool.fetch(
        """
        SELECT event_id,occurred_at,attempt,event_type,actor_type,actor_id,
               reason,before_state,after_state
        FROM claim_events WHERE claim_id=$1 AND event_id>$2
        ORDER BY event_id LIMIT $3
    """,
        claim_id,
        after,
        limit + 1,
    )
    events = []
    for row in rows[:limit]:
        event = dict(row)
        for key in ("before_state", "after_state"):
            event[key] = json.loads(event[key]) if event[key] else None
        events.append(event)
    return dict(
        claim_id=claim_id,
        correlation_id=correlation,
        events=events,
        next_after=events[-1]["event_id"] if len(rows) > limit else None,
    )
