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
