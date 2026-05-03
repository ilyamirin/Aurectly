from __future__ import annotations

import base64
import json
import os
import smtplib
import time
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

import requests

from .observability import log_event, metrics, span


class KanboardError(RuntimeError):
    pass


class KanboardClient:
    def __init__(self, url: str, token: str, timeout: int = 20) -> None:
        self.url = url
        self.token = token
        self.timeout = timeout
        self._counter = 0

    def call(self, method: str, params: Optional[Dict[str, Any]] = None) -> Any:
        self._counter += 1
        started = time.monotonic()
        labels = {"method": method}
        with span("kanboard.jsonrpc", method=method):
            try:
                response = requests.post(
                    self.url,
                    auth=("jsonrpc", self.token),
                    json={"jsonrpc": "2.0", "method": method, "id": self._counter, "params": params or {}},
                    timeout=self.timeout,
                )
                metrics.set("aurecly_kanboard_api_latency_seconds", time.monotonic() - started, labels=labels)
                if response.status_code >= 400:
                    metrics.inc("aurecly_kanboard_api_calls_total", labels={**labels, "status": "http_error"})
                    raise KanboardError(f"Kanboard HTTP {response.status_code}: {response.text[:300]}")
                payload = response.json()
                if payload.get("error"):
                    metrics.inc("aurecly_kanboard_api_calls_total", labels={**labels, "status": "api_error"})
                    raise KanboardError(json.dumps(payload["error"], sort_keys=True))
                metrics.inc("aurecly_kanboard_api_calls_total", labels={**labels, "status": "ok"})
                return payload.get("result")
            except KanboardError:
                raise
            except Exception as exc:
                metrics.inc("aurecly_kanboard_api_calls_total", labels={**labels, "status": "exception"})
                log_event("kanboard_api_error", level="error", method=method, error=str(exc))
                raise

    def get_or_create_project(self, name: str, description: str) -> int:
        for project in self.get_projects():
            if project.get("name") == name:
                return int(project["id"])
        return int(self.call("createProject", {"name": name, "description": description}))

    def get_projects(self) -> List[Dict[str, Any]]:
        return list(self.call("getAllProjects") or [])

    def get_columns(self, project_id: int) -> List[Dict[str, Any]]:
        return list(self.call("getColumns", {"project_id": project_id}) or [])

    def ensure_columns(self, project_id: int, names: List[str]) -> Dict[str, int]:
        current = {item["title"]: int(item["id"]) for item in self.get_columns(project_id)}
        for name in names:
            if name not in current:
                current[name] = int(self.call("addColumn", {"project_id": project_id, "title": name}))
        return current

    def remove_unlisted_empty_columns(self, project_id: int, allowed_names: List[str]) -> None:
        allowed = set(allowed_names)
        for column in self.get_columns(project_id):
            if column.get("title") not in allowed:
                self.call("removeColumn", {"column_id": int(column["id"])})

    def order_columns(self, project_id: int, names: List[str]) -> None:
        columns = {item["title"]: int(item["id"]) for item in self.get_columns(project_id)}
        for position, name in enumerate(names, start=1):
            column_id = columns.get(name)
            if column_id:
                self.call("changeColumnPosition", {"project_id": project_id, "column_id": column_id, "position": position})

    def get_user_by_name(self, username: str) -> Optional[Dict[str, Any]]:
        user = self.call("getUserByName", {"username": username})
        return dict(user) if user else None

    def ensure_project_user(self, project_id: int, user_id: int, role: str = "project-manager") -> None:
        current_role = self.call("getProjectUserRole", {"project_id": project_id, "user_id": user_id})
        if current_role:
            if current_role != role:
                self.call("changeProjectUserRole", {"project_id": project_id, "user_id": user_id, "role": role})
            return
        self.call("addProjectUser", {"project_id": project_id, "user_id": user_id, "role": role})

    def update_project_owner(self, project_id: int, owner_id: int) -> bool:
        return bool(self.call("updateProject", {"project_id": project_id, "owner_id": owner_id}))

    def create_task(self, project_id: int, column_id: int, title: str, description: str, owner_id: int = 0) -> int:
        return int(
            self.call(
                "createTask",
                {"project_id": project_id, "column_id": column_id, "title": title, "description": description, "owner_id": owner_id},
            )
        )

    def get_or_create_task(self, project_id: int, column_id: int, title: str, description: str, owner_id: int = 0) -> int:
        for task in self.get_tasks(project_id):
            if task.get("title") == title:
                task_id = int(task["id"])
                self.update_task_description(task_id, description)
                if owner_id and int(task.get("owner_id") or 0) != owner_id:
                    self.assign_task(task_id, owner_id)
                return task_id
        return self.create_task(project_id, column_id, title, description, owner_id)

    def assign_task(self, task_id: int, owner_id: int) -> bool:
        return bool(self.call("updateTask", {"id": task_id, "owner_id": owner_id}))

    def update_task_description(self, task_id: int, description: str) -> bool:
        return bool(self.call("updateTask", {"id": task_id, "description": description}))

    def create_comment(self, task_id: int, content: str) -> int:
        return int(self.call("createComment", {"task_id": task_id, "user_id": 1, "content": content}))

    def get_comments(self, task_id: int) -> List[Dict[str, Any]]:
        return list(self.call("getAllComments", {"task_id": task_id}) or [])

    def remove_comment(self, comment_id: int) -> bool:
        return bool(self.call("removeComment", {"comment_id": comment_id}))

    def remove_seed_comments(self, task_id: int, marker: str = "## Candidate CV") -> None:
        for comment in self.get_comments(task_id):
            if str(comment.get("comment") or "").startswith(marker):
                self.remove_comment(int(comment["id"]))

    def get_tasks(self, project_id: int) -> List[Dict[str, Any]]:
        return list(self.call("getAllTasks", {"project_id": project_id, "status_id": 1}) or [])

    def get_task(self, task_id: int) -> Dict[str, Any]:
        return dict(self.call("getTask", {"task_id": task_id}) or {})

    def move_task(self, project_id: int, task_id: int, column_id: int) -> bool:
        return bool(
            self.call(
                "moveTaskPosition",
                {"project_id": project_id, "task_id": task_id, "column_id": column_id, "position": 1, "swimlane_id": 0},
            )
        )

    def close_task(self, task_id: int) -> bool:
        return bool(self.call("closeTask", {"task_id": task_id}))


