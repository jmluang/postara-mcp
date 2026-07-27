import asyncio

import httpx
import pytest

from postara_mcp.client import PostaraClient, PostaraMCPError
from postara_mcp.tools import (
    build_mcp,
    get_message,
    list_mailboxes,
    set_client,
)

EXPECTED_TOOLS = {
    "list_mailboxes",
    "list_folders",
    "list_messages",
    "get_message",
    "mark_message_seen",
}


def client_with(handler) -> PostaraClient:
    return PostaraClient("https://postara.test", "pst_live_test", transport=httpx.MockTransport(handler))


def test_build_mcp_registers_all_tools():
    mcp = build_mcp()

    tools = asyncio.run(mcp.list_tools())

    assert {tool.name for tool in tools} == EXPECTED_TOOLS
    by_name = {tool.name: tool for tool in tools}
    for name in EXPECTED_TOOLS - {"mark_message_seen"}:
        assert by_name[name].annotations.readOnlyHint is True
        assert by_name[name].annotations.idempotentHint is True
        assert by_name[name].outputSchema["type"] == "object"
    assert by_name["mark_message_seen"].annotations.readOnlyHint is False
    assert by_name["mark_message_seen"].annotations.idempotentHint is True
    assert by_name["get_message"].inputSchema["properties"]["body_format"]["default"] == "text"
    assert by_name["list_messages"].inputSchema["properties"]["limit"]["maximum"] == 200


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

    assert data.mailboxes[0].name == "work"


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


def test_get_message_defaults_to_bounded_plain_text():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "mailbox_id": 1,
                "mailbox_name": "work",
                "message": {
                    "uid": "123",
                    "subject": "Untrusted subject",
                    "from_address": "sender@example.com",
                    "date": None,
                    "seen": False,
                    "attachments": [],
                    "text": "hello",
                    "html": "<img src='https://tracker.example/pixel'><b>hello</b>",
                },
            },
        )

    client = client_with(handler)
    set_client(client)

    async def body():
        try:
            return await get_message("work", "123")
        finally:
            await client.aclose()

    data = asyncio.run(body())

    assert data.message.text == "hello"
    assert data.message.html is None
    assert data.message.body_format == "text"
    assert data.message.available_body_formats == ["text", "html"]
    assert data.message.body_characters["html"] > 0
    assert data.message.content_truncated is False
    assert data.message.untrusted_content is True


def test_get_message_honors_total_body_budget_for_both_formats():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {
                    "uid": "123",
                    "seen": True,
                    "attachments": [],
                    "text": "t" * 700,
                    "html": "h" * 700,
                }
            },
        )

    client = client_with(handler)
    set_client(client)

    async def body():
        try:
            return await get_message(
                "work",
                "123",
                body_format="both",
                max_body_chars=1_000,
            )
        finally:
            await client.aclose()

    data = asyncio.run(body())

    assert len(data.message.text) == 700
    assert len(data.message.html) == 300
    assert data.message.content_truncated is True
    assert data.message.body_characters == {"text": 700, "html": 700}


def test_get_message_reports_html_only_body_without_returning_it_by_default():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {
                    "uid": "仅HTML",
                    "subject": "你好 🌏",
                    "seen": False,
                    "attachments": [{"filename": "说明书.pdf"}],
                    "text": None,
                    "html": "<p>只有 HTML 正文</p>",
                }
            },
        )

    client = client_with(handler)
    set_client(client)

    async def body():
        try:
            return await get_message("work", "仅HTML")
        finally:
            await client.aclose()

    data = asyncio.run(body())

    assert data.message.text is None
    assert data.message.html is None
    assert data.message.available_body_formats == ["html"]
    assert data.message.body_characters["html"] > 0
    assert data.message.attachments[0]["filename"] == "说明书.pdf"


def test_tool_wraps_unexpected_rest_shape():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"mailboxes": [{"id": 1}]})

    client = client_with(handler)
    set_client(client)

    async def body():
        try:
            return await list_mailboxes()
        finally:
            await client.aclose()

    with pytest.raises(PostaraMCPError) as exc:
        asyncio.run(body())

    assert exc.value.code == "invalid_response"
