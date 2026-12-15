# FlowMiner improvement program

Written 2026-12-15, to be run in a later session. It covers seven tracks:

1. Every analytic: is each number correct, fast and honest?
2. Every feature and screen: UI and UX design review.
3. Research into missing features: competitors, scientific papers, communities.
4. MCP quality: real prompts, scored answers, and visualizations in chat.
5. Stability.
6. Security audit.
7. Triage, fixes, verification and release.

Tracks 1 to 6 find problems and write them down. Track 7 fixes them. Nothing gets
fixed silently during a finding track, so the record of what was wrong stays
complete.

## Ground rules

These come from mistakes and surprises in earlier sessions. Follow them.

- **One branch for everything.** All work goes on one branch, built on the latest
  work (at the time of writing that is `feat/dashboard-overhaul`, 41 commits ahead
  of `main`). Don't split it into separate PRs or branches unless asked. Ask before
  pushing, merging to `main` or tagging a release.
- **Test the way a client uses it.** Unit tests are not enough. Every finding track
  and every fix wave ends with a fresh `git clone` + `make init-env` + `make up`,
  and an upgrade of an existing install that has data in it (see "Client-path
  test" below). Two of the three bugs that blocked the first customer only showed
  up this way.
- **Parallel agents get disjoint files.** Give each agent its own git worktree and
  its own set of files, and write shared contracts (API shapes, types) before
  starting them. Use cheaper models for mechanical fan-out work (crawling,
  screenshotting, running prompt suites) and the strongest model for judgment
  (severity, design critique, synthesis). Note: the user runs other agents in the
  main working tree, so never revert or discard files you didn't write.
- **Check before claiming something is missing.** Earlier audits found that many
  "missing" features already exist but can't be found in the UI. Search the code
  for every claimed gap, and label it as **missing**, **exists but hidden**, or
  **exists but broken**.
- **Screenshots.**
  - Suppress the onboarding tours with `?tours=off` or the
    `flowminer-tour-done::<id>` localStorage keys.
  - Use viewport screenshots to check charts. Playwright's full-page capture
    resizes the page, and charts can look blank in it even when the data is there.
- **GitHub access.** The `gh` CLI on this machine is read-only for
  `flowminer-stack/flowminer` (account `jdelac7`). `git push` goes through the SSH
  alias `github.com-account2`. Cancelling or re-running workflows needs the user's
  admin account in the browser.
- **Writing style.** No em dashes, sentence-case headings, plain words. This
  applies to comments, commit messages and docs. Frontend colours use design
  tokens only (`node frontend/scripts/check-design-tokens.mjs`).
- **Run what CI runs, locally.**
  - Backend: `env -u REDIS_URL ENV=development SECRET_KEY=ci-test-secret-key-long-enough
    DATABASE_URL="sqlite+aiosqlite:///:memory:" SYNC_DATABASE_URL="sqlite:///:memory:"
    python -m pytest -q`. The exit code is what counts; the project config hides
    the summary line.
  - Frontend: `npx tsc --noEmit && npm run build && node scripts/check-design-tokens.mjs`
    inside `frontend/`.

## Phase 0: setup and baseline

Do this once, before the tracks start.

1. **Test stack.** Run the clean install as a client would: clone the branch into
   a scratch directory, then `make init-env`, `make up`. Set
   `FLOWMINER_VERSION=<tag>` in `.env` so locally built images don't overwrite the
   pulled release tags. Keep a second stack (another compose project name and port)
   as the "existing install" for upgrade tests: install the last release, load data
   into it, then upgrade it.
2. **Datasets.** Load every sample in `docs/examples/` into its own project:
   - `running-example.csv`: 6 cases, small enough to check by hand. This is the
     golden log.
   - `sepsis.csv`: 1,050 cases, with resources and case attributes.
   - `HR_Onboarding.1.csv` and `HR_Onboarding.2.csv`: a pair for compare and
     drift.
   - `tpch_order_to_cash.csv`: order-to-cash.
   - `bpic2019_p2p.csv.gz`: about 1.5M events. This is the performance and
     stability log.
   - `container_logistics.json` and `sample-order-management.jsonocel`: OCEL 2.0
     logs.

   Also build synthetic logs with planted properties, so their correct answers are
   known. See Track 1.
3. **Inventory.** Generate it from the code, not from memory, and save it as
   `docs/audits/<date>/inventory.md`.
   - UI routes: `grep -oE 'path="[^"]+"' frontend/src/App.tsx`. 50 at the time of
     writing.
   - API: `GET /openapi.json` from the running backend gives every route with its
     method and parameters. There are 49 routers, about 80 of them mining and
     analytics endpoints.
   - The analyses in the hub and the palette: `ANALYSIS_ITEMS` in
     `components/AnalysisHub/AnalysisHub.tsx` and `ANALYSIS_PALETTE_GROUPS` in
     `components/ProcessMap/AnalysisPalette.tsx`.
   - Connectors: `backend/app/services/connectors/*_connector.py`. 18 at the time
     of writing.
   - MCP tools: `TOOLS` in `backend/app/mcp/server.py`. 12 at the time of writing.
   - Dashboard widget types: `components/Dashboard/registry.ts`.
4. **Baselines.**
   - CI status of the branch.
   - Backend test count.
   - Bundle size.
   - p50 and p95 latency of every mining endpoint on sepsis and on BPIC2019, using
     the harnesses in `backend/scripts/bench_*.py`.
   - Peak memory of the worker on BPIC2019.
   - One viewport screenshot of every route in light and dark mode.

## Track 1: every analytic

**Goal:** every number FlowMiner shows is correct, consistent everywhere it
appears, fast enough, and labelled honestly.

**Scope:** every mining and analytics endpoint in the inventory, every widget kind
(`backend/app/services/dashboard_metrics.py`), the Overview metrics, every MCP
tool, and the AI chat's tool answers.

**Method, for each analytic:**

1. **Ground truth.**
   - On `running-example.csv`, compute the expected result by hand or with a short
     independent pandas script, not with FlowMiner's own code.
   - Where pm4py has a reference implementation (discovery, conformance, variants,
     DFG, the declare and log-skeleton constraints), compare FlowMiner's output
     with a direct pm4py call.
   - Build one synthetic log per property, with the answer planted:
     - a single slow activity (bottleneck);
     - repeated activities (rework);
     - a process change at a known date (drift);
     - cases longer than N days (SLA breaches);
     - events processed together (batching);
     - the same resource on paired steps (four-eyes);
     - a resource handing work to another (social network);
     - known costs;
     - an empty log after filtering, a single case, duplicate timestamps, mixed
       time zones, cases spanning DST changes, and non-ASCII activity names.
2. **Consistency.** The same quantity must match wherever it appears: the UI page,
   the REST response, the dashboard widget, the Overview, the MCP tool, the
   scheduled-report email, and the AI chat answer. Earlier sessions found the same
   number labelled differently in different places, for example "throughput
   density" for events per case.
3. **Filters.** For every analytic, check that applying a filter changes the result
   the way it should, and that "filtered to 0 cases" is handled cleanly.
4. **Honesty.** The label, units, tooltip and description must say what is
   actually computed. Known examples:
   - Conformance fitness is about 1.0 when the model is discovered from the same
     log.
   - Period comparisons on historical logs swing wildly. On sepsis the change in
     median cycle time is +1,592% because the cases at the end of the log are long
     readmissions.
5. **Performance.** p95 latency on BPIC2019 against a budget: interactive views
   under 3 s with a warm cache and under 15 s cold. Find out which analytics need
   background jobs, caching or sampling. `discover_inductive` at about 43 s is
   still not ported to the Rust accelerator.
6. **OCEL.** Every analytic that accepts OCEL, directly or through flattening, on
   both OCEL samples.

**Output:** `docs/audits/<date>/analytics-scorecard.md`. One row per analytic, with
correctness (pass, wrong or unverified), consistency, filter behaviour, label
honesty, p95 on sepsis and on BPIC2019, and evidence (test file or script). Every
"wrong" row becomes a backlog item with a failing test attached.

## Track 2: every feature and screen (UI and UX)

**Goal:** every page is understandable, consistent and finished. It works in light
and dark mode, at common screen sizes, with the keyboard, and in every data state.

**Scope:** all 50 routes, every modal and popover, the dashboard builder, the
command palette, onboarding and tours, settings and admin pages, the shared
dashboard page, emails (scheduled reports), and error pages.

**Method:**

1. **Automated sweep.** A Playwright crawl of every route, run with a cheaper model.
   - Viewports: 1440x900, 1280x800, 1024x768 and 390x844.
   - Themes: light and dark.
   - Data states:
     - empty project;
     - small log;
     - large log;
     - filtered to zero;
     - error, by forcing a 500 with a route that points at a missing file;
     - slow, by throttling the network.
   - Capture console errors, failed requests, layout overflow (elements wider than
     the viewport) and text cut off with no tooltip.
   - Run axe-core on each page for accessibility.
2. **Task flows**, timed and noting friction:
   - first run;
   - upload, then a first insight;
   - connect a system;
   - build a dashboard from a template;
   - share it;
   - schedule an email;
   - drill down into a case;
   - compare two logs;
   - run a simulation;
   - an OCEL analysis;
   - invite a user;
   - upgrade the installation.
3. **Design review**, with the strongest model, of the screenshots:
   - Visual hierarchy, spacing rhythm, type scale, use of colour, chart
     choices against the `dataviz` skill's rules, density, consistency between
     similar pages, and microcopy (jargon, honest labels, plurals).
   - Use the `interface-design:audit` and `interface-design:critique` skills.
   - Compare with the earlier audits in `docs/audits/` and `docs/audit/`, and with
     the UX/IA audit of 2026-06-09. Record what they flagged that is still true.
4. **Known open items to confirm:**
   - The Add Widget dialog opens scrolled partway down.
   - KPI sparklines break into fragments on very small logs, because buckets with
     no completed case are null.
   - The process view's header cards don't reflect the active filters.
   - The Cases tab list isn't filtered by a drill-down; only the selected case
     opens.
   - Upgrade instructions in the header comment of `docker-compose.yml` drop the
     localhost override. The README has no upgrade section.

**Output:** `docs/audits/<date>/ux-findings.md`, with severity (blocker, major,
minor, polish), a screenshot path for each finding, the route, and a proposed fix.
Also `docs/audits/<date>/a11y.md` with the axe results grouped by rule.

## Track 3: research into missing features

**Goal:** a ranked, evidence-backed list of what FlowMiner should build next, and
what it should deliberately not build.

**Method:**

1. **Competitors.** For each, use the public docs, release notes, pricing pages,
   G2 and Gartner Peer Insights reviews, YouTube demos and community forums:
   - Celonis (including its object-centric and AI features)
   - SAP Signavio Process Intelligence
   - Apromore
   - UiPath Process Mining
   - Microsoft Power Automate Process Mining (formerly Minit)
   - IBM Process Mining
   - Fluxicon Disco
   - QPR ProcessAnalyzer
   - Mehrwerk mpmX
   - ABBYY Timeline
   - Everflow
   - ProM and pm4py, as the open-source baseline

   Build a feature matrix of the capabilities buyers mention most, such as
   connectors, object-centric mining, simulation, action flows, prediction, AI
   copilots, task mining and governance. Use the Gartner Magic Quadrant for
   Process Mining Platforms (the latest edition) as a check on what analysts
   expect.
2. **Scientific literature.** Prefer 2023 to 2026 work. Venues to cover:
   - ICPM (International Conference on Process Mining), including its proceedings
     and workshops;
   - the BPM conference;
   - CAiSE;
   - the journals Information Systems, Decision Support Systems, BISE, and IEEE
     TKDE and TSC;
   - the IEEE Task Force on Process Mining.

   Seed topics, each to be checked against what FlowMiner already has:
   - object-centric process mining and the OCEL 2.0 standard;
   - predictive and prescriptive process monitoring, and explaining predictions;
   - causal process mining;
   - stochastic conformance checking;
   - streaming and online process mining;
   - privacy-preserving process mining (differential privacy on event logs);
   - concept drift detection;
   - discovering simulation models from event logs (Simod-style);
   - queue mining;
   - event log data-quality patterns;
   - LLMs for process mining, including their benchmarks;
   - process querying.

   Seed references, which the research agent must verify (title, authors, year,
   venue) before citing:
   - van der Aalst, *Process Mining: Data Science in Action* (2016).
   - Suriadi et al., "Event log imperfection patterns for process mining",
     Information Systems (2017).
   - Leemans, Fahland, van der Aalst on the Inductive Miner family (2013 onward).
   - Augusto et al. on Split Miner (2017, 2019).
   - Teinemaa et al., "Outcome-oriented predictive process monitoring: review and
     benchmark", ACM TKDD (2019).
   - Tax et al., "Predictive business process monitoring with LSTM neural
     networks", CAiSE (2017).
   - Camargo et al. on Simod, automated discovery of simulation models.
   - Mannhardt et al. on differential privacy for event logs (2019).
   - Bose et al. on concept drift in process mining (2014).
   - Berti and colleagues on the OCEL 2.0 specification, and on PM-LLM-Benchmark
     for LLMs on process mining tasks (2024).

   For each relevant paper, write one paragraph: what it proposes, evidence it
   works, whether pm4py or another library implements it, and what building it
   into FlowMiner would take.
3. **Other sources:**
   - r/processmining and the process mining LinkedIn groups;
   - pm4py issues and its roadmap;
   - Stack Overflow;
   - complaints in competitors' reviews (these show what buyers miss);
   - FlowMiner's own customer reports.
4. **Earlier conclusions.** Reuse `docs/audits/competitive-ux-audit-2026-06-10.md`
   and `docs/audits/fable5-audit-2026-06-10.md`. Note which of their
   recommendations are done (for example, the demo is live and the release
   pipeline now works) and which are still open.

**Output:** `docs/research/<date>-feature-gaps.md` containing:
- the competitor matrix (FlowMiner column marked missing, hidden, broken or done);
- the literature notes, with verified citations;
- a ranked list of opportunities with impact, effort, how much each sets FlowMiner
  apart, and evidence;
- an explicit "don't build" list with reasons.

## Track 4: MCP quality and visualizations in chat

**Goal:** an AI client using the FlowMiner MCP server gives correct, well-grounded
answers. Tool choice is right, numbers and units are right, nothing is made up,
and answers come back in reasonable time. Prototype charts and maps inside the
chat.

**Setup:**
- Register the server with Claude Code: `claude mcp add flowminer -- docker exec -i
  -e FLOWMINER_MCP_USER_EMAIL=<user> <backend-container> python -m app.mcp.server`.
  Also register it in Claude Desktop if available. Optionally test another client
  (Cursor, or the ChatGPT connectors) to catch problems specific to one client.
- The server is stdio only, `mcp` 2.x, read-only, with 12 tools. See
  `docs/guides/mcp-claude-desktop.md`.

**Method:**

1. **Prompt suite**, at least 40 prompts in `docs/audits/<date>/mcp-prompts.md`,
   each with the expected answer computed from the REST API:
   - discovery ("which logs do I have");
   - headline numbers;
   - bottlenecks and waiting time;
   - variants;
   - rework;
   - conformance (including asking what fitness means);
   - KPIs and trends (with an SLA given in the prompt);
   - dashboards ("what does my Ops dashboard say");
   - comparing two logs;
   - questions that are ambiguous, or about a log the user can't access;
   - questions that need a tool that doesn't exist yet (the model must say so, not
     guess);
   - adversarial prompts (prompt injection placed in activity names or log names).
