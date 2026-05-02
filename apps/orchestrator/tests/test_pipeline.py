import unittest

from recruiter.heuristics import CandidateProfile, VacancyProfile
from recruiter.pipeline import CandidateState, PipelineDecision, next_state_after_cv_screen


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


if __name__ == "__main__":
    unittest.main()

