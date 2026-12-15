# Security audit (Track 6), 2026-12-15

Branch `feat/dashboard-overhaul` at `1a3bf09`. The MCP server was audited as it is
in that commit (`backend/app/mcp/server.py`, last changed in `2070e88`); Track 4 may
change it in parallel.

The short version: any account can read the backend's environment, including
`SECRET_KEY`, through the CSV connector (X-018). With that key anyone can sign an
admin JWT. `/auth/register` is open on every install (X-015), so "any account"
means anyone who can reach the login page. Three critical findings, 14 high.
Fix the critical and high ones before the next release.

| Severity | Count | Ids |
|---|---|---|
| Critical | 3 | X-018, X-019, X-028 |
| High | 14 | X-001, X-002, X-003, X-004, X-005, X-008, X-009, X-010, X-020, X-029, X-030, X-031, X-033, X-036 |
| Medium | 15 | X-007, X-011, X-013, X-014, X-015, X-016, X-021, X-022, X-023, X-024, X-025, X-032, X-034, X-035, X-038 |
| Low | 17 | X-006, X-012, X-017, X-026, X-027, X-037, X-039, X-040, X-041, X-042, X-043, X-044, X-045, X-046, X-047, X-048, X-049 |

### Fix status (updated after fix wave 1)

Wave 1 fixed every critical finding and 13 of the 14 high ones on
`feat/dashboard-overhaul`. Each fix removed the strict `xfail` marker from its proof
test, so the proof now passes as a regression test.

| Id | Status | Commit |
|---|---|---|
| X-018 | Fixed. CSV and XES paths must resolve inside the project's upload folder, checked at save, test, schema and every sync | `35ab063` |
| X-019, X-031 | Fixed. Joins take `right_event_log_id` with an access check; no user string reaches pandas | `1e3c399` |
| X-028, X-029, X-030 | Fixed. Every connector request passes the URL guard at save and on each call; private networks need `FLOWMINER_CONNECTOR_ALLOWED_NETWORKS`; write-back returns status only | `35ab063`, `f78f9f6` (Helm) |
| X-001 | Fixed | `07dec0f` |
| X-002 | Fixed for every create route and `/etl`. Scheduled Celery evaluators don't re-check access yet | `ce0cafb`, `1e3c399` |
| X-003 | Fixed. Migration `b9c0d1e2f3a4` adds and backfills `project_id` | `1ba2097` |
| X-004 | Fixed. One write guard (`app/api/write_guard.py`) on every router; unlisted routes fail closed | `ff5d83a` |
| X-005 | Fixed. Secrets encrypted and masked; the audit log redacts them too | `61b1ab0`, `da7e5ff` |
| X-008 | Fixed. One MFA gate for both logins; single-use codes; disable and re-enrol need a code or the password | `40d89c4` |
| X-009 | Fixed | `d032228` |
| X-020 | Fixed. HTML and PDF reports escape log data | `4c0bb60` |
| X-033 | Fixed. The demo guard is an allowlist | `0604614` |
| X-035 (medium) | Fixed. CSP and frame protection | `624897f` |
| X-036 | Fixed. Tooltip formatters escape data; `npm run check:chart-html` runs in CI | `bad8945`, `64f14b6` |
| X-010 | Open. Not in wave 1; matters only when OIDC SSO is configured | |
| X-032 | Open. DNS rebinding between the guard's lookup and the request | |
| Other medium and low | Open | |

## How to run the proofs

Every confirmed finding has a test under `backend/tests/audit/`, marked
`xfail(strict=True, reason="X-NNN: ...")`. The suite stays green. When a fix lands,
the test turns into an unexpected pass and pytest fails until the marker is
removed, so each PoC becomes the regression test.

```
cd backend
env -u REDIS_URL ENV=development SECRET_KEY=ci-test-secret-key-long-enough \
  DATABASE_URL="sqlite+aiosqlite:///:memory:" SYNC_DATABASE_URL="sqlite:///:memory:" \
  python -m pytest -q tests/audit/test_security_*.py        # 400+ pass, 150+ xfail, about 45 s
# add --runxfail -k x018 to watch one exploit work
```

| File | What it covers |
|---|---|
| `security_harness.py` | A seeded SQLite "world" (owner, teammate, viewer, outsider, admin), restored before every call, with a DB fingerprint and an outbound-network block |
| `security_sweep_config.py` | Per-route request overrides for the sweeps |
| `test_security_tenant_sweep.py` | Tenant isolation over all 317 operations, generated from `app.openapi()` |
| `test_security_roles.py` | Viewer vs analyst on all 132 non-GET operations |
| `test_security_isolation_pocs.py` | X-001 to X-004, X-007, X-017 end to end |
| `test_security_auth.py` | X-008 to X-016, X-048, plus JWT regression tests |
| `test_security_uploads.py` | X-018 to X-027, plus XXE and SQL sandbox regression tests |
| `test_security_ssrf.py` | X-028 to X-032 |
| `test_security_platform.py` | X-005, X-033 to X-037, X-041, X-044, X-046 |
| `test_security_ai_mcp.py` | X-042, X-043, plus AI-tool and MCP access regression tests |

Browser proof for X-036: `docs/audits/2026-12-15/scripts/security/x036_sankey_tooltip_xss.mjs`
and its screenshot `x036-sankey-tooltip-xss.png`. Coverage tables come from
`scripts/security/coverage.py`.

## Threat model

**Assets.**
- Event data: logs, case ids, resources and attributes, which are often personal or commercially sensitive.
- Derived results: KPIs, conformance results, dashboards, annotations.
- Credentials FlowMiner holds for other systems: connector configs (Jira, Salesforce, SAP, databases), the LLM API key, SMTP, webhook secrets.
- Server secrets: `SECRET_KEY` (signs every JWT, and is the fallback for the Fernet key), `FLOWMINER_ENCRYPTION_KEY`, `DATABASE_URL`, Redis password.
- Availability of the single uvicorn worker (`--workers 1` in `docker-compose.yml`).
- On cloud hosts, the instance metadata endpoint and anything else on the private network.

**Actors.**

| Actor | How they get in | What they should be able to do |
|---|---|---|
| Anonymous visitor | Internet | Log in, register (today), open share links, hit `/health*`. On DEMO_MODE stacks: get the shared demo JWT from `POST /auth/demo` |
| Self-registered analyst | `POST /auth/register` | Their own projects only |
| Viewer | Admin assigns the role | Read their team's projects |
| Analyst | Default role | Read and write their own and their team's projects |
| Teammate | Same `team_id` | Team projects. Not another member's personal dashboards or API keys |
| Admin | First user or bootstrap | Everything |
| API key holder | `fmk_...` bearer | Same as the key's owner. No scopes exist (X-013) |
| MCP client | `docker exec ... python -m app.mcp.server` with `FLOWMINER_MCP_USER_EMAIL` | The configured user's data |
| Uploaded file | CSV, XES, OCEL (JSON, XML, SQLite), xlsx, parquet | Parsed. Must not read files, expand entities, hang or exhaust memory |
| Connector's remote API | Whatever URL the connector config names | Its responses are data. The URL must not point inside the network |
| Data value read by the AI | Activity names, case attributes, OCEL objects | Can influence the answer text. Must not trigger tool calls that leak or write |
| Malicious web page | A page the user opens while signed in | Nothing. JWTs are in `localStorage`, so no CSRF, but any XSS takes the token |

**Trust boundaries.**
1. Browser to nginx (`frontend/nginx.conf`) to uvicorn. nginx proxies `/api`, `/health` and `/health/ready`. Uvicorn doesn't trust the proxy's `X-Forwarded-For`, so every request shows nginx's IP (X-016).
2. The API to Postgres, Redis and Celery. Workers re-read rows by id and trust what the API stored (X-002).
3. The API to the filesystem: `UPLOAD_DIR/<project_id>/`, `_builder_staging/`, and any path a connector or ETL step names (X-018, X-019).
4. The API to the outside world: connectors, webhooks, write-back, ETL joins, the LLM provider, SMTP, template install.
5. Data to the LLM prompt to the tool runner to the answer rendered in the SPA.
6. The SPA rendering stored strings: ECharts tooltips, the HTML report, Markdown.

**Entry points.** 317 API operations (`docs/audits/2026-12-15/inventory.md`), the WebSocket
stream, the Shopify webhook receiver, the public share endpoints, the MCP server,
Celery beat jobs that act on stored ids, and the upload parsers.

## Findings

Each finding lists the operations, what happens and what should happen, the proof,
the fix and a size (S under a day, M a few days, L a week or more).

### X-018 (critical). The CSV connector reads any file the backend can open

- **Where:** `POST /api/v1/connectors` with `connector_type=csv_watch`, then `GET /connectors/{id}/schema` or `POST /connectors/{id}/sync` followed by `GET /event-logs/{id}/download`. Code: `backend/app/services/connectors/csv_connector.py:75` (`fetch_data`) and `:111` (`get_schema`).
- **What happens:** `config.file_path` is used as given. With `file_path=/proc/self/environ` and `delimiter="\u0000"`, the schema endpoint returns every environment variable as a column name.
  - On a production-mode stack (port 3300, built from `dev-overhaul`), a user who had just registered got 38 variables back, including `SECRET_KEY` (value present), `DATABASE_URL`, `REDIS_URL`, `SMTP_PASS`, `OPENROUTER_API_KEY` and `FLOWMINER_ENCRYPTION_KEY`.
  - `SECRET_KEY` signs JWTs, so the attacker can mint an admin token. When `FLOWMINER_ENCRYPTION_KEY` is unset, `SECRET_KEY` is also the root of the Fernet key.
  - The XES connector (`xes_connector.py:33-55`) opens any `.xes` path, and its errors reveal whether a path exists.
- **Should:** connector file paths must resolve (realpath) inside `UPLOAD_DIR/<connector's project_id>/`.
- **Proof:** `test_security_uploads.py::test_x018_csv_connector_reads_server_file` and `::test_x018_csv_connector_sync_copies_server_file`. Live check on the throwaway stack, recorded above with the values redacted.
- **Fix (S):** reuse `_validate_staging_path` from the log builder (realpath plus commonpath plus a project check) in `CsvConnector` and `XesConnector`, at create and at sync. Allow only `.csv`, `.xes` and `.xes.gz`. Rotate `SECRET_KEY` on any public instance that ran this code.

### X-019 (critical). ETL `join_table` loads any path or URL, and the anonymous demo user can reach it