2. **Scoring.** Score each answer 0 to 2 on correctness, tool choice, unit
   handling, grounding (no invented numbers) and usefulness. Record latency and
   the number of tool calls. Run each prompt 3 times to measure variance. Use a
   cheaper model for the runs and the strongest model to grade against the expected
   answers.
3. **Tool design changes**, driven by the failures:
   - descriptions;
   - parameter names and defaults;
   - output size (truncate large logs, paginate);
   - `outputSchema` plus `structured_content` for machine-readable results;
   - error messages;
   - missing tools. Candidates: compare two logs; drift; root cause; a case lookup;
     filters as tool parameters; activity detail.
4. **Visualizations in chat.** Prototype each option and compare across clients:
   - **(a)** `ImageContent`: PNG charts rendered on the server (process map,
     trend, histogram).
   - **(b)** Text diagrams, for example Mermaid flowcharts for the
     directly-follows graph, for clients that render them.
   - **(c)** MCP Apps / interactive UI resources. The installed SDK 2.3 has an
     `mcp.server.apps` module, so check what Claude and other clients render
     today.
   - **(d)** Returning a FlowMiner deep link that opens the exact view.

   Judge each on readability, client support, payload size and how much code it
   needs.
5. **Transport and access options**, as proposals only:
   - streamable HTTP with per-request auth (API keys exist under
     `/api/v1/api-keys`), so one server can serve many users;
   - write tools behind explicit confirmation.

   Write tools need the user's explicit go-ahead. The user chose not to adopt open
   PR #1, which adds 22 write tools. Treat it as reference material only.

