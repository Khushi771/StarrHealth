"""Single-consumer worker for synthetic claim packets."""

import asyncio
import os

import httpx

from app.core.config import SoapSettings
from app.core.gemini import worker_settings
from app.core.gemini_constants import EXTRACTION_VERSION
from app.core.soap_constants import POLICY_NOT_FOUND
from app.db.claims import acquire, finish
from app.db.connection import create_pool
from app.services.extraction import extract, reconcile
from app.services.policies import PolicyClient
from app.services.soap import CoreError

MAX_ATTEMPTS = 3


async def process(job, policies, http, key):
    async with asyncio.TaskGroup() as group:
        policy = group.create_task(policies.lookup(job["policy_number"]))
        extraction = group.create_task(extract(http, key, job["pages"]))
    result, usage = extraction.result()
    return dict(
        policy=policy.result().model_dump(mode="json"),
        extraction=result.model_dump(mode="json"),
        model=worker_settings().model,
        extraction_version=EXTRACTION_VERSION,
        usage=usage,
        **reconcile(result),
    )


def classify_failure(error: Exception) -> tuple[str, bool]:
    """Return the public error code and whether another attempt could help."""
    if isinstance(error, CoreError):
        if error.code == POLICY_NOT_FOUND:
            return "policy_not_found", False
        return "policy_lookup_failed", error.code == "UNAVAILABLE"
    if isinstance(error, httpx.HTTPStatusError):
        return "extraction_failed", error.response.status_code in (429, 500, 502, 503, 504)
    return "extraction_failed", isinstance(error, httpx.TransportError)


async def handle(pool, job, policies, http, key):
    if not key:
        return await finish(pool, job, "failed", error="missing_key")
    if job["attempts"] > MAX_ATTEMPTS:
        return await finish(pool, job, "failed", error="retry_limit")
    try:
        async with asyncio.timeout(180):
            result = await process(job, policies, http, key)
    except ExceptionGroup as group:
        code, transient = classify_failure(group.exceptions[0])
        retry = transient and job["attempts"] < MAX_ATTEMPTS
        await finish(pool, job, "queued" if retry else "failed", error=code)
    except TimeoutError:
        await finish(pool, job, "failed", error="timeout")
    else:
        await finish(pool, job, "ready", result=result)


async def main():
    worker_settings()  # Validate before claiming jobs.
    settings = SoapSettings.from_env()
    pool = await create_pool()
    key = os.getenv("GEMINI_KEY")
    try:
        async with httpx.AsyncClient(timeout=settings.timeout_seconds) as http:
            policies = PolicyClient(http, settings)
            while True:
                job = await acquire(pool)
                if job is None:
                    await asyncio.sleep(1)
                    continue
                await handle(pool, job, policies, http, key)
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
