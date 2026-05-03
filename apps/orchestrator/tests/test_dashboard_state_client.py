import unittest

from apps.dashboard.state_client import adapt_status_payload


class DashboardStateClientTest(unittest.TestCase):
    def test_adapt_status_payload_returns_state_like_shape(self) -> None:
        payload = {
            "source": "kanboard",
            "project": {"title": "Go Backend Developer - High-Frequency Crypto Trading"},
            "columns": ["Bot intake", "Screening sent"],
            "candidates": [
                {
                    "task_id": 11,
                    "title": "Nikita Sokolov - Go Backend Developer",
                    "column": "Screening sent",
                    "assignee": "ilya",
                    "last_modified": "2026-05-03T00:00:00Z",
                    "cv_screen": {"score": 95, "decision": "advance"},
                    "last_email": {"subject": "Screening"},
                }
            ],
        }

        state = adapt_status_payload(payload)

        self.assertEqual(state["source"], "kanboard")
        self.assertEqual(state["vacancy"]["title"], "Go Backend Developer - High-Frequency Crypto Trading")
        self.assertEqual(state["columns"], ["Bot intake", "Screening sent"])
        self.assertEqual(state["candidates"][0]["name"], "Nikita Sokolov")
        self.assertEqual(state["candidates"][0]["state"], "Screening sent")
        self.assertEqual(state["candidates"][0]["task_id"], 11)
        self.assertEqual(state["candidates"][0]["cv_screen"]["score"], 95)
        self.assertEqual(state["candidates"][0]["last_email"]["subject"], "Screening")


if __name__ == "__main__":
    unittest.main()
