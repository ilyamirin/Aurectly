from __future__ import annotations

import html
import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Protocol

import requests


AVAILABILITY_SUMMARY = "Aurecly final interview availability"
FINAL_INTERVIEW_PREFIX = "Final interview:"


class CalendarError(RuntimeError):
    pass


@dataclass(frozen=True)
class CalendarEvent:
    name: str
    uid: str
    summary: str
    starts_at: datetime
    ends_at: datetime
    ics_body: str


@dataclass(frozen=True)
class InterviewSlot:
    scheduled: bool
    starts_at: str
    ends_at: str
    calendar_uid: str
    ics_body: str


class CalendarTransport(Protocol):
    def list_event_names(self) -> List[str]:
        ...

    def get_event(self, name: str) -> str:
        ...

    def put_event(self, name: str, body: str) -> None:
        ...


class RequestsCalendarTransport:
    def __init__(self, collection_url: str, username: Optional[str] = None, password: Optional[str] = None) -> None:
        self.collection_url = collection_url.rstrip("/") + "/"
        self.auth = (username, password) if username and password else None

    def list_event_names(self) -> List[str]:
        response = requests.request(
            "PROPFIND",
            self.collection_url,
            auth=self.auth,
            headers={"Depth": "1"},
            data=(
                '<?xml version="1.0" encoding="utf-8" ?>'
                '<D:propfind xmlns:D="DAV:"><D:prop><D:getetag /></D:prop></D:propfind>'
            ),
            timeout=10,
        )
        response.raise_for_status()
        names: List[str] = []
        root = ET.fromstring(response.text)
        for href in root.findall(".//{DAV:}href"):
            value = href.text or ""
            name = value.rstrip("/").split("/")[-1]
            if name.endswith(".ics"):
                names.append(name)
        return sorted(set(names))

    def get_event(self, name: str) -> str:
        response = requests.get(f"{self.collection_url}{name}", auth=self.auth, timeout=10)
        response.raise_for_status()
        return response.text

    def put_event(self, name: str, body: str) -> None:
        response = requests.put(
            f"{self.collection_url}{name}",
            auth=self.auth,
            data=body.encode("utf-8"),
            headers={"Content-Type": "text/calendar; charset=utf-8"},
            timeout=10,
        )
        if response.status_code not in {200, 201, 204}:
            raise CalendarError(f"calendar PUT failed for {name}: HTTP {response.status_code} {response.text[:200]}")


class RadicaleCalendarClient:
    def __init__(
        self,
        base_url: str,
        calendar_owner: str = "team",
        password: Optional[str] = None,
        calendar_name: str = "aurecly-demo",
        transport: Optional[CalendarTransport] = None,
        transport_factory=RequestsCalendarTransport,
    ) -> None:
        collection_url = f"{base_url.rstrip('/')}/{calendar_owner}/{calendar_name}/"
        self.transport = transport or transport_factory(collection_url, None, password)

    def schedule_final_interview(self, task_id: int, candidate_name: str, candidate_email: str, vacancy_title: str, run_id: Optional[str] = None) -> InterviewSlot:
        uid = final_interview_uid(task_id, run_id)
        filename = f"{uid}.ics" if run_id else f"final-interview-task-{task_id}.ics"
        events = self.list_events()
        existing = next((event for event in events if event.uid == uid), None)
        if existing:
            return slot_from_event(existing)

        availability = sorted((event for event in events if event.summary == AVAILABILITY_SUMMARY), key=lambda event: event.starts_at)
        busy = sorted((event for event in events if event.summary.startswith(FINAL_INTERVIEW_PREFIX)), key=lambda event: event.starts_at)
        for window in availability:
            starts_at = first_free_segment(window.starts_at, window.ends_at, busy, timedelta(minutes=60))
            if starts_at is None:
                continue
            ends_at = starts_at + timedelta(minutes=60)
            body = final_interview_event(uid, starts_at, ends_at, candidate_name, candidate_email, vacancy_title, task_id)
            self.transport.put_event(filename, body)
            return InterviewSlot(scheduled=True, starts_at=iso_z(starts_at), ends_at=iso_z(ends_at), calendar_uid=uid, ics_body=body)
        raise CalendarError("no final interview availability slot found")

    def list_events(self) -> List[CalendarEvent]:
        events: List[CalendarEvent] = []
        for name in self.transport.list_event_names():
            try:
                event = parse_first_event(name, self.transport.get_event(name))
            except (KeyError, ValueError):
                continue
            if event:
                events.append(event)
        return events


def first_free_segment(window_start: datetime, window_end: datetime, busy: List[CalendarEvent], duration: timedelta) -> Optional[datetime]:
    cursor = window_start
    for event in busy:
        if event.ends_at <= cursor or event.starts_at >= window_end:
            continue
        if cursor + duration <= event.starts_at:
            return cursor
        if event.ends_at > cursor:
            cursor = event.ends_at
    return cursor if cursor + duration <= window_end else None


def parse_first_event(name: str, body: str) -> Optional[CalendarEvent]:
    block_match = re.search(r"BEGIN:VEVENT\s*(.*?)\s*END:VEVENT", unfold_ics(body), flags=re.DOTALL)
    if not block_match:
        return None
    fields = {}
    for raw_line in block_match.group(1).splitlines():
        if ":" not in raw_line:
            continue
        key, value = raw_line.split(":", 1)
        fields[key.split(";", 1)[0].upper()] = value.strip()
    return CalendarEvent(
        name=name,
        uid=fields["UID"],
        summary=fields["SUMMARY"],
        starts_at=parse_utc(fields["DTSTART"]),
        ends_at=parse_utc(fields["DTEND"]),
        ics_body=body,
    )


def final_interview_event(uid: str, starts_at: datetime, ends_at: datetime, candidate_name: str, candidate_email: str, vacancy_title: str, task_id: int) -> str:
    safe_candidate = escape_ics_text(candidate_name)
    safe_vacancy = escape_ics_text(vacancy_title)
    description = escape_ics_text(f"Final interview for {candidate_name} on {vacancy_title}. Kanboard task #{task_id}.")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Aurecly//Recruiter Demo//EN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{format_ics(datetime.now(timezone.utc))}",
        f"DTSTART:{format_ics(starts_at)}",
        f"DTEND:{format_ics(ends_at)}",
        f"SUMMARY:Final interview: {safe_candidate}",
        f"DESCRIPTION:{description}",
        f"ATTENDEE;CN={safe_candidate}:mailto:{candidate_email}",
        f"CATEGORIES:Aurecly,{safe_vacancy}",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ]
    return "\r\n".join(lines)


def final_interview_uid(task_id: int, run_id: Optional[str] = None) -> str:
    if not run_id:
        return f"aurecly-final-interview-task-{task_id}"
    run_hash = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:12]
    return f"aurecly-final-interview-task-{task_id}-run-{run_hash}"


def slot_from_event(event: CalendarEvent) -> InterviewSlot:
    return InterviewSlot(scheduled=True, starts_at=iso_z(event.starts_at), ends_at=iso_z(event.ends_at), calendar_uid=event.uid, ics_body=event.ics_body)


def unfold_ics(body: str) -> str:
    return re.sub(r"\r?\n[ \t]", "", body.replace("\r\n", "\n"))


def parse_utc(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def format_ics(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def escape_ics_text(value: str) -> str:
    return html.escape(value, quote=False).replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
