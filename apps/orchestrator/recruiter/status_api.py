from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from .clients import KanboardClient, KanboardError, env_client
from .heuristics import VacancyProfile
from .observability import log_event, metrics
from .pipeline import CandidateState
from .state import StateStore


ClientFactory = Callable[[], KanboardClient]


def _project_title() -> str:
    return VacancyProfile.default_hft_go().title


def _state_dir() -> str:
    return os.environ.get("STATE_DIR", "/app/state")


def _task_column(task: Dict[str, Any], columns_by_id: Dict[int, str]) -> str:
    raw_column = task.get("column_title") or task.get("column_name")
    if raw_column:
        return str(raw_column)
    try:
        column_id = int(task.get("column_id") or 0)
    except (TypeError, ValueError):
        column_id = 0
    return columns_by_id.get(column_id, "Unknown")


def _task_summary(task: Dict[str, Any], columns_by_id: Dict[int, str]) -> Dict[str, Any]:
    return {
        "task_id": int(task.get("id") or 0),
        "title": str(task.get("title") or ""),
        "column": _task_column(task, columns_by_id),
        "assignee": task.get("assignee_username") or task.get("owner_username") or "",
        "status_id": int(task.get("is_active") or task.get("status_id") or 1),
        "last_modified": task.get("date_modification") or task.get("date_creation") or "",
    }


