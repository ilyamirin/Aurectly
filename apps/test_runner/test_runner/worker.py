from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Dict


def evaluate_submission(path: Path) -> Dict[str, object]:
    if not (path / "go.mod").exists():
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
        return {"passed": result.returncode == 0, "score": 100 if result.returncode == 0 else 40, "output": output}
    except subprocess.TimeoutExpired:
        return {"passed": False, "score": 0, "output": "go test timed out after 20 seconds"}


def scan_once(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for candidate_dir in root.iterdir():
        if not candidate_dir.is_dir():
            continue
        result_file = candidate_dir / "result.json"
        if result_file.exists():
            continue
        result_file.write_text(json.dumps(evaluate_submission(candidate_dir), indent=2, sort_keys=True), encoding="utf-8")


def main() -> None:
    root = Path(os.environ.get("SUBMISSIONS_DIR", "/app/submissions"))
    while True:
        scan_once(root)
        time.sleep(10)


if __name__ == "__main__":
    main()