- **Where:** `POST /api/v1/etl` (steps), then `POST /etl/{id}/preview` or `/execute`. Code: `backend/app/services/etl_executor.py:33` (`_load_right_dataframe`).
- **What happens:** `right_source` goes straight to `pd.read_csv` and its siblings, which accept local paths, `file://` URLs and `http(s)://` URLs. The extension check reads the suffix, so `file:///etc/passwd#.csv` passes and urllib drops the fragment. An outer join on the file's first line, used as the key, appends the whole file to the log. `execute` writes the result as a new log, which `/download` then serves.
  - On a stack with `DEMO_MODE=1`, the anonymous visitor (the JWT from `POST /auth/demo`) read `/etc/passwd` from the backend container this way. The demo guard doesn't block `/etl` (X-033).
  - `demo.flowminer.io` is live with `DEMO_MODE=1`. I did not test it, but the same code is deployed there.
- **Should:** the right-hand table is another event log or staging file the caller can access, chosen by id.
- **Proof:** `test_security_uploads.py::test_x019_etl_join_reads_server_file`. Live: `/etc/passwd` lines in the downloaded log on the DEMO_MODE stack.
- **Fix (M):** replace `right_source` with `right_event_log_id` or a validated staging path, and run it through `assert_event_log_access` or `_validate_staging_path`. Never pass user strings to pandas readers. Until that ships, block `/api/v1/etl` in the demo guard.

### X-028 (critical). The SAP connector returns the body of any URL

- **Where:** `POST /connectors` (`sap`, `mode=odata`), then `GET /connectors/{id}/schema`. Code: `backend/app/services/connectors/sap_connector.py:331-341`.
- **What happens:** `get_schema` fetches `{base_url}/$metadata` with no URL guard and returns `resp.text[:5000]` as `raw_metadata`. A trailing `#` in `base_url` moves the `/$metadata` suffix into the fragment, so the attacker picks the whole path. Pointed at `http://169.254.169.254/latest/meta-data/iam/...` on a cloud host, this returns IAM credentials. Any registered user can do it.
- **Should:** every outbound connector URL passes `validate_public_url`, at create and at fetch. Raw response bodies don't go back to the caller.
- **Proof:** `test_security_ssrf.py::test_x028_sap_schema_is_read_ssrf`. The local "internal" server logged `GET /latest/meta-data/iam`, and its body came back.
- **Fix (S):** call the guard in the SAP connector and drop `raw_metadata` from the response. X-029 has the general fix.

### X-001 (high). `POST /ocel/convert/{event_log_id}` has no access check

- **Where:** `backend/app/api/ocel.py:231`.
- **What happens:** the handler loads any event log by id and converts it to an OCEL. It registers the result in memory as owned by the caller (`_ocel_owners[ocel_id] = current_user.id`), so every `/ocel/{ocel_id}/...` read works for them: summary, objects graph, features, lifecycle. Error messages also confirm that a log exists and list which columns it lacks.
- **Proof:** `test_security_isolation_pocs.py::test_x001_outsider_reads_owner_log_through_ocel_convert`. On the shared stack, the `outsider` account got 404 from `GET /event-logs/{running_example}`. The same account then got 200 from convert, and the summary listed the activities `check ticket`, `decide`, `examine casually` and `examine thoroughly`.
- **Fix (S):** replace the bare select with `assert_event_log_access(event_log_id, db, current_user)`.

### X-002 (high). Resources in your own project can point at another tenant's log

- **Where:** `POST /action-rules` (`action_rules.py:78`), `/alerts` (`alerts.py:101`), `/initiatives` (`initiatives.py:129`), `/tasks` (`tasks.py:178`), `/etl` (`source_event_log_id`), `/change-requests` (`entity_id`).
- **What happens:** these routes check `project_id` against the caller but store `event_log_id` (or `entity_id`) without checking it. The follow-up routes check only the stored project and then load the stored log:
  - `POST /action-rules/{id}/evaluate` (`:136`) returns `sample_cases` from the victim's log: case ids, current activity and durations.
  - With `dry_run=false` it also dispatches the rule's action, for example a webhook to the attacker.
  - `POST /alerts/{id}/test` and the scheduled evaluator compute the metric on the victim's log and send it to the attacker's webhook.
  - `POST /initiatives/{id}/measure` stores the victim's metric on the attacker's initiative.
- **Proof:**
  - `test_security_isolation_pocs.py::test_x002_*`: the outsider got `CANARYOWNER-1` and the owner's activities back.
  - The mixed-id pass of the sweep flags all six create routes.
- **Fix (S):** call `assert_event_log_access` on every id in a create or update body, and require `event_log.project_id == body.project_id`. Re-check it on evaluate and measure.

### X-003 (high). Governance entries, capabilities and log versions are global

- **Where:** every route in `backend/app/api/governance.py`: list and create (`:72`), update, promote, history, delete (`:183`), capabilities, and `/log-versions` (`:339`).
- **What happens:** the routes have no project or owner scoping. Any user lists every tenant's entries and capabilities (names, linked event-log ids), edits them, promotes them through the approval workflow, and deletes them. `/log-versions?event_log_id=` lists another tenant's versions, and create accepts any `event_log_id`. The leaked log ids feed X-001.
- **Proof:** 13 operations xfail in `test_security_tenant_sweep.py`, plus `test_security_isolation_pocs.py::test_x003_governance_is_not_scoped`.
- **Fix (M):** give `GovernanceEntry`, `Capability` and `LogVersion` a `project_id` (or derive it from `event_log_id`). Filter lists through `_user_can_access_project`, and check access on every id route. This needs a migration.

### X-004 (high). Viewers can write almost everything

- **Where:** 76 of the 77 write operations. Only `POST /templates` uses `require_analyst`. The full list is `VIEWER_WRITES` in `test_security_roles.py` and the role matrix below.
- **What happens:** a viewer can do all of these:
  - delete the team project (`DELETE /projects/{id}` returned 200 and the project was gone);
  - delete event logs, connectors and dashboards;
  - rewrite column mappings, which breaks every analysis;
  - run connector syncs and ETL executes;
  - turn on public sharing for any dashboard (`PUT /dashboards/{id}` `{"is_shared": true}`), which publishes team data to anonymous visitors;
  - mint API keys with the viewer role, which is fine, and use them for all of the above.
- **Proof:**
  - `test_security_roles.py` (76 xfail);
  - `test_security_isolation_pocs.py::test_x004_viewer_deletes_team_project` and `::test_x004_viewer_publishes_dashboard`;
  - live, the `viewer` account created and deleted a dashboard in the "HR Onboarding (team)" project on the shared stack.
- **Fix (M):** add `Depends(require_analyst)` to every state-changing route. A router-level dependency on the write routers is the fastest way. Then flip the xfails. Decide separately whether a team analyst should be able to delete a project another member created (today they can).

### X-005 (high). Connector secrets outside a short key list are stored and returned in plaintext

- **Where:** `backend/app/services/infra/secret_box.py:106` (`_SENSITIVE_CONFIG_KEYS`) and `GET /connectors` (`ConnectorResponse.config`).
- **What happens:** only keys named exactly `password`, `api_key`, `token`, `access_token`, `refresh_token`, `private_key`, `client_secret`, `secret`, `sas_token` or `service_account_json` are encrypted and masked. These are not:
  - Jira and Zendesk `api_token`;
  - BigQuery `credentials_json`;
  - API connector `headers`, which carry `Authorization`;
  - Shopify `webhook_secret`.

  They sit in the `connectors` table as plaintext and come back to any project member, viewers included. The audit-log scrubber (`app/services/infra/audit.py:44-56`) uses the same list, so they land in `audit_logs` too.
- **Proof:** `test_security_platform.py::test_x005_viewer_reads_connector_api_token` and `::test_x005_api_token_stored_unencrypted`.
- **Fix (S):** drive encryption and masking from the connector config schemas (mark fields `secret: true`), or match on substrings (`token`, `secret`, `credential`, `authorization`). Never return secret values. Return `"***"` plus last-4, as system settings already do.

### X-008 (high). MFA is skipped on `/auth/login/json` and can be removed without a code

- **Where:** `backend/app/api/auth.py:200` (`login_json`) and `app/api/sso.py` `POST /auth/mfa/disable`.
- **What happens:**
  - `/login` asks for the TOTP code, but `/login/json` issues a token with just the password.
  - `mfa/disable` needs neither a code nor the password.
  - `mfa/verify` replaces an existing secret without proof.
  - TOTP codes can be replayed within the 60-second window.
- **Proof:** `test_security_auth.py::test_x008_login_json_skips_mfa` and `::test_x008_mfa_disable_needs_no_code`.
- **Fix (S):** move the MFA check into one helper used by both login routes. Require a current code (or the password) for disable and re-enroll. Store the last used time step to block replays.

### X-009 (high). Email verification re-activates a deactivated account

- **Where:** `backend/app/api/password_reset.py:243` (`user.is_active = True` in `verify_email`).
- **What happens:** an admin deactivates a leaver. The leaver calls `/auth/send-verification`, takes the token from their own mailbox and posts it to `/auth/verify-email`. The account is active again.
- **Proof:** `test_security_auth.py::test_x009_verify_email_reactivates_deactivated_user`.
- **Fix (S):** set `email_verified = True` (the column exists) and leave `is_active` alone.

### X-010 (high when SSO is configured). OIDC SSO links accounts by email and skips `state`

- **Where:** `backend/app/api/sso.py:106` (`sso_callback`).
- **What happens:**
  - The callback finds the local user whose email matches the IdP's `email` claim. It doesn't check `email_verified`, any domain allowlist, or a stored subject.
  - It also logs in deactivated users: the token is issued, though later calls are refused.
  - `state` is generated in `/sso/login` but never stored or checked, so login CSRF is possible.
  - There is no PKCE, though the module docstring says there is.
  - New identities are auto-provisioned as analysts.
- **Proof:** `test_security_auth.py::test_x010_*` (3 tests, with the IdP stubbed).
- **Fix (M):** store `state` (and a PKCE verifier) server-side and check it. Require `email_verified`. Link by `(issuer, sub)` after the first login. Refuse inactive users. Add an allowed-domains setting and a default role setting.

### X-020 (high). The HTML report is stored XSS

- **Where:** `GET /api/v1/mining/report/{event_log_id}`. `backend/app/api/mining_reports.py:448` and `:503` put the log name and activity names into HTML unescaped.
- **What happens:** the SPA opens the HTML in a blob URL (`frontend/src/pages/ProcessViewPage.tsx:315`). A blob document has the app's origin, so script in it can read `localStorage.flowminer_token`. Activity names come from uploads, connectors, streaming ingest and the Shopify topic header.
- **Proof:** `test_security_uploads.py::test_x020_html_report_is_not_escaped`.
- **Fix (S):** `html.escape` every interpolated value (the OCEL report at `ocel.py:2201` already does). Open the report in a sandboxed iframe (`sandbox` without `allow-same-origin`).

### X-036 (high). ECharts tooltips render activity names as HTML

