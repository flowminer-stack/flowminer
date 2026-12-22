# Changelog

All notable changes to FlowMiner are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
FlowMiner uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

## [0.5.0] — 2026-12-22

FlowMiner's process mining now runs on its own Rust engine instead of pm4py,
an AI agent can find your process in a database, and every process view is
redrawn.

### Upgrade notes

- **Migrations.** Three migrations run on upgrade. They add per-log settings,
  the runs of the discovery agent and the project's business description.
- **Rust extension required.** The images include it. Running the backend from
  source now needs `maturin develop` in `backend/rust_accel`.
- **Sample data.** The farm payments log replaces the sepsis log, whose terms
  forbid commercial use. In demo mode the old Sepsis project is deleted.
- **Moved pages.** The admin pages are tabs in Settings. Old links redirect.

### Added

- **Find my process.** Pick a connected system or upload files. The agent reads
  the tables and proposes the case, the steps, the times and the joins, for you
  to check before the log is built. A short description of your business helps
  it. It works with every connector.
- **Log builder** reads SQLite databases, combines the events of several tables
  into one log, and follows ids kept as a list inside one cell.
- **Step roles.** Mark a step as routine, a move between units, a return or the
  end of the case, and waiting times, rework and savings follow.
- **Compare logs** is one page, as a table or two logs in detail.
- **Initiatives and KPIs** across every project.

### Changed

- **Process map.** Lines go around the steps, work runs from Start to End, and
  two steps that swap work share one line. Large logs open on the map instead
  of the City view.
- **City view** follows the map's streets, and every building can be cleared.
  Buildings in front of the selected one turn to glass.
- **Variants** show cases step by step, loops included, and mark what makes
  each variant different. Happy path compares with the steps most cases share.
- **Replay** moves cases along the map and covers the whole log. A very large
  log is thinned to an even sample of cases.
- **Object-centric map** comes first on its page, with one line per type.
- **No pm4py at run time.** Discovery, conformance, BPMN, PNML, XES and the
  object-centric algorithms run in Rust.
- **Navigation.** Log pages share one frame, Ctrl K finds every page, and pages
  scroll as one document.
- The theme follows the system setting by default.

### Fixed

- Imports read XES files with nested attributes and the ways real systems write
  logs, and refuse a time column that has no dates.
- Findings no longer hang on a resource that appears once or twice.
- Events without a case, step or time no longer crash several analyses.
- Drift ignores the last, unfinished period and compares windows of similar size.
- Variants of a log with several events at the same time are counted in file
  order. BPI Challenge 2019 has 11,973, not 12,019.
- The causal map listed unlinked steps as if they were results.

## [0.4.0] — 2026-12-20

The redesign finished on every page, a much better Ask AI, a working
object-centric view, and two rounds of UX fixes from a structured evaluation
(health score 61 to 79, then every round-two finding fixed). Both reports are
in `docs/audits/`.

### Upgrade notes

- **Migration.** One migration runs on upgrade. It adds an expiry to public
  dashboard links. Links shared before it keep working with no expiry.
- **Recalculation.** Bottlenecks, findings, rework, Blueprint and the what-if
  results are computed once more after the upgrade, because the rules below
  changed what they count.
- **Health targets.** Each log's default SLA target now comes from its own
  typical case duration (80th percentile, not counting time between visits)
  instead of a flat 7 days. The Overview switch still overrides it.

### Added

- **Ask AI** answers from tools that compute on the log, with charts built
  from tool data, source chips that open the evidence, follow-up questions,
  an "All logs" mode with a scope picker, and live progress while it works.
- **OPerA timing** for object-centric logs, computed by FlowMiner itself
  (waiting, sojourn, synchronization, pooling, lagging and flow time).
- **Demo welcome** and a demo-only tour.
- **Show these cases** on a bottleneck, and **Change SLA target** in Ctrl K.
- **Settings > Connectors** lists every connected system.
- **Public dashboard links** expire (30 days by default) and can be revoked.

### Changed

- **Every page uses the new design.** New form, dialog and drawer components;
  every chart uses the shared ECharts wrapper; a check in CI stops the old
  look from coming back. Recharts is removed.
- **Object-centric map** zooms, pans and fits, with a layered layout,
  per-type colours and a detail control. Activity coverage and the object
  graph are redrawn; the state attribute is a picker.
- **Honest numbers.** Time until a case comes back (a patient returning, a
  ticket reopened) is no longer counted as a waiting-time saving. Activities
  repeated by design, like routine lab tests, are no longer rework.
  "Critical" needs at least 20 cases and 2% of the log.
