"""Officer-facing queue, distinct from the stable polling and evaluation contracts."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from app.api.audit import OfficerConnection
from app.db import claims, queue
from app.schemas.queue import Assignment, Filters, QueueQuery
from app.services.documents import MAX_PAGES
from app.services.review import preview


def no_store(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/api/claims", tags=["Claims management"], dependencies=[Depends(no_store)]
)


@router.get("/", include_in_schema=False)
@router.get("")
async def list_claims(request: Request, query: Annotated[QueueQuery, Query()]):
    return await queue.list_claims(request.app.state.pool, query)


@router.get("/metrics/summary")
async def metrics(request: Request, query: Annotated[Filters, Query()]):
    """Upload-to-recommendation metrics for the filtered queue."""
    return await queue.metrics(request.app.state.pool, query)


@router.get("/metrics/officers")
async def officers(request: Request):
    """All recorded officer events, grouped by actor rather than current owner."""
    return await queue.officer_activity(request.app.state.pool)


@router.get("/{claim_id}/details")
async def details(request: Request, claim_id: str):
    item = await queue.details(request.app.state.pool, claim_id)
    if item is None:
        raise HTTPException(404, "Unknown claim")
    if report := await asyncio.to_thread(preview, item):
        item["preview"] = report
    return item


@router.get(
    "/{claim_id}/pages/{page_number}",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
async def page(
    request: Request, claim_id: str, page_number: Annotated[int, Path(ge=1, le=MAX_PAGES)]
):
    """One-based rendered page in original upload order, including duplicates."""
    image = await queue.page_image(request.app.state.pool, claim_id, page_number)
    if image is None:
        raise HTTPException(404, "Unknown claim or page")
    return Response(
        image,
        media_type="image/png",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.patch("/{claim_id}/owner")
async def assign(claim_id: str, choice: Assignment, conn: OfficerConnection):
    if not await queue.assign(conn, claim_id, choice):
        if await claims.get_fingerprint(conn, claim_id) is None:
            raise HTTPException(404, "Unknown claim")
        raise HTTPException(409, "Owner changed. Refresh the claim before assigning it.")
    return {"claim_id": claim_id, "owner": choice.owner}