**Output:**
- `docs/audits/<date>/mcp-quality.md` with per-prompt scores, the failure analysis,
  the tool changes made or proposed, and before-and-after scores.
- A short design note on the chosen in-chat visualization approach, with
  screenshots from each client.

## Track 5: stability

**Goal:** fresh installs and upgrades keep working, the app survives load and
partial failures, and CI catches regressions before customers do.

**Method:**

1. **Dependency drift (the top risk).** In one session, three unpinned dependencies
   broke fresh builds:
   - SQLAlchemy 2.1 changed its default PostgreSQL driver;
   - a newer FastAPI rejected a handler that returned `None`;
   - `mcp` 2.x removed the API the server used.

   Introduce a real lockfile for the backend (for example `uv pip compile` to a
   locked `requirements.lock`, used by the Dockerfile) with a scheduled job that
   proposes upgrades and runs the full suite. Then do the same audit for
   `frontend/package-lock.json`, which is already locked, and for the base images.
2. **CI coverage.** Make `main` green, then add:
   - the Docker image build;
   - an end-to-end smoke test: Playwright against `docker compose up` doing
     register, upload, map, mine and open a dashboard;
   - Alembic upgrade and downgrade on Postgres;
   - an MCP stdio smoke test;
   - the design-token check;
   - arm64 builds on native runners (`ubuntu-24.04-arm`), merged into one
     multi-arch tag. `release.yml` is amd64-only for now.
