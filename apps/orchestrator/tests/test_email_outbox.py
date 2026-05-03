import tempfile
import unittest

from recruiter.email_outbox import EmailOutbox, dispatch_email_outbox


class FakeMailpit:
    def __init__(self) -> None:
        self.sent = []

    def send(self, to_address: str, subject: str, body: str) -> None:
        self.sent.append((to_address, subject, body))


class BrokenMailpit:
    def send(self, to_address: str, subject: str, body: str) -> None:
        raise OSError("smtp unavailable")


class FakeKanboard:
    def __init__(self) -> None:
        self.comments = []

    def create_comment(self, task_id: int, content: str) -> int:
        self.comments.append((task_id, content))
        return len(self.comments)


class EmailOutboxTest(unittest.TestCase):
    def test_enqueue_deduplicates_by_idempotency_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            outbox = EmailOutbox(tmpdir)
            first = outbox.enqueue("key-1", "screening", 11, "Nikita", "n@example.test", "Subject", "Body")
            second = outbox.enqueue("key-1", "screening", 11, "Nikita", "n@example.test", "Subject", "Body")

            self.assertEqual(first["id"], second["id"])
            self.assertEqual(len(outbox.list()), 1)

    def test_enqueue_deduplicates_queued_item_by_task_and_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            outbox = EmailOutbox(tmpdir)
            first = outbox.enqueue("old-command-key", "screening", 11, "Nikita", "n@example.test", "Subject", "Body")
            second = outbox.enqueue("new-command-key", "screening", 11, "Nikita", "n@example.test", "Subject", "Body")

            self.assertEqual(first["id"], second["id"])
            self.assertEqual(len(outbox.list()), 1)

    def test_off_mode_does_not_deliver(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            outbox = EmailOutbox(tmpdir)
            outbox.enqueue("key-1", "screening", 11, "Nikita", "n@example.test", "Subject", "Body")
            mailpit = FakeMailpit()

            delivered = dispatch_email_outbox(outbox, "off", mailpit)

            self.assertEqual(delivered, [])
            self.assertEqual(mailpit.sent, [])
            self.assertEqual(outbox.list()[0]["state"], "queued")

    def test_mailpit_mode_delivers_queued_email_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            outbox = EmailOutbox(tmpdir)
            outbox.enqueue("key-1", "screening", 11, "Nikita", "n@example.test", "Subject", "Body")
            mailpit = FakeMailpit()
            kanboard = FakeKanboard()

            dispatch_email_outbox(outbox, "mailpit", mailpit, kanboard)
            dispatch_email_outbox(outbox, "mailpit", mailpit, kanboard)

            self.assertEqual(mailpit.sent, [("n@example.test", "Subject", "Body")])
            self.assertEqual(len(kanboard.comments), 1)
            self.assertIn("## Email delivered", kanboard.comments[0][1])
            self.assertEqual(outbox.list()[0]["state"], "sent")

    def test_mailpit_delivery_failure_marks_item_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            outbox = EmailOutbox(tmpdir)
            outbox.enqueue("key-1", "screening", 11, "Nikita", "n@example.test", "Subject", "Body")

            dispatch_email_outbox(outbox, "mailpit", BrokenMailpit())

            item = outbox.list()[0]
            self.assertEqual(item["state"], "failed")
            self.assertEqual(item["delivery_mode"], "mailpit")
            self.assertIn("smtp unavailable", item["error"])


if __name__ == "__main__":
    unittest.main()
