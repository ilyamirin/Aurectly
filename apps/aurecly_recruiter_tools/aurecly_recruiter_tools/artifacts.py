from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping


class ArtifactValidationError(RuntimeError):
    pass


def parse_artifact_json(raw: str) -> Dict[str, Any]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ArtifactValidationError(f"artifact is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ArtifactValidationError("artifact root must be an object")
    return payload


def discover_assignments(assignments_dir: str) -> List[Dict[str, str]]:
    root = Path(assignments_dir)
    assignments: List[Dict[str, str]] = []
    if not root.exists():
        return assignments
    for child in sorted(item for item in root.iterdir() if item.is_dir()):
        readme = child / "README.md"
        if not readme.exists():
            continue
        title = child.name
        summary = ""
        for line in readme.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("# "):
                title = stripped[2:].strip()
                continue
            if not stripped.startswith("```"):
                summary = stripped
                break
        assignments.append({"slug": child.name, "title": title, "summary": summary})
    return assignments


def validate_cv_artifact(payload: Mapping[str, Any]) -> Dict[str, Any]:
    _decision(payload)
    _score(payload)
    _list(payload, "positive_signals")
    _list(payload, "risks")
    _list(payload, "missing_signals")
    _string(payload, "kanboard_comment")
    _string(payload, "email_subject")
    _string(payload, "email_body")
    questions = _list(payload, "questions")
    if not 5 <= len(questions) <= 7:
        raise ArtifactValidationError("questions must contain 5-7 items")
    for item in questions:
        if not isinstance(item, dict):
            raise ArtifactValidationError("each question must be an object")
        if item.get("source") not in {"cv", "vacancy"}:
            raise ArtifactValidationError("question.source must be cv or vacancy")
        _string(item, "question")
    return dict(payload)


def validate_screening_artifact(payload: Mapping[str, Any], assignments: List[Dict[str, str]]) -> Dict[str, Any]:
    parsed = payload.get("parsed")
    evaluation = payload.get("evaluation")
    if not isinstance(parsed, dict) or not isinstance(evaluation, dict):
        raise ArtifactValidationError("screening artifact requires parsed and evaluation objects")
    if not isinstance(parsed.get("is_candidate_reply"), bool):
        raise ArtifactValidationError("parsed.is_candidate_reply must be boolean")
    _list(parsed, "answers")
    _list(parsed, "missing_questions")
    _list(parsed, "ambiguities")
    _list(parsed, "red_flags")
    _decision(evaluation)
    score = _score(evaluation)
    _string(evaluation, "rationale")
    _list(evaluation, "red_flags")
    if evaluation["decision"] == "advance":
        if score < 70:
            raise ArtifactValidationError("advance screening decision requires score >= 70")
        assignment = payload.get("assignment")
        if not isinstance(assignment, dict):
            raise ArtifactValidationError("advance screening artifact requires assignment")
        validate_assignment(assignment, assignments)
    return dict(payload)


def validate_homework_artifact(payload: Mapping[str, Any]) -> Dict[str, Any]:
    _score(payload)
    if not isinstance(payload.get("passed_recommendation"), bool):
        raise ArtifactValidationError("passed_recommendation must be boolean")
    _string(payload, "rationale")
    _list(payload, "strengths")
    _list(payload, "risks")
    return dict(payload)


def validate_assignment(payload: Mapping[str, Any], assignments: List[Dict[str, str]]) -> Dict[str, Any]:
    allowed = {item["slug"] for item in assignments}
    if payload.get("slug") not in allowed:
        raise ArtifactValidationError(f"unknown assignment slug: {payload.get('slug')}")
    _string(payload, "title")
    _string(payload, "summary")
    _string(payload, "rationale")
    return dict(payload)


def _decision(payload: Mapping[str, Any]) -> str:
    value = payload.get("decision")
    if value not in {"advance", "reject", "manual_review"}:
        raise ArtifactValidationError("decision must be advance, reject, or manual_review")
    return str(value)


def _score(payload: Mapping[str, Any]) -> int:
    value = payload.get("score")
    if not isinstance(value, int) or not 0 <= value <= 100:
        raise ArtifactValidationError("score must be an integer from 0 to 100")
    return value


def _string(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ArtifactValidationError(f"{key} must be a non-empty string")
    return value


def _list(payload: Mapping[str, Any], key: str) -> List[Any]:
    value = payload.get(key)
    if not isinstance(value, list):
        raise ArtifactValidationError(f"{key} must be a list")
    return value
