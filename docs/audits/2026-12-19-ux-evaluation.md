# FlowMiner UX evaluation, 2026-12-19

Branch `feat/ux-round`, build "ux". Method is the Intent `evaluate` skill: Nielsen heuristics, cognitive walkthroughs, anti-pattern scan and task success estimates. I drove the app with headless Playwright (Chromium, private context per run) against the demo at http://localhost:3100 and the full install at http://localhost:3300. Screenshots are in `.playwright-mcp/ux-eval-*.png`.

Test data I created on the full install (project "ux-eval running", its dashboard and an initiative in "stab sepsis") was deleted afterwards through the API.

## UX health score

**61 / 100**

How I got there:

| Part | Weight | Score | Basis |
|---|---|---|---|
| Heuristics | 50% | 52 | Severity total 19 of 40 across H1 to H10 (table below). 100 minus 19/40. |
| Task success | 35% | 72 | Mean of the nine walkthrough estimates below. |
| Anti-patterns | 15% | 60 | No deceptive patterns. Several misleading numbers and severity labels. |

The product is better than the number suggests in daily use. Pages load fast, copy is mostly plain, the connector flow and Blueprint are strong, and Ask AI is careful. The score is held down by three things. The recommended conformance path is broken in the UI. Three features produce numbers a consultant could put in front of a client that are wrong or misleading. And raw system values leak into otherwise plain screens.

## Anti-pattern verdict

**Significant issues, in one category: misleading numbers and severity inflation.** I found no deceptive patterns. There is no confirmshaming, no fake urgency, no prechecked consent and no nagging. Every demo lock gives a reason. The problems are honesty problems in automated output, and they matter more here because the product sells "client-ready" findings.

1. **Domain-blind savings (high).** On Sepsis, Blueprint ranks "Cut the wait between Release A and Return ER" first, at 173,060 of 215,688 hours a year (80% of the total). Release A is discharge and Return ER is a patient coming back. That "wait" is time the patient spent at home, so shortening it means patients come back sooner. The finding card on the map says "Halving the time before Return ER would save ~40.5d per occurrence". The same claim is in the 5-page client PDF. Ask AI, given the same data, does say the wait "includes time after discharge", so the caveat exists in one place and is missing where it counts. Screenshots `ux-eval-bp-sepsis.png`, `ux-eval-w1-08-sepsis-map.png`, `ux-eval-w1-11-ask-answer.png`.
2. **"Critical" for one case (high).** The map's second Critical finding is "Cases wait longest between Release E and Return ER", based on "the 1 case of 1,050 that go through it". The body says it would shorten the average case "by about 1.3h". `ux-eval-w1-08-sepsis-map.png`.
3. **Everything is Poor (medium).** All five demo projects score Poor (38 to 48), including the "clean" six-case running example, which also gets two Critical findings and "83.3% over 7-day SLA". The 7-day SLA is a default nobody chose. The Overview lets you switch it, but the project list and project page do not say where it came from. A first-time visitor learns that the health score means nothing. `ux-eval-w1-01-landing.png`, `ux-eval-w1-05-open-running.png`, `ux-eval-d-overview.png`.
4. **False drift alarms (medium).** The demo inbox has four High priority "Conformance drift detected" tasks, one per log, including the static six-case running example. `ux-eval-d-inbox-drift.png`.
5. **Initiative tracks the wrong metric (high, also a bug).** See P1-1.

## Priority issues

### P0, critical

**P0-1. Uploading a reference model fails for every file.**
Where: `/conformance/:logId`, "Your designed process" card, "Choose a file".
Evidence: a valid BPMN with five tasks matching the running example. The UI shows "The model could not be uploaded." The request returns 422 `{"loc":["body","file"],"msg":"Field required"}`. The same file uploaded with curl to `PUT /api/v1/mining/reference-model/:id` is accepted and matched 5 activities. Cause: `frontend/src/api/mining.ts` `uploadReferenceModel` posts `FormData` through the axios instance whose default header is `Content-Type: application/json` (`frontend/src/api/http.ts:8`), so axios serializes the form to JSON and drops the file. The other three `FormData` callers set `multipart/form-data` explicitly. Screenshot `ux-eval-w4-04-good-model.png`.
Impact: the path the page labels "Recommended" and "the real compliance check" cannot be completed. The error gives no reason, so the user blames their model.
Route: `/fortify` for the error state. The code fix is one header, so hand it to `/specify` or fix it directly.

