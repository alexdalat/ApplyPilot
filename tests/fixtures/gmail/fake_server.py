"""A stdio MCP server that answers every tool call with $FAKE_GMAIL_REPLY, as the Gmail server words an error."""

import asyncio
import os

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server


async def main() -> None:
    async def list_tools(ctx, params) -> types.ListToolsResult:
        schema = {"type": "object"}
        return types.ListToolsResult(tools=[types.Tool(name=n, inputSchema=schema)
                                            for n in ("search_emails", "read_email")])

    async def call_tool(ctx, params) -> types.CallToolResult:
        return types.CallToolResult(content=[types.TextContent(type="text", text=os.environ["FAKE_GMAIL_REPLY"])])

    server = Server("fake-gmail", on_list_tools=list_tools, on_call_tool=call_tool)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


asyncio.run(main())
