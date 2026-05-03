import tempfile
import unittest

from aurecly_recruiter_tools.pipeline import CandidateState
from aurecly_recruiter_tools.runtime import RecruiterRuntime


class FakeKanboardClient:
    def __init__(self) -> None:
        self.comments = []
        self.column = CandidateState.BOT_INTAKE.value
        self.columns = [
            {"id": 1, "title": CandidateState.CV_RECEIVED.value},
            {"id": 2, "title": CandidateState.BOT_INTAKE.value},
        ]
        self.task = {
            "id": 42,
            "title": "Metrics Candidate - Go Backend Developer",
            "description": "# Metrics Candidate\n\nEmail: metrics@example.test",
            "column_id": 2,
        }

    def get_projects(self):
        return [{"id": 7, "name": "Go Backend Developer - High-Frequency Crypto Trading"}]

    def get_columns(self, project_id):
        return self.columns

    def get_tasks(self, project_id):
        return [dict(self.task)]

    def get_comments(self, task_id):
        return list(self.comments)


class FakeMailpitClient:
    def __init__(self) -> None:
        self.messages = [
            {
                "ID": "outbound-1",
                "From": {"Address": "recruiter@aurecly.test"},
                "Subject": "Screening [AUR-TASK-42]",
                "Text": "questions",
            }
        ]

    def list_messages(self):
        return list(self.messages)


class MetricsDaemonRuntimeTest(unittest.TestCase):
    def test_observability_sync_updates_metrics_without_processing_pipeline_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = RecruiterRuntime(tmpdir, FakeKanboardClient(), FakeMailpitClient())

            result = runtime.sync_observability_once()

            self.assertEqual(result["action"], "metrics_sync")
            self.assertEqual(result["task_count"], 1)
            self.assertEqual(runtime.store.processed_message_counts(), {})


if __name__ == "__main__":
    unittest.main()
