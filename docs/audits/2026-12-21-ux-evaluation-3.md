# FlowMiner UX evaluation, round 3, 2026-12-21

Both installs ran `origin/main` at `c2ee2ea`. That is v0.4.0 plus per-log settings and step roles, the one-scroller layout and the 21 changes from the information architecture review. I kept the round 1 and round 2 method so the scores compare. That means the Intent `evaluate` skill, the same nine cognitive walkthroughs, the same 0 to 4 heuristic rubric and the same weights (heuristics 50%, task success 35%, anti-patterns 15%).

I drove the app with my own headless Playwright (Chromium, one browser at a time, a private context per run). The demo is http://localhost:3100 and the full install is http://localhost:3300, signed in as the local admin. I tested the demo welcome and both tours as a first-time visitor with empty localStorage. Everything else ran with `flowminer-tours-off=1`. I checked 63 routes at 1440x900 for title, breadcrumb, sidebar state, active tab, scroll containers and console errors. I checked 13 log pages for sticky tabs and scrolling at 1440x900, 1440x1320 and 390x844, plus 25 more screens at 390x844 and 10 in dark mode. I ran about 40 Ctrl K queries across both installs. Screenshots are in `.playwright-mcp/eval3-*.png`.

This is a report only. I changed no app code and committed nothing.

On the full install I created the project "ux-eval3 running" and uploaded the running example to it. I changed the step role of "Admission NC" on stab sepsis and put it back with "Use the rule", set a 5-day SLA target on my own log, and switched the Overview SLA chip to 14d and back to "Per log". I then deleted the project through the API. The install is back to 2 projects, no person-set step roles and the Overview on "Per log". I created no initiatives or dashboards. I asked Ask AI one question.

## UX health score

**87 / 100** (round 2, 79. Round 1, 61)

| Part | Weight | Round 1 | Round 2 | Round 3 | Basis |
|---|---|---|---|---|---|
| Heuristics | 50% | 52 | 70 | 82.5 | Severity total 7 of 40 (was 12). 100 minus 7/40. |
| Task success | 35% | 72 | 90 | 92.8 | Mean of the nine walkthrough estimates below. |
| Anti-patterns | 15% | 60 | 80 | 88 | All round 2 honesty items fixed but one. Two smaller savings framings remain. |

Weighted sum 41.25 + 32.5 + 13.2 = 86.95, rounded to 87.

The round 2 list is nearly gone. Of 18 tracked items, 15 are fixed. The information architecture work landed almost whole, with 19 of 21 changes fixed and 2 partly fixed. Every log page now sits in the log frame. Every tab has a real title. Ctrl K finds what the catalogue holds, even with typos, and the 12 tree-test tasks all have a working path. I saw no React errors and no failed requests on any page reached through the UI.

What keeps the score under 90 is a set of smaller new problems, and most come from the layout and IA changes themselves. The map's own controls now sit below the fold while the wheel zooms the map instead of scrolling the page. One log has two different health scores. A Settings button links to itself. There are two separate ways to mark an expected repeat, and only one of them counts.

## Round 2 findings, status

18 items. That is the four items round 2 left partly fixed, plus its new findings N1 to N14.

