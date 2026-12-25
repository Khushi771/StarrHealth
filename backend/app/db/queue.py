"""Read only queue columns for lists. Fetch evidence and images on demand."""

import json

from app.schemas.queue import Filters, QueueQuery

SUMMARY = """
    SELECT claim_id, revision, policy_number, owner, status, attempts, error,
        created_at, started_at, finished_at,
        result #>> '{review,decision}' AS final_decision,
        (result #>> '{review,payable_amount}')::numeric AS final_payable_amount,
        CASE WHEN result #>> '{review,decision}' IS NOT NULL THEN
            EXTRACT(epoch FROM (result #>> '{review,reviewed_at}')::timestamptz-created_at)::float
        END AS final_turnaround_seconds,
        jsonb_array_length(sources) AS page_count,
        COALESCE(network,(result #>> '{adjudication,network}')::boolean) AS network,
        result #>> '{extraction,patient_name}' AS patient_name,
        result #>> '{reconciliation,fields,hospital_name,value}' AS hospital_name,
        result #>> '{extraction,admission_date}' AS admission_date,
        (result #>> '{extraction,total_billed}')::numeric AS total_billed,
        (result #>> '{adjudication,payable_amount}')::numeric AS payable_amount,
        result #>> '{adjudication,decision}' AS decision,
        result #>> '{adjudication,claim_type}' AS claim_type,
        ARRAY(SELECT jsonb_array_elements_text(result->'fraud_flags')) AS fraud_flags,
        ARRAY(SELECT jsonb_object_keys(checkpoints) ORDER BY 1) AS saved_steps,
        CASE WHEN status='failed' THEN 'failed'
             WHEN status!='ready' THEN 'pending'
             WHEN result #>> '{review,action}'='approve' THEN 'approved'
             WHEN result #>> '{review,action}'='override' THEN 'overridden'
             WHEN result #>> '{review,action}'='request_evidence' THEN 'evidence_requested'
             WHEN result #>> '{adjudication,decision}' IS NULL
               OR result #>> '{adjudication,decision}'='query'
               OR result #>> '{reconciliation,requires_review}'='true'
               OR result #>> '{policy_evidence,requires_review}'='true'
               OR jsonb_array_length(result->'fraud_flags')>0 THEN 'needs_review'
             ELSE 'awaiting_approval' END AS review_status,
        CASE WHEN status='queued' AND started_at IS NULL
             THEN EXTRACT(epoch FROM now()-created_at)::float
             ELSE EXTRACT(epoch FROM started_at-created_at)::float END AS queue_seconds,
        CASE WHEN status='processing' THEN EXTRACT(epoch FROM now()-started_at)::float
             ELSE EXTRACT(epoch FROM finished_at-started_at)::float END AS processing_seconds,
        CASE WHEN status='ready' THEN EXTRACT(epoch FROM finished_at-created_at)::float END AS turnaround_seconds
    FROM claim_jobs
"""


def filtered(query: Filters):
    conditions, args = [], []
    for name in (
        "status",
        "decision",
        "final_decision",
        "claim_type",
        "review_status",
        "owner",
        "network",
    ):
        value = getattr(query, name)
        if value is not None:
            args.append(value)
            conditions.append(f"{name} = ${len(args)}")
    if query.q:
        args.append(query.q)
        # Treat % and _ literally, including in claim IDs.
        columns = ("claim_id", "policy_number", "patient_name", "hospital_name")
        conditions.append(
            "("
            + " OR ".join(
                f"strpos(lower({column}),lower(${len(args)}::text))>0" for column in columns
            )
            + ")"
        )
    if query.fraud_flag:
        args.append(query.fraud_flag)
        conditions.append(f"${len(args)} = ANY(fraud_flags)")
    if query.flagged is not None:
        conditions.append(
            "cardinality(fraud_flags)>0" if query.flagged else "cardinality(fraud_flags)=0"
        )
    if query.unassigned is not None:
        conditions.append("owner IS NULL" if query.unassigned else "owner IS NOT NULL")
    where = " AND ".join(conditions) or "TRUE"
    return f"SELECT * FROM ({SUMMARY}) AS summary WHERE {where}", args