3. **Load and performance.**
   - k6 or locust against the API with 10 to 50 concurrent users on sepsis and
     BPIC2019.
   - Dashboards with 10 or more widgets and auto-refresh on.
   - Several workers: the result cache is in-process unless Redis is used, so check
     whether workers share results.
   - Memory limits per container and what happens when they're hit.
4. **Failure injection.** Kill Redis, Postgres or the worker in the middle of a
   request. Fill the disk. Make the LLM provider slow or wrong. Expire the JWT while
   a request is in flight. Drop WebSocket connections. Each should produce a clear
   error and recover, with no corrupted state.
5. **Long-running work.** Celery tasks: stats computation, connector syncs, Beat
   schedules (some used to crash), scheduled reports, drift and anomaly tasks.
   Check retries, timeouts and visibility.
6. **Upgrades.** Upgrade v0.1.0 and v0.1.1 installs with data to the new build.
   Check that the migration runs, the data survives, and the documented upgrade
   command works.
7. **Backup and restore.** Run `make backup` and `make restore-test`. Check the
   encryption-key trap: restoring a database without the matching
   `FLOWMINER_ENCRYPTION_KEY` makes stored credentials unreadable, with no error.
8. **Frontend.** Error boundaries on every route. Memory growth of a dashboard left
   open for an hour with auto-refresh. Behaviour offline and when the API is down.

