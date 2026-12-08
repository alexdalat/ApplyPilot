"""Parsing the Gmail MCP server's plain-text tool replies."""

import pytest

from applypilot.tracking.gmail_client import (
    GmailToolError,
    _normalize_email,
    _parse_read_result,
    _parse_search_results,
)

# The pinned server turns every tool exception into this text reply.
EXPIRED_TOKEN_REPLY = "Error: invalid_grant"


def test_search_error_reply_raises():
    with pytest.raises(GmailToolError, match="invalid_grant"):
        _parse_search_results(EXPIRED_TOKEN_REPLY)


def test_read_error_reply_raises():
    with pytest.raises(GmailToolError, match="invalid_grant"):
        _parse_read_result(EXPIRED_TOKEN_REPLY, "19c9c2fc461f421f")


def test_empty_search_reply_is_no_emails():
    assert _parse_search_results("") == []


def test_normalized_date_is_utc_iso():
    raw = {"id": "19c9c2fc461f421f", "date": "Mon, 23 Nov 2025 10:00:00 +0000 (UTC)"}
    assert _normalize_email(raw)["date"] == "2025-11-23T10:00:00+00:00"


def test_normalized_date_converts_offset_to_utc():
    raw = {"id": "19c9c2fc461f421f", "date": "Thu, 26 Feb 2026 23:01:41 -0800"}
    assert _normalize_email(raw)["date"] == "2026-02-27T07:01:41+00:00"


def test_unparseable_date_raises():
    with pytest.raises(ValueError):
        _normalize_email({"id": "19c9c2fc461f421f", "date": "sometime last week"})


def test_missing_date_raises():
    with pytest.raises(ValueError):
        _normalize_email({"id": "19c9c2fc461f421f", "date": ""})


class _RecordingSession:
    """Stands in for the Gmail MCP session; records each tool call that reaches it."""

    def __init__(self):
        self.calls: list[str] = []

    async def call_tool(self, name, arguments=None):
        self.calls.append(name)
        return type("Result", (), {"content": []})()


# Every tool of @gongrzhe/server-gmail-autoauth-mcp 1.1.11 other than search and read.
NON_READ_TOOLS = (
    "send_email", "draft_email", "modify_email", "delete_email", "list_email_labels",
    "batch_modify_emails", "batch_delete_emails", "create_label", "update_label",
    "delete_label", "get_or_create_label", "create_filter", "list_filters",
    "get_filter", "delete_filter", "create_filter_from_template", "download_attachment",
)


@pytest.mark.parametrize("tool", NON_READ_TOOLS)
def test_tracking_client_refuses_a_non_read_tool(tool):
    import asyncio

    from applypilot.gmail_mcp import GmailToolNotAllowed
    from applypilot.tracking.gmail_client import _call_tool_raw

    session = _RecordingSession()
    with pytest.raises(GmailToolNotAllowed):
        asyncio.run(_call_tool_raw(session, tool, {}))
    assert session.calls == []


@pytest.mark.parametrize("tool", ["search_emails", "read_email"])
def test_tracking_client_calls_a_read_tool(tool):
    import asyncio

    from applypilot.tracking.gmail_client import _call_tool_raw

    session = _RecordingSession()
    asyncio.run(_call_tool_raw(session, tool, {}))
    assert session.calls == [tool]
