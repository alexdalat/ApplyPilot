"""Stands in for @gongrzhe/server-gmail-autoauth-mcp: same tool names, and every call is recorded.

Each tool call appends its name to the file named by FAKE_GMAIL_CALLS_ENV, so a
test can see which tools reached the server, the side effect a real send would have.

When FAKE_GMAIL_MAILBOX_ENV names a JSON mailbox file, search_emails, read_email
and modify_email answer from it in the real server's text formats (dist/index.js
of 1.1.11), and modify_email changes the labels of one message, as
gmail.users.messages.modify does, then writes the mailbox back. Mailbox shape:
{"messages": [{"id", "threadId", "subject", "from", "date", "body", "labelIds"}],
 "modify_errors": {message id: error message}}.
"""
import asyncio
import json
import os

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

FAKE_GMAIL_CALLS_ENV = "FAKE_GMAIL_CALLS"
FAKE_GMAIL_MAILBOX_ENV = "FAKE_GMAIL_MAILBOX"

# Every tool name in dist/index.js of @gongrzhe/server-gmail-autoauth-mcp 1.1.11,
# the version launcher and tracking pin.
SERVER_TOOLS = (
    "send_email", "draft_email", "read_email", "search_emails", "modify_email",
    "delete_email", "list_email_labels", "batch_modify_emails", "batch_delete_emails",
    "create_label", "update_label", "delete_label", "get_or_create_label",
    "create_filter", "list_filters", "get_filter", "delete_filter",
    "create_filter_from_template", "download_attachment",
)


def _search(mailbox: dict, args: dict) -> str:
    return "\n".join(
        f"ID: {m['id']}\nSubject: {m['subject']}\nFrom: {m['from']}\nDate: {m['date']}\n"
        for m in mailbox["messages"]
    )


def _message(mailbox: dict, message_id: str) -> dict:
    for message in mailbox["messages"]:
        if message["id"] == message_id:
            return message
    raise LookupError("Requested entity was not found.")


def _read(mailbox: dict, args: dict) -> str:
    m = _message(mailbox, args["messageId"])
    return (f"Thread ID: {m['threadId']}\nSubject: {m['subject']}\nFrom: {m['from']}\n"
            f"To: me@example.com\nDate: {m['date']}\n\n{m['body']}")


def _modify(mailbox: dict, args: dict) -> str:
    message_id = args["messageId"]
    if message_id in mailbox.get("modify_errors", {}):
        raise RuntimeError(mailbox["modify_errors"][message_id])
    message = _message(mailbox, message_id)
    added = args.get("addLabelIds") or args.get("labelIds") or []
    removed = args.get("removeLabelIds") or []
    message["labelIds"] = [label for label in message["labelIds"] if label not in removed]
    message["labelIds"] += [label for label in added if label not in message["labelIds"]]
    return f"Email {message_id} labels updated successfully"


MAILBOX_TOOLS = {"search_emails": _search, "read_email": _read, "modify_email": _modify}


def _mailbox_reply(path: str, name: str, args: dict) -> str:
    with open(path, encoding="utf-8") as f:
        mailbox = json.load(f)
    try:
        text = MAILBOX_TOOLS[name](mailbox, args)
    except Exception as e:  # the real server turns every tool exception into this reply
        return f"Error: {e}"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(mailbox, f)
    return text


async def _list_tools(ctx, params) -> types.ListToolsResult:
    return types.ListToolsResult(tools=[
        types.Tool(name=name, input_schema={"type": "object"}) for name in SERVER_TOOLS
    ])


async def _call_tool(ctx, params) -> types.CallToolResult:
    with open(os.environ[FAKE_GMAIL_CALLS_ENV], "a", encoding="utf-8") as calls:
        calls.write(params.name + "\n")
    mailbox = os.environ.get(FAKE_GMAIL_MAILBOX_ENV)
    if mailbox and params.name in MAILBOX_TOOLS:
        text = _mailbox_reply(mailbox, params.name, params.arguments or {})
    else:
        text = f"{params.name} done"
    return types.CallToolResult(content=[types.TextContent(text=text)])


async def main() -> None:
    server = Server("fake-gmail", on_list_tools=_list_tools, on_call_tool=_call_tool)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
