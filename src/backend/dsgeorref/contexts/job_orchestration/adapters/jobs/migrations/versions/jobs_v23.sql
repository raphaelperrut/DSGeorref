-- BC-010 jobs schema v23 (EPIC-070, ADR-092): the same photograph in more than one lot. What each
-- processing made of a photo is only added to, and stays as it was; which result counts is found
-- when someone looks, by the rule or by the last choice of a person. No image is kept.
CREATE TABLE jobs.photo_results (
 number bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 lot_id uuid NOT NULL REFERENCES jobs.lots(id),
 photo text NOT NULL CHECK (length(photo) BETWEEN 1 AND 300),
 photograph_sha256 text NOT NULL CHECK (photograph_sha256 ~ '^[0-9a-f]{64}$'),
 file_sha256 text CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
 state text NOT NULL CHECK (state IN ('ready', 'review')),
 facts jsonb NOT NULL CHECK (jsonb_typeof(facts) = 'object'),
 at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX photo_results_last ON jobs.photo_results (lot_id, photo, number DESC);

CREATE TABLE jobs.photo_choices (
 number bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 project_id uuid NOT NULL,
 photograph_sha256 text NOT NULL CHECK (photograph_sha256 ~ '^[0-9a-f]{64}$'),
 lot_id uuid NOT NULL REFERENCES jobs.lots(id),
 photo text NOT NULL CHECK (length(photo) BETWEEN 1 AND 300),
 chosen boolean NOT NULL,
 decided_by uuid NOT NULL,
 person text NOT NULL CHECK (length(person) > 0),
 at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX photo_choices_last
 ON jobs.photo_choices (project_id, photograph_sha256, number DESC);

CREATE FUNCTION jobs.guard_photo_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' AND TG_TABLE_NAME = 'photo_results' AND EXISTS (
  SELECT 1 FROM jobs.lots WHERE id = OLD.lot_id AND deleted_at IS NOT NULL
 ) THEN
  RETURN OLD; -- it goes with the lot a person deleted
 END IF;
 RAISE EXCEPTION 'the history of a photo never changes' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER guard_photo_results BEFORE UPDATE OR DELETE ON jobs.photo_results
FOR EACH ROW EXECUTE FUNCTION jobs.guard_photo_history();
CREATE TRIGGER guard_photo_choices BEFORE UPDATE OR DELETE ON jobs.photo_choices
FOR EACH ROW EXECUTE FUNCTION jobs.guard_photo_history();
REVOKE ALL ON jobs.photo_results, jobs.photo_choices FROM PUBLIC;
REVOKE ALL ON FUNCTION jobs.guard_photo_history() FROM PUBLIC;
