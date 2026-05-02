from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .clients import MailpitClient, NullclawClient, TelegramNotifier
from .content import cv_screen_comment, rejection_email, screening_email
from .heuristics import CandidateProfile, VacancyProfile, build_screening_questions, screen_cv
from .pipeline import CandidateState
from .state import StateStore


def process_local_state(state: Dict[str, Any], mail: Optional[MailpitClient] = None) -> Dict[str, Any]:
    vacancy = VacancyProfile.default_hft_go()
    events = list(state.get("events", []))
    updated = False
    for item in state.get("candidates", []):
        if item.get("state") != CandidateState.CV_RECEIVED.value:
            continue
        candidate = CandidateProfile(name=item["name"], email=item["email"], cv_text=item["cv_text"])
        result = screen_cv(candidate, vacancy)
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
            questions = build_screening_questions(candidate, vacancy)
            subject, body = screening_email(candidate, vacancy, questions)
            item["screening_questions"] = [question.__dict__ for question in questions]
            item["last_email"] = {"subject": subject, "body": body}
        if mail is not None:
            try:
                mail.send(candidate.email, subject, body)
                item["last_email"]["sent_via_mailpit"] = True
            except OSError as exc:
                item["last_email"]["sent_via_mailpit"] = False
                item["last_email"]["mailpit_error"] = str(exc)
        events.append(
            {
                "type": "cv_screen",
                "candidate": candidate.name,
                "state": item["state"],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        updated = True
    state["events"] = events
    state["last_run_at"] = datetime.now(timezone.utc).isoformat()
    state["nullclaw_healthy"] = NullclawClient(os.environ.get("NULLCLAW_URL", "http://nullclaw:3000")).health()
    return state if updated else state


def run_once() -> None:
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


def main() -> None:
    interval = int(os.environ.get("ORCHESTRATOR_INTERVAL_SECONDS", "30"))
    while True:
        run_once()
        time.sleep(interval)


if __name__ == "__main__":
    main()
