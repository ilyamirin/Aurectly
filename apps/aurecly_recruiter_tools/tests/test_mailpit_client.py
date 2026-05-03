import unittest
from unittest.mock import patch

from aurecly_recruiter_tools.clients import EmailAttachment, MailpitClient


class FakeSMTP:
    sent_messages = []

    def __init__(self, host, port, timeout=10):
        self.host = host
        self.port = port
        self.timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def send_message(self, message):
        self.sent_messages.append(message)


class MailpitClientAttachmentTest(unittest.TestCase):
    def test_send_adds_text_calendar_attachment(self) -> None:
        FakeSMTP.sent_messages = []
        client = MailpitClient("http://mailpit:8025", "mailpit", 1025)

        with patch("aurecly_recruiter_tools.clients.smtplib.SMTP", FakeSMTP):
            client.send(
                "candidate@example.test",
                "Final interview [AUR-TASK-11]",
                "See attached calendar invite.",
                attachments=[
                    EmailAttachment(
                        filename="final-interview-task-11.ics",
                        content_type="text/calendar",
                        content="BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
                    )
                ],
            )

        self.assertEqual(len(FakeSMTP.sent_messages), 1)
        attachments = list(FakeSMTP.sent_messages[0].iter_attachments())
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0].get_filename(), "final-interview-task-11.ics")
        self.assertEqual(attachments[0].get_content_type(), "text/calendar")
        self.assertIn("BEGIN:VCALENDAR", attachments[0].get_content())


if __name__ == "__main__":
    unittest.main()
