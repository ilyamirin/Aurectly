# Aurecly Recruiter Bot MVP

Local prototype for recruiter automation with Kanboard as persistent memory, Mailpit test email, Authelia SSO, nullclaw skills, Streamlit dashboard, CalDAV scheduling, sandboxed Go test evaluation, and Grafana observability.

## Quick Start

```sh
cp .env.example .env
# Fill OPENROUTER_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_OWNER_CHAT_ID and local secrets.
docker compose config
docker compose up -d --build
docker compose exec recruiter-orchestrator python -m recruiter.seed
```

Local URLs through Traefik:

- Kanboard: https://kanboard.aurecly.localhost:8443
- Dashboard: https://dashboard.aurecly.localhost:8443
- Mailpit: https://mail.aurecly.localhost:8443
- Grafana: https://grafana.aurecly.localhost:8443
- Authelia: https://auth.aurecly.localhost:8443
- Calendar: https://calendar.aurecly.localhost:8443

Dev SSO login: `ilya` / `aurecly-dev`.

The first implementation intentionally keeps Kanboard as the durable system of record. The Python worker is idempotent orchestration glue; recruiting reasoning is captured in nullclaw workspace skills.

The nullclaw service is built from the local pinned source checkout at `/Users/ilyagmirin/PycharmProjects/coding-agents-comparison/.agents/nullclaw` revision `362e93f`; the project mounts only skills and runtime data, and does not modify bot source code.

## Verification

```sh
PYTHONPATH=apps/orchestrator python3 -m unittest discover -s apps/orchestrator/tests -v
docker compose config
./scripts/security_check.sh --all
```
