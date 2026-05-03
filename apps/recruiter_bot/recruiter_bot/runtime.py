from __future__ import annotations

import os
import re
import hashlib
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from .clients import KanboardClient, MailpitClient
from .content import assignment_email, cv_screen_comment, email_delivered_comment, rejection_email, screening_email
from .heuristics import Assignment, CandidateProfile, VacancyProfile, build_screening_questions, choose_assignment, screen_cv
from .homework import evaluate_homework_submission
from .observability import log_event, metrics
from .pipeline import CandidateState
from .runtime_store import RuntimeStore


TASK_TOKEN_RE = re.compile(r"\[AUR-TASK-(\d+)\]")


@dataclass(frozen=True)
class ScreeningEvaluation:
    score: int
    decision: str
    rationale: str
    red_flags: List[str]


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


def parse_screening_answers(body: str) -> Dict[str, Any]:
    answers = []
    for line in body.splitlines():
        stripped = line.strip()
        match = re.match(r"^(\d+)[\).]\s*(.+)$", stripped)
        if match:
            answers.append({"question_index": int(match.group(1)), "answer": match.group(2).strip(), "confidence": 0.9})
    if not answers and len(body.strip()) > 80:
        answers.append({"question_index": 0, "answer": body.strip(), "confidence": 0.5})
    lowered = body.lower()
    return {
        "is_candidate_reply": bool(answers),
        "is_auto_reply": "out of office" in lowered or "automatic reply" in lowered,
        "matched_question_count": len(answers),
        "answers": answers,
        "missing_questions": [],
        "ambiguities": [] if answers else ["no numbered answers detected"],
        "red_flags": [],
    }


def evaluate_screening_answers(parsed: Dict[str, Any]) -> ScreeningEvaluation:
    text = " ".join(str(item.get("answer") or "") for item in parsed.get("answers", [])).lower()
    signals = [
        "pprof",
        "allocation",
        "bounded",
        "sequence",
        "snapshot",
        "replay",
        "prometheus",
        "opentelemetry",
        "race",
        "benchmark",
        "idempotent",
        "kafka",
        "redpanda",
    ]
    score = min(100, 35 + len([item for item in signals if item in text]) * 5 + int(parsed.get("matched_question_count") or 0) * 4)
    red_flags = []
    if "i don't know go" in text or "no go experience" in text:
        red_flags.append("candidate says they lack Go experience")
    decision = "advance" if score >= 75 and not red_flags else "manual_review" if score >= 55 else "reject"
    return ScreeningEvaluation(
        score=score,
        decision=decision,
        red_flags=red_flags,
        rationale=f"Matched {parsed.get('matched_question_count', 0)} answers with {score}/100 screening score.",
    )


