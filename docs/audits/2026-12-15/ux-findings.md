# UX findings (Track 2, 2026-12-15)

Branch `feat/dashboard-overhaul` at 1a3bf09. Every finding below was reproduced in a browser
unless it says "verified in code". Screenshots are in `docs/audits/2026-12-15/screenshots/`.
Accessibility results from axe are in `a11y.md`; this file links to them where they matter.

## How this was run

- **Stacks.** The shared stack on port 3000 was saturated for most of the session. Other
  tracks were running alignment jobs on sepsis, and `/auth/me` took 2 to 51 s. Its backend
  also restarted once (20:06 local time) while my bpic2019 crawl and other tracks' work
  were running. I can't tell which request killed it, so I stopped crawling there. All
  crawls and flows ran on a private stack, `fmux` on port 3200. It used the same
  `dev-overhaul` images, an empty database, and the example logs uploaded through the API.
  The first-run flow used that empty database, so the first registered user became admin
  as a real client's would.
- **Automated sweep.** `frontend/e2e-audit/crawl.cjs`, run with Playwright and axe-core.
  - 448 loads: all 56 routes as admin at 1440x900, 1280x800, 1024x768 and 390x844, in light
    and dark themes.
  - Axe at 1440 in both themes.
  - 104 more loads at 390 with the navigation drawer closed.
  - 133 data-state loads:
    - small log (running_example, 6 cases);
    - filtered to zero;
    - bad ids (404);
    - every analysis call forced to 500;
    - slow network (600 ms latency, 1 Mbit/s);
    - an empty project.
  - 30 role loads as viewer and analyst.
  - 21 large-log loads (bpic2019, 251,734 cases, 1.6M events).
- **Checks.** `frontend/e2e-audit/checks.cjs` holds 11 expected-failure checks, tagged
  with their finding ids and strict like pytest's xfail, plus 3 regression checks. Its last
  run gave 11 XFAIL, 3 PASS.
- **To re-run.** Read the header of `frontend/e2e-audit/lib.cjs`. Credentials come from
  `AUDIT_ENV`, never from the repo.

Severity uses the Track 2 scale. In the common scale, blocker is critical, major is high,
minor is medium or low, and polish is polish.

| Severity | Count |
|---|---|
| Blocker | 2 |
| Major | 23 |
| Minor | 32 |
| Polish | 8 |
| Total | 65 |

The 7 accessibility findings (U-063 to U-069) are counted here and described in `a11y.md`.

## Known open items from the plan (Track 2, step 4)

| Item | Status | Finding |
|---|---|---|
| Add Widget dialog opens scrolled partway down | Confirmed. The modal body opens at scrollTop 232 of 862, and the connector wizard has the same bug (146 of 776). The cause is shared: `components/common/Modal.tsx:93-97` focuses the first input or select without `preventScroll`. | U-012 |
| KPI sparklines break into fragments on very small logs | Confirmed on running_example. Median case duration and Rework rate render as a dash and a stray stroke. | U-038 |
| Process view header cards ignore active filters | Confirmed. With a chip filter that leaves 11 of 16 activities on the map, the cards still read 1,050 cases, 28d 11h and 16 activities. | U-005 |
| Cases tab isn't filtered by a drill-down | Confirmed. After a drill-down to "Release B", 20 of 20 listed cases never reach Release B. | U-006 |
| Upgrade instructions drop the localhost override; README has no upgrade section | Confirmed. `docker-compose.yml:7-8` recommends `docker compose pull && docker compose up -d`, which leaves out `-f docker-compose.localhost.yml`, and that file is what `make up` uses to publish port 3000. README.md has no upgrade section, and there is no `make upgrade`. | U-049 |

## Earlier audits: what is still true

| Earlier finding | Source | Status now |
|---|---|---|
| AI with no key shows a raw env-var and prompt dump as the executive briefing | 06-10 G5, Fable #2 | **Still true** on Mission Control and in Ask AI (U-003). Mission Control still doesn't read `llm_configured`. |
| Data-quality card is skipped because upload goes straight to Mission Control | 06-10 G2 | **Still true** in code. `MissionControlPage.tsx` has no data-quality reference, and `UploadPage.tsx:212` still navigates there (U-051). |
| ProcessView is the densest screen (about 21 controls before the map) | 06-10 G3 | **Still true.** At 1024 px the map gets about 130 px of height (U-028). |
| Three parallel filter systems | 06-10 G4, 06-02 UX-M3 | **Still true**, and they now disagree on screen (U-017). |
| Connector Test Connection requires saving first | 06-10 G7 | **Still true** (U-044). |
| `/` shortcut broken; ShortcutsModal omits Cmd/Ctrl+K | 06-10 G8 | **Fixed.** `/` focuses palette search, and the modal lists Ctrl K. |
| Tour backdrop-click ends the tour for good | 06-10 G8 | Not retested. Escape doesn't close the tour (U-021). |
| `100vh` canvases clip on mobile | 06-10 G8 | **Still true** in code: `ProcessViewPage.tsx:480`, `SocialNetworkPage.tsx:297`, `SimulationPage.tsx:107` and `ProcessAnimationPage.tsx:228` (U-050). |
| Deep analyses findable only through Cmd-K | 06-10 G1, 06-09 IA audit | **Partly fixed.** The sidebar now has an "Active log" group and an "All analyses" entry. Causal Map, Drift, Simulation, ROI and Pulse are still palette-only. |
| `aria-current` missing on sidebar | 06-02 UX-M5, UX-H9 | **Fixed** (`Sidebar.tsx:222`). |
| Breadcrumb drops ids and leaves one-word crumbs | 06-02 UX-L1 | **Still true** in another form: the header shows raw slugs such as "Ocpm", "Automation Roi" and "Cases At Risk" (U-056). |
| Templates page blank until an admin clicks seed | 06-10 G12 | Still requires the click in code (`TemplatesPage.tsx:69`). Not retested in the UI. |
| Collaboration: `@mention` is a placeholder | Fable #15 | Not retested. |

## Task flows

Times are machine time on the private stack while no crawl was running, unless noted. Click
counts include form submits.

