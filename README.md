# PSGC Reference

A versioned, machine-readable reference database, Python ETL pipeline, and
read-only Cloudflare Workers API for the Philippine Standard Geographic Code
(PSGC), based on official publications from the Philippine Statistics Authority
(PSA).

## Project Goals

- Ingest, profile, and validate PSA PSGC publication workbooks without modifying source artifacts.
- Preserve historical PSGC releases with content-addressable record versioning and full cell-level provenance.
- Track changes to geographic entities and hierarchy relationships across releases.
- Derive, review, validate, and publish release-specific administrative hierarchies.
- Provide consistent lookup, search, and cascading location selector capabilities via a read-only REST API.
- Preserve source attribution, publication metadata, and immutable audit trails.

## Project Structure

    .
    ├── api/                  # REST API (Cloudflare Workers / Hono / TypeScript)
    ├── data/
    │   ├── source/
    │   │   ├── psa/          # Original PSA publication workbooks (.xlsx)
    │   │   └── third_party/  # Supplementary reference sources
    │   └── processed/        # Generated ETL reports (profiles, comparisons, hierarchies)
    ├── docs/                 # Architecture, schema, API, and data contracts
    ├── etl/                  # Python ETL package and CLI (`psgc-etl`)
    ├── legacy/               # Previous legacy ETL implementation
    ├── migrations/           # Cloudflare D1 / SQLite schema migrations (0001–0007)
    ├── scripts/              # Local integration smoke test (`smoke-test-local.mjs`)
    └── spec/                 # OpenAPI 3.1 specification (`openapi.yaml`)

## Technology Stack

| Component | Technology |
|---|---|
| ETL & CLI | Python 3.12, Pandas, OpenPyXL |
| API | TypeScript, Hono, Cloudflare Workers |
| Database | Cloudflare D1 (SQLite) |
| API specification | OpenAPI 3.1 (`spec/openapi.yaml`) |
| ETL testing & linting | Pytest, Ruff |
| API testing | Vitest, Node.js integration smoke test |

## Supported PSA Releases

Four PSA publication workbooks are supported and imported:

| Release ID | Publication Date | Source Workbook | Source Profile | Pop / U-R Ref Year | Income Basis |
|---|---|---|---|---:|---|
| `2024-Q1` | `2024-03-31` | `PSGC-1Q-2024-Publication-Datafile.xlsx` | `psa-legacy-2024-2025` | 2020 | — |
| `2024-Q4` | `2024-12-31` | `PSGC-4Q-2024-Publication-Datafile.xlsx` | `psa-legacy-2024-2025` | 2020 | — |
| `2025-Q1` | `2025-03-31` | `PSGC-1Q-2025-Publication-Datafile.xlsx` | `psa-legacy-2024-2025` | 2020 | — |
| `2026-Q3` | `2026-09-30` | `PSGC-3Q-2026-Publication-Datafile.xlsx` | `psa-2026-dof-074-2024` | 2024 | `DOF DO No. 074.2024` |

## Development Setup

### Prerequisites

- Python 3.12+
- Node.js 22+
- Git

### ETL Setup & Testing

From the repository root:

