"""HTTP client that wraps the Postara REST API for the MCP server.

The MCP server is a thin client: it holds a base URL and an API key, and calls
a running Postara instance over HTTP. The same client works against a
self-hosted deployment or the hosted service.
"""

from __future__ import annotations

import ipaddress
from importlib.metadata import PackageNotFoundError, version
import os
from typing import Any
from urllib.parse import urlsplit

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:18080"


def _user_agent() -> str:
    try:
        package_version = version("postara-mcp")
    except PackageNotFoundError:
        package_version = "development"
    return f"postara-mcp/{package_version}"


class PostaraConfigError(RuntimeError):
    """Raised when required MCP server configuration is missing."""


class PostaraMCPError(RuntimeError):
    """A structured Postara request failure with an agent-safe message."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.details = details or {}
        self.request_id = request_id
        super().__init__(message)


def _safe_error(response: httpx.Response) -> PostaraMCPError:
    """Turn a Postara error response into a structured failure, without secrets."""
    try:
        body = response.json()
    except ValueError:
        return PostaraMCPError(
            f"Postara request failed (HTTP {response.status_code}).",
            status_code=response.status_code,
            request_id=response.headers.get("X-Request-Id"),
        )
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        code = str(error.get("code") or "error")
        raw_message = error.get("message")
        message = raw_message.strip() if isinstance(raw_message, str) else ""
        details = error.get("details") if isinstance(error.get("details"), dict) else {}
        request_id = error.get("request_id")
        request_id = request_id if isinstance(request_id, str) else response.headers.get("X-Request-Id")
        fields = details.get("fields")
        field_names = []
        if isinstance(fields, list):
            for field in fields:
                if isinstance(field, str):
                    field_names.append(field)
                elif isinstance(field, dict) and isinstance(field.get("field"), str):
                    field_names.append(field["field"])
        readable = f"{message or 'Postara request failed.'} [{code}]"
        if field_names:
            readable += f" Fields: {', '.join(field_names)}."
        if request_id:
            readable += f" Request ID: {request_id}."
        return PostaraMCPError(
            readable,
            status_code=response.status_code,
            code=code,
            details=details,
            request_id=request_id,
        )
    return PostaraMCPError(
        f"Postara request failed (HTTP {response.status_code}).",
        status_code=response.status_code,
        request_id=response.headers.get("X-Request-Id"),
    )


def _is_loopback_host(host: str) -> bool:
    normalized = host.rstrip(".").lower()
    if normalized == "localhost" or normalized.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _validate_base_url(base_url: str) -> str:
    normalized = base_url.strip().rstrip("/")
    try:
        parsed = urlsplit(normalized)
        port = parsed.port
    except ValueError as exc:
        raise PostaraConfigError("POSTARA_BASE_URL is not a valid URL.") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise PostaraConfigError("POSTARA_BASE_URL must be an absolute HTTP or HTTPS URL.")
    if parsed.username or parsed.password:
        raise PostaraConfigError("POSTARA_BASE_URL must not contain credentials.")
    if parsed.query or parsed.fragment:
        raise PostaraConfigError("POSTARA_BASE_URL must not contain a query string or fragment.")
    if parsed.path not in {"", "/"}:
        raise PostaraConfigError("POSTARA_BASE_URL must not contain a path.")
    if parsed.scheme == "http" and not _is_loopback_host(parsed.hostname):
        raise PostaraConfigError(
            "POSTARA_BASE_URL must use HTTPS unless it points to a local loopback address."
        )
    if port is not None and not 1 <= port <= 65535:
        raise PostaraConfigError("POSTARA_BASE_URL contains an invalid port.")
    return normalized


class PostaraClient:
    """Async client over the Postara mailbox REST API."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.BaseTransport | httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise PostaraConfigError("POSTARA_API_KEY must not be empty.")
        self.base_url = _validate_base_url(base_url)
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "X-Api-Key": api_key.strip(),
                "User-Agent": _user_agent(),
            },
            transport=transport,
            timeout=30.0,
        )

    @classmethod
    def from_env(cls) -> "PostaraClient":
        """Build a client from POSTARA_BASE_URL / POSTARA_API_KEY."""
        api_key = os.environ.get("POSTARA_API_KEY")
        if not api_key:
            raise PostaraConfigError(
                "POSTARA_API_KEY is required. Create a scoped API key in Postara "
                "and set it in the environment."
            )
        base_url = os.environ.get("POSTARA_BASE_URL", DEFAULT_BASE_URL)
        return cls(base_url, api_key)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
    ) -> dict:
        try:
            response = await self._client.request(method, path, params=params, json=json)
        except httpx.TimeoutException as exc:
            raise PostaraMCPError(
                "The Postara request timed out after 30 seconds.",
                code="request_timeout",
            ) from exc
        except httpx.RequestError as exc:
            raise PostaraMCPError(
                f"Could not reach Postara at {self.base_url}.",
                code="connection_failed",
            ) from exc
        if response.status_code >= 400:
            raise _safe_error(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise PostaraMCPError(
                f"Postara returned invalid JSON (HTTP {response.status_code}).",
                status_code=response.status_code,
                code="invalid_response",
            ) from exc
        if not isinstance(payload, dict):
            raise PostaraMCPError(
                f"Postara returned an unexpected JSON value (HTTP {response.status_code}).",
                status_code=response.status_code,
                code="invalid_response",
            )
        return payload

    async def list_mailboxes(self) -> dict:
        return await self._request("GET", "/mailboxes")

    async def list_folders(self, mailbox: str) -> dict:
        return await self._request("GET", f"/mailboxes/{mailbox}/folders")

    async def list_messages(self, mailbox: str, **filters: object) -> dict:
        params = {key: value for key, value in filters.items() if value is not None}
        return await self._request("GET", f"/mailboxes/{mailbox}/messages", params=params)

    async def get_message(self, mailbox: str, uid: str, folder: str = "INBOX") -> dict:
        return await self._request(
            "GET", f"/mailboxes/{mailbox}/messages/{uid}", params={"folder": folder}
        )

    async def mark_message_seen(
        self, mailbox: str, uid: str, seen: bool = True, folder: str = "INBOX"
    ) -> dict:
        return await self._request(
            "POST",
            f"/mailboxes/{mailbox}/messages/{uid}/seen",
            params={"folder": folder},
            json={"seen": seen},
        )
