# Backlog after fix waves 1 and 2 (Track 7)

Branch `feat/dashboard-overhaul`, 2026-12-16. This file lists what the audit tracks found
that is still open, and how wave 3 splits it. Finding details stay in the track documents in
this folder; this file only tracks status.

Decision on releases (2026-12-16): no interim patch release. All waves ship together.

## Where things stand

| Source | Found | Fixed in waves 1 and 2 | Still open |
|---|---|---|---|
| `security.md` (X-) | 49 | every critical, 13 of 14 high, plus X-012, X-016 (partly), X-022, X-034, X-035 | X-010 (high, OIDC only), 11 medium, 16 low |
| `stability.md` (S-) | 30 | 23, plus S-011 and S-027 partly | S-003, S-007, S-020, S-022, S-024, and the S-011 and S-027 leftovers |
| `analytics-scorecard.md` (A-) | 117 | every finding with a proof test | the follow-ups listed under wave 3D |
| `mcp-quality.md` (M-) | 22 | 17 | M-017, M-018, M-020, M-021, M-022, and API key scopes (X-013) |
| `ux-findings.md` (U-) | 65 | both blockers, 16 of 23 majors (U-023 and U-024 partly) | 7 majors and most minors, listed under wave 3C |
| `../../research/2026-12-15-feature-gaps.md` (R-) | 21 improvements | R-003 | the rest; see "Improvements" below |

Every fixed finding that had a strict-xfail proof test now runs that test as a regression
test. The proof tests still marked xfail on the branch are S-020, X-007, X-010, X-011, X-013,
X-014, X-015, X-017, X-021, X-023, X-024, X-025, X-026, X-027, X-032, X-037, X-041, X-042,
X-043, X-044, X-046 and X-048.

## Wave 3

Five groups, split so no two edit the same files.

### 3A. Accounts, teams and access

- Security: X-007 (a project inside another team), X-010 (OIDC links accounts by email and
  skips `state`), X-011 (sessions survive a password change; reset tokens replay), X-013 (API
  keys have no scopes or expiry, and a key can mint keys), X-014 (account pre-hijacking), X-015
  (self-registration can't be turned off), X-043 (the MCP server keeps the user it loaded at
  startup), X-046 (re-sharing revives an old link), X-048 (placeholder password hashes give a
  500), X-049 (forgot-password timing), per-account login lockout (X-016 leftover).
- UX and features: U-007 (no way to invite users or manage teams in the UI), U-061 (no
  password reset on the login page; "Welcome back" on a new install), R-004 (MFA, password
  reset and team screens for backends that already exist), and moving a project into a team
  (`PUT /projects/{id}` accepts `team_id` and ignores it with a 200).

### 3B. Data handling and platform

