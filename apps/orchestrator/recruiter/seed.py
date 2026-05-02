from __future__ import annotations

import json
import os
from pathlib import Path

from .clients import KanboardClient, KanboardError
from .heuristics import CandidateProfile, VacancyProfile
from .pipeline import CandidateState
from .state import StateStore

PIPELINE_COLUMNS = [item.value for item in CandidateState]


def load_candidates(path: str = "/app/seed_data/candidates.json") -> list[CandidateProfile]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [CandidateProfile(name=item["name"], email=item["email"], cv_text=item["cv_text"]) for item in data["candidates"]]


def seed_local_state(state_dir: str, candidates: list[CandidateProfile]) -> None:
    store = StateStore(state_dir)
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


def candidate_task_description(candidate: CandidateProfile) -> str:
    return f"# {candidate.name}\n\nEmail: {candidate.email}\n\n{candidate.cv_text}"


def seed_kanboard(client: KanboardClient, candidates: list[CandidateProfile]) -> int:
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
    return project_id


def main() -> None:
    candidates = load_candidates(os.environ.get("CANDIDATES_FILE", "/app/seed_data/candidates.json"))
    seed_local_state(os.environ.get("STATE_DIR", "/app/state"), candidates)
    if os.environ.get("KANBOARD_URL") and os.environ.get("KANBOARD_API_TOKEN"):
        try:
            client = KanboardClient(os.environ["KANBOARD_URL"], os.environ["KANBOARD_API_TOKEN"])
            project_id = seed_kanboard(client, candidates)
            print(f"seeded kanboard project {project_id}")
        except (KanboardError, OSError, ValueError) as exc:
            print(f"kanboard seed skipped: {exc}")
    print(f"seeded local state for {len(candidates)} candidates")


if __name__ == "__main__":
    main()
