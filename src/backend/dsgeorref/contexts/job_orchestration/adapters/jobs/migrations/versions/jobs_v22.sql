-- BC-010 jobs schema v22 (EPIC-049, ADR-090): what each delivered photo was made from, one line
-- for each thing with a SHA-256, so that it is known which lots use a scene, a model or a profile.
-- Copied with the photo (v21). `step` is what used it: today `georeference` and `render`; a
-- correction made by a person will be one more.
CREATE TABLE jobs.lot_origins (
 lot_id uuid NOT NULL,
 photo text NOT NULL,
 step text NOT NULL CHECK (step ~ '^[a-z][a-z_]{0,40}$'),
 role text NOT NULL CHECK (role ~ '^[a-z][a-z0-9_-]{0,63}$'),
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 255),
 version text,
 sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY (lot_id, photo, step, role, name),
 FOREIGN KEY (lot_id, photo) REFERENCES jobs.lot_photos(lot_id, name) ON DELETE CASCADE
);
CREATE INDEX lot_origins_sha256 ON jobs.lot_origins (sha256);
REVOKE ALL ON jobs.lot_origins FROM PUBLIC;
