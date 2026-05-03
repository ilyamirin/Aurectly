from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict


class JsonFileStore:
    def __init__(self, state_dir: str, filename: str, default: Dict[str, Any]) -> None:
        self.path = Path(state_dir) / filename
        self.default = default
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> Dict[str, Any]:
        with self._lock:
            if not self.path.exists():
                return json.loads(json.dumps(self.default))
            return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, data: Dict[str, Any]) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(self.path)
