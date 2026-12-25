-- Record only actual changes. Repeated uploads and stale attempts produce no events.
CREATE OR REPLACE FUNCTION audit_claim_change() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    step text;
    checkpoint jsonb;
    previous jsonb;
    current_state jsonb;
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM record_claim_event(NEW,'claim_queued','api','Packet accepted',NULL,
            jsonb_build_object('status',NEW.status,'input_sha256',NEW.fingerprint,
                               'pages',jsonb_array_length(NEW.sources),'network',NEW.network));
        RETURN NEW;
    END IF;

    IF OLD.owner IS DISTINCT FROM NEW.owner THEN
        PERFORM record_claim_event(NEW,'owner_changed','officer','Queue assignment changed',
            jsonb_build_object('owner',OLD.owner),jsonb_build_object('owner',NEW.owner));
    END IF;
    IF OLD.network IS DISTINCT FROM NEW.network THEN
        PERFORM record_claim_event(NEW,'network_confirmed','officer','Hospital network confirmed and repriced',
            ruling_summary(OLD.result->'adjudication'),ruling_summary(NEW.result->'adjudication'));
    END IF;

    IF NEW.status='processing' AND NEW.checkpoints IS DISTINCT FROM OLD.checkpoints THEN
        FOR step, checkpoint IN
            SELECT key, value FROM jsonb_each(NEW.checkpoints)
            WHERE value IS DISTINCT FROM (OLD.checkpoints->key)
        LOOP
            PERFORM record_claim_event(NEW,'checkpoint_saved','worker','Validated processing step saved',
                jsonb_build_object('evidence_sha256',evidence_hash(OLD.checkpoints->step)),
                checkpoint_summary(step,checkpoint));
        END LOOP;
    END IF;

    -- Only a status transition or reclaimed lease changes the processing history.
    IF NEW.status=OLD.status AND NEW.attempts=OLD.attempts THEN
        RETURN NEW;
    END IF;
    previous := jsonb_build_object('status',OLD.status,'error',OLD.error,'attempt',OLD.attempts);
    current_state := jsonb_build_object('status',NEW.status,'error',NEW.error,'attempt',NEW.attempts);
    IF NEW.status='processing' THEN
        PERFORM record_claim_event(NEW,'processing_started','worker',
            CASE WHEN OLD.status='processing' THEN 'Expired lease reclaimed' ELSE 'Worker acquired job' END,
            previous,current_state || jsonb_build_object('available_steps',
                ARRAY(SELECT jsonb_object_keys(NEW.checkpoints) ORDER BY 1)));
    ELSIF NEW.status='queued' AND OLD.status='failed' THEN
        PERFORM record_claim_event(NEW,'retry_requested','officer','Manual retry requested',previous,current_state);
    ELSIF NEW.status IN ('queued','failed') THEN
        PERFORM record_claim_event(NEW,
            CASE WHEN NEW.status='queued' THEN 'retry_scheduled' ELSE 'processing_failed' END,
            'worker',coalesce(NEW.error,'Processing interrupted'),previous,current_state);
    ELSIF NEW.status='ready' THEN
        PERFORM record_claim_event(NEW,'evidence_checked','worker',
            'Reconciliation and fraud checks completed', NULL, evidence_summary(NEW.result));
        PERFORM record_claim_event(NEW,'recommendation_ready','worker',
            'Provisional recommendation saved', previous,
            current_state || ruling_summary(NEW.result->'adjudication') ||
            jsonb_build_object('result_sha256',evidence_hash(NEW.result)));
    END IF;
    RETURN NEW;
END
$$;

CREATE OR REPLACE TRIGGER claim_history AFTER INSERT OR UPDATE ON claim_jobs
    FOR EACH ROW EXECUTE FUNCTION audit_claim_change();
