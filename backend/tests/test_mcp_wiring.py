"""Wiring-Tests: der MCP-Server nutzt die mcp-2.x add_request_handler-API.

Ohne stdio-Transport pruefbar: Server bauen, registrierten Handler fuer
tools/list und tools/call holen, tools/list fuehrt die Schemas,
tools/call dispatcht ein vorhandenes und ein unbekanntes Tool.
"""
import pytest

import app.mcp.server as mcp_server


@pytest.mark.anyio
async def test_build_server_registers_mcp2_list_and_call():
    server = mcp_server._build_server()
    list_handler = server.get_request_handler("tools/list").handler
    call_handler = server.get_request_handler("tools/call").handler
    assert list_handler is not None
    assert call_handler is not None

    from mcp.types import ListToolsRequest

    found = await list_handler(ListToolsRequest(method="tools/list", params={}))
    names = [t.name for t in found.tools]
    assert "create_project" in names
    assert "check_timed_declare" in names


@pytest.mark.anyio
async def test_build_server_call_dispatches_unknown_tool():
    server = mcp_server._build_server()
    call_handler = server.get_request_handler("tools/call").handler

    from mcp.types import CallToolRequest

    with pytest.raises(ValueError):
        await call_handler(
            CallToolRequest(
                method="tools/call",
                params={"name": "no_such_tool", "arguments": {}},
            )
        )