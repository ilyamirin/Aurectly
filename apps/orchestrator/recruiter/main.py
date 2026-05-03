from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Dict

from .clients import NullclawClient, TelegramNotifier
from .content import cv_screen_comment, rejection_email, screening_email
from .heuristics import CandidateProfile, VacancyProfile, build_screening_questions, screen_cv
from .notifications import initialize_notification_history, normalize_events, notify_new_events
from .observability import log_event, metrics, setup_tracing, span, start_metrics_server
from .pipeline import CandidateState
from .state import StateStore
from .status_api import start_status_api_server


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
        initialize_notification_history(state)
        state = process_local_state(state)
        notify_new_events(state, TelegramNotifier(os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_OWNER_CHAT_ID", "")))
        store.save(state)
    metrics.set("aurecly_pipeline_last_run_timestamp_seconds", time.time())
    metrics.set("aurecly_pipeline_run_duration_seconds", time.time() - started)
    log_event("pipeline_run_completed", candidates=len(state.get("candidates", [])), duration_seconds=round(time.time() - started, 3))


def main() -> None:
    setup_tracing("recruiter-orchestrator")
    start_metrics_server(int(os.environ.get("ORCHESTRATOR_METRICS_PORT", "9100")))
    start_status_api_server(int(os.environ.get("ORCHESTRATOR_STATUS_PORT", "9102")))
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
