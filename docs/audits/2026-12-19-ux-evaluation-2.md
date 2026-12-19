# FlowMiner UX evaluation, round 2, 2026-12-19

Branch `feat/ux-round` at `f3ec14d`, build "ux". This round re-tests the app after the fix commits that followed the first evaluation (`docs/audits/2026-12-19-ux-evaluation.md`). I kept the method from round 1 so the two sets of scores can be compared. That means the Intent `evaluate` skill, the same nine cognitive walkthroughs, the same 0 to 4 heuristic rubric and the same weights (heuristics 50%, task success 35%, anti-patterns 15%).

I drove the app with my own headless Playwright (Chromium, a fresh private context per run) against the demo at http://localhost:3100 and the full install at http://localhost:3300. I tested the demo as a first-time visitor with empty localStorage before turning tours off. Screenshots are in `.playwright-mcp/ux-eval2-*.png`.

Test data I created on the full install was deleted afterwards through the API. That covers the project "ux-eval2 running" with its two logs, reference model and dashboard, plus the initiative "Reduce the wait before Leucocytes" in "stab sepsis". I also turned the public share link off before deleting the dashboard. The full install is back to its starting state of 2 projects, 1 dashboard and 0 initiatives.

## UX health score

**79 / 100** (round 1, 61)

| Part | Weight | Round 1 | Round 2 | Basis |
|---|---|---|---|---|
| Heuristics | 50% | 52 | 70 | Severity total 12 of 40 (was 19). 100 minus 12/40. |
| Task success | 35% | 72 | 90 | Mean of the nine walkthrough estimates below. |
| Anti-patterns | 15% | 60 | 80 | Three of five round-1 items fixed, two partly. One new stale-findings issue. |

Weighted sum 35 + 31.5 + 12 = 78.5. I rounded up to 79, the same way round 1 went from 60.2 to 61.

The fixes landed. Every round-1 finding has been worked on and none is untouched. Of the 26 items, 22 are fixed and 4 are partly fixed. The reference model upload works, the initiative measures what the page showed, the demo explains itself and the health score no longer calls everything Poor. What holds the score below 85 is a short list of new or leftover problems. The most visible are a broken first map after building a log, an Ask AI panel that still shows the old wrong findings, and a bottlenecks page that still offers to "save" time patients spend at home.

## Round-1 findings, status

### P0 and P1

| ID | Round-1 finding | Status | Evidence |
|---|---|---|---|
| P0-1 | Reference model upload fails for every file | Fixed | `/conformance/:logId` on the full install. A bad file now shows the server's reason in place: "The file is not valid XML: Start tag expected, '<' not found, line 1, column 1." The request goes out as `multipart/form-data`. A valid 6-task BPMN uploaded with a 200, matched 6 of 6 activities, listed "examine thoroughly, reinitiate request" as in the log but not in the model, and gave fitness 81.2% with 2 of 6 cases conformant and 16 deviations. `ux-eval2-w4-03-bad-model.png`, `ux-eval2-w4-04-good-model.png`. |
| P1-1 | "Track as initiative" saves a step wait as a case-duration baseline | Fixed | `/bottlenecks/:logId`, Leucocytes. The dialog opens on the same page with metric "Average wait before a step", step "Leucocytes", baseline 14h 43m and target 7h 21m in hours, not raw seconds. It even says "Measured on the whole log: 14h 43m. The page showed 17h, probably with filters on." After saving, a toast offers "Stay here" or "Open the initiative". "Measure again" reads 14h 43m, 0% progress, which is correct. `ux-eval2-w3-04-track-dialog.png`, `ux-eval2-w3-05-created.png`, `ux-eval2-w3-06-measured.png`. |
| P1-2 | Findings and Blueprint ignore what the activity means | Partly fixed | Fixed in the map findings, Blueprint, the PDF and the Ask AI answer. Release A to Return ER is now a "Note" titled "Time until cases come back, not a queue", and it is out of the Blueprint ranking and totals, with an "Include them in the ranking" toggle. The PDF repeats the caveat. The Ask AI answer says the 81-day wait "is time between visits after release, so it is not a bottleneck or a saving". **Still wrong in three places.** (1) `/bottlenecks/:logId` lists Return ER first, auto-selects it and offers "What if it were faster? ... 4,763 case-days saved", "Simulate a fix" and "Track as initiative" (`ux-eval2-w3-01-bottlenecks.png`). (2) The Ask AI panel's "Top findings" cards still show the old findings (new issue N2). (3) Blueprint's top two items are "Stop Leucocytes being done again" and "Stop CRP being done again", 28,353 of 42,701 hours. In a sepsis pathway, repeated lab draws are monitoring, not rework, so this is the same domain-blind framing at a smaller scale (`ux-eval2-bp-sepsis.png`). |
| P1-3 | Demo visitors never learn what FlowMiner is | Fixed | A fresh visitor lands on Projects with a "This is the FlowMiner demo" card. It has one paragraph on what the product does, the five sample processes in plain words, three starting points (sepsis map, Blueprint, Ask AI) and a self-host link (`ux-eval2-w1-01-landing.png`). The tour waits until the card is closed, and the demo tour only mentions things that work in the demo. "New to process mining?" now says "Open its map". |
| P1-4 | Health score and SLA rest on an unexplained 7-day default | Fixed | Each log is measured against its own target. The project page says "Target: 16 days (set from this log's typical duration)" with "Change target". Overview says "Cases over each log's target. Unless you set one, a log's target is its typical duration, so about 1 in 5 cases go over it." Scores are now Good or Fair (59 to 81), not all Poor (`ux-eval2-d-overview.png`, `ux-eval2-d-project-running.png`). One leftover: every log shows a breach rate near 20% by construction, so the "SLA breach rate" tile carries no signal until someone sets a target. The copy is honest about it. |

