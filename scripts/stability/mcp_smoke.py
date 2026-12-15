"""MCP stdio smoke test.

Starts the FlowMiner MCP server over stdio with the official `mcp` client,
lists the tools and calls `list_event_logs`. Exits non-zero if the server
doesn't start, a tool is missing, the call errors, or (with --expect-log)
the named log isn't in the answer.

Inside the backend container, where `mcp` is already installed (CI does this):

    docker compose exec -T backend python - --email you@example.com \\
        --expect-log running-example < scripts/stability/mcp_smoke.py

From the host, against a running stack:

    python scripts/stability/mcp_smoke.py --email you@example.com \\
        --server-cmd "docker exec -i -e FLOWMINER_MCP_USER_EMAIL=you@example.com \\
                      flowminer-backend-1 python -m app.mcp.server"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shlex
import sys
import time

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

EXPECTED_TOOLS = {"list_event_logs", "get_log_summary", "get_kpis", "get_dfg"}


async def run(args: argparse.Namespace) -> int:
    cmd = shlex.split(args.server_cmd)
    env = dict(os.environ)
    env["FLOWMINER_MCP_USER_EMAIL"] = args.email
    params = StdioServerParameters(command=cmd[0], args=cmd[1:], env=env)
    t0 = time.time()
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await asyncio.wait_for(session.initialize(), timeout=args.timeout)
            t_init = time.time() - t0
            tools = await asyncio.wait_for(session.list_tools(), timeout=args.timeout)
            names = {t.name for t in tools.tools}
            missing = EXPECTED_TOOLS - names
            print(f"initialize {t_init:.1f}s, {len(names)} tools")
            if missing:
                print(f"FAIL: missing tools {sorted(missing)}")
                return 1
            res = await asyncio.wait_for(session.call_tool("list_event_logs", {}), timeout=args.timeout)
            text = "".join(c.text for c in res.content if getattr(c, "type", "") == "text")
            print("list_event_logs:", text[:400].replace("\n", " "))
            if getattr(res, "is_error", False) or getattr(res, "isError", False):
                print("FAIL: list_event_logs returned an error")
                return 1
            if args.expect_log and args.expect_log not in text:
                print(f"FAIL: {args.expect_log!r} not in the list_event_logs answer")
                return 1
    print(f"OK in {time.time() - t0:.1f}s")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True, help="FlowMiner user the server acts as")
    ap.add_argument("--server-cmd", default=f"{sys.executable} -m app.mcp.server")
    ap.add_argument("--expect-log", default=None, help="substring that must appear in list_event_logs")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()
    try:
        return asyncio.run(run(args))
    except Exception as exc:  # noqa: BLE001 - a smoke test reports any failure the same way
        # anyio wraps transport errors in exception groups; show the innermost one.
        while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
            exc = exc.exceptions[0]
        print(f"FAIL: {type(exc).__name__}: {json.dumps(str(exc))[:400]}")
        print("The server's own error, if it started, is on stderr above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
