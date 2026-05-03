from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import requests

from .clients import KanboardClient, KanboardError
from .heuristics import CandidateProfile, VacancyProfile
from .pipeline import CandidateState
from .runtime_store import RuntimeStore
from .state import StateStore

PIPELINE_COLUMNS = [item.value for item in CandidateState]
PROCESS_COMMENT_MARKERS = (
    "## Bot CV screen",
    "## Screening questions",
    "## Email delivered",
    "## Screening answer",
    "## Screening score",
    "## Test assignment",
    "## Test result",
    "## Interview scheduled",
)


def load_candidates(path: str = "/app/seed_data/candidates.json") -> list[CandidateProfile]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [CandidateProfile(name=item["name"], email=item["email"], cv_text=item["cv_text"]) for item in data["candidates"]]


def seed_local_state(state_dir: str, candidates: list[CandidateProfile], mode: str = "bootstrap") -> bool:
    store = StateStore(state_dir)
    if mode == "bootstrap" and store.load().get("candidates"):
        return False
    vacancy = VacancyProfile.default_hft_go()
    store.save(
        {
            "vacancy": {"title": vacancy.title, "stack": vacancy.stack},
            "columns": PIPELINE_COLUMNS,
            "candidates": [
                {"name": c.name, "email": c.email, "cv_text": c.cv_text, "state": CandidateState.CV_RECEIVED.value}
                for c in candidates
            ],
            "events": [{"type": "seed", "message": f"Seeded {len(candidates)} candidates"}],
        }
    )
    return True


def candidate_task_description(candidate: CandidateProfile) -> str:
    return f"# {candidate.name}\n\nEmail: {candidate.email}\n\n{candidate.cv_text}"


def remove_process_comments(client: KanboardClient, task_id: int) -> int:
    removed = 0
    for comment in client.get_comments(task_id):
        body = str(comment.get("comment") or "")
        if body.startswith(PROCESS_COMMENT_MARKERS):
            if client.remove_comment(int(comment["id"])):
                removed += 1
    return removed


def seed_kanboard(client: KanboardClient, candidates: list[CandidateProfile], mode: str = "bootstrap") -> int:
    vacancy = VacancyProfile.default_hft_go()
    owner_username = os.environ.get("KANBOARD_OWNER_USERNAME", "ilya")
    owner = client.get_user_by_name(owner_username)
    owner_id = int(owner["id"]) if owner else 0
    project_id = client.get_or_create_project(vacancy.title, vacancy.stack)
    if owner_id:
        client.ensure_project_user(project_id, owner_id)
        client.update_project_owner(project_id, owner_id)
    columns = client.ensure_columns(project_id, PIPELINE_COLUMNS)
    client.remove_unlisted_empty_columns(project_id, PIPELINE_COLUMNS)
    client.order_columns(project_id, PIPELINE_COLUMNS)
    for candidate in candidates:
        title = f"{candidate.name} - {vacancy.title}"
        description = candidate_task_description(candidate)
        task_id = client.get_or_create_task(
            project_id,
            columns[CandidateState.CV_RECEIVED.value],
            title,
            description,
            owner_id,
        )
        client.remove_seed_comments(task_id)
        if mode == "reset-demo":
            client.move_task(project_id, task_id, columns[CandidateState.CV_RECEIVED.value])
            remove_process_comments(client, task_id)
    return project_id


def radicale_demo_events() -> list[tuple[str, str]]:
    events = [
        (
            "team-availability-20260505T100000Z.ics",
            "aurecly-demo-team-availability-20260505T100000Z",
            "20260505T100000Z",
            "20260505T130000Z",
        ),
        (
            "team-availability-20260506T130000Z.ics",
            "aurecly-demo-team-availability-20260506T130000Z",
            "20260506T130000Z",
            "20260506T160000Z",
        ),
    ]
    result = []
    for filename, uid, starts_at, ends_at in events:
        event = "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//Aurecly//Recruiter Demo//EN",
                "BEGIN:VEVENT",
                f"UID:{uid}",
                "DTSTAMP:20260503T000000Z",
                f"DTSTART:{starts_at}",
                f"DTEND:{ends_at}",
                "SUMMARY:Aurecly final interview availability",
                "DESCRIPTION:Seeded demo slot for final team interviews",
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        )
        result.append((filename, event))
    return result