| Flow | Clicks | Time | Result and friction |
|---|---|---|---|
| First run (register on an empty install) | 2 + 4 fields | 5.2 s to land on Projects | Works. The login page says "Welcome back" to the very first visitor and has no forgot-password link (U-061). A 4-step tour starts. Step 3 calls Overview "your starting point", but users land on Projects (U-055). |
| Upload, then first insight | 8 | about 25 s | Works. Auto-mapping guessed all 5 columns right. "New project + upload" stops at the project page (U-011). Start Mining lands on Mission Control, whose first panel is the raw LLM prompt dump (U-003). The data-quality card never shows (U-051). |
| Connect a system (Jira) | 6 | n/a | **Blocked.** Create always fails with a 422 because the wizard never sends `project_id` (U-002). Before that, the form opens scrolled (U-012), Test Connection is disabled until after saving (U-044), and Next accepts empty required fields (U-044). |
| Dashboard from a template | 4 | 7.5 s to a rendered dashboard | Works and looks good. The scope defaults to the newest project (an OCEL-only one) and says it has no logs (U-013). |
| Share it | 2 | 3.5 s | Works. One checkbox, then the link and a Copy button. |
| Schedule an email | 3 + recipients | 2.6 s | Says "Report scheduled" and "Active". On this install SMTP is not configured, so nothing will ever be sent, and nothing says so (U-008). |
| Drill down to a case | 4 | 25 s to the process view during the crawl, about 2 s when idle | Bottleneck row, process view, Cases tab, case. The header cards and the Cases list ignore the drill-down (U-005, U-006). The two filter UIs disagree (U-017). The case timeline works. |
| Compare two logs (hr1, hr2) | 3 + project switch | 8 s | Partial. "Compare Logs" opens a KPI benchmark for the current project. No view compares two logs' maps (U-015). `/comparison` only splits one log by an attribute. |
| Simulation | 2 | 13 s | Runs. A no-op change shows a red "+1.8%" and "-550 cases" (U-009). |
| OCEL analysis | 5 | 10 s | Works once found. `/ocpm` doesn't list the OCEL logs already uploaded, so I had to go Projects, then the project, then the log (U-016). |
| Invite a user | n/a | n/a | **Missing.** No invite, team or membership screen exists (U-007). |
| Upgrade (read only) | n/a | n/a | The documented commands drop the port mapping. README has no upgrade section, and the UI shows no version (U-049). Migrations do run on start (`backend/app/database.py:67`). |

## Findings

Each finding has a severity, route, what happens, what should happen, evidence, a fix and a
size. Gaps are labelled missing, exists but hidden, or exists but broken.

### Blocker

#### U-001 Opening Conformance or Process Health on a mid-size log freezes the whole app

- **Where:** `/conformance/:id` and `/health/:id`. Both call `GET /mining/conformance/{id}`,
  which defaults to `method=auto` (`backend/app/api/mining.py:317`). Auto picks full
  alignment for any log under 50,000 events (`backend/app/services/mining_engine.py:240-250`).
  It runs inside the API process, which has one uvicorn worker (`docker-compose.yml:174`).
- **What happens:**
  - On sepsis (15,214 events, 846 variants) one request runs pm4py alignment for minutes
    (log line: `aligning log, completed variants :: 4% 31/846 [00:36<07:41]`).
  - Every page load starts another run, and nothing deduplicates them. My crawl opened the
    two pages 16 times, and the backend log then showed runs with ETAs of 4 to 5 hours.
  - While they run, every other request waits. `/auth/me` took 7 to 33 s, so every route
    showed only the full-screen "Loading FlowMiner..." gate. My stack stayed unusable until I
    restarted its backend.
  - The shared stack showed the same symptom from other tracks' alignment runs: `/auth/me`
    took 24 s and later 51 s.
- **Should:** an interactive page should never start an unbounded job in the request
  thread. Use token replay by default and offer alignment as an explicit background job,
  with progress, deduplication and a cancel button.
- **Evidence:**
  - `docker logs fmux-backend-1` (alignment progress bars, many at once);
  - `curl -w %{time_total}` on `/api/v1/auth/me`;
  - screenshot `screenshots/U-001-conformance-sepsis-stuck.webp` (the auth gate while the
    backend is busy);
  - the crawl sets `alignLog` to the 6-case log for these two routes for this reason
    (`crawl.cjs`, `defaultIds`).
- **Fix:**
  - default the page call to `token_replay`;
  - move alignment and decomposed alignment to Celery with a per-log lock and job status;
  - render the app shell before `/auth/me` resolves (see U-027).
- **Size:** M. Track 5 should own the worker side.

#### U-002 Creating a connector from /connectors always fails

- **Label:** exists but broken.
- **Where:** `/connectors`, New Connector wizard. `frontend/src/pages/ConnectorsPage.tsx:146-153`
  builds the payload without `project_id`, and the API requires it.
- **What happens:** every source type ends at step 3 with the toast "Failed to create
  connector". The API answers `422 {"loc":["body","project_id"],"msg":"Field required"}`.
  The getting-started card "Set up a connector" leads here, so "connect a system" cannot be
  done from the UI at all.
- **Should:** the wizard asks which project the data goes to, defaulting to the current
  project, and sends `project_id`.
- **Evidence:**
  - `checks.cjs` U-002 (XFAIL; the 422 body is printed);
  - `screenshots/U-002-connector-create-failed.webp`.
- **Fix:** add a project select to step 3, pass `project_id`, and show the server's
  validation message in the toast.
- **Size:** S.

### Major

#### U-003 With no LLM configured, Mission Control and Ask AI print the raw prompt

- **Where:** `/mission-control/:id` (Executive briefing) and the Ask AI panel on every log
  page.
- **What happens:** the first panel a new user sees after Start Mining reads "⚠️ No LLM
  provider is configured, set FLOWMINER_LLM_PROVIDER to ..." and then dumps the prompt
  ("Write a report on this process from the data below. Total cases: 6 ...").
  - Ask AI shows "Thinking..." for about 20 s and then the same dump.
  - The text comes from `_null_complete` in `backend/app/services/ai/llm.py:477-492`.
  - The 06-10 audit flagged this as G5 and it is unchanged.
- **Should:** a short card saying AI answers are off, with a link to Settings, AI, and no
  prompt text.
- **Evidence:**
  - `checks.cjs` U-003 (XFAIL);
  - `screenshots/U-003-mission-control-llm-dump.webp`;
  - `screenshots/U-003-ask-ai-dump.webp`.
- **Fix:** return a structured `llm_configured: false` from the narrate and chat endpoints,
  and render a setup card in MissionControlPage and FloatingAIChat.
- **Size:** S.

#### U-004 AI context and insight copy contain wrong or unreadable numbers

- **Where:**
  - `backend/app/api/ai.py:256`, the prompt builder used by Ask AI, the briefing and the MCP
    `ask_natural_language` path;
  - the insight cards in the Ask AI panel and on Mission Control.
- **What happens:**
  - Every top variant is listed as "(0 cases)". The code reads `v.get('case_count')`, but
    `/mining/variants` returns `frequency`. Every LLM answer about variants therefore starts
    from wrong counts.
  - Durations go to the model as raw seconds ("avg 7063079s").
  - Insight copy on sepsis says "takes 81.7d on average, which is 38365% longer than the
    median activity duration".
  - Another card says "The handoff ... averages 112.8d, 396% of total case duration". A
    handoff can't take longer than the cases it belongs to.
