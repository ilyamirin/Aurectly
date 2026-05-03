# Aurecly Recruiter Bot MVP

![Aurecly recruiter cockpit](assets/aurecly-recruiter-cockpit.jpeg)

Aurecly is a local Docker Compose prototype for recruiter automation. The name is a stylized backronym from **AUtomatic RECruiter CLient**. The demo vacancy is **Go Backend Developer - High-Frequency Crypto Trading**. Kanboard is the durable source of truth: the vacancy is a Kanboard project, candidates are Kanboard tasks, task columns are pipeline states, task descriptions contain seeded LinkedIn-style CVs, and task comments are the process audit trail.

Nullclaw owns the recruiter runtime. There is no separate `recruiter-orchestrator`, Streamlit dashboard, or external Go test-runner service in the current architecture.

The short project overview lives in [../README.md](../README.md). Third-party licenses and attribution live in [THIRD_PARTY.md](THIRD_PARTY.md).

## Current Architecture

User-facing services are routed through Traefik and protected by Authelia SSO:

- `kanboard`: vacancy, candidates, candidate state, comments, and seeded CV task bodies.
- `mailpit`: local SMTP/API inbox for outgoing recruiter email and synthetic candidate replies.
- `grafana`: operational dashboard provisioned from `configs/grafana/dashboards`. Its Traefik backend is pinned to the `aurecly_edge` Docker network so Traefik selects the HTTPS-facing network deterministically.
- `radicale`: local CalDAV demo calendar with seeded final-interview availability. Browser access is protected by Authelia; Radicale's own HTTP authentication is disabled for this local MVP, and the built-in web UI uses the shared `team` namespace.
- `authelia` and `traefik`: local SSO and HTTPS routing.

Internal/runtime services:

- `nullclaw`: Telegram/chat gateway, scheduled recruiter agent, recruiter CLI tools, metrics endpoint, Mailpit polling, Kanboard writes, and Go homework evaluation.
- `alloy`: Docker log collection, OTLP receiver, Prometheus scraping, and forwarding to Loki/Mimir/Tempo.
- `mimir`, `loki`, `tempo`: metrics, logs, and traces storage.

The nullclaw container runs `scripts/nullclaw-entrypoint.sh`, which renders runtime config into `nullclaw-data/runtime/config.json` on each start. Secrets stay in `.env`; the runtime directory is ignored by git.

Radicale is intentionally configured with `auth.type = none` and `rights.type = authenticated`, relying on Traefik/Authelia as the only external gate. Internal recruiter tools access `http://radicale:5232/<owner>/aurecly-demo/` without Basic Auth; the default owner path is `team`. The stock Radicale web UI still asks for a username because it uses that value as the CalDAV namespace; enter `team` and any non-empty password to open the shared demo calendar.

## Persistence Model

Compose bind mounts preserve state across container restart/recreate:

- `data/kanboard`: Kanboard SQLite database.
- `data/mailpit`: captured local email.
- `data/grafana`: Grafana app database; dashboards are still provisioned from repo JSON.
- `data/mimir`, `data/loki`, `data/tempo`, `data/alloy`: observability state.
- `data/radicale`: CalDAV collections.
- `data/authelia`: Authelia local storage.
- `state/aurecly_recruiter_tools.db`: recruiter runtime SQLite state.
- `nullclaw-data/runtime`: generated nullclaw runtime config and nullclaw runtime files.
- `submissions`: local homework/submission artifacts when present.
- `.playwright-cli/` and `nullclaw-data/workspace/artifact.json`: local tool/runtime artifacts ignored by git.

Kanboard remains canonical for candidate state and process history. SQLite runtime state is technical memory only:

- processed Mailpit message ids;
- idempotency keys for comments/email/actions;
- artifact hashes;
- job/run metadata;
- durable processed-mail counters exposed as metrics.

If `state/aurecly_recruiter_tools.db` is deleted, Kanboard tasks and Mailpit messages still preserve the main candidate history, but idempotency/runtime cursors are reset.

## Prerequisites

- Docker Desktop with Compose v2.
- `mkcert` for trusted local HTTPS certificates.
- `gitleaks` for security hooks.
- Python 3 for local unit tests.

macOS helper installs:

```bash
brew install mkcert nss gitleaks
```

Enable the repository pre-commit hook once:

```bash
git config core.hooksPath .githooks
```

## Environment

Create local env from the safe template:

```bash
cp .env.example .env
```

Important variables:

- `OPENROUTER_API_KEY`: used by nullclaw for the OpenRouter provider.
- `TELEGRAM_BOT_TOKEN`: Telegram bot token for the nullclaw Telegram channel.
- `TELEGRAM_OWNER_CHAT_ID`: allowlisted Telegram owner id.
- `NULLCLAW_MODEL`: defaults to `openrouter/qwen/qwen3.6-plus`.
- Nullclaw runtime memory is disabled in the generated container config (`memory.backend=none`) so the minute-by-minute recruiter cron does not load growing markdown daily memory into every LLM call.
- `EMAIL_DELIVERY_MODE`: `mailpit` by default in compose; `off` suppresses SMTP delivery; `live` is reserved and not implemented.
- `AURECLY_RECRUITER_CRON`: enables the nullclaw scheduled recruiter agent, default `1`.
- `AURECLY_RECRUITER_CRON_EXPRESSION`: cron schedule for the recruiter agent, default every minute.
- `AURECLY_RECRUITER_METRICS_DAEMON`: metrics-only Python process switch, default `1`. It exposes `nullclaw:9100/metrics` and syncs observability data from Kanboard/Mailpit without applying recruiter pipeline decisions.
- `RADICALE_CALENDAR_OWNER`: CalDAV owner path used for the demo calendar collection, default `team`. The resulting internal collection URL is `http://radicale:5232/team/aurecly-demo/`.

Do not commit `.env`. The hook blocks staged env files and likely secrets.

## Local HTTPS Certificates

Generate a trusted local certificate:

```bash
./scripts/setup-local-tls.sh
docker compose up -d --force-recreate traefik
```

The script creates:

- `data/certs/aurecly-localhost.pem`
- `data/certs/aurecly-localhost-key.pem`

The certificate covers `aurecly.localhost`, `*.aurecly.localhost`, `localhost`, `127.0.0.1`, and `::1`. The files live under `data/` and are ignored by git.

## Start And Bootstrap

For a fresh local demo:

```bash
scripts/bootstrap-demo.sh
```

This script:

- builds and starts the stack;
- waits for the nullclaw recruiter runtime;
- runs non-destructive seed mode;
- creates or updates the Kanboard vacancy and seeded candidate task descriptions;
- ensures the recruiting pipeline columns exist and are ordered;
- seeds Radicale demo availability;
- verifies Grafana dashboard provisioning;
- verifies that the recruiter tool layer can report pending work.

Manual equivalent:

```bash
docker compose up -d --build
docker compose exec nullclaw python3 -m aurecly_recruiter_tools.seed --mode bootstrap
docker compose exec nullclaw aurecly-recruiter next-action --json
```

Bootstrap is non-destructive. It creates missing demo data and updates seeded task descriptions, but it does not move existing candidates back to the first column and does not delete process comments.

## Reset Demo

To return seeded candidates to the initial demo state:

```bash
scripts/reset-demo.sh --yes-reset-demo
```

Reset demo is destructive for demo runtime state. It:

- moves seeded candidate tasks back to `CV received`;
- removes known bot process comments from seeded candidates;
- clears recruiter runtime SQLite tables;
- optionally clears Mailpit messages through the seed command;
- re-seeds Radicale availability;
- leaves service volumes and Grafana provisioning in place.

Use reset only when you want a clean demo run.

## Local URLs

- Kanboard: https://kanboard.aurecly.localhost:8443
- Mailpit: https://mail.aurecly.localhost:8443
- Grafana: https://grafana.aurecly.localhost:8443/d/aurecly-overview/aurecly-overview
- Calendar: https://calendar.aurecly.localhost:8443
- Authelia: https://auth.aurecly.localhost:8443

Development SSO:

- username: `ilya`
- password: `aurecly-dev`

Calendar browser access is protected by the same Authelia SSO gate as the other user-facing services. Radicale's own Basic Auth is intentionally disabled for the local MVP; internal tools use the owner path configured by `RADICALE_CALENDAR_OWNER`. Open `https://calendar.aurecly.localhost:8443`, then use username `team` and any non-empty password in the Radicale form to reach the shared demo calendar collection.

## Seeded Demo Data

Seed creates one Kanboard project:

`Go Backend Developer - High-Frequency Crypto Trading`

Pipeline columns:

1. `CV received`
2. `Bot intake`
3. `CV rejected`
4. `Screening sent`
5. `Screening answered`
6. `Screening rejected`
7. `Test sent`
8. `Test submitted`
9. `Test rejected`
10. `Final interview`
11. `Closed`

Seeded candidates:

- Nikita Sokolov: strong Go low-latency crypto/exchange fit.
- Alina Orlova: good Go fintech/backend fit, weaker direct HFT depth.
- Pavel Martynov: strong C++ low-latency market-data fit, limited production Go.
- Daria Petrova: junior Go CRUD/API profile, weak trading/performance fit.
- Roman Kuznetsov: poor fit with generic Python/Java/cloud keywords.

Seeded CVs are written into Kanboard task descriptions. Seed does not create CV comments. Comments are reserved for process events: CV screen, questions, sent email, candidate answers, evaluation, homework result, rejection/final decision, and later scheduling.

Seeded Go assignments:

- `assignments/orderbook-best-bid-ask`
- `assignments/cross-exchange-spread`

## Recruiter Pipeline

Nullclaw is the only recruiter bot. On startup it registers a scheduled agent prompt, `Run one Aurecly recruiter cycle`, when `AURECLY_RECRUITER_CRON=1`. The generated Nullclaw config disables markdown memory for this runtime so cron runs do not read large daily memory files before checking recruiter work. The Python package `aurecly_recruiter_tools` is a deterministic tool layer: it never calls an LLM provider and never makes recruiter judgments by itself.

Current behavior:

1. `CV received`
   - Initial holding column after seed/reset.
   - The bot does not automatically process this column.
   - Move a task to `Bot intake` to start automated CV screening.

2. `Bot intake`
   - `aurecly-recruiter next-action --json` returns a `cv_screen` action with the CV, vacancy, assignment allowlist, run id and required JSON schema.
   - Nullclaw generates the CV score, decision, screening questions and email text from the recruiter skill prompts.
   - `aurecly-recruiter apply-artifact` validates that artifact, writes `## Bot CV screen`, sends screening or rejection email when delivery is enabled, and moves the task.
   - If a human later moves the task back to `Bot intake`, the runtime creates a new CV-screen run keyed by task move timestamp plus CV description hash. This allows intentional reprocessing without duplicating the same run.

3. `Screening sent`
   - The tool layer polls Mailpit for candidate replies.
   - Replies are matched by `[AUR-TASK-<id>]` in the subject or `X-Aurecly-Task-ID`.
   - Nullclaw parses and evaluates replies as a strict JSON artifact.
   - The tool layer writes `## Candidate screening answers`, moves to `Screening answered`, writes `## Bot screening evaluation`, validates assignment slugs, sends a coding assignment and moves to `Test sent` when the artifact advances.
   - Reject path moves to `Screening rejected`.
   - Manual-review decisions stay in the current post-answer state for human handling.

4. `Test sent`
   - The tool layer polls Mailpit for homework replies.
   - Candidate submissions must include fenced `go.mod` and `.go` files.
   - The runtime copies assignment tests into a temp workspace and runs `go test ./...` inside the nullclaw container.
   - Nullclaw reviews the deterministic test result as a strict JSON artifact.
   - The tool layer writes `## Homework submission received` and `## Homework test result`.
   - Passing submissions schedule the earliest available 60-minute Radicale slot, send a final-interview email with the same `.ics` event attached as `text/calendar`, write `## Final interview scheduled`, and move to `Final interview`.
   - Failing submissions move to `Test rejected`.
   - If scheduling fails, the task moves to `Test submitted` and gets `## Final interview scheduling failed` for manual handling.

`Final interview` means the homework passed, a calendar event exists in Radicale, and the candidate notification was handled. With `EMAIL_DELIVERY_MODE=off`, the event is still created and the Kanboard comment records `Email delivery: suppressed`.

## Email Flow

Mailpit is the local test email system.

Outbound:

- `EMAIL_DELIVERY_MODE=mailpit` sends recruiter email via SMTP to Mailpit.
- `EMAIL_DELIVERY_MODE=off` suppresses SMTP delivery but still allows comments/state changes.
- `EMAIL_DELIVERY_MODE=live` is reserved and currently behaves as unsupported/suppressed.
- Final-interview emails are sent only after a passing homework result and a successful Radicale event creation. The outbound email includes the calendar event as `final-interview-task-<id>.ics`.

