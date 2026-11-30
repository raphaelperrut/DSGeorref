-- BC-010 jobs schema v12 (EPIC-069 Lote 1): a stage held by its project's quota of
-- concurrent stages waits with its own reason, project_quota, instead of project_share.

ALTER TABLE jobs.work_units DROP CONSTRAINT work_units_wait_reason_check;
ALTER TABLE jobs.work_units ADD CONSTRAINT work_units_wait_reason_check
 CHECK (wait_reason IS NULL OR wait_reason IN
   ('capacity_unknown','capacity_stale','circuit_open','project_quota','project_share','job_share',
    'memory','cpu','temp_disk','vram','interactive_reserve','aging'));

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
