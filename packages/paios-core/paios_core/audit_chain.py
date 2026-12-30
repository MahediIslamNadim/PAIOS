"""Tamper-evident SHA-256 hash-chained Audit Log aligned with PAIOS 16-Database-Schema.md.

Implements `audit_log` with deterministic canonical-JSON SHA-256 chaining so any
post-hoc alteration, deletion, or reordering of historical records is detectable.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

GENESIS_HASH = "0" * 64

AUDIT_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    timestamp TEXT NOT NULL,
    session_id TEXT,
    agent_id TEXT,
    user_id TEXT,
    action_type TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT,
    action_details TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT,
    status TEXT NOT NULL DEFAULT 'success',
    checksum TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(timestamp);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_log(user_id);
"""


@dataclass(frozen=True)
class AuditEntry:
    """Immutable view of a persisted `audit_log` record."""

    seq: int
    id: str
    timestamp: str
    session_id: str | None
    agent_id: str | None
    user_id: str | None
    action_type: str
    resource_type: str
    resource_id: str | None
    action_details: dict[str, Any]
    ip_address: str | None
    status: str
    checksum: str


@dataclass(frozen=True)
class ChainVerificationResult:
    """Result of validating the full audit log SHA-256 hash chain."""

    valid: bool
    entries_checked: int
    failed_seq: int | None = None
    failed_id: str | None = None
    reason: str | None = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_entry_checksum(
    prev_checksum: str,
    *,
    entry_id: str,
    timestamp: str,
    session_id: str | None,
    agent_id: str | None,
    user_id: str | None,
    action_type: str,
    resource_type: str,
    resource_id: str | None,
    action_details: dict[str, Any],
    ip_address: str | None,
    status: str,
) -> str:
    """Compute a deterministic 64-char hex SHA-256 checksum chained to `prev_checksum`."""
    canonical_payload = json.dumps(
        {
            "prev": prev_checksum,
            "id": entry_id,
            "timestamp": timestamp,
            "session_id": session_id,
            "agent_id": agent_id,
            "user_id": user_id,
            "action_type": action_type,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "action_details": action_details,
            "ip_address": ip_address,
            "status": status,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical_payload).hexdigest()


class AuditLogChain:
    """Append-only SQLite (WAL) audit log with cryptographic chain verification."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(AUDIT_SCHEMA_SQL)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> AuditEntry:
        raw_details = row["action_details"]
        parsed_details = json.loads(raw_details) if isinstance(raw_details, str) else {}
        return AuditEntry(
            seq=int(row["seq"]),
            id=row["id"],
            timestamp=row["timestamp"],
            session_id=row["session_id"],
            agent_id=row["agent_id"],
            user_id=row["user_id"],
            action_type=row["action_type"],
            resource_type=row["resource_type"],
            resource_id=row["resource_id"],
            action_details=parsed_details,
            ip_address=row["ip_address"],
            status=row["status"],
            checksum=row["checksum"],
        )

    def append_event(
        self,
        *,
        action_type: str,
        resource_type: str,
        resource_id: str | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        agent_id: str | None = None,
        action_details: dict[str, Any] | None = None,
        ip_address: str | None = None,
        status: str = "success",
        timestamp: str | None = None,
    ) -> AuditEntry:
        """Append a new tamper-evident event linked to the previous entry's checksum."""
        if not action_type or not action_type.strip():
            raise ValueError("action_type must not be blank")
        if not resource_type or not resource_type.strip():
            raise ValueError("resource_type must not be blank")
        if not status or not status.strip():
            raise ValueError("status must not be blank")

        entry_id = str(uuid.uuid4())
        ts = timestamp or _utc_now_iso()
        details = action_details or {}
        encoded_details = json.dumps(details, sort_keys=True, separators=(",", ":"))

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            last_row = conn.execute(
                "SELECT checksum FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_checksum = last_row["checksum"] if last_row is not None else GENESIS_HASH

            checksum = compute_entry_checksum(
                prev_checksum,
                entry_id=entry_id,
                timestamp=ts,
                session_id=session_id,
                agent_id=agent_id,
                user_id=user_id,
                action_type=action_type.strip(),
                resource_type=resource_type.strip(),
                resource_id=resource_id,
                action_details=details,
                ip_address=ip_address,
                status=status.strip(),
            )
            conn.execute(
                """
                INSERT INTO audit_log (
                    id, timestamp, session_id, agent_id, user_id,
                    action_type, resource_type, resource_id, action_details,
                    ip_address, status, checksum
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    ts,
                    session_id,
                    agent_id,
                    user_id,
                    action_type.strip(),
                    resource_type.strip(),
                    resource_id,
                    encoded_details,
                    ip_address,
                    status.strip(),
                    checksum,
                ),
            )
            row = conn.execute("SELECT * FROM audit_log WHERE id = ?", (entry_id,)).fetchone()
        return self._row_to_entry(row)

    def verify_chain(self) -> ChainVerificationResult:
        """Recompute and verify every checksum in sequence from GENESIS_HASH."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY seq ASC").fetchall()

        prev_checksum = GENESIS_HASH
        for idx, row in enumerate(rows, start=1):
            try:
                details = json.loads(row["action_details"])
            except json.JSONDecodeError:
                return ChainVerificationResult(
                    valid=False,
                    entries_checked=idx,
                    failed_seq=int(row["seq"]),
                    failed_id=row["id"],
                    reason="Malformed JSON in action_details",
                )

            expected = compute_entry_checksum(
                prev_checksum,
                entry_id=row["id"],
                timestamp=row["timestamp"],
                session_id=row["session_id"],
                agent_id=row["agent_id"],
                user_id=row["user_id"],
                action_type=row["action_type"],
                resource_type=row["resource_type"],
                resource_id=row["resource_id"],
                action_details=details,
                ip_address=row["ip_address"],
                status=row["status"],
            )
            if row["checksum"] != expected:
                return ChainVerificationResult(
                    valid=False,
                    entries_checked=idx,
                    failed_seq=int(row["seq"]),
                    failed_id=row["id"],
                    reason="Checksum mismatch (entry tampered or predecessor removed)",
                )
            prev_checksum = row["checksum"]

        return ChainVerificationResult(valid=True, entries_checked=len(rows))

    def query_events(
        self,
        *,
        user_id: str | None = None,
        action_type: str | None = None,
        limit: int = 50,
    ) -> list[AuditEntry]:
        """Return recent audit entries filtered by optional user_id and action_type."""
        if limit < 1:
            raise ValueError("limit must be >= 1")

        clauses: list[str] = []
        params: list[Any] = []
        if user_id is not None:
            clauses.append("user_id = ?")
            params.append(user_id)
        if action_type is not None:
            clauses.append("action_type = ?")
            params.append(action_type)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM audit_log {where_sql} ORDER BY seq DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
        return [self._row_to_entry(row) for row in rows]
