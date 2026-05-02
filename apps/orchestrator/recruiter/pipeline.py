from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class CandidateState(str, Enum):
    CV_RECEIVED = "CV received"
    BOT_INTAKE = "Bot intake"
    CV_REJECTED = "CV rejected"
    SCREENING_SENT = "Screening sent"
    SCREENING_ANSWERED = "Screening answered"
    SCREENING_REJECTED = "Screening rejected"
    TEST_SENT = "Test sent"
    TEST_SUBMITTED = "Test submitted"
    TEST_REJECTED = "Test rejected"
    FINAL_INTERVIEW = "Final interview"
    CLOSED = "Closed"


@dataclass(frozen=True)
class PipelineDecision:
    decision: str
    score: int
    comment: str


def next_state_after_cv_screen(current_state: CandidateState, decision: PipelineDecision) -> CandidateState:
    if current_state != CandidateState.CV_RECEIVED:
        return current_state
    if decision.decision == "reject":
        return CandidateState.CV_REJECTED
    return CandidateState.SCREENING_SENT

