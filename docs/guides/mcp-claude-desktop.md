# FlowMiner MCP server: Claude Desktop setup

FlowMiner ships a Model Context Protocol (MCP) server, so Claude Desktop,
Cursor, Zed or any other MCP client can query your FlowMiner installation
directly. Ask *"what are the top bottlenecks in the HR onboarding log?"* in
Claude Desktop and it answers with FlowMiner's real numbers, without you
opening the web UI.

## What it exposes

Twenty read-only tools, backed by the same code and access checks as the web
UI:

| Tool | What it returns |
|---|---|
| `list_event_logs` | Logs the user can open (id, name, project, type, cases or objects, events), with a note when several logs share a name. |
| `get_log_summary` | Cases, events, case durations, first and last event, start and end activities, and every activity with its event count. |
| `get_kpis` | Cycle time, SLA breach share for a given SLA, rework share, cost, health score and how it is computed, the latest period against the one before (with dates), and cases completed per day, week or month. |
| `get_bottlenecks` | Each activity's time until the next event in the case, and the slowest transitions between two activities. |
| `get_variants` | The most common paths, with case counts, share of cases and duration. |
| `get_rework` | Activities repeated within a case, and the share of cases with rework. |
| `get_conformance` | Token-replay fitness and precision, and which model the log was checked against. |
| `get_dfg` | The directly-follows graph as JSON, as a Mermaid diagram or as a PNG image. |
| `get_insights` | The automated findings the web UI shows. |
| `compare_logs` | Two logs side by side, and the activities only one of them has. |
| `list_cases` | The slowest, most recent or longest cases, with start, end and duration. |
| `get_case` | Every event of one case, in order. |
| `get_activity` | One activity: volume, time to the next step, what comes before and after it, who does it. |
| `get_resources` | Events and cases per resource. |
| `get_drift` | Change points where the mix of transitions shifts between consecutive windows. |
| `get_root_causes` | Case attributes that go with longer or shorter cases. |
| `get_ocel_summary` | Object types and counts, events and activities of an object-centric (OCEL) log. |
| `list_dashboards` | Dashboards the user can open. |
| `get_dashboard` | Every widget on a dashboard, computed with the dashboard's saved filters. |
| `ask_natural_language` | An open question answered by FlowMiner's AI assistant for one log. Needs an LLM provider configured in FlowMiner. |

None of the tools change any data.

### Filters

`get_log_summary`, `get_kpis`, `get_bottlenecks`, `get_variants`, `get_rework`,
`get_dfg`, `list_cases` and `get_resources` take an optional `filters` object,
so a question like *"the median duration of cases that include Admission IC"*
gets an exact answer:

| Key | Keeps |
|---|---|
| `activities_include` | cases that contain all of these activities |
| `activities_exclude` | cases that contain none of these activities |
| `start_activities`, `end_activities` | cases that start or end with one of these |
| `min_duration_days`, `max_duration_days` | cases within this duration |
| `time_start`, `time_end` | events inside this window (a date without a time zone is read as UTC) |
| `attribute` | cases with an event whose `column` has one of the `values`; `exclude: true` inverts it; use `resource` for the resource column |

An activity name or column that isn't in the log is an error that lists close
matches, never a silently unfiltered result. Filtered results report
`filtered_cases` and `total_cases`.

### Units and conventions

- Durations are seconds in `*_seconds` fields. Headline durations also come as
  a `*_human` string such as `81.7 days`.
- Shares are percentages from 0 to 100 in `*_pct` fields.
- Results are compact JSON, both as text and as MCP `structuredContent`. Every
  tool declares an `outputSchema`.
- Costs are in the log's own units. FlowMiner stores no currency.
- Activity, log and dashboard names are user data. When a name looks like an
  instruction or contains a link, the result carries a `data_warning`, and the
  server's instructions tell the client to quote such names and not act on
  them.
- Results carry a `ui_url` that opens the matching page in the web UI. Set
  `FLOWMINER_PUBLIC_URL` on the backend (for example
  `https://flowminer.example.com`) to make it an absolute link; without it the
  link is a path.

### Pictures in the chat

`get_dfg` takes `format`:

- `json` (the default) returns nodes and edges.
- `mermaid` returns a Mermaid `flowchart`. Clients that render Mermaid show it as
  a diagram; others show readable text.
- `png` returns the process map as an image, rendered with Graphviz on the
  server. Claude passes it to the model, which can describe it.

Ask for a diagram or a picture of the process map and the client picks the
format.

## Set it up with Claude Desktop

The server needs the backend's code, database and upload volume. There are two
ways to start it. Both give Claude Desktop a stdio server; pick by memory.

