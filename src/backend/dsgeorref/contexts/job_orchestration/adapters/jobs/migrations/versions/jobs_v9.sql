-- BC-010 jobs schema v9 (EPIC-067 Lote 3): an item can be paused on its own.
-- A paused item starts nothing new: its running stage finishes, its next one waits for the
-- resume. Only an open item whose cancellation was not requested can be paused; closing or
-- cancelling it clears the pause.

ALTER TABLE jobs.items
 ADD COLUMN paused_at timestamptz,
 ADD CONSTRAINT items_pause_only_when_open
   CHECK (paused_at IS NULL OR (state IN ('pending','running') AND cancel_requested_at IS NULL));

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
