# Stability audit (Track 5), 2026-12-15

Branch `feat/dashboard-overhaul` at 1a3bf09, images `dev-overhaul`. All destructive
tests ran on private compose stacks (`fmstab` on port 3100, `fmci` on 3150, `fmupg`
on 3250, `fmrst` on 3360). The shared port-3000 stack was only read (`docker
inspect`). Every extra stack and its volumes were removed at the end.

Scripts used here live in `scripts/stability/`. Strict-xfail tests for the findings
that a unit test can show are in `backend/tests/audit/test_stability_findings.py`.

## Summary

30 findings: 0 critical, 9 high, 14 medium, 7 low. Three of them (S-001, S-002,
S-004) are fixed by this track's code changes; the rest are open.

The pattern behind most of the high ones: the API runs as one uvicorn process, and
several kinds of work hold its event loop or its CPU far longer than a request
should (a slow LLM call, a conformance alignment, a lost Celery task that nobody
notices). When that process restarts, the frontend signs users out. Fixing S-015,
S-012 and S-023 would remove most of the user-visible damage seen in this audit.

| Id | Sev | Area | One line |
|---|---|---|---|
| S-001 | high (fixed) | build | Backend dependencies were unpinned; fresh builds drifted |
| S-002 | medium (fixed) | CI | CI tested other versions than the image, and never built and ran the image end to end |
| S-003 | medium | build | Base images are old or end-of-life and not digest-pinned; no update bot |
| S-004 | low (fixed) | build | Rust toolchain was a floating "stable" |
| S-005 | low | build | `make setup`, the PR template and `sentry-sdk[fastapi]` still point at the unpinned file or a gone extra |
| S-006 | high | upgrade | The documented upgrade command drops the UI's host port |
| S-007 | medium | upgrade | `alembic downgrade` fails below a2b3c4d5e6f7 on every install |
| S-008 | medium | install | `make wait` / `make up` poll port 3000 whatever `.env` says |
| S-009 | medium | backup | `make restore-test` fails 2 runs in 5 on a race and hides pg_restore errors |
| S-010 | high | backup | Restoring with another encryption key passes every check and silently breaks all stored secrets |
| S-011 | medium | load | One API process: throughput tops out near 50 req/s and `/health` slows 17x at 50 users |
| S-012 | high | load | Heavy analyses outlive their request: sepsis conformance ran over 11 min after its 504 |
| S-013 | high | jobs | Monthly drift windows never build on pandas 2.x, so drift is never found on long logs |
| S-014 | medium | jobs | The nightly drift job adds a duplicate inbox task every night |
| S-015 | high | failure | A slow LLM freezes the whole API: every endpoint waited 44 s behind one request |
| S-016 | medium | failure | An unreachable LLM is reported as "No LLM provider is configured" |
| S-017 | medium | failure | nginx re-resolves `backend` per request with a 30 s DNS timeout: 502s under load |
| S-018 | high | failure | A worker killed mid-task leaves the upload "processing" forever |
| S-019 | high | failure | Redis down: login returns 500 and logged-out tokens work again |
| S-020 | low | jobs | Uploads and every scheduled job share one queue with 2 slots and a 1 h limit |
| S-021 | low | failure | 500 responses carry raw exception text because `make init-env` sets ENV=development |
| S-022 | medium | failure | A full upload disk leaves partial files behind and never frees the space |
| S-023 | high | frontend | Any failed `/auth/me` (502, 500, timeout) signs the user out |
| S-024 | medium | load | An OOM kill drops every in-flight request and leaves no trace after restart |
| S-025 | medium | frontend | The dashboard WebSocket never reconnects |
| S-026 | medium | frontend | After an upgrade, open tabs break on navigation and "Try Again" can't fix it; assets have no cache headers or gzip |
| S-027 | medium | frontend | The error screen follows the user to every other page; public routes have no boundary |
| S-028 | low | frontend | Session expiry: silent jump to /login, then to /projects instead of the page |
| S-029 | low | api | `GET /event-logs/{ocel}/preview` returns 500 (NameError) |
| S-030 | low | frontend | The template dialog's log list goes stale while the worker processes an upload |

## 1. Dependency lock (delivered)

### What changed

- `backend/requirements.lock`: all 150 packages, direct and transitive, with hashes.
  It was resolved by `uv pip compile` with the `pip freeze` of the `dev-overhaul`
  image (the one the end-to-end tests passed on) as constraints. maturin is fed in on
  stdin so the build tool is locked too. setuptools is held at 65.5.0, the version in
  that image (pm4py depends on it; a newer one might drop `pkg_resources`).
