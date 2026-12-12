-- Optimize database for low-read cascading locations and multi-year temporal history.
-- Drops raw per-row Excel extraction JSON columns from source_record_versions
-- and adds release_seq + temporal location_spans for O(children) hierarchy queries.

ALTER TABLE releases
ADD COLUMN release_seq INTEGER;

WITH ordered AS (
    SELECT
        release_id,
        ROW_NUMBER() OVER (ORDER BY publication_date ASC, release_id ASC) AS seq
    FROM releases
)
UPDATE releases
SET release_seq = (
    SELECT seq FROM ordered WHERE ordered.release_id = releases.release_id
);

CREATE UNIQUE INDEX ux_releases_seq
    ON releases (release_seq);

ALTER TABLE source_record_versions DROP COLUMN source_values_json;
ALTER TABLE source_record_versions DROP COLUMN normalization_events_json;

CREATE TABLE location_spans (
    span_id INTEGER PRIMARY KEY AUTOINCREMENT,
    psgc_code TEXT NOT NULL CHECK (length(psgc_code) = 10),
    parent_psgc_code TEXT CHECK (parent_psgc_code IS NULL OR length(parent_psgc_code) = 10),
    from_seq INTEGER NOT NULL CHECK (from_seq > 0),
    to_seq INTEGER NOT NULL CHECK (to_seq >= from_seq),

    name TEXT NOT NULL,
    correspondence_code TEXT,
    geographic_level TEXT,
    old_names TEXT,
    city_class TEXT,
    income_classification TEXT,
    urban_rural TEXT,
    population INTEGER CHECK (population IS NULL OR population >= 0),
    population_annotation TEXT,
    source_status_value TEXT,

    CHECK (parent_psgc_code IS NULL OR parent_psgc_code <> psgc_code),
    UNIQUE (psgc_code, from_seq)
);

CREATE INDEX ix_location_spans_parent
    ON location_spans (parent_psgc_code, from_seq, to_seq, psgc_code);

CREATE INDEX ix_location_spans_roots
    ON location_spans (from_seq, to_seq, psgc_code)
    WHERE parent_psgc_code IS NULL AND geographic_level = 'Reg';

CREATE INDEX ix_location_spans_code
    ON location_spans (psgc_code, from_seq, to_seq);
