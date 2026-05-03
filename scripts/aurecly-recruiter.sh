#!/bin/sh
set -eu

export PYTHONPATH="/app/apps/aurecly_recruiter_tools${PYTHONPATH:+:$PYTHONPATH}"
export KANBOARD_URL="${KANBOARD_URL:-http://kanboard/jsonrpc.php}"
default_kanboard_auth="local-development-token"
export KANBOARD_API_TOKEN="${KANBOARD_API_TOKEN:-$default_kanboard_auth}"
export MAILPIT_API_URL="${MAILPIT_API_URL:-http://mailpit:8025}"
export MAILPIT_SMTP_HOST="${MAILPIT_SMTP_HOST:-mailpit}"
export MAILPIT_SMTP_PORT="${MAILPIT_SMTP_PORT:-1025}"
export RADICALE_URL="${RADICALE_URL:-http://radicale:5232}"
export RADICALE_CALENDAR_OWNER="${RADICALE_CALENDAR_OWNER:-team}"
export STATE_DIR="${STATE_DIR:-/app/state}"
export ASSIGNMENTS_DIR="${ASSIGNMENTS_DIR:-/app/assignments}"
export EMAIL_DELIVERY_MODE="${EMAIL_DELIVERY_MODE:-mailpit}"

exec python3 -m aurecly_recruiter_tools.cli "$@"
