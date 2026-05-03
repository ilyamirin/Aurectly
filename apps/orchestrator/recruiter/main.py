from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Dict

from .api_server import start_api_server
from .clients import MailpitClient, NullclawClient, TelegramNotifier, env_client
from .commands import CommandQueue
from .content import cv_screen_comment, rejection_email, screening_email
from .email_outbox import EmailOutbox, dispatch_email_outbox
from .heuristics import CandidateProfile, VacancyProfile, build_screening_questions, screen_cv
from .notifications import NotificationHistory, initialize_notification_history, normalize_events, notify_new_events
from .observability import log_event, metrics, setup_tracing, span, start_metrics_server
from .pipeline import CandidateState
from .state import StateStore
from .state_sync import sync_candidates_from_kanboard_snapshot
from .status_api import status_snapshot
from .workflows import enqueue_bot_intake_commands, handle_candidate_retry, handle_screening_send


def update_state_metrics(state: Dict[str, Any]) -> None:
    candidates = state.get("candidates", [])
    state_counts: Dict[str, int] = {item.value: 0 for item in CandidateState}
    active = 0
    rejected = 0
    for item in candidates:
        current_state = str(item.get("state") or "")
        state_counts[current_state] = state_counts.get(current_state, 0) + 1
        if "rejected" in current_state.lower():
            rejected += 1
        elif current_state != CandidateState.CLOSED.value:
            active += 1
        screen = item.get("cv_screen") or {}
        if screen.get("score") is not None:
            metrics.set(
                "aurecly_candidate_cv_score",
                float(screen["score"]),
                labels={"candidate": item.get("name", "unknown"), "decision": screen.get("decision", "unknown")},
            )
    metrics.set("aurecly_candidates_total", len(candidates))
    metrics.set("aurecly_candidates_active", active)
    metrics.set("aurecly_candidates_rejected", rejected)
    for state_name, count in state_counts.items():
        metrics.set("aurecly_candidate_state", count, labels={"state": state_name})


def update_kanboard_snapshot_metrics(snapshot: Dict[str, Any]) -> None:
    candidates = snapshot.get("candidates", [])
    metrics.set("aurecly_candidates_total", float(snapshot.get("total") or len(candidates)))
    metrics.set("aurecly_candidates_active", float(snapshot.get("active") or 0))
    metrics.set("aurecly_candidates_rejected", float(snapshot.get("rejected") or 0))
    counts = snapshot.get("counts") or {}
    for state_name in [item.value for item in CandidateState]:
        metrics.set("aurecly_candidate_state", float(counts.get(state_name, 0)), labels={"state": state_name})


