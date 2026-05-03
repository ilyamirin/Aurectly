# Aurecly Recruiter Bot MVP

Aurecly is a local Docker Compose prototype for automating recruiter workflows.
Kanboard is the durable source of truth: vacancies are Kanboard projects, candidates are Kanboard tasks, and bot decisions are written back as task comments. Email delivery is designed to go through an explicit outbox/dispatcher flow; Mailpit is included as the local development SMTP sandbox for inspecting captured test messages. Browser access is protected by Authelia SSO through Traefik, and the operator dashboard is built with Streamlit.

The current demo vacancy is `Go Backend Developer - High-Frequency Crypto Trading`.
Seed data includes five fictional candidates with LinkedIn-style CVs, different fit levels, and explicit keywords for screening-question generation.

## Architecture

Main services:

- `traefik`: local HTTPS reverse proxy for all browser-facing services.
- `authelia`: SSO gate in front of Kanboard, Mailpit, Grafana, dashboard, and calendar.
- `kanboard`: task tracker and long-term bot memory.
- `mailpit`: local SMTP capture server and web UI for inspecting test emails in development.
- `recruiter-orchestrator`: Python worker for deterministic polling, seeding, candidate decisions, and pipeline state.
- `streamlit-dashboard`: read-only recruiter cockpit for candidate/pipeline status.
- `nullclaw`: bot brain container; project code adds skills only, not bot source changes.
- `radicale`: local CalDAV calendar for interview scheduling.
- `test-runner-go`: isolated Go assignment evaluation worker.
- `grafana`, `alloy`, `mimir`, `loki`, `tempo`: local observability stack.

Observability data flow:

- Python services expose Prometheus text metrics on the internal Docker network.
- Alloy scrapes `recruiter-orchestrator:9100` and `test-runner-go:9101`.
- Alloy writes metrics to Mimir, Docker logs to Loki, and OTLP traces to Tempo.
- Grafana provisions datasources and the `Aurecly Overview` dashboard automatically.

Important persistence:

- `data/`: service databases and local certificates; ignored by git.
- `data/kanboard`, `data/grafana`, `data/mimir`, `data/loki`, `data/tempo`, `data/alloy`, `data/radicale`, and `data/mailpit`: service state reused across container recreate.
- `state/aurecly_orchestrator.db`: SQLite runtime store for orchestrator pipeline cache, command queue, email outbox, notification history, and migration metadata; ignored by git.
- `state/*.json.migrated.bak`: legacy JSON backups created after first SQLite migration; ignored by git.
- `submissions/`: local candidate test submissions; ignored by git.
- `nullclaw-data/runtime/`: generated nullclaw runtime config; ignored by git.
- `nullclaw-data/workspace/memory/`: generated nullclaw markdown memory; ignored by git.
- `seed_data/candidates.json`: canonical demo candidate profiles committed to git.

Container recreate does not reset the demo. Docker Compose bind-mounts these directories back into recreated containers. Use `scripts/reset-demo.sh --yes-reset-demo` only when you want to intentionally reset demo workflow state.

## Telegram Bot and Kanboard Status

The Telegram bot is powered by the nullclaw container plus the recruiter skill in `nullclaw-data/workspace/skills/recruiter/`. The bot source code is not modified.

Runtime secrets for nullclaw are stored only in local `.env`:

- `OPENROUTER_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_OWNER_CHAT_ID`
- `NULLCLAW_MODEL`

On every nullclaw container start, `scripts/nullclaw-entrypoint.sh` renders `/nullclaw-data/runtime/config.json`. That runtime config is ignored by git and is recreated on restart/recreate, so secrets and command policy are not committed.

Current Telegram behavior:

- The bot can answer questions about vacancies, candidates, and pipeline status.
- It reads current status from the internal orchestrator status API, which reads Kanboard first and falls back to local state only if Kanboard is unavailable.
- It can request deterministic orchestrator commands such as sending screening questions or retrying a failed/skipped candidate command.
- It should answer in plain Russian and not paste raw JSON unless explicitly asked.
- It does not mutate Kanboard, send email, move tasks, or run tests directly from Telegram.

Internal API endpoints:

```text
http://recruiter-orchestrator:9102/summary
http://recruiter-orchestrator:9102/candidates
http://recruiter-orchestrator:9102/candidate?query=Nikita
http://recruiter-orchestrator:9102/commands
http://recruiter-orchestrator:9102/commands/<command-id>
POST http://recruiter-orchestrator:9102/commands/screening/send?query=Nikita
POST http://recruiter-orchestrator:9102/commands/candidate/retry?query=Nikita
```

