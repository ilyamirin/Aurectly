from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .clients import KanboardClient
from .commands import CommandQueue, content_hash
from .content import cv_screen_comment, rejection_email, screening_email
from .email_outbox import EmailOutbox
from .heuristics import CandidateProfile, VacancyProfile, build_screening_questions, screen_cv
from .observability import log_event, metrics, span
from .pipeline import CandidateState
from .status_api import _find_project, _task_column


ALLOWED_SCREENING_SOURCE_STATES = {CandidateState.CV_RECEIVED.value, CandidateState.BOT_INTAKE.value}


def extract_candidate_profile(task: Dict[str, Any]) -> CandidateProfile:
    description = str(task.get("description") or "")
    title = str(task.get("title") or "Unknown candidate")
    name = title.split(" - ")[0].strip() or "Unknown candidate"
    heading = re.search(r"^#\s+(.+)$", description, re.MULTILINE)
    if heading:
        name = heading.group(1).strip()
    email_match = re.search(r"Email:\s*([^\s<]+@[^\s>]+)", description)
    email = email_match.group(1).strip() if email_match else f"{name.lower().replace(' ', '.')}@example.test"
    return CandidateProfile(name=name, email=email, cv_text=description)


def project_context(client: KanboardClient) -> Dict[str, Any]:
    vacancy = VacancyProfile.default_hft_go()
    project = _find_project(client, vacancy.title)
    if project is None:
        raise ValueError(f"Kanboard project not found: {vacancy.title}")
    project_id = int(project["id"])
    columns = client.get_columns(project_id)
    columns_by_id = {int(column["id"]): str(column["title"]) for column in columns}
    column_ids = {str(column["title"]): int(column["id"]) for column in columns}
    return {"project": project, "project_id": project_id, "columns_by_id": columns_by_id, "column_ids": column_ids}


def find_candidate_task(client: KanboardClient, query: str) -> Dict[str, Any]:
    ctx = project_context(client)
    normalized_query = query.strip().lower()
    if not normalized_query:
        raise ValueError("query is required")
    for task in client.get_tasks(int(ctx["project_id"])):
        haystack = f"{task.get('id')} {task.get('title', '')}".lower()
        if normalized_query in haystack:
            full_task = client.get_task(int(task["id"]))
            return {**task, **full_task, "column": _task_column(task, ctx["columns_by_id"]), "project_id": ctx["project_id"]}
    raise ValueError(f"candidate not found: {query}")


def move_task_to_state(client: KanboardClient, project_id: int, task_id: int, state: str) -> None:
    ctx = project_context(client)
    column_id = ctx["column_ids"].get(state)
    if column_id is None:
        raise ValueError(f"Kanboard column not found: {state}")
    client.move_task(project_id, task_id, column_id)
    metrics.inc("aurecly_kanboard_task_moves_total", labels={"state": state})
    log_event("kanboard_task_moved", task_id=task_id, state=state)


def add_task_comment(client: KanboardClient, task_id: int, content: str, marker: str = "") -> int:
    if marker:
        for comment in client.get_comments(task_id):
            body = str(comment.get("comment") or "")
            if marker in body:
                return int(comment["id"])
    comment_id = client.create_comment(task_id, content)
    metrics.inc("aurecly_kanboard_comments_total")
    log_event("kanboard_comment_created", task_id=task_id, comment_id=comment_id)
    return comment_id


