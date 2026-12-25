-- Store only trace references and selected operational fields, never entire packets.
CREATE OR REPLACE FUNCTION evidence_hash(payload jsonb) RETURNS text
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT encode(sha256(convert_to(payload::text,'UTF8')), 'hex')
$$;

CREATE OR REPLACE FUNCTION ruling_summary(payload jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_build_object(
        'decision', payload->'decision',
        'payable_amount', payload->'payable_amount',
        'claim_type', payload->'claim_type',
        'network', payload->'network',
        'copay_rate', payload->'copay_rate',
        'rules_version', payload->'version',
        'wording_sha256', payload->'wording_sha256',
        'ruling_sha256', evidence_hash(payload),
        'deductions', (
            SELECT jsonb_build_object(
                'excluded', sum(excluded), 'prorated', sum(prorated),
                'sub_limit', sum(sub_limit), 'copay', sum(copay),
                'annual_limit', sum(annual_limit)
            )
            FROM jsonb_to_recordset(payload->'lines') AS line(
                excluded numeric, prorated numeric, sub_limit numeric,
                copay numeric, annual_limit numeric
            )
        )
    )
$$;

CREATE OR REPLACE FUNCTION evidence_summary(payload jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_build_object(
        'fraud_flags', payload->'fraud_flags',
        'requires_review', payload #> '{reconciliation,requires_review}',
        'extraction_sha256', evidence_hash(payload->'extraction'),
        'policy_sha256', evidence_hash(payload->'policy'),
        'model', payload->'model',
        'extraction_version', payload->'extraction_version',
        'clause_status', payload #> '{policy_evidence,status}',
        'clause_version', payload #> '{policy_evidence,version}',
        'citations_sha256', evidence_hash(payload->'policy_evidence')
    )
$$;

CREATE OR REPLACE FUNCTION checkpoint_summary(step text, payload jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_strip_nulls(jsonb_build_object(
        'step', step, 'evidence_sha256', evidence_hash(payload),
        'model', payload->'model', 'extraction_version', payload->'extraction_version',
        'request_sha256', payload->'signature'
    ))
$$;
