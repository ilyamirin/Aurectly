import unittest
from tempfile import TemporaryDirectory
from unittest import mock

from recruiter.heuristics import CandidateProfile, VacancyProfile
from recruiter.main import run_once
from recruiter.pipeline import CandidateState, PipelineDecision, next_state_after_cv_screen
from recruiter.seed import seed_local_state


class PipelineTest(unittest.TestCase):
    def test_cv_rejection_moves_to_cv_rejected(self) -> None:
        decision = PipelineDecision(decision="reject", score=30, comment="No Go experience")

        next_state = next_state_after_cv_screen(CandidateState.CV_RECEIVED, decision)

        self.assertEqual(next_state, CandidateState.CV_REJECTED)

    def test_cv_advance_moves_to_screening_sent(self) -> None:
        decision = PipelineDecision(decision="advance", score=82, comment="Strong Go fit")

        next_state = next_state_after_cv_screen(CandidateState.CV_RECEIVED, decision)

        self.assertEqual(next_state, CandidateState.SCREENING_SENT)

    def test_non_cv_state_is_idempotent(self) -> None:
        decision = PipelineDecision(decision="advance", score=90, comment="Already processed")

        next_state = next_state_after_cv_screen(CandidateState.SCREENING_SENT, decision)

        self.assertEqual(next_state, CandidateState.SCREENING_SENT)

    def test_run_once_does_not_send_mailpit_or_aggregate_telegram_messages(self) -> None:
        candidate = CandidateProfile(
            name="Nikita Sokolov",
            email="nikita@example.test",
            cv_text=(
                "Senior Go engineer. Built low latency crypto exchange feed handlers, "
                "order book reconstruction, websocket market data, Kafka, Redis, "
                "PostgreSQL, pprof, race detector, Prometheus, Linux performance tuning."
            ),
        )

        with TemporaryDirectory() as state_dir:
            seed_local_state(state_dir, [candidate])
            with mock.patch.dict(
                "os.environ",
                {
                    "STATE_DIR": state_dir,
                    "MAILPIT_API_URL": "http://mailpit:8025",
                    "MAILPIT_SMTP_HOST": "mailpit",
                    "MAILPIT_SMTP_PORT": "1025",
                    "NULLCLAW_URL": "http://nullclaw:3000",
                    "TELEGRAM_BOT_TOKEN": "test-token",
                    "TELEGRAM_OWNER_CHAT_ID": "123",
                },
                clear=False,
            ):
                with mock.patch("recruiter.clients.smtplib.SMTP") as smtp:
                    with mock.patch("recruiter.main.NullclawClient.health", return_value=True):
                        with mock.patch("recruiter.main.TelegramNotifier.send") as telegram_send:
                            run_once()

        smtp.assert_not_called()
        sent_messages = [call.args[0] for call in telegram_send.call_args_list]
        self.assertFalse(any("pipeline processed" in message for message in sent_messages))


if __name__ == "__main__":
    unittest.main()
