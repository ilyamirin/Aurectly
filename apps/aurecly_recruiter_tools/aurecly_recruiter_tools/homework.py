from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict

from .observability import log_event, metrics


FENCE_PATTERN = re.compile(r"```(?P<name>[A-Za-z0-9_.\-/]+)\r?\n(?P<body>.*?)```", re.DOTALL)


def extract_fenced_files(body: str) -> Dict[str, str]:
    files: Dict[str, str] = {}
    for match in FENCE_PATTERN.finditer(body):
        name = match.group("name").strip()
        if name == "go":
            name = "main.go"
        if name.startswith("/") or ".." in Path(name).parts:
            continue
        if name == "go.mod" or name.endswith(".go"):
            files[name] = match.group("body").strip() + "\n"
    return files


def evaluate_homework_submission(body: str, assignment_slug: str, assignments_dir: str) -> Dict[str, object]:
    files = extract_fenced_files(body)
    if "go.mod" not in files:
        return {"passed": False, "score": 0, "output": "go.mod fenced file is missing"}
    if not any(name.endswith(".go") for name in files):
        return {"passed": False, "score": 0, "output": "Go source fenced file is missing"}

    assignment_dir = Path(assignments_dir) / assignment_slug
    if not assignment_dir.exists():
        return {"passed": False, "score": 0, "output": f"unknown assignment: {assignment_slug}"}

    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir)
        for name, content in files.items():
            target = workspace / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        for test_file in assignment_dir.glob("*_test.go"):
            shutil.copy(test_file, workspace / test_file.name)
        testdata = assignment_dir / "testdata"
        if testdata.exists():
            shutil.copytree(testdata, workspace / "testdata")
        try:
            result = subprocess.run(
                ["go", "test", "./..."],
                cwd=workspace,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
        except FileNotFoundError:
            return {"passed": False, "score": 0, "output": "go executable is not available"}
        except subprocess.TimeoutExpired:
            metrics.inc("aurecly_homework_evaluations_total", labels={"status": "timeout"})
            return {"passed": False, "score": 0, "output": "go test timed out after 30 seconds"}
        output = (result.stdout + result.stderr)[-4000:]
        passed = result.returncode == 0
        score = 100 if passed else 40
        metrics.inc("aurecly_homework_evaluations_total", labels={"status": "passed" if passed else "failed"})
        log_event("homework_evaluated", assignment=assignment_slug, passed=passed, score=score)
        return {"passed": passed, "score": score, "output": output}
