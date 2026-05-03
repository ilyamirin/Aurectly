import tempfile
import unittest

from recruiter.api_server import handle_get, handle_post
from recruiter.heuristics import VacancyProfile


class FakeKanboardClient:
    def get_projects(self):
        return [{"id": 7, "name": VacancyProfile.default_hft_go().title}]

    def get_columns(self, project_id):
        return [{"id": 1, "title": "Bot intake"}, {"id": 2, "title": "Screening sent"}]

    def get_tasks(self, project_id):
        return [{"id": 11, "title": "Nikita Sokolov - Go Backend Developer", "column_id": 1, "date_modification": "100"}]

    def get_task(self, task_id):
        return {"id": task_id, "description": "# Nikita Sokolov\n\nEmail: nikita@example.test"}

    def get_comments(self, task_id):
        return []


class ApiServerTest(unittest.TestCase):
    def test_get_commands_returns_empty_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            status, payload = handle_get("/commands", {}, lambda: FakeKanboardClient(), tmpdir)

        self.assertEqual(status, 200)
        self.assertEqual(payload, {"commands": []})

    def test_post_screening_send_enqueues_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            status, payload = handle_post("/commands/screening/send", {"query": ["Nikita"]}, lambda: FakeKanboardClient(), tmpdir)
            duplicate_status, duplicate_payload = handle_post("/commands/screening/send", {"query": ["Nikita"]}, lambda: FakeKanboardClient(), tmpdir)

        self.assertEqual(status, 202)
        self.assertEqual(duplicate_status, 202)
        self.assertEqual(payload["id"], duplicate_payload["id"])
        self.assertEqual(payload["status"], "queued")

    def test_reserved_advance_reject_return_501(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            status, payload = handle_post("/commands/candidate/advance", {"query": ["Nikita"]}, lambda: FakeKanboardClient(), tmpdir)

        self.assertEqual(status, 501)
        self.assertIn("reserved", payload["error"])


if __name__ == "__main__":
    unittest.main()