These endpoints are available only on the internal Docker network and are not exposed through Traefik.

Nullclaw command policy is intentionally narrow. The runtime config allows the `aurecly-orchestrator-api` wrapper for internal orchestrator API calls plus basic read-only shell commands such as `cat`, `echo`, `head`, `ls`, `pwd`, and `tail`. The wrapper rejects non-orchestrator endpoints. Do not replace this with `allowed_commands: ["*"]` unless you intentionally want a much wider shell trust boundary.

Side effects are implemented in the orchestrator, not directly in nullclaw. For example, a Telegram command such as “send screening to Nikita” calls the internal orchestrator command endpoint. The orchestrator rereads Kanboard, validates state, applies idempotency, writes comments, creates email outbox items, moves the task, and emits Telegram notifications.

## Email Delivery and Mailpit

Mailpit is a local development substitute for a corporate mail server. It acts as an SMTP capture server: application code can send messages to Mailpit, Mailpit stores them locally, and the web UI lets operators inspect the subject, body, headers, and attachments without sending anything to real candidates.

Mailpit is not the source of truth for recruiting state. Candidate state lives in Kanboard, and orchestrator runtime state lives in `state/aurecly_orchestrator.db`. Captured Mailpit messages are only delivery artifacts for local testing and can be deleted without changing candidate state.

The orchestrator never sends email directly from nullclaw or Kanboard. It creates an outbox item first, then a dispatcher sends that item only if the local delivery policy allows it. The intended delivery model is:

```text
pipeline event
  -> email outbox item
  -> policy gates
  -> dispatcher
  -> provider: off | mailpit | live
  -> delivery result
```

Policy gates decide whether a generated email is suppressed, held for approval, or queued for delivery. Typical gates include delivery mode, candidate source, idempotency key, current candidate state, do-not-contact status, cooldowns, negative-decision approval, and human-time approval for interviews.

Recommended delivery modes:

- `off`: generate state and drafts only; do not deliver email.
- `mailpit`: deliver queued messages to Mailpit for local inspection.
- `live`: deliver queued messages through a real provider such as corporate SMTP or a transactional email API.

`off` is the safe default. In this mode, a candidate can move to `Screening sent` and the outbox can contain a queued email, but Mailpit will stay empty because SMTP delivery is disabled. This is expected.

Set delivery mode in `.env`:

```text
EMAIL_DELIVERY_MODE=off
```

Use `mailpit` only when intentionally testing local delivery:

```text
EMAIL_DELIVERY_MODE=mailpit
```

After changing this value, recreate the orchestrator so Docker Compose injects the new environment:

```sh
docker compose up -d --force-recreate recruiter-orchestrator
```

Queued outbox items are delivered on the next orchestrator cycle when mode is `mailpit`. Delivery results are written back to Kanboard as comments starting with `## Email delivered`.

Quick local email test:

```sh
# 1. Enable local SMTP capture in .env:
# EMAIL_DELIVERY_MODE=mailpit

# 2. Recreate the worker.
docker compose up -d --force-recreate recruiter-orchestrator

# 3. Trigger a screening command from the allowed nullclaw wrapper.
docker compose exec nullclaw sh -lc 'aurecly-orchestrator-api POST "/commands/screening/send?query=Nikita"'

# 4. Check the outbox state.
docker compose exec recruiter-orchestrator python -c 'import sqlite3; c=sqlite3.connect("/app/state/aurecly_orchestrator.db"); print(c.execute("select candidate, state, delivery_mode from email_outbox order by id").fetchall())'

# 5. Check captured Mailpit messages.
docker compose exec recruiter-orchestrator python -c 'import requests; d=requests.get("http://mailpit:8025/api/v1/messages", timeout=5).json(); print(d.get("total")); print([(m.get("To", [{}])[0].get("Address"), m.get("Subject")) for m in d.get("messages", [])[:5]])'
```

Open Mailpit UI:

```text
https://mail.aurecly.localhost:8443
```

If the candidate is already past `CV received` or `Bot intake`, `screening/send` is skipped by design. Move the Kanboard task back to `Bot intake` for a fresh manual smoke test.

## Requirements