def process_local_state(state: Dict[str, Any]) -> Dict[str, Any]:
    vacancy = VacancyProfile.default_hft_go()
    events = list(state.get("events", []))
    updated = False
    for item in state.get("candidates", []):
        if item.get("state") != CandidateState.CV_RECEIVED.value:
            continue
        candidate = CandidateProfile(name=item["name"], email=item["email"], cv_text=item["cv_text"])
        with span("pipeline.cv_screen", candidate=candidate.name):
            result = screen_cv(candidate, vacancy)
        metrics.inc("aurecly_cv_screen_total", labels={"decision": result.decision})
        metrics.set("aurecly_candidate_cv_score", result.score, labels={"candidate": candidate.name, "decision": result.decision})
        item["kanboard_comment"] = cv_screen_comment(candidate, result)
        item["cv_screen"] = {
            "decision": result.decision,
            "score": result.score,
            "positive_signals": result.positive_signals,
            "missing_signals": result.missing_signals,
            "rejection_reason": result.rejection_reason,
        }
        if result.decision == "reject":
            item["state"] = CandidateState.CV_REJECTED.value
            subject, body = rejection_email(candidate, vacancy, result.rejection_reason)
            item["last_email"] = {"subject": subject, "body": body}
        else:
            item["state"] = CandidateState.SCREENING_SENT.value
            with span("pipeline.generate_screening_questions", candidate=candidate.name):
                questions = build_screening_questions(candidate, vacancy)
            subject, body = screening_email(candidate, vacancy, questions)
            item["screening_questions"] = [question.__dict__ for question in questions]
            item["last_email"] = {"subject": subject, "body": body}
        events.append(
            {
                "type": "cv_screen",
                "email": candidate.email,
                "candidate": candidate.name,
                "state": item["state"],
                "decision": result.decision,
                "score": result.score,
                "next_action": "Send polite rejection" if result.decision == "reject" else "Wait for screening answers",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        metrics.inc("aurecly_pipeline_events_total", labels={"type": "cv_screen"})
        log_event(
            "cv_screen",
            candidate=candidate.name,
            decision=result.decision,
            score=result.score,
            state=item["state"],
            positive_signals=result.positive_signals,
            missing_signals=result.missing_signals,
        )
        updated = True
    state["events"] = normalize_events(events)
    state["last_run_at"] = datetime.now(timezone.utc).isoformat()
    with span("pipeline.nullclaw_health"):
        state["nullclaw_healthy"] = NullclawClient(os.environ.get("NULLCLAW_URL", "http://nullclaw:3000")).health()
    update_state_metrics(state)
    return state if updated else state


def _mailpit_client_from_env() -> MailpitClient | None:
    if not (os.environ.get("MAILPIT_API_URL") and os.environ.get("MAILPIT_SMTP_HOST")):
        return None
    return MailpitClient(
        os.environ["MAILPIT_API_URL"],
        os.environ["MAILPIT_SMTP_HOST"],
        int(os.environ.get("MAILPIT_SMTP_PORT", "1025")),
    )


def process_queued_commands(queue: CommandQueue, outbox: EmailOutbox, state: Dict[str, Any]) -> None:
    client = env_client()
    for pending in queue.queued():
        command = queue.claim(str(pending["id"]))
        if command is None:
            continue
        try:
            with span("orchestrator.command", command_id=command["id"], command_type=command["type"]):
                log_event("command_started", command_id=command["id"], command_type=command["type"], task_id=command.get("task_id"))
                if command["type"] == "screening/send":
                    result = handle_screening_send(command, client, outbox, state)
                elif command["type"] == "candidate/retry":
                    result = handle_candidate_retry(command, queue, client, outbox, state)
                else:
                    result = {"skipped": True, "reason": f"unsupported command type: {command['type']}"}
            if result.get("skipped"):
                queue.fail(command["id"], str(result.get("reason") or "command skipped"), status="skipped")
            else:
                queue.complete(command["id"], result)
        except Exception as exc:
            metrics.inc("aurecly_orchestrator_errors_total", labels={"stage": "command"})
            queue.fail(command["id"], str(exc), status="failed")


def run_once() -> None:
    started = time.time()
    metrics.inc("aurecly_pipeline_runs_total")
    with span("pipeline.run_once"):
        store = StateStore(os.environ.get("STATE_DIR", "/app/state"))
        state = store.load()
        if not state.get("candidates"):
            from .seed import load_candidates, seed_local_state

            seed_local_state(os.environ.get("STATE_DIR", "/app/state"), load_candidates(os.environ.get("CANDIDATES_FILE", "/app/seed_data/candidates.json")))
            state = store.load()
        history = NotificationHistory(os.environ.get("STATE_DIR", "/app/state"))
        initialize_notification_history(state, history)
        if os.environ.get("KANBOARD_URL") and os.environ.get("KANBOARD_API_TOKEN"):
            client = env_client()
            try:
                snapshot = status_snapshot(lambda: client, os.environ.get("STATE_DIR", "/app/state"))
                update_kanboard_snapshot_metrics(snapshot)
                state["kanboard_snapshot"] = snapshot
                sync_candidates_from_kanboard_snapshot(state, snapshot)
                queue = CommandQueue(os.environ.get("STATE_DIR", "/app/state"))
                outbox = EmailOutbox(os.environ.get("STATE_DIR", "/app/state"))
                enqueue_bot_intake_commands(queue, client)
                process_queued_commands(queue, outbox, state)
                dispatch_email_outbox(outbox, os.environ.get("EMAIL_DELIVERY_MODE", "off"), _mailpit_client_from_env(), client)
                queue.update_depth_metrics()
                outbox.update_metrics(os.environ.get("EMAIL_DELIVERY_MODE", "off"))
            except Exception as exc:
                metrics.inc("aurecly_orchestrator_errors_total", labels={"stage": "kanboard_workflow"})
                log_event("kanboard_workflow_error", level="error", error=str(exc))
        else:
            state = process_local_state(state)
        state["events"] = normalize_events(state.get("events", []))
        notify_new_events(state, TelegramNotifier(os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_OWNER_CHAT_ID", "")), history)
        store.save(state)
    metrics.set("aurecly_pipeline_last_run_timestamp_seconds", time.time())
    metrics.set("aurecly_pipeline_run_duration_seconds", time.time() - started)
    log_event("pipeline_run_completed", candidates=len(state.get("candidates", [])), duration_seconds=round(time.time() - started, 3))


def main() -> None:
    setup_tracing("recruiter-orchestrator")
    start_metrics_server(int(os.environ.get("ORCHESTRATOR_METRICS_PORT", "9100")))
    start_api_server(int(os.environ.get("ORCHESTRATOR_STATUS_PORT", "9102")))
    interval = int(os.environ.get("ORCHESTRATOR_INTERVAL_SECONDS", "30"))
    while True:
        try:
            run_once()
        except Exception as exc:
            metrics.inc("aurecly_orchestrator_errors_total", labels={"stage": "run_once"})
            log_event("pipeline_run_error", level="error", error=str(exc))
        time.sleep(interval)


if __name__ == "__main__":
    main()