- **Should:** correct counts, human durations, and comparisons a reader can use ("81.7 days
  against a median of 5 hours").
- **Evidence:**
  - `screenshots/U-003-ask-ai-dump.webp` (the "(0 cases)" lines);
  - `screenshots/U-004-insight-copy-numbers.webp`;
  - `GET /api/v1/mining/variants/{id}` returns `frequency`.
- **Fix:** read `frequency` and format durations in `_build_context`. Check the handoff-share
  formula in the insight generator; Track 1 should verify it.
- **Size:** S.

#### U-005 Process view header cards ignore active filters

- **Where:** `/process/:id`.
- **What happens:** with a chip filter (Activity: Release B) the map shrinks to 11 nodes and
  30 edges. The cards still read CASES 1,050, AVG CYCLE TIME 28d 11h and ACTIVITIES 16, and
  the title line still says "1,050 cases".
- **Should:** the cards show the filtered numbers, with a "filtered" marker and the
  unfiltered total in small text.
- **Evidence:**
  - `checks.cjs` U-005 (XFAIL);
  - `screenshots/U-005-header-ignores-filter.webp`.
- **Fix:** compute the header statistics from the filtered query (the same
  `toProcessFilter()` the map uses).
- **Size:** M.

#### U-006 Cases tab ignores the active filter or drill-down

- **Where:** `/process/:id`, Cases tab.
- **What happens:** after a drill-down to "Release B", the list still shows every case
  (case AA ends at IV Antibiotics). Only clicking a single case opens it.
- **Should:** the list shows only matching cases and says how many match.
- **Evidence:**
  - `checks.cjs` U-006 (XFAIL; "20 of 20 listed cases never reach Release B");
  - `screenshots/U-006-cases-tab-unfiltered.webp`.
- **Fix:** pass the filter query to the cases endpoint.
- **Size:** M.

#### U-007 There is no way to invite a user or manage teams in the UI

- **Label:** invite is missing; teams and project sharing exist but are hidden (API only).
- **Where:** `/admin/users`, and anywhere a project is shared.
- **What happens:**
  - The Users page lists users and changes roles, but has no invite button.
  - There is no screen for teams, team members or project membership.
    `POST /teams/{id}/members` exists, but no frontend file calls `/teams`.
  - The only way in for a colleague is to self-register at `/register`, which is open to
    anyone who can reach the server. It creates an analyst (`backend/app/api/auth.py:74`),
    and there is no setting to turn registration off.
  - The dashboard scope dialog says "Project members can open it", but users can't make
    anyone a project member.
- **Should:**
  - an admin can invite by email with a role;
  - a project or team settings page manages members;
  - an instance setting controls open registration.
- **Evidence:**
  - `screenshots/U-007-users-no-invite.webp`;
  - `grep -rn "/teams" frontend/src` finds nothing.
- **Fix:**
  - invite endpoint plus email, or a copyable invite link when SMTP is off;
  - a members tab on the project page;
  - an `ALLOW_REGISTRATION` setting.
- **Size:** L. Track 6 should judge the open-registration default.

#### U-008 Scheduling an email gives no warning when the server can't send mail

- **Label:** exists but hidden.
- **Where:** Dashboard, Schedule email; `/scheduled-reports/:projectId`.
- **What happens:**
  - With `SMTP_HOST` empty (the default `.env`), the dialog confirms "Report scheduled ...
    goes out weekly to ops@example.com".
  - The Scheduled reports list marks the report "Active".
  - Nothing will ever be delivered. Settings, Health already knows SMTP is disabled
    (`components/Settings/HealthTab.tsx:121`).
- **Should:** the dialog and the list say "Email is not set up on this server; reports won't
  send until an admin configures SMTP", with a link to Health.
- **Evidence:**
  - `checks.cjs` U-008 (XFAIL);
  - `screenshots/U-008-schedule-no-smtp-warning.webp`.
- **Fix:** read the SMTP status from the system health endpoint in `ScheduleEmailDialog` and
  `ScheduledReportsPage`.
- **Size:** S.

#### U-009 Simulation shows effects for a change that changes nothing

- **Where:** `/simulate/:id`, Monte Carlo.
- **What happens:**
  - The default modification (Scale Duration 1.00x) is a no-op.
  - Running it shows "+1.8% avg case duration" in red and "-550 cases".
  - The run made 500 traces and compared them with the 1,050 real cases, so every row of
    the activity table shows about -50% and the totals are coloured as losses.
  - The cost calculator below shows "As-is cost $35.87M" with every $/hr field empty.
- **Should:** comparing the simulated baseline with the simulated scenario at the same trace
  count. A no-op shows "no change" within a stated interval, and sample size is never
  coloured as an effect.
- **Evidence:** `screenshots/U-009-simulation-noop-effect.webp`.
- **Fix:**
  - simulate the baseline too and default the trace count to the log's case count;
  - show a confidence band;
  - hide the totals delta;
  - show the default hourly rate next to the cost table.
- **Size:** M. Track 1 should check the model itself.

#### U-010 Below 1024 px the navigation drawer covers every page on load

- **Where:** every signed-in route at 390 x 844 (and any width under the `lg` breakpoint).
- **What happens:** `sidebarOpen` starts as `true` (`frontend/src/store/uiStore.ts:85`). On
  small screens the sidebar is an overlay with a backdrop, so 102 of 104 mobile loads opened
  with the page hidden behind the drawer.
- **Should:** the drawer starts closed below `lg` and closes after navigation.
- **Evidence:**
  - `checks.cjs` U-010 (XFAIL);
  - `results-mobile` (`drawerOpenOnLoad`);
  - `screenshots/U-010-mobile-drawer-open.webp`.
- **Fix:** initialise `sidebarOpen` from `matchMedia('(min-width:1024px)')` and close it on
  route change on small screens.
- **Size:** S.

#### U-014 Drift finds no windows on sepsis and blames the log

- **Label:** exists but broken.
- **Where:** `/drift/:id`.
- **What happens:**
  - On sepsis (1,050 cases over 19 months) the page shows 0 windows, 0 drift points and "No
    windows could be built. The log may be too small or lack timestamps."
  - The API returns `total_windows: 0` for the default (auto) window and for `window=month`.
    `window=week` returns windows.
- **Should:** auto picks a window that yields windows, and the empty message names the real
  reason (for example "fewer than N cases per window").
- **Evidence:**
  - `checks.cjs` U-014 (XFAIL);
  - `node api.cjs GET /mining/drift/<sepsis>?window=month` gives 0 windows;
  - `screenshots/U-014-drift-no-windows.webp`.
- **Fix:** Track 1 to find why month windows come back empty, then fix the auto rule and the
  copy.
- **Size:** S to M.

#### U-015 Two logs can't be compared at the process level

- **Label:** missing (map comparison between two logs); exists (KPI benchmark).
- **Where:** sidebar "Compare Logs" (`/benchmark/:projectId`) and `/comparison/:id`.
- **What happens:**
  - "Compare Logs" opens "Cross-Process Benchmark": a bar chart and table of cases,
    variants, average duration and an unexplained "Duration percentile" (50 and 0).
  - `/comparison` splits one log by an attribute.
    - Its default split column is the case id (Employee_ID).
    - Group values are free-text boxes with no suggestions.
  - `POST /mining/compare` only takes one `event_log_id`.
  - Nothing shows hr1 and hr2 maps side by side or highlights added and removed paths, which
    is what Celonis and Apromore users expect from "compare".
- **Should:** pick two logs and get a map diff with frequency and duration deltas. In
  `/comparison`, offer value pickers.
- **Evidence:**
  - `screenshots/U-015-benchmark-kpi-only.webp`;
  - `screenshots/U-015-comparison-split-only.webp`.
- **Fix:**
  - extend `/mining/compare` to accept two log ids, reusing the split diff;
  - rename the sidebar item to "Benchmark" or route it to the new view;
  - add a value dropdown.
- **Size:** M.

#### U-017 The process view has two filter systems that disagree

- **Where:** `/process/:id`.
- **What happens:**
  - After a drill-down from a dashboard, the toolbar says "Filter 1" and the side panel
    shows "Activities: must include 1 selected".
  - The chip bar under the map says "NO FILTERS".
  - The expression bar is a third way in.
  - The 06-10 audit flagged this as G4 ("Finding #13" in code), and the two systems now
    contradict each other on the same screen.
- **Should:** one source of truth (the chip bar), with the panel and the expression bar as
  editors of it.
- **Evidence:** `screenshots/U-017-two-filter-systems.webp` (the product tour is also over
  the map in this shot).
- **Fix:** make the drill-down write chips, and render the panel from the chip store.
- **Size:** M.

#### U-018 Most analysis pages ignore the active filter without saying so

- **Where:** every log route except the process view.
- **What happens:**
  - The setup: a filter set on the process view, then the user moves to another page in the
    app.
  - Bottlenecks and Rework show an honest banner: "1 filter active ... this page doesn't
    apply them yet, so it shows the full log". Dotted Chart shows it on some loads.
  - The other 13 pages silently show the full log: Variants, Social Network, Root Cause,
    Cases at Risk, Drift, Simulate, Automation ROI, Sustainability, Pulse, Animation, Mission
    Control, Comparison and Health.
- **Should:** every page applies the filter, or shows the banner.
- **Evidence:**
  - `banner2.cjs` run (scratch);
  - `screenshots/U-018-analysis-ignores-filter.webp` (Variants, no banner);
  - `screenshots/U-018-bottlenecks-filter-banner.webp`.
- **Fix:** render the existing banner component from the shared page header for any page
  that doesn't consume `toQuery()`, then wire filters page by page.
- **Size:** S for the banner, L to apply filters everywhere.

#### U-020 Viewers see and can use every write control

- **Where:**
  - `/projects` (New Project, Import);
  - `/projects/:id` (Upload Log, Delete event log);
  - `/alerts`, `/action-rules`, `/connectors`, `/templates`, `/kpis/:id` and
    `/scheduled-reports/:id` (each has its New or Create button).
- **What happens:** a viewer sees all of these. The API accepts them too: on my stack, as
  viewer, `POST /projects` returned 201 and `DELETE` of that project returned 200.
- **Should:** viewers see read-only pages, with the controls hidden or disabled and a
  tooltip, and the API refuses (the carried-over security item).
- **Evidence:**
  - `results-roles` (`extra.writeControls`);
  - `screenshots/U-020-viewer-write-controls.webp`.
- **Fix:** a `can('write')` helper from `user.role`, used by every create, edit and delete
  control.
- **Size:** M. Track 6 owns the API side.

#### U-023 Automation ROI prices waiting time as manual work

- **Where:**
  - `/automation-roi/:id`;
  - the Mission Control "Top automation ROI" tile;
  - the simulation cost calculator.
- **What happens:**
  - On sepsis the headline reads "Recoverable / year $25.11M, about 502,199 hours of manual
    work".
  - The top target is "Release A, 278 runs, 81d 17h each, $19.09M". That is the time a
    patient waits before release, priced at a default $50/h with 70% automatable.
  - On the 6-case running example Mission Control says "Top automation ROI $21K".
  - The sliders show the assumptions, but the headline reads as a finding.
- **Should:** use service time (or ask for it) rather than elapsed waiting time, show the
  rate and fraction next to the number, and refuse to annualise tiny or historical logs.
- **Evidence:**
  - `screenshots/U-023-roi-inflated.webp`;
  - `screenshots/U-003-mission-control-llm-dump.webp` (the $21K tile).
- **Fix:** Track 1 to correct the model. In the UI, label the number "estimate at $50/h" and
  link to the assumptions.
- **Size:** M.

#### U-024 Conformance without a reference model reports "no deviations"

- **Where:** `/conformance/:id`.
- **What happens:**
  - On bpic2019 the page shows Fitness 100.0%, 251,734 of 251,734 conformant, and "No
    deviations detected. All activities conform to the reference model."
  - The subtitle says "comparing actual behavior against the reference model", but no model
    was ever given. The log was checked against a model discovered from itself (a
    carried-over analytics item).
- **Should:** say "against a model discovered from this log", explain what that means, and
  prompt the user to import or draw a reference model.
- **Evidence:** `screenshots/U-024-conformance-self-model.webp`.
- **Fix:** add a model-source label and an empty-state call to action. Track 1 owns the
  method.
- **Size:** S for the copy, M for the call to action.

#### U-025 Error states are inconsistent and leak HTTP jargon

- **Where:** every log route with a bad id or a failing API.
- **What happens:**
  - Bad id, 404:
    - Variants, Bottlenecks, Conformance, Drift, Dotted Chart, Social Network, Rework, Cases
      at Risk and Pulse show "Something went wrong. Request failed with status code 404. Try
      again". Retrying can't help.
    - Mission Control says "the server may be unreachable" when the log doesn't exist.
    - `/projects/<bad>` and `/upload/<bad>` silently redirect to `/projects`.
    - Process view, Simulate, Dashboards and the shared page have proper "not found" states.
  - Forced 500: most pages replace their whole content, title and back link included, with
    the same box.
- **Should:** one error component that keeps the page header, says what wasn't found in plain
  words, offers "Back to projects", and shows Retry only for 5xx and network errors.
- **Evidence:**
  - `results-states` (tags `__bogus` and `__500`);
  - `screenshots/U-025-error-raw-404.webp`;
  - `screenshots/U-025-error-500-replaces-page.webp`;
  - `screenshots/U-025-mission-control-500.webp`.
- **Fix:** a shared `<PageError status=...>` inside the page layout.
- **Size:** M.

#### U-027 On a slow connection the app is a blank spinner for most of a minute

- **Where:** all routes.
- **What happens:**
  - At 600 ms latency and 1 Mbit/s, every page still shows only "Loading FlowMiner..." after
    2.5 s, and 6 of 8 tested pages took over 75 s to settle.
  - nginx serves the JS bundles uncompressed with no `Cache-Control`. `curl -H
    'Accept-Encoding: gzip'` on `/assets/index-*.js` returns 285,373 bytes with no
    `Content-Encoding`. `frontend/nginx.conf` has no gzip or expiry directives.
  - The process view downloads 1,626 KB of raw JS: cytoscape 487 KB, charts 440 KB, index
    279 KB.
  - The SPA renders nothing until `/demo/status` and `/auth/me` return (`App.tsx` gates the
    whole tree on them), so a slow backend looks like a dead app (see U-001).
- **Should:** compressed, immutable-cached assets, and the shell rendering at once with a
  skeleton while auth validates.
- **Evidence:**
  - `results-states` (tag `__slow`);
  - `weight.cjs` (scratch);
  - `screenshots/U-027-slow-network-blank.webp`.
- **Fix:**
  - `gzip on; gzip_types application/javascript text/css application/json;`;
  - `location /assets/ { expires 1y; add_header Cache-Control "public, immutable"; }`;
  - render the layout from the persisted token and validate it in the background.
- **Size:** S.

#### U-028 At 1024 px the process map gets about 130 px of height

- **Where:** `/process/:id`.
- **What happens:**
  - At 1024 x 768 the header, KPI cards, insights bar, two toolbar rows, expression bar and
    chip bar stack up, leaving about 130 px for the map.
  - The minimap covers half of that.
  - At 1440 x 900 the map starts at y=480 and the initial framing cuts off the top and bottom
    nodes.
  - This is the 06-10 G3 density finding, still true.
- **Should:** the map takes most of the viewport. Secondary bars collapse into one row or a
  drawer, and the first render fits the graph.
- **Evidence:**
  - `screenshots/U-028-process-1024.webp`;
  - `screenshots/U-028-process-1440.webp`.
- **Fix:**
  - fold the expression and chip bars into the Filter popover;
  - move the KPI cards into the title line;
  - call `fit()` after the first layout;
  - hide the minimap below 1280 px.
- **Size:** M.

#### U-039 Large-log pages wait 15 to 95 s behind a bare spinner

- **Where:** log routes on bpic2019 (251,734 cases), measured on the private stack with no
  other load.
- **What happens:**
  - Settle times:
    - process view 16 s, Variants 15 s, Root Cause 14 s, Rework 13 s;
    - Dotted Chart 28 s, Automation ROI 20 s, Simulate 21 s, Animation 27 s;
    - Health 36 s, Process City 39 s, Mission Control 40 s, Bottlenecks 53 s;
    - Conformance, Cases at Risk and Causal Map over 95 s (still spinning when the crawl
      gave up).
  - While Mission Control loaded, `/ai/narrate` returned 502 and the backend restarted
    (RestartCount 1, no traceback in its log). A sepsis alignment from U-001 was running at
    the same time. The shared stack's backend restarted the same way at 20:06.
  - Each shows a centred spinner with no progress, estimate or cancel. While one runs, the
    next page also waits on the same worker, and its first 4 s show the full-screen "Loading
    FlowMiner...".
  - On the shared stack the process view showed "Loading event log..." for 98 s.
  - The process view opens on the 3D City tab for large logs, an unfamiliar first view; the
    link "Prefer the classic flow diagram? Open the Map." is in small print below.
- **Should:** progress or a staged result (counts first, chart after), a cancel, and caching
  so revisits are instant.
- **Evidence:**
  - `results-large`;
  - `screenshots/U-039-large-log-city-default.webp`;
  - `screenshots/U-001-conformance-sepsis-stuck.webp`.
- **Fix:** move heavy analyses to background jobs with status polling. Default large logs to
  the simplified 2D map.
- **Size:** L. Track 5 owns the backend part.

#### U-044 The connector wizard validates nothing and tests only after saving

- **Where:** `/connectors`, New Connector.
- **What happens:**
  - Next accepts an empty Jira form (no URL, email, token or project key) and reaches the
    Finish step.
  - "Test Connection" stays disabled with "Available after the first save", which is G7 from
    the 06-10 audit and still true (`components/Connectors/ConnectorForm.tsx:681-686`).
  - The failure toast says only "Failed to create connector".
- **Should:** inline required-field validation, a test that runs on the form state, and the
  server's message in the error.
- **Evidence:**
  - `screenshots/U-012-connector-step-scrolled.webp`;
  - `screenshots/U-002-connector-create-failed.webp`.
- **Fix:** a zod schema per connector type (react-hook-form is already a dependency) and
  `POST /connectors/test-config`.
- **Size:** M.

#### U-049 The documented upgrade path loses the port, and the UI shows no version

- **Where:**
  - `docker-compose.yml:5-9` and line 15;
  - `README.md`;
  - the whole UI.
- **What happens:**
  - The compose header recommends `docker compose pull && docker compose up -d`. An install
    started with `make up` uses `-f docker-compose.localhost.yml` for the port mapping, so
    that command restarts it with no published port, and the UI becomes unreachable.
  - Line 15 claims port 3000 is exposed, but the base file has no `ports:`.
  - README has no upgrade section, and there is no `make upgrade`.
  - No screen shows the running version. `/health` returns `"version":"dev"` on these images.
- **Should:** a `make upgrade` target and a README section that uses the same `-f` files as
  `make up`. Show the version in Settings, Health and in the user menu.
- **Evidence:**
  - `sed -n 1,20p docker-compose.yml`;
  - `grep -niE "upgrad" README.md` (no matches);
  - `Makefile:18-27`.
- **Screenshot:** n/a (documentation).
- **Fix:** add the target and the section, correct the comment, and add the version to
  `/system/health` and the UI.
- **Size:** S.

#### U-051 The data-quality report still never appears after upload

- **Label:** exists but hidden. Verified in code. Not reproduced with a dirty log.
- **Where:** `UploadPage.tsx:212` navigates to Mission Control, and `MissionControlPage.tsx`
  never fetches quality stats.
- **What happens:** the `DataQualityCard` only renders on an upload step that the standard
  flow skips. This is G2 from the 06-10 audit.
- **Should:** Mission Control shows a dismissible banner when quality is poor.
- **Evidence:**
  - `grep -n "quality" frontend/src/pages/MissionControlPage.tsx` (no matches);
  - `screenshots/U-003-mission-control-llm-dump.webp` (the landing panel).
- **Fix:** fetch quality on mount and show a banner.
- **Size:** S.

#### U-058 Analyses offered for an OCEL log fail with raw 400s

- **Where:**
  - the sidebar "Active log" group and the command palette when the last opened log is an
    OCEL log;
  - `/inbox`.
- **What happens:**
  - The palette says "Analyses open in sample-order-management.jsonocel (last opened)".
  - Choosing Conformance or Variants then fails with "Request failed with status code 400"
    from `/mining/conformance` and `/mining/variants`.
  - `/event-logs/{ocel}/preview` returns 500.
  - The Inbox requests `/mining/statistics/{ocel}` on every load and logs a 400 console
    error.
- **Should:** standard analyses only target standard logs. For an OCEL log, the active-log
  group shows the OCPM views or asks the user to pick an object type.
- **Evidence:**
  - `screenshots/U-058-palette-last-opened-ocel.webp`;
  - `screenshots/U-058-ocel-log-in-standard-analysis.webp`;
  - `results-main` (`/inbox` httpErrors).
- **Fix:** filter on `log_type !== 'ocel'` when choosing the palette's target log and in
  Inbox. Fix the preview 500 (Track 5).
- **Size:** S.

### Minor

#### U-011 "New project + upload" stops before the upload

- **Where:** `/projects` getting-started card.
- **What happens:** the card creates the project and lands on the project page. The upload
  call to action is below the fold at 1440 x 900, and the "Upload Log" button sits top right.
- **Should:** continue straight to `/upload/:id`.
- **Evidence:** `screenshots/U-011-new-project-stops.webp`.
- **Fix:** navigate to the upload route after create when the intent is upload.
- **Size:** S.

#### U-012 Modals open scrolled partway down

- **Where:** Add widget dialog; New Connector step 2.
- **What happens:**
  - Add widget opens at scrollTop 232 of 862, so the first row of widget types is hidden.
  - The connector step opens at 146 of 776, which hides the title and the stepper.
  - The cause: `components/common/Modal.tsx:93-97` focuses the first input or select, and the
    browser scrolls it into view.
- **Should:** open at the top.
- **Evidence:**
  - `checks.cjs` U-012 (two XFAIL checks);
  - `screenshots/U-012-add-widget-scrolled.webp`;
  - `screenshots/U-012-connector-step-scrolled.webp`.
- **Fix:** `field.focus({ preventScroll: true })`, then reset the body's `scrollTop` to 0.
- **Size:** S.

#### U-013 New dashboard dialog defaults to the wrong project

- **Where:** `/dashboards`, template dialog.
- **What happens:**
  - Scope defaults to the most recently created project ("Logistics (OCEL)"), even though
    the sidebar's current project is another.
  - It says "This project has no event logs yet" although the project holds an OCEL log.
  - The same sentence appears again in the footer, wrapped onto 4 lines.
- **Should:** default to the current project or the first project with a standard log. Say
  "This project only has object-centric logs, which templates don't support yet." Show the
  message once.
- **Evidence:** `screenshots/U-013-template-scope-default.webp`.
- **Fix:** read the project from the switcher store, and drop the footer copy.
- **Size:** S.

#### U-016 The Object-Centric page doesn't list the OCEL logs you have

- **Where:** `/ocpm`.
- **What happens:**
  - The page offers "Upload OCEL File" (with no project picker) and "Convert from Event Log".
  - The OCEL log already uploaded to "Logistics (OCEL)" is not listed.
  - The header title reads "Ocpm".
- **Should:** a list of OCEL logs across projects, with upload as the secondary action.
- **Evidence:** `screenshots/U-016-ocpm-no-log-list.webp`.
- **Fix:** list `event-logs?log_type=ocel` across the user's projects.
- **Size:** S.

#### U-019 Filtered to zero, the map tells you to upload a log

- **Where:** `/process/:id` with a filter that matches no case.
- **What happens:**
  - The canvas says "No process data. Upload an event log to discover the process map."
  - The minimap shows a broken image with the alt text "Graph navigator".
  - The readability badge turns green at "100/100".
  - The header still says 1,050 cases (U-005).
- **Should:** "No cases match these filters", with a Clear filters button. No minimap and no
  score for an empty graph.
- **Evidence:** `screenshots/U-019-zero-filter-empty-copy.webp`.
- **Fix:** branch the empty state on "log has data but filter is empty".
- **Size:** S.

#### U-021 Escape doesn't close the product tour

- **Where:** every route with a tour.
- **What happens:** the tour has no Escape handler and covers the page until the user clicks
  its small x.
- **Should:** Escape closes it, and focus moves into the tour while it is open.
- **Evidence:**
  - `checks.cjs` U-021 (XFAIL);
  - `screenshots/U-021-tour-over-map.webp`.
- **Fix:** `useEscapeKey` in `ProductTour.tsx`, plus `role="dialog"`.
- **Size:** S.

#### U-022 Several overlays are not dialogs to assistive tech

- **Where:** `ShortcutsModal.tsx`, `ProductTour.tsx`, `FloatingAIChat.tsx` and the overlays in
  `ProcessViewPage.tsx` and `MapToolbar.tsx`.
- **What happens:** 6 of the 14 files with `fixed inset-0` overlays have no
  `role="dialog"`. Details are in `a11y.md`.
- **Evidence:**
  - `checks.cjs` U-022 (XFAIL);
  - `screenshots/A11Y-shortcuts-modal.webp`.
- **Fix:** reuse `components/common/Modal.tsx`.
- **Size:** S.

#### U-026 A bad OCEL id spins forever

- **Where:** `/ocpm/<bad id>`.
- **What happens:** after the 404, the page shows "Loading OCEL data..." with no end.
- **Should:** a not-found state.
- **Evidence:** `screenshots/U-026-ocpm-bogus-spinner.webp`.
- **Fix:** handle the rejected fetch in `OCPMPage`.
- **Size:** S.

#### U-029 Dashboard KPI tiles truncate their titles at 1024 px

- **Where:** `/dashboards/:id` at 1024 and 1280 px.
- **What happens:** titles read "Median ...", "Through..." and "Rework ...", and "vs previous
  9..." is cut off, with no tooltip.
- **Should:** wrap to two lines or show a tooltip. The grid could drop to 2 columns below
  1100 px.
- **Evidence:** `screenshots/U-029-dashboard-1024-truncated.webp`.
- **Fix:** responsive column count in the widget grid, plus `title` on truncated text.
- **Size:** S.

#### U-030 On a phone the process map is not on the first screen

- **Where:** `/process/:id` at 390 px. Also Overview, which overflows by 324 px.
- **What happens:**
  - After closing the drawer, the first screen at 390 px shows tabs that overflow
    ("Cases" cut off), KPI cards and map options, but no map.
  - Overview scrolls sideways by 324 px. Bottlenecks overflows by 118 px, Animation by
    134 px, and the process view by 112 px.
- **Should:** a reading view for phones: KPIs, then the map, with the toolbars collapsed.
- **Evidence:**
  - `results-mobile`;
  - `screenshots/U-030-mobile-process.webp`.
- **Fix:** responsive toolbar, and `overflow-x-auto` on the tab strip and tables.
- **Size:** M.

#### U-031 Onboarding progress is shared by everyone on the same browser

- **Where:** `/projects` getting-started card. `frontend/src/utils/onboarding.ts:18` stores
  progress in unscoped `fm-onb-*` keys.
- **What happens:** a second user who registered in the same browser, with no projects at
  all, sees "You're all set with FlowMiner 3/3. Nice, you've run the full loop." The tour
  keys work the same way.
- **Should:** progress is per user.
- **Evidence:** `screenshots/U-031-onboarding-progress-leak.webp`.
- **Fix:** suffix the keys with the user id, or store progress on the user.
- **Size:** S.

#### U-033 Causal Map spins for over 30 s on sepsis with no progress

- **Where:** `/causal-map/:id`.
- **What happens:** "Inferring causal dependencies..." was still showing after 30 s on all 8
  loads (1,050 cases).
- **Should:** progress, a time estimate, or a background job, as in U-039.
- **Evidence:**
  - `results-main` (8 of 8 settle timeouts);
  - `screenshots/U-033-causal-map-spinner.webp`.
- **Size:** M (with U-039).

#### U-034 Cases at Risk exposes model internals and treats a historical log as live

- **Where:** `/cases-at-risk/:id`.
- **What happens:**
  - The model chips read "Outcome Sla259200", the SLA in seconds, with "no MAE" and "no AUC"
    beside "trained".
  - The banner says "68 open cases are predicted to breach", but sepsis ended in 2015.
- **Should:**
  - a human label ("Breaches 72 h SLA");
  - model quality shown or explained;
  - "open" defined relative to the log's end, with a note when the log is historical.
- **Evidence:** `screenshots/U-034-cases-at-risk-labels.webp`.
- **Size:** S.

#### U-035 OCEL view: the minimap hides the start node and the matrix isn't symmetric

- **Where:** `/ocpm/:id`.
- **What happens:**
  - The minimap covers the bottom-right of the graph, where "Create Order" sits.
  - The "co-occurrence" matrix is asymmetric: customer/invoice 40 and invoice/customer 80.
  - Node labels are about 7 px.
- **Should:**
  - the minimap off by default for small graphs;
  - the matrix either symmetric or labelled as directed;
  - readable labels.
- **Evidence:** `screenshots/U-035-ocel-minimap-matrix.webp`.
- **Fix:** Track 1 to check the matrix definition.
- **Size:** S.

#### U-036 Bottleneck severity contradicts the numbers next to it

- **Where:** dashboard Bottlenecks widget; `/bottlenecks/:id`.
- **What happens:**
  - The widget rates "Release E, 112d 18h average wait, 1 event" as Low and "Release A,
    81d 17h, 278 events" as High. The column that drives the rating (total impact) isn't
    shown.
  - The Bottlenecks page says "2 bottlenecks", while the widget lists 8 rows with severities.
- **Should:** show the impact column or explain the rating, and use the same count
  everywhere.
- **Evidence:** `screenshots/U-036-bottleneck-severity.webp`.
- **Size:** S.

#### U-037 The bottleneck bar chart drops every other label

- **Where:** `/bottlenecks/:id`, "Activity Duration (Top 10)".
- **What happens:** only 5 of 10 bars have a label. One bar is red and one orange, and no
  legend explains them.
- **Should:** every bar labelled (give the chart enough height), and a colour legend or a
  single colour.
- **Evidence:** `screenshots/U-037-bottleneck-chart-labels.webp`.
- **Fix:** set the Recharts `interval={0}` and a height based on row count.
- **Size:** S.

#### U-038 KPI sparklines break apart on very small logs

- **Where:** dashboard KPI widgets.
- **What happens:** on running_example (6 cases) the Median case duration and Rework rate
  sparklines show a dash and a stray stroke, because buckets with no completed case are null.
- **Should:** a continuous line (connect nulls or carry values forward), or no sparkline when
  there are fewer than about 5 points.
- **Evidence:** `screenshots/U-038-kpi-sparkline-fragments.webp`.
- **Fix:** `connectNulls` in `components/common/Sparkline.tsx`, or a minimum-points check.
- **Size:** S.

#### U-040 Task Mining shows raw errors and calls endpoints that 404

- **Where:** `/task-mining/:projectId`.
- **What happens:**
  - On load the page calls `/competitive/inter-app-graph/{id}` and
    `/competitive/app-team-heatmap/{id}`, which both return 404.
  - It shows "Column 'application' not found" next to "No 'application' column, enable task
    mining to populate it", the same message twice.
- **Should:** don't call those endpoints without task data, and show one explanation.
- **Evidence:**
  - `results-main` (httpErrors);
  - `screenshots/U-040-task-mining-errors.webp`.
- **Size:** S.

#### U-041 An empty project leads with zeros and tools that need data

- **Where:** `/projects/:id` with no logs.
- **What happens:**
  - The page opens with "0 Total Cases", "0 Unique Activities" and "No data".
  - Six Analyze and Configure cards follow (Benchmark, Task Mining, KPIs, Journey Maps, Log
    Builder, Scheduled Reports).
  - The upload call to action sits below the fold.
- **Should:** an empty project shows one large upload, connect or sample call to action at
  the top.
- **Evidence:** `screenshots/U-041-empty-project.webp`.
- **Size:** S.

#### U-050 Canvas pages still size themselves with 100vh

- **Where:** `ProcessViewPage.tsx:480`, `SocialNetworkPage.tsx:297`, `SimulationPage.tsx:107`
  and `ProcessAnimationPage.tsx:228`.
- **What happens:** `calc(100vh - ...)` clips under mobile browser toolbars (06-10 G8). Verified
  in code.
- **Should:** `100dvh` with a fallback.
- **Evidence:** `grep -rn "100vh" frontend/src/pages`; `screenshots/U-030-mobile-process.webp`.
- **Size:** S.

#### U-052 The Cases table wastes width and colours end activities red

- **Where:** `/process/:id`, Cases tab, and the case detail panel.
- **What happens:**
  - The VARIANT column truncates at about 120 px ("ER Registration -> ER ...") while about
    400 px of the row is empty.
  - START and END hold activity names, not times.
  - Every end activity has a red badge, which reads as an error.
  - Case detail timestamps omit the year ("Oct 12, 13:22") on a log spanning 2013 to 2015.
- **Should:**
  - a variant column that fills the free space;
  - "First activity" and "Last activity" headers;
  - neutral badges;
  - dates with the year when the log spans more than one year.
- **Evidence:** `screenshots/U-006-cases-tab-unfiltered.webp`.
- **Size:** S.

#### U-057 Process view counts disagree with each other

- **Where:** `/process/:id`.
- **What happens:**
  - The title says 16 activities, and the toolbar says "16N, 50E".
  - The Process Summary says Activities 16 and Transitions 115.
  - After a drill-down the summary said 12 and 94 while the header still said 16.
  - None of these says which are visible and which are in the whole log.
- **Should:** "Showing 12 of 16 activities, 50 of 115 paths".
- **Evidence:** `screenshots/U-028-process-1440.webp`; `screenshots/U-005-header-ignores-filter.webp`.
- **Size:** S.

#### U-060 Overview and KPI deltas are noise on historical logs

- **Where:** `/overview`, dashboard KPI tiles.
- **What happens:**
  - Sepsis tiles show "-84.5% vs previous 90 days" and "+1816%" for median duration.
  - Overview applies one 7-day SLA to every process and reports "SLA breach 80.2%" across
    HR, hospital and P2P together.
  - "Throughput 23" has no unit.
  - Period-over-period on historical logs is a carried-over analytics item. This is the UI
    side of it.
- **Should:** hide or grey out deltas when the latest period is partial or the log ended in
  the past, let each log keep its own SLA target, and give throughput a unit ("cases per
  month").
- **Evidence:** `screenshots/U-060-kpi-deltas-noise.webp`; `screenshots/OK-overview-dark.webp`.
- **Size:** S to M.

#### U-061 The login page has no password reset and greets new installs with "Welcome back"

- **Label:** exists but hidden. `POST /auth/forgot-password` and `/auth/reset-password`
  exist, but no frontend file references them.
- **Where:** `/login`.
- **What happens:**
  - There is no "Forgot password?" link.
  - The page says "Welcome back" even on an install with no users.
  - Nothing tells the first visitor that the first account becomes admin.
- **Should:**
  - a reset link when SMTP is configured;
  - "Create the first admin account" when the user table is empty (expose that state from
    `/demo/status` or a small `/setup/status`).
- **Evidence:** `screenshots/U-061-login-fresh-install.webp`.
- **Size:** S.

#### U-062 The palette and sidebar don't reach several analyses

- **Where:** sidebar.
- **What happens:**
  - The "Active log" group lists Process Map, Variants, Bottlenecks, Conformance, Cases at
    Risk and "All analyses (Ctrl K)".
  - Causal Map, Drift, Simulation, Automation ROI, Pulse, Lineage, Root Cause and Mission
    Control are only in the palette.
  - This is better than in June, but a browsing user still won't find most of the 30+
    analyses.
- **Should:** a browsable analyses page grouped by question, as the 06-10 audit and Fable
  recommended.
- **Evidence:** `screenshots/U-028-process-1440.webp` (sidebar).
- **Size:** M.

#### U-063 to U-069 Accessibility

See `a11y.md`. In short:

- U-063: the active nav item fails contrast on every page.
- U-064: unlabelled selects and inputs on 16 pages.
- U-065: unnamed icon buttons.
- U-066: scroll regions keyboard users can't reach.
- U-067: nested interactive controls in dashboard widgets.
- U-068: chart SVGs with no text alternative.
- U-069: no skip link, about 20 tab stops before the page content.

### Polish

#### U-053 Schedule confirmation repeats itself

- **Where:** Schedule email dialog, `components/Dashboard/ScheduleEmailDialog.tsx:169`.
- **What happens:** "Process overview (weekly) goes out weekly to ...".
- **Should:** drop the suffix from the generated name, or the "goes out weekly".
- **Evidence:** `screenshots/U-008-schedule-no-smtp-warning.webp`.
- **Size:** S.

#### U-054 Upload format chips leave out OCEL

- **Where:** `/upload/:id`.
- **What happens:** the copy says "Drop a CSV, XES, Excel, Parquet, or OCEL file", but the
  chips list only .csv, .xes, .xlsx and .parquet.
- **Should:** add the .json, .jsonocel and .xmlocel chips (`/ocpm` lists them).
- **Evidence:** `screenshots/U-054-upload-format-chips.webp`.
- **Size:** S.

#### U-055 The tour and the checklist contradict the landing page and the platform

- **Where:** first-run tour; getting-started card.
- **What happens:**
  - Tour step 3 says "Overview is your starting point", but new users land on Projects.
  - The checklist says "Press ⌘K" on Linux and Windows, where the header shows Ctrl K.
- **Should:** match the landing route, and use `PALETTE_SHORTCUT_LABEL`.
- **Evidence:** `screenshots/U-031-onboarding-progress-leak.webp` (the ⌘K line).
- **Size:** S.

#### U-056 Header titles show raw route slugs

- **Where:** header breadcrumb on `/ocpm`, `/automation-roi`, `/cases-at-risk` and others.
- **What happens:** "Ocpm", "Automation Roi", "Cases At Risk".
- **Should:** "Object-centric", "Automation ROI", "Cases at risk".
- **Evidence:**
  - `screenshots/U-016-ocpm-no-log-list.webp`;
  - `screenshots/U-023-roi-inflated.webp`;
  - `screenshots/U-034-cases-at-risk-labels.webp`.
- **Fix:** a label map in `Header.tsx`.
- **Size:** S.

#### U-059 Ask AI shows a raw log id

- **Where:** Ask AI panel header.
- **What happens:** the chip reads "f20e7e8c..." instead of "sepsis.csv".
- **Evidence:** `screenshots/U-003-ask-ai-dump.webp`.
- **Size:** S.

#### U-070 Emoji in product copy

- **Where:** OCEL insight cards ("🔵", "💡") and the LLM fallback ("⚠️").
- **Should:** icons from the design system.
- **Evidence:** `screenshots/U-003-mission-control-llm-dump.webp`.
- **Size:** S.

#### U-071 Title-case dialog and page titles

- **Where:**
  - "Create New Project";
  - "Upload Event Log";
  - "Map Your Event Log Columns";
  - "Cross-Process Benchmark";
  - "Process Variants".
- **What happens:** these use title case, while newer screens ("New dashboard from Process
  overview", "Email this dashboard") use sentence case.
- **Should:** sentence case throughout.
- **Evidence:** `screenshots/U-011-new-project-stops.webp`; `screenshots/U-015-benchmark-kpi-only.webp`.
- **Size:** S.

#### U-072 The "Readability" score grades the user's map in red

- **Where:** `/process/:id` toolbar.
- **What happens:** "Readability 36/100" shows as a red warning on the default view of a
  normal log. On an empty map it turns green at 100.
- **Should:** a neutral chip, or a suggestion ("Simplify to 12 activities") instead of a
  grade.
- **Evidence:** `screenshots/U-028-process-1440.webp`; `screenshots/U-019-zero-filter-empty-copy.webp`.
- **Size:** S.

## What works well

The sweep also turned up things that work well:

- **Dark mode.** Every route applied it in all 224 dark loads. No contrast failure is unique
  to dark mode except the faint text tokens (see `a11y.md`).
  `screenshots/OK-overview-dark.webp`, `screenshots/OK-process-dark.webp`.
- **Layout above phone sizes.** No route overflows horizontally at 1024, 1280 or 1440 px.
- **Upload and mapping.** Auto-mapping guessed all 5 columns of running_example correctly,
  and the preview shows counts before mining.
- **Dashboards.** Template, share and schedule each take 2 to 4 clicks, and the shared page
  renders without login.
- **Keyboard.** The command palette works: Ctrl+K opens it and `/` focuses search. The theme
  toggle persists.
- **Not-found states.** Process view, Simulate, Dashboards and the shared page have good
  ones, and they should become the model for U-025.

## Notes for other tracks

- **Track 5 (stability):**
  - U-001: alignment in the API worker freezes every user, and repeated visits stack up.
  - U-027: no gzip or cache headers on assets.
  - U-039: large-log latencies.
  - Both backends restarted silently while bpic2019 pages and a sepsis alignment were
    running: the shared one at 20:06 local time, my private one at 20:34 during bpic2019
    Mission Control (`/ai/narrate` returned 502). Neither log has a traceback, and
    OOMKilled is false.
  - `/event-logs/{ocel}/preview` returns 500 (U-058).
- **Track 1 (analytics):**
  - U-004: the variant count field mismatch in the AI context, and the handoff share over
    100%.
  - U-009: simulation baseline.
  - U-014: drift month window gives 0 windows on sepsis.
  - U-023: ROI prices waiting time.
  - U-024: conformance against a self-discovered model.
  - U-035: asymmetric co-occurrence matrix.
- **Track 4 (MCP and AI):** U-004 affects every LLM answer that uses `_build_context`,
  including `ask_natural_language`.
- **Track 6 (security):**
  - U-007: open self-registration creates analysts, with no toggle.
  - U-020: a viewer can `POST /projects` (201) and delete it (200), confirmed on a private
    stack.