class RecruiterRuntime:
    def __init__(
        self,
        state_dir: str,
        kanboard: KanboardClient,
        mailpit: MailpitClient,
        assignments_dir: str = "/app/assignments",
        email_delivery_mode: str = "mailpit",
        homework_evaluator: Optional[Callable[[str, str, str], Dict[str, object]]] = None,
    ) -> None:
        self.store = RuntimeStore(state_dir)
        self.kanboard = kanboard
        self.mailpit = mailpit
        self.assignments_dir = assignments_dir
        self.email_delivery_mode = email_delivery_mode
        self.vacancy = VacancyProfile.default_hft_go()
        self.homework_evaluator = homework_evaluator or evaluate_homework_submission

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

    def send_mail(
        self,
        task_id: int,
        email_type: str,
        to_address: str,
        subject: str,
        body: str,
        idempotency_key: Optional[str] = None,
    ) -> bool:
        key = idempotency_key or f"email:{email_type}:{task_id}:{subject}"
        if not self.store.claim_key(key):
            return False
        if self.email_delivery_mode != "mailpit":
            log_event("email_suppressed", task_id=task_id, email_type=email_type, mode=self.email_delivery_mode)
            return False
        self.mailpit.send(to_address, subject, body, headers={"X-Aurecly-Task-ID": str(task_id)})
        metrics.inc("aurecly_mail_sent_total", labels={"type": email_type, "status": "sent"})
        return True

    def sync_metrics(self, tasks: List[Dict[str, Any]], columns_by_id: Dict[int, str]) -> None:
        counts = {item.value: 0 for item in CandidateState}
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
                    decision = "advance" if "Decision: **advance**" in body else "reject"
                    metrics.set("aurecly_candidate_cv_score", score, labels={"candidate": candidate_name, "decision": decision})
                elif body.startswith("## Bot screening evaluation"):
                    decision_match = re.search(r"Decision:\s*([a-z_]+)", body)
                    metrics.set("aurecly_candidate_screening_score", score, labels={"candidate": candidate_name, "decision": decision_match.group(1) if decision_match else "unknown"})
                elif body.startswith("## Homework test result"):
                    passed = "Passed: True" in body
                    metrics.set("aurecly_candidate_homework_score", score, labels={"candidate": candidate_name, "passed": str(passed).lower()})
        processed_counts = self.store.processed_message_counts()
        for purpose in ("outbound", "screening_reply", "homework_reply"):
            metrics.set("aurecly_mail_processed_messages", processed_counts.get(purpose, 0), labels={"purpose": purpose})
        try:
            metrics.set("aurecly_mailpit_messages_total", len(self.mailpit.list_messages()))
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

    def handle_cv_candidate(self, project_id: int, task: Dict[str, Any], column_ids: Dict[str, int]) -> None:
        task_id = int(task["id"])
        full_task = self.kanboard.get_task(task_id)
        versioned_task = {**task, **full_task}
        run_id = task_intake_run_id(versioned_task)
        cv_key = f"cv_screen:{task_id}:{run_id}"
        if self.store.has_key(cv_key):
            return
        candidate = extract_candidate_profile(versioned_task)
        result = screen_cv(candidate, self.vacancy)
        metrics.inc("aurecly_cv_screen_total", labels={"decision": result.decision})
        metrics.set("aurecly_candidate_cv_score", result.score, labels={"candidate": candidate.name, "decision": result.decision})
        if result.decision == "reject":
            subject, body = rejection_email(candidate, self.vacancy, result.rejection_reason)
            comment = cv_screen_comment(candidate, result).replace("## Bot CV screen\n\n", f"## Bot CV screen\n\nRun: {run_id}\n\n", 1)
            self.add_comment_once(task_id, f"## Bot CV screen\n\nRun: {run_id}", comment)
            self.send_mail(task_id, "cv_rejection", candidate.email, subject, body, f"email:cv_rejection:{task_id}:{run_id}:{subject}")
            self.move_task_to_state(project_id, task_id, CandidateState.CV_REJECTED.value, column_ids)
            self.store.claim_key(cv_key)
            return
        questions = build_screening_questions(candidate, self.vacancy)
        question_lines = "\n".join(f"{index}. [{item.source}] {item.question}" for index, item in enumerate(questions, start=1))
        screen_comment = cv_screen_comment(candidate, result).replace("## Bot CV screen\n\n", f"## Bot CV screen\n\nRun: {run_id}\n\n", 1)
        comment = f"{screen_comment}\n\n## Screening questions\n\n{question_lines}"
        self.add_comment_once(task_id, f"## Bot CV screen\n\nRun: {run_id}", comment)
        subject, body = screening_email(candidate, self.vacancy, task_id, questions)
        if self.send_mail(task_id, "screening", candidate.email, subject, body, f"email:screening:{task_id}:{run_id}:{subject}"):
            delivery_comment = email_delivered_comment(subject).replace("## Email delivered\n\n", f"## Email delivered\n\nRun: {run_id}\n\n", 1)
            self.add_comment_once(task_id, f"## Email delivered\n\nRun: {run_id}", delivery_comment)
        self.move_task_to_state(project_id, task_id, CandidateState.SCREENING_SENT.value, column_ids)
        self.store.claim_key(cv_key)

    def process_inbound_messages(self, project_id: int, column_ids: Dict[str, int]) -> None:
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
            state = task_column(task, {int(column["id"]): str(column["title"]) for column in self.kanboard.get_columns(project_id)})
            body = str(message.get("Text") or message.get("text") or message.get("Body") or "")
            if state == CandidateState.SCREENING_SENT.value:
                self.handle_screening_reply(project_id, task_id, task, body, column_ids, message_id)
            elif state == CandidateState.TEST_SENT.value:
                self.handle_homework_reply(project_id, task_id, task, body, column_ids, message_id)

    def handle_screening_reply(self, project_id: int, task_id: int, task: Dict[str, Any], body: str, column_ids: Dict[str, int], message_id: str) -> None:
        if not self.store.mark_message_processed(message_id, "screening_reply", task_id):
            return
        metrics.inc("aurecly_mail_messages_processed_total", labels={"purpose": "screening_reply"})
        candidate = extract_candidate_profile(task)
        parsed = parse_screening_answers(body)
        answer_lines = "\n".join(f"{item['question_index']}. {item['answer']}" for item in parsed["answers"])
        self.add_comment_once(task_id, "## Candidate screening answers", f"## Candidate screening answers\n\n{answer_lines}")
        self.move_task_to_state(project_id, task_id, CandidateState.SCREENING_ANSWERED.value, column_ids)
        evaluation = evaluate_screening_answers(parsed)
        metrics.set("aurecly_candidate_screening_score", evaluation.score, labels={"candidate": candidate.name, "decision": evaluation.decision})
        metrics.inc("aurecly_policy_decisions_total", labels={"decision": evaluation.decision, "stage": "screening"})
        self.add_comment_once(
            task_id,
            "## Bot screening evaluation",
            (
                "## Bot screening evaluation\n\n"
                f"Decision: {evaluation.decision}\n\n"
                f"Score: **{evaluation.score}/100**\n\n"
                f"Rationale: {evaluation.rationale}\n\n"
                f"Red flags: {', '.join(evaluation.red_flags) or 'none'}"
            ),
        )
        if evaluation.decision == "advance":
            assignment = choose_assignment(candidate, self.vacancy)
            self.send_assignment(project_id, task_id, candidate, assignment, column_ids)
        elif evaluation.decision == "reject":
            self.move_task_to_state(project_id, task_id, CandidateState.SCREENING_REJECTED.value, column_ids)

    def send_assignment(self, project_id: int, task_id: int, candidate: CandidateProfile, assignment: Assignment, column_ids: Dict[str, int]) -> None:
        subject, body = assignment_email(candidate, self.vacancy, task_id, assignment)
        if self.send_mail(task_id, "assignment", candidate.email, subject, body):
            self.add_comment_once(task_id, "## Coding assignment sent", f"## Coding assignment sent\n\nAssignment: {assignment.slug}\n\nSubject: {subject}")
        self.move_task_to_state(project_id, task_id, CandidateState.TEST_SENT.value, column_ids)

    def handle_homework_reply(self, project_id: int, task_id: int, task: Dict[str, Any], body: str, column_ids: Dict[str, int], message_id: str) -> None:
        if not self.store.mark_message_processed(message_id, "homework_reply", task_id):
            return
        metrics.inc("aurecly_mail_messages_processed_total", labels={"purpose": "homework_reply"})
        candidate = extract_candidate_profile(task)
        assignment = choose_assignment(candidate, self.vacancy)
        self.add_comment_once(task_id, "## Homework submission received", "## Homework submission received\n\nSource: inbound email")
        result = self.homework_evaluator(body, assignment.slug, self.assignments_dir)
        score = int(result.get("score") or 0)
        metrics.set("aurecly_candidate_homework_score", score, labels={"candidate": candidate.name, "passed": str(bool(result.get("passed"))).lower()})
        self.add_comment_once(
            task_id,
            "## Homework test result",
            f"## Homework test result\n\nPassed: {bool(result.get('passed'))}\n\nScore: **{score}/100**\n\nOutput:\n\n```text\n{str(result.get('output') or '')[-2000:]}\n```",
        )
        if result.get("passed"):
            metrics.inc("aurecly_policy_decisions_total", labels={"decision": "final_interview", "stage": "homework"})
            self.add_comment_once(task_id, "## Final interview decision", "## Final interview decision\n\nHomework passed. Move candidate to final interview.")
            self.move_task_to_state(project_id, task_id, CandidateState.FINAL_INTERVIEW.value, column_ids)
        else:
            self.move_task_to_state(project_id, task_id, CandidateState.TEST_REJECTED.value, column_ids)

    def tick_once(self) -> None:
        started = time.monotonic()
        ctx = self.project_context()
        tasks = self.kanboard.get_tasks(int(ctx["project_id"]))
        self.sync_metrics(tasks, ctx["columns_by_id"])
        for task in tasks:
            state = task_column(task, ctx["columns_by_id"])
            if state == CandidateState.BOT_INTAKE.value:
                self.handle_cv_candidate(int(ctx["project_id"]), task, ctx["column_ids"])
        self.process_inbound_messages(int(ctx["project_id"]), ctx["column_ids"])
        metrics.set("aurecly_recruiter_tick_duration_seconds", time.monotonic() - started)
        log_event("recruiter_tick_completed", duration_seconds=round(time.monotonic() - started, 3))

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
    )