**Output:** `docs/audits/<date>/stability.md`, with each scenario, its result, the
evidence, and the fix or follow-up. Plus the CI and lockfile changes as code.

## Track 6: security audit

**Goal:** no tenant can see or change another's data, no role can exceed its
rights, and the external surfaces (uploads, connectors, webhooks, AI, MCP, share
links) can't be abused.

**Method.** Start with a threat model. Then use the ASVS-style checklist below,
with a proof-of-concept test for each finding.

1. **Tenant isolation.** Write one test, generated from `/openapi.json`, that calls
   every route that takes an id as another user, and asserts 403 or 404. The search
   endpoint leaked other tenants' names until this branch, so expect more.
2. **Roles.**
   - Build the matrix of admin, analyst and viewer against every write route.
     Known gap: `require_analyst` exists but only the template routes use it, so
     viewers can write through the REST API (and therefore through anything built
     on it).
   - Team membership changes, deactivated users, admin-only routes.
3. **Authentication.**
   - JWT lifetime, revocation and the algorithm in use.
   - Password policy and reset tokens.
   - Account activation.
   - SSO and SAML (signature validation, replay).
   - API keys (scope, hashing, rotation).
   - Login rate limits.
4. **Sharing.** Entropy of share tokens. Revocation when sharing is turned off.
   What a shared dashboard exposes (it applies the project privacy settings for the
   viewer role). Whether the share endpoint can be used to enumerate data.
