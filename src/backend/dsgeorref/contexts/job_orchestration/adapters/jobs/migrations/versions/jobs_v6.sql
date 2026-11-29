-- BC-010 jobs schema v6 (EPIC-019 Lote 1): Resource Governor reservations and deferral.
-- A running attempt holds the demand of its stage (REQ-RES-001); the sum over running
-- attempts is what the machine has reserved. A stage that does not fit waits pending
-- with the reason (REQ-DIS-002). Existing attempts reserve nothing.

ALTER TABLE jobs.attempts DISABLE TRIGGER guard_attempt;
ALTER TABLE jobs.attempts
 ADD COLUMN reserved_memory_bytes bigint NOT NULL DEFAULT 0 CHECK (reserved_memory_bytes >= 0),
 ADD COLUMN reserved_cpu_millicores integer NOT NULL DEFAULT 0 CHECK (reserved_cpu_millicores >= 0),
 ADD COLUMN reserved_temp_disk_bytes bigint NOT NULL DEFAULT 0 CHECK (reserved_temp_disk_bytes >= 0),
 ADD COLUMN reserved_vram_bytes bigint NOT NULL DEFAULT 0 CHECK (reserved_vram_bytes >= 0);
ALTER TABLE jobs.attempts ENABLE TRIGGER guard_attempt;

-- The reservation is fixed with the lease: an attempt leaves running exactly once.
CREATE OR REPLACE FUNCTION jobs.guard_attempt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR OLD.state <> 'running'
    OR (NEW.id, NEW.work_unit_id, NEW.job_id, NEW.number, NEW.owner, NEW.fencing_token, NEW.started_at,
        NEW.spec_digest, NEW.reserved_memory_bytes, NEW.reserved_cpu_millicores,
        NEW.reserved_temp_disk_bytes, NEW.reserved_vram_bytes)
       IS DISTINCT FROM (OLD.id, OLD.work_unit_id, OLD.job_id, OLD.number, OLD.owner, OLD.fencing_token,
        OLD.started_at, OLD.spec_digest, OLD.reserved_memory_bytes, OLD.reserved_cpu_millicores,
        OLD.reserved_temp_disk_bytes, OLD.reserved_vram_bytes) THEN
  RAISE EXCEPTION 'an attempt leaves running exactly once' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE INDEX attempts_running ON jobs.attempts (state) WHERE state = 'running';

ALTER TABLE jobs.work_units ADD COLUMN wait_reason text
 CHECK (wait_reason IS NULL OR wait_reason IN
   ('capacity_unknown','capacity_stale','memory','cpu','temp_disk','vram'));

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