| ID | Round 2 finding | Status | Evidence |
|---|---|---|---|
| P1-2 | Domain-blind framing in bottlenecks, Ask AI cards and Blueprint | Fixed | Bottlenecks lists Return ER under "Time until cases come back, not a queue" and selects Release A by default. Leucocytes, CRP and LacticAcid sit under "Scheduled or routine steps", out of the ranking, with "Include them in the ranking". Blueprint and Rework pull them out the same way ("Repeated by design, like regular lab tests"). Step roles lets a person change any of it (`eval3-sepsis-bottlenecks.png`, `eval3-demo-blueprint.png`). One framing leftover is new issue E5. |
| P2-1 | Raw system values | Fixed | Open drift tasks now read "The mix of paths through the process changed around 1 January 2019. The change score is 0.85, which is how much the mix of paths changed, on a scale of 0 to 1" (`eval3-demo-inbox-drift-bpic.png`). Deviation types get a label in `backend/app/services/humanize.py` (commit `6a2ec5f`). I confirmed that in code only, because no demo log showed deviations. Closed tasks keep the old text (E-copy, P3). |
| AP-1 | Domain-blind savings on Return ER | Fixed | See P1-2. The what-if now runs on Release A, "295 case-days saved across the whole log". |
| AP-4 | False drift alarms | Partly fixed | The running example task is gone and the text is plain. A High "Conformance drift detected on bpic2019_p2p.csv.gz" is still open in the demo inbox. Its history says "Last change, now open 20 Dec, 03:00", so the rule fired again after the fix. It compares 56,599 cases with 202 that started at the very end of the log. That looks like the same edge-of-log false alarm (E6). |
| N1 | One-node map after building a log | Fixed | Built the running example. At 3 seconds the map shows all 6 steps under "Your event log is built: 6 cases, 42 events" (`eval3-w2-05-built-3000.png`). |
| N2 | Ask AI panel shows retracted findings | Fixed | Cards read "Release A is your biggest bottleneck", the duration spread and the rework rate, matching the map. Suggestions ask about Release A (`eval3-w1-06-ask-panel.png`). |
| N3 | Bottlenecks sells a return visit as a saving | Fixed | See P1-2. |
| N4 | Impossible variant and spread numbers | Fixed | Now "846 different paths for 1,050 cases. The most common one covers 35 cases" and "The slowest variant takes 422.3d on average, against 7.3d for the median variant, 58 times as long" (`eval3-sepsis-findings-all.png`). |
| N5 | Counts differ between project and log page | Fixed | Demo sepsis shows "All 18" and a Performance badge of 2 on both pages. The full install shows 21 and 2 on both. A different count clash is new (E2). |
| N6 | Oversized overlapping nodes on cold load | Fixed | Frames at 1.5, 3.5, 6 and 9 seconds all show the laid-out map (`eval3-w1-04-map-1500.png`). |
| N7 | Dashboards overflow at 390px | Fixed | No sideways scroll on Dashboards or 24 other screens at 390x844 (`eval3-d390-_dashboards.png`). |
| N8 | Unknown connector slug gives a hollow form | Fixed | `/connect/postgres` redirects to PostgreSQL. `/connect/foobar` says "We don't know that source. There is no source called foobar" with "See all sources" (`eval3-connect-unknown-source.png`). |
| N9 | Same-day duplicates look identical in pickers | Fixed | The dashboard log picker is scoped by project. Compare logs groups its options by project (`eval3-d-01-template-picker.png`). |
| N10 | "Show these cases" filter follows you back | Fixed | The panel says "The filter stays on Cases and clears when you leave". After Back, Release A reads 2d 4h again, the whole-log value. |
| N11 | Ctrl K does not find the SLA target | Fixed | "sla target" gives "Change SLA target". From `/projects` it asks for a log, then opens the editor with the input focused (`eval3-k-sla-picker.png`, `eval3-k-sla-editor.png`). |
| N12 | Copy slips | Partly fixed | "1 silent steps" and "drift point(s)" are gone from open tasks, and the Ask AI answer had no em dashes. New slips are listed under E-copy (P3). |
| N13 | Demo tour timing and spotlight | Fixed | Closing the welcome starts the tour at once. The map tour spotlights the toolbar (`eval3-w1-02-after-close.png`, `eval3-w1-05-tour-0.png`). |
| N14 | Upload needs a second click | Still open | After picking a file the page shows "running-example.csv 3.7 KB · CSV" and an "Upload file" button (`eval3-w2-03-after-pick.png`). |

Tally: 18 items. 15 fixed, 2 partly fixed (AP-4, N12), 1 still open (N14).

## Information architecture changes, status