### P2

| ID | Round-1 finding | Status | Evidence |
|---|---|---|---|
| P2-1 | Raw system values in plain screens | Partly fixed | Fixed: inbox evidence now reads "Case duration 241.6 days" and "Time on the current step 0 seconds". Initiative metrics read "Invoices booked before goods receipt (%)". The connector says "The server name could not be found. Check the address." The catalogue says "Performance spectrum". Not fixed: the four demo drift tasks still say "max JSD 0.513" and "around 2011-01-06T08:02:00+00:00" (`ux-eval2-d-inbox-drift.png`). New raw values: the deviations table shows `unexpected_activity` and `missing_activity`. "DECLARE constraints" keeps the technical term, which the fix commit did on purpose. |
| P2-2 | Abandoned upload leaves a 0-case log | Fixed | Leaving at the mapping step shows "Not built yet. The columns were never mapped, so it has no cases. Unbuilt uploads are deleted after 7 days." with Delete and Resume. The project still offers "Add your first event log", and pickers do not list the unbuilt upload (`ux-eval2-w2-09-after-abandon.png`). |
| P2-3 | After building, the user lands outside the log workspace | Fixed, with a new bug | The build lands on `/process/:logId` with the tab bar and a banner: "Your event log is built: 6 cases, 42 events. This is its process map." The map itself is broken on that first view (new issue N1). |
| P2-4 | Naming drifts between nav and pages | Fixed | "Process landscape" opens a page titled "Process landscape" (`/capability-map`). Settings now has a Connectors tab. Overview and Projects both say "5 event logs, 1 object-centric". The Overview savings card says "$810.7K estimated across 4 initiatives in 3 projects" and links to "Pick a project" instead of one project. New count drift elsewhere is listed as N5. |
| P2-5 | Ctrl K does not cover settings or admin | Fixed | As admin, "invite" finds "Users" and "Invite a user". "connect database" finds Connectors, "sign-up" finds "Open sign-up" and "api key" finds API keys (`ux-eval2-w9-01-palette-invite.png`). In the demo, admin entries are hidden from the Viewer role, which is right. |
| P2-6 | No direct path from a bottleneck to its cases | Fixed | The panel has "Show these cases. Opens the cases that waited over 8m 22s, the median, as a filter you can remove." One click opens the Cases tab with 697 of 1,050 cases and a removable chip (`ux-eval2-w3-03-these-cases.png`). |
| P2-7 | Demo lock reasons only in `title` | Fixed | I tabbed to eight locked controls with the keyboard: New project, Upload a log, Blueprint "Track as initiative" and "Create a task", New dashboard, inbox Resolve, bottleneck "Track as initiative" and dashboard Share. Each is focusable (`aria-disabled="true"`, not `disabled`) and has `aria-describedby` pointing at visible text: "Off in the demo. Self-host FlowMiner to try this with your own data." Enter on a locked control does nothing (`ux-eval2-kbd-locked-focus.png`). |
| P2-8 | Public dashboard link is one checkbox with no expiry | Fixed | Share opens "Share a public, read-only link" with who can see it, "Link works for 7 days / 30 days / Never", and Cancel or "Create public link". When on, the header shows "Public · until Jan 18, 2027". "Turn off link" works, and the old URL then says "This dashboard is not available or the share link was turned off." (`ux-eval2-w6-04-share.png`, `ux-eval2-w6-06-share-on.png`, `ux-eval2-w6-09-shared-after-revoke.png`). |
| P2-9 | Private-network error tells an admin to ask their admin | Fixed | Testing `localhost` gives the exact `.env` line `FLOWMINER_CONNECTOR_ALLOWED_NETWORKS=127.0.0.1/32` with "Copy the line", how to append it, and a tip to use `host.docker.internal` (`ux-eval2-w5-06-localhost.png`). |