### P1, major

**P1-1. "Track as initiative" from a bottleneck saves a step wait as a case-duration baseline.**
Where: `/bottlenecks/:logId`, select Leucocytes, "Track as initiative".
Evidence: the dialog prefills name "Reduce the time before Leucocytes", metric "Average case duration (seconds)", baseline `53002.26745913819`, target `502`. After creation the initiative shows baseline 14h 43m, target 8m 22s, and after "Measure again" now 28d 11h at 0% progress. The step wait was stored as the baseline, while measurement reads whole-case duration. Screenshots `ux-eval-w3-04-track-dialog.png`, `ux-eval-w3-06-measured.png`.
Impact: every initiative created this way looks like a large regression from day one, and its savings will never be right. This breaks the bottleneck to initiative to savings loop the product is built around.
Route: `/journey` (metric choice when prefilling), `/articulate` (units, no raw seconds), `/blueprint` (measurement needs a per-activity wait metric).

**P1-2. Automated findings and Blueprint ignore what the activity means.**
Evidence and impact as in anti-pattern items 1 and 2. A consultant who exports the client report without reading closely ships a recommendation to bring sepsis patients back to the ER faster.
Route: `/articulate` (finding wording and severity labels), `/fortify` (minimum-support rule before "Critical", flag waits that end in a return or re-admission), `/measure` (severity calibration).

**P1-3. Demo visitors never learn what FlowMiner is.**
Where: first load of http://localhost:3100.
Evidence: auto sign-in skips the login page, which holds the only product pitch ("See how your processes really run..."). The visitor lands on a Projects table with health scores. The tour then says "Create one, upload a log" and "Thresholds on any metric trigger email, webhook, Slack, or Teams notifications", and both are off in the demo. The banner "New to process mining? Start with Running example" helps, but "Open it" goes to the project page, not the map. Screenshots `ux-eval-w1-01-landing.png`, `ux-eval-w1-02-tour3.png`, `ux-eval-f-login.png`.
Impact: the evaluators the demo exists for start with no frame. The first numbers they see are five Poor scores.
Route: `/journey` (demo landing and the tour for demo mode), `/articulate`.

**P1-4. Health score and SLA rest on an unexplained 7-day default.**
Where: `/projects`, project page tiles, `/overview`.
Evidence: anti-pattern item 3. The Overview has a 7d/14d/30d switch. The project page shows "Over 7-day SLA 83.3%" with no control and no source.
Impact: the headline metric reads as a verdict on the user's process when it is a verdict on a default.
Route: `/measure`, `/articulate`.

### P2, minor

**P2-1. Raw system values in plain-language screens.**
- Inbox evidence: "case duration 20873696", "time on activity 0" (`ux-eval-d-inbox.png`).
- Drift task: "max JSD 0.513", "Case None" (`ux-eval-d-inbox-drift.png`).
- Initiative metric shown as `invoice_before_goods_receipt_pct` (`ux-eval-d-initiatives.png`).
- Initiative dialog baseline in raw float seconds (`ux-eval-w3-04-track-dialog.png`).
- Connector error "[Errno -2] Name or service not known" (`ux-eval-w5-06-bad-host.png`).
- Catalogue names "Perf spectrum", "Stochastic conformance (EMD)", "DECLARE rules".
Route: `/articulate`.

**P2-2. Abandoned upload leaves a 0-case log with the same name.**
Where: `/upload/:projectId`, leaving at the mapping step.
Evidence: leaving after "Upload file" but before "Build the event log" left a second "running-example.csv, 0 cases". The project then said "2 logs uploaded" and the dashboard log picker listed two identical names (`ux-eval-w6-04-filled.png`). "stab sepsis" on the full install has the same leftover ("HR_Onboarding.1.csv", 0 cases).
Route: `/fortify`.

