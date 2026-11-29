-- BC-010 jobs schema v8 (EPIC-019 Lote 3): where a running attempt holds its VRAM.
-- A stage's VRAM is reserved on one GPU device (gpu_device); a gpu stage that ran on CPU
-- instead records fallback = 'cpu' and holds no VRAM. Both are fixed with the lease.

ALTER TABLE jobs.attempts DISABLE TRIGGER guard_attempt;
ALTER TABLE jobs.attempts
 ADD COLUMN gpu_device integer CHECK (gpu_device >= 0),
 ADD COLUMN fallback text CHECK (fallback = 'cpu'),
 ADD CONSTRAINT attempts_placement CHECK (
   (gpu_device IS NULL OR reserved_vram_bytes > 0)
   AND (fallback IS NULL OR (gpu_device IS NULL AND reserved_vram_bytes = 0)));
ALTER TABLE jobs.attempts ENABLE TRIGGER guard_attempt;

CREATE OR REPLACE FUNCTION jobs.guard_attempt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR OLD.state <> 'running'
    OR (NEW.id, NEW.work_unit_id, NEW.job_id, NEW.number, NEW.owner, NEW.fencing_token, NEW.started_at,
        NEW.spec_digest, NEW.reserved_memory_bytes, NEW.reserved_cpu_millicores,
        NEW.reserved_temp_disk_bytes, NEW.reserved_vram_bytes, NEW.gpu_device, NEW.fallback)
       IS DISTINCT FROM (OLD.id, OLD.work_unit_id, OLD.job_id, OLD.number, OLD.owner, OLD.fencing_token,
        OLD.started_at, OLD.spec_digest, OLD.reserved_memory_bytes, OLD.reserved_cpu_millicores,
        OLD.reserved_temp_disk_bytes, OLD.reserved_vram_bytes, OLD.gpu_device, OLD.fallback) THEN
  RAISE EXCEPTION 'an attempt leaves running exactly once' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
