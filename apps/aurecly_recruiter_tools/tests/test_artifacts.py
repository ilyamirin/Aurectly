import tempfile
import unittest
from pathlib import Path

from aurecly_recruiter_tools.artifacts import (
    ArtifactValidationError,
    discover_assignments,
    parse_artifact_json,
    validate_homework_artifact,
    validate_screening_artifact,
)


class ArtifactContractTest(unittest.TestCase):
    def test_parse_artifact_rejects_non_json(self) -> None:
        with self.assertRaises(ArtifactValidationError):
            parse_artifact_json("Decision: advance")

    def test_screening_artifact_rejects_unknown_assignment_slug(self) -> None:
        payload = {
            "parsed": {"is_candidate_reply": True, "answers": [], "missing_questions": [], "ambiguities": [], "red_flags": []},
            "evaluation": {"decision": "advance", "score": 90, "rationale": "good", "red_flags": []},
            "assignment": {"slug": "unknown", "title": "Unknown", "summary": "x", "rationale": "x"},
        }

        with self.assertRaises(ArtifactValidationError):
            validate_screening_artifact(payload, [{"slug": "orderbook-best-bid-ask", "title": "Order Book", "summary": "x"}])

    def test_screening_artifact_rejects_advance_with_ten_point_score(self) -> None:
        payload = {
            "parsed": {"is_candidate_reply": True, "answers": [], "missing_questions": [], "ambiguities": [], "red_flags": []},
            "evaluation": {"decision": "advance", "score": 8, "rationale": "8 out of 10 but wrong scale", "red_flags": []},
            "assignment": {"slug": "orderbook-best-bid-ask", "title": "Order Book", "summary": "x", "rationale": "x"},
        }

        with self.assertRaises(ArtifactValidationError):
            validate_screening_artifact(payload, [{"slug": "orderbook-best-bid-ask", "title": "Order Book", "summary": "x"}])

    def test_homework_artifact_requires_boolean_pass_recommendation(self) -> None:
        with self.assertRaises(ArtifactValidationError):
            validate_homework_artifact({"score": 90, "passed_recommendation": "yes", "rationale": "good", "strengths": [], "risks": []})

    def test_discovers_assignment_metadata_from_readmes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            assignment_dir = Path(tmpdir) / "sample-assignment"
            assignment_dir.mkdir()
            assignment_dir.joinpath("README.md").write_text("# Sample Assignment\n\nImplement a small thing.\n", encoding="utf-8")

            assignments = discover_assignments(tmpdir)

        self.assertEqual(assignments, [{"slug": "sample-assignment", "title": "Sample Assignment", "summary": "Implement a small thing."}])


if __name__ == "__main__":
    unittest.main()