**P2-3. After building a log, the user lands outside the log workspace.**
Where: "Build the event log" redirects to `/mission-control/:logId`.
Evidence: the toast says "Opening the overview of your process" but the page is titled "Mission control". It has no Map, Variants or Conformance tabs, and the breadcrumb is "running-example.csv / All analyses" with no project. The task "reach the process map" needs a guess at the breadcrumb (`ux-eval-w2-07-build-2s.png`).
Route: `/journey`, `/organize`.

**P2-4. Naming drifts between nav and pages.**
- Sidebar "Process landscape" opens a page titled "Process governance" (`ux-eval-d-landscape.png`).
- Sidebar "Settings & connectors" opens Settings with tabs Profile, Security, Workspace, AI provider and System health, and no connectors tab.
- Overview says "4 event logs in 5 projects". Projects says "12 event logs" (object-centric views counted differently).
- The Overview card says "$810.7K estimated across 4 initiatives". Its link opens BPIC initiatives, which says "1 initiative · $810,653".
Route: `/organize`, `/articulate`.

**P2-5. The Ctrl K palette does not cover settings or admin.**
Evidence: "invite" and "connect database" return only "Ask AI: ...". Analyses, projects and pages are indexed well (`ux-eval-nav-palette-slow.png`).
Route: `/organize`.

**P2-6. A bottleneck has no direct path to its cases.**
Where: `/bottlenecks/:logId` detail panel.
Evidence: the panel offers Simulate a fix, Track as initiative, Show on map and Explain with AI, but no "see these cases". The route goes through Show on map, then "Scope to cases with this step", then the Cases tab. That works, but it is three hops, and the scope covers every case with the step, not the slow ones.
Route: `/journey`.

**P2-7. Demo lock reasons live in `title` attributes on some controls.**
Evidence: Blueprint "Track as initiative" and "Create a task", dashboard "Share", Projects "New project" give the reason only as a hover tooltip. Touch users at 390px and keyboard users get a dead button with no reason. Other places, such as the inbox and the project upload card, show the reason as visible text, which is the better pattern.
Route: `/include`.

**P2-8. Public dashboard link is one checkbox with no expiry.**
Where: dashboard Share popover.
Evidence: ticking "Anyone with the link can view" creates a public read-only URL straight away. There is no confirm step, no expiry and no "who can see this" reminder. The copy is clear about what it does (`ux-eval-w6-07-share-on.png`).
Route: `/fortify` (expiry, revoke), `/articulate`.

**P2-9. The private-network connector error tells an admin to ask their admin.**
Evidence: testing `localhost` as admin shows "Your admin needs to allow this network... Ask them to add it to FLOWMINER_CONNECTOR_ALLOWED_NETWORKS" (`ux-eval-w5-07-localhost.png`). On a self-hosted install the admin is often the one connecting, and a database on the same host is a common first try.
Route: `/articulate` (role-aware message), `/fortify` (link to the setting).

### P3, cosmetic

- Opening the Ask AI panel once left the map behind it zoomed to huge nodes that overlap (`ux-eval-w1-09-ask-panel.png`). The second run was fine. Route `/fortify`.
- Grammar: "each of those case", "1 cases · 16.7%". Route `/articulate`.
- Dashboard "Throughput 23" has no unit or period (`ux-eval-dash-view.png`). Route `/articulate`.
- Ask AI chart labels truncate to "Cut the wait between ..." (`ux-eval-w1-10-ask-thinking.png`). Route `/fortify`.
- Process City labels overlap ("Record Invoice R" under "Cancel Invoice Receipt") (`ux-eval-big-2s.png`). Route `/fortify`.
- At 390px the log tab bar scrolls sideways with no fade or arrow, so "Conformance" and "All analyses" sit off screen (`ux-eval-390-map.png`, `ux-eval-390-blueprint.png`). Nine controls on the mobile map page are under 24px. Route `/transpose`.
- Demo dashboard shows "Live updates paused" (WebSocket 403 in demo mode) with no explanation. Route `/articulate`.

