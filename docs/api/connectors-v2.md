# Connectors API v2

The backend for the connection flow: choose, connect and test, pick data, map,
sync, and the sources list. All paths are under `/api/v1/connectors` and need
the usual bearer token. Errors keep the standard `{"detail": "..."}` shape.
Secret config values never come back in plain text: they read `"***"` or
`"***abcd"` (last four characters of long values).

## Chooser: `GET /registry`

One entry per type, sorted by group (`process_history`, `business_system`,
`database`, `generic`), then label. The "coming next" tiles in the design have
no backend type yet, so the frontend keeps that list.

```json
{"id": "jira", "label": "Jira", "description": "Issues and status changes",
 "group": "process_history", "group_label": "Process history", "history": "full",
 "needs_pick": false, "auth_fields": ["url", "email", "api_token", "project_key"],
 "template": {"id": "jira_issue_lifecycle", "label": "Jira issue lifecycle",
   "description": "Created, in progress, in review, done: every status change per issue.",
   "preset_config": {},
   "preset_mapping": {"case_id_column": "Issue Key", "activity_column": "Activity",
                      "timestamp_column": "Timestamp", "resource_column": "Resource"}},
 "default_mapping": {"case_id_column": "Issue Key", "...": "..."},
 "mapping_mode": "auto", "supports_incremental": false, "object_field": null,
 "config_schema": {"...": "..."}}
```

`template` is set for jira, github, zendesk and shopify. `history` is `full`,
`current` (one row per record) or null. `needs_pick` is true for databases,
warehouses and the REST connector.

`object_field` is the config key a picked table or object is saved under:
`table` for the databases, Snowflake, BigQuery and ServiceNow,
`object_type` for Salesforce, `entity_set` for SAP, `model` for Odoo and so
on. It is null when the type has nothing to pick. The REST connector is one:
its pick step shows the preview of what the URL returns and saves nothing.
Snowflake and BigQuery read either `query` or a picked `table` (BigQuery
qualifies a bare name with `project_id` and `dataset`), so neither asks for
a query when signing in.

## Test before save: `POST /test-config`

Request (nothing is saved). `connector_id` is optional: with it, a secret left
out or sent masked is taken from that saved connector, so an edit form can
retest without the password. That only happens while the config still points
at the saved server: every connection field that is sent (`host`, `port`,
`database`, `url`, `base_url`, `instance_url`, `account`, `subdomain`,
`shop_domain`, `project_id`, `tenant`, `realm` and the like) must equal the
saved value. If one differs and a saved secret would be filled in, the answer
is a 422 asking to enter the password again for the new server, and nothing
is sent anywhere. The same applies to `/discover`, `/preview` and `PATCH`.

```json
{"project_id": "…", "connector_type": "postgresql", "connector_id": null,
 "config": {"host": "db.example.com", "port": 5432, "database": "orders",
            "user": "flowminer_read", "password": "…"}}
```

Response. Checks always come in this order; after a failure the rest are
`skipped`. `hint` is set on a failed check.

```json
{"success": false,
 "message": "Host 10.0.0.5 resolves to a non-public address. To allow it, an admin can add the address or its network to FLOWMINER_CONNECTOR_ALLOWED_NETWORKS.",
 "checks": [
  {"id": "reach", "label": "Reach the server", "status": "failed", "message": "…",
   "hint": "The server is on a private address FlowMiner isn't allowed to reach yet. Ask your admin to add it to FLOWMINER_CONNECTOR_ALLOWED_NETWORKS."},
  {"id": "sign_in", "label": "Sign in", "status": "skipped", "message": "Skipped until the step above passes.", "hint": null},
  {"id": "read", "label": "Read permission", "status": "skipped", "message": "…", "hint": null},
  {"id": "sample", "label": "Sample rows", "status": "skipped", "message": "…", "hint": null}]}
```

Passing messages look like "Reached db.example.com in 42 ms.", "Can read 3
tables.", "Read 20 sample rows.". For a private (allowlisted) database the
reach step says "The address is allowed." and sign-in covers the connection.

`POST /{id}/test` runs the same checks on a saved connector and returns the
same body. It also sets the connector `status` to `active` or `error`.

