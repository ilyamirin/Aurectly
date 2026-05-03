from __future__ import annotations

from typing import Any, Dict, List, Optional

from .clients import KanboardClient, MailpitClient
from .commands import utc_now
from .json_store import JsonFileStore
from .observability import log_event, metrics, span


class EmailOutbox:
    def __init__(self, state_dir: str) -> None:
        self.store = JsonFileStore(state_dir, "email_outbox.json", {"items": []})

    def list(self) -> List[Dict[str, Any]]:
        return list(self.store.load().get("items", []))

    def enqueue(
        self,
        idempotency_key: str,
        email_type: str,
        task_id: int,
        candidate: str,
        to_address: str,
        subject: str,
        body: str,
    ) -> Dict[str, Any]:
        current = self.store.load()
        items = list(current.get("items", []))
        for item in items:
            if item.get("idempotency_key") == idempotency_key:
                return dict(item)
            if int(item.get("task_id") or 0) == task_id and item.get("type") == email_type and item.get("state") in {"queued", "sent"}:
                return dict(item)
        now = utc_now()
        item = {
            "id": f"email_{len(items) + 1:06d}",
            "idempotency_key": idempotency_key,
            "type": email_type,
            "task_id": task_id,
            "candidate": candidate,
            "to": to_address,
            "subject": subject,
            "body": body,
            "state": "queued",
            "created_at": now,
            "updated_at": now,
        }
        items.append(item)
        current["items"] = items
        self.store.save(current)
        metrics.inc("aurecly_email_outbox_events_total", labels={"state": "queued"})
        log_event("email_outbox_created", email_id=item["id"], email_type=email_type, task_id=task_id, candidate=candidate)
        return dict(item)

    def update(self, item_id: str, **fields: Any) -> Dict[str, Any]:
        current = self.store.load()
        items = list(current.get("items", []))
        for index, item in enumerate(items):
            if item.get("id") != item_id:
                continue
            updated = {**item, **fields, "updated_at": utc_now()}
            items[index] = updated
            current["items"] = items
            self.store.save(current)
            return dict(updated)
        raise KeyError(item_id)

    def queued(self) -> List[Dict[str, Any]]:
        return [item for item in self.list() if item.get("state") == "queued"]

    def update_metrics(self, mode: str) -> None:
        counts: Dict[str, int] = {}
        for item in self.list():
            state = str(item.get("state") or "queued")
            counts[state] = counts.get(state, 0) + 1
        for state in ("queued", "sent", "failed", "suppressed"):
            metrics.set("aurecly_email_outbox_total", counts.get(state, 0), labels={"state": state, "mode": mode})


def dispatch_email_outbox(
    outbox: EmailOutbox,
    mode: str,
    mailpit: Optional[MailpitClient] = None,
    kanboard: Optional[KanboardClient] = None,
) -> List[Dict[str, Any]]:
    delivered: List[Dict[str, Any]] = []
    normalized_mode = mode.lower()
    if normalized_mode == "off":
        outbox.update_metrics(normalized_mode)
        return delivered
    if normalized_mode != "mailpit":
        outbox.update_metrics(normalized_mode)
        return delivered
    if mailpit is None:
        outbox.update_metrics(normalized_mode)
        return delivered

    for item in outbox.queued():
        try:
            with span("email_outbox.dispatch", email_id=item["id"], email_type=item.get("type", "unknown")):
                mailpit.send(str(item["to"]), str(item["subject"]), str(item["body"]))
            updated = outbox.update(item["id"], state="sent", delivered_at=utc_now(), delivery_mode="mailpit")
            delivered.append(updated)
            if kanboard is not None:
                kanboard.create_comment(
                    int(item["task_id"]),
                    (
                        "## Email delivered\n\n"
                        f"Type: {item.get('type')}\n\n"
                        f"Subject: {item.get('subject')}\n\n"
                        f"Provider: Mailpit\n\n"
                        f"Outbox item: {item.get('id')}"
                    ),
                )
            metrics.inc("aurecly_email_delivery_total", labels={"type": item.get("type", "unknown"), "status": "ok"})
            log_event("email_delivered", email_id=item["id"], email_type=item.get("type"), task_id=item.get("task_id"), mode="mailpit")
        except Exception as exc:
            outbox.update(item["id"], state="failed", delivery_mode="mailpit", error=str(exc))
            metrics.inc("aurecly_email_delivery_total", labels={"type": item.get("type", "unknown"), "status": "error"})
            log_event("email_delivery_failed", level="error", email_id=item["id"], email_type=item.get("type"), error=str(exc))
    outbox.update_metrics(normalized_mode)
    return delivered
