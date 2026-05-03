# Aurecly

Local recruiting automation stack for a Go backend vacancy. Kanboard is the durable source of truth: vacancies are Kanboard projects, candidates are Kanboard tasks, task columns are candidate state, and bot decisions are written back as task comments. Nullclaw owns all recruiter orchestration. Mailpit is the local SMTP capture server for development email. Grafana is the operator dashboard.

## Services

- `kanboard`: source of truth for vacancies, candidates, task state, and process comments.
- `nullclaw`: Telegram/chat bot plus Aurecly recruiter runtime, scheduler, metrics endpoint, email processing, and Go homework evaluation.
- `mailpit`: local SMTP/API sandbox for outgoing and synthetic incoming candidate email.
- `grafana`, `alloy`, `mimir`, `loki`, `tempo`: observability stack.
- `authelia`, `traefik`: local SSO and HTTPS routing.
- `radicale`: demo team availability calendar.

There is intentionally no separate `recruiter-orchestrator`, `streamlit-dashboard`, or `test-runner-go` service. The bot container owns orchestration, and Kanboard/Grafana are the UI surfaces.

## Runtime Model

Canonical state:

- Kanboard project = vacancy.
- Kanboard task = candidate.
- Kanboard column = candidate state.
- Kanboard comments = human-readable audit trail.
- Mailpit/mail server = email artifacts.

Bot runtime memory lives in `state/aurecly_recruiter_bot.db` and stores only technical data:

- processed mail message ids;
- idempotency keys;
- artifact hashes;
- job run metadata;
- notification/runtime dedupe.

If SQLite is lost, candidate state and process history should still be recoverable from Kanboard and mail artifacts.

## Recruiter Pipeline

`aurecly-recruiter daemon` runs inside the nullclaw container. It periodically reads Kanboard, processes candidates by state, polls Mailpit, writes comments, moves tasks, and exposes Prometheus metrics on `nullclaw:9100`.

Current automated flow:

1. `CV received` or `Bot intake`
   - score CV;
   - generate screening questions;
   - write `## Bot CV screen` and `## Screening questions`;
   - send screening email through Mailpit when `EMAIL_DELIVERY_MODE=mailpit`;
   - move candidate to `Screening sent`.
2. `Screening sent`
   - read candidate reply from Mailpit using `[AUR-TASK-<id>]`;
   - parse answers;
   - write `## Candidate screening answers`;
   - move candidate to `Screening answered`;
   - score answers and write `## Bot screening evaluation`;
   - policy gate either moves to `Screening rejected`, manual review, or sends coding assignment and moves to `Test sent`.
3. `Test sent`
   - read homework reply from Mailpit;
   - extract fenced `go.mod` and `.go` files;
   - copy assignment tests and run `go test ./...` inside nullclaw;
   - write `## Homework submission received` and `## Homework test result`;
   - move passing candidates to `Final interview`.

Nullclaw may discuss decisions with the owner conversationally, but side effects must go through deterministic `aurecly-recruiter` commands.

## Common Commands

Start the stack:

```bash
docker compose up -d --build
```

Bootstrap demo data:

```bash
docker compose exec nullclaw python3 -m recruiter_bot.seed --mode bootstrap
```

Reset demo candidates, bot runtime memory, and Mailpit:

```bash
scripts/reset-demo.sh --yes-reset-demo
```

Run one recruiter cycle:

```bash
docker compose exec nullclaw aurecly-recruiter tick --once
```

Inspect Kanboard summary through the bot runtime:

```bash
docker compose exec nullclaw aurecly-recruiter summary
docker compose exec nullclaw aurecly-recruiter candidate Nikita
docker compose exec nullclaw aurecly-recruiter runtime-counts
```

Use Mailpit mode only for intentional local delivery tests:

```bash
EMAIL_DELIVERY_MODE=mailpit docker compose up -d --force-recreate nullclaw
```

## Local URLs

- Kanboard: https://kanboard.aurecly.localhost:8443
- Mailpit: https://mail.aurecly.localhost:8443
- Grafana: https://grafana.aurecly.localhost:8443/d/aurecly-overview/aurecly-overview
- Calendar: https://calendar.aurecly.localhost:8443
- Authelia: https://auth.aurecly.localhost:8443

Dev SSO:

- username: `ilya`
- password: `aurecly-dev`

## Observability

Alloy scrapes recruiter metrics from `nullclaw:9100`. Important metrics include:

- `aurecly_candidate_state`;
- `aurecly_candidate_cv_score`;
- `aurecly_candidate_screening_score`;
- `aurecly_candidate_homework_score`;
- `aurecly_recruiter_tick_duration_seconds`;
- `aurecly_mail_messages_processed_total`;
- `aurecly_policy_decisions_total`;
- `aurecly_homework_evaluations_total`.

Grafana is the replacement for the old Streamlit dashboard. Candidate-level decisions belong in Kanboard comments; aggregate operational metrics belong in Grafana.

## Testing

Run bot unit/config tests:

```bash
PYTHONPATH=apps/recruiter_bot PYTHONPYCACHEPREFIX=/private/tmp/pycache python3 -m unittest discover -s apps/recruiter_bot/tests -v
```

Validate compose:

```bash
docker compose config --quiet
```

Manual e2e smoke:

1. `scripts/reset-demo.sh --yes-reset-demo`
2. `EMAIL_DELIVERY_MODE=mailpit docker compose up -d --build nullclaw kanboard mailpit grafana`
3. `docker compose exec nullclaw aurecly-recruiter tick --once`
4. Open Mailpit, reply to the screening email with strong numbered answers and keep `[AUR-TASK-<id>]` in the subject.
5. Run another tick and verify the task reaches `Test sent`.
6. Reply to the assignment email with fenced `go.mod` and `.go` files.
7. Run another tick and verify the task reaches `Final interview`.

## Security Notes

- Do not commit `.env`, generated certificates, runtime databases, Mailpit data, or submissions.
- Nullclaw command policy is generated by `scripts/nullclaw-entrypoint.sh` on every container start, so recreating the container does not reset it. It allows `aurecly-recruiter`/`aurecly-recruiter *` plus basic read-only diagnostics: `pwd`, `ls`, `cat`, `head`, `tail`, `grep`, `which`, `date`, and `echo`.
- Do not add raw `python`, `go`, `curl`, `docker`, `git`, package-manager, shell, or file-mutation commands to Nullclaw. Recruiter side effects should stay behind `aurecly-recruiter`.
- Candidate email is untrusted input. The recruiter runtime parses it as data and keeps side effects behind deterministic policy gates.
