# FlowMiner

**The depth of Celonis, the self-host freedom of open source, without
the open-core paywall or the six-figure non-cancelable contract.**

FlowMiner is a complete, self-hostable process mining platform —
process discovery, conformance, simulation, object-centric mining, and
a data-grounded AI assistant — under a permissive MIT licence, that
runs on a 4GB VPS you control. Upload an event log, get an interactive
process map, drill into bottlenecks and variants, and ask an AI
assistant about your process in plain English.

> **Status:** actively developed, pre-1.0. API is mostly stable, UI
> is still evolving. Issues and PRs welcome.

## Why FlowMiner

FlowMiner does process discovery, conformance, simulation, OCEL 2.0
object-centric mining and AI chat over your data. You host it yourself, it
is free, and there is no paid edition. The full comparison, with what
FlowMiner can't do, is in [`docs/why-flowminer.md`](./docs/why-flowminer.md).

---

## Features

**Process mining**
- Directly-follows graph, inductive miner, heuristic miner,
  alpha miner
- Variant explorer with happy-path comparison
- Bottleneck + rework + conformance analysis
- Discrete-event simulation (Simod-style) for what-if scenarios
- Dotted chart, process spectrum, social network, four-eyes
- Animated process replay
- OCEL 2.0 object-centric process mining (OC-DFG, OC-Petri-net,
  object lifecycle, state-aware OCPM, cross-object improvement reports)
- Case clustering, declare-rule discovery, log skeleton,
  feature export, agent mining

**AI, grounded in your data**
- Floating Ask-AI chat panel scoped to the current log
- Tool-use mode: the LLM calls backend tools and renders charts
  or filter proposals inline in the chat
- Extraction Copilot — conversational helper that writes the SQL to
  turn raw source-system tables into a clean event log