## Private networks

Connectors only reach public addresses unless an admin allows more. A host
that resolves to a private address (10.x, 172.16-31.x, 192.168.x, 127.x and
the like) fails the reach check with "resolves to a non-public address" and a
hint that names `FLOWMINER_CONNECTOR_ALLOWED_NETWORKS`.

To allow it, add the address or its network to that variable in the backend's
`.env`, comma separated, then restart the backend:

```
FLOWMINER_CONNECTOR_ALLOWED_NETWORKS=10.20.0.0/16,192.168.5.10/32
```

The connect screen shows admins the exact entry for the refused address.
Cloud metadata and link-local addresses stay blocked whatever the setting
says. In Docker, `localhost` and `127.0.0.1` are the backend container
itself: a database on the Docker host is reached through
`host.docker.internal` or the host's network address.

## Pick: `POST /discover` and `GET /{id}/schema`

`/discover` takes the same body as `/test-config`.

```json
{"connector_type": "postgresql", "error": null,
 "tables": [{"name": "order_events", "row_count": 48000, "looks_like_event_log": true,
             "columns": [{"name": "order_id", "type": "TEXT"}, {"name": "changed_at", "type": "TIMESTAMP"}]}]}
```

`row_count` is an estimate from the database catalog, or null where it isn't
cheap. When the source can't be read, `tables` is empty and `error` says why
(still HTTP 200). `GET /{id}/schema` returns `tables` in the same shape, plus the flat
`columns` list and `error` it always had.

## Preview and guessed roles: `POST /preview`

```json
{"project_id": "…", "connector_type": "postgresql", "config": {"…": "…"},
 "table": "order_events", "query": null, "limit": 20}
```

Give `table` or `query`. Queries must be one `SELECT` or `WITH` statement;
anything else is a 422. `limit` is 1 to 20. A query may use `:since` (bound to
1970-01-01 in a preview). When the source can't be read (unknown table,
refused address, sign-in failed) the answer is HTTP 200 with empty `rows` and
`columns` and `error` set; on success `error` is null.

```json
{"columns": [{"name": "order_id", "type": "text"}, {"name": "changed_at", "type": "timestamp"}],
 "rows": [["SO-10421", "created", "2026-02-03 08:12:00", "web", null]],
 "row_count": 20,
 "roles": {
   "case": {"column": "order_id", "confidence": 0.95, "level": "high", "reason": "Looks like an id that repeats across rows."},
   "activity": {"column": "status", "confidence": 0.95, "level": "high", "reason": "…"},
   "timestamp": {"column": "changed_at", "confidence": 0.99, "level": "high", "reason": "…"},
   "resource": {"column": "changed_by", "confidence": 0.61, "level": "review", "reason": "Some values look like systems, not people."},
   "cost": {"column": null, "confidence": 0.0, "level": "none", "reason": "No money column found."}},
 "suggested_mapping": {"case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at", "resource_column": "changed_by"}}
```

`level` is `high` (0.8 and up), `review` (0.5 to 0.8), `low` or `none`. Column
`type` is `text`, `number`, `timestamp` or `boolean`.

## Create and edit

`POST ""` takes `{project_id, name, connector_type, config, column_mapping,
schedule}`. The schedule is off unless one is sent. Mapping keys sent inside
`config` (the old wizard did this) are moved to `column_mapping`.

`PATCH /{id}` (`PUT` does the same) changes only the fields sent:

```json
{"name": "Orders DB", "config": {"database": "orders2", "password": "***1234"},
 "column_mapping": {"case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at"},
 "schedule": "daily"}
```

Config is merged into the stored one. A secret left out or sent masked keeps
its stored value, unless the edit changes the server (host, port, database,
URL, account and the like): then every saved secret has to be sent again in
plain text, or the answer is a 422. A key sent as `null` is removed. A new mapping applies to
the connector's event log at once.

