import tempfile
import unittest

from recruiter.heuristics import VacancyProfile
from recruiter.status_api import candidate_detail, enrich_snapshot_from_runtime_state, local_state_snapshot, status_snapshot
from recruiter.state import StateStore


class FakeKanboardClient:
    def __init__(self) -> None:
        self.project_title = VacancyProfile.default_hft_go().title

    def get_projects(self):
        return [{"id": 7, "name": self.project_title}]

    def get_columns(self, project_id):
        return [
            {"id": 1, "title": "CV received"},
            {"id": 2, "title": "Screening sent"},
            {"id": 3, "title": "CV rejected"},
        ]

    def get_tasks(self, project_id):
        return [
            {"id": 11, "title": "Nikita Sokolov - Go Backend Developer", "column_id": 2, "owner_username": "ilya", "date_modification": "100"},
            {"id": 12, "title": "Roman Kuznetsov - Go Backend Developer", "column_id": 3, "owner_username": "ilya", "date_modification": "101"},
        ]

    def get_task(self, task_id):
        return {"id": task_id, "description": "# Nikita Sokolov\n\nSenior Go backend engineer"}

    def get_comments(self, task_id):
        return [{"id": 21, "username": "bot", "date_creation": "102", "comment": "Screening sent"}]


class BrokenKanboardClient:
    def get_projects(self):
        raise RuntimeError("kanboard unavailable")


class StatusApiTest(unittest.TestCase):
    def test_status_snapshot_reads_kanboard_counts(self) -> None:
        snapshot = status_snapshot(lambda: FakeKanboardClient())

        self.assertEqual(snapshot["source"], "kanboard")
        self.assertEqual(snapshot["total"], 2)
        self.assertEqual(snapshot["active"], 1)
        self.assertEqual(snapshot["rejected"], 1)
        self.assertEqual(snapshot["counts"]["Screening sent"], 1)
        self.assertEqual(snapshot["candidates"][0]["task_id"], 11)

    def test_kanboard_snapshot_is_enriched_with_runtime_candidate_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            StateStore(tmpdir).save(
                {
                    "candidates": [
                        {
                            "name": "Nikita Sokolov",
                            "state": "CV received",
                            "email": "nikita@example.test",
                            "cv_screen": {"score": 95, "decision": "advance"},
                            "last_email": {"subject": "Screening"},
                        }
                    ],
                    "events": [{"type": "cv_screen", "candidate": "Nikita Sokolov"}],
                    "last_run_at": "2026-05-03T00:00:00+00:00",
                }
            )
            snapshot = {
                "source": "kanboard",
                "candidates": [
                    {
                        "task_id": 11,
                        "title": "Nikita Sokolov - Go Backend Developer - High-Frequency Crypto Trading",
                        "column": "Screening sent",
                    }
                ],
            }

            enriched = enrich_snapshot_from_runtime_state(snapshot, tmpdir)

            self.assertEqual(enriched["candidates"][0]["state"], "Screening sent")
            self.assertEqual(enriched["candidates"][0]["email"], "nikita@example.test")
            self.assertEqual(enriched["candidates"][0]["cv_screen"]["score"], 95)
            self.assertEqual(enriched["events"][0]["candidate"], "Nikita Sokolov")

    def test_candidate_detail_includes_task_comments(self) -> None:
        detail = candidate_detail("Nikita", lambda: FakeKanboardClient())

        self.assertEqual(detail["task_id"], 11)
        self.assertIn("Senior Go backend engineer", detail["description_excerpt"])
        self.assertEqual(detail["recent_comments"][0]["comment"], "Screening sent")

    def test_status_snapshot_falls_back_to_local_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            StateStore(tmpdir).save(
                {
                    "vacancy": {"title": VacancyProfile.default_hft_go().title},
                    "columns": ["CV received", "Screening sent", "CV rejected"],
                    "candidates": [
                        {"name": "Alina Orlova", "email": "alina@example.test", "state": "Screening sent"},
                        {"name": "Roman Kuznetsov", "email": "roman@example.test", "state": "CV rejected"},
                    ],
                }
            )

            snapshot = status_snapshot(lambda: BrokenKanboardClient(), tmpdir)

        self.assertEqual(snapshot["source"], "local_state")
        self.assertTrue(snapshot["degraded"])
        self.assertEqual(snapshot["total"], 2)
        self.assertEqual(snapshot["counts"]["CV rejected"], 1)

    def test_local_state_snapshot_handles_empty_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            snapshot = local_state_snapshot(tmpdir)

        self.assertEqual(snapshot["source"], "local_state")
        self.assertEqual(snapshot["total"], 0)


if __name__ == "__main__":
    unittest.main()
