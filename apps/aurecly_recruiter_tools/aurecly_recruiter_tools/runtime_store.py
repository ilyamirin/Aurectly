from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional, Union
import shutil


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RuntimeStore:
    """Technical runtime memory for idempotency, mail cursors and job metadata."""

    def __init__(self, state_dir: Union[str, Path]) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.state_dir / "aurecly_recruiter_tools.db"
        legacy_path = self.state_dir / "aurecly_recruiter_bot.db"
        if legacy_path.exists() and not self.path.exists():
            shutil.copy2(legacy_path, self.path)
        self._migrate()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("pragma foreign_keys=on")
            try:
                conn.execute("pragma journal_mode=wal")
            except sqlite3.DatabaseError:
                pass
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _migrate(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                create table if not exists schema_migrations(
                    version integer primary key,
                    applied_at text not null
                );
                create table if not exists processed_messages(
                    provider_message_id text primary key,
                    purpose text not null,
                    task_id integer,
                    created_at text not null
                );
                create table if not exists idempotency_keys(
                    key text primary key,
                    created_at text not null
                );
                create table if not exists artifact_hashes(
                    key text primary key,
                    artifact_hash text not null,
                    created_at text not null
                );
                create table if not exists job_runs(
                    id integer primary key autoincrement,
                    job text not null,
                    status text not null,
                    started_at text not null,
                    finished_at text
                );
                insert or ignore into schema_migrations(version, applied_at) values(1, datetime('now'));
                """
            )

    def claim_key(self, key: str) -> bool:
        with self.connect() as conn:
            try:
                conn.execute("insert into idempotency_keys(key, created_at) values(?, ?)", (key, utc_now()))
                return True
            except sqlite3.IntegrityError:
                return False

    def has_key(self, key: str) -> bool:
        with self.connect() as conn:
            return conn.execute("select 1 from idempotency_keys where key = ?", (key,)).fetchone() is not None

    def mark_message_processed(self, message_id: str, purpose: str, task_id: Optional[int] = None) -> bool:
        with self.connect() as conn:
            try:
                conn.execute(
                    "insert into processed_messages(provider_message_id, purpose, task_id, created_at) values(?, ?, ?, ?)",
                    (message_id, purpose, task_id, utc_now()),
                )
                return True
            except sqlite3.IntegrityError:
                return False

    def is_message_processed(self, message_id: str) -> bool:
        with self.connect() as conn:
            return conn.execute("select 1 from processed_messages where provider_message_id = ?", (message_id,)).fetchone() is not None

    def clear_demo_runtime(self) -> None:
        with self.connect() as conn:
            conn.execute("delete from processed_messages")
            conn.execute("delete from idempotency_keys")
            conn.execute("delete from artifact_hashes")
            conn.execute("delete from job_runs")

    def table_counts(self) -> dict[str, int]:
        with self.connect() as conn:
            return {
                table: int(conn.execute(f"select count(*) from {table}").fetchone()[0])
                for table in ("processed_messages", "idempotency_keys", "artifact_hashes", "job_runs")
            }

    def processed_message_counts(self) -> dict[str, int]:
        with self.connect() as conn:
            rows = conn.execute(
                "select purpose, count(*) as count from processed_messages group by purpose order by purpose"
            ).fetchall()
            return {str(row["purpose"]): int(row["count"]) for row in rows}