def seed_radicale_calendar(base_url: str, username: str, password: str) -> None:
    collection = f"{base_url.rstrip('/')}/{username}/aurecly-demo/"
    response = requests.request(
        "MKCALENDAR",
        collection,
        auth=(username, password),
        data=(
            '<?xml version="1.0" encoding="utf-8" ?>'
            '<C:mkcalendar xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
            "<D:set><D:prop><D:displayname>Aurecly demo team availability</D:displayname>"
            '<C:supported-calendar-component-set><C:comp name="VEVENT"/></C:supported-calendar-component-set>'
            "</D:prop></D:set></C:mkcalendar>"
        ),
        headers={"Content-Type": "application/xml; charset=utf-8"},
        timeout=10,
    )
    if response.status_code not in {201, 204, 207, 405, 409}:
        raise RuntimeError(f"Radicale MKCALENDAR failed: HTTP {response.status_code} {response.text[:200]}")
    for filename, event in radicale_demo_events():
        put = requests.put(
            f"{collection}{filename}",
            auth=(username, password),
            data=event.encode("utf-8"),
            headers={"Content-Type": "text/calendar; charset=utf-8"},
            timeout=10,
        )
        if put.status_code not in {200, 201, 204}:
            raise RuntimeError(f"Radicale calendar PUT failed for {filename}: HTTP {put.status_code} {put.text[:200]}")


def clear_mailpit(api_url: str) -> None:
    response = requests.delete(f"{api_url.rstrip('/')}/api/v1/messages", timeout=10)
    if response.status_code not in {200, 204}:
        raise RuntimeError(f"Mailpit cleanup failed: HTTP {response.status_code} {response.text[:200]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Aurecly recruiter demo data")
    parser.add_argument("--mode", choices=("bootstrap", "reset-demo"), default="bootstrap")
    parser.add_argument("--clear-mailpit", action="store_true", help="delete captured Mailpit messages during reset-demo")
    args = parser.parse_args()

    candidates = load_candidates(os.environ.get("CANDIDATES_FILE", "/app/seed_data/candidates.json"))
    state_dir = os.environ.get("STATE_DIR", "/app/state")
    if args.mode == "reset-demo":
        RuntimeStore(state_dir).clear_demo_runtime()
    local_seeded = seed_local_state(state_dir, candidates, args.mode)
    if os.environ.get("KANBOARD_URL") and os.environ.get("KANBOARD_API_TOKEN"):
        try:
            client = KanboardClient(os.environ["KANBOARD_URL"], os.environ["KANBOARD_API_TOKEN"])
            project_id = seed_kanboard(client, candidates, args.mode)
            print(f"{args.mode} kanboard project {project_id}")
        except (KanboardError, OSError, ValueError) as exc:
            print(f"kanboard seed skipped: {exc}")
    if os.environ.get("RADICALE_URL"):
        try:
            seed_radicale_calendar(
                os.environ["RADICALE_URL"],
                os.environ.get("RADICALE_USERNAME", "team"),
                os.environ.get("RADICALE_PASSWORD", "local-calendar-password"),
            )
            print("seeded radicale team availability")
        except Exception as exc:
            print(f"radicale seed skipped: {exc}")
    if args.mode == "reset-demo" and args.clear_mailpit and os.environ.get("MAILPIT_API_URL"):
        try:
            clear_mailpit(os.environ["MAILPIT_API_URL"])
            print("cleared mailpit messages")
        except Exception as exc:
            print(f"mailpit cleanup skipped: {exc}")
    print(f"{args.mode} local state for {len(candidates)} candidates: {'created' if local_seeded else 'preserved'}")


if __name__ == "__main__":
    main()