- **Track as initiative** measures the same thing it was created from, and
  opens in place from every page that offers it.
- After building a log you land on its process map.
- Locked actions explain why to keyboard, touch and screen reader users.
- Ctrl K finds settings and admin actions; nav labels match page titles;
  analyses have plain names.

### Fixed

- Reference model uploads failed for every file.
- The object-centric map couldn't zoom out, pan or fit.
- Connected components counted events as objects.
- "846 of 846 variants" and a 103,075x ratio in the Sepsis findings.
- The project page and the log page disagreed on findings and badges.
- An abandoned upload left a 0-case log with the same name.
- The map could open zoomed onto one step after building a log.
- Overview and Projects counted logs differently.
- Static logs raised conformance drift alarms.

## [0.3.1] — 2026-12-17

Polish for the public demo and the pages the 0.3.0 redesign didn't cover.

### Upgrade notes

- **Migration.** One migration runs on upgrade. It removes duplicate
  "Conformance drift detected" tasks that versions before 0.2.0 created
  every night, keeping the newest open one per log. Tasks a person or a
  rule created are never touched.

### Changed

- **The rest of the app follows the new design**: Inbox (a list with a
  task detail panel), automations, alerts, dashboards, initiatives, KPIs,
  scheduled reports, Compare logs, governance, process landscape,
  templates, simulation, sustainability, automation ROI, process health,
  pulse, causal map, social network, settings, the admin pages, mission
  control, lineage, object-centric mining, task mining, journeys, the
  event log builder and the sign-in pages.
- **Compare logs** opens on every log side by side, highlights the best
  and worst value per column and shows durations in days.
- **Viewers and demo visitors see write actions disabled** with the reason
  on hover, instead of buttons that fail.
- **Automations, KPIs and initiatives** open on a project that has some.

### Added

- **Demo showcase content**: automations with run history, alerts, Inbox
  tasks across every status, KPIs and initiatives with trends, dashboards,
  governance entries, a process landscape, templates, log versions and a
  flattened log per object type. Demo mode only, added on start without a
  reset.

### Fixed

- The privacy-preserving benchmark showed a duration of 0 for every log.
- Initiatives counted savings when the metric got worse.
- Creating an alert always failed because the form sent no project.
- Compare two logs and two other compute-only actions were blocked in the
  demo.
- Disabled buttons didn't show their tooltip.
- The demo's hourly reset failed once tasks pointed at the demo logs. It
  now only adds what is missing.

## [0.3.0] — 2026-12-16

A redesign of the whole app, a new way to connect systems, and Blueprint,
a ranked list of what to fix or automate first.

### Upgrade notes (read before you upgrade)

- **Migration.** One database migration runs on upgrade. It adds sync runs
  for connectors and gives each connector one event log. Column mappings
  that older versions stored inside a connector's settings move to the
  connector's mapping.
- **Connector syncs.** Each connector now owns one event log that every
  sync refreshes, instead of a new log per sync. New connectors have no
  schedule until you set one, and schedules shorter than 5 minutes are
  refused. Changing a connector's table, query or mapping makes the next
  sync replace its log.
- **Saved passwords.** When you change a connector's server, port or
  database, enter its password again. A saved password is only reused for
  the server it was saved for.
- **The frontend still listens on 8080**, as in 0.2.0. No proxy change is
  needed.

### Added

- **Connect a system from inside a project.** A guided flow to choose a
  source, connect and test it check by check before anything is saved,
  pick a table with a 20-row preview, map columns (the same screen as file
  upload), and sync in the background with progress. A project's Data tab
  lists its sources with status, last and next sync, counts, edit and
  schedule.
- **Blueprint.** A ranked list of waits, repeated steps, automation
  candidates and slower off-path cases, with hours and money saved a year,
  the maths and assumptions behind each number, a CSV export and a PDF
  client report. Money appears only when you set a cost rate.
- **BPMN drawn from the process tree**, with a noise filter, repeat and
  optional-step markers, PNML export and "Use as reference model". Large
  models fold into stages.
- **Process city as a 3D model** you can turn, tilt and zoom.
- **Quarterly windows for concept drift.**
- **Sub-views** for Performance (Timing, Automation candidates) and Cases
  (Outliers, Tagged).

### Changed

- **New design across the app.** New sidebar and page frame, a shared log
  header with tabs, and redesigned Overview, Projects, project page,
  process map, variants, performance, conformance, cases and All analyses
  pages. The visualisations (replay, case timelines, calendar, workload,
  timing variability, eventually-follows, case clusters, performance map,
  happy path) are rebuilt to the same design, and the app works on phones.