| # | Change | Status | Evidence |
|---|---|---|---|
| P1-1 | 13 log pages inside the log frame | Fixed | All 13, plus the new Step roles page, show "Projects / Demo · Sepsis Cases", the log header and the tab bar with "All analyses" active. Each has its own section heading ("Replay", "Process changes over time", "What uses this log") and no second breadcrumb (`eval3-frame-*.png`). |
| P1-2 | Browser title on every route | Fixed | 63 of 63 routes have a title, for example "Waiting times · sepsis.csv · FlowMiner", "Audit log · Settings · FlowMiner", "Connect a system · ux-eval3 running · FlowMiner" and "Page not found · FlowMiner". |
| P1-3 | Palette reads the catalogue | Fixed | Ctrl K groups use the catalogue questions ("Where is time lost?", "Why does it happen?"). "bpmn" and "happy path" now find BPMN model and Happy path. |
| P1-4 | Word matching | Fixed | "slow steps" gives Bottlenecks, Waiting times and Performance map. "why are cases late" gives Cases at risk, Bottlenecks and Root cause. Typos get "Did you mean" ("bottlenek", "conformnce"). |
| P1-5 | One home | Fixed | The logo, `/`, sign-in and the 404 button all go to `/projects`. Projects is the first sidebar row. |
| P1-6 | One name for compare | Fixed | One page, "Compare logs", with "Side by side table" and "Two logs in detail". The project card says "Compare logs". |
| P2-1 | One project tool list | Fixed | Project tabs, the sidebar switcher and the Project tools card all list the same eight tools in the same order (`eval3-p-03-switcher.png`). Both lists now show on the same page (P3). |
| P2-2 | Sidebar regroup | Fixed | "Track and act" holds Initiatives, KPIs, Automations and Compare logs. "Process library" holds Process landscape, Process governance and Process templates. |
| P2-3 | Account menu holds account things, admin pages become Settings tabs | Partly fixed | The account menu is "Profile, Dark theme, Sign out". Settings has Profile, Security, Connectors, Users, Teams, Usage, Audit log, AI provider and System health. Old `/admin/*` and `/connectors` URLs redirect. But the "Open Connectors" button on Settings > Connectors links to `/connectors`, which redirects back to the same tab (E3). |
| P2-4 | OCEL into "Add a log" | Fixed | The project "Add a log" menu offers "Upload a file", "Connect a system", "Build from tables" and "Object-centric log (OCEL)" (`eval3-p-02-addlog-menu.png`). The account menu no longer lists Object-centric mining. |
| P2-5 | Initiatives and KPIs across all projects | Fixed | Both open on "All projects" with a project picker. The demo shows "4 initiatives · $810,653 saved so far" across projects, with no redirect. |
| P2-6 | Index the pills and rename them | Fixed | The pills read "Waiting times" and "Steps to automate", and both are in the catalogue and Ctrl K. |
| P2-7 | Palette empty state and actions | Fixed | Empty Ctrl K shows Recent logs, Go to (13 pages), Start here, then question groups folded to one row each. Actions include New project, Add a log, New dashboard, New KPI, Change SLA target and Switch to dark theme. In the demo they show "Off in the demo" as the reason. |
| P2-8 | Zero-result recovery | Fixed | "xyzzy" offers Good places to start, Browse all analyses and Ask AI. Commit `6731ecc` adds a no-results counter, which I did not check from the UI. |
| P2-9 | Index OCEL analyses, rename OPerA | Fixed | "opera" and "ocel" find "Waits between objects" and the six other object-centric analyses. From a standard log the result opens the OCEL list, not the analysis (P3). |
| P2-10 | Crumbs on global pages with project data | Partly fixed | Library pages show the crumb "Process library", and `/compare/:projectId` and `/kpis/:projectId` show "Projects / project". `/ocpm` still has no crumb and no sidebar highlight, so it gives no "where am I" cue. |
| P2-11 | Catalogue regroup | Fixed | Nine question groups, including "Why does it happen?", "What is it worth?", "See the process" and "Ask and export". Priorities, Process health, What uses this log, Step roles and Compare with another log moved to "About this log". |
| P3-1 | `aria-current` on rows lit by other routes | Fixed | `/alerts` marks Inbox and every Settings tab marks Settings with `aria-current="page"`. |
| P3-2 | Label sweep | Fixed | City view, Live view, Priorities, What uses this log, Handover network, Log builder and Journeys are each one name everywhere I looked. Two leftovers are in E-copy. |
| P3-3 | Route renames with redirects | Fixed | `/action-rules` goes to `/automations`, `/capability-map` to `/landscape`, `/benchmark` to `/compare`, `/compare-logs/:id` to `/compare/:project?mode=logs&a=:id`, and `/process-city/:id` to the City view. |
| P3-4 | Merge the compare pages, add "Compare with another log" | Fixed | Merged page as above. "Compare with another log" is in "About this log" and the switcher, and it opens two-logs mode with this log picked. |

Tally: 21 changes. 19 fixed, 2 partly fixed (P2-3, P2-10), 0 still open.

### The 12-task tree test, walked on the real app

This was not a study with participants. I checked that each task has a findable path through the sidebar, tabs or Ctrl K.

| # | Task | Path found | Ctrl K query that works |
|---|---|---|---|
| T1 | Open the map of yesterday's log | Sidebar Recent logs, or Ctrl K Recent logs | (empty palette) |
| T2 | Steps where cases wait longest | Log > Performance > Bottlenecks | "slow steps" |
| T3 | Same person approved and paid | All analyses > Do cases follow the rules? > Separation of duties | "same person" |
| T4 | BPMN model against reality | Log > Conformance > Your designed process | "bpmn" |
| T5 | Two months side by side | All analyses > Why does it happen? > Compare two groups | "two months" |
| T6 | Cycle time across a project's logs | Track and act > Compare logs, or project tab Compare logs | "compare" |
| T7 | Savings of every initiative | Track and act > Initiatives (all projects) | "savings" |
| T8 | Connect Jira | Project > Add a log > Connect a system | "jira" |
| T9 | Invite a colleague | Settings > Users > Invite user | "invite" |
| T10 | Who approves model changes | Process library > Process governance | "who approves" |
| T11 | What breaks if this log is deleted | About this log > What uses this log | "delete log" |
| T12 | Open cases likely to miss the deadline | Log > Cases > At risk | "deadline" (second group) |

All 12 pass. For T12, "deadline" ranks "Process templates" first in its Go to group, above the right analysis (P3).

