from __future__ import annotations

import os
import time

from .observability import log_event, setup_tracing, start_metrics_server
from .observability import metrics
from .runtime import runtime_from_env


def main() -> None:
    setup_tracing("nullclaw-recruiter")
    start_metrics_server(int(os.environ.get("AURECLY_RECRUITER_METRICS_PORT", "9100")))
    interval = int(os.environ.get("AURECLY_RECRUITER_INTERVAL_SECONDS", "30"))
    while True:
        try:
            runtime_from_env().tick_once()
        except Exception as exc:
            metrics.inc("aurecly_recruiter_errors_total", labels={"stage": "tick"})
            log_event("recruiter_tick_failed", level="error", error=str(exc))
        time.sleep(interval)


if __name__ == "__main__":
    main()