### P3

| Round-1 item | Status | Evidence |
|---|---|---|
| Map zooms to huge overlapping nodes when Ask AI opens | Fixed | The map stays put behind the panel through an answer (`ux-eval2-ask-answer.png`). A similar overlap now shows on cold load instead (N6). |
| Grammar "each of those case", "1 cases" | Fixed | Now "the 4 cases of 1,050 that go through it ... shorten each of those cases". New slips are in N12. |
| Dashboard "Throughput 23" has no unit | Fixed | "23 cases completed in the latest 90 days" (`ux-eval2-d-dash-view.png`). |
| Ask AI chart labels truncate | Fixed as far as I saw | The cross-log answer charts show full log and activity names (`ux-eval2-w8-04-answer-top.png`). |
| Process City labels overlap | Fixed | On BPIC 2019 the labels sit apart with boxes (`ux-eval2-big-city.png`). |
| 390px log tabs scroll with no cue, small map controls | Fixed | A chevron sits at the right of the tab bar. My scan found no control under 24px on the mobile map, Blueprint, bottlenecks, inbox or projects pages (`ux-eval2-390-map.png`). |
| "Live updates paused" with no reason in the demo | Fixed | The demo dashboard says "Updated just now". |

### Anti-pattern items

| # | Round-1 item | Status | Evidence |
|---|---|---|---|
| 1 | Domain-blind savings (Return ER) | Partly fixed | See P1-2. Fixed in Blueprint, findings, the PDF and the Ask AI answer. Still offered as a saving on the bottlenecks page and still shown in the Ask AI panel's cards. |
| 2 | "Critical" for one case | Fixed | Critical now needs 20 cases and 2% of the log. The one-case finding is gone from the map, and the 4-case one is a "Note". |
| 3 | Everything is Poor | Fixed | Scores range from 59 Fair to 81 Good. The running example is 72 Fair with Medium findings, not Critical. |
| 4 | False drift alarms | Partly fixed | The rule now needs enough data and a real change (commit `b6c65ec`). I could not trigger a new run to verify. The four High "Conformance drift detected" tasks from before the fix are still open in the demo inbox, including the one on the six-case running example (`ux-eval2-d-inbox.png`). A demo visitor sees exactly what round 1 saw. |
| 5 | Initiative tracks the wrong metric | Fixed | See P1-1. |

Tally: 26 round-1 items. 22 fixed, 4 partly fixed (P1-2, P2-1, anti-pattern 1, anti-pattern 4), 0 not fixed.

## Anti-pattern verdict

**Minor issues.** I found no deceptive patterns, the same as round 1. There is no confirmshaming, no fake urgency, no prechecked consent and no nagging. The share link now has a real consent step. What remains is the honesty problem in automated output, now much smaller:

- The bottlenecks page still frames a return visit as a fixable wait and offers to track it (P1-2 leftover, high).
- The Ask AI panel shows the retracted "Return ER is your biggest bottleneck" and the one-case Critical finding next to an answer that says the opposite (N2, medium).
- Repeated lab tests in a clinical log are ranked as rework to "stop" (P1-2 leftover, medium).
- A findings card states something false: "Out of 846 variants, 846 are required to capture 80% of cases" (N4, medium).
- Old false drift alarms sit in the demo inbox (anti-pattern 4, low, data cleanup only).