5. **Outbound requests (SSRF).**
   - Connectors, webhooks (validated when sent by `notifier.py`, not when an alert
     is created), and the AI web tools if they are ever added.
   - The DNS-rebinding window between `validate_public_url` checking an address and
     the actual connection.
   - Redirects.
6. **Uploads and exports.**
   - Path traversal.
   - Decompression bombs (gzip, xlsx, parquet).
   - Parser exploits.
   - Size limits.
   - Formula injection in CSV and Excel exports.
   - The `UPLOAD_DIR/<project_id>/` layout that the SQL sandbox relies on for its
     ownership check.
7. **SQL sandbox.** Escape attempts, reading other tenants' staging files, access
   to system tables, resource exhaustion.
8. **AI and MCP.**
   - Prompt injection through activity names, case attributes and uploaded data
     into the chat and MCP answers.
   - Whether an injected instruction can make a tool call that leaks data, for
     example data placed in a URL.
   - Each MCP tool's access checks. The tests in `tests/test_mcp_server.py` cover
     the current tools.
9. **Secrets.**
   - The encryption key and how settings are stored.
   - API keys never returned by the API.
   - Logs never contain tokens. The WebSocket token used to appear in nginx access
     logs; fixed on this branch.
   - `gitleaks` over the full history.
10. **Platform.**
    - Security headers and CSP in `frontend/nginx.conf`.
    - CORS, cookie flags, rate limits.
    - Demo-mode write guard bypasses.
    - Containers: non-root (already), read-only filesystems where possible,
      capabilities.
    - `pip-audit`, `npm audit` and a container scan (Trivy) of both images.

