import asyncio
import hashlib
import json

from fastapi import APIRouter, Form, HTTPException, Request, Response, UploadFile

from app.api.audit import OfficerConnection
from app.db import claims
from app.services.documents import MAX_BYTES, MAX_PAGES, prepare

router = APIRouter(prefix="/api/claims", tags=["Synthetic claims"])
ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


async def read_files(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    if len(files) > MAX_PAGES:
        raise HTTPException(413, "Too many files")
    remaining = MAX_BYTES
    inputs = []
    for file in files:
        raw = await file.read(remaining + 1)
        remaining -= len(raw)
        if remaining < 0:
            raise HTTPException(413, "Packet exceeds size limit")
        inputs.append((file.filename or "", raw))
    return inputs


def fingerprint(policy_number: str, network: bool | None, inputs: list[tuple[str, bytes]]) -> str:
    """Keep the original digest format so existing uploads remain idempotent."""
    hashes = [hashlib.sha256(raw).hexdigest() for _, raw in inputs]
    return hashlib.sha256(json.dumps([policy_number, network, hashes]).encode()).hexdigest()


@router.post("/upload", status_code=202)
async def upload(
    request: Request,
    files: list[UploadFile],
    claim_id: str = Form(pattern=ID_PATTERN),
    policy_number: str = Form(pattern=ID_PATTERN),
    network: bool | None = Form(None),
):
    """Synthetic documents only. Pages are sent to Gemini for extraction."""
    inputs = await read_files(files)
    return await queue(request.app.state.pool, claim_id, policy_number, network, inputs)


async def queue(pool, claim_id, policy_number, network, inputs):
    digest = fingerprint(policy_number, network, inputs)
    url = {"status_url": f"/api/claims/{claim_id}"}
    existing = await claims.get_fingerprint(pool, claim_id)
    if existing == digest:
        return url
    if existing is not None:
        raise HTTPException(409, "Claim ID already used for different inputs")
    try:
        pages, sources = await asyncio.to_thread(prepare, inputs)
    except ValueError:
        raise HTTPException(422, "Expected readable PDF, JPEG or PNG documents") from None
    except OverflowError:
        raise HTTPException(413, "Rendered packet exceeds page or size limit") from None
    # Another request may have claimed this ID while we rendered the pages.
    if not await claims.enqueue(pool, claim_id, policy_number, network, digest, pages, sources):
        raise HTTPException(409, "Claim ID already used for different inputs")
    return url


@router.get("/{claim_id}")
async def status(claim_id: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    record = await claims.get_status(request.app.state.pool, claim_id)
    if record is None:
        raise HTTPException(404, "Unknown claim")
    return record


@router.post("/{claim_id}/retry", status_code=202)
async def retry(claim_id: str, conn: OfficerConnection):
    if not await claims.retry_failed(conn, claim_id):
        if await claims.get_fingerprint(conn, claim_id) is None:
            raise HTTPException(404, "Unknown claim")
        raise HTTPException(409, "Only failed claims can be retried")
    return {"status_url": f"/api/claims/{claim_id}"}
