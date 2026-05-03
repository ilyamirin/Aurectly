from __future__ import annotations

from typing import Any, Dict, List, Optional

from .clients import KanboardClient, MailpitClient
from .commands import utc_now
from .observability import log_event, metrics, span
from .runtime_store import RuntimeStore


class EmailOutbox:
    def __init__(self, state_dir: str) -> None:
        self.store = RuntimeStore(state_dir)

    def _row_to_item(self, row: Any) -> Dict[str, Any]:
        item = {
            "id": row["id"],
            "idempotency_key": row["idempotency_key"],
            "type": row["type"],
            "task_id": int(row["task_id"]),
            "candidate": row["candidate"],
            "to": row["to_address"],
            "subject": row["subject"],
            "body": row["body"],
            "state": row["state"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        for field in ("delivery_mode", "error", "delivered_at"):
            if row[field] is not None:
                item[field] = row[field]
        return item

    def list(self) -> List[Dict[str, Any]]:
        with self.store.connect() as conn:
            rows = conn.execute("select * from email_outbox order by created_at, id").fetchall()
        return [self._row_to_item(row) for row in rows]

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
        now = utc_now()
        with self.store.transaction() as conn:
            existing = conn.execute(
                "select * from email_outbox where idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return self._row_to_item(existing)
            existing = conn.execute(
                """
                select * from email_outbox
                where task_id = ? and type = ? and state in ('queued', 'sent')
                order by created_at, id limit 1
                """,
                (task_id, email_type),
            ).fetchone()
            if existing is not None:
                return self._row_to_item(existing)
            count = int(conn.execute("select count(*) from email_outbox").fetchone()[0])
            item_id = f"email_{count + 1:06d}"
            conn.execute(
                """
                insert into email_outbox(
                    id, idempotency_key, type, task_id, candidate, to_address,
                    subject, body, state, created_at, updated_at
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)
                """,
                (
                    item_id,
                    idempotency_key,
                    email_type,
                    task_id,
                    candidate,
                    to_address,
                    subject,
                    body,
                    now,
                    now,
                ),
            )
            row = conn.execute("select * from email_outbox where id = ?", (item_id,)).fetchone()
        metrics.inc("aurecly_email_outbox_events_total", labels={"state": "queued"})
        item = self._row_to_item(row)
        log_event("email_outbox_created", email_id=item["id"], email_type=email_type, task_id=task_id, candidate=candidate)
        return item

    def update(self, item_id: str, **fields: Any) -> Dict[str, Any]:
        allowed = {
            "state": "state",
            "delivery_mode": "delivery_mode",
            "error": "error",
            "delivered_at": "delivered_at",
            "subject": "subject",
            "body": "body",
        }
        assignments = []
        values: List[Any] = []
        for key, value in fields.items():
            column = allowed.get(key)
            if column is None:
                continue
            assignments.append(f"{column} = ?")
            values.append(value)
        assignments.append("updated_at = ?")
        values.append(utc_now())
        values.append(item_id)
        with self.store.transaction() as conn:
            existing = conn.execute("select id from email_outbox where id = ?", (item_id,)).fetchone()
            if existing is None:
                raise KeyError(item_id)
            conn.execute(f"update email_outbox set {', '.join(assignments)} where id = ?", values)
            row = conn.execute("select * from email_outbox where id = ?", (item_id,)).fetchone()
        return self._row_to_item(row)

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
