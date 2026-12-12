"""Generate a compact SQL seed containing only the runtime tables needed by the API."""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from psgc_etl.load.d1_loader import _database_path

METADATA_TABLES = (
    "releases",
    "hierarchy_publications",
    "validation_findings",
    "release_audit_log",
)


def _sql_literal(val: object) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, (int, float)):
        return str(val)
    return "'" + str(val).replace("'", "''") + "'"


def _finding_source_records(conn: sqlite3.Connection) -> list[tuple[str, str, str, int]]:
    """Extract distinct (release_id, psgc_code, source_record_id, source_row_number) for FK integrity."""
    cur = conn.execute(
        """
        SELECT release_id, psgc_code, evidence_json
        FROM validation_findings
        WHERE psgc_code IS NOT NULL
        ORDER BY release_id, psgc_code
        """
    )
    seen: dict[tuple[str, str], tuple[str, str, str, int]] = {}
    fallback_row = 1_000_000

    for release_id, psgc_code, evidence_json in cur.fetchall():
        key = (release_id, psgc_code)
        if key in seen:
            continue

        evidence = {}
        if evidence_json:
            try:
                evidence = json.loads(evidence_json)
            except ValueError:
                evidence = {}

        source_record_id = evidence.get("source_record_id")
        if not isinstance(source_record_id, str) or not source_record_id.strip():
            source_record_id = f"seed:{release_id}:{psgc_code}"

        source_row_number = evidence.get("source_row_number")
        if (
            isinstance(source_row_number, bool)
            or not isinstance(source_row_number, int)
            or source_row_number <= 0
        ):
            fallback_row += 1
            source_row_number = fallback_row

        seen[key] = (release_id, psgc_code, source_record_id, source_row_number)

    return list(seen.values())


def _write_inserts(
    out,
    table: str,
    cols: list[str],
    rows: list[tuple[object, ...]],
    batch_size: int = 50,
) -> None:
    col_list = ", ".join(cols)
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        values_sql = ",\n".join(
            "(" + ", ".join(_sql_literal(v) for v in row) + ")"
            for row in batch
        )
        out.write(
            f"INSERT OR IGNORE INTO {table} ({col_list}) VALUES\n{values_sql};\n"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export compact D1 SQL seed for Cloudflare D1."
    )
    parser.add_argument(
        "--latest-only",
        action="store_true",
        help="Export only the latest published release's location_spans (43,768 rows) so initial import stays well under the 100k/day Free Tier write cap.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("d1-compact-seed.sql"),
        help="Output SQL file path.",
    )
    args = parser.parse_args()

    db_file = _database_path()
    output_file = args.output
    print(f"Reading local D1 database: {db_file}")

    conn = sqlite3.connect(db_file)
    total_rows = 0

    with output_file.open("w", encoding="utf-8") as out:
        for table in METADATA_TABLES:
            cur = conn.execute(f"SELECT * FROM {table}")
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            total_rows += len(rows)
            print(f"  {table:28s}: {len(rows):10,d} rows")
            _write_inserts(out, table, cols, rows)

            if table == "releases":
                fk_source_rows = _finding_source_records(conn)
                total_rows += len(fk_source_rows)
                print(
                    f"  {'source_records (FK refs)':28s}: {len(fk_source_rows):10,d} rows"
                )
                _write_inserts(
                    out,
                    "source_records",
                    ["release_id", "psgc_code", "source_record_id", "source_row_number"],
                    fk_source_rows,
                )

        # Drop secondary indexes on location_spans before bulk insert so D1
        # does not count 3x index maintenance writes per row during import,
        # and recreate only the single essential composite index afterward.
        out.write("DROP INDEX IF EXISTS ix_location_spans_parent;\n")
        out.write("DROP INDEX IF EXISTS ix_location_spans_roots;\n")
        out.write("DROP INDEX IF EXISTS ix_location_spans_code;\n")

        max_seq = conn.execute("SELECT MAX(release_seq) FROM releases").fetchone()[0]
        where_clause = (
            f"WHERE from_seq <= {max_seq} AND to_seq >= {max_seq}"
            if args.latest_only
            else ""
        )

        cur = conn.execute(f"SELECT * FROM location_spans {where_clause}")
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        total_rows += len(rows)
        label = "location_spans (latest)" if args.latest_only else "location_spans (all)"
        print(f"  {label:28s}: {len(rows):10,d} rows")
        _write_inserts(out, "location_spans", cols, rows)

        out.write(
            "CREATE INDEX IF NOT EXISTS ix_location_spans_parent "
            "ON location_spans (parent_psgc_code, from_seq, to_seq, psgc_code);\n"
        )

    conn.close()
    size_mb = output_file.stat().st_size / (1024 * 1024)
    print(
        f"\nWrote {output_file} ({total_rows:,} total rows, {size_mb:.2f} MB)"
    )


if __name__ == "__main__":
    main()
