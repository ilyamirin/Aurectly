from __future__ import annotations

from typing import Any, Callable, Dict

import requests


def _candidate_name(item: Dict[str, Any]) -> str:
    explicit = str(item.get("candidate") or item.get("name") or "").strip()
    if explicit:
        return explicit
    return str(item.get("title") or "Unknown").split(" - ")[0].strip() or "Unknown"


def adapt_status_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    candidates = []
    for item in payload.get("candidates") or []:
        candidates.append(
            {
                "name": _candidate_name(item),
                "email": item.get("email") or "",
                "state": item.get("column") or item.get("state") or "Unknown",
                "task_id": int(item.get("task_id") or 0),
                "kanboard_title": item.get("title") or "",
                "kanboard_last_modified": item.get("last_modified") or "",
                "kanboard_assignee": item.get("assignee") or "",
                "cv_text": item.get("cv_text") or "",
                "cv_screen": item.get("cv_screen") or {},
                "screening_questions": list(item.get("screening_questions") or []),
                "last_email": item.get("last_email") or {},
                "kanboard_comment": item.get("kanboard_comment") or "",
            }
        )
    project = payload.get("project") or {}
    return {
        "source": payload.get("source") or "status_api",
        "vacancy": {"title": project.get("title") or "No vacancy seeded yet", "stack": ""},
        "columns": list(payload.get("columns") or []),
        "candidates": candidates,
        "events": list(payload.get("events") or []),
        "last_run_at": payload.get("last_run_at") or "",
        "nullclaw_healthy": payload.get("nullclaw_healthy"),
        "degraded": bool(payload.get("degraded")),
        "kanboard_error": payload.get("kanboard_error"),
    }


def load_state_from_api(api_url: str, get: Callable[..., Any] = requests.get) -> Dict[str, Any]:
    url = api_url.rstrip("/") + "/candidates"
    response = get(url, timeout=5)
    response.raise_for_status()
    return adapt_status_payload(response.json())