## Heuristic scores

Scale: 0 none, 1 cosmetic, 2 minor, 3 major, 4 catastrophic.

| # | Heuristic | Score | Evidence |
|---|---|---|---|
| H1 | Visibility of system status | 1 | Strong. The BPIC conformance check says "Large logs can take a minute. The rest of the page stays usable." Ask AI shows "Reading the results... 4s". Connector checks show per-step status. The log built in under 2 seconds with an "Event log ready" toast. Weak spots: "Live updates paused" with no reason, and the toast naming "overview" while landing on Mission control. |
| H2 | Match with the real world | 3 | Mostly plain ("Where is time lost?", "Do cases follow the rules?"). But raw seconds, `JSD`, `Case None`, snake_case metric keys and `[Errno -2]` reach users (P2-1), and findings treat a patient's return as a process wait (P1-2). |
| H3 | User control and freedom | 2 | Connector form keeps input after failures and has Back and Cancel. Esc closes dialogs. But "Track as initiative" navigates away from the bottleneck page to Initiatives before the dialog opens, so Cancel leaves you on a different page. An abandoned upload cannot be backed out cleanly (P2-2). |
| H4 | Consistency and standards | 2 | Shared layout, tabs and buttons are consistent across pages. Labels and counts drift (P2-4). Locks show reasons inline in some places and as tooltips in others (P2-7). |
| H5 | Error prevention | 3 | Good: create buttons stay disabled until required fields are filled, and connector Save stays disabled until all four checks pass. Bad: the initiative prefill picks a metric that cannot match its baseline (P1-1). Public share needs no confirmation (P2-8). Mapping leaves orphan logs (P2-2). |
| H6 | Recognition rather than recall | 1 | The analysis catalogue groups 51 analyses by question and says which are locked and why ("6 need a resource column"). The palette works from any page. Recent logs sit in the sidebar. Settings are missing from the palette (P2-5). |
| H7 | Flexibility and efficiency | 1 | Ctrl K, "?" for the shortcut sheet, saved views, deep links from Ask AI sources, CSV everywhere. Dashboard templates set up 10 widgets in one step. |
| H8 | Aesthetic and minimalist design | 1 | Calm, consistent visual system, and dark theme holds up (`ux-eval-dark-map.png`, `ux-eval-dark-overview.png`). The all-red Poor and Critical labels everywhere flatten hierarchy, so nothing stands out (anti-pattern item 3). |
| H9 | Recognize, diagnose, recover from errors | 3 | Connector errors are the best in the app: per-check, kept input, "Copy message for your admin". Wrong password gives "Incorrect email or password." But reference model upload fails with "The model could not be uploaded." for every file, including the bad file where the server returns a precise reason ("The file is not valid XML...") that the UI never shows in that path (P0-1). |
| H10 | Help and documentation | 2 | Inline help is good (conformance sanity-check banner, Blueprint "The maths" and "How the numbers work", mapping hints). The demo has no "what is this" (P1-3), and the tour describes actions the demo blocks. |

Total 19 of 40.

## Cognitive walkthrough results

Each step answers four questions: Q1 will they try, Q2 will they see the control, Q3 will they connect it to the goal, Q4 will they see progress. Pass means four yes, hesitation one no, failure two or more.

### 1. Demo visitor, first visit

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Land on the demo | No | Yes | Yes | Yes | Hesitation | Lands on a projects table. No statement of what the product does. Tour talks about uploading. |
| Pick something to open | Yes | Yes | No | Yes | Hesitation | "Open it" in the banner opens the project, not the map. Five Poor scores make the choice confusing. |
| Open a process map | Yes | Yes | Yes | Yes | Pass | "Open log" is the clear primary button. The Sepsis map renders in about 2s with findings beside it. |
| Find the biggest problem | Yes | Yes | Yes | No | Hesitation | "Return ER is your biggest bottleneck" is easy to find but wrong in meaning. A careful visitor loses trust here. |
| Try Ask AI | Yes | Yes | Yes | Yes | Pass | "Ask about this log" opens a panel with suggested questions. Answer in about 8s with charts, caveats and source links. |

