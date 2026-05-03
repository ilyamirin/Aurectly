import unittest
from tempfile import TemporaryDirectory

from recruiter.notifications import NotificationHistory, event_id, format_notification, initialize_notification_history, notify_new_events


class FakeNotifier:
    def __init__(self) -> None:
        self.messages = []

    def send(self, text: str) -> None:
        self.messages.append(text)


class NotificationTest(unittest.TestCase):
    def test_no_events_sends_nothing(self) -> None:
        state = {"events": []}
        notifier = FakeNotifier()

        sent = notify_new_events(state, notifier)

        self.assertEqual(sent, [])
        self.assertEqual(notifier.messages, [])
        self.assertEqual(state["notified_event_ids"], [])

    def test_already_notified_event_sends_nothing(self) -> None:
        event = {
            "type": "cv_screen",
            "candidate": "Nikita Sokolov",
            "email": "nikita@example.test",
            "state": "Screening sent",
            "decision": "advance",
            "score": 91,
        }
        state = {"events": [event], "notified_event_ids": [event_id(event)]}
        notifier = FakeNotifier()

        sent = notify_new_events(state, notifier)

        self.assertEqual(sent, [])
        self.assertEqual(notifier.messages, [])

    def test_new_cv_screen_event_sends_one_message_and_persists_id(self) -> None:
        event = {
            "type": "cv_screen",
            "candidate": "Alina Orlova",
            "email": "alina@example.test",
            "state": "Screening sent",
            "decision": "advance",
            "score": 76,
            "next_action": "Wait for screening answers",
        }
        state = {"events": [event]}
        notifier = FakeNotifier()

        sent = notify_new_events(state, notifier)

        self.assertEqual(sent, [event_id(event)])
        self.assertEqual(state["notified_event_ids"], [event_id(event)])
        self.assertEqual(len(notifier.messages), 1)
        self.assertIn("screening sent to Alina Orlova", notifier.messages[0])
        self.assertIn("score 76", notifier.messages[0])

    def test_second_run_does_not_duplicate_message(self) -> None:
        event = {
            "type": "cv_screen",
            "candidate": "Daria Petrova",
            "email": "daria@example.test",
            "state": "CV rejected",
            "decision": "reject",
            "score": 20,
        }
        state = {"events": [event]}
        notifier = FakeNotifier()

        notify_new_events(state, notifier)
        second = notify_new_events(state, notifier)

        self.assertEqual(second, [])
        self.assertEqual(len(notifier.messages), 1)

    def test_non_notifiable_event_is_ignored(self) -> None:
        state = {"events": [{"type": "seed", "message": "Seeded 5 candidates"}]}
        notifier = FakeNotifier()

        sent = notify_new_events(state, notifier)

        self.assertEqual(sent, [])
        self.assertEqual(notifier.messages, [])

    def test_initialize_notification_history_marks_existing_events(self) -> None:
        event = {
            "type": "cv_screen",
            "candidate": "Nikita Sokolov",
            "email": "nikita@example.test",
            "state": "Screening sent",
            "decision": "advance",
            "score": 91,
        }
        state = {"events": [event]}

        initialize_notification_history(state)
        sent = notify_new_events(state, FakeNotifier())

        self.assertEqual(state["notified_event_ids"], [event_id(event)])
        self.assertEqual(sent, [])

    def test_notify_new_events_uses_sqlite_history_when_provided(self) -> None:
        event = {
            "type": "cv_screen",
            "candidate": "Nikita Sokolov",
            "state": "Screening sent",
            "decision": "advance",
        }
        state = {"events": [event]}
        notifier = FakeNotifier()

        with TemporaryDirectory() as tmpdir:
            history = NotificationHistory(tmpdir)
            first_sent = notify_new_events(state, notifier, history)
            second_sent = notify_new_events(state, notifier, history)

        self.assertEqual(first_sent, [event_id(event)])
        self.assertEqual(second_sent, [])
        self.assertEqual(len(notifier.messages), 1)
        self.assertNotIn("notified_event_ids", state)

    def test_format_rejection_notification(self) -> None:
        message = format_notification(
            {
                "type": "cv_screen",
                "candidate": "Roman Kuznetsov",
                "state": "CV rejected",
                "decision": "reject",
                "score": 8,
                "task_id": 42,
            }
        )

        self.assertIn("CV rejected for Roman Kuznetsov", message)
        self.assertIn("Kanboard task: #42", message)


if __name__ == "__main__":
    unittest.main()
