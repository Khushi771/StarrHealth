"""Persist each provider response as soon as it succeeds."""

import asyncio

from app.core.gemini import worker_settings
from app.core.gemini_constants import EXTRACTION_VERSION
from app.db.claims import save_step
from app.schemas.claim import Extraction
from app.schemas.policy import Policy
from app.services.extraction import extract_unique
from app.services.reconciliation import reconcile


def reusable_extraction(job):
    saved = job.get("checkpoints", {}).get("extraction")
    if (
        saved
        and saved["model"] == worker_settings().model
        and saved["extraction_version"] == EXTRACTION_VERSION
    ):
        return saved
    return None


async def get_policy(pool, job, policies):
    saved = job["checkpoints"].get("policy")
    if saved:
        return Policy.model_validate(saved)
    policy = await policies.lookup(job["policy_number"])
    await save_step(pool, job, "policy", policy.model_dump(mode="json"))
    return policy


async def get_extraction(pool, job, http, key):
    saved = reusable_extraction(job)
    if saved:
        return saved
    result, usage, mapping = await extract_unique(http, key, job["pages"])
    data = dict(
        extraction=result.model_dump(mode="json"),
        model=worker_settings().model,
        extraction_version=EXTRACTION_VERSION,
        usage=usage,
        deduplication=mapping.summary(),
    )
    await save_step(pool, job, "extraction", data)
    return data


async def process(pool, job, policies, http, key):
    # Let the sibling finish and checkpoint even when one provider fails.
    policy, data = await asyncio.gather(
        get_policy(pool, job, policies),
        get_extraction(pool, job, http, key),
        return_exceptions=True,
    )
    failures = [value for value in (policy, data) if isinstance(value, Exception)]
    if failures:
        raise ExceptionGroup("Provider steps failed", failures)
    result = Extraction.model_validate(data["extraction"])
    return dict(**data, policy=policy.model_dump(mode="json"), **reconcile(result, policy))