## Anti-pattern verdict

**Minor issues.** No deceptive patterns, the same as rounds 1 and 2. There is no confirmshaming, fake urgency, prechecked consent or nagging. Locked demo controls say why, every time. The remaining honesty problems are small framings in automated output:

- A High drift task in the demo inbox still rests on 202 cases at the end of the log (E6, low to medium).
- Blueprint's top three sepsis items are the stay before discharge, framed as "Cut the wait", and they make up 83% of the 13,330 hours headline. Ask AI on the same question says "only part of it looks avoidable" (E5, medium).
- The findings list still says "Eliminating this variant would save ~226.9d per affected case" about a variant of 2 cases (P3, low).
- One log gets two health scores, 71 "Fair" on the project and Overview pages and 44 "At risk" on Process health (E2). That is not deceptive, but a consultant can be caught quoting either.

## Priority issues

### P0, critical

None.

### P1, major

None. Nothing I found blocks a core task or misleads in a way the page does not correct elsewhere.

### P2, minor

**E1. The map's controls sit below the fold, and the wheel over the map zooms instead of scrolling.**
Where: the Map tab, `/process/:id`, at common laptop sizes.
Evidence: at 1440x900 the canvas runs from y 318 to 948, and "Fit to screen", "Minimap" and "Export" sit at y 903 to 933. At 1280x720 they sit at 805 to 835 (`eval3-o-map-1280x720.png`). A wheel over the canvas zooms the map and leaves `scrollY` at 0. The page only scrolls from the header or the findings panel. In BPMN mode the wheel scrolls the page instead (y 0 to 77), so the two modes behave differently. At 1440x1320 the whole canvas fits, so this only shows on shorter screens.
Why it matters: "Fit to screen" is the way back after zooming too far, and it is hidden exactly when the user has zoomed. This comes from the one-scroller change, where the canvas height follows the viewport but starts 318px down.
Route: `/journey` (canvas height from the space left under the header, or controls pinned to the visible part), `/include` (one wheel behavior across modes).

**E2. One log has two health scores.**
Where: `/health/:id` against the project page and Overview, demo sepsis.
Evidence: Process health shows "44 / 100, At risk", built from conformance, SLA adherence ("not scored"), flow consistency 19% and rework-free 70%. The project page and Overview show "71, Fair" for the same log (`eval3-frame-_health_log.png`, `eval3-full-overview.png`).
Why it matters: both are called health and both are on a 0 to 100 scale. A user who opens Process health from "About this log" sees a score 27 points lower, with a different word.
Route: `/blueprint` (one score definition), `/articulate` (name the second one differently if both stay).

**E3. "Open Connectors" in Settings links back to itself.**
Where: Settings > Connectors, full install.
Evidence: the button is `<a href="/connectors">`, and `/connectors` now redirects to `/settings?tab=connectors`. Clicking it reloads the same tab (`eval3-a-04-open-connectors.png`). The same card also says "Each project sets up its own on its Data tab", but that tab is now called "Data sources".
Route: `/organize` (drop the button or point it at a real list), `/articulate`.

**E4. Two ways to mark an expected repeat, and only one counts.**
Where: the Rework page detail panel against Step roles.
Evidence: Rework says "Is this repeat expected? Expected repeats stay visible but turn grey here. The mark is saved in this browser; rework scores and alerts don't read it yet." Step roles saves the role "for everyone who uses this log". Setting Admission NC to "Move between units" there dropped the rework rate from 30.5% to 0.9%, and the map findings changed too. The Rework page links to Step roles, but its own "Expected" toggle still sits beside it and does much less.
Why it matters: an analyst who marks repeats on the Rework page sees no change in any number and may conclude marking does nothing.
Route: `/organize` (one place to set it, with the Rework toggle writing the step role), `/articulate`.

**E5. Blueprint's top sepsis items are the hospital stay, framed as a wait to cut.**
Where: Blueprint on demo sepsis.
Evidence: items 1 to 3 are "Cut the wait between CRP and Release A" (4,793 h), "Leucocytes and Release A" (3,355 h) and "Admission NC and Release A" (2,888 h). That is 11,036 of the 13,330 hours headline (`eval3-demo-blueprint.png`). The Ask AI answer on the same wait says it "is mostly time after clinical work is done, so only part of it looks avoidable".
Why it matters: this is the round 1 and round 2 domain problem at a smaller scale. The PDF a consultant hands over leads with it.
Route: `/articulate` (say "time until discharge" and that part of it is treatment), `/strategize` (whether waits into a final step should count in full).