- **The process map opens at a readable density** and flows top to bottom.
- **All analyses is a searchable catalogue** with design titles, and every
  log tab has Export, Share and Ask.
- **The 3D city no longer uses WebGL**, so large logs open without freezing
  the tab.

### Fixed

- Connector column mappings entered in the form were never applied, so
  database, warehouse, CSV and REST connectors produced unmapped logs.
- Scheduled syncs skipped the connector's default mapping.
- A successful manual sync showed "Sync failed".
- Every new connector synced hourly and created a new log each time.
- The Salesforce form saved keys the backend didn't read, REST headers
  crashed the sync, and the ServiceNow record limit was ignored.
- Saved connectors couldn't be edited.
- Deleting a project with connectors failed on Postgres.
- A blocked private address didn't say which setting allows it.
- The demo seeder read the Sepsis case named "NA" as missing and counted
  1,049 cases instead of 1,050.

## [0.2.0] — 2026-12-16

The dashboard overhaul plus the December 2026 audit program: six audit tracks
(security, UX, analytics, MCP, stability, research) and three fix waves. The
findings are in `docs/audits/2026-12-15/`, and what is still open is in
`docs/audits/2026-12-15/backlog.md`.

### Upgrade notes (read before you upgrade)

- **Upgrade with `make upgrade`.** It adds the `COMPOSE_FILE` line older
  `.env` files lack (without it, `docker compose up -d` drops the UI's host
  port), takes a backup, pulls or builds, migrates and runs the doctor.
- **The frontend container listens on 8080, not 80.** It now runs as a
  non-root user. Point your reverse proxy (in Dokploy, the domain's container
  port) at 8080. The localhost and demo overrides already do.
- **Three Celery workers.** `worker` (uploads and interactive jobs),
  `worker-scheduled` and `worker-heavy` (alignments, reports). A custom compose
  file with one worker and no `--queues` leaves uploads waiting.
- **Two API processes and memory limits.** `WEB_CONCURRENCY` defaults to 2 and
  the backend limit is 4 GiB. Every service has a memory limit, a read-only
  root filesystem and dropped capabilities. See `docs/ops/memory.md`.
- **Self-registration is closed after the first account.** The first account
  on a new install becomes admin. After that an admin opens or closes
  registration in Admin > Users, or `ALLOW_REGISTRATION` in `.env` decides.
  Admins can invite people by email or with a link.
- **Connectors refuse private network addresses** unless
  `FLOWMINER_CONNECTOR_ALLOWED_NETWORKS` lists them (comma-separated CIDRs).
  CSV and XES connectors only read files inside the project's upload folder.
- **New installs run with `ENV=production`.** Older `.env` files keep
  `development`; `make upgrade` and `make doctor` warn about it.
- **`make doctor` checks the encryption key** against stored secrets, so a
  restore with the wrong key is caught. `make backup` records the key's
  fingerprint.
- **Existing API keys keep full access**; new keys are read-only by default
  and can expire.
- **Some numbers change** because they were wrong before (see "Analytics"):
  bottleneck times, process map node times, working-together shares, drift,
  four-eyes violations, Automation ROI, predictions and simulation baselines.

### Security

- Fixed three critical issues: the CSV connector could read any file on the
  server (including the secret key), ETL joins could read any path or URL,
  and the SAP connector returned the body of any URL.
- Fixed 13 high and most medium and low findings, among them: viewers could
  write almost everything (one central write guard now), cross-tenant ids in
  alerts, rules, tasks and initiatives, MFA skipped on one login route,
  connector secrets stored in plain text (now encrypted and masked, also in
  the audit log), stored XSS in HTML reports and chart tooltips, DNS
  rebinding, spreadsheet formula injection in exports, sessions surviving a
  password change, OIDC linking by email, and a demo guard that was a
  blocklist (now an allowlist).
- The frontend sends a Content Security Policy and frame protection.
- Dormant SAML code is removed.
- Base images are pinned by digest and Dependabot watches them.

### Stability

- Conformance on mid-size logs no longer freezes the app: pages use token
  replay, and full alignment runs as a background job with status.
- A slow or unreachable LLM no longer blocks other requests, and the AI never
  shows its raw prompt.
- Heavy analyses run off the event loop; predictions and clustering sample
  large logs instead of exhausting memory.
- A killed worker no longer leaves uploads "processing" forever; a full disk
  answers 507 and cleans up.