## New issues

### P0, critical

None.

### P1, major

**N1. The first map after building a log shows one node in an empty canvas.**
Where: "Build the event log" on `/upload/:projectId`, landing on `/process/:logId`.
Evidence: I reproduced it twice with the running example. With the "Your event log is built" and data-quality banners above it, the canvas shows only "reject request" at the bottom and nothing else, still the same at 15 seconds (`ux-eval2-w2-07-after-build.png`, `ux-eval2-w2-11-built-15s.png`). A plain reload of the same URL draws the full map (`ux-eval2-w2-12-reload-map.png`). The two banners push the canvas down by about 100px after the camera has been fitted, so the graph sits above the visible area. That timing points at the "steady map camera" change, but I did not confirm it in code.
Impact: this is the payoff of walkthrough 2, the first look at the user's own process. A new user sees one box and may think the log or the import is broken. The findings panel beside it describes a process the map does not show.
Route: `/fortify` (re-fit the camera when the canvas resizes or the banners mount).

### P2, minor

**N2. The Ask AI panel shows the old, retracted findings.**
Where: "Ask about this log" on the sepsis log, demo and full install. The "Top findings in this log" cards and suggested questions.
Evidence: the cards say "Return ER is your biggest bottleneck", "Cases wait longest between Release E and Return ER ... in the 1 case of 1,050", and the suggestions include "Why does Return ER take so long?". The map beside it says Release A is the biggest bottleneck and lists Return ER as a Note (`ux-eval2-ask-panel.png`). `GET /api/v1/ai/chat-suggestions/:id` returns the old titles. Likely cause: the fix commit `4098d45` bumped the cache keys to `insights_v2` and `bottlenecks_v2`, but `chat_suggestions` in `backend/app/api/ai.py` is cached for 12 hours under an unversioned key, so results computed before the fix are still served. This copy may clear itself here within 12 hours, but every future change to findings will hit the same problem on upgrade.
Impact: the first thing on the Ask AI panel contradicts the map and repeats the claim round 1 flagged as harmful.
Route: `/fortify` (version or invalidate the cache with the insights), `/blueprint` (one source for findings).

**N3. The bottlenecks page still sells a return visit as a saving.**
Where: `/bottlenecks/:logId` on sepsis.
Evidence: Return ER is the first row, flagged "Low", and is selected by default. Its panel says "Avg case would take 23d 22h ... 4,763 case-days saved across the whole log" and offers "Simulate a fix" and "Track as initiative" (`ux-eval2-w3-01-bottlenecks.png`). Blueprint and findings mark this hand-off as time between visits. This page does not. I counted this under P1-2 as partly fixed. It is listed here so it gets its own fix.
Route: `/articulate` (same "not a queue" note), `/fortify` (exclude it from the default selection and what-if).

**N4. Two findings state impossible or meaningless numbers.**
Where: sepsis map, "Show all 17 findings".
Evidence: "No dominant path, 846 variants needed to cover 80% of cases. Out of 846 variants, 846 are required to capture 80% of cases." With 1,050 cases and a top variant of 35 cases, fewer than 846 variants cover 80%, so the sentence is false. "The slowest variant takes 422.3d, while the fastest takes 5.9m, a 103075.7x difference." compares against a 6-minute single-case variant and prints a six-digit ratio (`ux-eval2-findings-all.png`).
Impact: a consultant who quotes either one gets caught out. These are Medium severity, so they sit near the top of the list.
Route: `/fortify` (coverage arithmetic, minimum support for the spread ratio), `/articulate`.

**N5. Counts disagree between the project page and the log page.**
Where: `/projects/:id` against `/process/:logId` for Demo · Sepsis Cases.
Evidence: the project page's "Jump to" shows Performance with a badge of 2 and "Findings in sepsis.csv, All 11". The log page shows Performance with a badge of 3 and "17 findings in this log" (`ux-eval2-d-project-sepsis.png`, `ux-eval2-w1-06-sepsis-map.png`). The bottlenecks page also calls Leucocytes "Bottleneck score 89.7 of 100, rank 1" with a Medium flag, while Release A, lower in rank, is Critical.
Route: `/organize`, `/articulate`.