**E6. A drift alarm on the last 202 cases is still open and High.**
Where: demo inbox, "Conformance drift detected on bpic2019_p2p.csv.gz".
Evidence: "It compares 56,599 cases that started in one period with 202 that started in the next." Its history shows it reopened on 20 Dec at 03:00 (`eval3-demo-inbox-drift-bpic.png`). A second drift task on the TPC-H log is open too.
Why it matters: the first task list a demo visitor opens has a High alarm that rests on the tail of the log.
Route: `/fortify` (a minimum size for the later window, or skip the last partial period).

### P3, cosmetic

- **N14 (open).** Picking a file still needs a separate "Upload file" click. Route `/journey`.
- **Back loses the catalogue position.** Scroll All analyses to y 1,400, open "Cases at risk", press Back, and the page is at y 0. The catalogue is 2,506px tall at 1440x900. Route `/journey`.
- **The project page shows the same tools twice.** The tab row and the "Project tools" card list the same eight tools (`eval3-p-01-project.png`). Route `/organize`.
- **`/ocpm` has no crumb and no sidebar highlight.** It is the one page left with no "where am I" cue (P2-10). Route `/organize`.
- **OCEL results from a standard log.** Ctrl K "opera" on sepsis opens the OCEL list instead of the analysis, and "slow steps" lists the OCEL-only "Waits between objects" on a non-OCEL log (`eval3-o-opera-from-sepsis.png`). Route `/organize`.
- **A typed `/process/:ocelId` URL fails loudly.** The page says "Process discovery failed ... Use the OCEL views (/ocpm)", shows "Retry" in three stat slots, keeps the tab title "Map", and logs 8 failed requests (400). No UI link leads there, so only an old link or a typed URL hits it. Route `/fortify` (redirect to `/ocpm/:id`).
- **Bottlenecks ranking.** The table sorts by average wait, so Release C, Release D, Release E and Release B ("Few waits measured", 6 to 56 runs) sit above the Critical Release A. The footnote calls them "Few runs", the flag says "Few waits measured". Route `/articulate`.
- **Overview SLA chips reach into project pages.** Choosing 14d on Overview changes every log's breach rate and turns "Change target" on project pages into "Set the Overview to 'Per log' to use this log's own target" (`eval3-s-03-project-under-14d.png`). The copy explains it, but one page's chip locking another page's control is surprising. Route `/journey`.
- **Step roles details.** The "Why" column says "No rule applies, so it is a normal step" next to a role a person set to "Move between units" (`eval3-r-01-step-roles-set.png`). The toast reads '"Admission NC" is now move between units'. In the demo the role selects are `disabled`, so keyboard users cannot reach them, unlike the `aria-disabled` pattern used for other locked controls. Route `/articulate`, `/include`.
- **Ask AI suggests a question it cannot answer.** After the sepsis answer it offers "Which resources handle the most Release A events?", and the log has no resource column. Route `/fortify`.
- **A savings claim on 2 cases.** "Rare variant 32.2x slower than the median ... Eliminating this variant would save ~226.9d per affected case." Route `/articulate`.
- **Theme ignores the system setting.** The app starts light even when the OS asks for dark. Dark mode itself holds on all 10 screens I checked (`eval3-fdark-*.png`). Route `/include`.
- **E-copy, small slips.** Em dashes in lock reasons ("Needs a resource column — none is mapped for this log"), the SAP demo description ("BPI Challenge 2019 — a Dutch ...") and System health ("openrouter — configured via env var"). Raw keys on Usage ("Llm tokens llm_tokens", "Connector sync connector_sync"). "which repeat in about 0 to 1% of cases" after a role change. The SLA log picker is titled "Choose the log analyses open in". Closed drift tasks on the full install keep "max JSD 0.513" and "2011-01-06T08:02:00+00:00". The tab title "At risk" against the catalogue name "Cases at risk". Route `/articulate`.

Counts: 0 P0, 0 P1, 6 P2, 13 P3.

## Checks on the latest changes that passed

