"""Gmail MCP client for fetching application-related emails.

Uses the @gongrzhe/server-gmail-autoauth-mcp package over stdio transport
via the Python `mcp` SDK.

The MCP server returns plain text (not JSON), so we parse structured fields
from the text output.
"""

import asyncio
import json
import logging
import re
from pathlib import Path

from applypilot.gmail_mcp import GMAIL_MCP_DIR, require_read_tool, server_parameters
from applypilot.tracking.dates import to_utc_iso

log = logging.getLogger(__name__)

OAUTH_KEYS_PATH = GMAIL_MCP_DIR / "gcp-oauth.keys.json"
# The editable install runs from the checkout, which holds scripts/ and the venv.
REPO_ROOT = Path(__file__).resolve().parents[3]
# The script imports google_auth_oauthlib, which only the project venv has.
OAUTH_SETUP_COMMAND = f"cd {REPO_ROOT} && .venv/bin/python scripts/gmail_oauth.py"
# Google's token endpoint answers a revoked or expired refresh token with this error code;
# the Gmail server passes it on as "Error: invalid_grant".
EXPIRED_LOGIN_ERROR = "invalid_grant"

# The server catches every tool exception (expired token, missing message)
# and returns it as ordinary text content starting with this prefix.
TOOL_ERROR_PREFIX = "Error:"


class GmailToolError(RuntimeError):
    """The Gmail MCP server answered a tool call with an error reply."""


def session_failure(exc: BaseException) -> BaseException:
    """The error that ended an MCP session.

    The stdio client runs in an anyio task group, which wraps whatever is raised
    inside it in an ExceptionGroup whose message ("unhandled errors in a
    TaskGroup (1 sub-exception)") hides the cause, such as an expired token.
    """
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def login_expired(exc: BaseException) -> bool:
    """True when the error, or any error inside an exception group, is Google refusing the stored login."""
    if isinstance(exc, BaseExceptionGroup):
        return any(login_expired(inner) for inner in exc.exceptions)
    return EXPIRED_LOGIN_ERROR in str(exc)


def check_gmail_setup() -> tuple[bool, str]:
    """Verify Gmail MCP prerequisites are in place.

    Returns:
        (ok, message) — ok is True if setup is valid.
    """
    creds_path = GMAIL_MCP_DIR / "credentials.json"
    if not OAUTH_KEYS_PATH.exists():
        return False, (
            f"Gmail OAuth credentials not found at {OAUTH_KEYS_PATH}\n\n"
            "Setup steps:\n"
            "  1. Go to https://console.cloud.google.com/\n"
            "  2. Create project → Enable Gmail API\n"
            "  3. Create OAuth 2.0 credentials (Desktop app type)\n"
            "  4. Download JSON → save as ~/.gmail-mcp/gcp-oauth.keys.json\n"
            f"  5. Run: {OAUTH_SETUP_COMMAND}"
        )
    if not creds_path.exists():
        return False, (
            f"OAuth token not found at {creds_path}\n"
            f"Run: {OAUTH_SETUP_COMMAND}"
        )
    return True, "Gmail MCP credentials found."


async def _create_mcp_client():
    """Create an MCP client connected to the Gmail server via stdio."""
    from mcp.client.stdio import stdio_client

    return stdio_client(server_parameters())


# The one Gmail write ApplyPilot makes: archive_message removes INBOX from one
# message (gmail.users.messages.modify in the pinned server), nothing else.
ARCHIVE_TOOL = "modify_email"
INBOX_LABEL = "INBOX"
ARCHIVED_REPLY = "Email {message_id} labels updated successfully"
GMAIL_MESSAGE_ID = re.compile(r"[0-9a-f]{1,64}")


async def _call_tool_raw(session, tool_name: str, arguments: dict) -> str:
    """Call a Gmail read tool and return the raw text response; any other tool raises."""
    require_read_tool(tool_name)
    return await _send(session, tool_name, arguments)


async def archive_message(session, message_id: str) -> None:
    """Take one message out of the inbox; its other labels and read state stay."""
    if not GMAIL_MESSAGE_ID.fullmatch(message_id):
        raise ValueError(f"Not a Gmail message id: {message_id!r}")
    text = await _send(session, ARCHIVE_TOOL, {"messageId": message_id, "removeLabelIds": [INBOX_LABEL]})
    if text != ARCHIVED_REPLY.format(message_id=message_id):
        raise GmailToolError(f"{ARCHIVE_TOOL} {message_id}: {text[:200]}")


