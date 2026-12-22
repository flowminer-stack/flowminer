# Demo mode

`DEMO_MODE=1` turns an install into the public demo. `POST /api/v1/auth/demo`
signs a visitor in as the shared demo user, a viewer. The demo write guard
(`backend/app/middleware/demo_guard.py`) refuses every write from that user
with a 403:

```json
{"detail": "Demo sessions are read-only. Self-host FlowMiner to ...", "demo_mode": true}
```

The frontend reads the lock from `useWriteLock()` and shows write actions
disabled with that reason, so a visitor never gets a failed click.

## POST routes that work in the demo

These only compute and store nothing beyond the result cache. Keep their
buttons enabled for demo visitors.

| Route | Page |
| --- | --- |
| `/mining/discover`, `/mining/compare`, `/mining/compare-logs` | Process map, compare, compare two logs |
| `/mining/simulate`, `/mining/simulate/monte-carlo`, `/mining/simulate/des/{id}` | Simulation |
| `/mining/cluster/{id}`, `/mining/cluster-dbscan/{id}` | Clustering |
| `/mining/four-eyes/{id}`, `/mining/ltl-check/{id}` | Compliance checks |
| `/compliance/timed-declare/{id}` | Timed Declare |
| `/scorecards/cost-of-quality/{id}`, `/scorecards/dp-benchmark` | Scorecards, private benchmark |
| `/analytics/benchmark`, `/analytics/sustainability`, `/analytics/text-to-widget` | Benchmark, sustainability, widget builder |
| `/competitive/bpmn-q`, `/competitive/cohort-significance`, `/competitive/filter-expression`, `/competitive/hierarchy`, `/competitive/whatif-bottleneck` | Analyses |
| `/ai/chat`, `/ai/explain`, `/ai/explain-variant`, `/ai/agent/run`, `/ai/text-to-bpmn`, `/ai/extract-log` | Copilot |
| `/ocel/{id}/state-aware`, `/ocel/{id}/improvement-report/job`, `.../explain`, `.../narrate` | OCPM |
| `/task-mining/cross-link` | Task mining |
| `/dashboard-data/widget`, `/dashboard-data/shared/{token}/widgets/{id}` | Dashboards |
| `/auth/demo`, `/auth/login`, `/auth/login/json`, `/auth/logout` | Sign in and out |

All paths start with `/api/v1`. The list is `DEMO_ALLOWED_WRITES`. Every
route in `write_guard.READ_ONLY_COMPUTE` must be in it or in
`DEMO_EXCLUDED_COMPUTE` with a reason; `tests/test_demo_guard.py` checks.

Blocked on purpose although viewers may call it: `/analytics/sql-sandbox`,
which runs arbitrary SQL on the event loop with no time limit (X-022).

Everything else is a 403 in the demo. Buttons that look like analyses but
write, and so need the lock: action rule "Run" (`/action-rules/{id}/evaluate`,
even with `dry_run`), KPI "Compute", initiative "Measure", alert "Test",
report "Send now", task Start, Resolve and Snooze (`PATCH /tasks/{id}`),
governance promote, save view and log version, create task, track as
initiative, uploads, connectors.

## Seeded content

On every boot, and every hour from Celery beat, `demo_seeder.seed_demo_data`
adds whatever is missing and never changes or deletes existing rows, with
one exception: a demo project listed in `demo_seeder.RETIRED_PROJECTS` (the
old Sepsis project) is removed with everything attached to it. It
loads the five example logs, then `demo_showcase.seed_showcase` adds:

- Automations: 6 rules, one paused. Four ran once against their log at
  seed time, so their run history, Inbox tasks and case tags are real.
- Alerts: 5, values computed with the alert evaluator. Four are over their
  threshold.
- Inbox: 9 hand-written tasks about real findings plus 4 made by rules,
  across open, in progress, snoozed and resolved.
- KPIs: 7 with targets, thresholds and an 8-point trend in `filters.history`.
- Initiatives: 4 with a trend in `scope.history`.
- Dashboards: 2, governance entries: 4 with history, capabilities: 10,
  log versions: 2, scheduled report: 1, paused so it never emails.
- Templates: 2 saved templates from the farm payments and P2P logs.
- OCPM: the container OCEL flattened once per object type (7 hidden logs).
  The flatten POST stays blocked; `GET /ocel/{id}/flattened` lists these so
  the page opens them read-only.

In DEMO_MODE the periodic rule and alert jobs skip the demo's projects.
`SEED_SAMPLE_DATA_ON_FIRST_BOOT` installs get the logs without this content.
