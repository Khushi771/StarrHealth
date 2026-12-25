"""Verify remote state before every send, including recovery from an expired lease."""

import asyncio
import random
from decimal import Decimal, InvalidOperation

from app.core.soap_constants import (
    DECIDED,
    DECISION_STATUSES,
    EMPTY_STATUS,
    GET_STATUS,
    INVALID_REQUEST,
    POLICY_NOT_FOUND,
    RECORDED,
    SUBMIT_DECISION,
)
from app.core.worker_constants import POLL_SECONDS, PROCESS_TIMEOUT_SECONDS
from app.db import submissions
from app.services.soap import CoreError


def field(reply, name):
    nodes = reply.findall(f"{{*}}{name}")
    if len(nodes) != 1 or len(nodes[0]):
        raise CoreError("INVALID_RESPONSE")
    return (nodes[0].text or "").strip()


async def read_status(client, claim_id):
    reply = await client.authenticated(GET_STATUS, ClaimId=claim_id)
    status = field(reply, "Status").upper()
    reference = field(reply, "ReferenceNumber")
    value = field(reply, "PayableAmount")
    if status == EMPTY_STATUS and not reference and not value:
        return None
    if not status or not reference or not value:
        raise CoreError("INVALID_RESPONSE")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise CoreError("INVALID_RESPONSE") from None
    if not amount.is_finite() or amount < 0:
        raise CoreError("INVALID_RESPONSE")
    return dict(status=status, reference=reference, amount=str(amount))


async def send(client, job):
    reply = await client.authenticated(
        SUBMIT_DECISION,
        ClaimId=job["claim_id"],
        Decision=job["decision"].upper(),
        PayableAmount=format(job["amount"], ".2f"),
        Remarks=f"Officer-authorized revision {job['revision']}",
        RequestId=str(job["request_id"]),
    )
    reference = field(reply, "ReferenceNumber")
    status = field(reply, "Status").upper()
    if not reference or not status:
        raise CoreError("INVALID_RESPONSE")
    return reference, status


def mismatch(job, observed):
    if not job["sends"]:
        return "ALREADY_EXISTS"
    if job["reference"] and observed["reference"] != job["reference"]:
        return "REFERENCE_MISMATCH"
    if Decimal(observed["amount"]) != job["amount"]:
        return "AMOUNT_MISMATCH"
    status = observed["status"]
    expected = DECISION_STATUSES[job["decision"].upper()]
    receipt = job["receipt_status"]
    # DECIDED alone cannot identify our write after a lost receipt.
    if job["reference"] and receipt == RECORDED and status == DECIDED:
        return None
    if receipt not in expected and any(receipt in group for group in DECISION_STATUSES.values()):
        return "STATUS_MISMATCH"
    matches_decision = status in expected
    if not matches_decision and (
        status != job["receipt_status"]
        or status not in {"ACCEPTED", "RECORDED", "SUBMITTED", "SUCCESS"}
    ):
        return "STATUS_MISMATCH"
    return None


async def sync(pool, client, job):
    observed = await read_status(client, job["claim_id"])
    if observed is None and not job["reference"] and not job["check_only"]:
        if job["sends"] >= client.settings.max_attempts:
            raise CoreError("NOT_VISIBLE")
        if not await submissions.mark_sending(pool, job):
            return
        reference, status = await send(client, job)
        job = await submissions.save_receipt(pool, job, reference, status)
        if not job:
            return
        observed = await read_status(client, job["claim_id"])
    if observed is None:
        raise CoreError("NOT_VISIBLE")
    error = mismatch(job, observed)
    if error:
        await submissions.finish(pool, job, "conflict", error, observed)
        return
    if job["reference"] is None:
        # A lost response can be recovered from an explicit decision and matching amount.
        job = await submissions.save_receipt(pool, job, observed["reference"], observed["status"])
        if not job:
            return
    await submissions.finish(pool, job, "reconciled", observed=observed)


async def process_submission(pool, client, job):
    settings = client.settings
    try:
        async with asyncio.timeout(PROCESS_TIMEOUT_SECONDS):
            await sync(pool, client, job)
        return
    except TimeoutError:
        code = "UNAVAILABLE"
    except CoreError as exc:
        # Never copy arbitrary fault text or session data into the audit trail.
        code = (
            exc.code
            if exc.code
            in {
                INVALID_REQUEST,
                POLICY_NOT_FOUND,
                "NOT_CONFIGURED",
                "INVALID_RESPONSE",
                "NOT_VISIBLE",
                "UNAVAILABLE",
                "SESSION_EXPIRED",
            }
            else "UNKNOWN_FAULT"
        )
    retry = (
        code in {"INVALID_RESPONSE", "NOT_VISIBLE", "UNAVAILABLE"}
        and job["attempts"] < settings.max_attempts
    )
    delay = min(30, settings.backoff_seconds * 2 ** min(job["attempts"] - 1, 10)) * random.uniform(
        0.5, 1
    )
    await submissions.finish(
        pool, job, "retry" if retry else "failed", code, delay=delay if retry else 0
    )


async def run_outbox(pool, client):
    while True:
        job = await submissions.acquire(pool)
        if job:
            await process_submission(pool, client, job)
        else:
            await asyncio.sleep(POLL_SECONDS)