async def list_claims(pool, query: QueueQuery):
    sql, args = filtered(query)
    # Both count and page use a single snapshot even when workers complete jobs.
    order = f"{query.sort} {query.order} NULLS LAST, claim_id ASC"
    async with pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
        total = await conn.fetchval(f"SELECT count(*) FROM ({sql}) AS matching", *args)
        rows = await conn.fetch(
            f"{sql} ORDER BY {order} LIMIT ${len(args) + 1} OFFSET ${len(args) + 2}",
            *args,
            query.page_size,
            (query.page - 1) * query.page_size,
        )
    return dict(
        total=total, page=query.page, page_size=query.page_size, items=[dict(row) for row in rows]
    )


async def metrics(pool, query: Filters):
    sql, args = filtered(query)
    row = await pool.fetchrow(
        f"""
        SELECT count(*) AS total,
            count(*) FILTER (WHERE status='queued') AS queued,
            count(*) FILTER (WHERE status='processing') AS processing,
            count(*) FILTER (WHERE status='ready') AS ready,
            count(*) FILTER (WHERE status='failed') AS failed,
            count(*) FILTER (WHERE review_status='needs_review') AS needs_review,
            count(*) FILTER (WHERE review_status='awaiting_approval') AS awaiting_approval,
            count(*) FILTER (WHERE cardinality(fraud_flags)>0) AS flagged,
            count(*) FILTER (WHERE review_status='approved') AS approved,
            count(*) FILTER (WHERE review_status='overridden') AS overridden,
            count(*) FILTER (WHERE review_status='evidence_requested') AS evidence_requested,
            count(*) FILTER (WHERE review_status='overridden')::float /
                nullif(count(final_decision),0) AS override_rate,
            avg(final_turnaround_seconds) AS mean_final_turnaround_seconds,
            count(turnaround_seconds) AS timed_ready,
            avg(queue_seconds) FILTER (WHERE turnaround_seconds IS NOT NULL) AS mean_queue_seconds,
            avg(processing_seconds) FILTER (WHERE turnaround_seconds IS NOT NULL) AS mean_processing_seconds,
            avg(turnaround_seconds) AS mean_turnaround_seconds,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY turnaround_seconds) AS median_turnaround_seconds,
            percentile_cont(0.95) WITHIN GROUP (ORDER BY turnaround_seconds) AS p95_turnaround_seconds,
            max(EXTRACT(epoch FROM now()-created_at)::float) FILTER (WHERE status='queued') AS oldest_queued_seconds
        FROM ({sql}) AS matching
    """,
        *args,
    )
    return dict(row)


async def details(pool, claim_id):
    row = await pool.fetchrow(
        f"""
        SELECT summary.*, j.sources, j.result
        FROM ({SUMMARY}) summary JOIN claim_jobs j USING(claim_id)
        WHERE claim_id=$1
    """,
        claim_id,
    )
    if row is None:
        return None
    item = dict(row)
    item["result"] = json.loads(item["result"] or "null")
    item["pages"] = [
        dict(source, page_number=i, url=f"/api/claims/{claim_id}/pages/{i}")
        for i, source in enumerate(json.loads(item.pop("sources")), 1)
    ]
    return item


async def page_image(pool, claim_id, page_number):
    return await pool.fetchval(
        "SELECT pages[$2::int] FROM claim_jobs WHERE claim_id=$1", claim_id, page_number
    )


async def assign(pool, claim_id, choice):
    return await pool.fetchval(
        """
        UPDATE claim_jobs SET owner=$2 WHERE claim_id=$1
        AND owner IS NOT DISTINCT FROM $3::text RETURNING claim_id
    """,
        claim_id,
        choice.owner,
        choice.expected_owner,
    )


async def officer_activity(pool):
    rows = await pool.fetch("""
        SELECT actor_id, count(*) AS actions, count(DISTINCT claim_id) AS claims,
               count(*) FILTER (WHERE event_type='approve') AS accepted,
               count(*) FILTER (WHERE event_type='override') AS overrides,
               count(*) FILTER (WHERE event_type='correct') AS corrections,
               count(*) FILTER (WHERE event_type='request_evidence') AS requests,
               count(after_state->>'active_seconds') AS timed,
               sum((after_state->>'active_seconds')::int) AS active_seconds
        FROM claim_events WHERE actor_type='officer'
        GROUP BY actor_id ORDER BY actions DESC, actor_id
    """)
    return [dict(row) for row in rows]
