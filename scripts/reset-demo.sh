#!/usr/bin/env sh
set -eu

if [ "${1:-}" != "--yes-reset-demo" ]; then
  echo "This resets demo Kanboard task columns, process comments, SQLite runtime queue/outbox, notification history, and Mailpit messages." >&2
  echo "Run: scripts/reset-demo.sh --yes-reset-demo" >&2
  exit 2
fi

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

docker compose up -d --build recruiter-orchestrator kanboard mailpit grafana radicale

echo "Running destructive demo reset..."
docker compose exec -T recruiter-orchestrator python -m recruiter.seed --mode reset-demo --clear-mailpit

echo "Verifying all seeded candidates are back at CV received..."
docker compose exec -T recruiter-orchestrator python -c 'import requests; data=requests.get("http://127.0.0.1:9102/candidates", timeout=5).json(); counts=data["counts"]; assert counts.get("CV received") == 5, counts; assert data["total"] == 5, data; print("counts", counts)'

echo "Verifying SQLite runtime queue/outbox are empty..."
docker compose exec -T recruiter-orchestrator python -c 'from recruiter.runtime_store import RuntimeStore; counts=RuntimeStore("/app/state").table_counts(); assert counts["commands"] == 0, counts; assert counts["email_outbox"] == 0, counts; assert counts["notification_history"] == 0, counts; print("runtime_counts", counts)'

echo "Verifying Radicale demo calendar..."
docker compose exec -T recruiter-orchestrator python -c 'import os, requests; base=os.environ["RADICALE_URL"].rstrip("/"); auth=(os.environ["RADICALE_USERNAME"], os.environ["RADICALE_PASSWORD"]); names=["team-availability-20260505T100000Z.ics","team-availability-20260506T130000Z.ics"]; [requests.get(f"{base}/{auth[0]}/aurecly-demo/{name}", auth=auth, timeout=5).raise_for_status() for name in names]; print("radicale_events", len(names))'

echo "Verifying Grafana dashboard provisioning is still present..."
test -s configs/grafana/dashboards/aurecly-overview.json
test -s configs/grafana/provisioning/dashboards/dashboards.yml

echo "Demo reset complete."
