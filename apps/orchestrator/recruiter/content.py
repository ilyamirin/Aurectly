from __future__ import annotations

from typing import Iterable, List

from .heuristics import Assignment, CandidateProfile, ScreeningQuestion, ScreeningResult, VacancyProfile


def cv_screen_comment(candidate: CandidateProfile, result: ScreeningResult) -> str:
    positives = ", ".join(result.positive_signals) or "none"
    missing = ", ".join(result.missing_signals) or "none"
    return (
        f"## Bot CV screen\n\n"
        f"Candidate: {candidate.name} <{candidate.email}>\n\n"
        f"Decision: **{result.decision}**\n\n"
        f"Score: **{result.score}/100**\n\n"
        f"Positive signals: {positives}\n\n"
        f"Missing signals: {missing}\n\n"
        f"Reason: {result.rejection_reason or 'Proceed to screening questions.'}"
    )


def rejection_email(candidate: CandidateProfile, vacancy: VacancyProfile, reason: str) -> tuple[str, str]:
    subject = f"Update on your application for {vacancy.title}"
    body = (
        f"Hi {candidate.name},\n\n"
        f"Thank you for your interest in {vacancy.title}. After reviewing your background, "
        "we do not see a strong enough match for this particular role at the moment.\n\n"
        f"Main reason: {reason}\n\n"
        "We appreciate the time you spent applying and wish you success with your search.\n\n"
        "Best regards,\nAurecly Recruiting"
    )
    return subject, body


def screening_email(candidate: CandidateProfile, vacancy: VacancyProfile, questions: List[ScreeningQuestion]) -> tuple[str, str]:
    lines = [f"Hi {candidate.name},", "", f"Thanks for applying to {vacancy.title}. Please answer these screening questions:", ""]
    for index, item in enumerate(questions, start=1):
        lines.append(f"{index}. {item.question}")
    lines.extend(["", "Reply directly to this email with concise answers.", "", "Best regards,", "Aurecly Recruiting"])
    return f"Screening questions for {vacancy.title}", "\n".join(lines)


def assignment_email(candidate: CandidateProfile, vacancy: VacancyProfile, assignment: Assignment) -> tuple[str, str]:
    return (
        f"Test assignment for {vacancy.title}",
        (
            f"Hi {candidate.name},\n\n"
            f"Your next step is: {assignment.title}.\n\n"
            f"{assignment.summary}\n\n"
            "Please send a repository archive or paste the solution in your reply.\n\n"
            "Best regards,\nAurecly Recruiting"
        ),
    )