Estimated success 75%. The visitor gets a map and an answer, but with a wrong first impression of what the scores mean.

### 2. Analyst on the full install, CSV to map

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Create project | Yes | Yes | Yes | Yes | Pass | Two-field dialog. Create stays disabled until a name is in. |
| Choose upload | Yes | Yes | Yes | Yes | Pass | Empty project offers Upload, Connect, or sample data. |
| Pick the file | Yes | Yes | Yes | No | Hesitation | After choosing the file, a separate "Upload file" click is needed. Nothing happens until then. |
| Map columns | Yes | Yes | Yes | Yes | Pass | Good guesses, confidence labels, live preview. The CSV has an unnamed index column and duplicate XES names, and the defaults were still right. |
| Build the log | Yes | Yes | Yes | Yes | Pass | Under 2 seconds. |
| Reach the map | Yes | No | No | Yes | Failure | Lands on Mission control with no log tabs. The user has to guess that the file name in the breadcrumb leads to the map. |

Estimated success 85% (most will click the breadcrumb or the sidebar recent log). Time about 2 minutes.

### 3. Why is the process slow, then track it

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Performance | Yes | Yes | Yes | Yes | Pass | Tab badge "3" signals flagged steps. |
| Pick a bottleneck | Yes | Yes | Yes | Yes | Pass | Table sorted slowest first. Few-run rows labeled "Few waits measured". |
| See evidence | Yes | Yes | Yes | Yes | Pass | Hand-offs in, what-if slider, Explain with AI. |
| Get to the cases | Yes | No | No | Yes | Failure | No "cases" action on the panel. Path is Show on map, Scope to cases with this step, Cases tab. |
| Track as initiative | Yes | Yes | Yes | No | Hesitation | The dialog opens on another page with a mismatched metric and raw seconds. After saving, progress reads 0% with "now 28d 11h". |

Estimated success 45% for an initiative that measures the right thing. Almost all users will create one, and few will notice it is wrong until the numbers look strange.

### 4. Conformance against a reference model

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Conformance | Yes | Yes | Yes | Yes | Pass | Three clear choices. The mined-model option is honestly labeled a sanity check. |
| Choose "Your designed process" | Yes | Yes | Yes | Yes | Pass | Says what formats and that task names must match. |
| Upload the BPMN | Yes | Yes | Yes | No | Failure | Every upload fails with a generic message (P0-1). |
| Read results | n/a | | | | Not reached | |

Estimated success 20%, and only for users who switch to "Rules, no model needed".

### 5. Connect a system

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find connect | Yes | Yes | Yes | Yes | Pass | From project Data tab or the empty-project choice. Ctrl K does not find it. |
| Choose PostgreSQL | Yes | Yes | Yes | Yes | Pass | Sources grouped by "Full history", "Current status only", "Coming next". The limits are stated up front. |
| Test with empty fields | Yes | Yes | Yes | Yes | Pass | Inline "Fill in server address, database name, username first." and fields marked invalid. |
| Test a bad host | Yes | Yes | Yes | Yes | Pass | About 3s. Per-check result, later checks skipped, input kept. Raw errno text leaks. |
| Test localhost | Yes | Yes | No | Yes | Hesitation | Admin is told to ask an admin to set an env variable. |
| Save | | | | | Blocked by design | Save stays disabled until all checks pass. No real database available, so I stopped here. |

Estimated success 80% for a user with a reachable database.

### 6. Dashboard, build and share

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| New dashboard | Yes | Yes | Yes | Yes | Pass | Templates by process type. |
| Pick scope and log | Yes | Yes | No | Yes | Hesitation | Two logs with the same name, one with 0 cases (P2-2). |
| See widgets | Yes | Yes | Yes | Yes | Pass | 10 live widgets in about 3s. |
| Share | Yes | Yes | Yes | Yes | Pass | One checkbox, Copy, and the link opens read-only without sign-in. |

Estimated success 90%. The demo locks Share and says why on hover only.

