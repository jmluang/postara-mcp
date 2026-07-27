"""Entry point for the ``postara-mcp`` console script.

Runs a stdio MCP server that exposes Postara mailbox tools. Configure it with
the POSTARA_BASE_URL and POSTARA_API_KEY environment variables.
"""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager

from postara_mcp.client import PostaraClient, PostaraConfigError
from postara_mcp.tools import build_mcp, clear_client, set_client


def server_with_client(client: PostaraClient):
    """Build a server whose lifespan owns the HTTP client."""

    @asynccontextmanager
    async def lifespan(_server):
        set_client(client)
        try:
            yield {}
        finally:
            clear_client(client)
            await client.aclose()

    return build_mcp(lifespan=lifespan)


def main() -> None:
    try:
        client = PostaraClient.from_env()
    except PostaraConfigError as exc:
        print(f"postara-mcp: {exc}", file=sys.stderr)
        sys.exit(1)

    server_with_client(client).run()  # stdio transport


if __name__ == "__main__":
    main()