async def archive_messages(message_ids: list[str]) -> dict[str, str]:
    """Archive each message in one session; returns the failure reason by message id."""
    from mcp import ClientSession

    failures: dict[str, str] = {}
    async with await _create_mcp_client() as (read, write):
        async with ClientSession(read, write) as session:
            await asyncio.wait_for(session.initialize(), timeout=30)
            for message_id in message_ids:
                # One message's failure (deleted mail, a timeout) must not stop the rest;
                # the caller reports each one and the next run retries it.
                try:
                    await archive_message(session, message_id)
                except Exception as e:
                    failures[message_id] = f"{type(e).__name__}: {e}"
    return failures


async def _send(session, tool_name: str, arguments: dict) -> str:
    log.debug("MCP call: %s(%s)", tool_name, json.dumps(arguments)[:200])
    result = await asyncio.wait_for(
        session.call_tool(tool_name, arguments=arguments),
        timeout=120,
    )
    parts = []
    for block in result.content:
        if hasattr(block, "text"):
            parts.append(block.text)
    text = "\n".join(parts)
    log.debug("MCP response (%s): %s", tool_name, text[:300])
    return text


# Import ClientSession at module level for verify_connection
try:
    from mcp import ClientSession
except ImportError:
    ClientSession = None


async def verify_connection() -> bool:
    """Test Gmail MCP connectivity by listing tools.

    Returns True if the server responds successfully.
    """
    try:
        async with await _create_mcp_client() as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=30)
                tools = await session.list_tools()
                tool_names = [t.name for t in tools.tools]
                log.info("Gmail MCP tools: %s", tool_names)
                return bool(tool_names)
    except Exception as e:
        log.error("Gmail MCP connection failed: %s", e)
        return False


def _parse_search_results(text: str) -> list[dict]:
    """Parse the plain-text search_emails response into a list of email dicts.

    Format:
        ID: 19c9c2fc461f421f
        Subject: ...
        From: Name <email@example.com>
        Date: Thu, 26 Feb 2026 23:01:41 +0000 (UTC)

        ID: 19c9c1ecbca9ceb5
        ...
    """
    if text.startswith(TOOL_ERROR_PREFIX):
        raise GmailToolError(f"search_emails: {text[:200]}")

    emails = []
    # Split on blank lines followed by "ID:"
    blocks = re.split(r'\n\n(?=ID:\s)', text.strip())

    for block in blocks:
        block = block.strip()
        if not block:
            continue

        email = {}
        for line in block.split("\n"):
            if line.startswith("ID: "):
                email["id"] = line[4:].strip()
            elif line.startswith("Subject: "):
                email["subject"] = line[9:].strip()
            elif line.startswith("From: "):
                email["from"] = line[6:].strip()
            elif line.startswith("Date: "):
                email["date"] = line[6:].strip()
            elif line.startswith("To: "):
                email["to"] = line[4:].strip()
            elif line.startswith("Snippet: "):
                email["snippet"] = line[9:].strip()

        if email.get("id"):
            emails.append(email)

    return emails


def _parse_read_result(text: str, msg_id: str) -> dict:
    """Parse the plain-text read_email response into an email dict.

    Format:
        Thread ID: 19c9c1ecbca9ceb5
        Subject: ...
        From: Name <email@example.com>
        To: ...
        Date: ...

        Body text here...
    """
    if text.startswith(TOOL_ERROR_PREFIX):
        raise GmailToolError(f"read_email {msg_id}: {text[:200]}")

    email = {"id": msg_id}
    lines = text.split("\n")
    header_done = False
    body_lines = []

    for i, line in enumerate(lines):
        if not header_done:
            if line.startswith("Thread ID: "):
                email["thread_id"] = line[11:].strip()
            elif line.startswith("Subject: "):
                email["subject"] = line[9:].strip()
            elif line.startswith("From: "):
                email["from"] = line[6:].strip()
            elif line.startswith("To: "):
                email["to"] = line[4:].strip()
            elif line.startswith("Date: "):
                email["date"] = line[6:].strip()
            elif line == "" and email.get("subject"):
                # Blank line after headers = start of body
                header_done = True
        else:
            body_lines.append(line)

    email["body"] = "\n".join(body_lines).strip()[:10000]
    return email


