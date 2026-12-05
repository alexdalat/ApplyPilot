"""The per-worker HTTP API serves only our extension and local clients holding the install token.

The listener runs for real on its worker port; requests go over real HTTP.
"""
from __future__ import annotations

import base64
import hashlib
import html
import http.client
import json
import stat

import pytest

TEST_WORKER_ID = 93
SECRET_PASSWORD = "S3cret!-do-not-leak"
WEB_ORIGIN = "https://boards.greenhouse.io"
INSTALL_KEY_B64 = base64.b64encode(b"per-install public key bytes").decode()
TOKEN_HEADER = "X-ApplyPilot-Token"
WRONG_TOKEN = "not-the-install-token"
JOB_HASH = "abc123def456"
SCRIPT_COMPANY = "<script>fetch('/api/accounts')</script>"
SCRIPT_SITE = "<img src=x onerror=alert(1)>"

HOMEPAGE = ("GET", "/")
TOKEN_ROUTES = [
    ("GET", "/api/status"),
    ("GET", "/api/log"),
    ("GET", "/api/task-stream"),
    ("GET", "/api/focus"),
    ("GET", "/api/jobs?limit=5"),
    ("GET", "/api/integrations"),
    ("GET", "/api/qa"),
    ("GET", "/api/prefs/profile"),
    ("GET", "/api/accounts"),
    ("GET", "/api/accounts/1/password"),
    ("GET", "/api/no-such-route"),
    ("POST", "/api/takeover"),
    ("POST", "/api/run-task"),
    ("POST", "/api/handback"),
    ("POST", "/api/done"),
    ("POST", f"/api/done/{JOB_HASH}"),
    ("POST", f"/api/action-log/{JOB_HASH}"),
    ("POST", "/api/add-job"),
    ("POST", "/api/jobs/mark"),
    ("POST", "/api/integrations/gmail/reauth"),
    ("POST", "/api/no-hitl"),
    ("POST", "/api/qa"),
    ("POST", "/api/qa/1"),
    ("POST", "/api/prefs/profile"),
    ("POST", "/api/accounts/1"),
    ("POST", "/api/sessions/workday"),
    ("POST", "/api/no-such-route"),
]
ROUTES = [HOMEPAGE, *TOKEN_ROUTES]


def _chrome_extension_id(pubkey_b64: str) -> str:
    # Chrome: first 128 bits of sha256(DER public key), each hex nibble mapped 0-f -> a-p.
    digest = hashlib.sha256(base64.b64decode(pubkey_b64)).hexdigest()[:32]
    return "".join("abcdefghijklmnop"[int(c, 16)] for c in digest)


EXTENSION_ORIGIN = f"chrome-extension://{_chrome_extension_id(INSTALL_KEY_B64)}"


def _refuse(*_args, **_kwargs):
    raise AssertionError("a refused request reached its handler")


