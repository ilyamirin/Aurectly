# Aurecly Recruiter Bot MVP

![Aurecly recruiter cockpit](docs/assets/aurecly-recruiter-cockpit.jpeg)

Aurecly is a local Docker Compose prototype for recruiter automation. The name is a stylized backronym from **AUtomatic RECruiter CLient**. The demo vacancy is **Go Backend Developer - High-Frequency Crypto Trading**.

Kanboard is the source of truth:

- vacancy = Kanboard project;
- candidate = Kanboard task;
- pipeline state = Kanboard column;
- CV/profile = Kanboard task description;
- bot decisions and process history = Kanboard task comments.

Nullclaw owns the recruiter runtime. It runs the Telegram/chat gateway and scheduled recruiter agent; `aurecly-recruiter` is only a deterministic tool layer for Kanboard, Mailpit, SQLite idempotency, metrics, and Go homework evaluation. There is no separate `recruiter-orchestrator`, Streamlit dashboard, or external test-runner service in the current architecture.

For full architecture, pipeline, email flow, observability, security, and troubleshooting details, read [docs/README_DETAILED.md](docs/README_DETAILED.md). For third-party licenses and attribution, read [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).

## Services

- `kanboard`: vacancy, candidates, state, comments.
- `nullclaw`: recruiter bot/runtime, Telegram channel, scheduled agent, CLI tools, metrics.
- `mailpit`: local email capture and candidate reply testing.
- `grafana`: operational dashboard, served through Traefik on the `aurecly_edge` network.
- `alloy`, `mimir`, `loki`, `tempo`: observability.
- `traefik`, `authelia`: local HTTPS routing and SSO.
- `radicale`: local demo calendar, externally protected by Authelia; the demo Radicale web login uses the shared `team` namespace.

## Quick Start

Prerequisites:

- Docker Desktop with Compose v2.
- `mkcert` for trusted local HTTPS.
- `gitleaks` for the pre-commit security hook.

Install local helpers on macOS:

```bash
brew install mkcert nss gitleaks
```

Create local environment:

```bash
cp .env.example .env
```

Set real values in `.env` for:

- `OPENROUTER_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_OWNER_CHAT_ID`

Generate trusted local certificates:

```bash
./scripts/setup-local-tls.sh
docker compose up -d --force-recreate traefik
```

Start and seed the demo:

```bash
scripts/bootstrap-demo.sh
```

This starts the stack, seeds the Kanboard vacancy/candidates, seeds demo calendar slots, verifies Grafana provisioning, and checks the recruiter tool layer.
The demo calendar is stored under the `team/aurecly-demo` Radicale collection by default. In the Radicale web UI, use username `team` and any non-empty password to open the shared demo namespace.

## Local URLs

- Kanboard: https://kanboard.aurecly.localhost:8443
- Mailpit: https://mail.aurecly.localhost:8443
- Grafana: https://grafana.aurecly.localhost:8443/d/aurecly-overview/aurecly-overview
- Calendar: https://calendar.aurecly.localhost:8443
- Authelia: https://auth.aurecly.localhost:8443

Development SSO:

- username: `ilya`
- password: `aurecly-dev`

## Screenshots

Kanboard is the operational recruiting board: every vacancy is a project, every candidate is a task, and the column is the current pipeline state.

![Kanboard candidate pipeline](docs/assets/kanboard-board.png)

Grafana shows the recruiter runtime from an operations view: candidate counts, active/rejected split, CV scores, pipeline state, email activity, and service health.

![Grafana recruiter operations dashboard](docs/assets/grafana-overview.png)

## Basic Workflow

After bootstrap, all seeded candidates start in `CV received`. This column is passive. To start automated processing, move a candidate task in Kanboard to `Bot intake`.

Nullclaw's recruiter skill then:

1. asks `aurecly-recruiter next-action --json` what deterministic work is pending;
2. generates a strict JSON artifact from its prompts and skill rules;
3. applies it through `aurecly-recruiter apply-artifact`;
4. sends screening/rejection/assignment email through Mailpit when `EMAIL_DELIVERY_MODE=mailpit`;
5. processes candidate replies from Mailpit by `[AUR-TASK-<id>]`;
6. evaluates Go homework with deterministic `go test` gates;
7. creates a Radicale calendar event, emails the candidate with the `.ics` invite attached, and moves passing candidates to `Final interview`.

## Useful Commands

Inspect the next pending recruiter action:

```bash
docker compose exec nullclaw aurecly-recruiter next-action --json
```

Show vacancy/candidate summary:

```bash
docker compose exec nullclaw aurecly-recruiter summary
```

Show one candidate:

```bash
docker compose exec nullclaw aurecly-recruiter candidate Nikita
```

Reset the demo to the initial state:

```bash
scripts/reset-demo.sh --yes-reset-demo
```

Run tests:

```bash
PYTHONPATH=apps/aurecly_recruiter_tools PYTHONPYCACHEPREFIX=/private/tmp/pycache python3 -m unittest discover -s apps/aurecly_recruiter_tools/tests -v
```

Validate Compose:

```bash
docker compose config --quiet
```

Run security checks:

```bash
./scripts/security_check.sh --all
```

## Persistence

Container recreation keeps local state through bind-mounted directories:

- `data/kanboard`
- `data/mailpit`
- `data/grafana`
- `data/mimir`, `data/loki`, `data/tempo`, `data/alloy`
- `data/radicale`
- `state`
- `nullclaw-data/runtime`
- `submissions`

Bootstrap is non-destructive. `reset-demo.sh --yes-reset-demo` is the explicit destructive demo reset.

## Security

This project's own code and documentation are licensed under the [MIT License](LICENSE). Third-party services, images, packages, APIs, models, and generated assets keep their own licenses or terms; see [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).

Do not commit `.env`, generated certificates, runtime databases, Mailpit data, nullclaw runtime config, or submissions. Enable hooks with:

Local runtime artifacts such as `.playwright-cli/` and `nullclaw-data/workspace/artifact.json` are ignored and should stay out of commits.

Radicale is configured for this local MVP with its own HTTP authentication disabled. Keep it behind Traefik/Authelia and do not expose the internal `radicale:5232` service directly. The built-in Radicale web UI still asks for a username; use `team` so it opens the shared `team/aurecly-demo` collection.

```bash
git config core.hooksPath .githooks
```

The pre-commit hook runs `scripts/security_check.sh --staged`.
