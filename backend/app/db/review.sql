ALTER TABLE claim_jobs ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS claim_revisions (
    claim_id text NOT NULL REFERENCES claim_jobs,
    revision integer NOT NULL,
    result jsonb NOT NULL,
    PRIMARY KEY (claim_id, revision)
);

CREATE OR REPLACE TRIGGER immutable_revisions BEFORE UPDATE OR DELETE OR TRUNCATE
    ON claim_revisions FOR EACH STATEMENT EXECUTE FUNCTION protect_claim_events();
CREATE OR REPLACE TRIGGER no_direct_revisions BEFORE INSERT ON claim_revisions
    FOR EACH ROW WHEN (pg_trigger_depth() = 0) EXECUTE FUNCTION protect_claim_events();

-- Keep sensitive snapshots separate from the operational audit summaries.
CREATE OR REPLACE FUNCTION save_review_revision() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    review jsonb := NEW.result->'review';
BEGIN
    IF NEW.revision <> OLD.revision + 1 OR OLD.result #>> '{review,decision}' IS NOT NULL THEN
        RAISE EXCEPTION 'Invalid review transition';
    END IF;
    IF OLD.revision=0 THEN
        INSERT INTO claim_revisions VALUES (OLD.claim_id,0,OLD.result);
    END IF;
    INSERT INTO claim_revisions VALUES (NEW.claim_id,NEW.revision,NEW.result);
    -- Network confirmation already has a dedicated audit event.
    IF OLD.network IS NOT DISTINCT FROM NEW.network THEN
        PERFORM record_claim_event(NEW, review->>'action','officer',review->>'reason',
            ruling_summary(OLD.result->'adjudication') || jsonb_build_object('revision',OLD.revision),
            ruling_summary(NEW.result->'adjudication') || jsonb_build_object(
                'revision',NEW.revision,'active_seconds',review->'active_seconds','final_decision',review->'decision',
                'final_amount',review->'payable_amount','changed_fields',review->'changed_fields',
                'result_sha256',evidence_hash(NEW.result)));
    END IF;
    RETURN NEW;
END
$$;
CREATE OR REPLACE TRIGGER review_history AFTER UPDATE OF revision ON claim_jobs
    FOR EACH ROW WHEN (OLD.revision IS DISTINCT FROM NEW.revision)
    EXECUTE FUNCTION save_review_revision();
