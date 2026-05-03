#!/usr/bin/env sh
set -eu

export PYTHONPATH=apps/recruiter_bot
export STATE_DIR="${STATE_DIR:-state}"
export CANDIDATES_FILE="${CANDIDATES_FILE:-seed_data/candidates.json}"

python3 -m unittest discover -s apps/recruiter_bot/tests -v
python3 -m recruiter_bot.seed --mode bootstrap
python3 - <<'PY'
from recruiter_bot.runtime_store import RuntimeStore

counts = RuntimeStore("state").table_counts()
assert "processed_messages" in counts
print("bot_runtime_counts", counts)
PY
