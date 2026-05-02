#!/usr/bin/env sh
set -eu

export PYTHONPATH=apps/orchestrator
export STATE_DIR="${STATE_DIR:-state}"
export CANDIDATES_FILE="${CANDIDATES_FILE:-seed_data/candidates.json}"
export NULLCLAW_URL="${NULLCLAW_URL:-http://127.0.0.1:3000}"

python3 -m unittest discover -s apps/orchestrator/tests -v
python3 -m recruiter.seed
python3 -m recruiter.main_once

