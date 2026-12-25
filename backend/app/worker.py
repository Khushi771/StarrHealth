"""Single-consumer worker for synthetic claim packets."""

import asyncio
import os
from pathlib import Path

import asyncpg
import httpx

from app.core.config import SoapSettings
from app.core.gemini import worker_settings
from app.core.soap_constants import POLICY_NOT_FOUND
from app.core.worker_constants import (
    MAX_ATTEMPTS,
    POLL_SECONDS,
    PROCESS_TIMEOUT_SECONDS,
    RETRYABLE_HTTP_STATUS,
)
from app.db.claims import acquire, complete, finish
from app.db.connection import create_pool
from app.services.checkpoints import process, reusable_extraction
from app.services.policies import PolicyClient
from app.services.soap import CoreError
from app.services.submission import run_outbox

HEARTBEAT = Path("/tmp/starr-worker-alive")


def classify_failure(error: Exception) -> tuple[str, bool]:
    """Return the public error code and whether another attempt could help."""
    if isinstance(error, (asyncpg.PostgresError, OSError, TimeoutError)):
        return "checkpoint_failed", True
    if isinstance(error, CoreError):
        if error.code == POLICY_NOT_FOUND:
            return "policy_not_found", False
        return "policy_lookup_failed", error.code == "UNAVAILABLE"
    if isinstance(error, httpx.HTTPStatusError):
        return "extraction_failed", error.response.status_code in RETRYABLE_HTTP_STATUS
    return "extraction_failed", isinstance(error, httpx.TransportError)


async def handle(pool, job, policies, http, key):
    if not key and not reusable_extraction(job):
        return await finish(pool, job, "failed", error="missing_key")
    if job["attempt"] > MAX_ATTEMPTS:
        return await finish(pool, job, "failed", error="retry_limit")
    try:
        async with asyncio.timeout(PROCESS_TIMEOUT_SECONDS):
            result = await process(pool, job, policies, http, key)
        await complete(pool, job, result)
        return
    except ExceptionGroup as group:
        # A permanent error takes precedence if both providers fail.
        errors = [classify_failure(error) for error in group.exceptions]
        code, transient = min(errors, key=lambda failure: failure[1])
    except TimeoutError:
        code, transient = "timeout", True
    except Exception:
        code, transient = "processing_failed", True
    retry = transient and job["attempt"] < MAX_ATTEMPTS
    await finish(pool, job, "queued" if retry else "failed", error=code)


async def main():
    worker_settings()  # Validate before claiming jobs.
    settings = SoapSettings.from_env()
    pool = await create_pool()
    key = os.getenv("GEMINI_KEY")
    try:
        async with httpx.AsyncClient(timeout=settings.timeout_seconds) as http:
            policies = PolicyClient(http, settings)
            async with asyncio.TaskGroup() as group:
                group.create_task(run_outbox(pool, policies))
                while True:
                    job = await acquire(pool)
                    HEARTBEAT.touch()
                    if job is None:
                        await asyncio.sleep(POLL_SECONDS)
                        continue
                    await handle(pool, job, policies, http, key)
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