@pytest.fixture
def server(tmp_db, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import chrome, launcher

    conn = tmp_db()
    monkeypatch.setattr(config, "PROFILE_PATH", tmp_path / "profile.json")
    # A guard regression must not let POST /api/sessions/{slug} delete live ATS sessions.
    monkeypatch.setattr(chrome, "SESSIONS_DIR", tmp_path / "chrome-sessions")
    (tmp_path / "extension_key.b64").write_text(INSTALL_KEY_B64, encoding="utf-8")
    # Handlers that would start outside processes (claude, Gmail OAuth) or read
    # the Gmail credentials under the home directory.
    monkeypatch.setattr(launcher, "_run_mini_task", _refuse)
    monkeypatch.setattr(launcher, "_trigger_gmail_reauth", _refuse)
    monkeypatch.setattr(launcher, "_gmail_status", _refuse)
    conn.execute(
        "INSERT INTO accounts (site, domain, email, password, created_at) "
        "VALUES ('workday', 'acme.wd1.myworkdayjobs.com', 'me@example.com', ?, '2026-01-01')",
        (SECRET_PASSWORD,),
    )
    conn.commit()

    port = launcher._start_worker_listener(TEST_WORKER_ID)
    token = (tmp_path / config.WORKER_API_TOKEN_NAME).read_text(encoding="utf-8").strip()
    yield {"port": port, "token": token, "app_dir": tmp_path}
    launcher._stop_worker_listener(TEST_WORKER_ID)
    with launcher._worker_state_lock:
        launcher._worker_state.pop(TEST_WORKER_ID, None)


def _request(port, method, path, *, token=None, origin=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Host": f"127.0.0.1:{port}"}
    if origin:
        headers["Origin"] = origin
    if token:
        headers[TOKEN_HEADER] = token
    body = b"{}" if method == "POST" else None
    if body is not None:
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=body, headers=headers)
    resp = conn.getresponse()
    result = (resp.status, dict(resp.getheaders()), resp.read())
    conn.close()
    return result


@pytest.mark.parametrize("method,path", TOKEN_ROUTES)
@pytest.mark.parametrize("origin", [None, EXTENSION_ORIGIN], ids=["no-origin", "extension"])
def test_request_without_token_gets_401_with_no_body(server, method, path, origin):
    status, _, body = _request(server["port"], method, path, origin=origin)

    assert (status, body) == (401, b"")


@pytest.mark.parametrize("method,path", TOKEN_ROUTES)
@pytest.mark.parametrize("origin", [None, EXTENSION_ORIGIN], ids=["no-origin", "extension"])
def test_request_with_wrong_token_gets_401_with_no_body(server, method, path, origin):
    status, _, body = _request(server["port"], method, path, token=WRONG_TOKEN, origin=origin)

    assert (status, body) == (401, b"")


@pytest.mark.parametrize("method,path", ROUTES)
def test_web_page_origin_is_refused_even_with_the_token(server, method, path):
    status, headers, body = _request(server["port"], method, path,
                                     token=server["token"], origin=WEB_ORIGIN)

    assert status == 403
    assert body == b""
    assert "Access-Control-Allow-Origin" not in headers


@pytest.mark.parametrize("path", ["/api/status", "/api/accounts"])
def test_web_page_preflight_is_not_approved(server, path):
    status, headers, _ = _request(server["port"], "OPTIONS", path, origin=WEB_ORIGIN)

    assert status != 200
    assert "Access-Control-Allow-Origin" not in headers


def test_worker_homepage_is_served_to_a_tab_that_cannot_send_the_token(server):
    status, headers, body = _request(server["port"], *HOMEPAGE)

    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert f"ApplyPilot W{TEST_WORKER_ID}" in body.decode()


def test_worker_homepage_escapes_scraped_job_fields(server):
    from applypilot.apply import launcher

    with launcher._worker_state_lock:
        launcher._worker_state[TEST_WORKER_ID]["job"] = {
            "title": "Engineer", "company": SCRIPT_COMPANY, "site": SCRIPT_SITE, "fit_score": 9}

    _, _, body = _request(server["port"], *HOMEPAGE)

    page = body.decode()
    assert SCRIPT_COMPANY not in page
    assert SCRIPT_SITE not in page
    assert html.escape(SCRIPT_COMPANY) in page


def test_extension_with_token_is_served(server):
    status, headers, body = _request(server["port"], "GET", "/api/status",
                                     token=server["token"], origin=EXTENSION_ORIGIN)

    assert status == 200
    assert json.loads(body)["workerId"] == TEST_WORKER_ID
    assert headers["Access-Control-Allow-Origin"] == EXTENSION_ORIGIN


def test_local_client_without_origin_with_token_is_served(server):
    status, _, body = _request(server["port"], "GET", "/api/status", token=server["token"])

    assert status == 200
    assert json.loads(body)["workerId"] == TEST_WORKER_ID


def test_token_file_is_private_to_the_owner(server):
    from applypilot import config

    mode = (server["app_dir"] / config.WORKER_API_TOKEN_NAME).stat().st_mode

    assert stat.S_IMODE(mode) == 0o600


def test_token_is_reused_across_listener_restarts(server):
    from applypilot.apply import launcher

    launcher._stop_worker_listener(TEST_WORKER_ID)
    port = launcher._start_worker_listener(TEST_WORKER_ID)

    status, _, _ = _request(port, "GET", "/api/status", token=server["token"])
    assert status == 200


def test_deployed_extension_carries_the_token(server, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import chrome

    monkeypatch.setattr(config, "CHROME_WORKER_DIR", tmp_path / "chrome-workers")
    chrome.setup_worker_profile(TEST_WORKER_ID)
    ext = tmp_path / "chrome-workers" / "extensions" / f"worker-{TEST_WORKER_ID}"

    assert server["token"] in (ext / "config.js").read_text(encoding="utf-8")
    assert server["token"] in (ext / "background.js").read_text(encoding="utf-8")


def test_accounts_list_carries_no_password(server):
    status, _, body = _request(server["port"], "GET", "/api/accounts",
                               token=server["token"], origin=EXTENSION_ORIGIN)

    assert status == 200
    assert SECRET_PASSWORD.encode() not in body
    row = json.loads(body)["rows"][0]
    assert "password" not in row
    assert row["has_password"] is True


def test_password_route_reveals_one_account_password(server):
    status, _, body = _request(server["port"], "GET", "/api/accounts/1/password",
                               token=server["token"], origin=EXTENSION_ORIGIN)

    assert status == 200
    assert json.loads(body) == {"id": 1, "password": SECRET_PASSWORD}


def test_password_route_for_unknown_account_is_404(server):
    status, _, _ = _request(server["port"], "GET", "/api/accounts/999/password",
                            token=server["token"], origin=EXTENSION_ORIGIN)

    assert status == 404
