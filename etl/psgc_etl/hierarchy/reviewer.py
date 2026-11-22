"""Auditable, transactional review of individual hierarchy edges."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psgc_etl.load.d1_loader import _database_path


def review_hierarchy_edge(
    release_id: str,
    hierarchy_id: str,
    *,
    decision: str,
    reviewed_by: str,
    decision_note: str,
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Approve or reject one proposed edge and append an immutable event."""
    if not isinstance(release_id, str) or not release_id.strip():
        raise ValueError("A release ID is required.")

    if not isinstance(hierarchy_id, str) or not hierarchy_id.strip():
        raise ValueError("A hierarchy ID is required.")

    if decision not in {"approve", "reject"}:
        raise ValueError("Decision must be 'approve' or 'reject'.")

    if not isinstance(reviewed_by, str) or not reviewed_by.strip():
        raise ValueError("A reviewer identity is required.")

    if not isinstance(decision_note, str) or not decision_note.strip():
        raise ValueError("A non-empty decision note is required.")

    new_status = "APPROVED" if decision == "approve" else "REJECTED"
    db_path = database_path or _database_path()

    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row

    try:
        connection.execute("BEGIN IMMEDIATE")

        release = connection.execute(
            "SELECT release_id FROM releases WHERE release_id = ?",
            (release_id,),
        ).fetchone()

        if release is None:
            raise ValueError(f"Unknown release: {release_id}")

        publication = connection.execute(
            """
            SELECT publication_status
            FROM hierarchy_publications
            WHERE release_id = ?
            """,
            (release_id,),
        ).fetchone()

        if publication is not None and publication["publication_status"] == "PUBLISHED":
            raise ValueError(
                f"Release {release_id} is published. "
                "Withdraw the hierarchy before changing review decisions."
            )

        edge = connection.execute(
            """
            SELECT hierarchy_id, review_status
            FROM record_hierarchy
            WHERE hierarchy_id = ?
              AND release_id = ?
            """,
            (hierarchy_id, release_id),
        ).fetchone()

        if edge is None:
            raise ValueError(
                f"Hierarchy edge {hierarchy_id} was not found in release {release_id}."
            )

        previous_status = edge["review_status"]
        if previous_status != "PROPOSED":
            raise ValueError(
                f"Hierarchy edge {hierarchy_id} has status {previous_status}; "
                "only PROPOSED edges can receive an initial review decision."
            )

        reviewed_at = (
            datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        )
        event_id = uuid.uuid4().hex

        updated = connection.execute(
            """
            UPDATE record_hierarchy
            SET review_status = ?
            WHERE hierarchy_id = ?
              AND release_id = ?
              AND review_status = 'PROPOSED'
            """,
            (new_status, hierarchy_id, release_id),
        )

        if updated.rowcount != 1:
            raise RuntimeError(
                "Hierarchy edge status changed during review; no decision was recorded."
            )

        connection.execute(
            """
            INSERT INTO hierarchy_review_events (
                event_id,
                hierarchy_id,
                previous_status,
                new_status,
                reviewed_by,
                reviewed_at,
                decision_note
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                hierarchy_id,
                previous_status,
                new_status,
                reviewed_by.strip(),
                reviewed_at,
                decision_note.strip(),
            ),
        )

        connection.commit()

        return {
            "operation": "review-hierarchy",
            "release_id": release_id,
            "hierarchy_id": hierarchy_id,
            "previous_status": previous_status,
            "new_status": new_status,
            "event_id": event_id,
            "reviewed_by": reviewed_by.strip(),
            "reviewed_at": reviewed_at,
            "decision_note": decision_note.strip(),
        }

    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def review_hierarchy_batch(
    release_id: str,
    *,
    decision: str,
    reviewed_by: str,
    decision_note: str,
    expected_edge_count: int,
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Review every proposed edge in a release as one atomic operation."""
    if not isinstance(release_id, str) or not release_id.strip():
        raise ValueError("A release ID is required.")

    if decision != "approve":
        raise ValueError("Batch review currently supports approval only.")

    if not isinstance(reviewed_by, str) or not reviewed_by.strip():
        raise ValueError("A reviewer identity is required.")

    if not isinstance(decision_note, str) or not decision_note.strip():
        raise ValueError("A non-empty decision note is required.")

    if (
        isinstance(expected_edge_count, bool)
        or not isinstance(expected_edge_count, int)
        or expected_edge_count <= 0
    ):
        raise ValueError("Expected edge count must be a positive integer.")

    db_path = database_path or _database_path()
    reviewer = reviewed_by.strip()
    note = decision_note.strip()
    new_status = "APPROVED"

    connection = sqlite3.connect(db_path, timeout=30)
    connection.row_factory = sqlite3.Row

    try:
        connection.execute("BEGIN IMMEDIATE")

        release = connection.execute(
            "SELECT release_id FROM releases WHERE release_id = ?",
            (release_id,),
        ).fetchone()

        if release is None:
            raise ValueError(f"Unknown release: {release_id}")

        publication = connection.execute(
            """
            SELECT publication_status
            FROM hierarchy_publications
            WHERE release_id = ?
            """,
            (release_id,),
        ).fetchone()

        if publication is not None and publication["publication_status"] == "PUBLISHED":
            raise ValueError(
                f"Release {release_id} is published. "
                "Withdraw the hierarchy before changing review decisions."
            )

        edges = connection.execute(
            """
            SELECT hierarchy_id, review_status
            FROM record_hierarchy
            WHERE release_id = ?
            ORDER BY hierarchy_id
            """,
            (release_id,),
        ).fetchall()

        actual_count = len(edges)
        if actual_count != expected_edge_count:
            raise ValueError(
                f"Expected {expected_edge_count} hierarchy edges in release "
                f"{release_id}, found {actual_count}; no decisions were recorded."
            )

        non_proposed = [
            (edge["hierarchy_id"], edge["review_status"])
            for edge in edges
            if edge["review_status"] != "PROPOSED"
        ]
        if non_proposed:
            examples = non_proposed[:10]
            raise ValueError(
                f"Batch review requires every edge to be PROPOSED; "
                f"found {len(non_proposed)} edge(s) in another state. "
                f"Examples: {examples}"
            )

        reviewed_at = (
            datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        )

        updates = connection.executemany(
            """
            UPDATE record_hierarchy
            SET review_status = 'APPROVED'
            WHERE hierarchy_id = ?
              AND release_id = ?
              AND review_status = 'PROPOSED'
            """,
            [(edge["hierarchy_id"], release_id) for edge in edges],
        )

        if updates.rowcount != expected_edge_count:
            raise RuntimeError(
                "Not all hierarchy edges were updated; the batch will be rolled back."
            )

        events = [
            (
                uuid.uuid4().hex,
                edge["hierarchy_id"],
                "PROPOSED",
                new_status,
                reviewer,
                reviewed_at,
                note,
            )
            for edge in edges
        ]

        connection.executemany(
            """
            INSERT INTO hierarchy_review_events (
                event_id,
                hierarchy_id,
                previous_status,
                new_status,
                reviewed_by,
                reviewed_at,
                decision_note
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            events,
        )

        connection.commit()

        return {
            "operation": "review-hierarchy-batch",
            "release_id": release_id,
            "decision": decision,
            "previous_status": "PROPOSED",
            "new_status": new_status,
            "reviewed_edge_count": actual_count,
            "review_event_count": len(events),
            "reviewed_by": reviewer,
            "reviewed_at": reviewed_at,
            "decision_note": note,
        }

    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()