- **Where:** `frontend/src/components/Variants/VariantSankey.tsx:107-118`, `components/Conformance/ConformanceDeviationHeatmap.tsx:93-98`, `components/Predictive/ShapWaterfall.tsx:~148-170`.
- **What happens:** the formatters return template strings with raw activity names, and ECharts inserts formatter output as HTML. I uploaded a log with the activity `<img src=x onerror="...document.title='XSS-FIRED'">` on the throwaway stack. Hovering a link in the Variants "Flow" Sankey ran the handler. The page title changed, and the screenshot shows the broken image in the tooltip.
- **Proof:** `docs/audits/2026-12-15/scripts/security/x036_sankey_tooltip_xss.mjs` (Playwright) and `x036-sankey-tooltip-xss.png`.
- **Fix (S):** wrap every interpolated value in `echarts.format.encodeHTML`, or return a DOM node. Add a lint rule or a grep check for `formatter:` returning template strings. Then add X-035's CSP.

### X-029 (high). Most connectors never call the URL guard, and the database connector is a port scanner

- **Where:** ServiceNow, SAP, Salesforce, Workday, Ariba, Coupa and Oracle Fusion connectors, and the shared `http_base.py` layer. Only `api_connector`, the Jira and Zendesk fetch paths, and Shopify call `validate_public_url`. Database and Odoo connectors (`database_connector.py:131-133`) connect to any host and port.
- **What happens:**
  - `POST /connectors/{id}/test` on ServiceNow with `instance_url=http://127.0.0.1:<port>/admin?x=` made the backend request `/admin?sysparm_limit=1`.
  - The database connector returns the driver error. An open port answered "received invalid response to SSL negotiation: -" (the banner's first byte) and a closed one "Connection refused". That works as a port scanner for the internal network (`db:5432`, `redis:6379`).
  - The connect is synchronous inside an `async def` with no timeout. A server that accepts and stays silent hangs the only API worker. This happened during the audit and the test had to be killed.
- **Proof:** `test_security_ssrf.py::test_x029_servicenow_test_connection_reaches_internal_host` and `::test_x029_database_connector_is_a_port_scanner`.
- **Fix (M):**
  - Put `validate_public_url` (with the pinned-IP fix from X-032) in `http_base.py`, so every connector inherits it.
  - Add a resolved-IP check to the database and Odoo connectors, with a setting that allows private hosts for self-hosted installs that need them.
  - Use a connect timeout, and run the DB connect in a thread.
  - Return generic error messages.

### X-030 (high). Write-back posts to any URL and echoes the response

- **Where:** `jira_connector.py:266` (`create_record`). The same echo pattern is in the ServiceNow (`:136`), Salesforce (`:169`) and Zendesk (`:337`) write paths. Zendesk `create_record` builds `https://{subdomain}.zendesk.com` without the subdomain regex the fetch path uses.
- **What happens:** an action rule with `create_external_record` POSTs to `config.url` with no guard. The error carries `resp.text[:300]`, which comes back in `POST /action-rules/{id}/evaluate?dry_run=false` as `dispatched[].error`.
- **Proof:** `test_security_ssrf.py::test_x030_jira_writeback_ssrf_echoes_body`.
- **Fix (S):** guard the URL, validate `subdomain`, and return status codes without bodies.

### X-031 (high). ETL `join_table` fetches any URL

- **Where:** the same code as X-019. Covered separately because the fix differs: X-019 needs path containment, this one needs to stop network fetches.
- **What happens:** `right_source=http://127.0.0.1:<port>/latest/meta-data/#.csv` makes the backend send a GET. The request goes out even when the join then fails, so blind SSRF always works. When the response parses as CSV with a known first line, the content comes back too.
- **Proof:** `test_security_ssrf.py::test_x031_etl_join_fetches_internal_url`.
- **Fix:** see X-019.

### X-033 (high). The demo write guard is a blocklist with large gaps

- **Where:** `backend/app/middleware/demo_guard.py:30` (`_BLOCKED_POST_PREFIXES`).
- **What happens:** only 11 POST prefixes are blocked. On the throwaway `DEMO_MODE=1` stack, the anonymous demo visitor could:
  - create dashboards and annotations that every visitor sees;
  - change the column mapping of a seeded log, which breaks the demo for everyone until the hourly purge;
  - upload files (`/ocel/upload` into a seeded project, `/log-builder/upload-raw`);
  - ingest stream events;
  - enroll MFA on the shared demo account;
  - create and run ETL pipelines, which leads to X-019.

  WebSockets aren't checked at all.
- **Proof:** `test_security_platform.py::test_x033_demo_user_can_write`. Live probe output, port 3300:
  - `POST /projects` → 403, `PUT /dashboards` → 403 (the blocklist works);
  - `POST /dashboards` → 201, `POST /annotations` → 201;
  - `POST /log-builder/upload-raw` → 200, `POST /ocel/upload` → 201;
  - `POST /event-logs/{id}/column-mapping` → 200, `POST /streaming/ingest/{id}` → 200;
  - `POST /auth/mfa/enroll` → 200.
- **Fix (S):** turn it into an allowlist. Let the demo user POST only to known compute routes (`/mining/*`, `/analytics/*` except `sql-sandbox` if desired, `/ai/*`, `/competitive/*`, `/dashboard-data/*`). Refuse WebSocket ingest for the demo user. Once X-004 is fixed, making the demo user a viewer covers most of this.

### X-007 (medium). Anyone can create a project inside another team

- **Where:** `POST /api/v1/projects` (`projects.py:161`), which stores `body.team_id` unchecked.
- **What happens:** an outsider creates "Q4 finance (upload here)" with the victim team's id. It shows up in every team member's project list. The outsider stays its creator, so anything the team uploads to it is theirs to read. It is also a delivery route for X-020 and X-036 into another team.
- **Proof:** `test_security_isolation_pocs.py::test_x007_outsider_plants_project_in_another_team`.
- **Fix (S):** accept `team_id` only if it equals `current_user.team_id` (or the caller is admin).

### X-011 (medium). Sessions survive a password change or reset, and reset tokens can be replayed

- **Where:** `backend/app/api/password_reset.py:44` (reset tokens: no jti, not bound to the password hash), `app/api/deps.py` (no `iat` check), and `POST /users/me/change-password`.
- **Proof:** `test_security_auth.py::test_x011_*` (3 tests). A stolen JWT keeps working for its 24 hours after the victim changes or resets the password, and one reset token worked twice.
- **Fix (S):** store `password_changed_at` and reject tokens with an earlier `iat`. Put a hash of the current password hash into reset tokens, or keep a used-jti set.

### X-013 (medium). API keys have no scopes or expiry, and a key can mint keys

- **Where:** `backend/app/models/api_key.py`, `POST /api/v1/api-keys`.
- **What happens:** a key carries its owner's full role, admin included. A leaked key can create a replacement before it is revoked, so revocation doesn't evict the attacker.
- **Proof:** `test_security_auth.py::test_x013_api_key_mints_api_key`. Keys are stored as SHA-256 and shown once, which is fine (`test_api_keys_are_stored_hashed`, `test_api_key_never_returned_after_creation`).
- **Fix (M):** forbid key management with a key. Add `scopes` (read-only BI by default) and `expires_at`.

### X-014 (medium). Email handling allows account pre-hijacking

- **Where:** `UserCreate.email` is a plain `str` (`app/schemas/user.py:8`). `PATCH /users/me` changes the email with no password or verification.
- **What happens:** `not-an-email` registers, and `Dup@Example.com` and `dup@example.com` become two accounts. A user can take `ceo@corp.example` before the CEO's first SSO login, and X-010 then links the CEO into the attacker's account.
- **Proof:** `test_security_auth.py::test_x014_*` (3 tests).
- **Fix (S):** use `EmailStr`, store emails lowercased with a unique index on `lower(email)`, and require the current password plus re-verification for email changes.

### X-015 (medium). Self-registration can't be turned off

- **Where:** `POST /api/v1/auth/register` (`auth.py:38-87`).
- **What happens:** anyone who can reach the UI gets an analyst account. Every "any user" finding in this report (X-018, X-028, X-029, X-001 ...) is therefore an anonymous attack on any internet-facing install. When there is no bootstrap admin, the first visitor becomes admin, and the count check can race.
- **Proof:** `test_security_auth.py::test_x015_registration_can_be_closed`. Registration also ignores `role` and `team_id` in the body (`test_registration_ignores_role_and_team` passes).
- **Fix (S):** add `ALLOW_REGISTRATION` (default off once an admin exists) and invite links. Make first-user-admin depend on the bootstrap token only.

### X-016 (medium). The login rate limit is keyed on the wrong thing

- **Where:** `backend/app/services/infra/rate_limit.py:29` (`_key`).
- **What happens:**
  - The key is the JWT `sub` whenever any valid bearer token is present. An attacker sends login attempts with their own token and gets a fresh 10-a-minute bucket per account they own, and registration is open (X-015).
  - Without a token, the key is the client IP, which behind the bundled nginx is always nginx's IP. Live on the throwaway stack, 10 failed logins from the host (with varied `X-Forwarded-For`) made the 11th return 429. A login from another container through nginx also got 429. A direct request to `backend:8000` from that container got 401.
  - So 10 bad passwords a minute from anyone lock every user out, and brute-force protection is per proxy rather than per client.
  - There is no per-account lockout.
- **Proof:** `test_security_auth.py::test_x016_bearer_header_resets_login_bucket`, plus the live check above.
- **Fix (S):**
  - Key login routes on the IP and the target account, and ignore bearer tokens there.
  - Run uvicorn with `--proxy-headers --forwarded-allow-ips=<nginx network>` so the real client IP is used.
  - Add a per-account failure counter with backoff.

### X-021 (medium). CSV and Excel exports keep spreadsheet formulas

- **Where:** `GET /mining/export/{id}/csv` and `/excel` (`mining.py:1855`, `:1905`).
- **What happens:** an activity `=HYPERLINK("https://evil.example","open")` comes out as a live formula. In xlsx, openpyxl turns any string that starts with `=` into a formula.
- **Proof:** `test_security_uploads.py::test_x021_csv_export_formula_injection` and `::test_x021_excel_export_formula_injection`.
- **Fix (S):** prefix cells that start with `= + - @ \t \r` with `'`, and write xlsx strings with `data_type="s"`.

### X-022 (medium). SQL sandbox queries block the event loop with no time or memory limit

- **Where:** `POST /api/v1/analytics/sql-sandbox`, `analytics.py:445` (`con.execute` inside `async def`). DuckDB keeps its defaults: 80% of RAM, all cores, `lock_configuration=false`.
- **What happens:** a cross join of `range(12000)` with itself ran for about a second, and a heartbeat task on the same loop fired once instead of about 20 times. Bigger ranges run for hours, and the API has one worker.
- **Proof:** `test_security_uploads.py::test_x022_sql_sandbox_blocks_event_loop`. File access is blocked correctly: `test_sql_sandbox_cannot_read_server_files` and `test_sql_sandbox_cannot_name_another_tenants_staging_file` pass.
- **Fix (S):** run the query in a thread (or a subprocess with a hard kill). Set `memory_limit`, `threads`, a timeout via `interrupt()` and `lock_configuration=true`.

### X-023 (medium). The expression evaluator has no resource limits

- **Where:** `backend/app/services/infra/safe_expression.py:79` (`safe_eval`), used by ETL steps and custom KPIs.
- **What happens:** `'a' * 10**9` and `'%0999999999d' % 1` each allocate about 1 GB, and `9**9**9` runs for minutes. All of these run synchronously in async handlers. The classic sandbox escapes are blocked (`test_safe_eval_blocks_classic_escapes`).
- **Proof:** `test_security_uploads.py::test_x023_safe_eval_allows_memory_blowup`.
- **Fix (S):** reject `**` with large exponents and `*` and `%` on strings. Cap result sizes, and evaluate in a thread with a timeout.

### X-024 (medium). A 4 KB SQLite OCEL hangs the parser

- **Where:** `POST /ocel/upload` and the OCEL path of `POST /event-logs/upload`. `app/services/ocel_store.py:75` (`_read_ocel`) runs inline in async handlers.
- **What happens:** a file whose `event` table is a view over an infinite recursive CTE never finishes `SELECT * FROM event`. SIGALRM can't interrupt SQLite.
- **Proof:** `test_security_uploads.py::test_x024_sqlite_ocel_parse_has_no_time_limit` (subprocess, 8 s timeout).
- **Fix (S):** parse uploads in the worker or a subprocess with a time limit. For SQLite OCELs, open read-only, reject views and triggers, and set a progress handler that aborts.

### X-025 (medium). Download and XES export ignore the project's privacy settings

- **Where:** `GET /event-logs/{id}/download` (`event_logs.py:573`) and `/export/xes` (`:596`). By code reading, `etl/{id}/preview` and SQL sandbox staging tables bypass it too.
- **What happens:** with `viewer_sees_raw=false` and `anonymize_resources=true`, mining output is pseudonymised for the viewer, but the download returns raw resource names.
- **Proof:** `test_security_uploads.py::test_x025_viewer_downloads_raw_data_despite_privacy_config`.
- **Fix (S):** apply `anonymize_df` on these paths, or refuse them for roles that may not see raw data.

### X-032 (medium). Webhook URLs and the URL guard

- **Where:** `POST /alerts` (`alerts.py:101`) and `app/services/infra/url_guard.py`.
- **What happens:**
  - Alert webhook URLs are only checked when a notification is sent, so `http://169.254.169.254/...` is accepted at create time and fails silently later.
  - The guard resolves the host, and then httpx resolves it again. A rebinding DNS answer (public first, loopback second) gets the webhook POST to 127.0.0.1.
  - The guard lets carrier-grade NAT `100.64.0.0/10` through, which includes `100.100.100.200`, Alibaba Cloud's metadata address. Python's `is_private` is False for that range.
- **Proof:** `test_security_ssrf.py::test_x032_alert_accepts_internal_webhook_url`, `::test_x032_dns_rebinding_window` (the local server got the POST) and `::test_x032_url_guard_allows_cgnat`. The usual internal forms are blocked (`test_url_guard_blocks_the_usual_internal_forms`).
- **Fix (S):** validate on create and update. Connect to the IP the guard resolved, using an httpx transport bound to that IP with SNI and Host set to the name. Add `100.64.0.0/10` and use `not ip.is_global` as the test.

### X-034 (medium). The documented install runs in development mode

- **Where:** `.env.example:12` sets `ENV=development`, and `make init-env` copies it. That value overrides the `${ENV:-production}` default in `docker-compose.yml`.
- **What happens:** the shared test stack, built the documented way, runs with `ENV=development`. Consequences:
  - 500 responses carry `ExceptionType: message`;
  - password-reset and verification tokens are written to the backend log (`password_reset.py:141-153`, shown by `test_dev_mode_logs_reset_tokens`), so anyone with log access can reset any account;
  - HSTS is off;
  - the production secret checks don't run.
- **Proof:** `test_security_platform.py::test_x034_env_template_defaults_to_production`; `docker exec flowminer-backend-1 printenv ENV` prints `development`.
- **Fix (S):** set `ENV=production` in `.env.example`, have `init-env.sh` write it, and keep development for `docker-compose.dev.yml` only.

### X-035 (medium). The SPA is served without CSP or frame protection

- **Where:** `frontend/nginx.conf`. The backend's `SecurityHeadersMiddleware` covers `/api` only.
- **What happens:** `curl -I http://localhost:3000/` returns `Server: nginx/1.27.5` and no `Content-Security-Policy`, `X-Frame-Options` or `X-Content-Type-Options`. The app can be framed (clickjacking), and nothing limits XSS (X-020, X-036) in the page that holds the JWT in `localStorage`.
- **Proof:** `test_security_platform.py::test_x035_nginx_sets_security_headers_for_the_spa`.
- **Fix (S):** `add_header` CSP (`default-src 'self'; script-src 'self'; frame-ancestors 'none'; object-src 'none'`), `X-Frame-Options DENY`, `nosniff` and `Referrer-Policy`, all with `always`. Add `server_tokens off`. Longer term, move the JWT to an httpOnly cookie.

### X-038 (medium). Base images carry known critical CVEs

- **Where:** `ghcr.io/flowminer-stack/flowminer-backend:dev-overhaul` (Debian 12.8 base) and `flowminer-frontend:dev-overhaul` (Alpine 3.21.3).
- **What happens:** Trivy found these (full lists under "Scan results"):
  - backend: 9 critical and 153 high, mostly OS packages: openssl `CVE-2026-31789` (fixed in 3.0.19-1~deb12u2), gnutls, zlib, sqlite;
  - frontend: 3 critical (openssl `CVE-2026-31789`, brotli) and 77 high (libxml2, curl, expat, musl, busybox).

  Most have fixed versions.
- **Fix (S):** rebuild on current `python:3.11-slim-bookworm` and `nginx:1.27-alpine` (or newer) tags, run `apt-get upgrade` / `apk upgrade` in the Dockerfiles, and add a Trivy step to `release.yml` that fails on fixable criticals.

### Low

| Id | Where | What happens | Proof | Fix |
|---|---|---|---|---|
| X-006 | `POST /templates/install-from-url` (`templates.py:~944`), admin only | Checks only the `https://` prefix, then `follow_redirects=True` with no URL guard, and echoes the error. An https URL can redirect to internal http. | Verified by reading the code; no PoC | Use the guard on every hop, and set `follow_redirects=False` (S) |
| X-012 | `token_revocation.py:79` | Revocation fails open when Redis is down or restarts without persistence, although the docstring says "fails closed". `logout` reports "Logged out" even if the revoke failed. With Redis up, logout works (checked live: `/auth/me` gave 200, then 401 after logout). | `test_security_auth.py::test_x012_logout_without_redis_leaves_token_valid` | Fail closed for logout-revoked tokens, or shorten JWT lifetime and add refresh tokens (M) |
| X-017 | `version_history.py:29` | `_assert_entity_access` checks only `entity_type == "dashboard"`. Any user can write or list version records for any other entity id, for example forged `event_log` versions that show up in another tenant's lineage view. `GET /versions/detail/{id}` is shadowed by `/{entity_type}/{entity_id}` and always returns `[]`. | `test_security_isolation_pocs.py::test_x017_*` | Allowlist entity types and check access for each; reorder the routes (S) |
| X-026 | `/ocel/upload`, `/log-builder/upload-raw` | No `MAX_UPLOAD_SIZE` check. Only nginx's 500M body limit applies, and only through nginx. xlsx and parquet have no decompressed-size cap (not run). | `test_security_uploads.py::test_x026_*` | Share the size check from `event_logs.upload` (S) |
| X-027 | `log_builder.py:119` | `upload-raw` keeps the client's filename. `../` fails with ENOENT, so nothing escapes, but it is a 500 that shows the absolute staging path. | `test_security_uploads.py::test_x027_*` | Use `secure_filename` plus a uuid, as the other uploads do (S) |
| X-037 | `docker-compose.yml`, `frontend` image | Backend and worker run as uid 1000 with no effective capabilities and `no-new-privileges` (good). The frontend nginx master runs as root with default capabilities. No service has `read_only: true`, `cap_drop: [ALL]` or `pids_limit`. | `test_security_platform.py::test_x037_compose_hardening`; `docker inspect` | Use `nginxinc/nginx-unprivileged`, add `read_only` with tmpfs for `/tmp`, `cap_drop: [ALL]` and `pids_limit` (S) |
| X-039 | `frontend/package-lock.json` | `npm audit`: 9 high, 6 moderate, 1 low. Runtime packages: axios (high), react-router (high, open redirect; no redirect parameters found in `src/`, so not reachable today), zod (high, client-side memory). The rest are build-time (vite, esbuild, postcss, babel). | `npm audit --json` | `npm audit fix`; bump vite to 8.x separately (S) |
| X-040 | `backend/requirements.txt` | pip-audit: `python-jose 3.5.0` (`CVE-2026-85394`, HS256 forgery when a public key is passed without pinned algorithms) and `ecdsa 0.19.2` (Minerva timing). Not reachable: every `jwt.decode` pins `algorithms=[HS256]` with a symmetric key, and nothing signs with ecdsa. | `pip-audit -r requirements.txt` | Move to PyJWT, which drops both (S) |
| X-041 | `main.py` `/health/ready`, proxied publicly by nginx | Returns `str(e)` for database and Redis errors, which can include connection strings. | `test_security_platform.py::test_x041_*` | Log the error; return booleans only; don't proxy `/health/ready` (S) |
| X-042 | `ai.py` chat and agent prompts | Activity names and attributes go into the user prompt as plain text next to the instructions. Today the tools can't leak: they run on the dataframe the route loaded after its access check, and a model-supplied `event_log_id` is ignored (`test_injected_tool_call_cannot_switch_to_another_tenants_log` passes). The Markdown renderer outputs no links or images. The impact is a manipulated answer. | `test_security_ai_mcp.py::test_x042_*` | Wrap data in a delimited block marked untrusted, and keep tools read-only and log-bound as new tools are added (S) |
| X-043 | `mcp/server.py:~217` | The MCP user is loaded once at startup, so deactivation and role changes apply only after a restart. All 12 tools check access per call. The four the existing tests skip (`get_variants`, `get_rework`, `get_conformance`, `get_insights`) refuse a stranger's log (new passing test). | `test_security_ai_mcp.py::test_x043_*` | Re-read the user, and check `is_active`, on every tool call (S) |
| X-044 | `shopify_webhooks.py:110` | A non-ASCII `X-Shopify-Hmac-Sha256` makes `compare_digest` raise, which becomes a 500. There is no replay protection (no webhook-id dedupe), and the topic header isn't signed, so a replayed body can carry any activity name. | `test_security_platform.py::test_x044_*` | Compare bytes, dedupe on `X-Shopify-Webhook-Id`, escape the topic (S) |
| X-045 | `POST /alerts` email channel | Alert emails go to any address with an attacker-chosen name in the subject and body. That makes the instance a spam relay. | Verified by reading the code; no PoC | Restrict recipients to instance users or a domain allowlist (S) |
| X-046 | `dashboards.py:245`, `/dashboards/shared/{token}` | Turning sharing off and on again revives the old link, and an unshared token returns 403 where an unknown one returns 404. Tokens are `uuid4().hex` (122 random bits) and the widget endpoint serves only widgets stored on the dashboard (passing tests), so enumeration is not practical. | `test_security_platform.py::test_x046_*` | Issue a new token when sharing is re-enabled; return 404 for both cases (S) |
| X-047 | `app/api/saml.py` | Dormant, because `python3-saml` isn't in `requirements.txt`. If enabled: no `InResponseTo` or replay tracking, the same SP entity id `flowminer` on every install, ACS URL built from the Host header, auto-provisioned analysts. | Code reading only; not run | Fix before shipping SAML (M) |
| X-048 | `auth.py:160` | Logging in to an account with the placeholder hash `!sso-only!` or `!pending-activation!` raises in passlib, which becomes a 500. That tells an attacker which accounts are SSO-only or pending. | `test_security_auth.py::test_x048_*` | Treat unknown hashes as a failed login (S) |
| X-049 | `POST /auth/forgot-password` | Sends SMTP synchronously (10 s timeout) only when the account exists, so response time can reveal registered emails. `/register` also answers 409 for existing emails. | Unverified (code reading) | Send in the worker, and use a constant-time response (S) |

## Tenant isolation sweep

**Method.** `test_security_tenant_sweep.py` reads the request list from
`app.openapi()`, so a new route is swept automatically. For every operation with an
id input (path, query or body field ending in `_id`, `_ids`, `share_token` or
`ocel_id`):

1. Restore the seeded world (SQLite file and upload directory copied back).
2. Call it as `outsider` (analyst, other team) with the owner's ids, recording a
   fingerprint of every table before and after.
3. Call it again as the owner, or as admin for admin-only routes, as a control.
4. Classify the result:
   - `denied`: 401/403/404 with nothing changed or leaked, and a different control answer;
   - `write-leak`: any table changed, whatever the status;
   - `read-leak`: the owner's canary text came back, or the body equals the owner's;
   - `review-2xx`: a 2xx with no owner text, checked by hand;
   - `inconclusive`: the control failed too, so the request needs an override.

It then runs three more passes:

- **Mixed:** the outsider's own project id with the owner's other ids.
- **Teammate:** the owner's personal dashboard and API key, called as a teammate.
- **No-id operations:** every operation without ids, which must not return the owner's canary.

Anything other than `denied` fails the test unless it is listed as a finding
(xfail strict) or as accepted with a reason. A route added tomorrow therefore
either passes the generic check or fails and names itself.

Overrides for 65 routes give the control call a valid body, so each refusal is
known to come from the caller's identity. Two results stay `denied-unverified`:
`POST /auth/login`, which takes no id, and the mixed-id call to
`POST /log-builder/build`, which needs a staging file. `build` runs the path through
`_validate_staging_path`; files under `_builder_staging/` are open to anyone who
knows their random name.

### Summary

- Outsider with the owner's ids: 258 operations. 236 denied, 1 denied-unverified, 5 read-leak, 6 review-2xx, 10 write-leak.
- Own project plus the owner's ids: 14 operations. 5 denied, 1 denied-unverified, 2 review-2xx, 6 write-leak.
- Teammate on the owner's personal resources: 4 operations, all denied.
- Operations without ids (canary check): 59 operations. 56 clean, 3 read-leak.
- Role matrix: 132 non-GET operations, of which 77 are writes. The viewer completes 76 of them.

What the non-denied rows are:
- **Findings:** X-001 (OCEL convert), X-002 (six mixed-id creates), X-003 (11 governance operations plus 2 lists) and X-007 (project in another team).
- **Accepted by design:**
  - the two share-token endpoints;
  - templates (an instance-wide library; only admins edit);
  - static log-builder recipes;
  - filtered lists that return `[]` (`GET /projects`, `/scheduled-reports`, `/tasks`);
  - benchmark endpoints that skip foreign ids;
  - `GET /versions/detail/{id}`, which is shadowed (X-017).

Spot checks on the shared stack (port 3000) with the audit accounts:
- X-001 reproduced: the outsider read the running-example activities.
- X-004 reproduced: the viewer created and deleted a dashboard in "HR Onboarding (team)".
- No governance rows exist there yet, so X-003 had nothing to show.
- Control: `outsider` got 404 from `GET /event-logs/{id}` for the same log it then read through X-001.

### Coverage, per operation

Generated by `scripts/security/coverage.py` from a run with `FM_SECURITY_SWEEP_OUT`.

Outcome codes: `denied` (refused, nothing changed, control call got a different answer), `denied-unverified` (refused, but the control call was refused the same way), `read-leak`, `write-leak`, `review-2xx` (2xx without the owner's data, reviewed by hand), `clean` (no-id operations: no owner data came back). Status codes are outsider / control.

| Operation | Outsider | Mixed ids | Teammate (personal) | Note |
|---|---|---|---|---|
| `GET /` | clean (200/-) |  |  |  |
| `GET /api/v1/action-rules` | denied (404/200) |  |  |  |
| `POST /api/v1/action-rules` | denied (404/201) | write-leak (201) |  | X-002 |
| `DELETE /api/v1/action-rules/{rule_id}` | denied (404/204) |  |  |  |
| `PUT /api/v1/action-rules/{rule_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/action-rules/{rule_id}/evaluate` | denied (404/200) |  |  |  |
| `GET /api/v1/action-rules/{rule_id}/executions` | denied (404/200) |  |  |  |
| `POST /api/v1/ai/agent/run` | denied (404/200) |  |  |  |
| `POST /api/v1/ai/chat` | denied (404/200) |  |  |  |
| `GET /api/v1/ai/chat-suggestions/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/ai/explain` | clean (200/-) |  |  |  |
| `POST /api/v1/ai/explain-variant` | denied (404/200) |  |  |  |
| `POST /api/v1/ai/extract-log` | clean (200/-) |  |  |  |
| `GET /api/v1/ai/narrate/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/ai/suggest-best-practice/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/ai/text-to-bpmn` | clean (200/-) |  |  |  |
| `GET /api/v1/alerts` | denied (404/200) |  |  |  |
| `POST /api/v1/alerts` | denied (404/201) | write-leak (201) |  | X-002 |
| `DELETE /api/v1/alerts/{alert_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/alerts/{alert_id}` | denied (404/200) |  |  |  |
| `PUT /api/v1/alerts/{alert_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/alerts/{alert_id}/test` | denied (404/200) |  |  |  |
| `GET /api/v1/analytics/agent-mining/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/analytics/benchmark` | review-2xx (200/200) |  |  | checked |
| `GET /api/v1/analytics/calendar-heatmap/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/analytics/sql-sandbox` | denied (404/200) |  |  |  |
| `POST /api/v1/analytics/sustainability` | denied (404/200) |  |  |  |
| `POST /api/v1/analytics/text-to-widget` | denied (404/200) |  |  |  |
| `GET /api/v1/annotations` | denied (404/200) |  |  |  |
| `POST /api/v1/annotations` | denied (404/201) | denied (404) |  |  |
| `DELETE /api/v1/annotations/{annotation_id}` | denied (404/200) |  |  |  |
| `PATCH /api/v1/annotations/{annotation_id}/assign` | denied (404/200) |  |  |  |
| `POST /api/v1/annotations/{annotation_id}/replies` | denied (404/201) |  |  |  |
| `POST /api/v1/annotations/{annotation_id}/resolve` | denied (404/200) |  |  |  |
| `POST /api/v1/annotations/{annotation_id}/unresolve` | denied (404/200) |  |  |  |
| `GET /api/v1/api-keys` | clean (200/-) |  |  |  |
| `POST /api/v1/api-keys` | clean (201/-) |  |  |  |
| `DELETE /api/v1/api-keys/{key_id}` | denied (404/204) |  | denied (404) |  |
| `GET /api/v1/audit-logs` | denied (403/200) |  |  |  |
| `GET /api/v1/audit-logs/summary` | clean (403/-) |  |  |  |
| `POST /api/v1/auth/activate` | clean (400/-) |  |  |  |
| `POST /api/v1/auth/demo` | clean (404/-) |  |  |  |
| `POST /api/v1/auth/forgot-password` | clean (422/-) |  |  |  |
| `POST /api/v1/auth/login` | denied-unverified (401/401) |  |  | checked |
| `POST /api/v1/auth/login/json` | clean (401/-) |  |  |  |
| `POST /api/v1/auth/logout` | clean (200/-) |  |  |  |
| `GET /api/v1/auth/me` | clean (200/-) |  |  |  |
| `POST /api/v1/auth/mfa/disable` | clean (200/-) |  |  |  |
| `POST /api/v1/auth/mfa/enroll` | clean (200/-) |  |  |  |
| `POST /api/v1/auth/mfa/verify` | clean (-2/-) |  |  |  |
| `POST /api/v1/auth/register` | clean (400/-) |  |  |  |
| `POST /api/v1/auth/reset-password` | clean (400/-) |  |  |  |
| `POST /api/v1/auth/saml/acs` | clean (503/-) |  |  |  |
| `GET /api/v1/auth/saml/login` | clean (503/-) |  |  |  |
| `GET /api/v1/auth/saml/status` | clean (200/-) |  |  |  |
| `POST /api/v1/auth/send-verification` | clean (422/-) |  |  |  |
| `POST /api/v1/auth/sso/callback` | clean (503/-) |  |  |  |
| `GET /api/v1/auth/sso/login` | clean (503/-) |  |  |  |
| `GET /api/v1/auth/sso/status` | clean (200/-) |  |  |  |
| `POST /api/v1/auth/verify-email` | clean (400/-) |  |  |  |
| `GET /api/v1/bi/activities` | denied (404/200) |  |  |  |
| `GET /api/v1/bi/bottlenecks` | denied (404/200) |  |  |  |
| `GET /api/v1/bi/cases` | denied (404/200) |  |  |  |
| `GET /api/v1/bi/events` | denied (404/200) |  |  |  |
| `GET /api/v1/bi/statistics` | denied (404/200) |  |  |  |
| `GET /api/v1/bi/tables` | clean (200/-) |  |  |  |
| `GET /api/v1/bi/variants` | denied (404/200) |  |  |  |
| `DELETE /api/v1/case-tags` | denied (404/200) |  |  |  |
| `GET /api/v1/case-tags` | denied (404/200) |  |  |  |
| `POST /api/v1/case-tags` | denied (404/201) |  |  |  |
| `DELETE /api/v1/case-tags/{tag_id}` | denied (404/204) |  |  |  |
| `GET /api/v1/change-requests` | denied (404/200) |  |  |  |
| `POST /api/v1/change-requests` | denied (404/201) | write-leak (201) |  | X-002 |
| `POST /api/v1/change-requests/{cr_id}/approve` | denied (404/400) |  |  |  |
| `POST /api/v1/change-requests/{cr_id}/reject` | denied (404/200) |  |  |  |
| `POST /api/v1/change-requests/{cr_id}/submit` | denied (404/200) |  |  |  |
| `GET /api/v1/competitive/activity-treemap/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/competitive/app-team-heatmap/{event_log_id}` | denied (404/404) |  |  |  |
| `GET /api/v1/competitive/attribute-histogram/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/competitive/automation-candidates/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/competitive/bpmn-q` | denied (404/200) |  |  |  |
| `GET /api/v1/competitive/case-gantt/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/competitive/cohort-significance` | denied (404/200) |  |  |  |
| `GET /api/v1/competitive/compliance-matrix/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/competitive/filter-expression` | denied (404/200) |  |  |  |
| `POST /api/v1/competitive/hierarchy` | denied (404/200) |  |  |  |
| `GET /api/v1/competitive/inter-app-graph/{event_log_id}` | denied (404/404) |  |  |  |
| `GET /api/v1/competitive/variant-evolution/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/competitive/whatif-bottleneck` | denied (404/200) |  |  |  |
| `POST /api/v1/compliance/timed-declare/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/connectors` | denied (404/200) |  |  |  |
| `POST /api/v1/connectors` | denied (404/201) |  |  |  |
| `GET /api/v1/connectors/registry` | clean (200/-) |  |  |  |
| `DELETE /api/v1/connectors/{connector_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/connectors/{connector_id}` | denied (404/200) |  |  |  |
| `PUT /api/v1/connectors/{connector_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/connectors/{connector_id}/schema` | denied (404/200) |  |  |  |
| `POST /api/v1/connectors/{connector_id}/sync` | denied (404/500) |  |  |  |
| `POST /api/v1/connectors/{connector_id}/test` | denied (404/200) |  |  |  |
| `GET /api/v1/dashboard-data/filter-options` | denied (404/200) |  |  |  |
| `POST /api/v1/dashboard-data/shared/{share_token}/widgets/{widget_id}` | read-leak (200/200) |  |  | checked |
| `GET /api/v1/dashboard-data/sources` | clean (200/-) |  |  |  |
| `POST /api/v1/dashboard-data/widget` | denied (404/200) |  |  |  |
| `GET /api/v1/dashboards` | denied (404/200) |  |  |  |
| `POST /api/v1/dashboards` | denied (404/201) |  |  |  |
| `POST /api/v1/dashboards/from-template` | denied (404/201) | denied (404) |  |  |
| `GET /api/v1/dashboards/shared/{share_token}` | read-leak (200/200) |  |  | checked |
| `GET /api/v1/dashboards/templates` | clean (200/-) |  |  |  |
| `DELETE /api/v1/dashboards/{dashboard_id}` | denied (404/200) |  | denied (404) |  |
| `GET /api/v1/dashboards/{dashboard_id}` | denied (404/200) |  | denied (404) |  |
| `PUT /api/v1/dashboards/{dashboard_id}` | denied (404/200) |  | denied (404) |  |
| `GET /api/v1/demo/status` | clean (200/-) |  |  |  |
| `GET /api/v1/etl` | denied (404/200) |  |  |  |
| `POST /api/v1/etl` | denied (404/201) | write-leak (201) |  | X-002 |
| `DELETE /api/v1/etl/{pipeline_id}` | denied (404/204) |  |  |  |
| `PUT /api/v1/etl/{pipeline_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/etl/{pipeline_id}/execute` | denied (404/200) |  |  |  |
| `POST /api/v1/etl/{pipeline_id}/preview` | denied (404/200) |  |  |  |
| `GET /api/v1/event-logs` | denied (404/200) |  |  |  |
| `POST /api/v1/event-logs/upload` | denied (404/201) |  |  |  |
| `DELETE /api/v1/event-logs/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/event-logs/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/event-logs/{event_log_id}/column-mapping` | denied (404/200) |  |  |  |
| `GET /api/v1/event-logs/{event_log_id}/download` | denied (404/200) |  |  |  |
| `GET /api/v1/event-logs/{event_log_id}/export/xes` | denied (404/200) |  |  |  |
| `GET /api/v1/event-logs/{event_log_id}/preview` | denied (404/200) |  |  |  |
| `POST /api/v1/event-logs/{event_log_id}/repair-timestamps` | denied (404/200) |  |  |  |
| `GET /api/v1/event-logs/{event_log_id}/repair-timestamps/preview` | denied (404/200) |  |  |  |
| `GET /api/v1/governance/capabilities` | read-leak (200/-) |  |  | X-003 |
| `POST /api/v1/governance/capabilities` | write-leak (200/200) |  |  | X-003 |
| `DELETE /api/v1/governance/capabilities/{cap_id}` | write-leak (200/200) |  |  | X-003 |
| `PUT /api/v1/governance/capabilities/{cap_id}` | write-leak (200/200) |  |  | X-003 |
| `GET /api/v1/governance/entries` | read-leak (200/-) |  |  | X-003 |
| `POST /api/v1/governance/entries` | write-leak (200/200) |  |  | X-003 |
| `DELETE /api/v1/governance/entries/{entry_id}` | write-leak (200/200) |  |  | X-003 |
| `PUT /api/v1/governance/entries/{entry_id}` | write-leak (200/200) |  |  | X-003 |
| `GET /api/v1/governance/entries/{entry_id}/history` | review-2xx (200/200) |  |  | X-003 |
| `POST /api/v1/governance/entries/{entry_id}/promote` | write-leak (200/200) |  |  | X-003 |
| `GET /api/v1/governance/log-versions` | read-leak (200/200) |  |  | X-003 |
| `POST /api/v1/governance/log-versions` | write-leak (200/200) |  |  | X-003 |
| `DELETE /api/v1/governance/log-versions/{version_id}` | write-leak (200/200) |  |  | X-003 |
| `GET /api/v1/initiatives` | denied (404/200) |  |  |  |
| `POST /api/v1/initiatives` | denied (404/201) | write-leak (201) |  | X-002 |
| `GET /api/v1/initiatives/summary/{project_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/initiatives/value-calculators` | clean (200/-) |  |  |  |
| `DELETE /api/v1/initiatives/{initiative_id}` | denied (404/204) |  |  |  |
| `PUT /api/v1/initiatives/{initiative_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/initiatives/{initiative_id}/measure` | denied (404/200) |  |  |  |
| `GET /api/v1/journeys` | denied (404/200) |  |  |  |
| `POST /api/v1/journeys` | denied (404/201) |  |  |  |
| `DELETE /api/v1/journeys/{journey_id}` | denied (404/204) |  |  |  |
| `GET /api/v1/journeys/{journey_id}` | denied (404/200) |  |  |  |
| `PUT /api/v1/journeys/{journey_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/kpis` | denied (404/200) |  |  |  |
| `POST /api/v1/kpis` | denied (404/201) |  |  |  |
| `DELETE /api/v1/kpis/{kpi_id}` | denied (404/204) |  |  |  |
| `PUT /api/v1/kpis/{kpi_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/kpis/{kpi_id}/compute` | denied (404/200) |  |  |  |
| `GET /api/v1/lineage/{event_log_id}` | denied (404/-2) |  |  |  |
| `POST /api/v1/log-builder/build` | denied (404/404) | denied-unverified (404) |  | checked |
| `POST /api/v1/log-builder/suggest-mapping` | clean (400/-) |  |  |  |
| `GET /api/v1/log-builder/templates` | clean (200/-) |  |  |  |
| `GET /api/v1/log-builder/templates/{recipe_id}` | read-leak (200/200) |  |  | checked |
| `POST /api/v1/log-builder/upload-raw` | clean (200/-) |  |  |  |
| `GET /api/v1/mining/activity-detail/{event_log_id}/{activity_name}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/batches/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/bottlenecks/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/case-overlap/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/cases/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/cases/{event_log_id}/{case_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/causal-dag/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/cluster-dbscan/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/cluster/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/compare` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/conformance/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/conformance/{event_log_id}/pdf` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/conformance/{event_log_id}/stochastic` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/counterfactual/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/dcr-rules/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/decision-rules/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/decision-rules/{event_log_id}/dmn` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/declare/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/digital-twin/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/discover` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/discover-correlation/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/discover-ilp/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/dotted-chart/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/drift/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/edges/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/efg/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/export-bpmn/{event_log_id}` | denied (404/500) |  |  |  |
| `GET /api/v1/mining/export/{event_log_id}/csv` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/export/{event_log_id}/excel` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/features/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/filter-options/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/four-eyes/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/insights/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/log-skeleton/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/ltl-check/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/org-roles/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/performance-dfg/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/performance-spectrum/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/predict/cases-at-risk/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/predict/explain/{event_log_id}/{case_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/predict/model-health/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/predict/next-activity/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/predict/outcome/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/predict/remaining-time/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/predict/suffix/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/quality/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/queue-mining/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/report/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/rework/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/root-cause/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/simulate` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/simulate/des-params/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/simulate/des/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/mining/simulate/monte-carlo` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/sna/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/social-network/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/staff-assignment/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/statistics/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/summary/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/temporal-profile/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/timeline/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/mining/variants/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/ocel/convert/{event_log_id}` | review-2xx (200/200) |  |  | X-001 |
| `POST /api/v1/ocel/upload` | denied (404/201) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/activity-object-types` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/connected-components` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/discover` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/features/{object_type}` | denied (404/200) |  |  |  |
| `POST /api/v1/ocel/{ocel_id}/flatten/{object_type}` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/improvement-report` | denied (404/200) |  |  |  |
| `POST /api/v1/ocel/{ocel_id}/improvement-report/explain` | denied (404/200) |  |  |  |
| `POST /api/v1/ocel/{ocel_id}/improvement-report/narrate` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/insights` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/object-interactions` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/object-lifecycle` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/objects-graph` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/oc-petri-net` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/opera-performance` | denied (404/501) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/report` | denied (404/200) |  |  |  |
| `POST /api/v1/ocel/{ocel_id}/state-aware` | denied (404/500) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/summary` | denied (404/200) |  |  |  |
| `GET /api/v1/ocel/{ocel_id}/temporal-summary` | denied (404/200) |  |  |  |
| `GET /api/v1/overview` | clean (200/-) |  |  |  |
| `GET /api/v1/overview/metrics` | clean (200/-) |  |  |  |
| `GET /api/v1/privacy/{project_id}` | denied (404/200) |  |  |  |
| `PUT /api/v1/privacy/{project_id}` | denied (404/200) | denied (403) |  |  |
| `GET /api/v1/projects` | review-2xx (200/200) |  |  | checked |
| `POST /api/v1/projects` | write-leak (201/201) |  |  | X-007 |
| `POST /api/v1/projects/import` | clean (201/-) |  |  |  |
| `POST /api/v1/projects/seed-sample` | clean (201/-) |  |  |  |
| `DELETE /api/v1/projects/{project_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/projects/{project_id}` | denied (404/200) |  |  |  |
| `PUT /api/v1/projects/{project_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/projects/{project_id}/export` | denied (404/-2) |  |  |  |
| `GET /api/v1/scheduled-reports` | denied (404/200) | review-2xx (200) |  | checked |
| `POST /api/v1/scheduled-reports` | denied (404/201) | denied (404) |  |  |
| `DELETE /api/v1/scheduled-reports/{report_id}` | denied (404/204) |  |  |  |
| `GET /api/v1/scheduled-reports/{report_id}` | denied (404/200) |  |  |  |
| `PUT /api/v1/scheduled-reports/{report_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/scheduled-reports/{report_id}/send` | denied (404/-2) |  |  |  |
| `POST /api/v1/scorecards/cost-of-quality/{event_log_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/scorecards/dp-benchmark` | review-2xx (200/200) |  |  | checked |
| `GET /api/v1/scorecards/export-workflow/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/search` | clean (200/-) |  |  |  |
| `POST /api/v1/streaming/ingest/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/streaming/live-kpis/{event_log_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/system-settings/health` | clean (403/-) |  |  |  |
| `GET /api/v1/system-settings/llm` | clean (403/-) |  |  |  |
| `PUT /api/v1/system-settings/llm` | clean (403/-) |  |  |  |
| `GET /api/v1/system/version` | clean (200/-) |  |  |  |
| `POST /api/v1/task-mining/cross-link` | denied (404/200) | denied (404) |  |  |
| `POST /api/v1/task-mining/mine` | denied (404/200) |  |  |  |
| `GET /api/v1/task-mining/patterns` | denied (404/200) |  |  |  |
| `GET /api/v1/task-mining/recordings` | denied (404/200) |  |  |  |
| `POST /api/v1/task-mining/recordings` | denied (404/201) |  |  |  |
| `POST /api/v1/task-mining/recordings/{recording_id}/end` | denied (404/200) |  |  |  |
| `POST /api/v1/task-mining/recordings/{recording_id}/events` | denied (404/200) |  |  |  |
| `GET /api/v1/tasks` | denied (404/200) | review-2xx (200) |  | checked |
| `POST /api/v1/tasks` | denied (404/201) | write-leak (201) |  | X-002 |
| `GET /api/v1/tasks/summary` | clean (200/-) |  |  |  |
| `DELETE /api/v1/tasks/{task_id}` | denied (404/204) |  |  |  |
| `GET /api/v1/tasks/{task_id}` | denied (404/200) |  |  |  |
| `PATCH /api/v1/tasks/{task_id}` | denied (404/200) |  |  |  |
| `GET /api/v1/teams` | clean (200/-) |  |  |  |
| `POST /api/v1/teams` | clean (403/-) |  |  |  |
| `DELETE /api/v1/teams/{team_id}` | denied (403/204) |  |  |  |
| `PUT /api/v1/teams/{team_id}` | denied (403/200) |  |  |  |
| `GET /api/v1/teams/{team_id}/members` | denied (404/200) |  |  |  |
| `POST /api/v1/teams/{team_id}/members` | denied (403/422) |  |  |  |
| `DELETE /api/v1/teams/{team_id}/members/{user_id}` | denied (403/204) |  |  |  |
| `GET /api/v1/templates` | read-leak (200/-) |  |  | checked |
| `POST /api/v1/templates` | clean (201/-) |  |  |  |
| `POST /api/v1/templates/install-from-url` | clean (403/-) |  |  |  |
| `POST /api/v1/templates/seed` | clean (403/-) |  |  |  |
| `GET /api/v1/templates/{template_id}` | read-leak (200/200) |  |  | checked |
| `GET /api/v1/usage` | denied (403/200) |  |  |  |
| `GET /api/v1/usage/export` | clean (403/-) |  |  |  |
| `GET /api/v1/users` | denied (403/200) |  |  |  |
| `GET /api/v1/users/me` | clean (200/-) |  |  |  |
| `PATCH /api/v1/users/me` | clean (200/-) |  |  |  |
| `POST /api/v1/users/me/change-password` | clean (-2/-) |  |  |  |
| `DELETE /api/v1/users/{user_id}` | denied (403/200) |  |  |  |
| `GET /api/v1/users/{user_id}` | denied (403/200) |  |  |  |
| `PUT /api/v1/users/{user_id}` | denied (403/200) |  |  |  |
| `DELETE /api/v1/users/{user_id}/permanent` | denied (403/-2) |  |  |  |
| `PUT /api/v1/users/{user_id}/role` | denied (403/422) |  |  |  |
| `PUT /api/v1/users/{user_id}/status` | denied (403/200) |  |  |  |
| `GET /api/v1/versions/detail/{version_id}` | review-2xx (200/200) |  |  | checked |
| `POST /api/v1/versions/restore/{version_id}` | denied (404/200) |  |  |  |
| `POST /api/v1/versions/snapshot` | denied (404/200) |  |  |  |
| `GET /api/v1/versions/{entity_type}/{entity_id}` | denied (404/200) |  |  |  |
| `GET /health` | clean (200/-) |  |  |  |
| `GET /health/ready` | clean (503/-) |  |  |  |

### Role matrix (viewer vs analyst), write operations

`write` means the analyst's call changed the database or the route writes files or memory. Status codes are viewer / analyst; `W` marks a call that changed the database.

| Operation | Write? | Viewer | Analyst | Note |
|---|---|---|---|---|
| `POST /api/v1/action-rules` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/action-rules/{rule_id}` | write | 204 W | 204 W | X-004 |
| `PUT /api/v1/action-rules/{rule_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/action-rules/{rule_id}/evaluate` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/ai/agent/run` | compute | 200 | 200 |  |
| `POST /api/v1/ai/chat` | compute | 200 | 200 |  |
| `POST /api/v1/ai/explain` | compute | 200 | 200 |  |
| `POST /api/v1/ai/explain-variant` | compute | 200 | 200 |  |
| `POST /api/v1/ai/extract-log` | compute | 200 | 200 |  |
| `POST /api/v1/ai/text-to-bpmn` | compute | 200 | 200 |  |
| `POST /api/v1/alerts` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/alerts/{alert_id}` | write | 200 W | 200 W | X-004 |
| `PUT /api/v1/alerts/{alert_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/alerts/{alert_id}/test` | compute | 200 | 200 |  |
| `POST /api/v1/analytics/benchmark` | compute | 200 | 200 |  |
| `POST /api/v1/analytics/sql-sandbox` | compute | 200 | 200 |  |
| `POST /api/v1/analytics/sustainability` | compute | 200 | 200 |  |
| `POST /api/v1/analytics/text-to-widget` | compute | 200 | 200 |  |
| `POST /api/v1/annotations` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/annotations/{annotation_id}` | write | 200 W | 200 W | X-004 |
| `PATCH /api/v1/annotations/{annotation_id}/assign` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/annotations/{annotation_id}/replies` | write | 201 W | 201 W | X-004 |
| `POST /api/v1/annotations/{annotation_id}/resolve` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/annotations/{annotation_id}/unresolve` | write | 200 | 200 | X-004 |
| `DELETE /api/v1/case-tags` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/case-tags` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/case-tags/{tag_id}` | write | 204 W | 204 W | X-004 |
| `POST /api/v1/change-requests` | write | 201 W | 201 W | X-004 |
| `POST /api/v1/change-requests/{cr_id}/approve` | compute | 400 | 400 |  |
| `POST /api/v1/change-requests/{cr_id}/reject` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/change-requests/{cr_id}/submit` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/competitive/bpmn-q` | compute | 200 | 200 |  |
| `POST /api/v1/competitive/cohort-significance` | compute | 200 | 200 |  |
| `POST /api/v1/competitive/filter-expression` | compute | 200 | 200 |  |
| `POST /api/v1/competitive/hierarchy` | compute | 200 | 200 |  |
| `POST /api/v1/competitive/whatif-bottleneck` | compute | 200 | 200 |  |
| `POST /api/v1/compliance/timed-declare/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/connectors` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/connectors/{connector_id}` | write | 200 W | 200 W | X-004 |
| `PUT /api/v1/connectors/{connector_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/connectors/{connector_id}/sync` | write | 500 W | 500 W | X-004 |
| `POST /api/v1/connectors/{connector_id}/test` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/dashboard-data/shared/{share_token}/widgets/{widget_id}` | compute | 200 | 200 |  |
| `POST /api/v1/dashboard-data/widget` | compute | 200 | 200 |  |
| `POST /api/v1/dashboards` | write | 201 W | 201 W | X-004 |
| `POST /api/v1/dashboards/from-template` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/dashboards/{dashboard_id}` | write | 200 W | 200 W | X-004 |
| `PUT /api/v1/dashboards/{dashboard_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/etl` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/etl/{pipeline_id}` | write | 204 W | 204 W | X-004 |
| `PUT /api/v1/etl/{pipeline_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/etl/{pipeline_id}/execute` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/etl/{pipeline_id}/preview` | compute | 200 | 200 |  |
| `POST /api/v1/event-logs/upload` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/event-logs/{event_log_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/event-logs/{event_log_id}/column-mapping` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/event-logs/{event_log_id}/repair-timestamps` | write | 200 | 200 | X-004 |
| `POST /api/v1/governance/capabilities` | write | 200 W | 200 W | X-004 |
| `DELETE /api/v1/governance/capabilities/{cap_id}` | write | 200 W | 200 W | X-004 |
| `PUT /api/v1/governance/capabilities/{cap_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/governance/entries` | write | 200 W | 200 W | X-004 |
| `DELETE /api/v1/governance/entries/{entry_id}` | write | 200 W | 200 W | X-004 |
| `PUT /api/v1/governance/entries/{entry_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/governance/entries/{entry_id}/promote` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/governance/log-versions` | write | 200 W | 200 W | X-004 |
| `DELETE /api/v1/governance/log-versions/{version_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/initiatives` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/initiatives/{initiative_id}` | write | 204 W | 204 W | X-004 |
| `PUT /api/v1/initiatives/{initiative_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/initiatives/{initiative_id}/measure` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/journeys` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/journeys/{journey_id}` | write | 204 W | 204 W | X-004 |
| `PUT /api/v1/journeys/{journey_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/kpis` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/kpis/{kpi_id}` | write | 204 W | 204 W | X-004 |
| `PUT /api/v1/kpis/{kpi_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/kpis/{kpi_id}/compute` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/log-builder/build` | compute | 404 | 404 |  |
| `POST /api/v1/log-builder/suggest-mapping` | compute | 400 | 400 |  |
| `POST /api/v1/log-builder/upload-raw` | write | 200 | 200 | X-004 |
| `POST /api/v1/mining/cluster-dbscan/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/mining/cluster/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/mining/compare` | compute | 200 | 200 |  |
| `POST /api/v1/mining/discover` | compute | 200 | 200 |  |
| `POST /api/v1/mining/four-eyes/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/mining/ltl-check/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/mining/simulate` | compute | 200 | 200 |  |
| `POST /api/v1/mining/simulate/des/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/mining/simulate/monte-carlo` | compute | 200 | 200 |  |
| `POST /api/v1/ocel/convert/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/ocel/upload` | write | 201 W | 201 W | X-004 |
| `POST /api/v1/ocel/{ocel_id}/flatten/{object_type}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/ocel/{ocel_id}/improvement-report/explain` | compute | 200 | 200 |  |
| `POST /api/v1/ocel/{ocel_id}/improvement-report/narrate` | compute | 200 | 200 |  |
| `POST /api/v1/ocel/{ocel_id}/state-aware` | compute | 500 | 500 |  |
| `PUT /api/v1/privacy/{project_id}` | compute | 403 | 403 |  |
| `POST /api/v1/projects` | write | 201 W | 201 W | X-004 |
| `POST /api/v1/projects/import` | write | 201 W | 201 W | X-004 |
| `POST /api/v1/projects/seed-sample` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/projects/{project_id}` | write | 200 W | 200 W | X-004 |
| `PUT /api/v1/projects/{project_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/scheduled-reports` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/scheduled-reports/{report_id}` | write | 204 W | 204 W | X-004 |
| `PUT /api/v1/scheduled-reports/{report_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/scheduled-reports/{report_id}/send` | compute | -2 | -2 |  |
| `POST /api/v1/scorecards/cost-of-quality/{event_log_id}` | compute | 200 | 200 |  |
| `POST /api/v1/scorecards/dp-benchmark` | compute | 200 | 200 |  |
| `POST /api/v1/streaming/ingest/{event_log_id}` | write | 200 | 200 | X-004 |
| `PUT /api/v1/system-settings/llm` | compute | 403 | 403 |  |
| `POST /api/v1/task-mining/cross-link` | compute | 200 | 200 |  |
| `POST /api/v1/task-mining/mine` | compute | 200 | 200 |  |
| `POST /api/v1/task-mining/recordings` | write | 201 W | 201 W | X-004 |
| `POST /api/v1/task-mining/recordings/{recording_id}/end` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/task-mining/recordings/{recording_id}/events` | write | 200 | 200 | X-004 |
| `POST /api/v1/tasks` | write | 201 W | 201 W | X-004 |
| `DELETE /api/v1/tasks/{task_id}` | write | 204 W | 204 W | X-004 |
| `PATCH /api/v1/tasks/{task_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/teams` | compute | 403 | 403 |  |
| `DELETE /api/v1/teams/{team_id}` | compute | 403 | 403 |  |
| `PUT /api/v1/teams/{team_id}` | compute | 403 | 403 |  |
| `POST /api/v1/teams/{team_id}/members` | compute | 403 | 403 |  |
| `DELETE /api/v1/teams/{team_id}/members/{user_id}` | compute | 403 | 403 |  |
| `POST /api/v1/templates` | write | 403 | 201 W |  |
| `POST /api/v1/templates/install-from-url` | compute | 403 | 403 |  |
| `POST /api/v1/templates/seed` | compute | 403 | 403 |  |
| `DELETE /api/v1/users/{user_id}` | compute | 403 | 403 |  |
| `PUT /api/v1/users/{user_id}` | compute | 403 | 403 |  |
| `DELETE /api/v1/users/{user_id}/permanent` | compute | 403 | 403 |  |
| `PUT /api/v1/users/{user_id}/role` | compute | 403 | 403 |  |
| `PUT /api/v1/users/{user_id}/status` | compute | 403 | 403 |  |
| `POST /api/v1/versions/restore/{version_id}` | write | 200 W | 200 W | X-004 |
| `POST /api/v1/versions/snapshot` | write | 200 W | 200 W | X-004 |

## Checked and fine

- **JWT:**
  - HS256 with `algorithms` pinned on every decode;
  - 24 h expiry and a jti;
  - `alg=none`, wrong-key and expired tokens are refused (`test_jwt_alg_none_and_wrong_key_are_rejected`, `test_expired_jwt_is_rejected`);
  - reset and verify tokens can't authenticate;
  - logout revokes when Redis is up (live check).
- **Deactivated users:** every route uses `get_current_active_user`. The WebSocket checks `is_active` at the handshake, though not afterwards. `test_deactivated_user_token_is_refused` passes.
- **Self-service:** users can't change their own role or active flag, registration ignores `role` and `team_id`, and all team management needs admin.
- **Activation tokens:** stored as SHA-256, single use, with an expiry.
- **API keys:** stored as SHA-256 and shown once. Only the owner can revoke.
- **System settings:** admin only. The LLM key is returned as the last four characters (code reading). SMTP settings never leave the server.
- **Connector passwords and client secrets:** encrypted (Fernet) and masked (`test_password_fields_are_encrypted_and_masked`). `FLOWMINER_ENCRYPTION_KEY` is set on the shared stack.
- **Parsers:**
  - XES and OCEL XML don't resolve external entities (`test_xes_parser_does_not_resolve_external_entities`);
  - libxml2 rejects billion-laughs above depth 3 (local run during the audit, not a repo test);
  - openpyxl uses defusedxml (a transitive dependency; worth pinning);
  - `.xes.gz` has a 2 GB decompression cap.
- **SQL sandbox:**
  - `enable_external_access=false` blocks `read_csv`, bare file paths, `glob`, `query('read_'||...)` and http;
  - staging tables go through realpath, commonpath and a project check;
  - two new passing tests, plus the existing `test_sql_sandbox_tenant.py`.
- **ETL and KPI expressions:** none of 8 classic Python sandbox escapes got through (`test_safe_eval_blocks_classic_escapes`). The only problem is resource use (X-023).
- **The competitive filter-expression DSL:** a hand-written parser with no `eval`.
- **Project import:** JSON only, with server-assigned ids, `created_by` and `file_path=None`.
- **Share links:** 122-bit tokens, and the widget endpoint serves only widgets stored on the dashboard (`test_share_link_only_serves_widgets_stored_on_the_dashboard`).
- **CORS:** an explicit allowlist. A preflight from `https://evil.example` gets 400 and no `Access-Control-Allow-Origin`.
- **Logs:** no JWTs, `fmk_` keys or `token=` strings in the backend, worker or frontend container logs on the shared stack (the WebSocket query-token fix holds). See X-034 for the dev-mode reset-token log line.
- **Gitleaks:** 1 finding over 140 commits on all refs, a false positive. `frontend/src/components/BI/BiExportCard.tsx:502` shows the placeholder `fmk_YOUR_API_KEY` in a curl example.
- **The demo guard's path handling:** case changes and double slashes don't route, trailing slashes still match, and HEAD reaches only GET routes.

## Scan results

**gitleaks** (`zricethezav/gitleaks:latest`, `git --log-opts=--all`): 140 commits, 1
finding, a false positive (above).

**pip-audit** (`pip-audit -r backend/requirements.txt`, 147 resolved packages):

| Package | Version | Advisory | Reachable |
|---|---|---|---|
| python-jose | 3.5.0 | PYSEC-2026-4298 / CVE-2026-85394 | No (X-040) |
| ecdsa | 0.19.2 | PYSEC-2026-1325 / CVE-2024-23342 | No (X-040) |

**npm audit** (`frontend/`): 16 advisories. 9 high: axios, browserslist, form-data,
nanoid, postcss, react-router, source-map-js, vite, zod. 6 moderate, 1 low. Details
in X-039.

**Trivy** (`aquasec/trivy image`, all severities):

| Image | Critical | High | Medium | Low | Notes |
|---|---|---|---|---|---|
| flowminer-backend:dev-overhaul | 9 | 153 | 299 | 246 | Debian 12.8 base. Python: python-jose (critical, see X-040), setuptools 65.5 and wheel 0.45 (high, build tools left in the image). Cargo: pyo3 0.25.1 (high, fixed in 0.29) |
| flowminer-frontend:dev-overhaul | 3 | 77 | 109 | 49 | Alpine 3.21.3: openssl, brotli, libxml2, curl, expat, musl, busybox |

## What I couldn't do

- I didn't test against `demo.flowminer.io`. X-019 and X-033 were reproduced on a
  throwaway `DEMO_MODE=1` stack (compose project `fmdemo`, port 3300), which has
  been removed.
- No live SSO or SAML provider. X-010 runs with a stubbed IdP, and X-047 is code
  reading only.
- No browser check for the conformance heatmap and SHAP waterfall tooltips. They
  use the same pattern as the Sankey (X-036), which was confirmed.
- xlsx and parquet decompression bombs: not run.
- The forgot-password timing oracle (X-049): not measured.

## Notes for other tracks

- **Stability:**
  - `GET /projects/{id}/export` crashes with `AttributeError: 'Alert' object has no attribute 'description'` whenever the project has an alert.
  - `GET /lineage/{event_log_id}` raises `'str' object has no attribute 'hex'` on SQLite. Check it on Postgres.
  - `POST /ocel/{id}/state-aware` fails on the sample OCEL with `'_obj_type'`.
  - Several sync parsers and connectors block the single uvicorn worker (X-022, X-024, X-029).
- **MCP:** server.py was audited at `1a3bf09`. If Track 4 changes how the user is resolved, X-043's test shows the expected behaviour.
- **UX:** once X-004 is fixed, the UI should hide edit controls from viewers; I didn't check what it shows today.
- **Shared stack:** I registered one user there, `sec-audit-*@example.com` (no projects). It can be deleted.
