"""Stands in for @gongrzhe/server-gmail-autoauth-mcp: same tool names, and every call is recorded.

Each tool call appends its name to the file named by FAKE_GMAIL_CALLS_ENV, so a
test can see which tools reached the server, the side effect a real send would have.
"""
import asyncio
import os

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

FAKE_GMAIL_CALLS_ENV = "FAKE_GMAIL_CALLS"

# Every tool name in dist/index.js of @gongrzhe/server-gmail-autoauth-mcp 1.1.11,
# the version launcher and tracking pin.
SERVER_TOOLS = (
    "send_email", "draft_email", "read_email", "search_emails", "modify_email",
    "delete_email", "list_email_labels", "batch_modify_emails", "batch_delete_emails",
    "create_label", "update_label", "delete_label", "get_or_create_label",
    "create_filter", "list_filters", "get_filter", "delete_filter",
    "create_filter_from_template", "download_attachment",
)


async def _list_tools(ctx, params) -> types.ListToolsResult:
    return types.ListToolsResult(tools=[
        types.Tool(name=name, input_schema={"type": "object"}) for name in SERVER_TOOLS
    ])


async def _call_tool(ctx, params) -> types.CallToolResult:
    with open(os.environ[FAKE_GMAIL_CALLS_ENV], "a", encoding="utf-8") as calls:
        calls.write(params.name + "\n")
    return types.CallToolResult(content=[types.TextContent(text=f"{params.name} done")])


async def main() -> None:
    server = Server("fake-gmail", on_list_tools=_list_tools, on_call_tool=_call_tool)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
