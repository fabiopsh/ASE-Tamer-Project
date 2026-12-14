-- Extend append-only guard to block TRUNCATE on encounter_records (US-25, HI-2).
CREATE TRIGGER trg_encounter_records_no_truncate
    BEFORE TRUNCATE ON encounter_records
    FOR EACH STATEMENT
    EXECUTE FUNCTION prevent_encounter_records_mutation();
