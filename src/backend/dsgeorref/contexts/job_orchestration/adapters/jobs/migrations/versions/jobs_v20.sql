-- BC-010 jobs schema v20 (EPIC-035, EPIC-064, ADR-086): what people decided about the photos the
-- verifier left for them. Only added to: a change of mind is another row, and the last one counts.
CREATE TABLE jobs.lot_reviews (
 number bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 lot_id uuid NOT NULL REFERENCES jobs.lots(id),
 photo text NOT NULL CHECK (length(photo) BETWEEN 1 AND 300),
 decision text NOT NULL CHECK (decision IN ('approved', 'refused')),
 verdict_sha256 text NOT NULL CHECK (verdict_sha256 ~ '^[0-9a-f]{64}$'),
 decided_by uuid NOT NULL,
 reviewer text NOT NULL CHECK (length(reviewer) > 0),
 at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX lot_reviews_last ON jobs.lot_reviews (lot_id, photo, number DESC);

CREATE FUNCTION jobs.guard_lot_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'a decision of a review never changes' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER guard_lot_review BEFORE UPDATE OR DELETE ON jobs.lot_reviews
FOR EACH ROW EXECUTE FUNCTION jobs.guard_lot_review();
REVOKE ALL ON jobs.lot_reviews FROM PUBLIC;
REVOKE ALL ON FUNCTION jobs.guard_lot_review() FROM PUBLIC;
