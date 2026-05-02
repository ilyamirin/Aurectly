import unittest

from recruiter.heuristics import (
    CandidateProfile,
    VacancyProfile,
    build_screening_questions,
    choose_assignment,
    screen_cv,
)


class HeuristicsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.vacancy = VacancyProfile.default_hft_go()

    def test_screen_cv_accepts_strong_go_hft_candidate(self) -> None:
        candidate = CandidateProfile(
            name="Nikita Sokolov",
            email="nikita@example.test",
            cv_text=(
                "Senior Go engineer. Built low latency crypto exchange feed handlers, "
                "order book reconstruction, websocket market data, Kafka, Redis, "
                "PostgreSQL, pprof, race detector, Prometheus, Linux performance tuning."
            ),
        )

        result = screen_cv(candidate, self.vacancy)

        self.assertEqual(result.decision, "advance")
        self.assertGreaterEqual(result.score, 80)
        self.assertIn("order book", " ".join(result.positive_signals).lower())

    def test_screen_cv_rejects_unrelated_candidate(self) -> None:
        candidate = CandidateProfile(
            name="Roman Generic",
            email="roman@example.test",
            cv_text=(
                "Python Java enterprise consultant. WordPress integrations, Selenium, "
                "manual QA, no production Go, no trading systems, no low latency work."
            ),
        )

        result = screen_cv(candidate, self.vacancy)

        self.assertEqual(result.decision, "reject")
        self.assertLess(result.score, 45)
        self.assertNotIn("go", result.positive_signals)
        self.assertNotIn("trading", result.positive_signals)
        self.assertNotIn("low latency", result.positive_signals)
        self.assertTrue(result.rejection_reason)

    def test_screen_cv_treats_no_experience_list_as_negative(self) -> None:
        candidate = CandidateProfile(
            name="Daria Junior",
            email="daria@example.test",
            cv_text=(
                "Junior Go web developer. Built CRUD REST APIs and simple PostgreSQL. "
                "No low latency, trading, exchange, Kafka, order book or performance profiling experience yet."
            ),
        )

        result = screen_cv(candidate, self.vacancy)

        self.assertEqual(result.decision, "reject")
        self.assertNotIn("low latency", result.positive_signals)
        self.assertNotIn("trading", result.positive_signals)
        self.assertNotIn("exchange", result.positive_signals)
        self.assertNotIn("kafka", result.positive_signals)
        self.assertNotIn("order book", result.positive_signals)

    def test_questions_mix_cv_and_vacancy_topics(self) -> None:
        candidate = CandidateProfile(
            name="Alina Orlova",
            email="alina@example.test",
            cv_text="Go backend, Kafka, Postgres, Redis, payment risk services, pprof.",
        )

        questions = build_screening_questions(candidate, self.vacancy)

        self.assertGreaterEqual(len(questions), 5)
        self.assertLessEqual(len(questions), 7)
        cv_count = sum(1 for item in questions if item.source == "cv")
        vacancy_count = sum(1 for item in questions if item.source == "vacancy")
        self.assertGreaterEqual(cv_count, 2)
        self.assertGreaterEqual(vacancy_count, 2)

    def test_choose_assignment_prefers_orderbook_for_market_data_signal(self) -> None:
        candidate = CandidateProfile(
            name="Nikita Sokolov",
            email="nikita@example.test",
            cv_text="Go market data websocket feeds and order book reconstruction.",
        )

        assignment = choose_assignment(candidate, self.vacancy)

        self.assertEqual(assignment.slug, "orderbook-best-bid-ask")


if __name__ == "__main__":
    unittest.main()
