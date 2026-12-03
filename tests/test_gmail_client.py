"""Parsing the Gmail MCP server's plain-text tool replies."""

import pytest

from applypilot.tracking.gmail_client import (
    GmailToolError,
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
