import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


class PostaraHandler(BaseHTTPRequestHandler):
    api_key = None

    def do_GET(self):
        if self.path != "/mailboxes":
            self.send_error(404)
            return
        type(self).api_key = self.headers.get("X-Api-Key")
        payload = json.dumps(
            {
                "mailboxes": [
                    {
                        "name": "work",
                        "api_path": "/mailboxes/work",
                        "health": {"status": "ok"},
                    }
                ]
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):
        return


def test_stdio_server_initializes_and_calls_a_structured_tool():
    http_server = ThreadingHTTPServer(("127.0.0.1", 0), PostaraHandler)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()

    async def scenario():
        env = dict(os.environ)
        env.update(
            {
                "POSTARA_API_KEY": "pst_live_stdio_test",
                "POSTARA_BASE_URL": f"http://127.0.0.1:{http_server.server_port}",
                "PYTHONPATH": str(ROOT / "src"),
            }
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "postara_mcp.server"],
            cwd=ROOT,
            env=env,
        )
        async with (
            stdio_client(parameters) as (read_stream, write_stream),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            tools = await session.list_tools()
            result = await session.call_tool("list_mailboxes")
        return tools, result

    try:
        tools, result = asyncio.run(scenario())
    finally:
        http_server.shutdown()
        http_server.server_close()
        thread.join(timeout=2)

    assert "list_mailboxes" in {tool.name for tool in tools.tools}
    assert result.isError is False
    assert result.structuredContent["mailboxes"][0]["name"] == "work"
    assert PostaraHandler.api_key == "pst_live_stdio_test"
