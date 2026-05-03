from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .json_store import JsonFileStore
from .observability import log_event, metrics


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
        self.store = JsonFileStore(state_dir, "commands.json", {"commands": []})

    def list(self) -> List[Dict[str, Any]]:
        return list(self.store.load().get("commands", []))

    def get(self, command_id_value: str) -> Optional[Dict[str, Any]]:
        for command in self.list():
            if command.get("id") == command_id_value:
                return dict(command)
        return None

    def enqueue(
        self,
        command_type: str,
        task_id: int,
        target_state: str,
        content_hash_value: str,
        payload: Dict[str, Any],
        source: str = "api",
    ) -> Dict[str, Any]:
        current = self.store.load()
        commands = list(current.get("commands", []))
        idempotency_key = f"{command_type}:{task_id}:{target_state}:{content_hash_value}"
        for command in commands:
            if command.get("idempotency_key") == idempotency_key:
                return dict(command)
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
        commands.append(command)
        current["commands"] = commands
        self.store.save(current)
        metrics.inc("aurecly_commands_total", labels={"type": command_type, "status": "queued"})
        log_event("command_queued", command_id=command["id"], command_type=command_type, task_id=task_id, source=source)
        return dict(command)

    def queued(self) -> List[Dict[str, Any]]:
        return [command for command in self.list() if command.get("status") == "queued"]

    def latest_for_task(self, task_id: int, statuses: Optional[set[str]] = None) -> Optional[Dict[str, Any]]:
        candidates = [
            command
            for command in self.list()
            if int(command.get("task_id") or 0) == task_id and (statuses is None or command.get("status") in statuses)
        ]
        candidates.sort(key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""), reverse=True)
        return dict(candidates[0]) if candidates else None

    def update(self, command_id_value: str, **fields: Any) -> Dict[str, Any]:
        current = self.store.load()
        commands = list(current.get("commands", []))
        for index, command in enumerate(commands):
            if command.get("id") != command_id_value:
                continue
            updated = {**command, **fields, "updated_at": utc_now()}
            commands[index] = updated
            current["commands"] = commands
            self.store.save(current)
            return dict(updated)
        raise KeyError(command_id_value)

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
