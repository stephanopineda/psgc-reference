# Database Schema Reference (Cloudflare D1 / SQLite)

## 1. Overview

The PSGC Reference database runs on Cloudflare D1 (SQLite) with foreign keys enabled (`PRAGMA foreign_keys = ON`). The schema is managed through sequential SQL migrations in [`migrations/`](../migrations/) (`0001` through `0008`).

The schema separates:

1. **Release metadata** (`releases`, including chronological `release_seq`)
2. **Temporal location & hierarchy spans** (`location_spans` — deduplicates unchanged records and parent-child edges across consecutive releases for $O(\text{children})$ cascading lookups)
3. **Release-scoped source row provenance & content-addressable record versions** (`source_records`, `source_record_versions`, and `source_record_version_memberships`)
4. **Release-specific parent-child hierarchy review & publication** (`record_hierarchy`, `hierarchy_review_events`, and `hierarchy_publications`)
5. **Validation findings and cross-release identity assignments** (`validation_findings` and `entity_assignments`)
6. **Immutable audit logs** (`release_audit_log`)

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    releases ||--o{ source_records : "contains"
    releases ||--o{ validation_findings : "reports"
    releases ||--o| hierarchy_publications : "publishes"
    releases ||--o{ release_audit_log : "audits"

    source_records ||--|| source_record_version_memberships : "maps to"
    source_record_versions ||--o{ source_record_version_memberships : "reused across releases"

    source_records ||--o| entity_assignments : "assigns identity"
    source_records ||--o{ record_hierarchy : "parent / child"
    record_hierarchy ||--o{ hierarchy_review_events : "reviewed via"
```

---

## 3. Migration History

| Migration | File | Purpose |
|---|---|---|
| `0001` | `migrations/0001_initial.sql` | Creates initial tables: `releases`, `source_records`, `entity_assignments`, `record_hierarchy`, `validation_findings`, and `release_audit_log`. |
| `0002` | `migrations/0002_release_source_metadata.sql` | Adds `population_reference_year`, `urban_rural_reference_year`, `income_classification_basis`, `source_profile_id`, and `extraction_profile_version` to `releases`. |
| `0003` | `migrations/0003_record_versions.sql` | Creates content-addressable `source_record_versions` and `source_record_version_memberships` tables. |
| `0004` | `migrations/0004_narrow_source_records.sql` | Drops duplicated attribute payload columns from `source_records`, narrowing it to release membership and row provenance. |
| `0005` | `migrations/0005_hierarchy_publications.sql` | Creates `hierarchy_publications` to gate public hierarchy API endpoints on explicit publication and integrity counts. |
| `0006` | `migrations/0006_hierarchy_review_events.sql` | Creates append-only `hierarchy_review_events` with `BEFORE UPDATE` and `BEFORE DELETE` immutability triggers. |
| `0007` | `migrations/0007_release_audit_log_immutability.sql` | Adds `BEFORE UPDATE` and `BEFORE DELETE` immutability triggers to `release_audit_log`. |
| `0008` | `migrations/0008_temporal_location_spans.sql` | Adds `release_seq` to `releases`, drops raw per-row Excel extraction JSON columns (`source_values_json`, `normalization_events_json`) from `source_record_versions`, and creates the temporal `location_spans` table and indexes for low-read cascading location lookups. |
| `0009` | `migrations/0009_location_spans_has_children.sql` | Adds precomputed `has_children` (`0` or `1`) to `location_spans` so cascading UI selectors know whether a location is expandable without extra queries. |

---

## 4. Tables

### 4.1 `releases`

Stores metadata and source file provenance for each imported PSA PSGC publication.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `release_id` | `TEXT` | `PRIMARY KEY` | Release identifier (e.g., `2024-Q1`, `2024-Q4`, `2025-Q1`, `2026-Q3`) |
| `publication_date` | `TEXT` | `NOT NULL` | ISO-8601 date from the workbook `Metadata` sheet (e.g., `2026-09-30`) |
| `source_filename` | `TEXT` | `NOT NULL` | Original `.xlsx` filename |
| `source_sha256` | `TEXT` | `NOT NULL UNIQUE`, `length = 64` | SHA-256 hex digest of the unmodified workbook |
| `source_size_bytes` | `INTEGER` | `NOT NULL`, `> 0` | File size in bytes |
| `worksheet_name` | `TEXT` | `NOT NULL` | Authoritative data sheet name (`PSGC`) |
| `normalization_profile_version` | `TEXT` | `NOT NULL` | Normalizer version used during import (e.g., `1.2`) |
| `record_count` | `INTEGER` | `NOT NULL`, `>= 0` | Total extracted and normalized records in the release |
| `status` | `TEXT` | `NOT NULL DEFAULT 'IMPORTED'` | Lifecycle status (`DISCOVERED`, `ANALYZED`, `IMPORTED`, `IN_REVIEW`, `READY_FOR_APPROVAL`, `APPROVED`, `PUBLISHED`, `REJECTED`, `SUPERSEDED`, `WITHDRAWN`) |
| `is_official_current` | `INTEGER` | `NOT NULL DEFAULT 0`, `IN (0, 1)` | Explicit flag for official current designation (enforced single-row via partial unique index `ux_releases_official_current`) |
| `imported_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 import timestamp |
| `created_at` | `TEXT` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | Row creation timestamp |
| `population_reference_year` | `INTEGER` | Nullable | Census reference year for population (`2020` or `2024`) |
| `urban_rural_reference_year` | `INTEGER` | Nullable | Census reference year for urban/rural classification (`2020` or `2024`) |
| `income_classification_basis` | `TEXT` | Nullable | Legal basis for income classification (e.g., `DOF DO No. 074.2024`) |
| `source_profile_id` | `TEXT` | Nullable | Matched header profile (`psa-legacy-2024-2025` or `psa-2026-dof-074-2024`) |
| `extraction_profile_version` | `TEXT` | Nullable | Extractor version (e.g., `2.0`) |
| `release_seq` | `INTEGER` | `UNIQUE` | Chronological 1-based sequence number (`ORDER BY publication_date ASC, release_id ASC`) used for temporal span queries |

**Indexes:**
- `ux_releases_official_current` (`UNIQUE` on `is_official_current WHERE is_official_current = 1`)
- `ix_releases_publication_date` (`publication_date DESC`)
- `ux_releases_seq` (`UNIQUE` on `release_seq`)

---

### 4.1b `location_spans`

Temporal span table storing deduplicated location attributes and immediate `parent_psgc_code` across consecutive releases (`from_seq <= release_seq AND to_seq >= release_seq`). When a barangay, municipality, city, province, or region remains unchanged across consecutive quarterly releases, it occupies a single row with `[from_seq, to_seq]` expanded, keeping multi-year history compact (~10.6 MB for 4 releases) and enabling $O(\text{children})$ indexed cascading lookups on Cloudflare D1.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `span_id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate primary key |
| `psgc_code` | `TEXT` | `NOT NULL`, `length = 10` | 10-digit PSGC code |
| `parent_psgc_code` | `TEXT` | Nullable, `length = 10` | Immediate parent 10-digit PSGC code (`NULL` for top-level Regions) |
| `from_seq` | `INTEGER` | `NOT NULL`, `> 0` | First `releases.release_seq` in which this exact state is active |
| `to_seq` | `INTEGER` | `NOT NULL`, `>= from_seq` | Last consecutive `releases.release_seq` in which this exact state is active |
| `name` | `TEXT` | `NOT NULL` | Geographic unit name |
| `correspondence_code` | `TEXT` | Nullable | Legacy/correspondence code |
| `geographic_level` | `TEXT` | Nullable | Geographic level (`Reg`, `Prov`, `City`, `Mun`, `SubMun`, `SGU`, `Bgy`, or `NULL`) |
| `old_names` | `TEXT` | Nullable | Former names annotation |
| `city_class` | `TEXT` | Nullable | City classification (`CC`, `HUC`, `ICC`, or `NULL`) |
| `income_classification` | `TEXT` | Nullable | Income class (`1st`–`6th`, `*`, `-`, etc.) |
| `urban_rural` | `TEXT` | Nullable | Urban/rural classification (`U`, `R`, `-`, or `NULL`) |
| `population` | `INTEGER` | Nullable, `>= 0` | Normalized whole-number population |
| `population_annotation` | `TEXT` | Nullable | Footnote or explanatory text |
| `source_status_value` | `TEXT` | Nullable | Source status annotation (`Capital`, `Pob.`, or `NULL`) |
| `has_children` | `INTEGER` | `NOT NULL DEFAULT 0`, `IN (0, 1)` | Precomputed flag (`1` if any location in the release has `parent_psgc_code = psgc_code`, `0` for leaf nodes) |

**Indexes:**
- `ix_location_spans_parent` (`parent_psgc_code, from_seq, to_seq, psgc_code`)
- `ix_location_spans_roots` (`from_seq, to_seq, psgc_code WHERE parent_psgc_code IS NULL AND geographic_level = 'Reg'`)
- `ix_location_spans_code` (`psgc_code, from_seq, to_seq`)

---

### 4.2 `source_records`

Stores release-scoped record existence and workbook row provenance. Attribute payloads were moved to `source_record_versions` in migrations `0003` and `0004`.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `release_id` | `TEXT` | `NOT NULL`, `FK -> releases(release_id)` | Owning release ID |
| `psgc_code` | `TEXT` | `NOT NULL` | 10-digit normalized PSGC code |
| `source_record_id` | `TEXT` | `NOT NULL` | Stable source row identifier (`<sha256[:16]>:PSGC:<row_number>`) |
| `source_row_number` | `INTEGER` | `NOT NULL`, `> 0` | 1-based row number in the `PSGC` worksheet |

**Keys & Constraints:**
- `PRIMARY KEY (release_id, psgc_code)`
- `UNIQUE (release_id, source_record_id)`
- `UNIQUE (release_id, source_row_number)`

---

### 4.3 `source_record_versions`

Content-addressable table storing deduplicated record attribute payloads across releases. Many records remain identical between consecutive quarterly releases; storing unique payloads by SHA-256 hash avoids repeating ~43,700 attribute and JSON provenance rows per release.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `version_id` | `TEXT` | `PRIMARY KEY`, `length = 64` | SHA-256 hex digest of canonical JSON payload (`psgc_code`, normalized fields, `source_values_json`, and `normalization_events_json`) |
| `psgc_code` | `TEXT` | `NOT NULL`, `length = 10` | 10-digit PSGC code |
| `name` | `TEXT` | `NOT NULL` | Geographic unit name |
| `correspondence_code` | `TEXT` | Nullable | Legacy/correspondence code |
| `geographic_level` | `TEXT` | Nullable | Geographic level (`Reg`, `Prov`, `City`, `Mun`, `SubMun`, `SGU`, `Bgy`, or `NULL`) |
| `old_names` | `TEXT` | Nullable | Former names annotation |
| `city_class` | `TEXT` | Nullable | City classification (`CC`, `HUC`, `ICC`, or `NULL`) |
| `income_classification` | `TEXT` | Nullable | Income class (`1st`–`6th`, `*`, `-`, etc.) |
| `urban_rural` | `TEXT` | Nullable | Urban/rural classification (`U`, `R`, `-`, or `NULL`) |
| `population` | `INTEGER` | Nullable, `>= 0` | Normalized whole-number population |
| `population_annotation` | `TEXT` | Nullable | Footnote or explanatory text from column 10 (blank header) |
| `source_status_value` | `TEXT` | Nullable | Source status annotation (`Capital`, `Pob.`, or `NULL`) |

**Keys & Indexes:**
- `UNIQUE (version_id, psgc_code)`
- `ix_source_record_versions_code` (`psgc_code`)

---

### 4.4 `source_record_version_memberships`

Associates each `(release_id, psgc_code)` in `source_records` with its content-addressable `version_id` in `source_record_versions`.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `release_id` | `TEXT` | `NOT NULL` | Release identifier |
| `psgc_code` | `TEXT` | `NOT NULL` | 10-digit PSGC code |
| `version_id` | `TEXT` | `NOT NULL` | SHA-256 payload version ID |

**Keys & Indexes:**
- `PRIMARY KEY (release_id, psgc_code)`
- `FOREIGN KEY (release_id, psgc_code) REFERENCES source_records (release_id, psgc_code)`
- `FOREIGN KEY (version_id, psgc_code) REFERENCES source_record_versions (version_id, psgc_code)`
- `ix_source_record_version_memberships_version` (`version_id`)

---

### 4.5 `record_hierarchy`

Stores release-specific immediate parent-child edges generated by `psgc-etl load-hierarchy-d1` and reviewed via `psgc-etl review-hierarchy` or `review-hierarchy-batch`.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `hierarchy_id` | `TEXT` | `PRIMARY KEY` | SHA-256 hex digest of `release_id\|parent_psgc_code\|child_psgc_code\|relationship_type` |
| `release_id` | `TEXT` | `NOT NULL` | Release identifier |
| `parent_psgc_code` | `TEXT` | `NOT NULL` | Immediate parent 10-digit PSGC code |
| `child_psgc_code` | `TEXT` | `NOT NULL` | Immediate child 10-digit PSGC code |
| `relationship_type` | `TEXT` | `NOT NULL DEFAULT 'PARENT_OF'` | Relationship type (`PARENT_OF`) |
| `evidence_reference` | `TEXT` | Nullable | Source worksheet row and `source_record_id` reference |
| `rationale` | `TEXT` | Nullable | Rule tag and explanation (e.g., `[PROVINCE_MUNICIPALITY] ...`) |
| `review_status` | `TEXT` | `NOT NULL DEFAULT 'PROPOSED'` | `PROPOSED`, `APPROVED`, or `REJECTED` |
| `created_at` | `TEXT` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | Creation timestamp |

**Keys & Indexes:**
- `UNIQUE (release_id, parent_psgc_code, child_psgc_code, relationship_type)`
- `CHECK (parent_psgc_code <> child_psgc_code)`
- `FOREIGN KEY (release_id, parent_psgc_code) REFERENCES source_records (release_id, psgc_code)`
- `FOREIGN KEY (release_id, child_psgc_code) REFERENCES source_records (release_id, psgc_code)`
- `ix_record_hierarchy_child` (`release_id, child_psgc_code`)
- `ix_record_hierarchy_parent` (`release_id, parent_psgc_code`)

---

### 4.6 `hierarchy_review_events`

Append-only audit log of review decisions (`PROPOSED -> APPROVED` or `PROPOSED -> REJECTED`) on `record_hierarchy` edges. Protected by SQLite triggers `hierarchy_review_events_no_update` and `hierarchy_review_events_no_delete`.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `event_id` | `TEXT` | `PRIMARY KEY` | UUID hex identifier |
| `hierarchy_id` | `TEXT` | `NOT NULL`, `FK -> record_hierarchy(hierarchy_id)` | Reviewed hierarchy edge |
| `previous_status` | `TEXT` | `NOT NULL`, `CHECK (= 'PROPOSED')` | Prior edge status |
| `new_status` | `TEXT` | `NOT NULL`, `IN ('APPROVED', 'REJECTED')` | Resulting edge status |
| `reviewed_by` | `TEXT` | `NOT NULL`, non-empty | Reviewer identity |
| `reviewed_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 review timestamp |
| `decision_note` | `TEXT` | `NOT NULL`, non-empty | Reviewer rationale |

---

### 4.7 `hierarchy_publications`

Tracks whether a release's approved hierarchy is published for API serving (`/v1/releases/{releaseId}/locations` and `/v1/locations`), along with expected integrity counts verified at request time.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `release_id` | `TEXT` | `PRIMARY KEY`, `FK -> releases(release_id)` | Release identifier |
| `publication_status` | `TEXT` | `NOT NULL`, `IN ('PUBLISHED', 'WITHDRAWN')` | Publication state |
| `record_count` | `INTEGER` | `NOT NULL`, `>= 0` | Expected total `source_records` in the release |
| `approved_edge_count` | `INTEGER` | `NOT NULL`, `>= 0` | Expected count of `APPROVED` `PARENT_OF` edges |
| `published_at` | `TEXT` | `NOT NULL` | UTC ISO-8601 publication timestamp |
| `publication_reference` | `TEXT` | `NOT NULL`, non-empty | Operator-supplied approval/publication reference |

---

### 4.8 `validation_findings`

Stores deterministic validation findings (`PSGC001`–`PSGC011`) generated during `psgc-etl load-d1`.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `finding_id` | `TEXT` | `PRIMARY KEY` | SHA-256 hex digest of `release_id\|rule_id\|source_record_id\|field_name\|source_coordinate` |
| `release_id` | `TEXT` | `NOT NULL`, `FK -> releases(release_id)` | Release identifier |
| `psgc_code` | `TEXT` | Nullable | Affected 10-digit PSGC code |
| `rule_id` | `TEXT` | `NOT NULL` | Rule identifier (`PSGC001`–`PSGC011`) |
| `severity` | `TEXT` | `NOT NULL`, `IN ('ERROR', 'WARNING', 'REVIEW')` | Finding severity |
| `message` | `TEXT` | `NOT NULL` | Human-readable finding description |
| `disposition` | `TEXT` | `NOT NULL DEFAULT 'OPEN'` | `OPEN`, `ACCEPTED`, `EXCLUDED`, or `RESOLVED` |
| `disposition_rationale` | `TEXT` | Nullable | Reviewer rationale for disposition |
| `reviewed_by` | `TEXT` | Nullable | Reviewer identity |
| `reviewed_at` | `TEXT` | Nullable | Review timestamp |
| `evidence_json` | `TEXT` | `NOT NULL`, `json_valid` | JSON object with `source_record_id`, `worksheet_name`, `source_row_number`, `field_name`, `source_coordinate`, `source_value`, `normalized_value`, and normalization metadata |
| `created_at` | `TEXT` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | Creation timestamp |

---

### 4.9 `entity_assignments`

Reserved for cross-release entity identity assignments (`docs/identity-resolution.md`).

| Column | Type | Constraints | Description |
|---|---|---|---|
| `assignment_id` | `TEXT` | `PRIMARY KEY` | Assignment identifier |
| `release_id` | `TEXT` | `NOT NULL` | Release identifier |
| `psgc_code` | `TEXT` | `NOT NULL` | 10-digit PSGC code |
| `entity_id` | `TEXT` | Nullable | Opaque internal entity ID (required unless `UNRESOLVED`) |
| `assignment_status` | `TEXT` | `NOT NULL` | `ASSIGNED_EXISTING_ENTITY`, `ASSIGNED_NEW_ENTITY`, or `UNRESOLVED` |
| `decision_reference` | `TEXT` | Nullable | Reference to supporting decision |
| `rationale` | `TEXT` | Nullable | Decision rationale |
| `assigned_by` | `TEXT` | Nullable | Reviewer identity |
| `assigned_at` | `TEXT` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | Assignment timestamp |

---

### 4.10 `release_audit_log`

Append-only lifecycle audit log for release imports (`IMPORT_COMPLETED`), hierarchy publications (`HIERARCHY_PUBLISHED`), and hierarchy withdrawals (`HIERARCHY_WITHDRAWN`). Protected by SQLite triggers `release_audit_log_no_update` and `release_audit_log_no_delete`.

| Column | Type | Constraints | Description |
|---|---|---|---|
| `audit_id` | `TEXT` | `PRIMARY KEY` | Audit event identifier (SHA-256 or UUID) |
| `release_id` | `TEXT` | `NOT NULL`, `FK -> releases(release_id)` | Release identifier |
| `event_type` | `TEXT` | `NOT NULL` | Event type (e.g., `IMPORT_COMPLETED`, `HIERARCHY_PUBLISHED`, `HIERARCHY_WITHDRAWN`) |
| `previous_status` | `TEXT` | Nullable | Status prior to event |
| `new_status` | `TEXT` | `NOT NULL` | Status after event |
| `actor` | `TEXT` | `NOT NULL` | Operator or process identity |
| `rationale` | `TEXT` | `NOT NULL` | Reason or publication reference |
| `details_json` | `TEXT` | `NOT NULL DEFAULT '{}'`, `json_valid` | Structured JSON event metadata |
| `occurred_at` | `TEXT` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | UTC ISO-8601 timestamp |