```bash
cd etl

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Run ETL unit tests and linter:

```bash
python -m pytest
python -m ruff check .
```

### ETL CLI (`psgc-etl`)

When the `etl` virtual environment is active, the `psgc-etl` CLI (or `python -m psgc_etl`) provides the following commands from the repository root:

| Command | Description |
|---|---|
| `psgc-etl inspect <workbooks...> [--output <path>]` | Read-only structural and statistical profile of `.xlsx` workbooks |
| `psgc-etl load-d1 (--all \| --release <id>) [--database-path <path>] [--actor <name>]` | Extract, normalize, validate, and load releases and deduplicated record versions into local D1 |
| `psgc-etl build-hierarchy (--all \| --release <id>) [--output-dir <dir>]` | Generate and validate proposed parent-child hierarchy JSON reports |
| `psgc-etl load-hierarchy-d1 (--all \| --release <id>) [--database-path <path>]` | Build, validate, and persist proposed hierarchy edges into `record_hierarchy` |
| `psgc-etl review-hierarchy --release <id> --hierarchy-id <id> --decision <approve\|reject> --reviewed-by <actor> --note <text>` | Approve or reject a single proposed hierarchy edge with an immutable audit event |
| `psgc-etl review-hierarchy-batch --release <id> --expected-edge-count <n> --reviewed-by <actor> --note <text>` | Atomically approve all proposed hierarchy edges in a release |
| `psgc-etl publish-hierarchy --release <id> [--validate-only \| --published-by <actor> --publication-reference <ref>]` | Validate approved hierarchy edges and publish the hierarchy for API consumption |
| `psgc-etl withdraw-hierarchy --release <id> --withdrawn-by <actor> --reason <text>` | Withdraw a published hierarchy and record an immutable audit event |
| `psgc-etl compare-releases --all [--output-dir <dir>]` | Compare consecutive releases by exact PSGC code, correspondence candidates, and hierarchy topology |

### API & Database Setup

Install Node dependencies from the repository root:

```bash
npm install
```

Apply the D1 migrations (`0001` through `0007`) to the local database:

```bash
npm run db:migrate:local
```

Start the local Worker (`http://127.0.0.1:8787`):

```bash
npm run dev
```

The Worker uses the D1 binding configured in `wrangler.jsonc`. The local database is stored in Wrangler's local state directory (`.wrangler/state/v3/d1/miniflare-D1DatabaseObject/`) and is separate from any remote Cloudflare D1 database.

Run API type checking and unit tests (uses a mocked D1 binding):

```bash
npm run typecheck
npm run test:api
```

Run the local integration smoke test against the running Wrangler D1 Worker (start `npm run dev` in another terminal first):

```bash
npm run test:integration
```

The integration test verifies `/healthz`, release metadata, published hierarchy regions and children (`/v1/releases/{releaseId}/locations` and `/v1/locations`), error handling for invalid/missing parent codes, geographic levels, record search and pagination, source provenance (`#N/A` preservation), and the explicit `release_id` requirement.

## API Endpoints

| Method | Endpoint | Release Selection | Description |
|---|---|---|---|
| `GET` | `/healthz` | None | API and database health check |
| `GET` | `/v1/releases` | None | List available releases ordered by `publication_date` descending |
| `GET` | `/v1/releases/{releaseId}` | Path `releaseId` | Release metadata and validation finding counts by severity |
| `GET` | `/v1/locations` | Optional `release_id` query (defaults to latest PSA release) | Cascading hierarchy lookup: top-level regions (when `parent_code` is omitted or empty) or immediate children (`?parent_code={10-digit}`), including `has_children` |
| `GET` | `/v1/locations/{psgcCode}` | Optional `release_id` query (defaults to latest PSA release) | Single location lookup with its ordered root-to-parent `ancestors` chain |
| `GET` | `/v1/geographic-levels?release_id={id}` | Query `release_id` (required) | Geographic levels (`Reg`, `Prov`, `City`, `Mun`, `SubMun`, `SGU`, `Bgy`) and record counts |
| `GET` | `/v1/records?release_id={id}` | Query `release_id` (required) | Paginated record search (`q`, `geographic_level`, `city_class`, `income_classification`, `urban_rural`, `page`, `page_size`) |
| `GET` | `/v1/records/{psgcCode}?release_id={id}` | Query `release_id` (required) | Single record detail by 10-digit PSGC code |

Key API behaviors:

- **Unified cascading locations (`/v1/locations` and `/v1/locations/{psgcCode}`):**
  - `GET /v1/locations` (or `/v1/locations?parent_code=`) — Returns top-level regions from the latest PSA release.
  - `GET /v1/locations?release_id=2026-Q3` (or `/v1/locations?parent_code=&release_id=2026-Q3`) — Returns top-level regions from the specified release.
  - `GET /v1/locations?parent_code=0900000000` — Returns immediate children from the latest PSA release.
  - `GET /v1/locations?parent_code=0900000000&release_id=2026-Q3` — Returns immediate children from the specified release.
  - `GET /v1/locations/{psgcCode}` (with optional `?release_id=`) — Returns the location and its ordered `ancestors` chain (`[Region, Province/City, Municipality/SubMun]`) for pre-populating address forms.
  - Every location object includes `has_children: boolean` and `parent_psgc_code: string | null`.