- **A container of its own (recommended).** `docker compose run --rm` starts a
  one-off container from the backend service: same image, settings and
  volumes, but its own memory limit (the service's `mem_limit`, 3 GiB). A
  heavy chat session can't push the API toward an out-of-memory kill.
- **Inside the API container** with `docker exec`. No extra container, but the
  server shares the API's 3 GiB limit. One server answering questions about a
  1.6-million-event log has used 1.3 to 1.8 GiB, next to the API's own 1 GiB or
  more. Fine for small logs; avoid it for large ones.

1. Pick the FlowMiner user the server should act as. It only returns what that
   user can see in the web UI. The user must exist and be active.

2. Find the backend container's name. With the standard `docker compose`
   setup it is `flowminer-backend-1`; check with `docker ps`.

3. Add one of these to Claude Desktop's config file. On macOS it is
   `~/Library/Application Support/Claude/claude_desktop_config.json`, on
   Windows `%APPDATA%\Claude\claude_desktop_config.json`, on Linux
   `~/.config/Claude/claude_desktop_config.json`.

   A container of its own. Replace `/srv/flowminer` with the folder that holds
   your `docker-compose.yml` and `.env`:

   ```json
   {
     "mcpServers": {
       "flowminer": {
         "command": "docker",
         "args": [
           "compose",
           "--project-directory",
           "/srv/flowminer",
           "run",
           "--rm",
           "--no-deps",
           "-T",
           "-e",
           "FLOWMINER_MCP_USER_EMAIL=you@example.com",
           "backend",
           "python",
           "-m",
           "app.mcp.server"
         ]
       }
     }
   }
   ```

   `-T` turns off the TTY, `--no-deps` uses the database and Redis that are
   already running, and `--rm` removes the container when Claude Desktop
   closes the session. Each session takes about a second longer to start
   than with `docker exec`.

   Inside the API container:

   ```json
   {
     "mcpServers": {
       "flowminer": {
         "command": "docker",
         "args": [
           "exec",
           "-i",
           "-e",
           "FLOWMINER_MCP_USER_EMAIL=you@example.com",
           "flowminer-backend-1",
           "python",
           "-m",
           "app.mcp.server"
         ]
       }
     }
   }
   ```

   Use `-i` and not `-it`. MCP talks JSON over stdin and stdout, and a TTY
   (`-t`) corrupts that stream. Pass the email with `-e` as shown: an `env`
   block in the Claude config sets the variable for the `docker` command on
   your machine, not for the process inside the container.

4. Restart Claude Desktop. **flowminer** should appear in its list of MCP
   servers with twenty tools.

The same command works for any MCP client that launches stdio servers.

### Running it outside Docker

Any machine with the backend's Python environment can run
`python -m app.mcp.server` from the `backend/` directory, given the same
database settings the backend uses (`DATABASE_URL`, `SYNC_DATABASE_URL`,
`FLOWMINER_ENCRYPTION_KEY`, ...) plus `FLOWMINER_MCP_USER_EMAIL`.

## Example prompts

> *"List the event logs FlowMiner knows about."*
> *"How healthy is the farm payments log? Use a 270-day SLA."*
> *"Where do cases wait longest in the order-to-cash log?"*
> *"For farm payment applications that include Abort payment, what is the median duration?"*
> *"Compare the two HR onboarding logs."*
> *"Show me every event of case 3."*
> *"Draw the process map of the TPC-H log as a diagram."*
> *"Show me the numbers on my Ops dashboard."*

## Troubleshooting

**Claude Desktop says the server disconnected right away.** Run the command
yourself to see the error:

```bash
docker exec -i -e FLOWMINER_MCP_USER_EMAIL=you@example.com \
  flowminer-backend-1 python -m app.mcp.server < /dev/null
```

It stops with a clear message when `FLOWMINER_MCP_USER_EMAIL` is missing, the
user doesn't exist, or the user is deactivated.

**"User not found".** The email must match exactly. List users with:

```bash
docker exec flowminer-backend-1 python -m app.cli user list
```

**"No such container".** Use the name `docker ps` shows for the backend.

**Slow answers on large logs.** The first answer about a log is computed the
same way the web UI computes a first visit, so a log that is slow in the web
UI is slow here too. On the 1.6-million-event BPIC 2019 log most tools answer
in 1 to 4 seconds the first time; `get_insights` takes 10 to 15 seconds and
`get_drift` up to 50.

Results are then kept in FlowMiner's shared result cache (Redis) for 12 hours,
for this session and later ones, so the same question answers in
milliseconds. The server also reads what the web UI has already computed for
bottlenecks, variants, rework, insights, statistics, drift, root causes and
the process map, so chat and UI show the same numbers. Cached results are
scoped by role, like the web UI's, and a new column mapping clears them. The
access check runs on every call, cached or not.

Heavy calls run one at a time in each server, so parallel questions about a
large log wait for each other instead of adding up in memory.

**"No LLM provider is configured".** `ask_natural_language` needs an LLM
provider in FlowMiner's settings. The other tools don't.

## Security notes

- The server is meant to run as a subprocess of a trusted client on the same
  host (the standard MCP stdio model). Don't expose it over the network.
- Every call runs as the single user named by `FLOWMINER_MCP_USER_EMAIL` and
  uses the same access checks as the REST API. To serve several users, run one
  server per user.
- Each tool call is logged to the server's stderr with the tool name, the
  user's email and the arguments.