- App security: X-006 (template install follows redirects with no URL guard), X-017 (version
  history checks only dashboards), X-021 (CSV and Excel exports keep formulas), X-023
  (expression evaluator has no limits), X-024 (a 4 KB SQLite OCEL hangs the parser), X-025
  (download and XES export ignore privacy settings), X-026 (two uploads skip the size check),
  X-027 (upload-raw keeps the client's filename), X-032 (DNS rebinding after the URL guard),
  X-041 (`/health/ready` returns error text), X-042 (data and instructions share the AI prompt),
  X-044 (Shopify webhook), X-045 (alert emails to any address), X-047 (dormant SAML: fix or
  remove), and changing a project's privacy settings not clearing cached results.
- Platform: S-003 and X-038 (old base images, no digest pins), X-037 (compose hardening),
  X-039 (npm audit), X-040 (python-jose to PyJWT), S-007 (`alembic downgrade` below
  a2b3c4d5e6f7), S-020 (one queue for uploads and every scheduled job), S-022 (a full disk
  leaves partial uploads), S-024 (an OOM kill leaves no trace), S-011 leftover (Redis-backed
  state so `WEB_CONCURRENCY` can default above 1; check what A-414 already moved), the CI smoke
  test using plain `docker compose up -d`, and local builds without `FLOWMINER_VERSION`
  overwriting the `v0.1.1` image tag.

### 3C. UX

- Navigation, layout and accessibility: U-010 (navigation drawer below 1024 px), U-028
  (process map height at 1024 px), U-029, U-030, U-050 (100vh canvases), U-062 (palette and
  sidebar reach), U-012 (modals open scrolled), U-021, U-022, U-063 to U-069.
- States and copy: U-008 (scheduling email without SMTP says "Active"), U-025 (error states
  and HTTP jargon), U-039 (large-log pages wait behind a bare spinner), U-011, U-013, U-031,
  U-038, U-040 (Task Mining errors and 404s), U-041, U-052 to U-056, U-059, U-070 to U-072,
  and the S-027 leftover (one crashing dashboard widget takes down the board).
- Browser checks wave 2 didn't do: filter chips, "Focus this variant", date-mode chips and
  scope notices (2B-1), the private-host connector refusal and the template dialog refresh
  (2D).

### 3D. Analytics follow-ups and MCP

- A-108 leftover: a reference-model picker on the Conformance page, together with R-009
  (BPMN and PNML import as a reference model).
- Token-replay precision on the Python path: pm4py splits activity names on commas, and its
  silent-transition closure misses transitions (A-015; the Rust side is right).
- pm4py's Alpha and heuristics miners add `start_timestamp` to the shared cached frame. 2B-4
  fixed discovery with a copy; check every other module that hands the cached frame to pm4py.
- A-007 leftover: conformance, data quality, model health, prediction and simulation still
  ignore filters (their pages say so).
- U-023 leftover: the simulation cost table (`ActivityCostTable.tsx`) still prices waiting as
  work. U-015: compare two logs at the process level.
- The OCEL improvement report runs in a thread but has no background job.
- MCP: M-017 (variant counts differ between a widget and the endpoint), M-018 (seeded
  dashboards point at the wrong logs), M-020 (start-up time), M-021 (unknown arguments
  ignored), M-022 (memory under `docker exec`).
- R-002 (data-quality report in the first-run path; 2B-2 added the Mission Control banner,
  check what's left), R-005 (cheap June items), R-006 (analyses with a backend and no page).

### 3E. Docs

- `docs/why-flowminer.md` still tells readers to install `ocpa` (the app stopped, A-412).
- `<you>` placeholders in the docs (Track 3).
- Release notes for the combined release, including every behaviour change the fix agents
  reported (new env vars, `make upgrade`, changed response fields, numbers that move).

## Improvements (after wave 3)

From `../../research/2026-12-15-feature-gaps.md`. These are features, sized M to XL:
R-007 (goal-first chooser), R-008 (more chat and MCP tools, remote MCP), R-010 (waiting-time
cause attribution), R-011 (live ops page), R-012 (OCEL completeness), R-013 (OPerA without
`ocpa`), R-014 (simulation upgrades), R-015 (prescriptive step), R-016 (agent-trace
ingestion), R-017 (event abstraction), R-018 (LLM regression suites), R-019 (business-calendar
time), R-020 (stochastic conformance and drift upgrades), R-021 (differentially private
release). The research document's D-01 to D-17 are the things not to build.

## Needs a decision from the owner

- R-001: pm4py 2.7.22.4 is AGPL-3.0. `docs/why-flowminer.md` says FlowMiner has "no AGPL
  trap". Either the claim changes or the dependency does; this is a legal call.
- The live demo ran the code before wave 1. It should stay offline, or block `/api/v1/etl`
  and `/api/v1/connectors`, until the combined release is deployed, and its secrets should be
  rotated then.

## Update after wave 3 (2026-12-16)

Waves 3A to 3E are merged and verified the client way: a fresh install from a
clone (78 of 78 checks through nginx), an upgrade from the real v0.1.1 images
with data through `make upgrade` (17 upgrade checks and 78 client checks), MCP
over stdio on both, and a browser pass as admin and viewer (48 page loads, no
errors). The upgrade test caught one regression from the hardening (Redis
couldn't read its existing volume), fixed in `3cf4c83`.

Every strict-xfail proof test is now a regression test except S-020's
leftovers, which 3B-2 closed. Still open from this file:

- X-025 remainder: the ETL preview and SQL sandbox staging tables ignore
  privacy settings.
- Scheduled-report emails still go to any address (alert emails are
  restricted).
- The Shopify `webhook_buffer` is never read by a sync.
- vite 5 and esbuild dev-server advisories (vite 8 not adopted).
- The Helm chart lacks frontend, secrets, postgres and redis templates its
  README promises, and doesn't pass the new account settings.
- Large logs still open on the 3D Process City tab; prediction, model health
  and simulation ignore filters by design (their pages say why).
- Support prices in the docs, and R-001 (pm4py licence): owner decisions.
- The improvements list above (R-007 onwards).
