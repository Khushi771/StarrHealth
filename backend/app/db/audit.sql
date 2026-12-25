-- One correlation ID survives worker restarts, retries and owner changes.
-- Adding a volatile UUID default in the same ALTER would rewrite stored page data.
ALTER TABLE claim_jobs ADD COLUMN IF NOT EXISTS correlation_id uuid;
ALTER TABLE claim_jobs ALTER COLUMN correlation_id SET DEFAULT gen_random_uuid();
UPDATE claim_jobs SET correlation_id=gen_random_uuid() WHERE correlation_id IS NULL;
ALTER TABLE claim_jobs ALTER COLUMN correlation_id SET NOT NULL;

CREATE TABLE IF NOT EXISTS claim_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    claim_id text NOT NULL REFERENCES claim_jobs(claim_id),
    correlation_id uuid NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempt int NOT NULL,
    event_type text NOT NULL,
    actor_type text NOT NULL,
    actor_id text,
    reason text NOT NULL,
    before_state jsonb,
    after_state jsonb
);
CREATE INDEX IF NOT EXISTS claim_events_history ON claim_events(claim_id,event_id);

CREATE OR REPLACE FUNCTION protect_claim_events() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Claim history is append-only' USING ERRCODE='42501';
END
$$;
CREATE OR REPLACE TRIGGER immutable_history BEFORE UPDATE OR DELETE OR TRUNCATE
    ON claim_events FOR EACH STATEMENT EXECUTE FUNCTION protect_claim_events();
CREATE OR REPLACE TRIGGER no_direct_events BEFORE INSERT ON claim_events
    FOR EACH ROW WHEN (pg_trigger_depth() = 0) EXECUTE FUNCTION protect_claim_events();

-- All event types use the same writer and transaction-local officer attribution.
CREATE OR REPLACE FUNCTION record_claim_event(
    job claim_jobs, kind text, actor text, why text, previous jsonb, current_state jsonb
) RETURNS void LANGUAGE sql AS $$
    INSERT INTO claim_events(claim_id,correlation_id,attempt,event_type,actor_type,
                             actor_id,reason,before_state,after_state)
    VALUES (job.claim_id,job.correlation_id,job.attempts,kind,actor,
        CASE WHEN actor='officer' THEN nullif(current_setting('starr.officer_id',true),'')
             ELSE actor END,
        CASE WHEN actor='officer' THEN coalesce(nullif(current_setting('starr.action_reason',true),''),why)
             ELSE why END,
        previous,current_state)
$$;
