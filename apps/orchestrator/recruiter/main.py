from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .clients import MailpitClient, NullclawClient, TelegramNotifier
from .content import cv_screen_comment, rejection_email, screening_email
from .heuristics import CandidateProfile, VacancyProfile, build_screening_questions, screen_cv
from .observability import log_event, metrics, setup_tracing, span, start_metrics_server
from .pipeline import CandidateState
from .state import StateStore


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


def process_local_state(state: Dict[str, Any], mail: Optional[MailpitClient] = None) -> Dict[str, Any]:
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
            email_type = "cv_rejection"
        else:
            item["state"] = CandidateState.SCREENING_SENT.value
            with span("pipeline.generate_screening_questions", candidate=candidate.name):
                questions = build_screening_questions(candidate, vacancy)
            subject, body = screening_email(candidate, vacancy, questions)
            item["screening_questions"] = [question.__dict__ for question in questions]
            item["last_email"] = {"subject": subject, "body": body}
            email_type = "screening"
        if mail is not None:
            try:
                with span("pipeline.send_email", candidate=candidate.name, email_type=email_type):
                    mail.send(candidate.email, subject, body)
                item["last_email"]["sent_via_mailpit"] = True
                metrics.inc("aurecly_mail_sent_total", labels={"type": email_type, "status": "ok"})
            except OSError as exc:
                item["last_email"]["sent_via_mailpit"] = False
                item["last_email"]["mailpit_error"] = str(exc)
                metrics.inc("aurecly_mail_sent_total", labels={"type": email_type, "status": "error"})
                metrics.inc("aurecly_orchestrator_errors_total", labels={"stage": "mailpit_send"})
                log_event("mail_send_error", level="error", candidate=candidate.name, email_type=email_type, error=str(exc))
        events.append(
            {
                "type": "cv_screen",
                "candidate": candidate.name,
                "state": item["state"],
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
    state["events"] = events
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
        mail: Optional[MailpitClient] = None
        if os.environ.get("MAILPIT_API_URL") and os.environ.get("MAILPIT_SMTP_HOST"):
            mail = MailpitClient(
                os.environ["MAILPIT_API_URL"],
                os.environ["MAILPIT_SMTP_HOST"],
                int(os.environ.get("MAILPIT_SMTP_PORT", "1025")),
            )
        state = process_local_state(state, mail)
        store.save(state)
        TelegramNotifier(os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_OWNER_CHAT_ID", "")).send(
            f"Aurecly recruiter pipeline processed {len(state.get('candidates', []))} candidates"
        )
    metrics.set("aurecly_pipeline_last_run_timestamp_seconds", time.time())
    metrics.set("aurecly_pipeline_run_duration_seconds", time.time() - started)
    log_event("pipeline_run_completed", candidates=len(state.get("candidates", [])), duration_seconds=round(time.time() - started, 3))


def main() -> None:
    setup_tracing("recruiter-orchestrator")
    start_metrics_server(int(os.environ.get("ORCHESTRATOR_METRICS_PORT", "9100")))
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
