import unittest

from recruiter.state_sync import sync_candidates_from_kanboard_snapshot


class StateSyncTest(unittest.TestCase):
    def test_kanboard_cv_received_clears_stale_runtime_fields(self) -> None:
        state = {
            "candidates": [
                {
                    "name": "Alina Orlova",
                    "state": "Screening sent",
                    "cv_screen": {"score": 80},
                    "screening_questions": [{"question": "stale"}],
                    "last_email": {"subject": "stale"},
                    "kanboard_comment": "stale",
                }
            ],
            "events": [{"type": "cv_screen", "candidate": "Alina Orlova", "state": "Screening sent"}],
        }
        snapshot = {
            "columns": ["CV received", "Screening sent"],
            "project": {"title": "Go Backend Developer - High-Frequency Crypto Trading"},
            "candidates": [
                {
                    "task_id": 2,
                    "title": "Alina Orlova - Go Backend Developer - High-Frequency Crypto Trading",
                    "column": "CV received",
                }
            ],
        }

        sync_candidates_from_kanboard_snapshot(state, snapshot)

        self.assertEqual(state["candidates"][0]["state"], "CV received")
        self.assertNotIn("cv_screen", state["candidates"][0])
        self.assertNotIn("screening_questions", state["candidates"][0])
        self.assertNotIn("last_email", state["candidates"][0])
        self.assertEqual(state["events"], [])

    def test_kanboard_rejected_state_preserves_runtime_fields(self) -> None:
        state = {
            "candidates": [
                {
                    "name": "Roman Kuznetsov",
                    "state": "CV received",
                    "cv_screen": {"score": 20, "decision": "reject"},
                }
            ],
            "events": [{"type": "cv_screen", "candidate": "Roman Kuznetsov", "state": "CV rejected"}],
        }
        snapshot = {
            "candidates": [
                {
                    "task_id": 5,
                    "title": "Roman Kuznetsov - Go Backend Developer - High-Frequency Crypto Trading",
                    "column": "CV rejected",
                }
            ],
        }

        sync_candidates_from_kanboard_snapshot(state, snapshot)

        self.assertEqual(state["candidates"][0]["state"], "CV rejected")
        self.assertEqual(state["candidates"][0]["cv_screen"]["decision"], "reject")
        self.assertEqual(len(state["events"]), 1)


if __name__ == "__main__":
    unittest.main()