**Output:** `docs/audits/<date>/security.md`, with severity (critical, high,
medium, low), the affected routes, a PoC test path, the fix, and the regression
test. Critical and high findings block any release until fixed.

## Track 7: triage, fixes, verification and release

1. **Backlog.** Merge every track's findings into `docs/audits/<date>/backlog.md`.
   Deduplicate, assign severity, size each item, and group them into fix waves with
   disjoint files.
   - Wave 1: security critical and high, and anything that blocks a client.
   - Wave 2: wrong analytics and stability.
   - Wave 3: UX majors and the MCP changes.
   - Wave 4: new features from Track 3, only the ones the user picks.
2. **Each fix** ships with a test that failed before it. The commit message says
   what was wrong and why the fix works.
3. **After each wave:** the full backend suite, the frontend checks, the client-path
   test (fresh install and upgrade), and a browser pass over the screens the wave
   touched.
4. **Release.** The changelog entry, release notes, and a version bump in compose,
   `.env.example` and the Helm chart. Then ask the user before pushing, merging or
   tagging. After a release, check that the published images can be pulled without
   logging in and that every channel tag points at the new release.

## Client-path test (used by every track)

1. **Fresh install.**
   - Clone the branch into an empty directory.
   - Run `make init-env` and set `DEMO_MODE=0`.
   - Run `make up`, which pulls the images, or builds from source with a distinct
     `FLOWMINER_VERSION`.
   - Register the first user, create a project, upload `running-example.csv`
     through the project page's Upload button, map the columns, and start mining.
   - Open the process map, the Overview and a dashboard from a template.
2. **Upgrade with data.**
   - Start from the previous release with a project, a log, a dashboard and a
     scheduled report.
   - Run the documented upgrade commands exactly as written.
   - Check that migrations ran, the data survived, the UI is reachable on the same
     port, and the new features work on the old data.
3. **MCP.** Connect over `docker exec -i` with a real MCP client and call every
   tool.

## Carried-over open items (December 2026)

Start the backlog with these; each one is confirmed but not fixed:

- **Security.** Viewers can write through the REST API (`require_analyst` is used
  only on templates).
- **Security.** Webhook URLs aren't validated when an alert is created, only when
  it is sent. The URL guard has a DNS-rebinding window.
- **Stability.** Most backend dependencies are unpinned. Fresh builds keep picking
  up new versions.
- **Stability.** There are no arm64 images, and the "Docker images build" CI job
  hasn't completed a run recently.
- **Analytics.**
  - Period-over-period changes on historical logs are noisy, and need guidance or a
    better default period.
  - Without a reference model, conformance only checks a log against a model
    discovered from that same log.
- **UX.** The items under Track 2, step 4.
- **Docs.** The upgrade instructions in `docker-compose.yml` lose the port mapping
  for `make up` installs. The README has no upgrade section.

## Running this plan

- **Order.** Phase 0 first. Tracks 1, 2, 5 and 6 can then run in parallel, each in
  its own worktree, writing findings only. Tracks 3 and 4 can start at the same
  time; Track 4 benefits from Track 1's ground-truth answers. Track 7 starts when
  the finding tracks are done, or earlier for critical security issues.
- **Agents.** A practical split:
  - one crawler and screenshot agent (cheaper model);
  - one analytics verifier per area (discovery and conformance, performance and
    time, organization and social, prediction and simulation, OCEL), each writing
    tests;
  - one research agent per competitor group plus one for the literature;
  - one MCP prompt runner (cheaper model) and one grader (strongest model);
  - one security agent per checklist section;
  - one synthesis pass (strongest model) per track.
- **Done means:**
  - every analytic has a scorecard row backed by a test;
  - every route has been seen in both themes and at four screen sizes;
  - the feature-gap report has verified sources;
  - the MCP suite scores at least 85% on correctness and grounding;
  - no critical or high security findings are open;
  - CI is green with the E2E, migration and MCP smoke jobs;
  - the client-path test passes for a fresh install and an upgrade.
