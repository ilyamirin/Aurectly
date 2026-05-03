from __future__ import annotations

from typing import Any, Dict, List

from .pipeline import CandidateState


RUNTIME_FIELDS = {"cv_screen", "screening_questions", "last_email", "kanboard_comment"}


def candidate_name_from_title(title: str) -> str:
    return str(title or "Unknown").split(" - ")[0].strip() or "Unknown"


def sync_candidates_from_kanboard_snapshot(state: Dict[str, Any], snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Keep local dashboard cache aligned with Kanboard task columns.

    Kanboard is the durable source of truth. The local candidate list stores
    display/cache data, but stale generated fields must not imply a candidate
    progressed when Kanboard says the task is still at intake.
    """
    existing_by_name = {str(candidate.get("name") or ""): dict(candidate) for candidate in state.get("candidates", [])}
    synced: List[Dict[str, Any]] = []
    reset_names: set[str] = set()

    for task in snapshot.get("candidates", []):
        name = candidate_name_from_title(str(task.get("title") or ""))
        candidate = existing_by_name.get(name, {"name": name})
        column = str(task.get("column") or CandidateState.CV_RECEIVED.value)
        candidate.update(
            {
                "name": name,
                "state": column,
                "task_id": int(task.get("task_id") or 0),
                "kanboard_title": task.get("title"),
                "kanboard_last_modified": task.get("last_modified"),
                "kanboard_assignee": task.get("assignee", ""),
            }
        )
        if column == CandidateState.CV_RECEIVED.value:
            for field in RUNTIME_FIELDS:
                candidate.pop(field, None)
            reset_names.add(name)
        synced.append(candidate)

    if synced:
        state["candidates"] = synced
    state["columns"] = list(snapshot.get("columns") or state.get("columns") or [])
    project = snapshot.get("project") or {}
    if project.get("title"):
        vacancy = dict(state.get("vacancy") or {})
        vacancy["title"] = project["title"]
        state["vacancy"] = vacancy
    if reset_names:
        state["events"] = [
            event
            for event in state.get("events", [])
            if not (event.get("candidate") in reset_names and event.get("type") != "seed")
        ]
    return state