**N6. On a cold first load the map shows stacked, oversized, overlapping nodes for several seconds.**
Where: sepsis map, reached from the demo welcome's "See a real process".
Evidence: at about 4 to 7 seconds the nodes are drawn huge and on top of each other ("Release A" over "Return ER", "LacticA" cut off). The layout settles by about 10 seconds (`ux-eval2-w1-04-sepsis-map-fresh.png`, `ux-eval2-w1-06-sepsis-map.png`, then `ux-eval2-map-sepsis-10s.png`). On a first visit, tour step 1 "Toolbar controls" opens over this frame.
Impact: it is the very first map a demo visitor sees.
Route: `/fortify` (hide the canvas or show a loading state until the layout is done).

**N7. The Dashboards list overflows at 390px.**
Where: `/dashboards`, 390px, demo.
Evidence: the page scrolls sideways. The dashboard cards and their widget previews are cut off on the right (`ux-eval2-390-dash.png`). This was the only page with horizontal overflow among 14 screens I checked at 390px.
Route: `/transpose`.

### P3, cosmetic

- **N8.** An unknown connector slug renders a hollow form. `/projects/:id/connect/postgres` (the real slug is `postgresql`) shows "Connect postgres" with only a name field, four "Not run" checks and a Test button, with no error (`ux-eval2-w5-01-pg-form.png`). Route `/fortify`.
- **N9.** Same-day re-uploads look identical in pickers. The dashboard log picker listed "running-example.csv, 6 cases · uploaded Dec 19, 2026" twice (`ux-eval2-w6-02-template-step.png`). Round 1's disambiguation by date does not separate two uploads on one day. Route `/fortify`.
- **N10.** The filter from "Show these cases" follows you back to the bottlenecks page and changes its numbers (Leucocytes 14h 43m becomes 17h). The what-if panel then mixes the filtered table with whole-log numbers ("over 1,012 of 1,050 cases"). The prefilled initiative description quotes the filtered "17h ... 2,914 runs" while the baseline is the whole-log 14h 43m. Route `/journey`, `/articulate`.
- **N11.** The Ctrl K palette does not find the new per-log SLA target. "sla" and "sla target" return only analyses. Route `/organize`.
- **N12.** Copy slips: "1 silent steps", "drift point(s)", `unexpected_activity`, ISO timestamps in drift text, and em dashes in Ask AI answers (before "the top-ranked item" and "far above" in the two answers I got). Route `/articulate`.
- **N13.** Closing the demo welcome does not start the demo tour until the next page load. On the map, the process tour's first step opens centered over a dimmed page with no visible spotlight on the toolbar it describes (`ux-eval2-w1-05-tour-on-map.png`). Route `/journey`.
- **N14.** The upload page still needs a separate "Upload file" click after picking a file. This was the round-1 hesitation in walkthrough 2, and it is unchanged. Route `/journey`.

## Heuristic scores

Scale: 0 none, 1 cosmetic, 2 minor, 3 major, 4 catastrophic.

