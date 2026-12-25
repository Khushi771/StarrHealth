-- Only an explicit officer action can queue an immutable, final review revision.
CREATE TABLE IF NOT EXISTS core_submissions (
    claim_id text PRIMARY KEY,
    revision integer NOT NULL,
    FOREIGN KEY (claim_id,revision) REFERENCES claim_revisions,
    request_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    decision text NOT NULL CHECK(decision IN ('approve','partial','reject')),
    amount numeric(14,2) NOT NULL CHECK(amount >= 0),
    authorized_by text NOT NULL,
    state text NOT NULL DEFAULT 'queued' CHECK(state IN
        ('queued','processing','retry','reconciled','conflict','failed')),
    check_only boolean NOT NULL DEFAULT false,
    attempts integer NOT NULL DEFAULT 0,
    sends integer NOT NULL DEFAULT 0,
    reference text,
    receipt_status text,
    observed jsonb,
    error text,
    available_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS core_pending ON core_submissions(available_at)
    WHERE state IN ('queued','processing','retry');

CREATE OR REPLACE FUNCTION audit_core_submission() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    job claim_jobs;
    actor text := CASE WHEN NEW.state='queued' THEN 'officer' ELSE 'worker' END;
BEGIN
    SELECT * INTO job FROM claim_jobs WHERE claim_id=NEW.claim_id;
    PERFORM record_claim_event(job,'core_' || NEW.state, actor,coalesce(NEW.error,'Core submission ' || NEW.state),
        jsonb_build_object('state',OLD.state,'reference',OLD.reference),
        jsonb_build_object('state',NEW.state,'revision',NEW.revision,'request_id',NEW.request_id,
             'decision',NEW.decision,'payable_amount',NEW.amount,'reference',NEW.reference,
             'receipt_status',NEW.receipt_status,'observed',NEW.observed,
             'attempts',NEW.attempts,'sends',NEW.sends,'check_only',NEW.check_only));
    RETURN NEW;
END
$$;
CREATE OR REPLACE TRIGGER core_history AFTER INSERT OR UPDATE ON core_submissions
    FOR EACH ROW EXECUTE FUNCTION audit_core_submission();
