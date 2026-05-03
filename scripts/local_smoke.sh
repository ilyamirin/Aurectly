#!/usr/bin/env sh
set -eu

export PYTHONPATH=apps/orchestrator
export STATE_DIR="${STATE_DIR:-state}"
export CANDIDATES_FILE="${CANDIDATES_FILE:-seed_data/candidates.json}"
export NULLCLAW_URL="${NULLCLAW_URL:-http://127.0.0.1:3000}"

python3 -m unittest discover -s apps/orchestrator/tests -v
python3 -m recruiter.seed --mode bootstrap
python3 -m recruiter.main_once
python3 - <<'PY'
from recruiter.runtime_store import RuntimeStore

counts = RuntimeStore("state").table_counts()
assert "commands" in counts
assert "email_outbox" in counts
print("sqlite_runtime_counts", counts)
PY
