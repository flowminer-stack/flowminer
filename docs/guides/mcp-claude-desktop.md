# FlowMiner MCP server: Claude Desktop setup

FlowMiner ships a Model Context Protocol (MCP) server, so Claude Desktop,
Cursor, Zed or any other MCP client can query your FlowMiner installation
directly. Ask *"what are the top bottlenecks in the HR onboarding log?"* in
Claude Desktop and it answers with FlowMiner's real numbers, without you
opening the web UI.

## What it exposes

Twelve read-only tools, backed by the same code and access checks as the web
UI:

| Tool | What it returns |
|---|---|
| `list_event_logs` | Logs the user can open (id, name, project, type, cases, events). |
| `get_log_summary` | Cases, events, activities, case durations, first and last event, start and end activities. |
| `get_kpis` | Cycle time, throughput vs the previous period, SLA breach rate, rework rate, cost, health score. |
| `get_bottlenecks` | Activities ranked by waiting time, with average, median and p95 in seconds. |
| `get_variants` | The most common paths, with case counts and share of cases. |
| `get_rework` | Activities repeated within a case, and the share of cases with rework. |
| `get_conformance` | Token-replay fitness and precision, and which model the log was checked against. |
| `get_dfg` | The directly-follows graph: activities and the transitions between them. |
| `get_insights` | The automated findings the web UI shows. |
| `list_dashboards` | Dashboards the user can open. |
| `get_dashboard` | Every widget on a dashboard, computed with the dashboard's saved filters. |
| `ask_natural_language` | An open question answered by FlowMiner's AI assistant for one log. Needs an LLM provider configured in FlowMiner. |

None of the tools change any data.

## Set it up with Claude Desktop

The server runs inside the backend container and talks to its database.
Claude Desktop starts it with `docker exec`.

1. Pick the FlowMiner user the server should act as. It only returns what that
   user can see in the web UI. The user must exist and be active.

2. Find the backend container's name. With the standard `docker compose`
   setup it is `flowminer-backend-1`; check with `docker ps`.

3. Add this to Claude Desktop's config file. On macOS it is
   `~/Library/Application Support/Claude/claude_desktop_config.json`, on
   Windows `%APPDATA%\Claude\claude_desktop_config.json`, on Linux
   `~/.config/Claude/claude_desktop_config.json`.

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
   servers with twelve tools.

The same command works for any MCP client that launches stdio servers.

### Running it outside Docker

Any machine with the backend's Python environment can run
`python -m app.mcp.server` from the `backend/` directory, given the same
database settings the backend uses (`DATABASE_URL`, `SYNC_DATABASE_URL`,
`FLOWMINER_ENCRYPTION_KEY`, ...) plus `FLOWMINER_MCP_USER_EMAIL`.

## Example prompts

> *"List the event logs FlowMiner knows about."*
> *"How healthy is the sepsis log? Use a 3-day SLA."*
> *"What are the top three bottlenecks in the HR onboarding log, and how long do cases wait there?"*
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

**Slow answers on large logs.** Each call computes its result fresh, the same
way the web UI does on a first visit, so a log that is slow in the web UI is
slow over MCP too.

## Security notes

- The server is meant to run as a subprocess of a trusted client on the same
  host (the standard MCP stdio model). Don't expose it over the network.
- Every call runs as the single user named by `FLOWMINER_MCP_USER_EMAIL` and
  uses the same access checks as the REST API. To serve several users, run one
  server per user.
- Each tool call is logged to the server's stderr with the tool name, the
  user's email and the arguments.