- macOS or Linux with Docker Desktop / Docker Engine.
- Docker Compose v2.
- Homebrew on macOS for the easiest `mkcert` installation.
- `mkcert` and `nss` for trusted local HTTPS certificates.
- A local checkout of the pinned nullclaw source at:

```text
/Users/ilyagmirin/PycharmProjects/coding-agents-comparison/.agents/nullclaw
```

External tokens are optional for the local UI smoke test, but required for real model/Telegram behavior:

- `OPENROUTER_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_OWNER_CHAT_ID`

## Quick Start

```sh
cp .env.example .env
```

Edit `.env` and replace placeholder values. For a purely local UI test, placeholder OpenRouter/Telegram values are acceptable, but use real values when testing model calls and Telegram notifications.

Create and trust a local HTTPS certificate:

```sh
brew install mkcert nss
./scripts/setup-local-tls.sh
```

Validate and start the stack:

```sh
docker compose config
scripts/bootstrap-demo.sh
```

Dev SSO login:

```text
Username: ilya
Password: aurecly-dev
```

## Local HTTPS Certificates

The stack uses HTTPS because Authelia and browser SSO flows behave more realistically that way. By default, Traefik would serve a self-signed certificate and the browser would keep showing security warnings. This project fixes that with `mkcert`.

Run once:

```sh
./scripts/setup-local-tls.sh
```

The script:

- creates a local development CA with `mkcert -install`;
- adds that CA to the system trust store;
- generates a certificate for `aurecly.localhost`, `*.aurecly.localhost`, `localhost`, `127.0.0.1`, and `::1`;
- writes the certificate and key to:

```text
data/certs/aurecly-localhost.pem
data/certs/aurecly-localhost-key.pem
```

Those files are under `data/`, so they are ignored by git. The private key must not be committed.

After generating or replacing the certificate, restart Traefik:

```sh
docker compose up -d --force-recreate traefik
```

Verify the certificate from the command line:

```sh
curl --resolve dashboard.aurecly.localhost:8443:127.0.0.1 \
  -I https://dashboard.aurecly.localhost:8443
```

Expected result: TLS verification succeeds and the response is usually a `302` redirect to Authelia.

If the browser still shows the old certificate warning, close the affected tab and open it again. Browser TLS errors can be cached per tab/session.

## URLs

All browser-facing services go through Traefik on port `8443`:

- Kanboard: https://kanboard.aurecly.localhost:8443
- Dashboard: https://dashboard.aurecly.localhost:8443
- Mailpit: https://mail.aurecly.localhost:8443
- Grafana: https://grafana.aurecly.localhost:8443
- Authelia: https://auth.aurecly.localhost:8443
- Calendar: https://calendar.aurecly.localhost:8443

Traefik also binds HTTP on `127.0.0.1:8080`, mostly for local diagnostics.

## Seeding Demo Data

Bootstrap the local demo without destroying existing progress:

```sh
docker compose exec recruiter-orchestrator python -m recruiter.seed --mode bootstrap
```

`bootstrap` is the default seed mode and can be run repeatedly. It:

- creates or updates the Kanboard project for the HFT Go vacancy;
- creates the recruiting pipeline columns;
- removes empty default Kanboard columns;
- orders the pipeline columns;
- adds the SSO user `ilya` to the project as `project-manager`;
- assigns the project and candidate tasks to `ilya`;
- creates or updates one task per candidate;
- overwrites each task description with the canonical LinkedIn-style CV from `seed_data/candidates.json`;
- removes old seed-origin comments starting with `## Candidate CV`;
- creates deterministic Radicale team availability events for final-interview scheduling;
- preserves existing Kanboard task columns and process comments;
- preserves SQLite command history, email outbox, notification history, and candidate runtime cache.

Reset the demo only when you intentionally want a clean start:

```sh
scripts/reset-demo.sh --yes-reset-demo
```

`reset-demo` is destructive for demo data. It moves all seeded candidates back to `CV received`, removes known bot process comments, clears SQLite command/outbox/notification runtime tables, reseeds local candidate cache, and clears Mailpit messages when requested by the reset script.

Comments are intentionally reserved for runtime process history: bot decisions, generated questions, email draft and delivery events, parsed replies, scores, test-assignment events, sandbox results, rejections, and interview scheduling.

## Using the Prototype

1. Open the dashboard:

```text
https://dashboard.aurecly.localhost:8443
```