When the edit changes what the connector reads (the table, query, object,
endpoint, schema, URL, host or database, or any other key that picks the
rows) or changes the column mapping, the sync cursor is cleared:
`last_sync` goes back to null and `sync_status` to `never_synced`. The next
sync is then a full one that replaces the log instead of appending rows from
a different source to it. A scheduled connector is due at once. Changing a
password, name or schedule keeps the cursor. Schedules: `null` or `"off"`, `hourly`,
`daily`, `weekly`, `30m` or `2h` style intervals, or a five-field cron
expression in UTC. Anything else is a 422. So is a schedule that would run
more often than every 5 minutes (`0m`, `60`, `4m`, `* * * * *`,
`0-4 * * * *`): the detail reads "Scheduled syncs can run at most every 5
minutes. Use 5m or longer."

## Sources list: `GET ?project_id=…`

Each item has the old fields (`status` stays `active|inactive|error`) plus:

```json
{"sync_status": "healthy", "last_sync_at": "2026-12-16T06:00:04Z",
 "next_sync_at": "2026-12-17T06:00:04Z", "last_error": null,
 "event_log_id": "…",
 "event_log": {"id": "…", "name": "Orders database", "total_cases": 9612, "total_events": 47980, "total_activities": 9},
 "current_run": null}
```

`sync_status` is `healthy`, `failing`, `syncing` or `never_synced`.
`next_sync_at` is null with no schedule. While failing it is the next retry:
the scheduler keeps trying a failing connector, once per schedule interval
counted from its last attempt, so one bad hour doesn't stop it for good. A
connector that failed its test before ever syncing, or was never tested
(`inactive`), is not synced on schedule until someone runs it; its
`next_sync_at` is null too.

A scheduled sync retries a fetch twice, waiting in between, when it fails on
something that may pass on its own: a refused or dropped connection, a
timeout, an HTTP 5xx or 429, a database connection lost mid-query. While it
waits the run's `message` reads "The source didn't answer. Trying again (1 of
2)." Config errors, sign-in refusals and other 4xx answers fail at once.
Manual syncs don't retry. `current_run` is the run in
progress, in the shape below. `GET /{id}` returns the same item.

## Sync: `POST /{id}/sync`

Returns a run. With a worker it is queued and comes back at once with HTTP
202. Without a worker (no Redis) it runs in the request and comes back
finished with HTTP 200. If a sync is already running, that run is returned.
A config the network policy refuses is a 400 with `detail`, as before.

```json
{"run_id": "…", "connector_id": "…", "status": "queued", "stage": null, "rows": 0,
 "event_log_id": "…", "message": null, "error": null, "trigger": "manual",
 "created_at": "…", "started_at": null, "finished_at": null}
```

`status`: `queued`, `running`, `succeeded`, `failed`. `stage`: `connecting`,
`fetching`, `building_log`, `computing_stats`, `done`. The design's labels map
as fetching = "Fetching rows", building_log = "Building the event log",
computing_stats = "Finding the process". `rows` counts rows fetched; it grows
during `fetching` for paged sources (REST, Jira, GitHub, Zendesk, Shopify,
Salesforce) and is set once for databases. On success `message` reads like
"Synced 47,980 rows. The log has 9,612 cases and 47,980 events." On failure
`status` is `failed` and `message` and `error` say why.

Poll `GET /{id}/sync-runs/{run_id}`. `GET /{id}/sync-runs?limit=10` lists runs
newest first.

Every sync refreshes the connector's one event log, whose id never changes. A
full sync replaces its rows. An incremental sync (sources that support it,
after the first sync) appends the new rows, leaving out any new row that
matches a row already in the log in every column. Rows already in the log, and
rows within one batch, are never dropped. When an incremental sync finds nothing
new (Shopify's "No orders found ... since ...", a query with no rows after
`:since`) the run succeeds with `rows: 0` and a message starting "Added 0 new
rows", the log is left as it was, and the schedule carries on. An empty
result on a full sync is still a failure. Analysis caches for the log are cleared and its
counts recomputed.

## Config fixes

- Salesforce accepts `sobject` for `object_type`, and `username`, `password`
  and optional `security_token` (with `client_id` and `client_secret`). The
  default object is Opportunity.
- REST `headers` may be an object or a JSON string.
- ServiceNow accepts `max_records` for `limit`.
- Database queries use `:since` for the last sync time (not `{{last_sync}}`).
