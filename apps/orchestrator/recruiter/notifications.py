from __future__ import annotations

import hashlib
from typing import Any, Dict, Iterable, List, Optional, Protocol, Set

from .observability import log_event, metrics
from .runtime_store import RuntimeStore, utc_now


class Notifier(Protocol):
    def send(self, text: str) -> None:
        ...


class NotificationHistory:
    def __init__(self, state_dir: str) -> None:
        self.store = RuntimeStore(state_dir)

    def list_ids(self) -> Set[str]:
        with self.store.connect() as conn:
            rows = conn.execute("select event_id from notification_history").fetchall()
        return {str(row["event_id"]) for row in rows}

    def mark_sent(self, event: Dict[str, Any]) -> None:
        with self.store.transaction() as conn:
            conn.execute(
                """
                insert or ignore into notification_history(event_id, event_type, candidate, created_at)
                values (?, ?, ?, ?)
                """,
                (
                    event_id(event),
                    str(event.get("type") or ""),
                    str(event.get("candidate") or ""),
                    utc_now(),
                ),
            )


NOTIFIABLE_EVENT_TYPES = {
    "cv_screen",
    "screening_sent",
    "cv_rejected",
    "screening_rejected",
    "test_sent",
    "test_rejected",
    "final_interview",
}


def event_id(event: Dict[str, Any]) -> str:
    explicit = event.get("event_id")
    if explicit:
        return str(explicit)
    raw = "|".join(
        [
            str(event.get("type") or "event"),
            str(event.get("candidate") or ""),
            str(event.get("email") or ""),
            str(event.get("state") or ""),
            str(event.get("score") or ""),
            str(event.get("decision") or ""),
            str(event.get("task_id") or ""),
        ]
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"{event.get('type') or 'event'}:{digest}"


def with_event_id(event: Dict[str, Any]) -> Dict[str, Any]:
    if event.get("event_id"):
        return event
    return {**event, "event_id": event_id(event)}


def _format_score(event: Dict[str, Any]) -> str:
    score = event.get("score")
    if score is None:
        return ""
    return f", score {score}"


def format_notification(event: Dict[str, Any]) -> str:
    candidate = event.get("candidate") or "Unknown candidate"
    state = event.get("state") or "updated"
    decision = event.get("decision")
    next_action = event.get("next_action")
    task_id = event.get("task_id")

    if event.get("type") == "cv_screen":
        if decision == "reject" or state == "CV rejected":
            headline = f"Aurecly: CV rejected for {candidate}{_format_score(event)}."
        else:
            headline = f"Aurecly: screening sent to {candidate}{_format_score(event)}."
    else:
        headline = f"Aurecly: {candidate} moved to {state}{_format_score(event)}."

    details: List[str] = []
    if decision:
        details.append(f"Decision: {decision}")
    if next_action:
        details.append(f"Next: {next_action}")
    if task_id:
        details.append(f"Kanboard task: #{task_id}")
    if not details:
        return headline
    return headline + "\n" + "\n".join(details)


def notify_new_events(state: Dict[str, Any], notifier: Notifier, history: Optional[NotificationHistory] = None) -> List[str]:
    notified: Set[str] = history.list_ids() if history is not None else set(str(item) for item in state.get("notified_event_ids", []))
    sent: List[str] = []

    for original in state.get("events", []):
        event = with_event_id(dict(original))
        event_type = str(event.get("type") or "")
        current_id = event_id(event)
        if event_type not in NOTIFIABLE_EVENT_TYPES or current_id in notified:
            continue
        try:
            notifier.send(format_notification(event))
        except Exception as exc:
            metrics.inc("aurecly_telegram_notifications_total", labels={"type": event_type, "status": "error"})
            log_event("telegram_notification_error", level="error", event_id=current_id, event_type=event_type, error=str(exc))
            continue
        notified.add(current_id)
        if history is not None:
            history.mark_sent(event)
        sent.append(current_id)
        metrics.inc("aurecly_telegram_notifications_total", labels={"type": event_type, "status": "ok"})
        log_event("telegram_notification_sent", event_id=current_id, event_type=event_type, candidate=event.get("candidate"))

    if history is None:
        state["notified_event_ids"] = sorted(notified)
    return sent


def normalize_events(events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [with_event_id(dict(event)) for event in events]


def initialize_notification_history(state: Dict[str, Any], history: Optional[NotificationHistory] = None) -> None:
    ids = [
        event_id(event)
        for event in normalize_events(state.get("events", []))
        if str(event.get("type") or "") in NOTIFIABLE_EVENT_TYPES
    ]
    if history is not None:
        for event in normalize_events(state.get("events", [])):
            if str(event.get("type") or "") in NOTIFIABLE_EVENT_TYPES:
                history.mark_sent(event)
        return
    if "notified_event_ids" in state:
        return
    state["notified_event_ids"] = ids
