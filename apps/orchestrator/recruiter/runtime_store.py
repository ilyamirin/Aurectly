from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

DB_FILENAME = "aurecly_orchestrator.db"
SCHEMA_VERSION = 1


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def dumps_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def loads_json(value: Optional[str], default: Any) -> Any:
    if value is None or value == "":
        return default
    return json.loads(value)


class RuntimeStore:
    def __init__(self, state_dir: str) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.state_dir / DB_FILENAME
        self._ensure_ready()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _ensure_ready(self) -> None:
        with self.connect() as conn:
            try:
                conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.DatabaseError:
                pass
            self._create_schema(conn)
            self._apply_schema_migration(conn)
            conn.commit()
        self._import_legacy_json_once()

    def _create_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            create table if not exists schema_migrations (
                version integer primary key,
                applied_at text not null
            );

            create table if not exists runtime_state (
                key text primary key,
                value_json text not null,
                updated_at text not null
            );

            create table if not exists commands (
                id text primary key,
                idempotency_key text not null unique,
                type text not null,
                task_id integer not null,
                target_state text not null,
                content_hash text not null,
                source text not null,
                status text not null,
                payload_json text not null,
                result_json text,
                error text,
                attempts integer not null default 0,
                created_at text not null,
                updated_at text not null,
                started_at text,
                started_monotonic real,
                finished_at text
            );
            create index if not exists idx_commands_task_status_updated
                on commands(task_id, status, updated_at);

            create table if not exists email_outbox (
                id text primary key,
                idempotency_key text not null unique,
                type text not null,
                task_id integer not null,
                candidate text not null,
                to_address text not null,
                subject text not null,
                body text not null,
                state text not null,
                delivery_mode text,
                error text,
                created_at text not null,
                updated_at text not null,
                delivered_at text
            );
            create index if not exists idx_email_outbox_state on email_outbox(state);
            create unique index if not exists idx_email_outbox_task_type_active
                on email_outbox(task_id, type)
                where state in ('queued', 'sent');

            create table if not exists notification_history (
                event_id text primary key,
                event_type text,
                candidate text,
                created_at text not null
            );
            """
        )

    def _apply_schema_migration(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            "insert or ignore into schema_migrations(version, applied_at) values (?, ?)",
            (SCHEMA_VERSION, utc_now()),
        )

    def _table_count(self, conn: sqlite3.Connection, table: str) -> int:
        return int(conn.execute(f"select count(*) from {table}").fetchone()[0])

    def _copy_backup(self, source: Path) -> None:
        backup = source.with_name(f"{source.name}.migrated.bak")
        if source.exists() and not backup.exists():
            shutil.copy2(source, backup)

    def _read_json_file(self, filename: str) -> Optional[Dict[str, Any]]:
        path = self.state_dir / filename
        backup = path.with_name(f"{path.name}.migrated.bak")
        if backup.exists():
            return None
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _import_legacy_json_once(self) -> None:
        with self.transaction() as conn:
            pipeline_state = self._read_json_file("pipeline_state.json")
            if pipeline_state is not None and self._table_count(conn, "runtime_state") == 0:
                imported_state = dict(pipeline_state)
                imported_state.pop("notified_event_ids", None)
                conn.execute(
                    """
                    insert into runtime_state(key, value_json, updated_at)
                    values ('pipeline_state', ?, ?)
                    """,
                    (dumps_json(imported_state), utc_now()),
                )
                for event_id in pipeline_state.get("notified_event_ids") or []:
                    conn.execute(
                        """
                        insert or ignore into notification_history(event_id, event_type, candidate, created_at)
                        values (?, ?, ?, ?)
                        """,
                        (str(event_id), "", "", utc_now()),
                    )
                self._copy_backup(self.state_dir / "pipeline_state.json")

            commands = self._read_json_file("commands.json")
            if commands is not None and self._table_count(conn, "commands") == 0:
                for command in commands.get("commands", []):
                    self._insert_command_row(conn, command)
                self._copy_backup(self.state_dir / "commands.json")

            outbox = self._read_json_file("email_outbox.json")
            if outbox is not None and self._table_count(conn, "email_outbox") == 0:
                for item in outbox.get("items", []):
                    self._insert_email_row(conn, item)
                self._copy_backup(self.state_dir / "email_outbox.json")

    def _insert_command_row(self, conn: sqlite3.Connection, command: Dict[str, Any]) -> None:
        now = utc_now()
        conn.execute(
            """
            insert or ignore into commands(
                id, idempotency_key, type, task_id, target_state, content_hash,
                source, status, payload_json, result_json, error, attempts,
                created_at, updated_at, started_at, started_monotonic, finished_at
            )
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(command["id"]),
                str(command["idempotency_key"]),
                str(command.get("type") or ""),
                int(command.get("task_id") or 0),
                str(command.get("target_state") or ""),
                str(command.get("content_hash") or ""),
                str(command.get("source") or "api"),
                str(command.get("status") or "queued"),
                dumps_json(command.get("payload") or {}),
                dumps_json(command["result"]) if "result" in command else None,
                command.get("error"),
                int(command.get("attempts") or 0),
                str(command.get("created_at") or now),
                str(command.get("updated_at") or now),
                command.get("started_at"),
                command.get("started_monotonic"),
                command.get("finished_at"),
            ),
        )

    def _insert_email_row(self, conn: sqlite3.Connection, item: Dict[str, Any]) -> None:
        now = utc_now()
        conn.execute(
            """
            insert or ignore into email_outbox(
                id, idempotency_key, type, task_id, candidate, to_address,
                subject, body, state, delivery_mode, error, created_at, updated_at, delivered_at
            )
            values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(item["id"]),
                str(item["idempotency_key"]),
                str(item.get("type") or ""),
                int(item.get("task_id") or 0),
                str(item.get("candidate") or ""),
                str(item.get("to") or item.get("to_address") or ""),
                str(item.get("subject") or ""),
                str(item.get("body") or ""),
                str(item.get("state") or "queued"),
                item.get("delivery_mode"),
                item.get("error"),
                str(item.get("created_at") or now),
                str(item.get("updated_at") or now),
                item.get("delivered_at"),
            ),
        )

    def clear_demo_runtime(self) -> None:
        with self.transaction() as conn:
            conn.execute("delete from commands")
            conn.execute("delete from email_outbox")
            conn.execute("delete from notification_history")
            conn.execute("delete from runtime_state where key = 'pipeline_state'")

    def table_counts(self) -> Dict[str, int]:
        with self.connect() as conn:
            return {
                "runtime_state": self._table_count(conn, "runtime_state"),
                "commands": self._table_count(conn, "commands"),
                "email_outbox": self._table_count(conn, "email_outbox"),
                "notification_history": self._table_count(conn, "notification_history"),
            }
