"""Durable SOAP outbox. No database transaction spans a network call."""

import json

from app.core.worker_constants import LEASE_SECONDS


async def get(conn, claim_id):
    row = await conn.fetchrow("SELECT * FROM core_submissions WHERE claim_id=$1", claim_id)
    if not row:
        return None
    return {**row, "observed": json.loads(row["observed"] or "null")}


async def enqueue(conn, claim_id, revision, officer):
    await conn.execute(
        """
        INSERT INTO core_submissions(claim_id,revision,decision,amount,authorized_by)
        SELECT claim_id,revision,result #>> '{review,decision}',
               (result #>> '{review,payable_amount}')::numeric,$3
        FROM claim_revisions WHERE claim_id=$1 AND revision=$2
        AND result #>> '{review,action}' IN ('approve','override')
        AND result #>> '{review,decision}' IN ('approve','partial','reject')
        ON CONFLICT (claim_id) DO NOTHING
    """,
        claim_id,
        revision,
        officer,
    )
    return await get(conn, claim_id)


async def acquire(pool):
    return await pool.fetchrow(
        """
        UPDATE core_submissions SET state='processing', attempts=attempts+1,
            available_at=now()+make_interval(secs => $1),updated_at=now()
        WHERE claim_id=(
            SELECT claim_id FROM core_submissions
            WHERE state IN ('queued','retry','processing') AND available_at<=now()
            ORDER BY available_at,claim_id LIMIT 1 FOR UPDATE SKIP LOCKED
        ) RETURNING *
    """,
        LEASE_SECONDS,
    )


async def mark_sending(pool, job):
    return await pool.fetchval(
        """
        UPDATE core_submissions SET sends=sends+1,updated_at=now()
        WHERE claim_id=$1 AND attempts=$2 AND state='processing' AND reference IS NULL
        RETURNING true
    """,
        job["claim_id"],
        job["attempts"],
    )


async def save_receipt(pool, job, reference, status):
    return await pool.fetchrow(
        """
        UPDATE core_submissions SET reference=$3,receipt_status=$4,updated_at=now()
        WHERE claim_id=$1 AND attempts=$2 AND state='processing'
        RETURNING *
    """,
        job["claim_id"],
        job["attempts"],
        reference,
        status,
    )


async def finish(pool, job, state, error=None, observed=None, delay=0):
    await pool.execute(
        """
        UPDATE core_submissions SET state=$3,error=$4,observed=coalesce($5::jsonb,observed),
            available_at=now()+make_interval(secs => $6),updated_at=now()
        WHERE claim_id=$1 AND attempts=$2 AND state='processing'
    """,
        job["claim_id"],
        job["attempts"],
        state,
        error,
        json.dumps(observed) if observed else None,
        delay,
    )
