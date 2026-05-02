from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple


LabelSet = Tuple[Tuple[str, str], ...]


def _labels(labels: Optional[Dict[str, Any]]) -> LabelSet:
    if not labels:
        return ()
    return tuple(sorted((str(key), str(value)) for key, value in labels.items()))


def _format_labels(labels: LabelSet) -> str:
    if not labels:
        return ""
    return "{" + ",".join(f'{key}="{value}"' for key, value in labels) + "}"


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: Dict[Tuple[str, LabelSet], float] = {}
        self._gauges: Dict[Tuple[str, LabelSet], float] = {}

    def inc(self, name: str, amount: float = 1, labels: Optional[Dict[str, Any]] = None) -> None:
        key = (name, _labels(labels))
        with self._lock:
            self._counters[key] = self._counters.get(key, 0.0) + amount

    def set(self, name: str, value: float, labels: Optional[Dict[str, Any]] = None) -> None:
        key = (name, _labels(labels))
        with self._lock:
            self._gauges[key] = float(value)

    def render(self) -> str:
        lines = []
        with self._lock:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
        for (name, labels), value in sorted(counters.items()):
            lines.append(f"# TYPE {name} counter")
            lines.append(f"{name}{_format_labels(labels)} {value}")
        for (name, labels), value in sorted(gauges.items()):
            lines.append(f"# TYPE {name} gauge")
            lines.append(f"{name}{_format_labels(labels)} {value}")
        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()


def log_event(event: str, level: str = "info", **fields: Any) -> None:
    print(
        json.dumps(
            {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "level": level, "event": event, **fields},
            sort_keys=True,
        ),
        flush=True,
    )


def start_metrics_server(port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = metrics.render().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log_event("metrics_server_started", port=port)