| # | Heuristic | Round 1 | Round 2 | Evidence for round 2 |
|---|---|---|---|---|
| H1 | Visibility of system status | 1 | 1 | Still strong. The build toast now says "Opening its process map" and it does. Ask AI shows progress, and the cross-log answer took 21 seconds instead of about 90. The demo no longer shows a false "paused". Held at 1 by the pre-layout map frames (N6). |
| H2 | Match with the real world | 3 | 2 | Most raw values are gone, and returns are named as time between visits. Left: the drift tasks' JSD text, snake_case deviation types, repeated lab tests framed as rework, and the bottlenecks page what-if on Return ER (P2-1, P1-2, N3). |
| H3 | User control and freedom | 2 | 1 | Track as initiative stays in place with "Stay here". Unbuilt uploads can be resumed or deleted. Share links can be turned off. Minor: the "Show these cases" filter silently follows you back (N10). |
| H4 | Consistency and standards | 2 | 2 | Nav labels, page titles and log counts now agree, and every lock uses one pattern. New contradictions keep it at 2: Ask AI cards against the map (N2), and badge and finding counts between the project and log pages (N5). |
| H5 | Error prevention | 3 | 1 | The initiative prefill matches its metric, share needs a confirm and an expiry, and unbuilt logs stay out of pickers. Left: Return ER can still be tracked as an initiative (N3), and same-day duplicates are indistinguishable (N9). |
| H6 | Recognition rather than recall | 1 | 1 | The palette now covers settings, users, invites, connectors and API keys. Missing the SLA target (N11). |
| H7 | Flexibility and efficiency | 1 | 1 | Unchanged. Ctrl K, the "?" sheet, deep links from Ask AI, CSV everywhere. "Show these cases" saves two hops. |
| H8 | Aesthetic and minimalist design | 1 | 1 | Severity is now calibrated, so Critical stands out again. Dark theme holds. Held at 1 by the one-node map after build (N1, scored under task success) and the 390px dashboards overflow (N7). |
| H9 | Recognize, diagnose, recover from errors | 3 | 1 | The reference model shows the server's reason. Connector errors are plain and the private-network message gives the exact fix. Left: the unknown connector slug shows a hollow form with no message (N8). |
| H10 | Help and documentation | 2 | 1 | The demo welcome frames the product and the demo tour fits the demo. Minor tour timing and spotlight slips (N13). |

Total 12 of 40 (round 1, 19).

## Cognitive walkthrough results

Same four questions per step as round 1. Q1 will they try, Q2 will they see the control, Q3 will they connect it to the goal, Q4 will they see progress. Pass is four yes, hesitation is one no, failure is two or more.

### 1. Demo visitor, first visit

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Land on the demo | Yes | Yes | Yes | Yes | Pass | Welcome card says what FlowMiner does and what the five samples are. No tour on top of it. |
| Pick something to open | Yes | Yes | Yes | Yes | Pass | "See a real process" goes straight to the sepsis map. Scores are Good or Fair. |
| Open a process map | Yes | Yes | Yes | No | Hesitation | For 4 to 7 seconds the map is a pile of oversized overlapping nodes under tour step 1 (N6). It settles by about 10 seconds. |
| Find the biggest problem | Yes | Yes | Yes | Yes | Pass | "Release A is your biggest bottleneck" and "Time until cases come back, not a queue" as a Note. |
| Try Ask AI | Yes | Yes | Yes | No | Hesitation | The answer is good and took 20 seconds. The panel's starter cards still say Return ER is the biggest bottleneck, against the map (N2). |

Estimated success 88% (was 75%).

### 2. Analyst on the full install, CSV to map

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Create project | Yes | Yes | Yes | Yes | Pass | Unchanged. |
| Choose upload | Yes | Yes | Yes | Yes | Pass | Unchanged. |
| Pick the file | Yes | Yes | Yes | No | Hesitation | A separate "Upload file" click is still needed (N14). |
| Map columns | Yes | Yes | Yes | Yes | Pass | Same good guesses, confidence labels and preview. |
| Build the log | Yes | Yes | Yes | Yes | Pass | Under 2 seconds. |
| Reach the map | Yes | Yes | Yes | No | Hesitation | Lands on the map with the tab bar (fixed), but the map shows one node until a reload (N1). |

Estimated success 88% (was 85%). The navigation failure is gone. The feedback failure is new.

### 3. Why is the process slow, then track it

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Performance | Yes | Yes | Yes | Yes | Pass | Badge "3". |
| Pick a bottleneck | Yes | Yes | No | Yes | Hesitation | The default selection is Return ER, with a what-if saving that is not real (N3). Leucocytes needs a click. |
| See evidence | Yes | Yes | Yes | Yes | Pass | Hand-offs, what-if, score and rank. |
| Get to the cases | Yes | Yes | Yes | Yes | Pass | "Show these cases" opens the slow cases as a removable filter (fixed). |
| Track as initiative | Yes | Yes | Yes | Yes | Pass | Correct metric and step, baseline in hours, stays on the page, "Measure again" reads the same value (fixed). |

Estimated success 85% (was 45%). The risk left is a user who tracks the default row, Return ER.

