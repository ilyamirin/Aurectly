from __future__ import annotations

import os
import re
import hashlib
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

from .calendar import RadicaleCalendarClient
from .clients import EmailAttachment, KanboardClient, MailpitClient
from .content import assignment_email, cv_screen_comment, email_delivered_comment, final_interview_email
from .artifacts import (
    ArtifactValidationError,
    discover_assignments,
    parse_artifact_json,
    validate_cv_artifact,
    validate_homework_artifact,
    validate_screening_artifact,
)
from .homework import evaluate_homework_submission
from .models import Assignment, CandidateProfile, ScreeningQuestion, ScreeningResult, VacancyProfile
from .observability import log_event, metrics
from .pipeline import CandidateState
from .runtime_store import RuntimeStore


TASK_TOKEN_RE = re.compile(r"\[AUR-TASK-(\d+)\]")
INBOUND_CV_EXCERPT_CHARS = 1200


def _cv_decision_from_comment(body: str) -> Optional[str]:
    match = re.search(r"Decision:\s*\*\*([a-z_]+)\*\*", body)
    if not match:
        return None
    decision = match.group(1)
    if decision in {"advance", "reject", "manual_review"}:
        return decision
    return None


def _homework_status_from_comment(body: str) -> str:
    if "go test timed out after 30 seconds" in body.lower():
        return "timeout"
    if "Go tests passed: True" in body:
        return "passed"
    return "failed"


def _address_value(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("Address") or value.get("address") or "")
    return str(value or "")


def _header_value(headers: Any, name: str) -> str:
    if not isinstance(headers, dict):
        return ""
    for key, value in headers.items():
        if str(key).lower() != name.lower():
            continue
        if isinstance(value, list):
            return str(value[0]) if value else ""
        return str(value)
    return ""


def _email_type_from_message(message: Mapping[str, Any]) -> Optional[str]:
    explicit_type = _header_value(message.get("Headers"), "X-Aurecly-Email-Type")
    if explicit_type:
        return explicit_type
    subject = str(message.get("Subject") or "")
    if subject.startswith("Screening questions"):
        return "screening"
    if subject.startswith("Update on your application"):
        return "cv_rejection"
    if subject.startswith("Test assignment"):
        return "assignment"
    if subject.startswith("Final interview"):
        return "final_interview"
    return None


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


def task_intake_run_id(task: Dict[str, Any]) -> str:
    description = str(task.get("description") or "")
    description_hash = hashlib.sha256(description.encode("utf-8")).hexdigest()[:12]
    moved_at = str(task.get("date_moved") or task.get("date_modification") or task.get("date_creation") or "unknown")
    return f"{moved_at}:{description_hash}"


