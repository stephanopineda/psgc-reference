# REST API Reference

## 1. Overview

The PSGC Reference API is a read-only HTTP service built with TypeScript and [Hono](https://hono.dev/) on Cloudflare Workers, backed by Cloudflare D1 (SQLite).

The authoritative OpenAPI 3.1 contract is maintained at [`spec/openapi.yaml`](../spec/openapi.yaml).

### Core Design Principles

1. **Release-aware queries:** Record lookups (`/v1/records`, `/v1/records/{psgcCode}`, `/v1/geographic-levels`) require an explicit `release_id` query parameter (`400 RELEASE_REQUIRED` if omitted).
2. **Published hierarchy gating:** Location hierarchy endpoints (`/v1/releases/{releaseId}/locations` and `/v1/locations`) serve only releases whose hierarchy has `publication_status = 'PUBLISHED'` in `hierarchy_publications` (`409 HIERARCHY_NOT_PUBLISHED` otherwise).
3. **Runtime hierarchy integrity checks:** Every hierarchy location request verifies that the stored `source_records` count, `APPROVED` edge count, `Reg` root count, and single-parent constraints match the published snapshot (`503 HIERARCHY_PUBLICATION_INTEGRITY_ERROR` if any check fails).
4. **No silent fallback:** `/v1/locations` selects the newest PSA release ordered by `publication_date DESC, release_id DESC`. If that release's hierarchy is unpublished, it returns `409 HIERARCHY_NOT_PUBLISHED` rather than falling back to an older release.
5. **Source provenance:** Individual record lookups return both normalized attributes and the exact raw `source_values` and `normalization_events` recorded during extraction and normalization.

---

## 2. Response Envelope

### Success Response

All `200 OK` responses return a JSON object with `data` and optional `meta`:

```json
{
  "data": { ... },
  "meta": { ... }
}
```

### Error Response

All error responses (`400`, `404`, `409`, `500`, `503`) return a structured `error` object:

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable error description.",
    "details": { ... }
  }
}
```

---

## 3. Endpoints

### 3.1 `GET /healthz`

Checks Worker and D1 database availability (`SELECT 1 AS ok`).

- **200 OK:**
  ```json
  {
    "data": {
      "status": "ok",
      "database": "ok"
    }
  }
  ```
- **503 Service Unavailable:** `DATABASE_UNAVAILABLE`

---

### 3.2 `GET /v1/releases`

Lists all imported PSA releases ordered by `publication_date DESC, release_id DESC`.

- **200 OK:**
  ```json
  {
    "data": [
      {
        "release_id": "2026-Q3",
        "publication_date": "2026-09-30",
        "source_filename": "PSGC-3Q-2026-Publication-Datafile.xlsx",
        "source_sha256": "...",
        "source_size_bytes": 3248857,
        "worksheet_name": "PSGC",
        "normalization_profile_version": "1.2",
        "record_count": 43768,
        "status": "IMPORTED",
        "is_official_current": 0,
        "imported_at": "2026-11-10T...",
        "created_at": "2026-11-10 ...",
        "population_reference_year": 2024,
        "urban_rural_reference_year": 2024,
        "income_classification_basis": "DOF DO No. 074.2024",
        "source_profile_id": "psa-2026-dof-074-2024",
        "extraction_profile_version": "2.0"
      }
    ],
    "meta": {
      "count": 4,
      "ordering": "publication_date_desc"
    }
  }
  ```

---

### 3.3 `GET /v1/releases/{releaseId}`

Returns metadata for a single release along with validation finding counts grouped by severity (`ERROR`, `REVIEW`, `WARNING`).

- **Path Parameters:**
  - `releaseId` (required): Release ID (e.g., `2026-Q3`).
- **200 OK:** Returns the release object plus `"validation_findings": [{ "severity": "REVIEW", "count": 1 }, { "severity": "WARNING", "count": 84 }]`.
- **404 Not Found:** `RELEASE_NOT_FOUND`

---

### 3.4 `GET /v1/locations`

Unified cascading location hierarchy lookup supporting both the latest PSA release and any versioned release.

- **Query Parameters:**
  - `parent_code` (optional): 10-digit PSGC code (`^[0-9]{10}$`).
    - When **omitted or empty** (`?parent_code=`), returns all top-level regions (`geographic_level = 'Reg'`) ordered by `psgc_code ASC`.
    - When **supplied** (`?parent_code=0900000000`), returns immediate approved children ordered by `psgc_code ASC`. An empty `data` array (`[]`) indicates a valid leaf location with no children.
  - `release_id` (optional): Release ID (e.g., `2026-Q3`).
    - When **omitted or empty** (`?release_id=`), resolves the latest available PSA release (`ORDER BY publication_date DESC, release_id DESC LIMIT 1`).
    - When **supplied**, scopes the lookup to that specific release.
- **Common Call Patterns:**
  - `GET /v1/locations` (or `/v1/locations?parent_code=`) — Latest regions
  - `GET /v1/locations?release_id=2026-Q3` (or `/v1/locations?parent_code=&release_id=2026-Q3`) — Versioned regions
  - `GET /v1/locations?parent_code=0900000000` — Latest children of `0900000000`
  - `GET /v1/locations?parent_code=0900000000&release_id=2026-Q3` — Versioned children of `0900000000`
- **200 OK:**
  ```json
  {
    "data": [
      {
        "release_id": "2026-Q3",
        "psgc_code": "0100000000",
        "parent_psgc_code": null,
        "has_children": true,
        "name": "Region I (Ilocos Region)",
        "correspondence_code": "010000000",
        "geographic_level": "Reg",
        "old_names": null,
        "city_class": null,
        "income_classification": null,
        "urban_rural": null,
        "population": 5342453,
        "population_annotation": null,
        "source_status_value": null
      }
    ],
    "meta": {
      "release_id": "2026-Q3",
      "publication_date": "2026-09-30",
      "parent_code": null,
      "count": 18
    }
  }
  ```

---

### 3.5 `GET /v1/locations/{psgcCode}`

Retrieves a single location by its 10-digit PSGC code along with its ordered root-to-parent `ancestors` chain (`[Region, Province/City, Municipality/SubMun]`), allowing applications to hydrate cascading dropdowns from a stored PSGC code in one request.

- **Path Parameters:**
  - `psgcCode` (required): 10-digit PSGC code (`^[0-9]{10}$`).
- **Query Parameters:**
  - `release_id` (optional): Release ID (defaults to the latest PSA release when omitted or empty).
- **200 OK:**
  ```json
  {
    "data": {
      "release_id": "2026-Q3",
      "psgc_code": "0990101001",
      "parent_psgc_code": "0990101000",
      "has_children": false,
      "name": "Aguada",
      "correspondence_code": "099701001",
      "geographic_level": "Bgy",
      "old_names": null,
      "city_class": null,
      "income_classification": null,
      "urban_rural": "U",
      "population": 4560,
      "population_annotation": null,
      "source_status_value": null,
      "ancestors": [
        { "psgc_code": "0900000000", "name": "Region IX (Zamboanga Peninsula)", "geographic_level": "Reg", ... },
        { "psgc_code": "0990100000", "name": "City of Isabela (Not a Province)", "geographic_level": null, ... },
        { "psgc_code": "0990101000", "name": "City of Isabela", "geographic_level": "City", ... }
      ]
    },
    "meta": {
      "release_id": "2026-Q3",
      "publication_date": "2026-09-30"
    }
  }
  ```
- **Errors:**
  - `400 INVALID_PARAMETER`: `parent_code` or `release_id` specified more than once.
  - `400 INVALID_PSGC_CODE`: `psgcCode` or `parent_code` is not a 10-digit numeric string.
  - `404 RELEASE_NOT_FOUND`: Requested `release_id` does not exist.
  - `404 NO_RELEASES_AVAILABLE`: No PSA releases exist in the database.
  - `404 LOCATION_NOT_FOUND`: `psgcCode` or `parent_code` does not exist in the selected release.
  - `409 HIERARCHY_NOT_PUBLISHED`: The release's hierarchy is not published (`PUBLISHED`).
  - `503 HIERARCHY_PUBLICATION_INTEGRITY_ERROR`: Live database integrity verification failed.

---

### 3.6 `GET /v1/geographic-levels`

Lists non-null geographic levels and their record counts in an explicitly selected release. Records with a `NULL` geographic level (such as the City of Isabela grouping record `0990100000` and the Special Geographic Area grouping record `1999900000`) are reported in `meta.unclassified_record_count`.

- **Query Parameters:**
  - `release_id` (required): Release ID (e.g., `2026-Q3`).
- **200 OK:**
  ```json
  {
    "data": [
      { "geographic_level": "Bgy", "record_count": 42011 },
      { "geographic_level": "City", "record_count": 149 },
      { "geographic_level": "Mun", "record_count": 1493 },
      { "geographic_level": "Prov", "record_count": 82 },
      { "geographic_level": "Reg", "record_count": 18 },
      { "geographic_level": "SubMun", "record_count": 14 }
    ],
    "meta": {
      "release_id": "2026-Q3",
      "count": 6,
      "unclassified_record_count": 2
    }
  }
  ```
- **Errors:** `400 RELEASE_REQUIRED`, `404 RELEASE_NOT_FOUND`

---

### 3.7 `GET /v1/records`

Searches and filters records within an explicitly selected release with pagination. Ordered by `name COLLATE NOCASE ASC, psgc_code ASC`.

- **Query Parameters:**
  - `release_id` (required): Release ID.
  - `q` (optional): Case-insensitive substring search on `name` (1–200 characters; SQL `%` and `_` wildcards are escaped).
  - `geographic_level` (optional): Exact filter (e.g., `Reg`, `Prov`, `City`, `Mun`, `SubMun`, `SGU`, `Bgy`).
  - `city_class` (optional): Exact filter (e.g., `CC`, `HUC`, `ICC`).
  - `income_classification` (optional): Exact filter.
  - `urban_rural` (optional): Exact filter (`U`, `R`, `-`).
  - `page` (optional): 1-based page number (default `1`).
  - `page_size` (optional): Records per page (`1`–`100`, default `25`).
- **200 OK:**
  ```json
  {
    "data": [ ... ],
    "meta": {
      "release_id": "2026-Q3",
      "page": 1,
      "page_size": 5,
      "total": 7,
      "total_pages": 2
    }
  }
  ```
- **Errors:** `400 RELEASE_REQUIRED`, `400 INVALID_PARAMETER`, `404 RELEASE_NOT_FOUND`

---

### 3.7 `GET /v1/records/{psgcCode}`

Retrieves a single record by its 10-digit PSGC code in an explicitly selected release.

- **Path Parameters:**
  - `psgcCode` (required): 10-digit PSGC code (`^[0-9]{10}$`).
- **Query Parameters:**
  - `release_id` (required): Release ID.
- **200 OK:**
  ```json
  {
    "data": {
      "release_id": "2026-Q3",
      "psgc_code": "0990100000",
      "name": "City of Isabela (Not a Province)",
      "correspondence_code": "099701000",
      "geographic_level": null,
      "old_names": null,
      "city_class": null,
      "income_classification": null,
      "urban_rural": null,
      "population": null,
      "population_annotation": null,
      "source_status_value": null
    }
  }
  ```
- **Errors:** `400 RELEASE_REQUIRED`, `400 INVALID_PSGC_CODE`, `404 RELEASE_NOT_FOUND`, `404 RECORD_NOT_FOUND`

---

## 4. Error Code Summary

| HTTP Status | Error Code | Meaning |
|---:|---|---|
| `400` | `RELEASE_REQUIRED` | Required `release_id` query parameter was omitted or blank |
| `400` | `INVALID_PARAMETER` | Invalid `page`, `page_size`, `q`, or duplicate `parent_code` |
| `400` | `INVALID_PSGC_CODE` | `psgcCode` or `parent_code` is not a 10-digit numeric string |
| `404` | `NOT_FOUND` | Unknown API route |
| `404` | `RELEASE_NOT_FOUND` | Requested `release_id` / `releaseId` does not exist |
| `404` | `NO_RELEASES_AVAILABLE` | `/v1/locations` called when no PSA releases are imported |
| `404` | `RECORD_NOT_FOUND` | `psgcCode` does not exist in the selected release |
| `404` | `LOCATION_NOT_FOUND` | `parent_code` does not exist in the selected release |
| `409` | `HIERARCHY_NOT_PUBLISHED` | Selected release has no `PUBLISHED` entry in `hierarchy_publications` |
| `500` | `INVALID_STORED_JSON` | Stored `source_values_json` or `normalization_events_json` could not be parsed |
| `500` | `INTERNAL_SERVER_ERROR` | Unhandled server exception |
| `503` | `DATABASE_UNAVAILABLE` | `/healthz` database probe failed |
| `503` | `HIERARCHY_PUBLICATION_INTEGRITY_ERROR` | Published hierarchy failed live database count or single-parent checks |