### 4. Conformance against a reference model

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Conformance | Yes | Yes | Yes | Yes | Pass | Three clear choices. |
| Choose "Your designed process" | Yes | Yes | Yes | Yes | Pass | Formats and name-matching stated. |
| Upload the BPMN | Yes | Yes | Yes | Yes | Pass | Bad file gives the server's reason. Good file is stored and matched (fixed). |
| Read results | Yes | Yes | Yes | Yes | Pass | Fitness, conformant cases, model against log, deviations table with "Explain". Raw type names in the table (P2-1). |

Estimated success 90% (was 20%).

### 5. Connect a system

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find connect | Yes | Yes | Yes | Yes | Pass | Project page, or Ctrl K "connect database". |
| Choose PostgreSQL | Yes | Yes | Yes | Yes | Pass | Unchanged. A mistyped deep link gives a hollow form (N8). |
| Test with empty fields | Yes | Yes | Yes | Yes | Pass | "Fill in server address, database name, username first." |
| Test a bad host | Yes | Yes | Yes | Yes | Pass | "The server name could not be found. Check the address." Input kept. |
| Test localhost | Yes | Yes | Yes | Yes | Pass | Exact `.env` line with a copy button (fixed). |
| Save | | | | | Blocked by design | No reachable database. |

Estimated success 88% (was 80%).

### 6. Dashboard, build and share

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| New dashboard | Yes | Yes | Yes | Yes | Pass | Templates by process type. |
| Pick scope and log | Yes | Yes | Yes | Yes | Pass | Unbuilt uploads are gone from the picker. Two same-day uploads of one file still look identical (N9), an edge case. |
| See widgets | Yes | Yes | Yes | Yes | Pass | 10 widgets. Throughput has a unit. |
| Share | Yes | Yes | Yes | Yes | Pass | Confirm with expiry, public badge in the header, turn off works (fixed). |

Estimated success 92% (was 90%).

### 7. Blueprint to a client-ready export

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find Blueprint | Yes | Yes | Yes | Yes | Pass | Now also from the demo welcome, "What to fix first". |
| Read the list | Yes | Yes | Yes | Yes | Pass | Return visits are pulled out with a clear note and a toggle. |
| Set rates | Yes | Yes | Yes | Yes | Pass | Inline "Rates and factors" panel. |
| Export | Yes | Yes | Yes | Yes | Pass | CSV in 0.06s, 5-page PDF in 0.17s. The PDF carries the "Time between visits, not a queue" section. |
| Trust the content | Yes | Yes | No | Yes | Hesitation | Top two items are "stop" repeated lab tests in a clinical log (P1-2 leftover). |

Estimated success 90% (was 85%).

### 8. Ask AI across all logs

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Ask AI | Yes | Yes | Yes | Yes | Pass | Sidebar opens the panel, "Ask across all your logs...". |
| Ask a cross-log question | Yes | Yes | Yes | Yes | Pass | "Which of my logs has the most rework" got sepsis.csv at 70.9% with two charts and "The drivers are lab measurements". It excluded the OCEL log and said so. 21 seconds. |
| Click a source | Yes | Yes | Yes | Yes | Pass | Links to `/rework/:id` and `/process/:id`. |

Estimated success 92% (was 85%).

### 9. Admin

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find users | Yes | Yes | Yes | Yes | Pass | Ctrl K "invite" or "users" finds Users and "Invite a user" (fixed). |
| Invite | Yes | Yes | Yes | n/a | Pass | Unchanged. Not sent. |
| Open registration | Yes | Yes | Yes | n/a | Pass | Also in Ctrl K as "Open sign-up". Not toggled. |
| Check settings | Yes | Yes | Yes | Yes | Pass | Profile, Security, Connectors, Workspace, AI provider, System health. |

Estimated success 95% (was 85%).

### Task success, before and after (estimates, not measured)

| Task | Round 1 | Round 2 | Main friction now |
|---|---|---|---|
| 1 Demo first visit | 75% | 88% | Map pre-layout frame, stale Ask AI cards |
| 2 CSV to map | 85% | 88% | One-node map after build, extra upload click |
| 3 Bottleneck to initiative | 45% | 85% | Return ER selected by default with a false saving |
| 4 Reference model conformance | 20% | 90% | Raw deviation type names |
| 5 Connect a system | 80% | 88% | Hollow form on a wrong slug |
| 6 Dashboard and share | 90% | 92% | Same-day duplicate log names |
| 7 Blueprint export | 85% | 90% | Lab repeats ranked as rework |
| 8 Ask AI across logs | 85% | 92% | Em dashes in answers |
| 9 Admin | 85% | 95% | None found |
| Mean | 72% | 90% | |

