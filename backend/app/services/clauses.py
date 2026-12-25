"""Advisory clause interpretation. Never change the deterministic recommendation."""

import asyncio
import json
import os
import re
from hashlib import sha256
from time import perf_counter

import httpx
from pydantic import BaseModel, ConfigDict, TypeAdapter

from app.core.clause_constants import (
    AMENDMENT,
    MAX_OBSERVATIONS,
    MEANINGS,
    PROMPT,
    SOURCE_ALIASES,
    TERMS,
    VERSION,
)
from app.core.gemini import obj, payload, worker_settings
from app.core.gemini_constants import GEMINI_URL
from app.db.claims import save_step
from app.services.reconciliation import normalized
from app.services.rules import m7
from app.services.wordings import registry


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    observation: str
    clause: str
    quote: str
    uncertain: bool


def observations(ruling, fields):
    items = {}
    for i, row in enumerate(ruling["lines"], 1):
        if row["category"] in {"other", "non_payable"} or row["reasons"][0].startswith("5.1"):
            items[f"line:{i}"] = dict(
                text=row["description"], page=row["page"], allowed=["2.1", "5.1"]
            )
    for name in ("procedure", "diagnosis"):
        field = fields.get(name, {})
        if field.get("value") and field.get("page"):
            items[name] = dict(
                text=field["value"], page=field["page"], allowed=["3.2", "4.3", "5.2"]
            )
    return items


def request_data(items, clauses):
    ids = sorted({key for item in items.values() for key in item["allowed"]})
    context = dict(
        observations=items, wording={key: dict(text=clauses[key], terms=TERMS[key]) for key in ids}
    )
    schema = obj(
        dict(
            observation=dict(type="STRING", enum=list(items)),
            clause=dict(type="STRING"),
            quote=dict(type="STRING"),
            uncertain=dict(type="BOOLEAN"),
        )
    )
    return payload(
        [],
        prompt=PROMPT + "\n" + json.dumps(context, ensure_ascii=False),
        schema=dict(type="ARRAY", items=schema),
    )


def supports(text, quote):
    words = f" {normalized(text)} "
    if re.search(r"\b(no|without|not|denies|excluded|ignore)\b", words):
        return False
    return any(f" {normalized(term)} " in words for term in (quote, *SOURCE_ALIASES.get(quote, ())))


def verify(text, items, clauses):
    findings = TypeAdapter(list[Finding]).validate_json(text)
    if sorted(f.observation for f in findings) != sorted(items):
        raise ValueError("Missing, repeated or unknown observation")
    links = []
    for finding in findings:
        source = items[finding.observation]
        key, quote = finding.clause, finding.quote
        link = dict(observation=finding.observation, source_page=source["page"])
        if finding.uncertain:
            links.append(dict(**link, status="uncertain"))
            continue
        if key not in source["allowed"] or quote not in TERMS[key] or quote not in clauses[key]:
            raise ValueError("Unsupported clause or quote")
        if not supports(source["text"], quote):
            links.append(dict(**link, status="uncertain"))
            continue
        links.append(
            dict(**link, status="verified", clause=key, quote=quote, interpretation=MEANINGS[key])
        )
    return links


def citations(ruling, clauses):
    # Only deterministic trace references enter this index. M7 is a separate source.
    ids = {"1.1", "1.3", "3.1", "6.1"}
    references = {}
    for index, row in enumerate(ruling["lines"], 1):
        keys = [reason.split()[0] for reason in row["reasons"]]
        if not set(keys).issubset(clauses):
            raise ValueError("Missing rule citation")
        references[f"line:{index}"] = keys
        ids.update(keys)
    for reason in ruling["assumptions"] + ruling["review"] + [ruling["exclusion"]]:
        if reason and reason.split()[0] in clauses:
            ids.add(reason.split()[0])
    if ruling["claim_type"] == "inpatient" and any(
        row["category"] == "room_rent" for row in ruling["lines"]
    ):
        ids.add("4.1")
    if "duplicate_bill" in ruling["review"] or any(
        reason in {"name_age_mismatch", "impossible_dates", "total_mismatch"}
        for reason in ruling["review"]
    ):
        ids.add("7.4")
    return dict(
        plan=ruling["plan"],
        wording_sha256=ruling["wording_sha256"],
        filename=f"{ruling['plan'].lower()}_policy_wording.pdf",
        page=1,
        rules_version=ruling["version"],
        line_clauses=references,
        amendment=AMENDMENT if ruling["version"] == m7.VERSION else None,
        clauses={key: clauses[key] for key in sorted(ids)},
    )


async def interpret(http, key, model, body):
    response = await http.post(
        GEMINI_URL.format(model=model),
        headers={"x-goog-api-key": key},
        json=body,
        timeout=worker_settings().timeout_seconds,
    )
    response.raise_for_status()
    answer = response.json()
    return answer["candidates"][0]["content"]["parts"][-1]["text"], answer.get("usageMetadata", {})


async def evidence(pool, job, checks, http, key, deadline):
    ruling = checks["adjudication"]
    try:
        clauses = registry(ruling.get("plan"), ruling.get("wording_sha256"))
        report = citations(ruling, clauses)
    except (ValueError, OSError):
        return dict(status="unverified_wording", requires_review=True)
    items = observations(ruling, checks["reconciliation"]["fields"])
    if not items:
        return dict(**report, status="no_candidates")
    if os.getenv("ENABLE_CLAUSE_LLM", "").lower() not in {"1", "true"}:
        return dict(**report, status="disabled")
    selected = dict(list(items.items())[:MAX_OBSERVATIONS])
    body = request_data(selected, clauses)
    model = worker_settings().model
    signature = sha256(
        json.dumps(
            [VERSION, model, ruling["wording_sha256"], ruling["version"], body], sort_keys=True
        ).encode()
    ).hexdigest()
    saved = job["checkpoints"].get("clauses")
    reuse = saved is not None and saved.get("signature") == signature
    try:
        if reuse:
            text, usage = saved["text"], saved["usage"]
        else:
            remaining = deadline - perf_counter()
            if not key or http is None or remaining <= 0:
                return dict(**report, status="unavailable", requires_review=True)
            async with asyncio.timeout(remaining):
                text, usage = await interpret(http, key, model, body)
        links = verify(text, selected, clauses)
    except (httpx.HTTPError, TimeoutError):
        return dict(**report, status="unavailable", requires_review=True)
    except (ValueError, IndexError, KeyError, TypeError):
        return dict(**report, status="invalid_response", requires_review=True)
    if not reuse:
        await save_step(pool, job, "clauses", dict(signature=signature, text=text, usage=usage))
    for link in links:
        if link["status"] == "verified":
            report["clauses"][link["clause"]] = clauses[link["clause"]]
    skipped = list(items)[MAX_OBSERVATIONS:]
    report.update(
        status="complete",
        findings=links,
        model=model,
        version=VERSION,
        usage=usage,
        skipped=skipped,
        requires_review=bool(skipped or any(x["status"] == "uncertain" for x in links)),
    )
    return report
