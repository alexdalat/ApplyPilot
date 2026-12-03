"""One-time OAuth setup for Gmail MCP.

Uses Google's installed app (Desktop) flow — user consents in a browser,
token is saved to ~/.gmail-mcp/credentials.json for the MCP server to use.
"""

import json
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

GMAIL_MCP_DIR = Path.home() / ".gmail-mcp"
OAUTH_KEYS = GMAIL_MCP_DIR / "gcp-oauth.keys.json"
CREDENTIALS = GMAIL_MCP_DIR / "credentials.json"
TOKEN_FILE_MODE = 0o600

# Fixed so a headless host can be reached over `ssh -L OAUTH_PORT:localhost:OAUTH_PORT`.
# Google's loopback flow accepts any port for Desktop clients.
OAUTH_PORT = 8765

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.settings.basic",
]


def main():
    if not OAUTH_KEYS.exists():
        sys.exit(f"ERROR: {OAUTH_KEYS} not found")

    flow = InstalledAppFlow.from_client_secrets_file(str(OAUTH_KEYS), SCOPES)
    creds = flow.run_local_server(
        port=OAUTH_PORT,
        open_browser=False,
        authorization_prompt_message="Open this URL in a browser:\n\n{url}\n",
    )

    # Save in the format the MCP server expects
    token_data = {
        "access_token": creds.token,
        "refresh_token": creds.refresh_token,
        "scope": " ".join(SCOPES),
        "token_type": "Bearer",
        "expiry_date": int(creds.expiry.timestamp() * 1000) if creds.expiry else None,
    }

    CREDENTIALS.touch(mode=TOKEN_FILE_MODE, exist_ok=True)
    CREDENTIALS.chmod(TOKEN_FILE_MODE)
    CREDENTIALS.write_text(json.dumps(token_data, indent=2))
    print(f"\nToken saved to {CREDENTIALS}")
    print("Gmail MCP is now authorized. Run: applypilot track --setup")


if __name__ == "__main__":
    main()