Inbound:

- Candidate replies are simulated by replying in Mailpit or injecting a message through Mailpit surfaces.
- Keep `[AUR-TASK-<id>]` in the subject so the bot can match the reply to the Kanboard task.
- Screening replies should contain numbered answers.
- Homework replies should contain fenced files, for example:

````text
```go.mod
module candidate/orderbook
```

```main.go
package main
```
````

Processed mail is persisted in SQLite and exposed through durable metrics:

- `aurecly_mail_processed_messages{purpose="outbound"}`
- `aurecly_mail_processed_messages{purpose="screening_reply"}`
- `aurecly_mail_processed_messages{purpose="homework_reply"}`
- `aurecly_mailpit_messages_total`

## Nullclaw And Telegram

Nullclaw uses the always-loaded recruiter skill at:

`nullclaw-data/workspace/skills/recruiter/SKILL.md`

The skill tells the bot to answer status questions from Kanboard through the recruiter CLI, not from memory. Useful internal commands:

```bash
docker compose exec nullclaw aurecly-recruiter summary
docker compose exec nullclaw aurecly-recruiter candidate Nikita
docker compose exec nullclaw aurecly-recruiter runtime-counts
docker compose exec nullclaw aurecly-recruiter tick --once
```

The nullclaw command allowlist is generated at container startup and intentionally narrow:

- allowed side-effect entrypoint: `aurecly-recruiter`;
- allowed diagnostics: `pwd`, `ls`, `cat`, `head`, `tail`, `grep`, `which`, `date`, `echo`;
- not allowed: raw `python`, `go`, `curl`, `docker`, `git`, package managers, shell scripts, file mutation commands.

All real recruiter side effects should go through `aurecly-recruiter` so Kanboard validation, idempotency, comments, email, and metrics stay consistent.

## Observability

Alloy scrapes `nullclaw:9100` with `job="nullclaw-recruiter"` and forwards metrics to Mimir. Docker logs go to Loki. OTLP traces go through Alloy to Tempo.

Grafana dashboard:

`configs/grafana/dashboards/aurecly-overview.json`

Important panels/metrics:

- `aurecly_candidates_total{job="nullclaw-recruiter"}`
- `aurecly_candidates_active{job="nullclaw-recruiter"}`
- `aurecly_candidates_rejected{job="nullclaw-recruiter"}`
- `aurecly_candidate_state{job="nullclaw-recruiter"}`
- `aurecly_candidate_cv_score{job="nullclaw-recruiter"}`
- `aurecly_candidate_screening_score{job="nullclaw-recruiter"}`
- `aurecly_candidate_homework_score{job="nullclaw-recruiter"}`
- `aurecly_recruiter_tick_duration_seconds{job="nullclaw-recruiter"}`
- `aurecly_recruiter_errors_total{job="nullclaw-recruiter"}`
- `aurecly_mail_sent_total{job="nullclaw-recruiter"}`
- `aurecly_mail_processed_messages{job="nullclaw-recruiter"}`
- `aurecly_mailpit_messages_total{job="nullclaw-recruiter"}`
- `aurecly_policy_decisions_total{job="nullclaw-recruiter"}`
- `aurecly_homework_evaluations_total{job="nullclaw-recruiter"}`
- `aurecly_kanboard_api_latency_seconds{job="nullclaw-recruiter"}`
- `aurecly_kanboard_api_calls_total{job="nullclaw-recruiter"}`

Dashboard PromQL is scoped to `job="nullclaw-recruiter"` so old historical `recruiter-orchestrator` series in Mimir do not create duplicate values.

## Manual UI Smoke Test

1. Open Kanboard and confirm the project exists.
2. Open one candidate task and confirm the full CV is in the task body.
3. Move a candidate from `CV received` to `Bot intake`.
4. Wait for the nullclaw scheduled recruiter agent, or ask the bot to run one recruiter cycle.
   For deterministic inspection, run:

   ```bash
   docker compose exec nullclaw aurecly-recruiter next-action --json
   ```

