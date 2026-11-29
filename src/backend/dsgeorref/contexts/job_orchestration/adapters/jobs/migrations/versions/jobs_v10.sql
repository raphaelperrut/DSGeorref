-- BC-010 jobs schema v10 (EPIC-068 Lote 2): a job's priority, set by an administrator.
-- low, normal or high: it orders the queue and multiplies the aging of the job's stages;
-- it never relaxes a budget, the interactive reserve, a circuit breaker or a share.

ALTER TABLE jobs.jobs
 ADD COLUMN priority text NOT NULL DEFAULT 'normal'
   CONSTRAINT jobs_priority CHECK (priority IN ('low','normal','high'));

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
