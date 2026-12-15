"""SQLite persistence for jobs, their event stream and per-file results.

SQLite keeps the app a single deployable unit; every call opens a short-lived
connection, which is safe across the worker threads. Swapping to Postgres only
touches this module.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,
    status       TEXT NOT NULL CHECK (status IN ('queued','running','completed','failed')),
    source_kind  TEXT NOT NULL CHECK (source_kind IN ('upload','sample','git')),
    source_name  TEXT NOT NULL,
    provider     TEXT NOT NULL,
    options      TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    error        TEXT,
    report       TEXT
);
CREATE TABLE IF NOT EXISTS job_events (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id   TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    ts       TEXT NOT NULL,
    stage    TEXT NOT NULL,
    level    TEXT NOT NULL CHECK (level IN ('info','warn','error')),
    message  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_job ON job_events(job_id, id);
CREATE TABLE IF NOT EXISTS file_changes (
    job_id    TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    path      TEXT NOT NULL,
    kind      TEXT NOT NULL,
    status    TEXT NOT NULL,
    llm_used  INTEGER NOT NULL DEFAULT 0,
    rules     TEXT NOT NULL DEFAULT '[]',
    notes     TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (job_id, path)
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class JobStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------ jobs
    def create_job(
        self, job_id: str, source_kind: str, source_name: str, provider: str, options: dict[str, Any]
    ) -> None:
        now = _now()
        with self._conn() as c:
            c.execute(
                "INSERT INTO jobs (id, status, source_kind, source_name, provider, options, created_at, updated_at) "
                "VALUES (?, 'queued', ?, ?, ?, ?, ?, ?)",
                (job_id, source_kind, source_name, provider, json.dumps(options), now, now),
            )

    def set_status(
        self, job_id: str, status: str, error: str | None = None, report: dict | None = None
    ) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE jobs SET status = ?, error = COALESCE(?, error), report = COALESCE(?, report), updated_at = ? WHERE id = ?",
                (status, error, json.dumps(report) if report is not None else None, _now(), job_id),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job_row(row) if row else None

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._job_row(r, include_report=False) for r in rows]

    def fail_unfinished(self, reason: str) -> int:
        """Jobs interrupted by a restart can never finish; mark them failed instead of leaving them 'running'."""
        with self._conn() as c:
            cur = c.execute(
                "UPDATE jobs SET status = 'failed', error = ?, updated_at = ? WHERE status IN ('queued','running')",
                (reason, _now()),
            )
            return cur.rowcount

    @staticmethod
    def _job_row(row: sqlite3.Row, include_report: bool = True) -> dict[str, Any]:
        d = dict(row)
        d["options"] = json.loads(d["options"])
        report = json.loads(d["report"]) if d.get("report") else None
        if include_report:
            d["report"] = report
        else:
            d.pop("report", None)
            d["outcome"] = report.get("outcome") if report else None
        return d

    # ------------------------------------------------------------------ events
    def add_event(self, job_id: str, stage: str, level: str, message: str) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO job_events (job_id, ts, stage, level, message) VALUES (?, ?, ?, ?, ?)",
                (
                    job_id,
                    _now(),
                    stage,
                    level if level in ("info", "warn", "error") else "info",
                    message[:2000],
                ),
            )

    def events(self, job_id: str, after_id: int = 0) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, ts, stage, level, message FROM job_events WHERE job_id = ? AND id > ? ORDER BY id LIMIT 500",
                (job_id, after_id),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ files
    def save_file_changes(self, job_id: str, file_log: dict[str, dict[str, Any]]) -> None:
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO file_changes (job_id, path, kind, status, llm_used, rules, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        job_id,
                        path,
                        e.get("kind", "main"),
                        e.get("status", "unchanged"),
                        1 if e.get("llm") else 0,
                        json.dumps(e.get("rules", [])),
                        json.dumps(e.get("notes", [])),
                    )
                    for path, e in file_log.items()
                ],
            )

    def file_changes(self, job_id: str) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM file_changes WHERE job_id = ? ORDER BY kind, path", (job_id,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["llm_used"] = bool(d["llm_used"])
            d["rules"] = json.loads(d["rules"])
            d["notes"] = json.loads(d["notes"])
            d.pop("job_id")
            out.append(d)
        return out