5. Confirm Kanboard now has bot comments and the task moved to `Screening sent` or `CV rejected`.
6. Open Mailpit and confirm the screening/rejection email exists when `EMAIL_DELIVERY_MODE=mailpit`.
7. Reply to a screening email in Mailpit, preserving `[AUR-TASK-<id>]`.
8. Run another recruiter cycle and confirm the task reaches `Screening answered` and then `Test sent` for an advancing candidate.
9. Reply to the assignment email with fenced Go files.
10. Run another recruiter cycle and confirm the task reaches `Final interview` or `Test rejected`.
11. For a passing candidate, confirm Radicale has `Final interview: <candidate>`, Mailpit has the final-interview email with a `.ics` attachment, and Kanboard has `## Final interview scheduled`.
12. Open Grafana and confirm candidate counts, processed mail, policy decisions, logs, and metrics update.

## CLI Reference

Inspect one pending action:

```bash
docker compose exec nullclaw aurecly-recruiter next-action --json
```

Show Kanboard summary:

```bash
docker compose exec nullclaw aurecly-recruiter summary
```

Show candidate detail:

```bash
docker compose exec nullclaw aurecly-recruiter candidate Nikita
```

Show runtime table counts:

```bash
docker compose exec nullclaw aurecly-recruiter runtime-counts
```

Compatibility tick command:

```bash
docker compose exec nullclaw aurecly-recruiter tick --once
```

Clear runtime SQLite tables only:

```bash
docker compose exec nullclaw aurecly-recruiter reset-runtime
```

Run bootstrap seed:

```bash
docker compose exec nullclaw python3 -m aurecly_recruiter_tools.seed --mode bootstrap
```

Run destructive reset seed:

```bash
docker compose exec nullclaw python3 -m aurecly_recruiter_tools.seed --mode reset-demo --clear-mailpit
```

## Testing

Unit/config tests:

```bash
PYTHONPATH=apps/aurecly_recruiter_tools PYTHONPYCACHEPREFIX=/private/tmp/pycache python3 -m unittest discover -s apps/aurecly_recruiter_tools/tests -v
```

Compose validation:

```bash
docker compose config --quiet
```

Security checks:

```bash
./scripts/security_check.sh --staged
./scripts/security_check.sh --all
```

Local smoke:

```bash
scripts/local_smoke.sh
```

## Security Notes

- Aurecly project code and documentation are licensed under the [MIT License](../LICENSE).
- Third-party services, packages, APIs, models, and generated assets keep their own licenses or terms; see [THIRD_PARTY.md](THIRD_PARTY.md).
- Do not commit `.env`, generated certificates, runtime databases, Mailpit data, nullclaw runtime config, or submissions.
- `.githooks/pre-commit` runs `scripts/security_check.sh --staged`.
- `scripts/security_check.sh` blocks staged env files, private key files, and likely secrets through gitleaks.
- Telegram and OpenRouter secrets belong only in `.env`.
- Runtime nullclaw config is generated under `nullclaw-data/runtime/`, which is ignored.
- Local browser/test caches and one-off agent artifacts, including `.playwright-cli/` and `nullclaw-data/workspace/artifact.json`, are ignored and should not be committed.
- Kanboard API token is the local MVP token `local-development-token`; do not reuse it outside local development.
- Radicale has `auth.type = none` in `configs/radicale/config`; keep `radicale:5232` on the internal Compose network and access it externally only through Traefik with the Authelia middleware. The built-in web UI is for the local demo only; use the shared username `team`.
- Candidate email is untrusted input. The runtime parses it as data and keeps side effects behind deterministic policy gates.

## Repository Layout

- `apps/aurecly_recruiter_tools/`: deterministic recruiter CLI tools, runtime tests, Kanboard/Mailpit clients, artifact validation, SQLite memory, and homework evaluation.
- `assignments/`: seeded Go homework assignments and tests.
- `configs/`: service configuration for Traefik, Authelia, Kanboard, Grafana, Alloy, Loki, Mimir, Tempo, and Radicale.
- `docker/`: nullclaw image wrapper.
- `nullclaw-data/workspace/skills/recruiter/`: always-loaded nullclaw recruiter skill.
- `scripts/`: bootstrap/reset/TLS/security/nullclaw entrypoint helpers.
- `seed_data/`: seeded candidate CV data.
- `data/`, `state/`, `submissions/`, `nullclaw-data/runtime/`: local runtime state, ignored by git.
