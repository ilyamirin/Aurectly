import tempfile
import unittest

from recruiter.commands import CommandQueue
from recruiter.email_outbox import EmailOutbox
from recruiter.pipeline import CandidateState
from recruiter.workflows import enqueue_retry_command, enqueue_screening_command, handle_candidate_retry, handle_screening_send


class FakeKanboardClient:
    def __init__(self, column: str = "Bot intake") -> None:
        self.comments = []
        self.moves = []
        self.column = column
        self.columns = [
            {"id": 1, "title": "CV received"},
            {"id": 2, "title": "Bot intake"},
            {"id": 3, "title": "CV rejected"},
            {"id": 4, "title": "Screening sent"},
        ]
        self.task = {
            "id": 11,
            "title": "Nikita Sokolov - Go Backend Developer - High-Frequency Crypto Trading",
            "column_id": self._column_id(column),
            "date_modification": "100",
        }

    def _column_id(self, title):
        for column in self.columns:
            if column["title"] == title:
                return column["id"]
        return 1

    def get_projects(self):
        return [{"id": 7, "name": "Go Backend Developer - High-Frequency Crypto Trading"}]

    def get_columns(self, project_id):
        return self.columns

    def get_tasks(self, project_id):
        self.task["column_id"] = self._column_id(self.column)
        return [dict(self.task)]

    def get_task(self, task_id):
        return {
            **self.task,
            "description": (
                "# Nikita Sokolov\n\n"
                "Email: nikita@example.test\n\n"
                "Senior Go backend engineer with low latency crypto exchange feed handlers, "
                "order book reconstruction, websocket market data, Kafka, Redis, "
                "PostgreSQL, pprof, race detector, Prometheus, Linux performance tuning."
            ),
        }

    def create_comment(self, task_id, content):
        self.comments.append((task_id, content))
        return len(self.comments)

    def get_comments(self, task_id):
        return [{"id": index, "comment": content} for index, (_, content) in enumerate(self.comments, start=1)]

    def move_task(self, project_id, task_id, column_id):
        self.moves.append((project_id, task_id, column_id))
        for column in self.columns:
            if column["id"] == column_id:
                self.column = column["title"]
        return True


class WorkflowTest(unittest.TestCase):
    def test_screening_send_moves_task_comments_and_creates_outbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeKanboardClient()
            queue = CommandQueue(tmpdir)
            outbox = EmailOutbox(tmpdir)
            command = enqueue_screening_command(queue, client, "Nikita", "test")

            result = handle_screening_send(command, client, outbox, {"events": []})

            self.assertEqual(result["next_state"], CandidateState.SCREENING_SENT.value)
            self.assertEqual(len(client.comments), 1)
            self.assertIn("## Screening questions", client.comments[0][1])
            self.assertEqual(client.moves, [(7, 11, 4)])
            self.assertEqual(outbox.list()[0]["type"], "screening")

    def test_screening_send_skips_ineligible_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeKanboardClient(column="Screening sent")
            queue = CommandQueue(tmpdir)
            outbox = EmailOutbox(tmpdir)
            command = queue.enqueue("screening/send", 11, "Screening sent", "abc", {"query": "Nikita"}, "test")

            result = handle_screening_send(command, client, outbox, {"events": []})

            self.assertTrue(result["skipped"])
            self.assertEqual(client.comments, [])
            self.assertEqual(outbox.list(), [])

    def test_retry_reuses_failed_screening_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeKanboardClient()
            queue = CommandQueue(tmpdir)
            outbox = EmailOutbox(tmpdir)
            failed = enqueue_screening_command(queue, client, "Nikita", "test")
            queue.fail(failed["id"], "temporary", status="failed")
            retry = enqueue_retry_command(queue, client, "Nikita", "test")

            result = handle_candidate_retry(retry, queue, client, outbox, {"events": []})

            self.assertEqual(result["next_state"], CandidateState.SCREENING_SENT.value)
            self.assertEqual(len(client.comments), 1)

    def test_retry_does_not_duplicate_existing_comment_or_outbox_item(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeKanboardClient()
            queue = CommandQueue(tmpdir)
            outbox = EmailOutbox(tmpdir)
            failed = enqueue_screening_command(queue, client, "Nikita", "test")
            first = handle_screening_send(failed, client, outbox, {"events": []})
            client.column = "Bot intake"
            queue.fail(failed["id"], "move failed after side effects", status="failed")
            retry = enqueue_retry_command(queue, client, "Nikita", "test")

            second = handle_candidate_retry(retry, queue, client, outbox, {"events": []})

            self.assertEqual(first["email_id"], second["email_id"])
            self.assertEqual(first["comment_id"], second["comment_id"])
            self.assertEqual(len(client.comments), 1)
            self.assertEqual(len(outbox.list()), 1)


if __name__ == "__main__":
    unittest.main()
