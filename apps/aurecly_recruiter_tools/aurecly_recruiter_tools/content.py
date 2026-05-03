from __future__ import annotations

from typing import List

from .calendar import InterviewSlot
from .models import Assignment, CandidateProfile, ScreeningQuestion, ScreeningResult, VacancyProfile


def cv_screen_comment(candidate: CandidateProfile, result: ScreeningResult) -> str:
    positives = ", ".join(result.positive_signals) or "none"
    missing = ", ".join(result.missing_signals) or "none"
    return (
        "## Bot CV screen\n\n"
        f"Candidate: {candidate.name} <{candidate.email}>\n\n"
        f"Decision: **{result.decision}**\n\n"
        f"Score: **{result.score}/100**\n\n"
        f"Positive signals: {positives}\n\n"
        f"Missing signals: {missing}\n\n"
        f"Reason: {result.rejection_reason or 'Proceed to screening questions.'}"
    )


def screening_email(candidate: CandidateProfile, vacancy: VacancyProfile, task_id: int, questions: List[ScreeningQuestion]) -> tuple[str, str]:
    token = f"[AUR-TASK-{task_id}]"
    lines = [
        f"Hi {candidate.name},",
        "",
        f"Thanks for applying to {vacancy.title}. Please answer these screening questions:",
        "",
    ]
    for index, item in enumerate(questions, start=1):
        lines.append(f"{index}. {item.question}")
    lines.extend(["", f"Please keep {token} in the subject when replying.", "", "Best regards,", "Aurecly Recruiting"])
    return f"Screening questions for {vacancy.title} {token}", "\n".join(lines)


def rejection_email(candidate: CandidateProfile, vacancy: VacancyProfile, reason: str) -> tuple[str, str]:
    return (
        f"Update on your application for {vacancy.title}",
        (
            f"Hi {candidate.name},\n\n"
            f"Thank you for your interest in {vacancy.title}. After reviewing your background, "
            "we do not see a strong enough match for this particular role at the moment.\n\n"
            f"Main reason: {reason}\n\n"
            "Best regards,\nAurecly Recruiting"
        ),
    )


def assignment_email(candidate: CandidateProfile, vacancy: VacancyProfile, task_id: int, assignment: Assignment) -> tuple[str, str]:
    token = f"[AUR-TASK-{task_id}]"
    return (
        f"Test assignment for {vacancy.title} {token}",
        (
            f"Hi {candidate.name},\n\n"
            f"Your next step is: {assignment.title}.\n\n"
            f"{assignment.summary}\n\n"
            "Reply with your Go solution as fenced files named go.mod, main.go, and any extra .go files.\n"
            f"Please keep {token} in the subject when replying.\n\n"
            "Best regards,\nAurecly Recruiting"
        ),
    )


def final_interview_email(candidate: CandidateProfile, vacancy: VacancyProfile, task_id: int, slot: InterviewSlot) -> tuple[str, str]:
    token = f"[AUR-TASK-{task_id}]"
    return (
        f"Final interview for {vacancy.title} {token}",
        (
            f"Hi {candidate.name},\n\n"
            "Good news: your screening and test assignment results are strong, and we would like to invite you to the final interview.\n\n"
            f"Interview slot: {slot.starts_at} - {slot.ends_at} UTC.\n\n"
            f"The interview is for {vacancy.title}. The team calendar event has been created on our side.\n\n"
            f"Please keep {token} in the subject if you reply with any questions.\n\n"
            "Best regards,\nAurecly Recruiting"
        ),
    )


def email_delivered_comment(subject: str, provider: str = "Mailpit") -> str:
    return f"## Email delivered\n\nSubject: {subject}\n\nProvider: {provider}"
