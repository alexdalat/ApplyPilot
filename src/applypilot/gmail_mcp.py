"""Gmail MCP access, limited to reading: ApplyPilot never sends, drafts, replies to or forwards mail.

Run as `python -m applypilot.gmail_mcp` this module is the stdio MCP server the
apply agents get as `gmail`: it starts the Gmail server and passes on only the
tools in READ_TOOLS, so a tool the Gmail server adds later stays out too.
"""
import asyncio
import os
import sys
from pathlib import Path

GMAIL_MCP_DIR = Path.home() / ".gmail-mcp"
# Pinned: this package holds the Gmail OAuth tokens. 1.1.11 verified
# byte-identical to the registry tarball 2026-06-10; bump only after
# checking the release (age + tarball diff).
GMAIL_MCP_PACKAGE = "@gongrzhe/server-gmail-autoauth-mcp@1.1.11"
READ_TOOLS = frozenset({"search_emails", "read_email"})
PROXY_NAME = "gmail-read-only"


class GmailToolNotAllowed(PermissionError):
    """A Gmail tool outside the read allowlist was requested."""


def require_read_tool(tool_name: str) -> None:
    if tool_name not in READ_TOOLS:
        raise GmailToolNotAllowed(
            f"Gmail tool {tool_name!r} refused: ApplyPilot only calls {sorted(READ_TOOLS)}"
        )


def server_parameters():
    """How to start the Gmail MCP server itself."""
    from mcp import StdioServerParameters

    return StdioServerParameters(
        command="npx",
        args=["-y", GMAIL_MCP_PACKAGE],
        env={**os.environ, "GMAIL_MCP_DIR": str(GMAIL_MCP_DIR)},
    )


def read_only_server_config() -> dict:
    """MCP config entry for an agent's Gmail server: this module, which forwards reads only."""
    return {"command": sys.executable, "args": ["-m", __name__]}


async def serve_read_only() -> None:
    from mcp import ClientSession, types
    from mcp.client.stdio import stdio_client
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    async with stdio_client(server_parameters()) as (read, write), \
            ClientSession(read, write) as gmail:
        await gmail.initialize()

        async def list_tools(ctx, params) -> types.ListToolsResult:
            listed = await gmail.list_tools()
            return types.ListToolsResult(tools=[t for t in listed.tools if t.name in READ_TOOLS])

        async def call_tool(ctx, params) -> types.CallToolResult:
            require_read_tool(params.name)
            return await gmail.call_tool(params.name, params.arguments)

        server = Server(PROXY_NAME, on_list_tools=list_tools, on_call_tool=call_tool)
        async with stdio_server() as (server_read, server_write):
            await server.run(server_read, server_write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(serve_read_only())