@dataclass(frozen=True)
class MailMessage:
    message_id: str
    from_address: str
    subject: str
    text: str


@dataclass(frozen=True)
class EmailAttachment:
    filename: str
    content_type: str
    content: str


class MailpitClient:
    def __init__(self, api_url: str, smtp_host: str, smtp_port: int, from_address: str = "recruiter@aurecly.test") -> None:
        self.api_url = api_url.rstrip("/")
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.from_address = from_address

    def send(
        self,
        to_address: str,
        subject: str,
        body: str,
        headers: Optional[Dict[str, str]] = None,
        from_address: Optional[str] = None,
        attachments: Optional[List[EmailAttachment]] = None,
    ) -> None:
        message = EmailMessage()
        message["From"] = from_address or self.from_address
        message["To"] = to_address
        message["Subject"] = subject
        for key, value in (headers or {}).items():
            message[key] = value
        message.set_content(body)
        for attachment in attachments or []:
            maintype, _, subtype = attachment.content_type.partition("/")
            if not maintype or not subtype:
                maintype, subtype = "application", "octet-stream"
            if maintype == "text":
                message.add_attachment(attachment.content, subtype=subtype, filename=attachment.filename)
            else:
                message.add_attachment(attachment.content.encode("utf-8"), maintype=maintype, subtype=subtype, filename=attachment.filename)
        with span("mailpit.smtp.send", to=to_address, subject=subject):
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=10) as smtp:
                smtp.send_message(message)
        log_event("mail_sent", to=to_address, subject=subject)

    def list_messages(self) -> List[Dict[str, Any]]:
        response = requests.get(f"{self.api_url}/api/v1/messages", timeout=10)
        response.raise_for_status()
        payload = response.json()
        return list(payload.get("messages", []))

    def get_message(self, message_id: str) -> Dict[str, Any]:
        response = requests.get(f"{self.api_url}/api/v1/message/{message_id}", timeout=10)
        response.raise_for_status()
        return dict(response.json())


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str) -> None:
        self.token = token
        self.chat_id = chat_id

    def enabled(self) -> bool:
        return bool(self.token and self.chat_id and "CHANGE_ME" not in self.token and "CHANGE_ME" not in self.chat_id)

    def send(self, text: str) -> None:
        if not self.enabled():
            return
        response = requests.post(
            f"https://api.telegram.org/bot{self.token}/sendMessage",
            json={"chat_id": self.chat_id, "text": text[:3900]},
            timeout=10,
        )
        response.raise_for_status()


class NullclawClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def health(self) -> bool:
        try:
            with span("nullclaw.health"):
                response = requests.get(f"{self.base_url}/health", timeout=5)
            healthy = response.status_code == 200
            metrics.set("aurecly_nullclaw_healthy", 1 if healthy else 0)
            return healthy
        except requests.RequestException:
            metrics.set("aurecly_nullclaw_healthy", 0)
            return False


def env_client() -> KanboardClient:
    return KanboardClient(os.environ["KANBOARD_URL"], os.environ["KANBOARD_API_TOKEN"])