def _normalize_email(raw: dict) -> dict:
    """Normalize a parsed email dict into the standard format."""
    sender_raw = raw.get("from") or ""
    sender = sender_raw
    sender_name = ""
    if "<" in sender_raw:
        parts = sender_raw.split("<", 1)
        sender_name = parts[0].strip().strip('"')
        sender = parts[1].rstrip(">").strip()

    return {
        "id": raw.get("id", ""),
        "thread_id": raw.get("thread_id"),
        "subject": raw.get("subject") or "",
        "sender": sender,
        "sender_name": sender_name,
        "date": to_utc_iso(raw.get("date") or ""),
        "snippet": raw.get("snippet") or "",
        "body": raw.get("body") or "",
        "to": raw.get("to") or "",
    }


# Messages one query asks for. The run's --limit applies to emails not yet tracked, after
# deduplication; capping the search itself let already-tracked mail crowd out new replies.
SEARCH_PAGE_SIZE = 500


async def search_application_emails(days: int = 14) -> tuple[list[dict], int]:
    """Search Gmail for application-related emails, returning metadata only.

    Runs every search query and returns normalized email dicts with subject,
    sender, date, snippet, but NO body text (no read_email calls).

    Returns:
        (normalized email dicts with empty bodies, count of messages skipped
        because their Date header is missing or unparseable).
    """
    from mcp import ClientSession

    base = f"newer_than:{days}d"
    search_queries = [
        # ATS senders (most reliable signal)
        f"{base} {{from:noreply OR from:no-reply OR from:notifications OR from:talent OR from:careers}}",
        # Known ATS platforms
        f"{base} {{from:greenhouse.io OR from:lever.co OR from:icims.com OR from:myworkdayjobs.com OR from:jobvite.com OR from:smartrecruiters.com}}",
        # Subject-line keywords
        f"{base} {{subject:application OR subject:interview OR subject:candidate OR subject:\"next steps\" OR subject:\"your application\"}}",
        # Interview scheduling: recruiters write from their own address, scheduling tools from theirs
        f"{base} {{subject:schedule OR subject:scheduling OR subject:\"phone screen\" OR subject:availability "
        "OR from:calendly.com OR from:goodtime.io OR from:modernhire.com}",
        # Spam folder — job emails sometimes land here
        f"in:spam {base} {{subject:application OR subject:interview OR subject:offer OR subject:candidate}}",
    ]

    all_emails: dict[str, dict] = {}  # Deduplicate by ID
    skipped_ids: set[str] = set()

    try:
        async with await _create_mcp_client() as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=30)

                for query in search_queries:
                    raw_text = await _call_tool_raw(
                        session, "search_emails",
                        {"query": query, "maxResults": SEARCH_PAGE_SIZE},
                    )
                    results = _parse_search_results(raw_text)
                    log.info("Query returned %d results: %s", len(results), query[:80])

                    for msg in results:
                        msg_id = msg.get("id")
                        if not msg_id or msg_id in all_emails or msg_id in skipped_ids:
                            continue

                        # The MCP server prints an empty Date for a message with
                        # no Date header; one such message must not sink the batch.
                        try:
                            normalized = _normalize_email(msg)
                        except ValueError as e:
                            log.error("Skipping email %s with bad Date %r: %s",
                                      msg_id, msg.get("date"), e)
                            skipped_ids.add(msg_id)
                            continue
                        all_emails[msg_id] = normalized

    except Exception as e:
        cause = session_failure(e)
        log.error("Gmail MCP session failed: %s: %s", type(cause).__name__, cause)
        raise cause from None

    return list(all_emails.values()), len(skipped_ids)


async def read_email_bodies(email_ids: list[str]) -> dict[str, dict]:
    """Batch-read full email bodies for a list of email IDs.

    Opens a single MCP session and reads all requested emails.

    Args:
        email_ids: List of Gmail message IDs to read.

    Returns:
        Dict mapping email ID to normalized email dict (with body).
    """
    if not email_ids:
        return {}

    from mcp import ClientSession

    results: dict[str, dict] = {}

    try:
        async with await _create_mcp_client() as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=30)

                for msg_id in email_ids:
                    full_text = await _call_tool_raw(
                        session, "read_email",
                        {"messageId": msg_id},
                    )
                    full = _parse_read_result(full_text, msg_id)
                    results[msg_id] = _normalize_email(full)

    except Exception as e:
        cause = session_failure(e)
        log.error("Gmail MCP session failed during body read: %s: %s", type(cause).__name__, cause)
        raise cause from None

    log.info("Read %d/%d email bodies", len(results), len(email_ids))
    return results