### 7. Blueprint to a client-ready export

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find Blueprint | Yes | Yes | Yes | Yes | Pass | In All analyses under "Money and impact", and through Ctrl K "savings". |
| Read the list | Yes | Yes | Yes | Yes | Pass | Ranked, the maths per row, assumptions marked "default, editable". Says it never invents a rate. |
| Set rates | Yes | Yes | Yes | Yes | Pass | "Rates and factors" dialog, clear per-field help. |
| Export | Yes | Yes | Yes | Yes | Pass | CSV with a commented header, and a 5-page PDF "Client report" in under 1s. |
| Trust the content | Yes | Yes | No | Yes | Hesitation | Top item on Sepsis is not actionable (P1-2). |

Estimated success 85% for the mechanics. The content needs a human check before it goes to a client.

### 8. Ask AI across all logs

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Ask AI | Yes | Yes | Yes | Yes | Pass | Sidebar link, placeholder "Ask across all your logs...". |
| Ask a cross-log question | Yes | Yes | Yes | Yes | Pass | Correctly named sepsis.csv at 70.9%, gave drivers and the runner-up, with two charts. About 1.5 minutes in my run, with visible progress the whole time. |
| Click a source | Yes | Yes | Yes | Yes | Pass | Sources link to `/rework/:id?activity=CRP` and similar deep links. |

Estimated success 85%. Wait time is the main cost.

### 9. Admin

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find users | Yes | No | Yes | Yes | Hesitation | Lives under "Settings & connectors". Ctrl K "invite" finds nothing. |
| Invite | Yes | Yes | Yes | n/a | Pass | Email, name, role with a one-line description of each role, team. I did not send it. |
| Open registration | Yes | Yes | Yes | n/a | Pass | "Sign-up: Invitation only" with "Open sign-up" and a default role choice on the same page. I did not toggle it. |
| Check settings | Yes | Yes | Yes | Yes | Pass | Profile, Security, Workspace, AI provider, System health. |

Estimated success 85%.

### Task success summary (estimates, not measured)

| Task | Completion | Main friction |
|---|---|---|
| 1 Demo first visit | 75% | No framing, all-Poor scores |
| 2 CSV to map | 85% | Lands on Mission control |
| 3 Bottleneck to initiative | 45% | Wrong metric in the initiative |
| 4 Reference model conformance | 20% | Upload broken |
| 5 Connect a system | 80% | Private-network message |
| 6 Dashboard and share | 90% | Duplicate log names |
| 7 Blueprint export | 85% | Content needs a sanity check |
| 8 Ask AI across logs | 85% | About 1.5 minutes |
| 9 Admin | 85% | Users not in the palette |

Route to `/measure` to instrument these flows so the next round has real completion and drop-off data.

## Positive findings

These are worth protecting.

- **Connector test-before-save.** Four named checks, later steps skipped with a reason, input kept, a ready-to-send message for the admin, Save locked until everything passes. Copy states "FlowMiner only reads." (`ux-eval-w5-07-localhost.png`).
- **Column mapping.** It guessed correctly on a messy CSV with confidence labels and a live preview of the log as FlowMiner will read it (`ux-eval-w2-06-mapping.png`).
- **Blueprint transparency.** "The maths" per row, assumptions marked default and editable, "FlowMiner never fills in a rate for you", hours kept apart from money, and a client PDF that repeats the method (`ux-eval-bp-sepsis.png`).
- **Honest conformance framing.** The mined-model check is labeled "a sanity check, not compliance... a fitness near 100% is expected." (`ux-eval-big-Conformance.png`).
- **Ask AI.** Answers with charts, confidence, a stated caveat, source links that deep-link to the evidence and follow-up questions. It was more careful than the deterministic findings.
- **Analysis catalogue.** 51 analyses grouped by the question they answer, with locked items explaining what column they need (`ux-eval-nav-all-analyses.png`).
- **Large log handling.** BPIC 2019 (251,734 cases) opened in about 2s into Process City, and conformance shows a "can take a minute, the page stays usable" state (`ux-eval-big-2s.png`).
- **Demo locks mostly explain themselves.** "Off in the demo. Self-host FlowMiner to try this with your own data." is consistent wording, and it is visible text on the inbox and project pages.
- **Dark theme and 390px.** No horizontal overflow on Projects, map, Overview, Blueprint or Inbox at 390px. Dark theme keeps contrast and hierarchy (`ux-eval-390-*.png`, `ux-eval-dark-*.png`).
- **Basics.** Skip link, "?" shortcut sheet, Esc closes panels, inline validation on forms.