- Logins and logouts keep working while Redis is down; rate limits use the
  real client IP; repeated failed sign-ins lock the account for a while.
- The frontend survives backend restarts and upgrades without signing users
  out, reconnects its live updates, and recovers from stale tabs.
- Backend dependencies install from a hashed lock (`backend/requirements.lock`);
  CI builds the image, runs a smoke test, a migration round trip, an MCP smoke
  test, and the suite with and without the Rust accelerator.

### Analytics

- Filters apply to 42 mining endpoints, conformance, data quality and process
  health; pages that ignore filters say so. Date filters from the UI work, and
  "Focus this variant" focuses.
- Bottlenecks charge a wait to the activity that waited, everywhere (page,
  widgets, insights, what-if, map node times, MCP).
- Fixed drift on long logs, four-eyes, DECLARE supports and duplicates, the
  LTL checker, log-skeleton directions, BPMN-Q, the compliance matrix, queue
  mining, case overlap, batch detection, predictions using each case's latest
  event, the simulation baseline, Automation ROI pricing waiting as work, and
  every OCEL counting issue the audit found. State-aware OCEL analysis no
  longer rewrites the uploaded file.
- The Rust accelerator and the Python fallback now agree on every planted log.

### Added

- Upload a BPMN or PNML reference model per log and pick it on the
  Conformance page.
- Compare two logs side by side (`/compare-logs`).
- Admin screens for users, invitations, teams and registration; password
  reset, MFA and API key screens; move a project into a team.
- Nine Analysis Hub views for analyses that had a backend and no page
  (predictions, counterfactuals, Monte Carlo, LTL check, staff assignment,
  outliers, case tags, log export).
- Data-quality checks for common event-log imperfections, shown right after
  upload.
- MCP: eight more read-only tools, filters, Mermaid and PNG process maps,
  results shared with the web UI's cache, strict arguments, a documented setup
  with its own memory limit.
- Dashboard overhaul: server-side widget data, cross-project dashboards,
  sharing, scheduled email reports, overview metrics.
- Settings shows the running version; local builds report their own version.

### Changed

- Error messages across the UI are plain sentences; loading states say what
  is loading.
- The app works at phone and tablet widths, meets WCAG AA contrast, and every
  analysis is reachable from the palette or sidebar.

---

## [0.1.1] — 2026-12-15

Use this release instead of 0.1.0. The 0.1.0 backend image crashes on boot.

### Fixed

- **Backend crashed on boot in freshly built images.** SQLAlchemy 2.1 changed
  the default driver for bare `postgresql://` URLs to psycopg 3, which the
  image doesn't ship. `requirements.txt` left SQLAlchemy unpinned, so every
  image built after 2.1 came out (including the 0.1.0 release) failed at
  import with `No module named 'psycopg'`. SQLAlchemy is now pinned to
  `>=2.0,<2.1`.
- **"Start Mining" failed with a 500 after mapping columns.**
  `POST /event-logs/{id}/column-mapping` declared a response model but
  returned nothing. Newer FastAPI releases reject that, so the upload flow
  could not complete on a fresh build. The endpoint now returns the updated
  event log.

### Changed

- `docker-compose.yml`, `.env.example` and the Helm chart now default to the
  `v0.1.1` images.
- Release images are `linux/amd64` only for now. The arm64 build ran under
  QEMU emulation and made each release take most of an hour. On arm64 hosts,
  build from source with `docker compose up -d --build`.

---

## [0.1.0] — 2026-12-15

First tagged release, and the first one with images published to GHCR.
Extracted from the internal monorepo.

### Fixed

- **Event-log upload on self-hosted installs.** The project page rendered all
  three upload buttons ("Upload Log", "Upload Event Log", "Upload new") as
  locked "Demo" buttons whatever `DEMO_MODE` was set to, so a self-hosted
  instance had no way to reach the upload page from its UI. The buttons now
  open the upload page and only lock when the backend reports `DEMO_MODE=1`.

### Added — audit-fixes batch

- **GHCR releases** — GitHub Actions workflow (`release.yml`) builds and pushes
  multi-arch (`linux/amd64`, `linux/arm64`) images to GHCR on every `v*` tag so
  self-hosters can pull a pinned release instead of building from source. Each
  release publishes an immutable `vX.Y.Z` plus moving `vX.Y` / `vX` / `stable`
  / `latest` channels; a prerelease (`-rc`/`-beta`) publishes only its exact tag.
