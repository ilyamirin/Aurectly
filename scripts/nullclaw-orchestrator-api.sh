#!/bin/sh
set -eu

method="${1:-GET}"
path="${2:-}"
base_url="${ORCHESTRATOR_API_URL:-http://recruiter-orchestrator:9102}"

case "$method:$path" in
  GET:/summary | \
  GET:/candidates | \
  GET:/candidate\?query=* | \
  GET:/commands | \
  GET:/commands/* | \
  POST:/commands/screening/send\?query=* | \
  POST:/commands/candidate/retry\?query=*)
    ;;
  *)
    echo "forbidden orchestrator endpoint" >&2
    exit 2
    ;;
esac

case "$method" in
  GET)
    exec curl -fsS "$base_url$path"
    ;;
  POST)
    exec curl -fsS -X POST "$base_url$path"
    ;;
  *)
    echo "unsupported method" >&2
    exit 2
    ;;
esac
