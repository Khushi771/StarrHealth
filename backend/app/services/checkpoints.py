"""Persist each provider response as soon as it succeeds."""

import asyncio
from time import perf_counter

from app.core.gemini import worker_settings
from app.core.gemini_constants import EXTRACTION_VERSION
from app.core.worker_constants import CHECKPOINT_RESERVE_SECONDS, PROCESS_TIMEOUT_SECONDS
from app.db.claims import save_step
from app.schemas.claim import Extraction
from app.schemas.policy import Policy
from app.services.clauses import evidence
from app.services.extraction import extract_unique
from app.services.reconciliation import reconcile
from app.services.rules.engine import adjudicate
from app.services.rules.m7 import EFFECTIVE, hospital_network


def reusable_extraction(job):
    saved = job.get("checkpoints", {}).get("extraction")
    if not saved or saved["model"] != worker_settings().model:
        return None
    if saved["extraction_version"] == EXTRACTION_VERSION:
        return saved
    # Resume in-flight claims with their original evidence. Do not infer missing facts.
    if EXTRACTION_VERSION == "pages-v5" and saved["extraction_version"] == "pages-v4":
        return saved
    # v3 lacks the stay label required by the 2027 endorsement.
    if saved["extraction_version"] == "pages-v3" and EXTRACTION_VERSION in {"pages-v4", "pages-v5"}:
        admission = saved["extraction"].get("admission_date")
        if admission and admission < EFFECTIVE.isoformat():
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


async def timed_step(name, operation, timings):
    start = perf_counter()
    value = await operation
    timings[name] = perf_counter() - start
    return value


async def process(pool, job, policies, http, key):
    # Let the sibling finish and checkpoint even when one provider fails.
    deadline = perf_counter() + PROCESS_TIMEOUT_SECONDS - CHECKPOINT_RESERVE_SECONDS
    timings = {}
    policy, data = await asyncio.gather(
        timed_step("policy", get_policy(pool, job, policies), timings),
        timed_step("extraction", get_extraction(pool, job, http, key), timings),
        return_exceptions=True,
    )
    failures = [value for value in (policy, data) if isinstance(value, Exception)]
    if failures:
        raise ExceptionGroup("Provider steps failed", failures)
    start = perf_counter()
    result = Extraction.model_validate(data["extraction"])
    checks = reconcile(result, policy)
    timings["reconciliation"] = perf_counter() - start
    start = perf_counter()
    network = job.get("network")
    if network is None:
        network = hospital_network(checks["reconciliation"]["fields"]["hospital_name"]["value"])
    checks["adjudication"] = adjudicate(result, policy, checks, network=network)
    timings["adjudication"] = perf_counter() - start
    checks["policy_evidence"] = await timed_step(
        "clauses", evidence(pool, job, checks, http, key, deadline), timings
    )
    return dict(**data, policy=policy.model_dump(mode="json"), **checks, step_seconds=timings)
