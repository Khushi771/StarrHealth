"""Opt-in synthetic test contract. Only fetch public HTTP(S) hosts."""

import asyncio
import ipaddress
import socket
from decimal import Decimal
from pathlib import PurePosixPath

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, HttpUrl, StrictBool

from app.api.claims import ID_PATTERN, queue
from app.core.gemini_constants import FIELDS
from app.db.claims import get_status
from app.services.documents import MAX_BYTES, MAX_PAGES
from app.services.review import preview

router = APIRouter(prefix="/api/eval/claims")


class Submission(BaseModel):
    claim_id: str = Field(pattern=ID_PATTERN)
    policy_number: str = Field(pattern=ID_PATTERN)
    files: list[HttpUrl] = Field(min_length=1, max_length=MAX_PAGES)
    network: StrictBool


async def download(client, url, remaining):
    if url.username or url.password or url.port not in (80, 443):
        raise HTTPException(422, "Invalid file URL")
    addresses = await asyncio.get_running_loop().getaddrinfo(
        url.host, url.port, type=socket.SOCK_STREAM
    )
    ips = [ipaddress.ip_address(entry[4][0]) for entry in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise HTTPException(422, "Expected public file host")
    # Pin the validated address while retaining hostname verification for TLS.
    target = httpx.URL(str(url)).copy_with(host=str(ips[0]))
    raw = bytearray()
    async with client.stream(
        "GET",
        target,
        headers={"Host": url.host, "Accept-Encoding": "identity"},
        extensions={"sni_hostname": url.host},
    ) as response:
        response.raise_for_status()
        async for chunk in response.aiter_raw():
            if len(raw) + len(chunk) > remaining:
                raise HTTPException(413, "Packet exceeds size limit")
            raw.extend(chunk)
    return PurePosixPath(url.path).name, bytes(raw)


@router.post("", status_code=202)
async def submit(body: Submission, request: Request):
    inputs = []
    remaining = MAX_BYTES
    try:
        async with (
            asyncio.timeout(60),
            httpx.AsyncClient(
                trust_env=False, timeout=20, limits=httpx.Limits(max_keepalive_connections=0)
            ) as client,
        ):
            for url in body.files:
                item = await download(client, url, remaining)
                remaining -= len(item[1])
                inputs.append(item)
    except (OSError, httpx.HTTPError, TimeoutError) as error:
        raise HTTPException(422, "Unable to retrieve claim files") from error
    await queue(request.app.state.pool, body.claim_id, body.policy_number, body.network, inputs)
    return {"status_url": f"/api/eval/claims/{body.claim_id}"}


def number(value):
    return float(Decimal(value)) if value is not None else None


@router.get("/{claim_id}")
async def status(claim_id: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    job = await get_status(request.app.state.pool, claim_id)
    if not job:
        raise HTTPException(404, "Unknown claim")
    if job["status"] != "ready":
        return {"status": job["status"], "result": None}
    result = job["result"]
    if not (result or {}).get("adjudication"):
        # Extraction-only jobs predate stored rulings. Match the workbench without writing a revision.
        item = dict(job, fraud_flags=(result or {}).get("fraud_flags", []))
        result = await asyncio.to_thread(preview, item, include_pending=True)
        if result is None:
            return {"status": "failed", "result": None}
    ruling = result["adjudication"]
    fields = {name: result["reconciliation"]["fields"][name]["value"] for name in FIELDS}
    fields["total_billed"] = number(fields["total_billed"])
    return dict(
        status="ready",
        result=dict(
            decision=ruling["decision"],
            payable_amount=number(ruling["payable_amount"]),
            claim_type=ruling["claim_type"],
            fields=fields,
            fraud_flags=result["fraud_flags"],
        ),
    )
