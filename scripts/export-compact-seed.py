"""Generate a compact SQL seed containing only the runtime tables needed by the API."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from psgc_etl.load.d1_loader import _database_path

RUNTIME_TABLES = (
    "releases",
    "hierarchy_publications",
    "validation_findings",
    "release_audit_log",
    "location_spans",
)


def _sql_literal(val: object) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, (int, float)):
        return str(val)
    return "'" + str(val).replace("'", "''") + "'"


def main() -> None:
    db_file = _database_path()
    output_file = Path("d1-compact-seed.sql")
    print(f"Reading local D1 database: {db_file}")

    conn = sqlite3.connect(db_file)
    total_rows = 0

    with output_file.open("w", encoding="utf-8") as out:
        for table in RUNTIME_TABLES:
            cur = conn.execute(f"SELECT * FROM {table}")
            cols = [d[0] for d in cur.description]
            col_list = ", ".join(cols)
            rows = cur.fetchall()
            total_rows += len(rows)
            print(f"  {table:28s}: {len(rows):10,d} rows")

            batch_size = 50
            for i in range(0, len(rows), batch_size):
                batch = rows[i : i + batch_size]
                values_sql = ",\n".join(
                    "(" + ", ".join(_sql_literal(v) for v in row) + ")"
                    for row in batch
                )
                out.write(
                    f"INSERT OR REPLACE INTO {table} ({col_list}) VALUES\n{values_sql};\n"
                )

    conn.close()
    size_mb = output_file.stat().st_size / (1024 * 1024)
    print(
        f"\nWrote {output_file} ({total_rows:,} total rows, {size_mb:.2f} MB)"
    )


if __name__ == "__main__":
    main()
