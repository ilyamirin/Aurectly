from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .observability import log_event, metrics
from .runtime_store import RuntimeStore, dumps_json, loads_json


COMMAND_STATUSES = {"queued", "running", "succeeded", "failed", "skipped"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def command_id(command_type: str, task_id: int, target_state: str, content_hash: str) -> str:
    raw = f"{command_type}|{task_id}|{target_state}|{content_hash}"
    return f"cmd_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def content_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


class CommandQueue:
    def __init__(self, state_dir: str) -> None:
        self.store = RuntimeStore(state_dir)

    def _row_to_command(self, row: Any) -> Dict[str, Any]:
        command = {
            "id": row["id"],
            "idempotency_key": row["idempotency_key"],
            "type": row["type"],
            "task_id": int(row["task_id"]),
            "target_state": row["target_state"],
            "content_hash": row["content_hash"],
            "payload": loads_json(row["payload_json"], {}),
            "source": row["source"],
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "attempts": int(row["attempts"] or 0),
        }
        for field in ("error", "started_at", "started_monotonic", "finished_at"):
            if row[field] is not None:
                command[field] = row[field]
        if row["result_json"] is not None:
            command["result"] = loads_json(row["result_json"], {})
        return command

    def list(self) -> List[Dict[str, Any]]:
        with self.store.connect() as conn:
            rows = conn.execute("select * from commands order by created_at, id").fetchall()
        return [self._row_to_command(row) for row in rows]

    def get(self, command_id_value: str) -> Optional[Dict[str, Any]]:
        with self.store.connect() as conn:
            row = conn.execute("select * from commands where id = ?", (command_id_value,)).fetchone()
        return self._row_to_command(row) if row is not None else None

    def enqueue(
        self,
        command_type: str,
        task_id: int,
        target_state: str,
        content_hash_value: str,
        payload: Dict[str, Any],
        source: str = "api",
    ) -> Dict[str, Any]:
        idempotency_key = f"{command_type}:{task_id}:{target_state}:{content_hash_value}"
        now = utc_now()
        command = {
            "id": command_id(command_type, task_id, target_state, content_hash_value),
            "idempotency_key": idempotency_key,
            "type": command_type,
            "task_id": task_id,
            "target_state": target_state,
            "content_hash": content_hash_value,
            "payload": payload,
            "source": source,
            "status": "queued",
            "created_at": now,
            "updated_at": now,
            "attempts": 0,
        }
        with self.store.transaction() as conn:
            existing = conn.execute("select * from commands where idempotency_key = ?", (idempotency_key,)).fetchone()
            if existing is not None:
                return self._row_to_command(existing)
            conn.execute(
                """
                insert into commands(
                    id, idempotency_key, type, task_id, target_state, content_hash,
                    source, status, payload_json, attempts, created_at, updated_at
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    command["id"],
                    command["idempotency_key"],
                    command["type"],
                    command["task_id"],
                    command["target_state"],
                    command["content_hash"],
                    command["source"],
                    command["status"],
                    dumps_json(command["payload"]),
                    command["attempts"],
                    command["created_at"],
                    command["updated_at"],
                ),
            )
        metrics.inc("aurecly_commands_total", labels={"type": command_type, "status": "queued"})
        log_event("command_queued", command_id=command["id"], command_type=command_type, task_id=task_id, source=source)
        return dict(command)

    def queued(self) -> List[Dict[str, Any]]:
        return [command for command in self.list() if command.get("status") == "queued"]

    def latest_for_task(self, task_id: int, statuses: Optional[set[str]] = None) -> Optional[Dict[str, Any]]:
        params: List[Any] = [task_id]
        sql = "select * from commands where task_id = ?"
        if statuses is not None:
            placeholders = ", ".join("?" for _ in statuses)
            sql += f" and status in ({placeholders})"
            params.extend(sorted(statuses))
        sql += " order by coalesce(updated_at, created_at) desc, id desc limit 1"
        with self.store.connect() as conn:
            row = conn.execute(sql, params).fetchone()
        return self._row_to_command(row) if row is not None else None

    def update(self, command_id_value: str, **fields: Any) -> Dict[str, Any]:
        allowed = {
            "status": "status",
            "attempts": "attempts",
            "started_at": "started_at",
            "started_monotonic": "started_monotonic",
            "finished_at": "finished_at",
            "error": "error",
            "result": "result_json",
        }
        assignments = []
        values: List[Any] = []
        for key, value in fields.items():
            column = allowed.get(key)
            if column is None:
                continue
            assignments.append(f"{column} = ?")
            values.append(dumps_json(value) if key == "result" else value)
        assignments.append("updated_at = ?")
        values.append(utc_now())
        values.append(command_id_value)
        with self.store.transaction() as conn:
            existing = conn.execute("select id from commands where id = ?", (command_id_value,)).fetchone()
            if existing is None:
                raise KeyError(command_id_value)
            conn.execute(f"update commands set {', '.join(assignments)} where id = ?", values)
            row = conn.execute("select * from commands where id = ?", (command_id_value,)).fetchone()
        return self._row_to_command(row)

    def claim(self, command_id_value: str) -> Optional[Dict[str, Any]]:
        command = self.get(command_id_value)
        if not command or command.get("status") != "queued":
            return None
        return self.update(
            command_id_value,
            status="running",
            attempts=int(command.get("attempts") or 0) + 1,
            started_at=utc_now(),
            started_monotonic=time.monotonic(),
        )

    def complete(self, command_id_value: str, result: Dict[str, Any]) -> Dict[str, Any]:
        command = self.get(command_id_value) or {}
        duration = 0.0
        if command.get("started_monotonic") is not None:
            duration = max(0.0, time.monotonic() - float(command["started_monotonic"]))
        command_type = str(command.get("type") or "unknown")
        metrics.inc("aurecly_commands_total", labels={"type": command_type, "status": "succeeded"})
        metrics.set("aurecly_command_duration_seconds", duration, labels={"type": command_type})
        log_event("command_succeeded", command_id=command_id_value, command_type=command_type, duration_seconds=round(duration, 3))
        return self.update(command_id_value, status="succeeded", finished_at=utc_now(), result=result)

    def fail(self, command_id_value: str, error: str, status: str = "failed") -> Dict[str, Any]:
        if status not in {"failed", "skipped"}:
            status = "failed"
        command = self.get(command_id_value) or {}
        command_type = str(command.get("type") or "unknown")
        metrics.inc("aurecly_commands_total", labels={"type": command_type, "status": status})
        log_event("command_failed" if status == "failed" else "command_skipped", level="error" if status == "failed" else "info", command_id=command_id_value, command_type=command_type, error=error)
        return self.update(command_id_value, status=status, finished_at=utc_now(), error=error)

    def update_depth_metrics(self) -> None:
        counts = {status: 0 for status in COMMAND_STATUSES}
        for command in self.list():
            status = str(command.get("status") or "queued")
            counts[status] = counts.get(status, 0) + 1
        for status, count in counts.items():
            metrics.set("aurecly_command_queue_depth", count, labels={"status": status})
