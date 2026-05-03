from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional
from urllib.parse import parse_qs, urlparse

from .clients import KanboardClient, env_client
from .commands import CommandQueue
from .observability import log_event, metrics
from .status_api import candidate_detail, status_snapshot
from .workflows import enqueue_retry_command, enqueue_screening_command


ClientFactory = Callable[[], KanboardClient]


def _state_dir() -> str:
    return os.environ.get("STATE_DIR", "/app/state")


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: Dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def handle_get(path: str, query: Dict[str, list[str]], client_factory: ClientFactory, state_dir: str) -> tuple[int, Dict[str, Any]]:
    if path == "/summary":
        payload = status_snapshot(client_factory, state_dir)
        payload.pop("candidates", None)
        return 200, payload
    if path == "/candidates":
        return 200, status_snapshot(client_factory, state_dir)
    if path == "/candidate":
        payload = candidate_detail(query.get("query", [""])[0], client_factory, state_dir)
        if payload.get("error"):
            return (404 if payload["error"] == "candidate not found" else 400), payload
        return 200, payload
    if path == "/commands":
        return 200, {"commands": CommandQueue(state_dir).list()}
    if path.startswith("/commands/"):
        command_id = path.removeprefix("/commands/").strip("/")
        command = CommandQueue(state_dir).get(command_id)
        if command is None:
            return 404, {"error": "command not found", "id": command_id}
        return 200, command
    return 404, {"error": "not found"}


def handle_post(path: str, query: Dict[str, list[str]], client_factory: ClientFactory, state_dir: str) -> tuple[int, Dict[str, Any]]:
    queue = CommandQueue(state_dir)
    source = query.get("source", ["api"])[0] or "api"
    if path == "/commands/screening/send":
        command = enqueue_screening_command(queue, client_factory(), query.get("query", [""])[0], source)
        return 202, command
    if path == "/commands/candidate/retry":
        command = enqueue_retry_command(queue, client_factory(), query.get("query", [""])[0], source)
        return 202, command
    if path in {"/commands/candidate/advance", "/commands/candidate/reject"}:
        return 501, {"error": "reserved for later iteration", "path": path}
    return 404, {"error": "not found"}


def start_api_server(port: int, client_factory: ClientFactory = env_client, state_dir: Optional[str] = None) -> None:
    resolved_state_dir = state_dir or _state_dir()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            endpoint = parsed.path
            try:
                status, payload = handle_get(endpoint, parse_qs(parsed.query), client_factory, resolved_state_dir)
                json_response(self, status, payload)
                metrics.inc("aurecly_status_api_requests_total", labels={"endpoint": endpoint, "status": "ok" if status < 400 else "error"})
            except Exception as exc:
                log_event("api_get_error", level="error", endpoint=endpoint, error=str(exc))
                json_response(self, 500, {"error": "api request failed"})
                metrics.inc("aurecly_status_api_requests_total", labels={"endpoint": endpoint, "status": "exception"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            endpoint = parsed.path
            try:
                status, payload = handle_post(endpoint, parse_qs(parsed.query), client_factory, resolved_state_dir)
                json_response(self, status, payload)
                metrics.inc("aurecly_command_api_requests_total", labels={"endpoint": endpoint, "status": "ok" if status < 400 else "error"})
            except Exception as exc:
                log_event("api_post_error", level="error", endpoint=endpoint, error=str(exc))
                json_response(self, 500, {"error": "api request failed"})
                metrics.inc("aurecly_command_api_requests_total", labels={"endpoint": endpoint, "status": "exception"})

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log_event("api_server_started", port=port)
