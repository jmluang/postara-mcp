import asyncio
import json

import httpx
import pytest

from postara_mcp.client import PostaraClient, PostaraMCPError

API_KEY = "pst_live_test"


def client_with(handler) -> PostaraClient:
    return PostaraClient("http://postara.test", API_KEY, transport=httpx.MockTransport(handler))


def run(client: PostaraClient, coro_factory):
    async def body():
        try:
            return await coro_factory(client)
        finally:
            await client.aclose()

    return asyncio.run(body())


def ok(payload: dict) -> httpx.Response:
    return httpx.Response(200, json=payload)


def err(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message}})


def test_list_mailboxes_sends_key_and_returns_payload():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["key"] = request.headers.get("X-Api-Key")
        return ok({"mailboxes": [{"name": "work", "health": {"status": "ok"}}]})

    data = run(client_with(handler), lambda c: c.list_mailboxes())

    assert captured["path"] == "/mailboxes"
    assert captured["key"] == API_KEY
    assert data["mailboxes"][0]["name"] == "work"


def test_list_folders_targets_the_mailbox():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/mailboxes/work/folders"
        return ok({"folders": [{"native_name": "INBOX"}]})

    data = run(client_with(handler), lambda c: c.list_folders("work"))

    assert data["folders"][0]["native_name"] == "INBOX"


def test_list_messages_passes_filters_and_drops_none():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["params"] = dict(request.url.params)
        return ok({"messages": [], "next_cursor": None})

    run(client_with(handler), lambda c: c.list_messages("work", limit=5, unread_only=True, since=None))

    assert captured["params"]["limit"] == "5"
    assert captured["params"]["unread_only"] == "true"
    assert "since" not in captured["params"]


def test_get_message_includes_folder_query():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/mailboxes/work/messages/123"
        assert request.url.params["folder"] == "INBOX"
        return ok({"message": {"uid": "123", "text": "hi"}})

    data = run(client_with(handler), lambda c: c.get_message("work", "123"))

    assert data["message"]["text"] == "hi"


def test_mark_message_seen_posts_seen_body():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["body"] = json.loads(request.content)
        return ok({"uid": "123", "seen": True})

    data = run(client_with(handler), lambda c: c.mark_message_seen("work", "123", seen=True))

    assert captured["method"] == "POST"
    assert captured["body"] == {"seen": True}
    assert data["seen"] is True


def test_error_response_becomes_readable_postara_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return err(404, "message_not_found", "Message not found.")

    with pytest.raises(PostaraMCPError) as exc:
        run(client_with(handler), lambda c: c.get_message("work", "999"))

    message = str(exc.value)
    assert "message_not_found" in message
    assert "Message not found." in message


def test_network_failure_becomes_readable_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(PostaraMCPError) as exc:
        run(client_with(handler), lambda c: c.list_mailboxes())

    assert "Could not reach Postara" in str(exc.value)
