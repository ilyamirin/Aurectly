import tempfile
import unittest

from recruiter.heuristics import CandidateProfile
from recruiter.seed import radicale_demo_events, seed_kanboard, seed_local_state
from recruiter.state import StateStore


class FakeKanboardClient:
    def __init__(self) -> None:
        self.project_id = 7
        self.columns = {
            "CV received": 1,
            "Bot intake": 2,
            "CV rejected": 3,
            "Screening sent": 4,
            "Screening answered": 5,
            "Screening rejected": 6,
            "Test sent": 7,
            "Test submitted": 8,
            "Test rejected": 9,
            "Final interview": 10,
            "Closed": 11,
        }
        self.tasks = {
            "Nikita Sokolov - Go Backend Developer - High-Frequency Crypto Trading": {
                "id": 11,
                "title": "Nikita Sokolov - Go Backend Developer - High-Frequency Crypto Trading",
                "column_id": 4,
                "owner_id": 1,
                "description": "old",
            }
        }
        self.comments = {
            11: [
                {"id": 1, "comment": "## Candidate CV\nold seed comment"},
                {"id": 2, "comment": "## Bot CV screen\nold process comment"},
                {"id": 3, "comment": "Human note to preserve"},
            ]
        }
        self.moves = []

    def get_user_by_name(self, username):
        return {"id": 1, "username": username}

    def get_or_create_project(self, name, description):
        return self.project_id

    def ensure_project_user(self, project_id, user_id):
        return None

    def update_project_owner(self, project_id, owner_id):
        return True

    def ensure_columns(self, project_id, names):
        return {name: self.columns[name] for name in names}

    def remove_unlisted_empty_columns(self, project_id, allowed_names):
        return None

    def order_columns(self, project_id, names):
        return None

    def get_or_create_task(self, project_id, column_id, title, description, owner_id=0):
        task = self.tasks.get(title)
        if task is None:
            task = {"id": 12, "title": title, "column_id": column_id, "owner_id": owner_id}
            self.tasks[title] = task
        task["description"] = description
        task["owner_id"] = owner_id
        return int(task["id"])

    def get_comments(self, task_id):
        return list(self.comments.get(task_id, []))

    def remove_comment(self, comment_id):
        for task_id, comments in self.comments.items():
            self.comments[task_id] = [comment for comment in comments if int(comment["id"]) != comment_id]
        return True

    def remove_seed_comments(self, task_id, marker="## Candidate CV"):
        for comment in self.get_comments(task_id):
            if str(comment.get("comment") or "").startswith(marker):
                self.remove_comment(int(comment["id"]))

    def move_task(self, project_id, task_id, column_id):
        self.moves.append((project_id, task_id, column_id))
        for task in self.tasks.values():
            if int(task["id"]) == task_id:
                task["column_id"] = column_id
        return True


class SeedTest(unittest.TestCase):
    def test_bootstrap_preserves_existing_local_state(self) -> None:
        candidate = CandidateProfile("Nikita Sokolov", "n@example.test", "CV")
        with tempfile.TemporaryDirectory() as tmpdir:
            StateStore(tmpdir).save({"candidates": [{"name": "Nikita", "state": "Screening sent"}], "events": []})

            changed = seed_local_state(tmpdir, [candidate], mode="bootstrap")

            self.assertFalse(changed)
            self.assertEqual(StateStore(tmpdir).load()["candidates"][0]["state"], "Screening sent")

    def test_reset_demo_rewrites_local_state_to_cv_received(self) -> None:
        candidate = CandidateProfile("Nikita Sokolov", "n@example.test", "CV")
        with tempfile.TemporaryDirectory() as tmpdir:
            StateStore(tmpdir).save({"candidates": [{"name": "Nikita", "state": "Screening sent"}], "events": []})

            changed = seed_local_state(tmpdir, [candidate], mode="reset-demo")

            self.assertTrue(changed)
            self.assertEqual(StateStore(tmpdir).load()["candidates"][0]["state"], "CV received")

    def test_bootstrap_preserves_task_column_and_process_comments(self) -> None:
        client = FakeKanboardClient()
        candidate = CandidateProfile("Nikita Sokolov", "n@example.test", "CV")

        seed_kanboard(client, [candidate], mode="bootstrap")

        task = next(iter(client.tasks.values()))
        self.assertEqual(task["column_id"], 4)
        self.assertEqual(client.moves, [])
        remaining = [comment["comment"] for comment in client.comments[11]]
        self.assertNotIn("## Candidate CV\nold seed comment", remaining)
        self.assertIn("## Bot CV screen\nold process comment", remaining)
        self.assertIn("Human note to preserve", remaining)

    def test_reset_demo_moves_task_and_removes_process_comments(self) -> None:
        client = FakeKanboardClient()
        candidate = CandidateProfile("Nikita Sokolov", "n@example.test", "CV")

        seed_kanboard(client, [candidate], mode="reset-demo")

        task = next(iter(client.tasks.values()))
        self.assertEqual(task["column_id"], 1)
        self.assertEqual(client.moves, [(7, 11, 1)])
        remaining = [comment["comment"] for comment in client.comments[11]]
        self.assertEqual(remaining, ["Human note to preserve"])

    def test_radicale_demo_events_are_single_uid_objects(self) -> None:
        events = radicale_demo_events()

        self.assertEqual(len(events), 2)
        self.assertEqual(len({filename for filename, _event in events}), 2)
        for _filename, event in events:
            self.assertEqual(event.count("BEGIN:VEVENT"), 1)
            self.assertEqual(event.count("UID:"), 1)


if __name__ == "__main__":
    unittest.main()
