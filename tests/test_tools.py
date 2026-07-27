import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from postara_mcp.client import PostaraClient, PostaraMCPError
from postara_mcp.tools import (
    build_mcp,
    get_message,
    list_mailboxes,
    list_messages,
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
    return PostaraClient(
        "https://postara.test", "pst_live_test", transport=httpx.MockTransport(handler)
    )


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
    assert (
        by_name["get_message"].inputSchema["properties"]["body_format"]["default"]
        == "readable"
    )
    assert by_name["list_messages"].inputSchema["properties"]["limit"]["maximum"] == 200
    assert (
        by_name["list_messages"].inputSchema["properties"]["since"]["anyOf"][0][
            "format"
        ]
        == "date-time"
    )
    assert by_name["list_folders"].inputSchema["properties"]["mailbox"]["pattern"] == (
        "^[A-Za-z0-9-]+$"
    )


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
            404,
            json={
                "error": {"code": "message_not_found", "message": "Message not found."}
            },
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


def test_list_messages_serializes_datetime_filters_as_iso_8601():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["params"] = dict(request.url.params)
        return httpx.Response(
            200,
            json={
                "mailbox_name": "work",
                "folder": "INBOX",
                "messages": [],
                "next_cursor": None,
            },
        )

    client = client_with(handler)
    set_client(client)

    async def body():
        try:
            return await list_messages(
                "work",
                since=datetime(2026, 7, 27, 8, 30, tzinfo=timezone.utc),
                before=datetime(2026, 7, 28, 8, 30),
            )
        finally:
            await client.aclose()

    asyncio.run(body())

    assert captured["params"]["since"] == "2026-07-27T08:30:00+00:00"
    assert captured["params"]["before"] == "2026-07-28T08:30:00"


def test_get_message_defaults_to_bounded_readable_text_with_image_markers():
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
                    "html": (
                        "<img srcset='https://tracker.example/pixel 1x'><b>hello</b>"
                    ),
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

    assert data.message.text == "[Image] hello"
    assert data.message.html is None
    assert data.message.body_format == "readable"
    assert data.message.available_body_formats == ["readable", "text", "html"]
    assert data.message.body_characters["readable"] == len("[Image] hello")
    assert data.message.body_characters["html"] > 0
    assert data.message.text_source == "html"
    assert data.message.image_count == 1
    assert data.message.remote_image_count == 1
    assert data.message.blocked_remote_images is True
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
    assert data.message.body_characters == {
        "readable": 700,
        "text": 700,
        "html": 700,
    }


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
                    "html": (
                        "<style>.hidden { display: none }</style>"
                        "<p>只有 <img src='cid:logo' alt='公司标志'> HTML 正文</p>"
                    ),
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

    assert data.message.text == "只有 [Image: 公司标志] HTML 正文"
    assert data.message.html is None
    assert data.message.available_body_formats == ["readable", "html"]
    assert data.message.body_characters["html"] > 0
    assert data.message.text_source == "html"
    assert data.message.image_count == 1
    assert data.message.remote_image_count == 0
    assert data.message.blocked_remote_images is False
    assert data.message.attachments[0]["filename"] == "说明书.pdf"


def test_get_message_readable_falls_back_to_plain_text_when_html_has_no_content():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {
                    "uid": "123",
                    "seen": False,
                    "attachments": [],
                    "text": "plain fallback",
                    "html": "<style>body { color: red }</style>",
                }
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

    assert data.message.text == "plain fallback"
    assert data.message.text_source == "plain"
    assert data.message.image_count == 0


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
