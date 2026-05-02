from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Dict

from .observability import log_event, metrics, start_metrics_server


def evaluate_submission(path: Path) -> Dict[str, object]:
    started = time.monotonic()
    if not (path / "go.mod").exists():
        metrics.inc("aurecly_test_runner_evaluations_total", labels={"status": "missing_go_mod"})
        log_event("test_evaluation_completed", candidate=path.name, passed=False, reason="missing_go_mod")
        return {"passed": False, "score": 0, "output": "go.mod is missing"}
    try:
        result = subprocess.run(
            ["go", "test", "./..."],
            cwd=path,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        output = (result.stdout + result.stderr)[-4000:]
        passed = result.returncode == 0
        duration = time.monotonic() - started
        metrics.inc("aurecly_test_runner_evaluations_total", labels={"status": "passed" if passed else "failed"})
        metrics.set("aurecly_test_runner_duration_seconds", duration, labels={"candidate": path.name})
        log_event("test_evaluation_completed", candidate=path.name, passed=passed, duration_seconds=round(duration, 3))
        return {"passed": passed, "score": 100 if passed else 40, "output": output}
    except subprocess.TimeoutExpired:
        metrics.inc("aurecly_test_runner_evaluations_total", labels={"status": "timeout"})
        metrics.inc("aurecly_test_runner_errors_total", labels={"type": "timeout"})
        log_event("test_evaluation_completed", level="error", candidate=path.name, passed=False, reason="timeout")
        return {"passed": False, "score": 0, "output": "go test timed out after 20 seconds"}


def scan_once(root: Path) -> None:
    metrics.inc("aurecly_test_runner_scans_total")
    root.mkdir(parents=True, exist_ok=True)
    pending = 0
    for candidate_dir in root.iterdir():
        if not candidate_dir.is_dir():
            continue
        result_file = candidate_dir / "result.json"
        if result_file.exists():
            continue
        pending += 1
        result_file.write_text(json.dumps(evaluate_submission(candidate_dir), indent=2, sort_keys=True), encoding="utf-8")
    metrics.set("aurecly_test_runner_pending_submissions", pending)
    log_event("test_runner_scan_completed", pending_submissions=pending)


def main() -> None:
    start_metrics_server(int(os.environ.get("TEST_RUNNER_METRICS_PORT", "9101")))
    root = Path(os.environ.get("SUBMISSIONS_DIR", "/app/submissions"))
    while True:
        scan_once(root)
        time.sleep(10)


if __name__ == "__main__":
    main()
