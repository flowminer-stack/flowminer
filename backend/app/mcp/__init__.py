"""FlowMiner MCP server.

Exposes FlowMiner's process-mining results as read-only Model Context
Protocol tools, so MCP clients (Claude Desktop, Cursor, Zed, ...) can query
an installation's event logs and dashboards.

The server reuses the REST API's access checks and mining code; it does not
reimplement any analysis. Every call runs as the user named by
``FLOWMINER_MCP_USER_EMAIL``.

Run it over stdio from the backend container:

    docker exec -i -e FLOWMINER_MCP_USER_EMAIL=you@example.com \
        flowminer-backend-1 python -m app.mcp.server

See ``docs/guides/mcp-claude-desktop.md`` for client configuration.
"""
