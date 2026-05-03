#!/usr/bin/env sh
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

echo "Starting Aurecly demo stack..."
docker compose up -d --build

echo "Waiting for orchestrator API..."
tries=0
until docker compose exec -T recruiter-orchestrator python -c 'import requests; requests.get("http://127.0.0.1:9102/summary", timeout=3).raise_for_status()' >/dev/null 2>&1; do
  tries=$((tries + 1))
  if [ "$tries" -ge 40 ]; then
    echo "orchestrator API did not become ready" >&2
    exit 1
  fi
  sleep 3
done

echo "Running non-destructive bootstrap seed..."
docker compose exec -T recruiter-orchestrator python -m recruiter.seed --mode bootstrap

echo "Verifying Kanboard demo data..."
docker compose exec -T kanboard php -r '$db=new PDO("sqlite:/var/www/app/data/db.sqlite"); $tasks=(int)$db->query("select count(*) from tasks")->fetchColumn(); if ($tasks < 5) { fwrite(STDERR, "expected at least 5 tasks, got $tasks\n"); exit(1); } echo "tasks\t$tasks\n";'
docker compose exec -T kanboard php -r '$db=new PDO("sqlite:/var/www/app/data/db.sqlite"); $comments=(int)$db->query("select count(*) from comments where comment like \"## Candidate CV%\"")->fetchColumn(); if ($comments !== 0) { fwrite(STDERR, "seed CV comments remain: $comments\n"); exit(1); } echo "seed_comments\t$comments\n";'

echo "Verifying orchestrator status API..."
docker compose exec -T recruiter-orchestrator python -c 'import requests; data=requests.get("http://127.0.0.1:9102/candidates", timeout=5).json(); assert data["source"] == "kanboard"; assert data["total"] >= 5; print("orchestrator_candidates", data["total"])'

echo "Verifying Radicale demo calendar..."
docker compose exec -T recruiter-orchestrator python -c 'import os, requests; base=os.environ["RADICALE_URL"].rstrip("/"); auth=(os.environ["RADICALE_USERNAME"], os.environ["RADICALE_PASSWORD"]); names=["team-availability-20260505T100000Z.ics","team-availability-20260506T130000Z.ics"]; [requests.get(f"{base}/{auth[0]}/aurecly-demo/{name}", auth=auth, timeout=5).raise_for_status() for name in names]; print("radicale_events", len(names))'

echo "Verifying Grafana provisioning..."
test -s configs/grafana/dashboards/aurecly-overview.json
test -s configs/grafana/provisioning/dashboards/dashboards.yml
docker compose exec -T grafana sh -lc 'wget -qO- http://localhost:3000/api/health >/dev/null'

cat <<'EOF'
Aurecly demo is ready.

URLs:
  Kanboard   https://kanboard.aurecly.localhost:8443
  Dashboard  https://dashboard.aurecly.localhost:8443
  Mailpit    https://mail.aurecly.localhost:8443
  Grafana    https://grafana.aurecly.localhost:8443/d/aurecly-overview/aurecly-overview
  Calendar   https://calendar.aurecly.localhost:8443

Dev SSO:
  username: ilya
  password: aurecly-dev
EOF