- `backend/Dockerfile` installs the lock with `pip install --require-hashes --no-deps`
  and runs `pip check`. maturin comes from the lock, cargo runs with `--locked`, and
  the Rust toolchain is pinned to 1.100.1 (read from the `.so` of the tested image).
- `Makefile`: `make lock-backend` (keeps existing pins; `upgrade=1` or
  `package=<name>` to move), `make lock-check` (fails if stale, or if arm64 would
  resolve differently from amd64; it doesn't today).
- `backend/requirements.txt` header explains the two files.
- `.github/workflows/deps-upgrade.yml`: weekly `make lock-backend upgrade=1`, then the
  full suite, `alembic upgrade head` + `alembic check` on Postgres 16.6 and an import of
  the API, worker and MCP server, then a PR with a before/after version table.

### Proof

- `docker build` from this worktree as `flowminer-backend:stab-lock`: `pip check`
  printed "No broken requirements found", and its `pip freeze` is identical to the
  `dev-overhaul` image's (diff empty apart from the locally built `flowminer-accel`).
- Backend suite inside that image (tests mounted read-only): 313 tests, 0 failures,
  0 errors, 8 skipped (the 2 extra skips need BPIC and OCEL example files at paths the
  image doesn't have).
- A fresh clone, `init-env`, `FLOWMINER_VERSION` set to the locked build, `docker
  compose up --no-build`, then `scripts/stability/e2e/e2e_smoke.mjs` and
  `scripts/stability/mcp_smoke.py`: all 8 browser steps and the MCP call passed
  (stack `fmci`).
- A dry run of the weekly upgrade today would move numpy 2.2.6 to 2.4.6, scipy 1.13.1
  to 1.17.1, setuptools to 84.2.1, add `future`, and **downgrade** lingam 1.13.0 to
  1.12.2 and pygam 0.12.0 to 0.8.0. That is why the job opens a PR for a person to
  read instead of merging.

### S-001 (high, fixed). Backend dependencies were unpinned

Where: `backend/requirements.txt`, `backend/Dockerfile:48-49` before this change.
What happened: three fresh builds broke in one session (SQLAlchemy 2.1, FastAPI, mcp 2.x).
Fix: the lock above. Size S. Done in 6c19b59.

### S-003 (medium). Base images are old or end-of-life, none pinned by digest

| Image | Where | State on 2026-12-15 |
|---|---|---|
| `node:20.18-alpine` | `frontend/Dockerfile:15`, CI `node-version: 20` | Node 20 reached end of life in April 2026 |
| `nginx:1.27-alpine` | `frontend/Dockerfile:41` | 1.27 was a mainline branch; it gets no fixes now |
| `python:3.11.10-slim-bookworm` | `backend/Dockerfile:17,61` | Patch tag from September 2024. Docker stops rebuilding old patch tags, so the Debian packages in it are frozen too |
| `postgres:16.6-alpine` | `docker-compose.yml`, CI | 16.6 is from November 2024; later 16.x releases carry security fixes |
| `redis:7.4-alpine` | `docker-compose.yml` | Floats within 7.4: patched, but not reproducible |

The frontend lockfile itself is fine: `package-lock.json` is lockfileVersion 3,
`npm ci` installs 257 packages from it without changes, `tsc`, the build and the
token check pass, and both CI and the Dockerfile use `npm ci`. `package.json` has
no `engines` field and still says version 0.1.0.

There is no `.github/dependabot.yml` or Renovate config, so nothing proposes base
image, npm or GitHub Actions updates. (That file is outside this track's files.)

Fix: move to `node:22-alpine` (or 24), `nginx:1.28-alpine`, the newest
`python:3.11.x-slim-bookworm` and `postgres:16.x`, pin each by digest, and add a
Dependabot config for `docker`, `npm` and `github-actions`. Size S.

### S-004 (low, fixed). Floating Rust toolchain

`backend/Dockerfile:37` installed `--default-toolchain stable`. Now `RUST_VERSION=1.100.1`
and `maturin build --locked`. Done in 6c19b59.

### S-005 (low). Leftovers that still point at the unpinned file

- `make setup` (`Makefile:35`) runs `pip install -r requirements.txt`.
- `.github/PULL_REQUEST_TEMPLATE.md:27` asks for pins "in requirements.txt".
- `sentry-sdk[fastapi]` (`backend/requirements.txt:86`): sentry-sdk 3.x has no
  `fastapi` extra; uv warns on every resolve.

Fix: point `make setup` at the lock, reword the template, drop the extra. Size S.

## 2. CI (delivered)

`actionlint` (rhysd/actionlint:latest) reports 0 errors on all three workflows. I
can't run GitHub Actions from here; each new step was run locally instead.

| Job | New or changed | Local equivalent run |
|---|---|---|
| Backend tests | Installs `requirements.lock` with hashes and runs `pip check` | Suite in the locked image: 313 tests, 0 failures |
| Backend lock up to date | New: `make lock-check` with uv 0.10.4 | Passes; fails when a line is added to requirements.txt |
| Migrations | Postgres 16.6; upgrade head, check, downgrade -1, upgrade, check; then an inverted `downgrade base` for S-007 | All on a throwaway postgres:16.6 |
| Frontend | Unchanged checks, plus `npm run check:chart-html` (X-036; the script arrives with the security merge) | tsc, build, token check pass |
| Docker images build | Matrix: amd64 on ubuntu-latest, arm64 on ubuntu-24.04-arm, native, separate GHA cache scopes | amd64 build done locally; arm64 unverified until it runs |
| (amd64 leg) | `init-env`, `compose up --no-build`, Playwright smoke, MCP stdio smoke, logs and screenshots as an artifact | Passed on `fmci` from a fresh clone |
| Secret scan | Passes `GITHUB_TOKEN`, which gitleaks-action needs on pull requests | n/a |

`release.yml` now builds each architecture natively, pushes by digest, and a `merge`
job runs `docker buildx imagetools create` once per image with every channel tag, so a
tag never points at half a release. It fails if either digest is missing. Unverified
until the next tag.

The browser smoke test (`scripts/stability/e2e/e2e_smoke.mjs`, Playwright 1.66.0 pinned
with its own lockfile) registers, creates a project, uploads `running-example.csv`
through the Upload button, sets the three required columns, starts mining, opens the
process map and creates and opens a "Process overview" dashboard. It fails on any
5xx from `/api`, any uncaught page error or any error screen.

### S-002 (medium, fixed). CI tested different versions than the image

CI ran `pip install -r requirements.txt`, so the suite ran on whatever PyPI had that
day, not on what the image shipped. No job built and started the image, upgraded and
downgraded migrations, called the MCP server or built arm64. Fixed in 40f59e0.

## 3. Install and upgrade

### Upgrade test

| Path | Result |
|---|---|
| v0.1.1 with data (2 logs, an old-format 6-widget dashboard, a weekly scheduled report, an alert, a Postgres connector with a stored password, an API key) to dev-overhaul | Migration f7a8b9c0d1e2 to a8b9c0d1e2f3 ran at backend start. Row counts and md5 of event logs and dashboard widgets identical before and after. The old JWT, the API key, the alert and the report still work. The old dashboard renders in the new UI with no API errors. |
| v0.1.0 with data to dev-overhaul | Same migration, data intact. (v0.1.0 itself answers 500 on column mapping, the known bug fixed in 403f601.) |

### S-006 (high). The documented upgrade command makes the UI unreachable

Where: `docker-compose.yml:7` ("The recommended flow is `docker compose pull &&
docker compose up -d`"). There is no upgrade section in the README and no `make
upgrade`.
What happens: an install started with `make up` uses `docker-compose.localhost.yml` for
the host port. Running the documented command recreates the frontend without it.
Evidence (`fmupg`): after `docker compose -p fmupg up -d` the frontend shows `80/tcp`
only and `curl localhost:3250/health` fails; the same stack with the override file is
back on 3250.
Should: one documented command that keeps the port, for example `make upgrade` =
`make backup`, `docker compose -f docker-compose.yml -f docker-compose.localhost.yml
pull`, `... up -d`, `make wait`. Size S.

### S-007 (medium). `alembic downgrade` fails below a2b3c4d5e6f7

Where: `backend/alembic/versions/a2b3c4d5e6f7_add_annotation_threading_resolution_assignment.py:84`.
What happens: the baseline builds the schema with `metadata.create_all`, which names the
foreign key `annotations_assignee_id_fkey`. The downgrade drops
`fk_annotations_assignee_id`, which doesn't exist: `UndefinedObject`. Downgrades of the
four newest revisions work.
Evidence: stepping down one revision at a time on postgres:16.6 stops at a2b3c4d5e6f7.
CI runs this as an inverted check that turns red once it's fixed.
Fix: drop the constraint by looking up its real name, or `IF EXISTS` both names. Size S.

### S-008 (medium). `make wait` ignores the port in `.env`

Where: `scripts/wait-ready.sh:11` reads `FLOWMINER_FRONTEND_PORT` from the shell, and
make doesn't load `.env`.
Evidence: with `FLOWMINER_FRONTEND_PORT=3100` in `.env`, `make wait` printed "Waiting
for FlowMiner at http://localhost:3000/health/ready" and timed out. On a host where
something else answers on 3000, it reports "Ready" for the wrong stack.
Fix: source `.env` in the script. Size S.

## 4. Load and performance

Locust (`scripts/stability/locustfile.py` via `load_run.sh`), 3 minutes per step, half
the users on sepsis (1,050 cases) and half on BPIC 2019 (251,734 cases, 1.6M events).
Each user loops over discover (dfg), statistics, variants, bottlenecks, rework,
performance-dfg, insights, the 10 widget requests of a "Process overview" dashboard,
and a filtered dashboard with a random start date (a cache miss every time).

| Users | Requests | Failures | req/s | p50 | p95 | p99 | max | `/health` p50 / max |
|---|---|---|---|---|---|---|---|---|
| 10 | 3,933 | 0 | 21.9 | 12 ms | 160 ms | 470 ms | 1.7 s | 6 ms / 56 ms |
| 25 | 9,930 | 0 | 55.2 | 22 ms | 170 ms | 510 ms | 1.7 s | 10 ms / 437 ms |
| 50 | 8,502 | 13 (502) | 47.3 | 280 ms | 890 ms | 1.6 s | 56 s | 170 ms / 31 s |

Filtered BPIC KPI widget (a real computation each time): p50 350 ms at 10 users, 450 ms
at 25, 860 ms at 50.

Peak memory during the runs: backend 1,357 MiB of 3 GiB, worker 402 MiB of 2 GiB,
Postgres 98 MiB, Redis 22 MiB, beat 19 MiB, frontend 13 MiB. Eight heavy BPIC
analyses at once (declare, log skeleton, temporal profile, EFG, conformance, dotted
chart, case overlap, org roles) peaked the backend at 1,558 MiB.

**Result cache across processes: shared.** With a second uvicorn on port 8001 in the
same container, a BPIC dotted chart took 3.17 s on port 8000 and 0.06 s on port 8001
right after; a filtered widget 0.45 s then 0.01 s. Keys are
`flowminer:cache:<log>:...` in Redis. One caveat. `result_cache.py:_build_cache` picks
the in-process fallback once at import if Redis is unreachable and never retries.

### S-011 (medium). One API process sets the ceiling

Where: `docker-compose.yml` backend `command: uvicorn ... --workers 1`.
What happens: throughput is flat between 25 and 50 users (55 vs 47 req/s) while p50
goes from 22 ms to 280 ms and `/health` from 10 ms to 170 ms. Mining runs in threads
(`_run_in_thread`), but pandas work holds the GIL, so the event loop starves.
Should: 2 to 4 workers (the Redis cache already makes that safe; the per-process
DataFrame cache of 2 logs then costs about 300 to 600 MB per worker), or move the heavy
analyses to the Celery worker. Size M.

### S-012 (high). Heavy analyses outlive their request (confirms U-001)

Where: `GET /api/v1/mining/conformance/{id}` for logs under 50k events (alignments), run
in the API process; nginx `proxy_read_timeout 300s` (`frontend/nginx.conf:43`).
What happens on `fmstab`, idle host: a cold sepsis conformance returned **504 after
300 s**. A second request returned 504 after another 300 s. The backend sat at 100 %
CPU for over 11 minutes and only stopped when I OOM-killed it (S-024). During the run
`/health` took 0.5 to 3.8 s and `/api/v1/auth/me` 0.6 to 4.2 s (normally 10 ms), and a
login with a 5 s client timeout timed out. Nothing cancels the work when the client
leaves, nothing deduplicates a second request for the same result, and nothing caps
its time. (BPIC, 1.6M events, takes a cheaper path and returned in 19.5 s.)
Should: run alignments as a Celery job with a time limit and a progress endpoint,
dedupe in-flight work per cache key, and fall back to token replay above a size or time
budget. Size M to L.

### S-017 (medium). nginx DNS lookups turn host load into 502s

Where: `frontend/nginx.conf:25-38` (`resolver 127.0.0.11 valid=10s;` plus a variable
`proxy_pass`, so nginx resolves `backend` every 10 s with the default 30 s
`resolver_timeout`).
Evidence: all 13 failures of the 50-user run were 502s. The nginx log has
`backend could not be resolved (110: Operation timed out)` and dozens of
`unexpected DNS response for backend` at the same second. The 31 s `/health` and the
55 s maxima match a 30 s DNS wait. (The host was busy with other agents then, load 14
on 16 cores; that is what slowed Docker's DNS.)
Fix: `resolver_timeout 3s;`, `ipv6=off` on the resolver line, `valid=60s`. Size S.

### S-024 (medium). What an OOM kill looks like

Evidence: with the backend limited to 800 MB (`docker update`), six concurrent filtered
BPIC widgets got the container OOM-killed. Every in-flight request got 502;
`/health` and `/auth/me` returned 502 for about 6 s, then the restarted backend was
healthy. Afterwards `docker inspect` shows `RestartCount=1` but `OOMKilled=false`,
because the flag resets on restart. So the cause disappears: the shared stack's
backend shows `RestartCount=2`, `OOMKilled=false`, and I can't tell from here whether
those restarts (seen by the UX track at about 20:06) were OOM kills. They fit one: no
traceback, just a new process.
At the default 3 GiB nothing in my tests came close (peak 1.56 GiB), so the
real-world trigger is more likely S-012-style long computations plus concurrent large
logs.
Should: log the container's exit code and memory at startup after an unclean exit, add
a per-request memory or size budget for analyses, and see S-023 so a restart doesn't
also sign people out. Size M.

## 5. Failure injection

All on `fmstab`. `scripts/stability/watch.py` polled `/health/ready`, `/api/v1/auth/me`
and `/api/v1/projects` every 2 s; `probe_calls` ran login, auth, projects, a sepsis
analysis, a filtered BPIC widget, an upload and a column mapping.

| Scenario | What the user sees | Recovers? |
|---|---|---|
| Redis killed for 16 s | Login 500 with `ConnectionError: Error -2 connecting to redis:6379` (S-019). A logged-out token is accepted again (S-019). Everything else works: analyses, uploads and column mapping fall back to inline processing. `/health/ready` 503. | Yes, within 2 s of Redis returning; the worker reconnected by itself |
| Postgres killed for 18 s | Every API call 500 with `gaierror: [Errno -2] Name or service not known` (S-021); the frontend then signs users out (S-023) | Yes, no backend restart needed |
| Worker killed (SIGKILL + restart) 0.8 s into a BPIC upload | The log stays `processing`, 0 events, no error, for as long as I watched (110 s) and with nothing that would ever change it (S-018) | No |
| Upload volume full (40 MB tmpfs over one project's directory) | 500 `OSError: [Errno 28] No space left on device`; a 40 MB partial file and a 0-byte file stay on disk (S-022) | No, until someone deletes the files |
| LLM answers after 45 s | Every endpoint, `/health` included, waits behind the one request: worst 43.9 s (S-015) | Yes, after the LLM answers |
| LLM unreachable | 200 with "No LLM provider is configured", while `llm_configured` is true (S-016) | n/a |
| JWT expires while a 10 s request runs | The request completes (200 after 10.3 s); the next one is 401 | n/a (see S-028 for the UI) |
| Dashboard WebSocket dropped (backend restart) | Socket closes at 3.9 s; no new socket in the next 90 s; nothing on screen says so (S-025) | No |
| Backend OOM-killed | 502 on every request for about 6 s (S-024) | Yes |

### S-015 (high). A slow LLM freezes the whole API

Where: `backend/app/api/ai.py:330` (`ai_chat`, non-streaming), `:731` (`ai_narrate`,
the Mission Control briefing every new upload lands on), `:794`
(`ai_suggest_best_practice`), `backend/app/api/ai_tools.py:78` (`ai_text_to_bpmn`). Each
calls the synchronous `llm.complete()` inside `async def`. The OpenAI and Anthropic
clients are built with the SDK defaults (`llm.py:371-453`): a 600 s timeout and 2
retries.
Evidence: fake OpenAI-compatible server with a 45 s delay
(`scripts/stability/fake_llm.py`); one `GET /ai/narrate/{sepsis}` took 45.96 s, and in
that window `/health`, `/api/v1/auth/me` and `/api/v1/projects` each took 43.9 s. Test:
`test_slow_llm_does_not_block_the_event_loop` (strict xfail; the loop stalls 2.05 s
behind a 2 s fake call).
Fix: `await asyncio.to_thread(llm.complete, ...)` at the four call sites, and pass
`timeout=60, max_retries=1` to the SDK clients. Size S.

### S-016 (medium). An unreachable LLM is reported as not configured

Where: `backend/app/services/ai/llm.py:366-368`: on any provider exception
`complete()` falls back to `_null_complete()` (line 477), whose text says no provider
is configured.
Evidence: with the provider set to openai and the server gone, `/ai/narrate` and
`/ai/chat` return 200 with "No LLM provider is configured, set
FLOWMINER_LLM_PROVIDER..." (quoted without its emoji) and `"llm_configured": true`. An
admin following that message checks the wrong thing.
Fix: distinguish "not configured" from "provider error: <class, status>" and surface
it. Size S.

### S-018 (high). A worker killed mid-task loses the upload

Where: `backend/app/workers/celery_app.py:15-24` (no `task_acks_late`, no
`task_reject_on_worker_lost`), no job that resets logs stuck in `processing`.
Evidence: above; test `test_celery_requeues_tasks_lost_with_their_worker` (strict xfail).
Every worker restart (deploy, OOM, crash) can do this to whatever it was running.
Fix: `task_acks_late=True`, `task_reject_on_worker_lost=True` for the idempotent
upload and stats tasks, plus a beat job that marks logs `error` after N minutes in
`processing` with a message the UI shows. Size S.

### S-019 (high). Redis outage: no logins, and logout stops working

Where: `backend/app/services/infra/rate_limit.py` (slowapi `Limiter` on Redis without
`swallow_errors`), `backend/app/services/infra/token_revocation.py` `is_token_revoked`
returns False when Redis is down (its docstring calls this "fail closed"; it is fail
open).
Evidence: during the outage `POST /auth/login/json` 500; a token that got 401 after
`/auth/logout` got 200 on `/auth/me`; 401 again once Redis was back.
Fix: `swallow_errors=True` (or an in-memory fallback) for the limiter; decide the
revocation policy explicitly and fix the docstring. Security track: X-findings may
already cover the revocation half. Size S.

### S-021 (low). Raw exception text in 500 responses on default installs

Where: `backend/app/main.py:129-133` hides the text only when `ENV=production`;
`.env.example:12` and so `make init-env` set `ENV=development`.
Evidence: the Postgres, Redis and disk-full responses above.
Fix: make `init-env` write `ENV=production` (it already generates every secret
production mode requires), or key the detail on a separate debug flag. Size S.

### S-022 (medium). A full disk leaves partial uploads behind

Where: `backend/app/api/event_logs.py:184-197`: the write loop removes the file only
for oversize uploads, not on `OSError`.
Evidence: `ls` of the capped directory after two failed uploads: a 41,943,040-byte
`..._bpic2019_p2p.csv` and a 0-byte `..._sepsis.csv`, 100 % used. No database rows,
which is right.
Fix: `try/except` around the write that deletes the file and returns 507 with "the
server is out of disk space". Size S.

## 6. Long-running work (Celery)

On `fmstab` every beat entry ran on schedule and returned success: scheduled reports,
alert check, anomaly subscriptions, action rules, connector schedules (every 10 min),
SIEM stream (skipped, not configured), demo reset (skipped). Global limits are
`task_time_limit=3600`, `task_soft_time_limit=3000`. Upload processing retries 3 times
and stats 2 times with backoff; the others don't retry.

### S-013 (high). Drift detection never works on logs longer than a few months

Where: `backend/app/services/drift.py:233-245`: `freq_map = {"month": "ME"}` passed to
`dt.to_period`. pandas 2.x accepts "ME" for resampling but rejects it for periods
("for Period, please use 'M' instead of 'ME'"). The error is caught and logged, and
the result has zero windows.
Evidence: `GET /mining/drift/{sepsis}` and `{bpic}` return `"total_windows": 0`; the
nightly `check_conformance_drift` logged "window construction failed: Invalid
frequency: ME" for both and reported success. Tests
`test_drift_monthly_windows_are_built`, `test_drift_auto_window_finds_the_planted_change_on_a_long_log`
(strict xfail) and the passing weekly control. Analytics track: the Drift page shows
"no drift" for any log where `auto` picks months.
Fix: `"M"`. Size S.

### S-014 (medium). The nightly drift job duplicates inbox tasks

Where: `backend/app/workers/tasks.py:1403-1486` adds a `Task` per drifting log per
run with no check for an open one.
Evidence: two runs, 8 open "Conformance drift detected on running-example.csv" tasks
(4 logs x 2 runs).
Fix: skip when an open task with the same `event_log_id` and source exists; update its
context instead. Size S.

### S-020 (low). One queue for everything

Where: `celery_app.py`; compose `--concurrency=2`.
What happens: uploads, stats and every scheduled job share 2 slots and a 1 h limit, and
beat entries have no `expires`. Two long nightly jobs would hold new uploads in
`processing` for up to an hour. Test `test_interactive_tasks_have_their_own_queue`
(strict xfail).
Also, by code reading only: a failed nightly `backup_database` returns
`{"status": "error"}` and logs it; nothing tells an admin.
Fix: an `interactive` queue for upload and stats tasks, `expires` on beat entries, a
backup status the admin page can read. Size M.

## 7. Backup and restore

`COMPOSE_PROJECT_NAME=fmstab make backup` wrote a 692 KB dump and a 26 MB uploads
archive in 4 s. (Without the variable, `docker compose` takes the project name from
the directory, which for my clone was the shared stack's name. Operators with more than
one stack on a host need to know that.)

### S-009 (medium). `make restore-test` is flaky and hides errors

Where: `scripts/restore-test.sh:39` waits for `pg_isready` on the Unix socket, which
already answers during the image's init phase; the init server then restarts.
`pg_restore ... || true` (line 49) hides the resulting failure.
Evidence: 5 runs on the same dump: 3 PASSED, 2 FAILED with `connection to server on
socket ... failed: No such file or directory` and all three tables "MISSING".
Fix: wait with `pg_isready -h 127.0.0.1` (the init server doesn't listen on TCP),
connect `pg_restore` over TCP, keep its exit code and stderr. Also check the uploads
archive opens and that each `event_logs.file_path` in the dump exists in it. Size S.

### S-010 (high). The encryption-key trap is real and nothing detects it

Where: `backend/app/services/infra/secret_box.py:89-99` returns the ciphertext and logs
a warning when decryption fails; `backend/app/cli.py:282` (`doctor`) doesn't test any
stored secret.
Evidence: restored the `fmstab` backup into a new stack (`fmrst`) with a fresh
`init-env` (new `FLOWMINER_ENCRYPTION_KEY`), following `docs/BACKUP.md` step by step.
`pg_restore` and the uploads tar exited 0, and `make doctor` passed all 9 checks
with no warnings. Decrypting the stored secrets:

| | Source stack | Restored stack |
|---|---|---|
| LLM API key | `sk-fake-stability-test` | `fne::gAAAAABrIb1H-s4AqUaqhtL...` |
| Connector password | `the-real-connector-password` | `fne::gAAAAABrIcEGVBujunGT1Sv...` |

The ciphertext is then sent to the LLM provider or the database as if it were the key.
Fix: `decrypt_value` raises (or returns a sentinel the callers turn into "this secret
was encrypted with a different key"); `doctor` decrypts one stored secret and FAILs on
mismatch; `make backup` stores a key fingerprint next to the dump and `restore-test`
compares it. Size S.

## 8. Frontend

### Error boundaries (code reading, then verified)

There is one `ErrorBoundary`, around `<Outlet/>` in `components/Layout/Layout.tsx:60-75`.
It covers every signed-in route. It doesn't cover `/login`, `/register`, `/activate` or
`/dashboards/shared/:shareToken`, which render under the top-level `<Suspense>` in
`App.tsx` with no boundary, and no widget has its own boundary.

### Memory soak

`scripts/stability/e2e/dashboard_soak.mjs`, headless Chromium, the 10-widget sepsis
dashboard with auto-refresh every minute, 20 minutes, forced GC before each sample:
JS heap 9.8 MB after the first minute and 11.0 MB at the end (+1.2 MB, about 3.6 MB
an hour), DOM nodes 1,566 throughout, listeners 313 throughout, 210 widget calls (10 a
minute, as configured), 1 failed request (an aborted navigation). No leak worth acting on.

### S-023 (high). Any failed `/auth/me` signs the user out

Where: `frontend/src/store/authStore.ts:92-98`: `validateToken` drops the token on any
error, not only 401.
Evidence: with every `/api` call answering 502 (`frontend_resilience.mjs apidown`), the
dashboard and projects pages land on `/login`; when the API comes back the user is
still on `/login` and must sign in again. A backend restart (S-024), a deploy, or the
Postgres outage above (500 on `/auth/me`) does this to every user who loads or reloads
a page in that window.
Fix: clear the token only on 401; on other errors keep it and show "can't reach the
server, retrying". Size S.

### S-025 (medium). The dashboard WebSocket never reconnects

Where: `frontend/src/hooks/useDashboardCollab.ts:48-62`: `onclose` sets `connected`
false and nothing reopens the socket; the page shows the viewer count only when more
than one viewer is connected, so the loss is invisible.
Evidence: socket opened at 0.2 s, backend restarted at 2.8 s, socket closed at 3.9 s,
no new socket in the next 90 s. Peers' edits no longer reload the page.
Fix: reconnect with backoff, and a small "live updates paused" marker. Size S.

### S-026 (medium). Open tabs break after an upgrade

Where: lazy routes in `App.tsx`; `frontend/nginx.conf` has no `gzip` and no
`Cache-Control` (confirms U-027).
Evidence: with the not-yet-loaded chunks answering 404 (what a new release does to an
open tab), clicking Alerts shows "Something went wrong. Failed to fetch dynamically
imported module .../AlertsPage-BFJfSILd.js". After the chunks were back, "Try Again"
showed the same error: `React.lazy` keeps the failed import. Only a full reload fixes
it. `index-*.js` (285 KB) is served without gzip, with an ETag and no
`Cache-Control`; `index.html` has no `Cache-Control` either.
Fix: on a chunk-load error, reload the page once; serve `/assets/*` with
`Cache-Control: public, max-age=31536000, immutable` and `index.html` with `no-cache`;
turn on gzip. Size S.

### S-027 (medium). The error screen is sticky, and public pages have none

Where: `components/common/ErrorBoundary.tsx` isn't keyed by location.
Evidence: a variants answer the page can't render (`frontend_resilience.mjs sticky`)
shows "Cannot read properties of undefined (reading 'toLocaleString')". Clicking
Projects in the sidebar keeps the same error screen on `/projects`.
Fix: `key={location.pathname}` on the boundary; a boundary around the public routes;
a per-widget boundary on dashboards so one bad widget doesn't blank the page (the
shared dashboard has no boundary at all, so there a crash is a white page). Size S.

### S-028 (low). Session expiry loses the user's place

Where: `frontend/src/api/http.ts:23-33` (`window.location.href = '/login'` on 401).
Evidence: with a token that expired while a dashboard was open, the next refresh moved
to `/login` with no message; after signing in the user landed on `/projects`, not the
dashboard.
Fix: show "your session expired" and return to the previous path. Size S.

### Offline

With the browser offline, a dashboard refresh keeps the previous widget content on
screen with no offline notice; back online, the next refresh works. Acceptable; a
notice would help.

## 9. Smaller things found on the way

### S-029 (low). OCEL preview returns 500 (confirms the UX track's report)

Where: `backend/app/api/event_logs.py:368` logs `event_log_id`, a name the handler
doesn't have. Evidence: `GET /event-logs/{ocel}/preview` for
`sample-order-management.jsonocel` returns 500 `NameError: name 'event_log_id' is not
defined`, which hides the real error.
Fix: use `event_log.id`, and return 400 "OCEL logs have no tabular preview". Size S.

### S-030 (low). The template dialog's log list goes stale

Where: `frontend/src/components/Dashboard/CreateDashboardDialog.tsx` loads ready logs
once when it opens.
Evidence: on a fresh stack the e2e test opened the dialog 1 s after "Start Mining";
the worker hadn't marked the upload ready, and the dialog said "This project has no
event logs yet" until it was closed and reopened.
Fix: refetch while any log in scope is `processing`. Size S.

## Not reproduced or out of scope

- Large-log pages waiting 15 to 95 s with no progress indicator (UX track): consistent
  with S-012, not measured separately here.
- The shared backend's two restarts: cause unverifiable after the fact (see S-024).
- `compute_event_log_stats` leaving no error on the log when it finally fails: true by
  code reading (`tasks.py:302-314` returns an error dict but never sets
  `status=error`); I couldn't make the task fail through the API, because a mapping to
  a non-date column was silently replaced by a working one (analytics track: that
  substitution may itself be worth a look).
- `docker kill` doesn't trigger the `unless-stopped` restart policy. That's Docker's
  documented behaviour for a manual stop, not a FlowMiner bug; an OOM kill does restart.

## Verified working

- Readiness reports Redis loss: `/health/ready` 503 within 2 s, 200 again within 2 s.
- Redis and Postgres outages recover with no restarts; in-flight requests that already
  passed auth complete when the token expires mid-request.
- Result cache shared across API processes (section 4).
- Both upgrade paths keep every row; the old dashboard format renders.
- MCP server over stdio with the official `mcp` 2.3.0 client: 12 tools,
  `list_event_logs` answers in 1.6 s.
- Dashboard memory over 20 minutes of auto-refresh is flat.