2. Log in through Authelia with `ilya` / `aurecly-dev`.
3. Review candidate states, scores, generated data, email drafts, and activity.
4. Open Kanboard from the dashboard link to inspect the source-of-truth project and candidate tasks.
5. Open Mailpit only when testing the email dispatcher or captured local delivery.
6. Open Grafana to inspect logs, metrics, and traces.

Kanboard task descriptions contain the seeded CVs. Kanboard comments should contain only process events created after the bot starts working with a candidate.

## Observability

Open the main dashboard:

```text
https://grafana.aurecly.localhost:8443/d/aurecly-overview/aurecly-overview
```

The `Aurecly Overview` dashboard currently includes:

- candidate KPI stats: total, active, rejected;
- last pipeline run duration and recent orchestrator errors;
- current candidate distribution by pipeline state;
- CV screening decisions and per-candidate CV scores;
- command queue depth, command results, and command API request activity;
- email outbox and Mailpit delivery activity;
- Go test-runner evaluation counters;
- Kanboard JSON-RPC latency and call counters;
- Loki log panels filtered by Docker Compose service;
- Tempo datasource for traces emitted by the orchestrator.

Key custom metrics:

```text
aurecly_candidates_total
aurecly_candidates_active
aurecly_candidates_rejected
aurecly_candidate_state{state="..."}
aurecly_candidate_cv_score{candidate="...",decision="..."}
aurecly_cv_screen_total{decision="..."}
aurecly_commands_total{type="...",status="..."}
aurecly_command_duration_seconds{type="..."}
aurecly_command_queue_depth{status="..."}
aurecly_command_api_requests_total{endpoint="...",status="..."}
aurecly_status_api_requests_total{endpoint="...",status="..."}
aurecly_email_outbox_total{state="...",mode="..."}
aurecly_email_outbox_events_total{state="..."}
aurecly_email_delivery_total{type="...",status="..."}
aurecly_pipeline_runs_total
aurecly_pipeline_run_duration_seconds
aurecly_pipeline_last_run_timestamp_seconds
aurecly_kanboard_api_calls_total{method="...",status="..."}
aurecly_kanboard_api_latency_seconds{method="..."}
aurecly_nullclaw_healthy
aurecly_test_runner_scans_total
aurecly_test_runner_pending_submissions
aurecly_test_runner_evaluations_total{status="..."}
aurecly_test_runner_duration_seconds{candidate="..."}
```

Useful internal checks:

```sh
docker compose exec grafana sh -lc 'wget -qO- --header="X-Scope-OrgID: fake" "http://mimir:9009/prometheus/api/v1/query?query=aurecly_candidates_total"'
docker compose exec grafana sh -lc 'wget -qO- "http://loki:3100/loki/api/v1/label/compose_service/values"'
docker compose exec grafana sh -lc 'wget -qO- "http://tempo:3200/ready"'
```

Expected local smoke result after seeding and one orchestrator run:

- `aurecly_candidates_total` returns `5`;
- Loki label values include `recruiter-orchestrator`, `test-runner-go`, `kanboard`, `mailpit`, `grafana`, `mimir`, `loki`, `tempo`, and `alloy`;
- Tempo returns `ready`.

Mimir is intentionally configured for single-node local development with replication factor `1`. Do not reuse this exact Mimir configuration for production.

## Common Commands

Start or update the stack:

```sh
docker compose up -d --build
```

Stop the stack:

```sh
docker compose down
```

Run seed:

```sh
docker compose exec recruiter-orchestrator python -m recruiter.seed --mode bootstrap
```

Reset demo state:

```sh
scripts/reset-demo.sh --yes-reset-demo
```

View service status:

```sh
docker compose ps
```

View logs:

```sh
docker compose logs -f recruiter-orchestrator
docker compose logs -f test-runner-go
docker compose logs -f alloy
docker compose logs -f grafana
docker compose logs -f traefik
docker compose logs -f kanboard
```

Recreate only Traefik after TLS changes:

```sh
docker compose up -d --force-recreate traefik
```

## Configuration

Copy `.env.example` to `.env` and adjust values:

- `OPENROUTER_API_KEY`: API key for OpenRouter. The example value is intentionally invalid but lets the container config render.
- `NULLCLAW_MODEL`: model name, currently `openrouter/qwen/qwen3.6-plus`.
- `TELEGRAM_BOT_TOKEN`: bot token for owner notifications and Telegram chat. The example value is invalid and safe to commit.
- `TELEGRAM_OWNER_CHAT_ID`: owner chat ID for Telegram notifications. Use a real numeric Telegram chat ID only in local `.env`.
- `KANBOARD_API_TOKEN`: documented for clarity; the compose stack currently pins the local development Kanboard JSON-RPC token to `local-development-token` for service-to-service consistency.
- `EMAIL_DELIVERY_MODE`: `off` by default; set to `mailpit` to deliver queued outbox items to the local Mailpit SMTP capture server.
- `TRAEFIK_TLS_PORT`: local HTTPS port, default `8443`.
- `*_HOST`: local hostnames used by Traefik routers.

Do not commit `.env`, generated certificates, service databases, runtime state, or submissions. The repository has pre-commit checks for common secret leaks.

## Development Notes

Recruiting logic is split intentionally:

- Kanboard stores durable vacancy/candidate state.
- The Python orchestrator handles deterministic workflow steps, retries, and integrations.
- nullclaw/openclaw is used through mounted workspace skills under `nullclaw-data/workspace/skills/`; bot source code is not modified.
- Streamlit reads the orchestrator Status API and links back to the source-of-truth services.
- The orchestrator exposes an internal API on `recruiter-orchestrator:9102` for status reads and deterministic command requests.
- Kanboard task column `Bot intake` is a trigger: the orchestrator queues and processes `screening/send` for that candidate.
- Command history, email drafts, delivery state, and notification history are persisted in `state/aurecly_orchestrator.db`.

The current dashboard iteration is read-only. Manual actions such as retry, advance, and reject are planned but intentionally disabled in the UI for now.

## Verification

Run the standard checks:

```sh
PYTHONPATH=apps/orchestrator python3 -m unittest discover -s apps/orchestrator/tests -v
docker compose config --quiet
./scripts/security_check.sh --all
```

Useful smoke checks after seeding:

```sh
docker compose exec kanboard php -r '$db=new PDO("sqlite:/var/www/app/data/db.sqlite"); echo "tasks\t".$db->query("select count(*) from tasks")->fetchColumn()."\n";'
docker compose exec kanboard php -r '$db=new PDO("sqlite:/var/www/app/data/db.sqlite"); echo "seed_comments\t".$db->query("select count(*) from comments where comment like \"## Candidate CV%\"")->fetchColumn()."\n";'
docker compose exec recruiter-orchestrator python -c 'from recruiter.runtime_store import RuntimeStore; print(RuntimeStore("/app/state").table_counts())'
docker compose exec nullclaw sh -lc 'aurecly-orchestrator-api GET /summary'
docker compose exec nullclaw sh -lc 'aurecly-orchestrator-api GET "/candidate?query=Nikita"'
docker compose exec nullclaw sh -lc 'aurecly-orchestrator-api POST "/commands/screening/send?query=Nikita"'
docker compose exec nullclaw sh -lc 'aurecly-orchestrator-api GET /commands'
```

Expected:

- `tasks` is `5`;
- `seed_comments` is `0`;
- Kanboard shows the HFT Go vacancy project under user `ilya`;
- each candidate task has a detailed CV in the task description.
- nullclaw can read the internal status API and receives `source: kanboard`.
- command POST returns a stable command id and does not duplicate when repeated.
- Grafana `Aurecly Overview` shows `5` candidates after Alloy has scraped the orchestrator metrics.

For a full scripted check, run:

```sh
scripts/bootstrap-demo.sh
```

## Troubleshooting

### Browser Still Shows a Certificate Warning

Regenerate certificates and restart Traefik:

```sh
./scripts/setup-local-tls.sh
docker compose up -d --force-recreate traefik
```

Then close and reopen the browser tab. If needed, verify with:

```sh
curl --resolve dashboard.aurecly.localhost:8443:127.0.0.1 \
  -I https://dashboard.aurecly.localhost:8443
```

### `mkcert` Cannot Install the CA

Run the setup script from a normal terminal, not from a non-interactive shell:

```sh
cd /Users/ilyagmirin/PycharmProjects/aurecly
./scripts/setup-local-tls.sh
```

When macOS asks for `Sudo password:`, type your macOS user password. The terminal will not display password characters.

### Kanboard Is Empty for `ilya`

Run seed again:

```sh
docker compose exec recruiter-orchestrator python -m recruiter.seed --mode bootstrap
```

The seed command adds `ilya` to the demo project and assigns the candidate tasks.

### Kanboard Shows Default Columns

Run bootstrap seed again. It removes empty default Kanboard columns and reorders the recruiting pipeline:

```sh
docker compose exec recruiter-orchestrator python -m recruiter.seed --mode bootstrap
```

### Mail Is Not Visible

Open Mailpit:

```text
https://mail.aurecly.localhost:8443
```

Mailpit is a local SMTP/API capture tool, not a real inbox. If a Kanboard card moved to `Screening sent` but Mailpit is empty, check the delivery mode first:

```sh
docker compose exec recruiter-orchestrator sh -lc 'printf "EMAIL_DELIVERY_MODE=%s\n" "$EMAIL_DELIVERY_MODE"'
```

If it prints `off`, the email was drafted but not delivered. Set this in local `.env`:

```text
EMAIL_DELIVERY_MODE=mailpit
```

Then recreate the orchestrator:

```sh
docker compose up -d --force-recreate recruiter-orchestrator
```

Inspect the outbox:

```sh
docker compose exec recruiter-orchestrator python -c 'import sqlite3; c=sqlite3.connect("/app/state/aurecly_orchestrator.db"); print(c.execute("select id, candidate, state, delivery_mode from email_outbox order by id").fetchall())'
```

Inspect Mailpit through the internal API:

```sh
docker compose exec recruiter-orchestrator python -c 'import requests; d=requests.get("http://mailpit:8025/api/v1/messages", timeout=5).json(); print(d.get("total")); print([(m.get("To", [{}])[0].get("Address"), m.get("Subject")) for m in d.get("messages", [])[:5]])'
```

Expected in Mailpit mode: outbox state becomes `sent`, `delivery_mode` becomes `mailpit`, Mailpit has a captured message, and Kanboard gets a `## Email delivered` comment.

### Grafana Dashboard Is Empty

First verify that the services are running:

```sh
docker compose ps grafana alloy mimir loki tempo recruiter-orchestrator test-runner-go
```

Then check whether Mimir has recruiter metrics:

```sh
docker compose exec grafana sh -lc 'wget -qO- --header="X-Scope-OrgID: fake" "http://mimir:9009/prometheus/api/v1/query?query=aurecly_candidates_total"'
```

If the query returns no data, wait one Alloy scrape interval or run the orchestrator once by restarting it:

```sh
docker compose up -d --force-recreate recruiter-orchestrator
```

If Mimir logs mention `at least 2 live replicas required` or `too many unhealthy instances in the ring`, confirm that `configs/mimir/mimir.yaml` still has `ingester.ring.replication_factor: 1`.

### Grafana Says `data source not found`

Recreate Grafana so it reloads provisioned datasource UIDs:

```sh
docker compose up -d --force-recreate grafana
```

The expected datasource UIDs are `Loki`, `Mimir`, and `Tempo`.

### Tempo Is Not Ready

Tempo may briefly return `503` during startup. Wait 30 seconds and check again:

```sh
docker compose exec grafana sh -lc 'wget -qO- "http://tempo:3200/ready"'
```

Expected output:

```text
ready
```

### Telegram Notifications Do Not Arrive

Check `.env`:

- `TELEGRAM_BOT_TOKEN` must be real.
- `TELEGRAM_OWNER_CHAT_ID` must point to the owner chat.
- Placeholder values are intentionally ignored by the notifier.

### Telegram Bot Says Shell Commands Are Blocked

Recreate nullclaw so the generated runtime config is refreshed:

```sh
docker compose up -d --force-recreate nullclaw
docker compose exec nullclaw sh -lc 'nullclaw config validate'
docker compose exec nullclaw sh -lc 'nullclaw status | head -20'
```

Expected:

- config validation is `OK`;
- status shows `Security: autonomy=full, workspace_only=yes`;
- `scripts/nullclaw-entrypoint.sh` is mounted into the container;
- `/nullclaw-data/runtime/config.json` includes the narrow `aurecly-orchestrator-api` allowlist.

Then verify the exact read-only status call:

```sh
docker compose exec nullclaw sh -lc 'aurecly-orchestrator-api GET /summary'
```

## Security Notes

This is a local prototype. It binds Traefik to loopback ports only:

```text
127.0.0.1:8080
127.0.0.1:8443
```

Before exposing anything beyond localhost:

- replace all dev secrets in `.env`;
- rotate `KANBOARD_API_TOKEN`;
- replace the demo Authelia user database;
- review all Traefik routers and network bindings;
- use real production TLS instead of local `mkcert`;
- review Grafana, Kanboard, and calendar authentication behavior.
