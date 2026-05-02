from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict


class StateStore:
    def __init__(self, state_dir: str) -> None:
        self.path = Path(state_dir) / "pipeline_state.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"candidates": [], "events": []}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, state: Dict[str, Any]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)