## Recommended actions

Grouped by the Intent skill that owns the fix, highest priority first within each group.

**`/fortify`**, for P0-1, P2-2, P2-8 and the P3 layout glitches.
1. Fix the reference model upload header and show the server's `detail` text on failure (P0-1).
2. Clean up or clearly mark unbuilt logs when the user leaves the mapping step, and disambiguate same-name logs in pickers (P2-2).
3. Add expiry and a visible "public" state to dashboard share links (P2-8).
4. Map re-layout when the Ask AI panel opens, Process City label collisions, chart label truncation (P3).

**`/articulate`**, for P1-2, P2-1, P2-4 and P2-9.
1. Rewrite finding and Blueprint text so a wait into a return or re-admission step is not framed as a saving, and stop labeling single-case findings Critical (P1-2).
2. Replace raw values with formatted ones: durations, metric names, "Case None", errno text, JSD (P2-1).
3. Align nav labels with page titles: "Process landscape" and "Process governance", "Settings & connectors" (P2-4).
4. Make the private-network message role-aware (P2-9).
5. Fix the grammar and unit issues in P3.

**`/measure`**, for P1-4 and anti-pattern item 3.
1. Show where the SLA default comes from on every health tile, and either ask for it on first use or hide the health score until a target is set.
2. Calibrate severity with a minimum case count and share before "Critical".
3. Instrument walkthroughs 2, 3 and 4 to replace the estimates in this report.

**`/journey`**, for P1-1, P1-3, P2-3 and P2-6.
1. Prefill "Track as initiative" with a per-activity wait metric that matches its baseline, and keep the user on the bottleneck page (P1-1).
2. Build a demo-mode entry with a one-paragraph product frame, a tour that only mentions what works in the demo, and "Open it" going to the map (P1-3).
3. After "Build the event log", land on the map, or give Mission control the log tab bar (P2-3).
4. Add "Show these cases" to the bottleneck panel, scoped to the slow cases (P2-6).

**`/organize`**, for P2-4 counts and P2-5.
1. Index Settings, Users, Invite and Connectors in Ctrl K.
2. Make log and initiative counts agree between Overview, Projects and Initiatives.

**`/include`**, for P2-7.
1. Show lock reasons as visible text or an accessible description (`aria-describedby`), not only `title`.
2. Run a screen reader pass. This evaluation did not do one.

**`/transpose`**, for the 390px tab bar and small targets.
1. Add a scroll cue or overflow menu to the log tabs, and raise the map controls to at least 24px.

**`/blueprint`**, for P1-1 measurement.
1. The initiative measurement service needs a per-activity wait metric so tracking matches what users pick on the bottleneck page.

## What I did not evaluate

- Screen reader behavior, focus order across whole flows and color contrast ratios. I checked only the skip link, Esc and the shortcut sheet.
- Sending invitations, email delivery, scheduled email reports and alert delivery (email, Slack, Teams, webhooks).
- A connector sync end to end. I had no reachable database, so I stopped at the test step.
- Object-centric mining (OCPM) and the OCEL project beyond its listing, Replay, Live pulse, simulation, predictions and most of the 51 analyses.
- Registration and password reset flows. I saw the "Open sign-up" control but did not toggle it.
- Mobile and dark theme on the full install. I checked those only in the demo.
- Performance under load or with several users at once.
- Real users. All task success figures are walkthrough estimates.

I asked Ask AI two questions, one about a single log and one across all logs. My script for the second one then stalled while clicking a hidden element, and I stopped it. That stall came from the script, not the app.
