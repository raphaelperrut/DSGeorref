-- BC-010 jobs schema v21 (EPIC-037, ADR-089): what a finished lot delivered, copied from its
-- output folder so that it is still known when the folder is moved or deleted. The folder is the
-- origin: while it is there, a copy of another content is made again. No image is kept.
CREATE TABLE jobs.lot_results (
 lot_id uuid PRIMARY KEY REFERENCES jobs.lots(id),
 fingerprint text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
 format text NOT NULL CHECK (format IN ('readable', 'newer')),
 georeferenced integer NOT NULL CHECK (georeferenced >= 0),
 others integer NOT NULL CHECK (others >= 0),
 sheets text[] NOT NULL,
 inom text[] NOT NULL,
 outline jsonb NOT NULL CHECK (jsonb_typeof(outline) = 'array'),
 without_place text[] NOT NULL,
 kept_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE jobs.lot_photos (
 lot_id uuid NOT NULL REFERENCES jobs.lot_results(lot_id) ON DELETE CASCADE,
 place integer NOT NULL CHECK (place >= 0),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 300),
 state text NOT NULL CHECK (state IN ('ready', 'review', 'none')),
 facts jsonb NOT NULL CHECK (jsonb_typeof(facts) = 'object'),
 shape jsonb CHECK (jsonb_typeof(shape) = 'object'),
 PRIMARY KEY (lot_id, name)
);
REVOKE ALL ON jobs.lot_results, jobs.lot_photos FROM PUBLIC;