def content_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def candidate_context(candidate: CandidateProfile, vacancy: VacancyProfile, task: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return {
        "candidate": {"name": candidate.name, "email": candidate.email, "cv_text": candidate.cv_text},
        "vacancy": {"title": vacancy.title, "stack": vacancy.stack},
        "task": dict(task or {}),
    }


def inbound_candidate_context(candidate: CandidateProfile, vacancy: VacancyProfile, task: Mapping[str, Any], column: str) -> Dict[str, Any]:
    return {
        "candidate": {
            "name": candidate.name,
            "email": candidate.email,
            "cv_excerpt": candidate.cv_text[:INBOUND_CV_EXCERPT_CHARS],
        },
        "vacancy": {"title": vacancy.title, "stack": vacancy.stack},
        "task": {
            "id": int(task.get("id") or 0),
            "title": str(task.get("title") or ""),
            "column": column,
        },
    }


def ensure_task_token(subject: str, body: str, vacancy: VacancyProfile, task_id: int, default_subject_prefix: str) -> tuple[str, str]:
    token = f"[AUR-TASK-{task_id}]"
    clean_subject = subject.strip() or f"{default_subject_prefix} for {vacancy.title}"
    if token not in clean_subject:
        clean_subject = f"{clean_subject} {token}"
    clean_body = body.strip()
    if token not in clean_body:
        clean_body = f"{clean_body}\n\nPlease keep {token} in the subject when replying."
    return clean_subject, clean_body


def assignment_from_dict(payload: Mapping[str, Any]) -> Assignment:
    return Assignment(
        slug=str(payload.get("slug") or ""),
        title=str(payload.get("title") or ""),
        summary=str(payload.get("summary") or ""),
    )


def comment_field(body: str, name: str) -> str:
    match = re.search(rf"^{re.escape(name)}:\s*(.+?)\s*$", body, re.MULTILINE)
    return match.group(1).strip() if match else ""


def assignment_run_id_from_comment(body: str, slug: str) -> str:
    request = comment_field(body, "Request")
    message = comment_field(body, "Message")
    if request or message:
        return f"{slug}:{content_hash(f'request:{request}:message:{message}')}"
    subject = comment_field(body, "Subject")
    return f"{slug}:historical:{content_hash(subject or body)}"


def task_column(task: Dict[str, Any], columns_by_id: Dict[int, str]) -> str:
    raw_column = task.get("column_title") or task.get("column_name")
    if raw_column:
        return str(raw_column)
    return columns_by_id.get(int(task.get("column_id") or 0), "Unknown")


def parse_task_token(subject: str, headers: Optional[Dict[str, Any]] = None) -> Optional[int]:
    headers = headers or {}
    header_task = headers.get("X-Aurecly-Task-ID") or headers.get("x-aurecly-task-id")
    if header_task:
        try:
            return int(header_task)
        except (TypeError, ValueError):
            return None
    match = TASK_TOKEN_RE.search(subject)
    return int(match.group(1)) if match else None


class RecruiterRuntime:
    def __init__(
        self,
        state_dir: str,
        kanboard: KanboardClient,
        mailpit: MailpitClient,
        assignments_dir: str = "/app/assignments",
        email_delivery_mode: str = "mailpit",
        homework_evaluator: Optional[Callable[[str, str, str], Dict[str, object]]] = None,
        calendar: Optional[RadicaleCalendarClient] = None,
    ) -> None:
        self.store = RuntimeStore(state_dir)
        self.kanboard = kanboard
        self.mailpit = mailpit
        self.assignments_dir = assignments_dir
        self.email_delivery_mode = email_delivery_mode
        self.vacancy = VacancyProfile.default_hft_go()
        self.homework_evaluator = homework_evaluator or evaluate_homework_submission
        self.calendar = calendar

    def project_context(self) -> Dict[str, Any]:
        for project in self.kanboard.get_projects():
            if project.get("name") == self.vacancy.title:
                project_id = int(project["id"])
                columns = self.kanboard.get_columns(project_id)
                return {
                    "project_id": project_id,
                    "columns_by_id": {int(column["id"]): str(column["title"]) for column in columns},
                    "column_ids": {str(column["title"]): int(column["id"]) for column in columns},
                }
        raise ValueError(f"Kanboard project not found: {self.vacancy.title}")

    def move_task_to_state(self, project_id: int, task_id: int, state: str, column_ids: Dict[str, int]) -> None:
        column_id = column_ids.get(state)
        if column_id is None:
            raise ValueError(f"Kanboard column not found: {state}")
        self.kanboard.move_task(project_id, task_id, column_id)
        log_event("kanboard_task_moved", task_id=task_id, state=state)

    def add_comment_once(self, task_id: int, marker: str, content: str) -> int:
        for comment in self.kanboard.get_comments(task_id):
            if str(comment.get("comment") or "").startswith(marker):
                return int(comment.get("id") or 0)
        return int(self.kanboard.create_comment(task_id, content))

    def assignment_options(self) -> List[Dict[str, str]]:
        return discover_assignments(self.assignments_dir)

    def assignment_by_slug(self, slug: str) -> Assignment:
        for item in self.assignment_options():
            if item["slug"] == slug:
                return Assignment(slug=item["slug"], title=item["title"], summary=item["summary"])
        raise ArtifactValidationError(f"unknown assignment recorded in Kanboard: {slug}")

    def recorded_assignment(self, task_id: int) -> Optional[Assignment]:
        recorded = self.recorded_assignment_run(task_id)
        return recorded[0] if recorded else None

    def recorded_assignment_run(self, task_id: int) -> Optional[tuple[Assignment, str]]:
        for comment in reversed(self.kanboard.get_comments(task_id)):
            body = str(comment.get("comment") or "")
            if not body.startswith("## Coding assignment sent"):
                continue
            match = re.search(r"^Assignment:\s*([A-Za-z0-9_.-]+)\s*$", body, re.MULTILINE)
            if match:
                slug = match.group(1)
                return self.assignment_by_slug(slug), assignment_run_id_from_comment(body, slug)
        return None

    def recorded_screening_questions(self, task_id: int) -> List[Dict[str, str]]:
        for comment in reversed(self.kanboard.get_comments(task_id)):
            body = str(comment.get("comment") or "")
            if "## Screening questions" not in body:
                continue
            section = body.split("## Screening questions", 1)[1]
            questions: List[Dict[str, str]] = []
            for line in section.splitlines():
                match = re.match(r"^\s*\d+\.\s+\[(cv|vacancy)\]\s+(.+)$", line.strip())
                if match:
                    questions.append({"source": match.group(1), "question": match.group(2).strip()})
            if questions:
                return questions
        return []

    def add_artifact_error_comment(self, task_id: int, stage: str, error: Exception) -> None:
        self.kanboard.create_comment(
            task_id,
            (
                "## Bot manual review required\n\n"
                f"Stage: {stage}\n\n"
                f"Reason: model artifact validation failed: {str(error)[:800]}"
            ),
        )

    def send_mail(
        self,
        task_id: int,
        email_type: str,
        to_address: str,
        subject: str,
        body: str,
        idempotency_key: Optional[str] = None,
        attachments: Optional[List[EmailAttachment]] = None,
    ) -> bool:
        key = idempotency_key or f"email:{email_type}:{task_id}:{subject}"
        if not self.store.claim_key(key):
            return False
        if self.email_delivery_mode != "mailpit":
            log_event("email_suppressed", task_id=task_id, email_type=email_type, mode=self.email_delivery_mode)
            return False
        self.mailpit.send(
            to_address,
            subject,
            body,
            headers={"X-Aurecly-Task-ID": str(task_id), "X-Aurecly-Email-Type": email_type},
            attachments=attachments,
        )
        metrics.inc("aurecly_mail_sent_total", labels={"type": email_type, "status": "sent"})
        return True

    def sync_metrics(self, tasks: List[Dict[str, Any]], columns_by_id: Dict[int, str]) -> None:
        counts = {item.value: 0 for item in CandidateState}
        cv_screen_counts = {"advance": 0, "reject": 0, "manual_review": 0}
        homework_evaluation_counts = {"passed": 0, "failed": 0, "timeout": 0}
        for task in tasks:
            state = task_column(task, columns_by_id)
            counts[state] = counts.get(state, 0) + 1
        metrics.set("aurecly_candidates_total", len(tasks))
        metrics.set("aurecly_candidates_active", sum(count for state, count in counts.items() if "rejected" not in state.lower() and state != CandidateState.CLOSED.value))
        metrics.set("aurecly_candidates_rejected", sum(count for state, count in counts.items() if "rejected" in state.lower()))
        for state, count in counts.items():
            metrics.set("aurecly_candidate_state", count, labels={"state": state})
        for task in tasks:
            task_id = int(task.get("id") or 0)
            if not task_id:
                continue
            candidate_name = str(task.get("title") or "Unknown").split(" - ")[0].strip() or "Unknown"
            for comment in self.kanboard.get_comments(task_id):
                body = str(comment.get("comment") or "")
                score_match = re.search(r"Score:\s*\*\*(\d+)/100\*\*", body)
                if not score_match:
                    continue
                score = int(score_match.group(1))
                if body.startswith("## Bot CV screen"):
                    decision = _cv_decision_from_comment(body)
                    if decision is None:
                        continue
                    cv_screen_counts[decision] = cv_screen_counts.get(decision, 0) + 1
                    metrics.set("aurecly_candidate_cv_score", score, labels={"candidate": candidate_name, "decision": decision})
                elif body.startswith("## Bot screening evaluation"):
                    decision_match = re.search(r"Decision:\s*([a-z_]+)", body)
                    metrics.set("aurecly_candidate_screening_score", score, labels={"candidate": candidate_name, "decision": decision_match.group(1) if decision_match else "unknown"})
                elif body.startswith("## Homework test result"):
                    passed = "Passed: True" in body
                    homework_status = _homework_status_from_comment(body)
                    homework_evaluation_counts[homework_status] = homework_evaluation_counts.get(homework_status, 0) + 1
                    metrics.set("aurecly_candidate_homework_score", score, labels={"candidate": candidate_name, "passed": str(passed).lower()})
        for decision, count in cv_screen_counts.items():
            metrics.set_counter("aurecly_cv_screen_total", count, labels={"decision": decision})
        for status, count in homework_evaluation_counts.items():
            metrics.set_counter("aurecly_homework_evaluations_total", count, labels={"status": status})
        processed_counts = self.store.processed_message_counts()
        for purpose in ("outbound", "screening_reply", "homework_reply"):
            metrics.set("aurecly_mail_processed_messages", processed_counts.get(purpose, 0), labels={"purpose": purpose})
        try:
            mail_messages = self.mailpit.list_messages()
            metrics.set("aurecly_mailpit_messages_total", len(mail_messages))
            email_counts: Dict[str, int] = {
                "screening": 0,
                "cv_rejection": 0,
                "assignment": 0,
                "final_interview": 0,
                "unknown": 0,
            }
            for message in mail_messages:
                if _address_value(message.get("From")).lower() != "recruiter@aurecly.test":
                    continue
                email_type = _email_type_from_message(message) or "unknown"
                email_counts[email_type] = email_counts.get(email_type, 0) + 1
            for email_type, count in email_counts.items():
                metrics.set_counter("aurecly_mail_sent_total", count, labels={"type": email_type, "status": "sent"})
        except Exception as exc:
            log_event("mailpit_metrics_sync_failed", level="warning", error=str(exc))

    def summary(self) -> Dict[str, Any]:
        ctx = self.project_context()
        tasks = self.kanboard.get_tasks(int(ctx["project_id"]))
        candidates = [
            {
                "task_id": int(task.get("id") or 0),
                "title": str(task.get("title") or ""),
                "column": task_column(task, ctx["columns_by_id"]),
                "last_modified": task.get("date_modification") or task.get("date_creation") or "",
            }
            for task in tasks
        ]
        counts: Dict[str, int] = {item.value: 0 for item in CandidateState}
        for candidate in candidates:
            counts[candidate["column"]] = counts.get(candidate["column"], 0) + 1
        return {
            "source": "kanboard",
            "project": {"id": int(ctx["project_id"]), "title": self.vacancy.title},
            "counts": counts,
            "total": len(candidates),
            "candidates": candidates,
        }

    def candidate_detail(self, query: str) -> Dict[str, Any]:
        normalized = query.strip().lower()
        for candidate in self.summary()["candidates"]:
            if normalized in f"{candidate['task_id']} {candidate['title']}".lower():
                task = self.kanboard.get_task(int(candidate["task_id"]))
                comments = self.kanboard.get_comments(int(candidate["task_id"]))
                return {
                    **candidate,
                    "description_excerpt": str(task.get("description") or "")[:1200],
                    "recent_comments": [
                        {
                            "id": int(comment.get("id") or 0),
                            "comment": str(comment.get("comment") or "")[:800],
                        }
                        for comment in comments[-5:]
                    ],
                }
        return {"error": "candidate not found", "query": query}

    def next_action(self) -> Dict[str, Any]:
        ctx = self.project_context()
        project_id = int(ctx["project_id"])
        tasks = self.kanboard.get_tasks(project_id)
        self.sync_metrics(tasks, ctx["columns_by_id"])
        for task in tasks:
            state = task_column(task, ctx["columns_by_id"])
            if state != CandidateState.BOT_INTAKE.value:
                continue
            full_task = self.kanboard.get_task(int(task["id"]))
            versioned_task = {**task, **full_task}
            run_id = task_intake_run_id(versioned_task)
            request_id = f"cv_screen:{int(task['id'])}:{run_id}"
            if self.store.has_key(f"artifact_applied:{request_id}"):
                continue
            candidate = extract_candidate_profile(versioned_task)
            return {
                "action": "cv_screen",
                "request_id": request_id,
                "task_id": int(task["id"]),
                "run_id": run_id,
                "candidate": candidate_context(candidate, self.vacancy, versioned_task),
                "assignments": self.assignment_options(),
                "schema": "cv_screen_v1",
            }
        inbound = self.next_inbound_action(project_id, ctx["columns_by_id"])
        if inbound:
            return inbound
        return {"action": "none"}

    def sync_observability_once(self) -> Dict[str, Any]:
        started = time.monotonic()
        ctx = self.project_context()
        tasks = self.kanboard.get_tasks(int(ctx["project_id"]))
        self.sync_metrics(tasks, ctx["columns_by_id"])
        duration = time.monotonic() - started
        metrics.set("aurecly_recruiter_tick_duration_seconds", duration)
        metrics.set("aurecly_recruiter_metrics_sync_duration_seconds", duration)
        log_event("recruiter_metrics_sync_completed", duration_seconds=round(duration, 3), task_count=len(tasks))
        return {"action": "metrics_sync", "task_count": len(tasks), "duration_seconds": round(duration, 3)}

    def next_inbound_action(self, project_id: int, columns_by_id: Dict[int, str]) -> Optional[Dict[str, Any]]:
        for summary in self.mailpit.list_messages():
            message_id = str(summary.get("ID") or summary.get("Id") or summary.get("id") or "")
            if not message_id or self.store.is_message_processed(message_id):
                continue
            message = self.mailpit.get_message(message_id) if hasattr(self.mailpit, "get_message") else summary
            from_address = self._address(message.get("From"))
            if from_address == "recruiter@aurecly.test":
                self.store.mark_message_processed(message_id, "outbound")
                continue
            subject = str(message.get("Subject") or "")
            task_id = parse_task_token(subject, message.get("Headers") or {})
            if not task_id:
                continue
            task = self.kanboard.get_task(task_id)
            state = task_column(task, columns_by_id)
            body = str(message.get("Text") or message.get("text") or message.get("Body") or "")
            candidate = extract_candidate_profile(task)
            if state == CandidateState.SCREENING_SENT.value:
                request_id = f"screening_reply:{task_id}:{message_id}:{content_hash(body)}"
                if self.store.has_key(f"artifact_applied:{request_id}"):
                    continue
                return {
                    "action": "screening_reply",
                    "request_id": request_id,
                    "task_id": task_id,
                    "message_id": message_id,
                    "candidate": inbound_candidate_context(candidate, self.vacancy, task, state),
                    "questions": self.recorded_screening_questions(task_id),
                    "email": {"from": from_address, "subject": subject, "body": body},
                    "assignments": self.assignment_options(),
                    "schema": "screening_reply_v1",
                }
            if state == CandidateState.TEST_SENT.value:
                recorded = self.recorded_assignment_run(task_id)
                if recorded is None:
                    continue
                assignment, assignment_run_id = recorded
                request_id = f"homework_reply:{task_id}:{assignment_run_id}:{message_id}:{content_hash(body)}"
                if self.store.has_key(f"artifact_applied:{request_id}"):
                    continue
                test_result = self.homework_evaluator(body, assignment.slug, self.assignments_dir)
                return {
                    "action": "homework_reply",
                    "request_id": request_id,
                    "task_id": task_id,
                    "message_id": message_id,
                    "assignment_run_id": assignment_run_id,
                    "candidate": candidate_context(candidate, self.vacancy, task),
                    "assignment": {"slug": assignment.slug, "title": assignment.title, "summary": assignment.summary},
                    "email": {"from": from_address, "subject": subject, "body": body},
                    "test_result": test_result,
                    "schema": "homework_review_v1",
                }
        return None

    def apply_artifact(self, request_id: str, artifact_json: str) -> Dict[str, Any]:
        if self.store.has_key(f"artifact_applied:{request_id}"):
            return {"applied": False, "request_id": request_id, "reason": "already applied"}
        action = self.next_action()
        if action.get("request_id") != request_id:
            return {"applied": False, "request_id": request_id, "reason": "request is no longer pending", "current_action": action}
        try:
            artifact = parse_artifact_json(artifact_json)
        except ArtifactValidationError as exc:
            task_id = int(action.get("task_id") or 0)
            if task_id:
                self.add_artifact_error_comment(task_id, str(action.get("action") or "unknown"), exc)
            return {"applied": False, "request_id": request_id, "reason": "artifact validation failed", "error": str(exc)}
        ctx = self.project_context()
        try:
            if action["action"] == "cv_screen":
                result = self.apply_cv_artifact(int(action["task_id"]), str(action["run_id"]), action, artifact, int(ctx["project_id"]), ctx["column_ids"])
            elif action["action"] == "screening_reply":
                result = self.apply_screening_artifact(int(action["task_id"]), str(action["message_id"]), action, artifact, int(ctx["project_id"]), ctx["column_ids"])
            elif action["action"] == "homework_reply":
                result = self.apply_homework_artifact(int(action["task_id"]), str(action["message_id"]), action, artifact, int(ctx["project_id"]), ctx["column_ids"])
            else:
                return {"applied": False, "request_id": request_id, "reason": "unsupported action"}
        except ArtifactValidationError as exc:
            task_id = int(action.get("task_id") or 0)
            if task_id:
                self.add_artifact_error_comment(task_id, str(action.get("action") or "unknown"), exc)
            return {"applied": False, "request_id": request_id, "reason": "artifact validation failed", "error": str(exc)}
        self.store.claim_key(f"artifact_applied:{request_id}")
        return {"applied": True, "request_id": request_id, **result}

    def apply_cv_artifact(self, task_id: int, run_id: str, action: Mapping[str, Any], artifact: Mapping[str, Any], project_id: int, column_ids: Dict[str, int]) -> Dict[str, Any]:
        payload = validate_cv_artifact(artifact)
        candidate = extract_candidate_profile(self.kanboard.get_task(task_id))
        result = ScreeningResult(
            decision=str(payload["decision"]),
            score=int(payload["score"]),
            positive_signals=[str(item) for item in payload.get("positive_signals", [])],
            missing_signals=[str(item) for item in payload.get("missing_signals", [])],
            rejection_reason=str(payload.get("kanboard_comment") or ""),
        )
        metrics.inc("aurecly_cv_screen_total", labels={"decision": result.decision})
        metrics.set("aurecly_candidate_cv_score", result.score, labels={"candidate": candidate.name, "decision": result.decision})
        comment = cv_screen_comment(candidate, result).replace("## Bot CV screen\n\n", f"## Bot CV screen\n\nRun: {run_id}\n\n", 1)
        comment = f"{comment}\n\nRisks: {', '.join(str(item) for item in payload.get('risks', [])) or 'none'}"
        if result.decision == "advance":
            questions = [ScreeningQuestion(source=str(item["source"]), question=str(item["question"])) for item in payload["questions"]]
            question_lines = "\n".join(f"{index}. [{item.source}] {item.question}" for index, item in enumerate(questions, start=1))
            self.add_comment_once(task_id, f"## Bot CV screen\n\nRun: {run_id}", f"{comment}\n\n## Screening questions\n\n{question_lines}")
            subject, body = ensure_task_token(str(payload["email_subject"]), str(payload["email_body"]), self.vacancy, task_id, "Screening questions")
            if self.send_mail(task_id, "screening", candidate.email, subject, body, f"email:screening:{task_id}:{run_id}:{subject}"):
                delivery_comment = email_delivered_comment(subject).replace("## Email delivered\n\n", f"## Email delivered\n\nRun: {run_id}\n\n", 1)
                self.add_comment_once(task_id, f"## Email delivered\n\nRun: {run_id}", delivery_comment)
            self.move_task_to_state(project_id, task_id, CandidateState.SCREENING_SENT.value, column_ids)
        elif result.decision == "reject":
            self.add_comment_once(task_id, f"## Bot CV screen\n\nRun: {run_id}", comment)
            subject, body = ensure_task_token(str(payload["email_subject"]), str(payload["email_body"]), self.vacancy, task_id, "Update on your application")
            self.send_mail(task_id, "cv_rejection", candidate.email, subject, body, f"email:cv_rejection:{task_id}:{run_id}:{subject}")
            self.move_task_to_state(project_id, task_id, CandidateState.CV_REJECTED.value, column_ids)
        else:
            self.add_comment_once(task_id, f"## Bot CV screen\n\nRun: {run_id}", f"{comment}\n\nManual review required before sending screening.")
        return {"action": "cv_screen", "decision": result.decision, "score": result.score}

    def apply_screening_artifact(self, task_id: int, message_id: str, action: Mapping[str, Any], artifact: Mapping[str, Any], project_id: int, column_ids: Dict[str, int]) -> Dict[str, Any]:
        payload = validate_screening_artifact(artifact, self.assignment_options())
        if not self.store.mark_message_processed(message_id, "screening_reply", task_id):
            return {"action": "screening_reply", "decision": "duplicate"}
        metrics.inc("aurecly_mail_messages_processed_total", labels={"purpose": "screening_reply"})
        candidate = extract_candidate_profile(self.kanboard.get_task(task_id))
        request_id = str(action.get("request_id") or f"screening_reply:{task_id}:{message_id}")
        parsed = payload["parsed"]
        evaluation = payload["evaluation"]
        answer_lines = "\n".join(f"{item.get('question_index')}. {item.get('answer')}" for item in parsed.get("answers", []))
        self.add_comment_once(
            task_id,
            f"## Candidate screening answers\n\nRequest: {request_id}",
            f"## Candidate screening answers\n\nRequest: {request_id}\n\nMessage: {message_id}\n\n{answer_lines}",
        )
        self.move_task_to_state(project_id, task_id, CandidateState.SCREENING_ANSWERED.value, column_ids)
        score = int(evaluation["score"])
        decision = str(evaluation["decision"])
        metrics.set("aurecly_candidate_screening_score", score, labels={"candidate": candidate.name, "decision": decision})
        metrics.inc("aurecly_policy_decisions_total", labels={"decision": decision, "stage": "screening"})
        red_flags = [str(item) for item in evaluation.get("red_flags", [])]
        self.add_comment_once(
            task_id,
            f"## Bot screening evaluation\n\nRequest: {request_id}",
            (
                "## Bot screening evaluation\n\n"
                f"Request: {request_id}\n\n"
                f"Message: {message_id}\n\n"
                f"Decision: {decision}\n\n"
                f"Score: **{score}/100**\n\n"
                f"Rationale: {evaluation['rationale']}\n\n"
                f"Red flags: {', '.join(red_flags) or 'none'}"
            ),
        )
        if decision == "advance":
            assignment = assignment_from_dict(payload["assignment"])
            self.send_assignment(project_id, task_id, candidate, assignment, column_ids, request_id, message_id)
        elif decision == "reject":
            self.move_task_to_state(project_id, task_id, CandidateState.SCREENING_REJECTED.value, column_ids)
        return {"action": "screening_reply", "decision": decision, "score": score}

    def send_assignment(
        self,
        project_id: int,
        task_id: int,
        candidate: CandidateProfile,
        assignment: Assignment,
        column_ids: Dict[str, int],
        request_id: Optional[str] = None,
        message_id: Optional[str] = None,
    ) -> None:
        subject, body = assignment_email(candidate, self.vacancy, task_id, assignment)
        idempotency_key = f"email:assignment:{task_id}:{request_id}:{subject}" if request_id else None
        if self.send_mail(task_id, "assignment", candidate.email, subject, body, idempotency_key):
            metadata = ""
            marker = "## Coding assignment sent"
            if request_id:
                metadata = f"Request: {request_id}\n\n"
                marker = f"## Coding assignment sent\n\nRequest: {request_id}"
            if message_id:
                metadata = f"{metadata}Message: {message_id}\n\n"
            self.add_comment_once(task_id, marker, f"## Coding assignment sent\n\n{metadata}Assignment: {assignment.slug}\n\nSubject: {subject}")
        self.move_task_to_state(project_id, task_id, CandidateState.TEST_SENT.value, column_ids)

    def apply_homework_artifact(self, task_id: int, message_id: str, action: Mapping[str, Any], artifact: Mapping[str, Any], project_id: int, column_ids: Dict[str, int]) -> Dict[str, Any]:
        payload = validate_homework_artifact(artifact)
        if not self.store.mark_message_processed(message_id, "homework_reply", task_id):
            return {"action": "homework_reply", "passed": False, "decision": "duplicate"}
        metrics.inc("aurecly_mail_messages_processed_total", labels={"purpose": "homework_reply"})
        candidate = extract_candidate_profile(self.kanboard.get_task(task_id))
        request_id = str(action.get("request_id") or f"homework_reply:{task_id}:{message_id}")
        metadata = f"Request: {request_id}\n\nMessage: {message_id}\n\n"
        assignment = self.recorded_assignment(task_id)
        if assignment is None:
            raise ArtifactValidationError("homework reply has no recorded assignment")
        test_result = dict(action["test_result"])
        deterministic_passed = bool(test_result.get("passed"))
        passed = deterministic_passed and bool(payload["passed_recommendation"])
        score = int(payload["score"]) if passed else 0
        self.add_comment_once(
            task_id,
            f"## Homework submission received\n\nRequest: {request_id}",
            f"## Homework submission received\n\n{metadata}Source: inbound email",
        )
        metrics.set("aurecly_candidate_homework_score", score, labels={"candidate": candidate.name, "passed": str(passed).lower()})
        self.add_comment_once(
            task_id,
            f"## Homework test result\n\nRequest: {request_id}",
            (
                "## Homework test result\n\n"
                f"{metadata}"
                f"Assignment: {assignment.slug}\n\n"
                f"Go tests passed: {deterministic_passed}\n\n"
                f"Passed: {passed}\n\n"
                f"Score: **{score}/100**\n\n"
                f"Review: {payload['rationale']}\n\n"
                f"Strengths: {', '.join(str(item) for item in payload.get('strengths', [])) or 'none'}\n\n"
                f"Risks: {', '.join(str(item) for item in payload.get('risks', [])) or 'none'}\n\n"
                f"Output:\n\n```text\n{str(test_result.get('output') or '')[-2000:]}\n```"
            ),
        )
        if passed:
            metrics.inc("aurecly_policy_decisions_total", labels={"decision": "final_interview", "stage": "homework"})
            interview = self.schedule_final_interview(task_id, candidate, assignment, score, request_id, message_id)
            if interview.get("scheduling_failed"):
                self.add_comment_once(
                    task_id,
                    f"## Final interview decision\n\nRequest: {request_id}",
                    f"## Final interview decision\n\n{metadata}Homework passed. Final interview scheduling requires manual handling.",
                )
                self.move_task_to_state(project_id, task_id, CandidateState.TEST_SUBMITTED.value, column_ids)
                return {"action": "homework_reply", "passed": passed, "score": score, "interview": interview}
            self.add_comment_once(
                task_id,
                f"## Final interview decision\n\nRequest: {request_id}",
                f"## Final interview decision\n\n{metadata}Homework passed. Final interview calendar event created and candidate notification handled.",
            )
            self.move_task_to_state(project_id, task_id, CandidateState.FINAL_INTERVIEW.value, column_ids)
        else:
            self.move_task_to_state(project_id, task_id, CandidateState.TEST_REJECTED.value, column_ids)
        return {"action": "homework_reply", "passed": passed, "score": score, "interview": interview if passed else {"scheduled": False}}

    def schedule_final_interview(
        self,
        task_id: int,
        candidate: CandidateProfile,
        assignment: Assignment,
        score: int,
        request_id: Optional[str] = None,
        message_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        metadata = ""
        marker = "## Final interview scheduling failed"
        if request_id:
            metadata = f"Request: {request_id}\n\n"
            marker = f"## Final interview scheduling failed\n\nRequest: {request_id}"
        if message_id:
            metadata = f"{metadata}Message: {message_id}\n\n"
        if self.calendar is None:
            error = "calendar client is not configured"
            self.add_comment_once(task_id, marker, f"## Final interview scheduling failed\n\n{metadata}Reason: {error}")
            return {"scheduled": False, "scheduling_failed": True, "error": error}
        try:
            slot = self.calendar.schedule_final_interview(task_id, candidate.name, candidate.email, self.vacancy.title, run_id=request_id)
        except Exception as exc:
            error = str(exc)[:800]
            log_event("final_interview_scheduling_failed", level="error", task_id=task_id, error=error)
            self.add_comment_once(task_id, marker, f"## Final interview scheduling failed\n\n{metadata}Reason: {error}")
            return {"scheduled": False, "scheduling_failed": True, "error": error}
        subject, body = final_interview_email(candidate, self.vacancy, task_id, slot)
        attachment = EmailAttachment(
            filename=f"final-interview-task-{task_id}.ics",
            content_type="text/calendar",
            content=slot.ics_body,
        )
        idempotency_scope = request_id or slot.calendar_uid
        email_sent = self.send_mail(
            task_id,
            "final_interview",
            candidate.email,
            subject,
            body,
            f"email:final_interview:{task_id}:{idempotency_scope}:{subject}",
            attachments=[attachment],
        )
        email_status = "sent" if email_sent else ("suppressed" if self.email_delivery_mode != "mailpit" else "already sent")
        scheduled_marker = "## Final interview scheduled"
        if request_id:
            scheduled_marker = f"## Final interview scheduled\n\nRequest: {request_id}"
        self.add_comment_once(
            task_id,
            scheduled_marker,
            (
                "## Final interview scheduled\n\n"
                f"{metadata}"
                f"Slot: {slot.starts_at} - {slot.ends_at} UTC\n\n"
                f"Calendar UID: {slot.calendar_uid}\n\n"
                f"Assignment: {assignment.slug}\n\n"
                f"Homework score: **{score}/100**\n\n"
                f"Email subject: {subject}\n\n"
                f"Email delivery: {email_status}"
            ),
        )
        log_event("final_interview_scheduled", task_id=task_id, starts_at=slot.starts_at, ends_at=slot.ends_at, calendar_uid=slot.calendar_uid, email_status=email_status)
        return {
            "scheduled": True,
            "starts_at": slot.starts_at,
            "ends_at": slot.ends_at,
            "calendar_uid": slot.calendar_uid,
            "email_sent": email_sent,
        }

    def promote_to_intake(self, query: str) -> Dict[str, Any]:
        ctx = self.project_context()
        normalized = query.strip().lower()
        for candidate in self.summary()["candidates"]:
            if normalized in f"{candidate['task_id']} {candidate['title']}".lower():
                task_id = int(candidate["task_id"])
                if candidate["column"] != CandidateState.CV_RECEIVED.value:
                    return {"promoted": False, "task_id": task_id, "from": candidate["column"], "reason": "candidate is not in CV received"}
                self.move_task_to_state(int(ctx["project_id"]), task_id, CandidateState.BOT_INTAKE.value, ctx["column_ids"])
                return {"promoted": True, "task_id": task_id, "to": CandidateState.BOT_INTAKE.value}
        return {"promoted": False, "reason": "candidate not found", "query": query}

    def tick_once(self) -> Dict[str, Any]:
        started = time.monotonic()
        action = self.next_action()
        metrics.set("aurecly_recruiter_tick_duration_seconds", time.monotonic() - started)
        log_event("recruiter_tick_completed", duration_seconds=round(time.monotonic() - started, 3))
        return action

    @staticmethod
    def _address(value: Any) -> str:
        if isinstance(value, dict):
            return str(value.get("Address") or value.get("address") or "").lower()
        if isinstance(value, list) and value:
            return RecruiterRuntime._address(value[0])
        return str(value or "").lower()


def runtime_from_env() -> RecruiterRuntime:
    return RecruiterRuntime(
        state_dir=os.environ.get("STATE_DIR", "/app/state"),
        kanboard=KanboardClient(os.environ["KANBOARD_URL"], os.environ["KANBOARD_API_TOKEN"]),
        mailpit=MailpitClient(
            os.environ["MAILPIT_API_URL"],
            os.environ.get("MAILPIT_SMTP_HOST", "mailpit"),
            int(os.environ.get("MAILPIT_SMTP_PORT", "1025")),
        ),
        assignments_dir=os.environ.get("ASSIGNMENTS_DIR", "/app/assignments"),
        email_delivery_mode=os.environ.get("EMAIL_DELIVERY_MODE", "mailpit"),
        calendar=RadicaleCalendarClient(
            os.environ["RADICALE_URL"],
            os.environ.get("RADICALE_CALENDAR_OWNER", "team"),
        )
        if os.environ.get("RADICALE_URL")
        else None,
    )
