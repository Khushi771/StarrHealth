"""One durable job per claim. The attempt number fences off expired workers."""

import json


async def initialize(pool):
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS claim_jobs (
            claim_id text PRIMARY KEY, policy_number text NOT NULL, network boolean,
            fingerprint text NOT NULL, pages bytea[] NOT NULL, sources jsonb NOT NULL,
            status text NOT NULL DEFAULT 'queued', attempts int NOT NULL DEFAULT 0,
            available_at timestamptz NOT NULL DEFAULT now(), created_at timestamptz DEFAULT now(),
            result jsonb, error text
        )
    """)


async def get_fingerprint(pool, claim_id: str) -> str | None:
    return await pool.fetchval("SELECT fingerprint FROM claim_jobs WHERE claim_id=$1", claim_id)


async def get_status(pool, claim_id: str) -> dict | None:
    row = await pool.fetchrow(
        """
        SELECT claim_id, network, status, attempts, sources AS pages, error, result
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
    return await pool.fetchrow("""
        UPDATE claim_jobs SET status='processing', attempts=attempts+1,
            available_at=now()+interval '5 minutes', error=NULL
        WHERE claim_id = (
            SELECT claim_id FROM claim_jobs
            WHERE status IN ('queued','processing') AND available_at <= now()
            ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        RETURNING claim_id,policy_number,attempts,pages
    """)


async def finish(pool, job, status, result=None, error=None):
    await pool.execute(
        """
        UPDATE claim_jobs SET status=$3,result=$4,error=$5,
            available_at=now()+interval '5 seconds'
        WHERE claim_id=$1 AND attempts=$2 AND status='processing'
    """,
        job["claim_id"],
        job["attempts"],
        status,
        json.dumps(result),
        error,
    )