- **Pinned image tags in `docker-compose.yml`** — production compose now
  references `ghcr.io/flowminer-stack/flowminer-backend:${FLOWMINER_VERSION:-v0.1.0}`
  / `ghcr.io/flowminer-stack/flowminer-frontend:${FLOWMINER_VERSION:-v0.1.0}`
  rather than locally-built `:local` tags. The recommended self-host flow is
  `docker compose pull && docker compose up -d`; the `build:` stanzas remain for
  contributors building from source (see `docker-compose.dev.yml`).
- **Image version surfaced on `/health`** — the running release tag is baked
  into each image (`FLOWMINER_VERSION` build-arg) and reported by `/health`,
  instead of a hardcoded constant that always read `0.1.0`.
- **`pg_dump`-based backups now actually run** — the nightly `backup_database`
  task uses `pg_dump -Fc` (custom format, `pg_restore`-compatible) into a
  dedicated `backup_data` volume, and `postgresql-client-16` is now in the
  backend image (previously the task silently no-op'd). Added `make backup` /
  `make restore-test` and `python -m app.cli doctor`.
- **Data portability / export** — raw event-log download and IEEE XES export
  endpoints so users can take their data to other process-mining tools.
- **CHANGELOG** — this file; Keep-a-Changelog format, updated on every release.
- **Discrete-event simulation engine** (Simod-style) — simulate a discovered
  process model with configurable resource pools and arrival rates to predict
  cycle-time distributions before deploying any real changes.
- **M/M/c queue mining with wait-time decomposition** — identify which activities
  are bottlenecks by fitting an M/M/c queuing model and decomposing observed
  waiting times into service-time vs. resource-contention components.
- **JSD-based concept drift detection** — detect and localise points in time
  where the process changed significantly using Jensen–Shannon divergence on
  sliding windows of the event log.
- **Split Miner v2 with concurrency detection** — improved process-discovery
  algorithm that reliably handles concurrency and produces cleaner, smaller
  models; adds richer Declare constraint templates (responded-existence,
  co-existence, chain-succession, and more).
- **Event-log extraction copilot** — AI-assisted wizard that turns raw database
  tables or CSV exports into a standards-compliant XES/CSV event log with
  minimal manual mapping.
- **Plain-language Explain button** — one-click natural-language summary of
  bottleneck and conformance findings, generated by the configured LLM provider.
- **DBSM single-score bottleneck severity ranking** — normalised 0–100 severity
  score combining wait-time, frequency, and resource-utilisation signals so
  bottlenecks can be ranked at a glance.
- **Stochastic conformance via EMD + REACH alignment notes** — earth-mover
  distance on activity distributions complements token-replay fitness; alignment
  notes surface the costliest deviation moves directly in the UI.
- **DMN 1.4 XML export** — discovered decision rules can be exported as
  standards-compliant DMN 1.4 XML for import into Camunda, Signavio, etc.
- **Cognitive-complexity score badge + progressive disclosure** — each process
  view now shows a complexity badge; panels with many details are collapsed by
  default and expand on demand to reduce information overload.
- **Smoother self-host onboarding** — ops CLI helpers, a `SEED_SAMPLE_DATA_ON_FIRST_BOOT`
  flag, and a `DEMO_MODE` env var (replaces the old `docker-compose.demo.yml`).
- **System health endpoint** — `/health` and `/ready` endpoints expose
  dependency status (DB, Redis, Celery) for external uptime monitors.

### Added — core platform

- FastAPI + SQLAlchemy 2 async backend with Alembic migrations.
- React 18 + TypeScript (strict) + Vite + Tailwind CSS + Zustand frontend.
- XES and CSV event-log upload and management.
- Process discovery: Inductive Miner, Heuristics Miner, Alpha Miner (via pm4py).
- Conformance checking: token-replay fitness and precision.
- Performance analysis: activity duration statistics, resource utilisation heatmaps.
- Celery + Redis task queue for long-running mining jobs.
- PostgreSQL persistence; optional encryption of stored API keys at rest.
- Docker Compose production stack with Dokploy/Traefik integration.
- Multi-provider LLM integration (OpenRouter, Anthropic, OpenAI) with a
  no-credential null fallback so the UI works without any API keys.
- SMTP alert hooks (optional).
- Role-based access control with JWT authentication.

[Unreleased]: https://github.com/flowminer-stack/flowminer/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/flowminer-stack/flowminer/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/flowminer-stack/flowminer/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/flowminer-stack/flowminer/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/flowminer-stack/flowminer/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/flowminer-stack/flowminer/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/flowminer-stack/flowminer/releases/tag/v0.1.1
[0.1.0]: https://github.com/flowminer-stack/flowminer/releases/tag/v0.1.0
