import tempfile
import unittest

from recruiter.commands import CommandQueue, content_hash


class CommandQueueTest(unittest.TestCase):
    def test_enqueue_is_idempotent_for_same_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CommandQueue(tmpdir)
            first = queue.enqueue("screening/send", 11, "Screening sent", content_hash("Nikita"), {"query": "Nikita"})
            second = queue.enqueue("screening/send", 11, "Screening sent", content_hash("Nikita"), {"query": "Nikita"})

            self.assertEqual(first["id"], second["id"])
            self.assertEqual(len(queue.list()), 1)

    def test_claim_complete_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CommandQueue(tmpdir)
            command = queue.enqueue("screening/send", 11, "Screening sent", "abc", {})

            running = queue.claim(command["id"])
            self.assertEqual(running["status"], "running")
            completed = queue.complete(command["id"], {"ok": True})

            reloaded = CommandQueue(tmpdir).get(command["id"])
            self.assertEqual(completed["status"], "succeeded")
            self.assertEqual(reloaded["result"], {"ok": True})

    def test_latest_for_task_filters_statuses(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CommandQueue(tmpdir)
            first = queue.enqueue("screening/send", 11, "Screening sent", "a", {})
            second = queue.enqueue("candidate/retry", 11, "retry", "b", {})
            queue.fail(first["id"], "bad input", status="skipped")

            latest = queue.latest_for_task(11, {"skipped", "failed"})

            self.assertEqual(latest["id"], first["id"])
            self.assertNotEqual(latest["id"], second["id"])


if __name__ == "__main__":
    unittest.main()
