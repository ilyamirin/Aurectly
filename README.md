# Aurecly Recruiter Bot MVP

Aurecly is a local Docker Compose prototype for automating recruiter workflows.
Kanboard is the durable source of truth: vacancies are Kanboard projects, candidates are Kanboard tasks, and bot decisions are written back as task comments. Email is simulated through Mailpit, browser access is protected by Authelia SSO through Traefik, and the operator dashboard is built with Streamlit.

The current demo vacancy is `Go Backend Developer - High-Frequency Crypto Trading`.
Seed data includes five fictional candidates with LinkedIn-style CVs, different fit levels, and explicit keywords for screening-question generation.

## Architecture

Main services:

- `traefik`: local HTTPS reverse proxy for all browser-facing services.
- `authelia`: SSO gate in front of Kanboard, Mailpit, Grafana, dashboard, and calendar.
- `kanboard`: task tracker and long-term bot memory.
- `mailpit`: local SMTP and web UI for test emails.
- `recruiter-orchestrator`: Python worker for deterministic polling, seeding, side effects, and pipeline state.
- `streamlit-dashboard`: read-only recruiter cockpit for candidate/pipeline status.
- `nullclaw`: bot brain container; project code adds skills only, not bot source changes.
- `radicale`: local CalDAV calendar for interview scheduling.
- `test-runner-go`: isolated Go assignment evaluation worker.
- `grafana`, `alloy`, `mimir`, `loki`, `tempo`: local observability stack.

Important persistence:

- `data/`: service databases and local certificates; ignored by git.
- `state/`: orchestrator/dashboard state; ignored by git.
- `submissions/`: local candidate test submissions; ignored by git.
- `seed_data/candidates.json`: canonical demo candidate profiles committed to git.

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
docker compose up -d --build
docker compose exec recruiter-orchestrator python -m recruiter.seed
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

Seed the local demo:

```sh
docker compose exec recruiter-orchestrator python -m recruiter.seed
```

The seed command is idempotent and can be run multiple times. It:

- creates or updates the Kanboard project for the HFT Go vacancy;
- creates the recruiting pipeline columns;
- removes empty default Kanboard columns;
- orders the pipeline columns;
- adds the SSO user `ilya` to the project as `project-manager`;
- assigns the project and candidate tasks to `ilya`;
- creates or updates one task per candidate;
- overwrites each task description with the canonical LinkedIn-style CV from `seed_data/candidates.json`;
- removes old seed-origin comments starting with `## Candidate CV`.

Comments are intentionally reserved for runtime process history: bot decisions, generated questions, sent emails, parsed replies, scores, test-assignment events, sandbox results, rejections, and interview scheduling.

## Using the Prototype

1. Open the dashboard:

```text
https://dashboard.aurecly.localhost:8443
```

2. Log in through Authelia with `ilya` / `aurecly-dev`.
3. Review candidate states, scores, generated data, last emails, and activity.
4. Open Kanboard from the dashboard link to inspect the source-of-truth project and candidate tasks.
5. Open Mailpit to inspect local outbound email.
6. Open Grafana to inspect logs, metrics, and traces.

Kanboard task descriptions contain the seeded CVs. Kanboard comments should contain only process events created after the bot starts working with a candidate.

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
docker compose exec recruiter-orchestrator python -m recruiter.seed
```

View service status:

```sh
docker compose ps
```

View logs:

```sh
docker compose logs -f recruiter-orchestrator
docker compose logs -f traefik
docker compose logs -f kanboard
```

Recreate only Traefik after TLS changes:

```sh
docker compose up -d --force-recreate traefik
```

## Configuration

Copy `.env.example` to `.env` and adjust values:

- `OPENROUTER_API_KEY`: API key for OpenRouter.
- `NULLCLAW_MODEL`: model name, currently `openrouter/qwen/qwen3.6-plus`.
- `TELEGRAM_BOT_TOKEN`: bot token for owner notifications.
- `TELEGRAM_OWNER_CHAT_ID`: owner chat ID for Telegram notifications.
- `KANBOARD_API_TOKEN`: Kanboard JSON-RPC API token.
- `TRAEFIK_TLS_PORT`: local HTTPS port, default `8443`.
- `*_HOST`: local hostnames used by Traefik routers.

Do not commit `.env`, generated certificates, service databases, runtime state, or submissions. The repository has pre-commit checks for common secret leaks.

## Development Notes

Recruiting logic is split intentionally:

- Kanboard stores durable vacancy/candidate state.
- The Python orchestrator handles deterministic workflow steps, retries, and integrations.
- nullclaw/openclaw is used through mounted workspace skills under `nullclaw-data/workspace/skills/`; bot source code is not modified.
- Streamlit reads orchestrator state and links back to the source-of-truth services.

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
```

Expected:

- `tasks` is `5`;
- `seed_comments` is `0`;
- Kanboard shows the HFT Go vacancy project under user `ilya`;
- each candidate task has a detailed CV in the task description.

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
docker compose exec recruiter-orchestrator python -m recruiter.seed
```

The seed command adds `ilya` to the demo project and assigns the candidate tasks.

### Kanboard Shows Default Columns

Run seed again. It removes empty default Kanboard columns and reorders the recruiting pipeline.

### Mail Is Not Visible

Open Mailpit:

```text
https://mail.aurecly.localhost:8443
```

The prototype uses Mailpit SMTP/API for local email, not a real inbox.

### Telegram Notifications Do Not Arrive

Check `.env`:

- `TELEGRAM_BOT_TOKEN` must be real.
- `TELEGRAM_OWNER_CHAT_ID` must point to the owner chat.
- Placeholder values are intentionally ignored by the notifier.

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
