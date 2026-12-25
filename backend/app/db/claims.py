"""One durable job per claim. The attempt number fences off expired workers."""

import asyncio
import json
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from app.core.worker_constants import LEASE_SECONDS, RETRY_DELAY_SECONDS
from app.services.fraud import fingerprints, match_reason
from app.services.wordings import registry


async def initialize(pool):
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS claim_jobs (
            claim_id text PRIMARY KEY, policy_number text NOT NULL, network boolean,
            fingerprint text NOT NULL, pages bytea[] NOT NULL, sources jsonb NOT NULL,
            status text NOT NULL DEFAULT 'queued', attempts int NOT NULL DEFAULT 0,
            available_at timestamptz NOT NULL DEFAULT now(), created_at timestamptz DEFAULT now(),
            result jsonb, error text
        );
        ALTER TABLE claim_jobs
            ADD COLUMN IF NOT EXISTS checkpoints jsonb NOT NULL DEFAULT '{}',
            ADD COLUMN IF NOT EXISTS retry_base int NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS owner text,
            ADD COLUMN IF NOT EXISTS started_at timestamptz,
            ADD COLUMN IF NOT EXISTS finished_at timestamptz;
        CREATE INDEX IF NOT EXISTS claim_queue_created ON claim_jobs(created_at DESC, claim_id);
        CREATE INDEX IF NOT EXISTS claim_queue_status ON claim_jobs(status, created_at);
        CREATE INDEX IF NOT EXISTS claim_queue_owner ON claim_jobs(owner);
        CREATE TABLE IF NOT EXISTS bill_fingerprints (
            kind text NOT NULL, digest bytea NOT NULL,
            claim_id text NOT NULL REFERENCES claim_jobs ON DELETE CASCADE,
            page int NOT NULL, visual text NOT NULL, stay_end text, amount numeric,
            PRIMARY KEY(kind, digest)
        )
    """)
    # Install the schema, safe summaries and trigger together in one PostgreSQL transaction.
    scripts = (
        "audit.sql",
        "audit_summaries.sql",
        "audit_events.sql",
        "review.sql",
        "submission.sql",
    )
    audit_sql = "\n".join(Path(__file__).with_name(name).read_text() for name in scripts)
    await pool.execute(audit_sql, timeout=60)


async def get_fingerprint(pool, claim_id: str) -> str | None:
    return await pool.fetchval("SELECT fingerprint FROM claim_jobs WHERE claim_id=$1", claim_id)


async def get_status(pool, claim_id: str) -> dict | None:
    row = await pool.fetchrow(
        """
        SELECT claim_id, network, status, attempts, sources AS pages, error, result,
            ARRAY(SELECT jsonb_object_keys(checkpoints) ORDER BY 1) AS saved_steps
        FROM claim_jobs WHERE claim_id=$1
    """,
        claim_id,
    )
    if row is None:
        return None
    return {**row, "pages": json.loads(row["pages"]), "result": json.loads(row["result"] or "null")}


async def enqueue(pool, claim_id, policy_number, network, fingerprint, pages, sources):
    return await pool.fetchval(
        """
        INSERT INTO claim_jobs(claim_id,policy_number,network,fingerprint,pages,sources)
        VALUES ($1,$2,$3,$4,$5,$6)
        ON CONFLICT (claim_id) DO UPDATE SET fingerprint=claim_jobs.fingerprint
        WHERE claim_jobs.fingerprint=EXCLUDED.fingerprint
        RETURNING claim_id
    """,
        claim_id,
        policy_number,
        network,
        fingerprint,
        pages,
        json.dumps(sources),
    )


async def acquire(pool):
    row = await pool.fetchrow(
        """
        UPDATE claim_jobs SET status='processing', attempts=attempts+1,
            started_at=COALESCE(started_at,now()),
            available_at=now()+make_interval(secs => $1), error=NULL
        WHERE claim_id = (
            SELECT claim_id FROM claim_jobs
            WHERE status IN ('queued','processing') AND available_at <= now()
            ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        RETURNING claim_id,policy_number,network,attempts,pages,checkpoints,attempts-retry_base AS attempt
    """,
        LEASE_SECONDS,
    )
    if row is None:
        return None
    return {**row, "checkpoints": json.loads(row["checkpoints"])}


async def save_step(pool, job, name, data):
    """Merge concurrent step writes without overwriting the other step."""
    return await pool.fetchval(
        """
        UPDATE claim_jobs SET checkpoints=checkpoints || $3::jsonb
        WHERE claim_id=$1 AND attempts=$2 AND status='processing'
        RETURNING true
    """,
        job["claim_id"],
        job["attempts"],
        json.dumps({name: data}),
    )


async def retry_failed(pool, claim_id):
    # Keep the lease counter monotonic and refresh policy data on a manual retry.
    return await pool.fetchval(
        """
        UPDATE claim_jobs SET status='queued', error=NULL, available_at=now(), finished_at=NULL,
            retry_base=attempts, checkpoints=checkpoints - 'policy'::text
        WHERE claim_id=$1 AND status='failed'
        RETURNING claim_id
    """,
        claim_id,
    )


async def finish(pool, job, status, result=None, error=None):
    await pool.execute(
        """
        UPDATE claim_jobs SET status=$3,result=$4,error=$5,
            finished_at=CASE WHEN $3 IN ('ready','failed') THEN clock_timestamp() END,
            checkpoints=CASE WHEN $3='ready' THEN '{}'::jsonb ELSE checkpoints END,
            available_at=now()+make_interval(secs => $6)
        WHERE claim_id=$1 AND attempts=$2 AND status='processing'
    """,
        job["claim_id"],
        job["attempts"],
        status,
        json.dumps(result),
        error,
        RETRY_DELAY_SECONDS,
    )


async def register_bills(conn, claim_id, keys):
    matches = {}
    # Consistent lock order for overlapping packets. Keep the first committed owner.
    for (kind, digest), bill in sorted(keys.items()):
        owner = await conn.fetchrow(
            """
            INSERT INTO bill_fingerprints(kind,digest,claim_id,page,visual,stay_end,amount)
            VALUES ($1,$2,$3,$4,$5,$6,$7)
            ON CONFLICT (kind,digest) DO UPDATE SET digest=EXCLUDED.digest
            RETURNING claim_id,page,visual,stay_end,amount
        """,
            kind,
            digest,
            claim_id,
            bill.page,
            str(bill.visual),
            bill.date,
            Decimal(bill.amount) if bill.amount is not None else None,
        )
        if owner["claim_id"] == claim_id:
            continue
        reason = match_reason(kind, bill, owner)
        if reason:
            matches[bill.page, owner["claim_id"], owner["page"]] = dict(
                page=bill.page,
                matched_claim_id=owner["claim_id"],
                matched_page=owner["page"],
                reason=reason,
            )
    return list(matches.values())


async def complete(pool, job, result):
    start = perf_counter()
    keys = await asyncio.to_thread(fingerprints, result["extraction"]["pages"], job["pages"])
    async with pool.acquire() as conn, conn.transaction():
        current = await conn.fetchval(
            """
            SELECT 1 FROM claim_jobs WHERE claim_id=$1 AND attempts=$2
            AND status='processing' FOR UPDATE
        """,
            job["claim_id"],
            job["attempts"],
        )
        if not current:
            return
        matches = await register_bills(conn, job["claim_id"], keys)
        result.setdefault("step_seconds", {})["bill_matching"] = perf_counter() - start
        result["duplicate_bills"] = matches
        if matches:
            result["fraud_flags"].append("duplicate_bill")
            result["reconciliation"]["requires_review"] = True
            evidence = result.get("policy_evidence", {})
            if "clauses" in evidence:
                evidence["clauses"]["7.4"] = registry(evidence["plan"], evidence["wording_sha256"])[
                    "7.4"
                ]
            if "adjudication" in result:
                result["adjudication"]["decision"] = "query"
                result["adjudication"]["review"].append("7.4 Duplicate bill")
                result["adjudication"]["reason"] = (
                    f"{result['adjudication'].get('claim_type', 'inpatient')} · query · 7.4 Duplicate bill"
                )
        await finish(conn, job, "ready", result=result)
