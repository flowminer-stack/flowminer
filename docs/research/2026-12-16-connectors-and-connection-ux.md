# Connectors and the connection experience

Research from 2026-12-16. Two parts: a code walkthrough of how data gets into
FlowMiner today, and market research on which connectors to add and how other
data tools make connecting fast. Claims about other products come from vendor
docs and forums and are leads to confirm, not specs.

## The short version

Getting a file in works. Getting a connected system in mostly does not. A
connector sync almost never ends in a process map a user can open, because of
three bugs in how the column mapping is stored and read. Fixing those, then
turning "create connector" and "map columns" into one flow, matters more than
any new connector.

## 1. What is broken today (verified in code)

| # | Problem | Where |
|---|---|---|
| B1 | The connector wizard puts the case, activity and timestamp columns inside `config`. The sync reads `connector.column_mapping`, which the UI never sends. Database, warehouse, CSV and REST connectors produce unmapped logs. | `ConnectorForm.tsx:246-251`, `ConnectorsPage.tsx:166-172`, `api/connectors.py:575` |
| B2 | Unmapped logs are hidden from the log picker, and there is no screen to map a synced log. | `EventLogPicker.tsx:94`; `setColumnMapping` is only called from `UploadPage.tsx` |
| B3 | Scheduled syncs skip the connector's default mapping, so even Jira and Zendesk logs come out unmapped on a schedule. | `workers/tasks.py:659-666` vs `api/connectors.py:576-577` |
| B4 | A successful manual sync shows a red "Sync failed". The API returns `{detail, event_log_id}`; the page checks `result.success`. | `ConnectorsPage.tsx:119-124` |
| B5 | New connectors default to an hourly schedule, and every sync creates a new event log (for incremental connectors, a log of only the delta). | `ConnectorForm.tsx:173`, `api/connectors.py:566`, `workers/tasks.py:651` |
| B6 | The Salesforce panel writes `username`, `password`, `sobject`; the backend reads `access_token` or `refresh_token` and `object_type`. | `SalesforceConfig.tsx:27-61`, `salesforce_connector.py:80-140` |
| B7 | REST headers are sent as a JSON string and spread as a dict. | `ConnectorForm.tsx:271`, `api_connector.py:83` |
| B8 | The database panel offers "SQL query or table name" and a `{{last_sync}}` placeholder. The backend accepts only SELECT/WITH and uses `:since`. ServiceNow "Max records" writes `max_records`; the backend reads `limit`. | `DatabaseConfig.tsx:167,178`, `database_connector.py:290`, ServiceNow panel |
| B9 | No edit button for a saved connector; fixing a typo means delete and re-create. | `ConnectorsPage.tsx:310-332` |
| B10 | A blocked private address says "resolves to a non-public address" and never names `FLOWMINER_CONNECTOR_ALLOWED_NETWORKS`, while the database form defaults the host to `localhost`. | `url_guard.py:167-198`, `ConnectorForm.tsx:90` |

Connectors that yield a real event log today: Jira, Zendesk, GitHub, Odoo,
Shopify, SAP in change-document mode. ServiceNow, Salesforce, Workday, Coupa,
Ariba and Oracle Fusion give one row per record, so their process maps have
one activity per case.

## 2. Connection experience: what to build

Ordered by how much each shortens the path from "I have a system" to "I see my
process".

1. **One flow from connect to process map.** Choose source, enter credentials,
   test, pick a table or object with a 20-row preview, map columns in the same
   `ColumnMapper` the upload uses, sync, land on the process map. Today these
   are three separate places (connector wizard, list page sync icon, nothing
   for mapping). Start it from inside a project so the project isn't picked
   twice.
2. **Test before save, step by step.** `POST /connectors/test-config` that
   reports each check (reach host, sign in, read permission, sample rows) with
   a fix for each failure, the way Fivetran's setup tests do. Name the
   allowlist variable when a private address is refused.
3. **Process templates as the front door.** "Jira issue lifecycle", "GitHub
   pull request lifecycle", "Zendesk ticket lifecycle", "Shopify order
   lifecycle": credentials only, mapping preset, opens the map. These
   connectors already produce real history. No competitor result showed a
   one-click version of this for Jira.
4. **Sync in the background with progress.** Manual sync runs inside the HTTP
   request today (120 s client timeout). Move it to Celery, show rows fetched,
   and go to the log when it finishes.
5. **Refresh one log instead of making new ones.** A sync appends to or
   replaces the connector's log. Default schedule off; offer daily once the
   first sync works.
6. **Connectors feed the event log builder and recipes.** Today the builder
   only accepts uploaded files, so ERP data has to be exported and uploaded
   again. Keep the recipe a user picks in onboarding instead of dropping it.
7. **Smaller fixes.** Move Connectors out of the Admin nav group. Label every
   connector type in the list. Let upload handle wide tables or point to the
   builder when it sees one.

OAuth sign-in buttons can wait. A self-hosted install would need each customer
to register their own OAuth app, which is more work than pasting a token. GitHub
App and Jira OAuth are the only clear wins.

## 3. Connectors to add or upgrade

The question for each system is whether it keeps a timestamped history of
status changes. Without it you get snapshots, not an event log.

| Priority | Connector | Process | History source | Auth | Effort |
|---|---|---|---|---|---|
| 1 | Azure DevOps | Dev lifecycle | Work item revisions (reporting API) | PAT | S |
| 2 | GitLab | Dev lifecycle | Resource state and label events | PAT | S |
| 3 | ServiceNow, real history | ITSM | `sys_audit` (access often restricted; test on a real instance) | Basic | M, upgrade |
| 4 | Salesforce, real history | Lead to cash | `OpportunityFieldHistory` and other field history (18 to 24 months kept) | Token | M, upgrade |
| 5 | Files in object storage (Parquet, Delta, CSV on S3, Azure, GCS) | Any | Data is already event-shaped | Keys, SAS | S-M |
| 6 | Webhook receiver that stores events | Any | Builds history from now on; covers Stripe, Freshservice | HMAC secret | S-M |
| 7 | HubSpot | Lead to cash, tickets | `propertiesWithHistory` on deal stage | Private app token | S-M |
| 8 | Dynamics 365 CE (Dataverse) | Order to cash, service | Audit history, when auditing is on | Entra app | M |
| 9 | NetSuite | Procure to pay, order to cash | System notes via SuiteQL | Token-based auth | M |
| 10 | Linear | Dev, product | Issue history | API key | S |
| 11 | Camunda 8 | BPM engine | Exporter records | Search cluster access | M |

Leave out for now: Monday.com and Asana (history capped or merged), Stripe as a
pull connector (30-day event retention; use the webhook receiver), Pipedrive,
FHIR.

Item 5 also replaces `csv_watch`, which needs files placed in a folder on the
server. Item 6 can reuse `/streaming/ingest`, which today only feeds live
metrics and stores nothing.

## 4. Suggested order

1. Fix B1 to B10. About two days, and it makes the connectors that exist work.
2. The one-flow wizard with test-before-save, preview and the shared mapper
   (items 1, 2, 4, 5). About a week.
3. Process templates for Jira, GitHub, Zendesk and Shopify (item 3). Two days
   once step 2 exists.
4. Azure DevOps and GitLab. A day or two each on the existing HTTP base.
5. Real history for ServiceNow and Salesforce, then object storage and the
   webhook receiver.