def _counts_by_column(candidates: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {item.value: 0 for item in CandidateState}
    for candidate in candidates:
        column = str(candidate.get("column") or "Unknown")
        counts[column] = counts.get(column, 0) + 1
    return counts


def _find_project(client: KanboardClient, title: str) -> Optional[Dict[str, Any]]:
    for project in client.get_projects():
        if project.get("name") == title:
            return dict(project)
    return None


def kanboard_snapshot(client: KanboardClient) -> Dict[str, Any]:
    title = _project_title()
    project = _find_project(client, title)
    if project is None:
        raise KanboardError(f"Kanboard project not found: {title}")
    project_id = int(project["id"])
    columns = client.get_columns(project_id)
    columns_by_id = {int(column["id"]): str(column["title"]) for column in columns}
    tasks = client.get_tasks(project_id)
    candidates = [_task_summary(task, columns_by_id) for task in tasks]
    return {
        "source": "kanboard",
        "project": {"id": project_id, "title": title},
        "columns": [str(column["title"]) for column in columns],
        "counts": _counts_by_column(candidates),
        "total": len(candidates),
        "active": sum(1 for item in candidates if item.get("column") not in {CandidateState.CV_REJECTED.value, CandidateState.SCREENING_REJECTED.value, CandidateState.TEST_REJECTED.value, CandidateState.CLOSED.value}),
        "rejected": sum(1 for item in candidates if "rejected" in str(item.get("column") or "").lower()),
        "candidates": candidates,
    }


def _candidate_name_from_title(title: str) -> str:
    return str(title or "Unknown").split(" - ")[0].strip() or "Unknown"


def enrich_snapshot_from_runtime_state(snapshot: Dict[str, Any], state_dir: Optional[str] = None) -> Dict[str, Any]:
    try:
        state = StateStore(state_dir or _state_dir()).load()
    except Exception as exc:
        log_event("status_api_runtime_enrichment_skipped", level="warning", error=str(exc))
        return snapshot
    runtime_by_name = {str(candidate.get("name") or ""): dict(candidate) for candidate in state.get("candidates", [])}
    enriched = []
    for item in snapshot.get("candidates", []):
        name = _candidate_name_from_title(str(item.get("title") or ""))
        runtime = runtime_by_name.get(name, {})
        merged = {**runtime, **item, "name": name, "state": item.get("column") or runtime.get("state") or "Unknown"}
        enriched.append(merged)
    snapshot["candidates"] = enriched
    if state.get("events") is not None:
        snapshot["events"] = state.get("events", [])
    if state.get("last_run_at"):
        snapshot["last_run_at"] = state["last_run_at"]
    if "nullclaw_healthy" in state:
        snapshot["nullclaw_healthy"] = state.get("nullclaw_healthy")
    return snapshot


def local_state_snapshot(state_dir: Optional[str] = None) -> Dict[str, Any]:
    state = StateStore(state_dir or _state_dir()).load()
    candidates = [
        {
            "task_id": 0,
            "title": f"{item.get('name', 'Unknown')} - {_project_title()}",
            "candidate": item.get("name") or "",
            "email": item.get("email") or "",
            "column": item.get("state") or "Unknown",
            "assignee": "",
            "status_id": 1,
            "last_modified": state.get("last_run_at") or "",
        }
        for item in state.get("candidates", [])
    ]
    counts = _counts_by_column(candidates)
    return {
        "source": "local_state",
        "project": {"id": 0, "title": state.get("vacancy", {}).get("title") or _project_title()},
        "columns": state.get("columns") or [item.value for item in CandidateState],
        "counts": counts,
        "total": len(candidates),
        "active": sum(1 for item in candidates if item.get("column") not in {CandidateState.CV_REJECTED.value, CandidateState.SCREENING_REJECTED.value, CandidateState.TEST_REJECTED.value, CandidateState.CLOSED.value}),
        "rejected": sum(1 for item in candidates if "rejected" in str(item.get("column") or "").lower()),
        "candidates": candidates,
        "degraded": True,
    }


def status_snapshot(client_factory: ClientFactory = env_client, state_dir: Optional[str] = None) -> Dict[str, Any]:
    try:
        snapshot = kanboard_snapshot(client_factory())
    except Exception as exc:
        log_event("status_api_kanboard_fallback", level="warning", error=str(exc))
        snapshot = local_state_snapshot(state_dir)
        snapshot["kanboard_error"] = str(exc)
        return snapshot
    return enrich_snapshot_from_runtime_state(snapshot, state_dir)


def candidate_detail(query: str, client_factory: ClientFactory = env_client, state_dir: Optional[str] = None) -> Dict[str, Any]:
    normalized_query = query.strip().lower()
    if not normalized_query:
        return {"error": "query is required"}

    snapshot = status_snapshot(client_factory, state_dir)
    for candidate in snapshot.get("candidates", []):
        haystack = " ".join(
            [
                str(candidate.get("title") or ""),
                str(candidate.get("candidate") or ""),
                str(candidate.get("email") or ""),
            ]
        ).lower()
        if normalized_query not in haystack:
            continue
        task_id = int(candidate.get("task_id") or 0)
        detail: Dict[str, Any] = {**candidate, "project": snapshot.get("project"), "source": snapshot.get("source")}
        if task_id and snapshot.get("source") == "kanboard":
            try:
                client = client_factory()
                task = client.get_task(task_id)
                comments = client.get_comments(task_id)
                detail["description_excerpt"] = str(task.get("description") or "")[:1200]
                detail["recent_comments"] = [
                    {
                        "id": int(comment.get("id") or 0),
                        "author": comment.get("username") or comment.get("name") or "",
                        "created_at": comment.get("date_creation") or "",
                        "comment": str(comment.get("comment") or "")[:800],
                    }
                    for comment in comments[-5:]
                ]
            except Exception as exc:
                detail["detail_error"] = str(exc)
        return detail
    return {"error": "candidate not found", "query": query, "source": snapshot.get("source"), "candidates": snapshot.get("candidates", [])}


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: Dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def start_status_api_server(port: int, client_factory: ClientFactory = env_client, state_dir: Optional[str] = None) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            endpoint = parsed.path
            try:
                if endpoint == "/summary":
                    payload = status_snapshot(client_factory, state_dir)
                    payload.pop("candidates", None)
                elif endpoint == "/candidates":
                    payload = status_snapshot(client_factory, state_dir)
                elif endpoint == "/candidate":
                    query = parse_qs(parsed.query).get("query", [""])[0]
                    payload = candidate_detail(query, client_factory, state_dir)
                    if payload.get("error"):
                        _json_response(self, 404 if payload["error"] == "candidate not found" else 400, payload)
                        metrics.inc("aurecly_status_api_requests_total", labels={"endpoint": endpoint, "status": "error"})
                        return
                else:
                    _json_response(self, 404, {"error": "not found"})
                    metrics.inc("aurecly_status_api_requests_total", labels={"endpoint": endpoint, "status": "not_found"})
                    return
                _json_response(self, 200, payload)
                metrics.inc("aurecly_status_api_requests_total", labels={"endpoint": endpoint, "status": "ok"})
            except Exception as exc:
                log_event("status_api_error", level="error", endpoint=endpoint, error=str(exc))
                _json_response(self, 500, {"error": "status api failed"})
                metrics.inc("aurecly_status_api_requests_total", labels={"endpoint": endpoint, "status": "exception"})

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log_event("status_api_server_started", port=port)
