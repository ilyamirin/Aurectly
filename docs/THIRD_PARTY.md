# Third-Party Software And Licensing

This document records the main third-party services, tools, images, APIs, and direct Python packages used by the Aurecly MVP. It is an engineering compliance note, not legal advice.

The Aurecly project code and documentation are licensed under the MIT License in [LICENSE](../LICENSE). Third-party software keeps its own license or terms. The Aurecly MIT license does not relicense any dependency, container image, SaaS API, model, generated asset, or upstream project.

## Current Usage Posture

- The project runs third-party services mostly as unmodified Docker images.
- The repository contains configuration, Docker Compose wiring, seed/demo data, and local recruiter runtime code.
- We do not vendor or modify Grafana, Loki, Tempo, Mimir, Kanboard, Traefik, Authelia, Mailpit, Radicale, Nullclaw, Go, Python, or OpenTelemetry source code.
- Copyleft services are used as local, unmodified services in this MVP. If we later modify or redistribute those services or offer a network service based on modified versions, we must re-check the relevant GPL/AGPL obligations.
- SaaS/model integrations such as OpenRouter, Telegram, and Replicate are governed by their service terms, not open-source software licenses.

## Runtime Services

| Component | Project usage | License / terms | Notes |
| --- | --- | --- | --- |
| [Nullclaw](https://github.com/nullclaw/nullclaw) | Base bot/gateway runtime image, extended by `docker/nullclaw.Dockerfile` | [MIT](https://github.com/nullclaw/nullclaw) | We add recruiter code and config around it. Runtime config is generated under `nullclaw-data/runtime/` and ignored. |
| [Kanboard](https://github.com/kanboard/kanboard) | Source of truth for vacancy/candidates/tasks/comments | [MIT](https://github.com/kanboard/kanboard) | Used through the official Docker image and JSON-RPC API; no source modifications. |
| [Traefik](https://github.com/traefik/traefik) | Local reverse proxy and TLS router | [MIT](https://github.com/traefik/traefik) | Used as an unmodified image with local config. |
| [Authelia](https://github.com/authelia/authelia) | Local SSO/forward-auth | [Apache-2.0](https://github.com/authelia/authelia) | Used as an unmodified image with local config. |
| [Mailpit](https://github.com/axllent/mailpit) | Local SMTP/API email capture | [MIT](https://github.com/axllent/mailpit) | Used for development email only; no live SMTP delivery in this MVP. |
| [Radicale](https://github.com/Kozea/Radicale) via [tomsquest/docker-radicale](https://github.com/tomsquest/docker-radicale) | Local CalDAV calendar for demo interview availability | Radicale: [GPL-3.0](https://github.com/Kozea/Radicale); docker image wrapper has its own upstream license | Used as an unmodified service. The local MVP disables Radicale's own HTTP auth and relies on Traefik/Authelia for external access. If modified/distributed, re-check GPL obligations. |
| [Grafana](https://github.com/grafana/grafana) | Operator dashboard | [AGPL-3.0-only](https://github.com/grafana/grafana) | Used as an unmodified image with provisioned dashboards. AGPL obligations matter if modifying/redistributing/offering modified Grafana. |
| [Grafana Loki](https://github.com/grafana/loki) | Log storage/query backend | [AGPL-3.0-only](https://github.com/grafana/loki) | Used as an unmodified image. |
| [Grafana Tempo](https://github.com/grafana/tempo) | Trace storage/query backend | [AGPL-3.0](https://github.com/grafana/tempo) | Used as an unmodified image. |
| [Grafana Mimir](https://github.com/grafana/mimir) | Prometheus-compatible metrics storage | [AGPL-3.0-only](https://github.com/grafana/mimir) | Used as an unmodified image. |
| [Grafana Alloy](https://github.com/grafana/alloy) | Metrics/logs/traces collector | [Apache-2.0](https://github.com/grafana/alloy) | Used as an unmodified image with local pipeline config. |

Grafana Labs documents that core OSS projects such as Grafana, Loki, and Tempo moved to AGPLv3, while agents and some libraries remain Apache-licensed; see [Grafana licensing](https://grafana.com/licensing/). Mimir is also documented by Grafana as AGPLv3 on its [OSS page](https://grafana.com/oss/mimir/).

## Direct Python Dependencies

| Package | Project usage | License / source |
| --- | --- | --- |
| [requests](https://github.com/psf/requests) | Kanboard, Mailpit, Radicale HTTP clients | [Apache-2.0](https://github.com/psf/requests) |
| [opentelemetry-api](https://github.com/open-telemetry/opentelemetry-python) | Optional tracing API | [Apache-2.0](https://github.com/open-telemetry/opentelemetry-python) |
| [opentelemetry-sdk](https://github.com/open-telemetry/opentelemetry-python) | Optional tracing SDK | [Apache-2.0](https://github.com/open-telemetry/opentelemetry-python) |
| [opentelemetry-exporter-otlp-proto-http](https://github.com/open-telemetry/opentelemetry-python) | Optional OTLP HTTP trace exporter | [Apache-2.0](https://github.com/open-telemetry/opentelemetry-python) |

## Toolchain And Local Development Tools

| Tool | Project usage | License / terms |
| --- | --- | --- |
| [Docker Compose](https://github.com/docker/compose) | Local orchestration | Apache-2.0 in upstream project metadata |
| [Alpine Linux packages](https://www.alpinelinux.org/) | Runtime packages in `docker/nullclaw.Dockerfile` | Individual package licenses apply |
| [Go](https://go.dev/project/) | Homework evaluation via `go test ./...` | BSD-style license |
| [Python](https://www.python.org/psf/summary/) | Recruiter runtime | PSF License stack |
| [mkcert](https://github.com/FiloSottile/mkcert) | Trusted local certificates | BSD-3-Clause |
| [gitleaks](https://github.com/gitleaks/gitleaks) | Secret scanning in hooks | MIT |

## External APIs And Models

| Integration | Project usage | Terms / notes |
| --- | --- | --- |
| [OpenRouter](https://openrouter.ai/terms) | LLM routing/provider API configured through `.env` | Governed by OpenRouter terms and the selected model/provider terms. |
| [Qwen3.6 Plus on OpenRouter](https://openrouter.ai/qwen/qwen3.6-plus) | Default model id `qwen/qwen3.6-plus` via `openrouter/qwen/qwen3.6-plus` in nullclaw config | Model availability, pricing, and provider terms are external to this repo. |
| [Telegram Bot API](https://core.telegram.org/bots/api) | Owner chat interface for nullclaw | Governed by Telegram Bot API documentation and [Bot Platform Developer Terms](https://telegram.org/tos/bot-developers). |
| [Replicate](https://replicate.com/terms) | The README hero image was supplied as a Replicate-generated artifact by the project owner | Replicate outputs and underlying model use are governed by Replicate and model terms. The image is included as project documentation artwork; do not treat it as a third-party software dependency. |

## Compliance Notes For This MVP

- Keep third-party license names and links in documentation when adding or removing services.
- Keep `.env`, API keys, Telegram tokens, generated certificates, service data, runtime DBs, and nullclaw runtime config out of git.
- Do not copy source code from AGPL/GPL projects into this repository without a deliberate license review.
- Do not modify AGPL/GPL service images unless we are ready to comply with source-offer and network-use obligations.
- Configuration changes such as disabling Radicale Basic Auth do not change Radicale's GPL license posture, but they do change the deployment security model; keep the service internal and externally gated by Authelia.
- Docker routing labels, ignored runtime artifacts, and local cache directories such as `.playwright-cli/` are deployment/development hygiene changes; they do not alter the project MIT license or third-party license obligations by themselves.
- If this project is distributed outside local development, include this third-party notice file and re-run a dependency/license review against the exact image digests and package lock state.
