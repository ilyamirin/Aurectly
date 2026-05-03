from __future__ import annotations

import argparse
import json
import os

from .runtime import runtime_from_env
from .runtime_store import RuntimeStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Aurecly recruiter runtime inside nullclaw")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tick").add_argument("--once", action="store_true")
    sub.add_parser("summary")
    candidate = sub.add_parser("candidate")
    candidate.add_argument("query")
    sub.add_parser("runtime-counts")
    sub.add_parser("reset-runtime")
    args = parser.parse_args()

    if args.command == "tick":
        runtime_from_env().tick_once()
        print("tick completed")
    elif args.command == "summary":
        print(json.dumps(runtime_from_env().summary(), ensure_ascii=False, sort_keys=True))
    elif args.command == "candidate":
        print(json.dumps(runtime_from_env().candidate_detail(args.query), ensure_ascii=False, sort_keys=True))
    elif args.command == "runtime-counts":
        store = RuntimeStore(os.environ.get("STATE_DIR", "/app/state"))
        print(json.dumps(store.table_counts(), sort_keys=True))
    elif args.command == "reset-runtime":
        RuntimeStore(os.environ.get("STATE_DIR", "/app/state")).clear_demo_runtime()
        print("runtime reset")


if __name__ == "__main__":
    main()