- **Log frame and back paths.** Every log page shows the project in the crumb, and the crumb goes back to the project. "All analyses" is the active tab on the 13 moved pages and on Step roles. Pills light correctly ("Performance" and "Waiting times" on `?view=timing`, "Cases" and "At risk" on `/cases-at-risk`). The in-place Calendar analysis keeps a visible "All analyses" path, and Back returns to the catalogue.
- **One scroller.** At 1440x900, 1440x1320 and 390x844 I found no inner scroller on any of the 13 log pages or the 25 other screens, apart from the Waiting times case list. That list has a fixed 520px height, which the design rules allow for bounded widgets. I found no sideways overflow at 390px.
- **Sticky log tabs.** Once the header scrolls away the bar sticks at the top (56px down on phones, under the top bar) and shows the log name. The Track as initiative dialog, Save view and Ctrl K all draw above it at both widths, and their buttons stay inside the viewport (Create initiative at y 818 of 900, and 829 of 844 on a phone).
- **Keyboard.** "Add a log", "About this log", the project menus and the account menu open with Enter or Space, move focus to the first item, follow the arrow keys and return focus on Escape. The project switcher opens with Enter and its links follow with Tab. Ctrl K works from the keyboard alone, from arrow keys to Enter.
- **Settings.** Admin tabs work, unknown `?tab=` values fall back to Profile, and the Viewer sees only Profile, Security and Connectors.
- **Redirects.** All eight old URLs land on their new homes, and the demo Viewer is sent from `/admin/*` to Projects.
- **Console.** No console errors or page errors on the 63 demo routes or on any full-install page I opened, except the URL-only `/process/:ocelId` case above.
- **Step roles end to end.** A role change on the full install shows a toast, updates Rework, Bottlenecks and the map findings on the next load, and "Use the rule" puts it back.
- **Shared SLA target.** Saving 5 days showed "Target: 5 days (set by Stability Admin)" after a reload, and the Overview row showed "Target 5d (yours)".

## Heuristic scores

Scale: 0 none, 1 cosmetic, 2 minor, 3 major, 4 catastrophic.

| # | Heuristic | R1 | R2 | R3 | Evidence for round 3 |
|---|---|---|---|---|---|
| H1 | Visibility of system status | 1 | 1 | 0 | The map draws laid out on the first frame. The build banner, role toasts and "set by" labels say what happened and who did it. The sticky bar keeps the log name in view. |
| H2 | Match with the real world | 2 | 2 | 1 | Return visits, routine lab tests and moves between units are named as such, and a person can correct them. Left are the stay before discharge framed as a wait (E5), raw usage keys and the old text on closed drift tasks. |
| H3 | User control and freedom | 2 | 1 | 1 | Step roles revert with one click, filters clear when you leave Cases, and every dialog closes with Escape. Back loses the catalogue scroll position, and the wheel over the map cannot scroll the page (E1). |
| H4 | Consistency and standards | 2 | 2 | 2 | Names, titles and project tool lists now agree. New contradictions keep it at 2: two health scores (E2), two ways to mark a repeat (E4), "Few runs" against "Few waits measured", and "Data tab" against "Data sources". |
| H5 | Error prevention | 3 | 1 | 1 | Return ER can no longer be tracked by default, and pickers separate same-name logs. A step role select changes numbers for everyone at once without a confirm, though it is labeled and reversible. |
| H6 | Recognition rather than recall | 1 | 1 | 0 | Ctrl K shows recent logs and pages when empty, finds catalogue names, synonyms and typos, and lists actions with lock reasons. |
| H7 | Flexibility and efficiency | 1 | 1 | 0 | Word matching, "Did you mean", creation commands and "Change SLA target" with a log picker that opens the editor focused. Menus work from the keyboard. |
| H8 | Aesthetic and minimalist design | 1 | 1 | 1 | Clean at all three sizes and in dark mode. Held at 1 by the canvas controls below the fold (E1), the doubled tool list on the project page and low-data rows leading the bottleneck table. |
| H9 | Recognize, diagnose, recover from errors | 3 | 1 | 1 | An unknown source now gets a plain message and a way back. Left are the self-linking "Open Connectors" button (E3) and the failure page on a typed OCEL URL. |
| H10 | Help and documentation | 2 | 1 | 0 | The welcome hands over to the tour at once, and the tour spotlights what it describes. Step roles explains each role and why the rule picked it. |

Total 7 of 40 (round 2, 12. Round 1, 19).

## Cognitive walkthrough results

Same four questions per step as rounds 1 and 2. Q1 will they try, Q2 will they see the control, Q3 will they connect it to the goal, Q4 will they see progress. Pass is four yes, hesitation is one no, failure is two or more.

### 1. Demo visitor, first visit

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Land on the demo | Yes | Yes | Yes | Yes | Pass | Welcome card first, no tour on top (`eval3-w1-01-landing.png`). |
| Close the welcome | Yes | Yes | Yes | Yes | Pass | The tour starts at once, step 1 spotlights Projects (fixed N13). |
| Open the sepsis map | Yes | Yes | Yes | Yes | Pass | Laid out by 1.5 seconds, toolbar spotlighted (fixed N6). |
| Find the biggest problem | Yes | Yes | Yes | Yes | Pass | "Release A is your biggest bottleneck", with return visits and routine labs as Notes. |
| Try Ask AI | Yes | Yes | Yes | Yes | Pass | Cards match the map (fixed N2). |

Estimated success 95% (round 2, 88%). The remaining risk is a visitor on a 900px-tall screen who zooms in and cannot find "Fit to screen" (E1).

