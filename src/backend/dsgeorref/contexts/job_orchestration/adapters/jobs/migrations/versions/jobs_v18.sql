-- BC-010 jobs schema v18 (EPIC-033): the approximate place of a lot, and the order to go on
-- without enough disk.
ALTER TABLE jobs.lots
 ADD COLUMN region text CHECK (length(region) BETWEEN 1 AND 120),
 ADD COLUMN region_sheets jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(region_sheets) = 'array'),
 ADD COLUMN proceed boolean NOT NULL DEFAULT false,
 ADD CONSTRAINT lots_region CHECK ((region IS NULL) = (jsonb_array_length(region_sheets) = 0));
