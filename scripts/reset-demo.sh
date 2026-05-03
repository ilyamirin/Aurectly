#!/usr/bin/env sh
set -eu

if [ "${1:-}" != "--yes-reset-demo" ]; then
  echo "This resets demo Kanboard task columns, bot runtime memory, and Mailpit messages." >&2
  echo "Run: scripts/reset-demo.sh --yes-reset-demo" >&2
  exit 2
fi

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

docker compose up -d --build nullclaw kanboard mailpit grafana radicale

echo "Running destructive demo reset..."
docker compose exec -T nullclaw python3 -m aurecly_recruiter_tools.seed --mode reset-demo --clear-mailpit

echo "Verifying all seeded candidates are back at CV received..."
docker compose exec -T kanboard php -r '$db=new PDO("sqlite:/var/www/app/data/db.sqlite"); $count=(int)$db->query("select count(*) from tasks t join columns c on c.id=t.column_id where c.title=\"CV received\"")->fetchColumn(); if ($count < 5) { fwrite(STDERR, "expected seeded candidates in CV received, got $count\n"); exit(1); } echo "cv_received\t$count\n";'

echo "Verifying bot runtime memory is empty..."
docker compose exec -T nullclaw aurecly-recruiter runtime-counts

echo "Verifying Radicale demo calendar..."
docker compose exec -T nullclaw python3 -c 'import os, requests; base=os.environ["RADICALE_URL"].rstrip("/"); auth=(os.environ["RADICALE_USERNAME"], os.environ["RADICALE_PASSWORD"]); names=["team-availability-20260505T100000Z.ics","team-availability-20260506T130000Z.ics"]; [requests.get(f"{base}/{auth[0]}/aurecly-demo/{name}", auth=auth, timeout=5).raise_for_status() for name in names]; print("radicale_events", len(names))'

echo "Verifying Grafana dashboard provisioning is still present..."
test -s configs/grafana/dashboards/aurecly-overview.json
test -s configs/grafana/provisioning/dashboards/dashboards.yml

echo "Demo reset complete."
