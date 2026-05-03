#!/usr/bin/env sh
set -eu

export PYTHONPATH=apps/aurecly_recruiter_tools
export STATE_DIR="${STATE_DIR:-state}"
export CANDIDATES_FILE="${CANDIDATES_FILE:-seed_data/candidates.json}"

python3 -m unittest discover -s apps/aurecly_recruiter_tools/tests -v
python3 -m aurecly_recruiter_tools.seed --mode bootstrap
python3 - <<'PY'
from aurecly_recruiter_tools.runtime_store import RuntimeStore

counts = RuntimeStore("state").table_counts()
assert "processed_messages" in counts
print("bot_runtime_counts", counts)
PY