def _event(
    event_type: str,
    candidate: CandidateProfile,
    task_id: int,
    state: str,
    decision: str,
    score: Optional[int] = None,
    next_action: str = "",
) -> Dict[str, Any]:
    return {
        "type": event_type,
        "email": candidate.email,
        "candidate": candidate.name,
        "task_id": task_id,
        "state": state,
        "decision": decision,
        "score": score,
        "next_action": next_action,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _append_state_event(state: Dict[str, Any], event: Dict[str, Any]) -> None:
    events = list(state.get("events", []))
    events.append(event)
    state["events"] = events


def enqueue_screening_command(queue: CommandQueue, client: KanboardClient, query: str, source: str) -> Dict[str, Any]:
    task = find_candidate_task(client, query)
    task_id = int(task["id"])
    key_hash = content_hash(f"screening/send:{task_id}")
    return queue.enqueue(
        "screening/send",
        task_id,
        CandidateState.SCREENING_SENT.value,
        key_hash,
        {"query": query, "task_id": task_id},
        source=source,
    )


def handle_screening_send(command: Dict[str, Any], client: KanboardClient, outbox: EmailOutbox, state: Dict[str, Any]) -> Dict[str, Any]:
    task_id = int(command["task_id"])
    ctx = project_context(client)
    task_summary = None
    for task in client.get_tasks(int(ctx["project_id"])):
        if int(task["id"]) == task_id:
            task_summary = task
            break
    if task_summary is None:
        raise ValueError(f"task not found: {task_id}")
    current_state = _task_column(task_summary, ctx["columns_by_id"])
    if current_state not in ALLOWED_SCREENING_SOURCE_STATES:
        return {"skipped": True, "reason": f"state {current_state} is not eligible for screening/send", "state": current_state}

    full_task = client.get_task(task_id)
    candidate = extract_candidate_profile({**task_summary, **full_task})
    vacancy = VacancyProfile.default_hft_go()
    with span("workflow.screening_send", candidate=candidate.name, task_id=task_id):
        result = screen_cv(candidate, vacancy)
        metrics.inc("aurecly_cv_screen_total", labels={"decision": result.decision})
        metrics.set("aurecly_candidate_cv_score", result.score, labels={"candidate": candidate.name, "decision": result.decision})
        comment = cv_screen_comment(candidate, result)
        if result.decision == "reject":
            next_state = CandidateState.CV_REJECTED.value
            subject, body = rejection_email(candidate, vacancy, result.rejection_reason)
            email_type = "cv_rejection"
            next_action = "Review polite rejection draft"
            questions: List[Dict[str, Any]] = []
        else:
            next_state = CandidateState.SCREENING_SENT.value
            questions_model = build_screening_questions(candidate, vacancy)
            questions = [question.__dict__ for question in questions_model]
            question_lines = "\n".join(f"{index}. [{item['source']}] {item['question']}" for index, item in enumerate(questions, start=1))
            comment = f"{comment}\n\n## Screening questions\n\n{question_lines}"
            subject, body = screening_email(candidate, vacancy, questions_model)
            email_type = "screening"
            next_action = "Wait for screening answers"

        comment_id = add_task_comment(client, task_id, comment, marker="## Bot CV screen")
        email = outbox.enqueue(
            f"screening/send:{task_id}:email:{email_type}",
            email_type,
            task_id,
            candidate.name,
            candidate.email,
            subject,
            body,
        )
        move_task_to_state(client, int(ctx["project_id"]), task_id, next_state)
        event = _event("cv_screen", candidate, task_id, next_state, result.decision, result.score, next_action)
        _append_state_event(state, event)
        metrics.inc("aurecly_pipeline_events_total", labels={"type": "cv_screen"})
        log_event("cv_screen", candidate=candidate.name, decision=result.decision, score=result.score, state=next_state)
        return {
            "candidate": candidate.name,
            "task_id": task_id,
            "from_state": current_state,
            "next_state": next_state,
            "decision": result.decision,
            "score": result.score,
            "comment_id": comment_id,
            "email_id": email["id"],
            "questions": questions,
        }


def enqueue_retry_command(queue: CommandQueue, client: KanboardClient, query: str, source: str) -> Dict[str, Any]:
    task = find_candidate_task(client, query)
    task_id = int(task["id"])
    latest = queue.latest_for_task(task_id, {"failed", "skipped"})
    retry_target = latest["id"] if latest else "screening/send"
    return queue.enqueue(
        "candidate/retry",
        task_id,
        "retry",
        content_hash(retry_target),
        {"query": query, "task_id": task_id, "retry_target": retry_target},
        source=source,
    )


def handle_candidate_retry(command: Dict[str, Any], queue: CommandQueue, client: KanboardClient, outbox: EmailOutbox, state: Dict[str, Any]) -> Dict[str, Any]:
    task_id = int(command["task_id"])
    latest = queue.latest_for_task(task_id, {"failed", "skipped"})
    if latest and latest.get("type") == "screening/send":
        retry_command = {**latest, "id": command["id"], "status": "running"}
        return handle_screening_send(retry_command, client, outbox, state)
    return {"skipped": True, "reason": "no retryable failed/skipped command found", "task_id": task_id}


def enqueue_bot_intake_commands(queue: CommandQueue, client: KanboardClient) -> List[Dict[str, Any]]:
    ctx = project_context(client)
    enqueued: List[Dict[str, Any]] = []
    for task in client.get_tasks(int(ctx["project_id"])):
        if _task_column(task, ctx["columns_by_id"]) != CandidateState.BOT_INTAKE.value:
            continue
        enqueued.append(enqueue_screening_command(queue, client, str(task["id"]), "bot_intake_poll"))
    return enqueued
