-- Add precomputed has_children flag to location_spans so cascading UI selectors
-- know whether a location is a leaf or expandable without extra queries.

ALTER TABLE location_spans
ADD COLUMN has_children INTEGER NOT NULL DEFAULT 0
    CHECK (has_children IN (0, 1));