## Positive findings

Everything round 1 listed still holds. These are new or clearly better.

- **The demo welcome.** One paragraph, five samples in plain words, three doors that each land on a real result, and no tour stacked on top (`ux-eval2-w1-01-landing.png`).
- **Honest return visits.** "Time until cases come back, not a queue" in findings, Blueprint and the PDF, with an opt-in toggle instead of silently dropping the data.
- **Severity calibration.** Critical needs 20 cases and 2% of the log. Small findings say how many cases they rest on.
- **Track as initiative.** Right metric, right step, readable units, a note when the page was filtered, and you stay where you were.
- **Locked controls.** One pattern everywhere, visible text plus `aria-describedby`, focusable with the keyboard.
- **Share links.** Confirm, expiry, a "Public · until" badge in the header, and a clean revoked state.
- **The private-network message.** It gives the exact line to paste, how to append to an existing value, and the Docker host tip.
- **Ask AI speed.** About 20 seconds per answer in both runs, down from about 90 in round 1, with the same charts and source links.
- **390px and dark.** No horizontal overflow on 13 of 14 screens at 390px, including five full-install screens in dark mode that round 1 did not check (`ux-eval2-full-dark390-*.png`).

## Recommended actions

Grouped by the Intent skill that owns the fix, highest priority first in each group.

**`/fortify`**, for N1, N2, N3, N4, N6, N8 and N9.
1. Re-fit the map camera when the canvas resizes after a build (N1).
2. Version the `chat_suggestions` cache with the insights, or derive the panel cards from `insights_v2` (N2).
3. Keep return visits out of the bottlenecks default selection and the what-if (N3).
4. Fix the variant-coverage arithmetic and add minimum support to the duration-spread ratio (N4).
5. Hide the map until the first layout is done (N6).
6. Show "Unknown source" for a bad connector slug (N8), and add the upload time to same-day duplicate log names (N9).
7. Close or purge the pre-fix drift tasks in the demo seed (anti-pattern 4).

**`/articulate`**, for P1-2 leftovers, P2-1 leftovers, N5 and N12.
1. Do not call repeated lab tests or measurements "rework" in Blueprint and findings when they look like monitoring. At least say so in the item text (P1-2).
2. Rewrite the drift task text without JSD and ISO timestamps, and label the deviation types (P2-1, N12).
3. Make the project page badge and findings count match the log page (N5).
4. Fix "1 silent steps" and "drift point(s)", and keep em dashes out of Ask AI answers (N12).

**`/journey`**, for N10, N13 and N14.
1. Drop the "Show these cases" filter when the user goes back, or show it clearly on the bottlenecks page, and keep the prefilled description in step with the baseline (N10).
2. Start the demo tour when the welcome closes, and spotlight the toolbar in the map tour (N13).
3. Start the upload as soon as a file is picked (N14).

**`/organize`**, for N11.
1. Index "SLA target" and "Change target" in Ctrl K.

**`/transpose`**, for N7.
1. Fit the dashboard cards to 390px.

**`/measure`**
1. The default SLA target puts every log at about 20% breach. Consider hiding the breach tile until a target is set, or label it "against typical duration".
2. Instrument walkthroughs 2 and 3. These estimates are the second round of guesses, and real completion data would settle the post-build map question fastest.

**`/blueprint`**
1. Findings come from at least three paths (insights, the chat-suggestions cache, the project summary) and they drifted apart in this round (N2, N5). One source with one cache version would prevent the next round of contradictions.

## What I did not evaluate

- Screen reader output. I checked focus and `aria-describedby` on locked controls with the keyboard, but I did not run a screen reader.
- Whether new drift tasks are still raised falsely. The fix is in the scheduler and I could not trigger a run.
- Sending invitations, email, scheduled reports and alert delivery.
- A connector sync end to end. There was no reachable database.
- OCPM, Replay, Live pulse, simulation, predictions and most of the 51 analyses.
- Registration and password reset.
- Real users. All task success figures are walkthrough estimates.

I asked Ask AI two questions, one on the sepsis log and one across all logs.