- **Record and geographic-level endpoints** require an explicit `release_id` query parameter (`400 RELEASE_REQUIRED` if omitted).
- **Hierarchy location endpoints** (`/v1/locations` and `/v1/locations/{psgcCode}`) serve only releases whose hierarchy is `PUBLISHED` in `hierarchy_publications` (`409 HIERARCHY_NOT_PUBLISHED` otherwise) and pass database integrity checks (`503 HIERARCHY_PUBLICATION_INTEGRITY_ERROR` on mismatch).
- `/v1/locations` resolves the newest PSA release (`publication_date DESC, release_id DESC`) when `release_id` is omitted, and does **not** fall back to an older release if the newest release's hierarchy is unpublished.
- All `GET /v1/*` responses include CORS headers (`Access-Control-Allow-Origin: *`), Edge caching headers (`Cache-Control: public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800`), and Cloudflare Worker Cache API (`caches.default`) caching so repeated requests on `*.workers.dev` or custom domains cost 0 D1 reads.
- The OpenAPI 3.1 specification is maintained at `spec/openapi.yaml`.

## Documentation Index

- [`docs/source-data-contract.md`](docs/source-data-contract.md) — Source workbook profiles, field-level rules, formula handling, and validation rules (`PSGC001`–`PSGC011`).
- [`docs/etl-architecture.md`](docs/etl-architecture.md) — ETL pipeline stages, governance principles, CLI commands, and versioned storage model.
- [`docs/PSGC_HIERARCHY_SPEC.md`](docs/PSGC_HIERARCHY_SPEC.md) — Release-specific parent-child hierarchy derivation, special geographic cases (NCR, Manila, HUC/ICC, Isabela, SGA), validation, review, and publication lifecycle.
- [`docs/database-schema.md`](docs/database-schema.md) — Complete SQLite / Cloudflare D1 schema reference across migrations `0001`–`0008`, including the temporal `location_spans` table.
- [`docs/api-reference.md`](docs/api-reference.md) — REST API endpoint reference, query parameters, response envelopes, and error codes.
- [`docs/release-management.md`](docs/release-management.md) — Release and hierarchy review, approval, publication, withdrawal, and audit governance.
- [`docs/identity-resolution.md`](docs/identity-resolution.md) — Cross-release entity identity resolution contract and correspondence-code candidate comparison.

## Source Data & Attribution

Original PSA publication files are stored under `data/source/psa/`. Each imported release retains its publication metadata and SHA-256 hash. Source data is never modified during normalization or hierarchy derivation.

All public deployments and consumers must acknowledge the **Philippine Statistics Authority (PSA)** as the source of the underlying PSGC data.

## Project Status

- **Implemented:**
  - Read-only workbook profiler (`inspect`) and dual-pass extractor (`psa-legacy-2024-2025` and `psa-2026-dof-074-2024` profiles).
  - Loss-conscious normalizer, source adapters (`#N/A` handling in `2026-Q3`), and deterministic validator (`PSGC001`–`PSGC011`).
  - Content-addressable record versioning (`source_record_versions` + `source_record_version_memberships`) deduplicating unchanged records across releases.
  - Consecutive release comparator (`compare-releases`) for exact-code diffs, incomparable reference-basis detection, correspondence-code candidate groups, and hierarchy edge diffs.
  - Release-specific hierarchy builder, independent validator, single/batch reviewer (`review-hierarchy`, `review-hierarchy-batch`), publisher (`publish-hierarchy`), and withdrawal (`withdraw-hierarchy`) with immutable SQLite audit triggers.
  - Cloudflare Workers + Hono REST API (`/healthz`, `/v1/releases`, `/v1/geographic-levels`, `/v1/records`, `/v1/locations`, `/v1/releases/{releaseId}/locations`) with unit and local D1 integration smoke tests.
- **Future Work:**
  - Full cross-release `entity_assignments` workflow (splitting/merging lifecycle transitions beyond correspondence-code candidate groups).
  - Production Cloudflare Workers + remote D1 deployment automation.
