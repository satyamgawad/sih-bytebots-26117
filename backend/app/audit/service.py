"""SQLite-backed append-only audit records without confidential request content."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.audit.models import AuditCategory, AuditDetails, AuditEvent, AuditStatus, AuditSummary


class LocalAuditService:
    """Store bounded, non-content operational metadata in a local SQLite ledger."""

    def __init__(self, data_dir: Path) -> None:
        self._directory = data_dir / "audit"
        self._database_path = self._directory / "audit.sqlite3"
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    occurred_at TEXT NOT NULL,
                    category TEXT NOT NULL,
                    component TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status TEXT NOT NULL,
                    inference_location TEXT,
                    model TEXT,
                    duration_ms REAL,
                    details_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_events_occurred_at "
                "ON audit_events(occurred_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_events_category "
                "ON audit_events(category)"
            )

    def record(
        self,
        *,
        category: AuditCategory,
        component: str,
        operation: str,
        status: AuditStatus,
        inference_location: str | None = None,
        model: str | None = None,
        duration_ms: float | None = None,
        details: dict[str, object] | None = None,
    ) -> AuditEvent:
        """Append one safe event; source text, prompts, code, and answers are never accepted."""
        occurred_at = datetime.now(UTC).replace(microsecond=0)
        event = AuditEvent(
            event_id=str(uuid4()),
            occurred_at=occurred_at,
            category=category,
            component=self._clean_label(component, "component"),
            operation=self._clean_label(operation, "operation"),
            status=status,
            inference_location=self._clean_optional_label(inference_location, "inference location"),
            model=self._clean_optional_label(model, "model"),
            duration_ms=self._clean_duration(duration_ms),
            details=self._clean_details(details or {}),
        )
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO audit_events (
                    event_id, occurred_at, category, component, operation, status,
                    inference_location, model, duration_ms, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.occurred_at.isoformat(),
                    event.category,
                    event.component,
                    event.operation,
                    event.status,
                    event.inference_location,
                    event.model,
                    event.duration_ms,
                    json.dumps(event.details, sort_keys=True),
                ),
            )
        return event

    def list_events(self, limit: int = 20) -> list[AuditEvent]:
        """Return newest safe metadata first; no deletion or raw-content endpoint exists."""
        safe_limit = min(max(limit, 1), 100)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT event_id, occurred_at, category, component, operation, status,
                       inference_location, model, duration_ms, details_json
                FROM audit_events
                ORDER BY occurred_at DESC, rowid DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [self._event_from_row(row) for row in rows]

    def summary(self) -> AuditSummary:
        """Calculate counts from the event table instead of inventing security statistics."""
        with self._connect() as connection:
            total = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
            by_category = {
                row["category"]: row["count"]
                for row in connection.execute(
                    "SELECT category, COUNT(*) AS count FROM audit_events GROUP BY category"
                )
            }
            by_status = {
                row["status"]: row["count"]
                for row in connection.execute(
                    "SELECT status, COUNT(*) AS count FROM audit_events GROUP BY status"
                )
            }
            outbound = connection.execute(
                "SELECT COUNT(*) FROM audit_events WHERE category = 'outbound_request'"
            ).fetchone()[0]
            non_loopback = connection.execute(
                """
                SELECT COUNT(*) FROM audit_events
                WHERE category = 'outbound_request'
                  AND json_extract(details_json, '$.destination_scope') != 'loopback'
                """
            ).fetchone()[0]
        return AuditSummary(
            total_events=int(total),
            events_by_category=by_category,
            events_by_status=by_status,
            observed_outbound_requests=int(outbound),
            observed_non_loopback_requests=int(non_loopback),
        )

    @staticmethod
    def _event_from_row(row: sqlite3.Row) -> AuditEvent:
        details = json.loads(row["details_json"])
        return AuditEvent(
            event_id=row["event_id"],
            occurred_at=datetime.fromisoformat(row["occurred_at"]),
            category=row["category"],
            component=row["component"],
            operation=row["operation"],
            status=row["status"],
            inference_location=row["inference_location"],
            model=row["model"],
            duration_ms=row["duration_ms"],
            details=details,
        )

    @staticmethod
    def _clean_label(value: str, field_name: str) -> str:
        compact = " ".join(value.split())
        if not compact or len(compact) > 100:
            raise ValueError(f"Audit {field_name} must contain 1 to 100 non-whitespace characters.")
        return compact

    @classmethod
    def _clean_optional_label(cls, value: str | None, field_name: str) -> str | None:
        return cls._clean_label(value, field_name) if value is not None else None

    @staticmethod
    def _clean_duration(value: float | None) -> float | None:
        if value is None:
            return None
        if not 0 <= value <= 3_600_000:
            raise ValueError("Audit duration must be between 0 and one hour in milliseconds.")
        return round(float(value), 2)

    @staticmethod
    def _clean_details(details: dict[str, object]) -> AuditDetails:
        if len(details) > 12:
            raise ValueError("Audit details may contain at most 12 fields.")
        safe: AuditDetails = {}
        for key, value in details.items():
            if not key.replace("_", "").isalnum() or len(key) > 40:
                raise ValueError("Audit detail keys must be short alphanumeric labels.")
            if isinstance(value, bool | int | float):
                safe[key] = value
            elif isinstance(value, str) and 0 < len(value) <= 100 and "\n" not in value:
                safe[key] = value
            else:
                raise ValueError("Audit details must be short scalar metadata, never content blobs.")
        return safe