### 2. Analyst on the full install, CSV to map

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Start | Yes | Yes | Yes | Yes | Pass | "Add a log" on Projects offers "A new project…", which opens the dialog and then the upload page. |
| Pick the file | Yes | Yes | Yes | No | Hesitation | A separate "Upload file" click is still needed (N14). |
| Map columns | Yes | Yes | Yes | Yes | Pass | Same good guesses with confidence labels and a live preview. |
| Build | Yes | Yes | Yes | Yes | Pass | Under a second to the map. |
| Reach the map | Yes | Yes | Yes | Yes | Pass | Full map under the build banner (fixed N1). |

Estimated success 92% (round 2, 88%).

### 3. Why is the process slow, then track it

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Performance | Yes | Yes | Yes | Yes | Pass | Badge "2". |
| Pick a bottleneck | Yes | Yes | Yes | Yes | Pass | Release A, Critical, is selected by default. Four low-data rows sit above it (P3). |
| See evidence | Yes | Yes | Yes | Yes | Pass | Hand-offs, what-if "295 case-days saved", score and rank. |
| Get to the cases | Yes | Yes | Yes | Yes | Pass | "Show these cases" filters Cases, and the filter clears on the way back (fixed N10). |
| Track as initiative | Yes | Yes | Yes | Yes | Pass | The dialog fits at 1440 and 390, above the sticky bar. I opened it and cancelled. |

Estimated success 93% (round 2, 85%).

### 4. Conformance against a reference model

Not re-run with an upload this round. The page and its three choices are unchanged, and deviation labels are fixed in code. Estimate carried at 90%.

### 5. Connect a system

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find connect | Yes | Yes | Yes | Yes | Pass | Project "Add a log" > "Connect a system", or Ctrl K "jira". |
| Choose a source | Yes | Yes | Yes | Yes | Pass | Grouped by "Fastest: ready-made templates", "Process history" and "Business systems". |
| Open by a wrong slug | Yes | Yes | Yes | Yes | Pass | Alias redirects, unknown names explain themselves (fixed N8). |
| Test and save | | | | | Blocked by design | No reachable database. Round 2's error messages are unchanged. |

Estimated success 92% (round 2, 88%). The Settings "Open Connectors" loop (E3) is a side path, not this flow.

### 6. Dashboard, build and share

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| New dashboard | Yes | Yes | Yes | Yes | Pass | Five templates by process type. |
| Pick scope and log | Yes | Yes | Yes | Yes | Pass | Log picker scoped to the project (fixed N9). |
| Share | | | | | Not re-run | Unchanged since round 2. |

Estimated success 93% (round 2, 92%).

### 7. Blueprint to a client-ready export

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find Blueprint | Yes | Yes | Yes | Yes | Pass | Catalogue "What is it worth?", the demo welcome, Ctrl K. |
| Read the list | Yes | Yes | Yes | Yes | Pass | Return visits and routine lab tests are pulled out with a note and a toggle each. |
| Trust the content | Yes | Yes | No | Yes | Hesitation | The top three items are the stay before discharge, 83% of the headline (E5). |

Estimated success 93% (round 2, 90%).

### 8. Ask AI

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Open Ask AI | Yes | Yes | Yes | Yes | Pass | "Ask about this log" on every log page. |
| Ask | Yes | Yes | Yes | Yes | Pass | "Why do patients wait so long before Release A, and is any of that wait avoidable?" took 16 seconds and returned two charts, six source links and three follow-ups, with no em dashes. It separated return visits from queue time on its own. |
| Follow up | Yes | Yes | No | Yes | Hesitation | One follow-up needs a resource column the log does not have (P3). |

Estimated success 94% (round 2, 92%).

### 9. Admin

| Step | Q1 | Q2 | Q3 | Q4 | Rating | Note |
|---|---|---|---|---|---|---|
| Find users | Yes | Yes | Yes | Yes | Pass | Settings > Users, or Ctrl K "invite" or "users". |
| Open sign-up | Yes | Yes | Yes | n/a | Pass | On the Users tab. Not toggled. |
| Check connectors | Yes | Yes | No | No | Hesitation | "Open Connectors" reloads the same tab (E3). |
| Audit and usage | Yes | Yes | Yes | Yes | Pass | Both are Settings tabs with CSV export. Usage shows raw keys next to labels. |

Estimated success 93% (round 2, 95%). This is the one walkthrough that went down, because of E3.

### Task success, three rounds (estimates, not measured)

