"""Wiring-Tests: der MCP-Server nutzt die mcp-2.x constructor-handler-API.

Ohne stdio-Transport pruefbar: Server bauen, registrierten Handler fuer
tools/list und tools/call holen, tools/list fuehrt die Schemas,
tools/call dispatcht ein vorhandenes und ein unbekanntes Tool. Die
Handler folgen der mcp-2.x-Signatur (ctx, params) mit params vom Typ
PaginatedRequestParams bzw. CallToolRequestParams.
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

    from mcp.types import PaginatedRequestParams

    found = await list_handler(None, PaginatedRequestParams())
    names = [t.name for t in found.tools]
    assert "create_project" in names
    assert "check_timed_declare" in names
    assert len(names) >= 30


@pytest.mark.anyio
async def test_build_server_call_dispatches_unknown_tool():
    server = mcp_server._build_server()
    call_handler = server.get_request_handler("tools/call").handler

    from mcp.types import CallToolRequestParams

    with pytest.raises(ValueError):
        await call_handler(
            None,
            CallToolRequestParams(name="no_such_tool", arguments={}),
        )