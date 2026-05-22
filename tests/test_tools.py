import asyncio

import httpx
import pytest

from postara_mcp.client import PostaraClient, PostaraMCPError
from postara_mcp.tools import build_mcp, get_message, list_mailboxes, set_client

EXPECTED_TOOLS = {
    "list_mailboxes",
    "list_folders",
    "list_messages",
    "get_message",
    "mark_message_seen",
}


def client_with(handler) -> PostaraClient:
    return PostaraClient("http://postara.test", "pst_live_test", transport=httpx.MockTransport(handler))


def test_build_mcp_registers_all_tools():
    mcp = build_mcp()

    tools = asyncio.run(mcp.list_tools())

    assert {tool.name for tool in tools} == EXPECTED_TOOLS


def test_tool_calls_through_to_postara():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"mailboxes": [{"name": "work"}]})

    client = client_with(handler)
    set_client(client)

    async def body():
        try:
            return await list_mailboxes()
        finally:
            await client.aclose()

    data = asyncio.run(body())

    assert data["mailboxes"][0]["name"] == "work"


def test_tool_propagates_readable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, json={"error": {"code": "message_not_found", "message": "Message not found."}}
        )

    client = client_with(handler)
    set_client(client)

    async def body():
        try:
            return await get_message("work", "999")
        finally:
            await client.aclose()

    with pytest.raises(PostaraMCPError):
        asyncio.run(body())