| Task | R1 | R2 | R3 | Main friction now |
|---|---|---|---|---|
| 1 Demo first visit | 75% | 88% | 95% | Map controls below the fold on short screens |
| 2 CSV to map | 85% | 88% | 92% | Extra upload click |
| 3 Bottleneck to initiative | 45% | 85% | 93% | Low-data rows above the Critical one |
| 4 Reference model conformance | 20% | 90% | 90% | Not re-run |
| 5 Connect a system | 80% | 88% | 92% | None in the main flow |
| 6 Dashboard and share | 90% | 92% | 93% | None found |
| 7 Blueprint export | 85% | 90% | 93% | Stay before discharge framed as a wait |
| 8 Ask AI | 85% | 92% | 94% | A follow-up the log cannot answer |
| 9 Admin | 85% | 95% | 93% | "Open Connectors" self-link |
| Mean | 72% | 90% | 92.8% | |

## Positive findings

Everything rounds 1 and 2 listed still holds. These are new or clearly better.

- **The log frame is now the rule.** Thirteen pages that used to strand the user now carry the crumb, the log header and the tabs, and each keeps its own clear section heading. The sticky bar picks up the log name once the header is gone. That is a small touch that answers "where am I" on long pages.
- **Ctrl K became a real index.** It covers word matching, typo recovery, synonyms ("four eyes", "same person", "who approves", "delete log"), recent logs, actions with lock reasons and a log picker for log-scoped actions. Every tree-test task has a query that works.
- **Step roles.** Each activity's role comes with its source and the rule's reason in plain words ("In 96% of cases, 2 times per case at the median, and 81% of the repeats have other steps in between"). A change flows into Rework, Bottlenecks and findings and can be undone with one click. This is the right fix for the domain problem that ran through rounds 1 and 2. It lets the analyst correct the model instead of the app guessing harder.
- **Honest sections on Bottlenecks and Blueprint.** "Time until cases come back, not a queue" and "Scheduled or routine steps" each list what was taken out, why, and a toggle to put it back.
- **Browser titles.** "Waiting times · sepsis.csv · FlowMiner" makes tabs and history usable.
- **Settings and the account menu.** The account menu holds three account things. Settings holds every server setting as a tab, with old URLs redirected.
- **Keyboard menus.** Every new menu I tried moves focus in, follows arrows and returns focus on Escape.
- **No console noise.** Zero console errors on every page reached through the UI, on both installs.

## Recommended actions

Grouped by the Intent skill that owns the fix, highest priority first in each group.

**`/journey`**, for E1, N14, the catalogue scroll and the Overview SLA coupling.
1. Size the map canvas to the space left under the header so its bottom controls are visible on load. Otherwise pin "Fit to screen" to the visible top of the canvas. Make the wheel behave the same in Map, City and BPMN (E1).
2. Start the upload when a file is picked (N14).
3. Restore the catalogue scroll position on Back.
4. Keep the Overview SLA chip on Overview, or say on the chip that it overrides every log's own target.

**`/organize`**, for E3, E4 and the P3 structure items.
1. Remove "Open Connectors" or point it somewhere new, and say "Data sources tab" (E3).
2. Make the Rework "Expected" toggle write the step role, or replace it with a link to Step roles (E4).
3. Give `/ocpm` a crumb and a highlight. Send OCEL results from a standard log to the analysis with a log picker. Redirect `/process/:ocelId` to `/ocpm/:id`.
4. Drop the "Project tools" card on the project page, or keep it only for tools not in the tab row.

**`/blueprint`**, for E2.
1. Pick one health score per log. If Process health stays as a separate measure, give it a different name and scale words.

**`/articulate`**, for E5 and the copy items.
1. Label waits into a final step such as discharge as "time until discharge", and say part of it may be treatment (E5).
2. Align "Few runs" and "Few waits measured". Fix the step roles toast and "Why" column, "about 0 to 1%", the SLA picker title, "Llm tokens llm_tokens" and the em dashes in lock reasons, the SAP description and System health.
3. Rewrite or purge the old text on closed drift tasks.

**`/fortify`**, for E6 and the Ask AI suggestion.
1. Require a minimum number of cases in the later drift window, and skip the last partial period (E6).
2. Do not offer follow-up questions that need a column the log lacks.

**`/include`**
1. Use the `aria-disabled` and `aria-describedby` lock pattern for the step role selects in the demo.
2. Follow the OS color scheme on first visit.

**`/measure`**
1. The no-results counter now exists. Read it after a week of demo traffic and add the top zero-result queries as keywords. That replaces my guessed queries with real ones.

## What I did not evaluate

- Screen reader output. I checked focus order, menu focus and `aria-current`, but I did not run a screen reader.
- A reference model upload, dashboard sharing and alert delivery. These were unchanged since round 2.
- A connector sync end to end. There was no reachable database.
- Touch gestures on the 390px map. I could not drive touch drag in headless Chromium, so whether a drag on the canvas pans the map or scrolls the page on a phone is untested.
- Whether the drift rule still fires falsely on new runs. I could only read existing tasks.
- Real users. Task success figures are walkthrough estimates, and the tree test is a path check, not a study.

I asked Ask AI one question, on the full install's sepsis log.