- OCPM improvement narrative tuned against real findings (with
  resource-type detection and legitimate-wait reclassification
  so it doesn't tell you to "cut inventory dwell in half")
- Provider-agnostic — works with OpenRouter, Anthropic, OpenAI,
  Ollama, or the built-in null provider for demos
- Model Context Protocol (MCP) server so Claude Desktop / Cursor
  / Zed can query your FlowMiner instance as a tool

**Collaboration**
- Projects with role-based access (admin / analyst / viewer)
- Annotations, case tags, dashboards, scheduled PDF reports
- Audit log of every mutation
- JWT auth with token revocation
- Optional SSO (OpenID Connect)

**Operational**
- Postgres + Redis + Celery worker + beat scheduler
- Connectors: CSV, XES, OCEL 2.0, REST API, SQL databases,
  Jira, GitHub, Zendesk, Odoo
- Pseudonymisation + per-role raw-data gating + full audit log
- Full project export/import (JSON manifest); analysis export to
  CSV / Excel / BPMN
- Scheduled ingestion + alerting
- Data-quality + timestamp-repair tools

---

## Quick start

Requirements: Docker Engine 20.10+ with the `docker compose` V2
plugin (not the legacy `docker-compose` Python package).

```bash
# 1. Clone
git clone https://github.com/flowminer-stack/flowminer.git
cd flowminer

# 2. Generate a .env with strong secrets
make init-env
# (Or run `./scripts/init-env.sh` directly. The script generates
#  SECRET_KEY, POSTGRES_PASSWORD, REDIS_PASSWORD, and a Fernet
#  FLOWMINER_ENCRYPTION_KEY. It also writes COMPOSE_FILE, so plain
#  `docker compose` commands publish the UI on port 3000 like
#  `make up` does. Everything else is left at template defaults for
#  you to fill in.)

# 3. Start the full stack and wait until it's ready
make up
# (`make up` runs `make localhost` then `make wait`. The wait step
#  polls /health/ready until DB + Redis report healthy — usually
#  30-90s on a cold first build, near-instant on subsequent boots.)

# 4. Open the UI
open http://localhost:3000
```

**First run:**

1. Open `http://localhost:3000`. A new install asks you to create the
   first account, which becomes the admin. After that, registration is
   closed: invite people from Settings > Security > Users, or open
   registration there. `ALLOW_REGISTRATION` in `.env` decides instead
   when set (see `.env.example`). On a server the internet can reach,
   set it to `false` and use the bootstrap admin settings, or register
   right after the first start.
2. Log in, create a project, upload `docs/examples/running-example.csv`.
3. Map columns (Case ID / Activity / Timestamp) — FlowMiner will
   auto-detect for standard formats.
4. Explore the process map.

> **Deploying behind a reverse proxy / Dokploy / Traefik?** Run
> `make init-env proxy=1` (it writes `COMPOSE_FILE=docker-compose.yml`)
> and start with `docker compose up -d --wait`. The bare
> `docker-compose.yml` keeps the SPA off any host port and lets your
> proxy route traffic to the `frontend` container (port 8080) over the
> Docker network.

**Want the AI features?** After logging in as an admin, go to
`Settings → AI` and paste an OpenRouter / Anthropic / OpenAI key.
Keys are encrypted at rest with the server-side encryption key.

### Ops CLI

For routine user management — promoting an admin, resetting a
forgotten password, unlocking an account — FlowMiner ships a small
typed CLI inside the backend container. No raw SQL needed.

```bash
docker compose exec backend python -m app.cli user list
docker compose exec backend python -m app.cli user promote --email alice@corp.com
docker compose exec backend python -m app.cli user demote  --email alice@corp.com
docker compose exec backend python -m app.cli user reset-password --email alice@corp.com
```

`reset-password` without `--password` generates a strong random one
and prints it once at the end — copy it immediately. Run
`docker compose exec backend python -m app.cli --help` to see every
command (also covers `activate` / `deactivate`).

---

## Upgrading

Check out the release you want, then run `make upgrade`:

```bash
git fetch --tags
git checkout v0.5.0      # docker-compose.yml names the images of its release
make upgrade
```

`make upgrade` runs `scripts/upgrade.sh`, which:

1. takes a backup with `make backup` while the old version still runs
   (`make upgrade backup=0` skips it);
2. pulls the new images (`make upgrade build=1` builds them from your
   checkout instead);
3. recreates the containers and waits until every service is healthy.
   The backend applies database migrations when it starts;
4. checks that the UI answers on its port and runs `make doctor`.

If `.env` pins `FLOWMINER_VERSION`, change it to the new tag first. A pin
wins over the version `docker-compose.yml` names.

The plain commands work as well:

```bash
docker compose pull
docker compose up -d
```

They keep the UI on its host port only when `.env` has a `COMPOSE_FILE`
line. `make init-env` writes one; older `.env` files don't have it.

**Changes in v0.3.0 that need an action or a look.**

- **Connectors.** One migration runs on upgrade. Each connector now keeps
  one event log that every sync refreshes. New connectors have no schedule
  until you set one, and schedules under 5 minutes are refused. After you
  change a connector's server, port or database, enter its password again.

**Changes in v0.2.0 that need an action or a look.**

- **Reverse proxy.** The frontend container runs as a non-root user and
  now listens on port 8080 (it was 80). Point your proxy's upstream for
  `frontend` at 8080. In Dokploy, change the container port of the
  domain. `docker-compose.localhost.yml` and the demo override already
  map the host port to 8080.
- **Workers.** `docker compose up -d` starts three Celery workers
  (`worker`, `worker-scheduled`, `worker-heavy`), one per queue, so a long
  job can't hold up uploads. A custom compose file that still starts one
  worker without `--queues` leaves uploads waiting. Copy the three worker
  services from `docker-compose.yml`.
- **API processes and memory.** The backend now runs two processes
  (`WEB_CONCURRENCY=2`) and its memory limit is 4 GiB. Every service has a
  memory limit, a read-only root filesystem and no extra capabilities.
  `docs/ops/memory.md` shows how to tell an out-of-memory kill from a crash.
- **Building from source.** `docker-compose.build.yml` tags your build
  `:local` instead of the release tag. `make prod`, `make dev` and
  `make upgrade build=1` add it for you.

**Installs set up before `.env` had a `COMPOSE_FILE` line** (v0.1.1 and
earlier). There, `docker compose up -d` recreates the frontend without
its host port and the browser gets "connection refused" until you run
`make up`. `make upgrade` adds the line for you, based on whether the
running frontend publishes a port. To add it by hand, put these two lines
in `.env`:

```bash
COMPOSE_PATH_SEPARATOR=:
COMPOSE_FILE=docker-compose.yml:docker-compose.localhost.yml
```

Behind a reverse proxy, use `COMPOSE_FILE=docker-compose.yml` instead.
Those older `.env` files also set `ENV=development`, which puts exception
text in error responses and password-reset tokens in the backend log.
Change it to `ENV=production` (`make upgrade` reminds you).

**Going back.** Database migrations only move forward. To return to the
previous release, check out its tag, restore the backup `make upgrade`
took (see [`docs/BACKUP.md`](./docs/BACKUP.md)), then run
`make upgrade backup=0`.

---

## Development

Dev mode bind-mounts the source trees into the containers and runs
uvicorn + Vite with hot-reload:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up
```

Edits under `./backend` and `./frontend` apply immediately.

For more detail — how to add a new analysis, how to add a new AI
tool, code style, testing — see [`CONTRIBUTING.md`](./CONTRIBUTING.md).

---

## Architecture

```
┌────────────────────┐     ┌────────────────────────┐
│  React SPA (Vite)  │────▶│  FastAPI backend       │
│  Tailwind + Zustand│     │  (uvicorn)             │
└────────┬───────────┘     └──────┬─────────────────┘
         │                        │
         ▼                        ▼
     nginx SPA                 PostgreSQL 16
     (static bundle)           (primary store)
                                  │
                                  ▼
                            Celery worker ◀── Redis (broker)
                                  │
                                  ▼
                            Celery beat
```

**Backend stack**

- FastAPI 0.135 + uvicorn
- SQLAlchemy 2 (async) + Alembic migrations
- A Rust extension (`backend/rust_accel`, PyO3) for the process mining
  algorithms: discovery, conformance, OCEL, XES
- Celery + Redis for background work
- Fernet-based symmetric encryption for secrets at rest
- Pluggable LLM layer (anthropic / openai / openrouter / ollama /
  null) with streaming + tool-use

**Frontend stack**

- React 18 + TypeScript strict mode
- Vite 5, Tailwind CSS
- Zustand for global state, React Router for routing
- Cytoscape.js for process map rendering
- Recharts for charts

**Data flow**

Event log upload → parsed into pandas DataFrame → column mapping →
cached in Redis keyed by event-log ID → mining endpoints pull from
the cache → React SPA renders results.

---

## Documentation

- [`CONTRIBUTING.md`](./CONTRIBUTING.md) — how to set up, build, test,
  and add features
- [`SECURITY.md`](./SECURITY.md) — security model, secret handling,
  how to report vulnerabilities
- [`CODE_OF_CONDUCT.md`](./CODE_OF_CONDUCT.md)
- [`docs/guides/mcp-claude-desktop.md`](./docs/guides/mcp-claude-desktop.md) —
  connect Claude Desktop to FlowMiner via MCP
- [`docs/examples/`](./docs/examples/) — sample event logs
- [`docs/roadmap/`](./docs/roadmap/) — open planning notes

---

## License

FlowMiner's own code is MIT. See [`LICENSE`](./LICENSE).

The Docker images don't include [pm4py](https://github.com/process-intelligence-solutions/pm4py)
(AGPL-3.0). The test suite installs it from `backend/requirements-dev.txt`
and checks FlowMiner's own algorithms against it. Parts of the Inductive
Miner still derive from pm4py and are due to be rewritten; see
[`docs/why-flowminer.md`](./docs/why-flowminer.md#1-one-edition-under-mit).

Third-party Rust crates in the extension whose licenses ask for attribution
are listed in [`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md).
