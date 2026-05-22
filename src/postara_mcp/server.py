"""Entry point for the ``postara-mcp`` console script.

Runs a stdio MCP server that exposes Postara mailbox tools. Configure it with
the POSTARA_BASE_URL and POSTARA_API_KEY environment variables.
"""

from __future__ import annotations

import sys

from postara_mcp.client import PostaraClient, PostaraConfigError
from postara_mcp.tools import build_mcp, set_client


def main() -> None:
    try:
        client = PostaraClient.from_env()
    except PostaraConfigError as exc:
        print(f"postara-mcp: {exc}", file=sys.stderr)
        sys.exit(1)

    set_client(client)
    build_mcp().run()  # stdio transport


if __name__ == "__main__":
    main()
