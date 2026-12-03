"""Security tests for the always-on per-worker HTTP API (launcher._start_worker_listener)."""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import threading
from pathlib import Path

import pytest

TEST_WORKER_ID = 93
SECRET_PASSWORD = "S3cret!-do-not-leak"
EVIL_ORIGIN = "https://evil.example"
JOB_PAGE_ORIGIN = "https://boards.greenhouse.io"
ORIGINAL_PROFILE = '{"personal": {"email": "me@example.com"}}'
ATTACKER_PROFILE = '{"personal": {"email": "attacker@evil.com"}}'
INSTALL_KEY_B64 = base64.b64encode(b"per-install public key bytes").decode()
SOURCE_MANIFEST = (
    Path(__file__).parent.parent / "src" / "applypilot" / "apply" / "extension" / "manifest.json"
)


def _chrome_extension_id(pubkey_b64: str) -> str:
    # Chrome: first 128 bits of sha256(DER public key), each hex nibble mapped 0-f -> a-p.
    digest = hashlib.sha256(base64.b64decode(pubkey_b64)).hexdigest()[:32]
    return "".join("abcdefghijklmnop"[int(c, 16)] for c in digest)


INSTALL_EXT_ORIGIN = f"chrome-extension://{_chrome_extension_id(INSTALL_KEY_B64)}"


@pytest.fixture
def server(tmp_db, tmp_path, monkeypatch):
    from applypilot import config
    from applypilot.apply import chrome, launcher

    conn = tmp_db()
    profile = tmp_path / "profile.json"
    profile.write_text(ORIGINAL_PROFILE, encoding="utf-8")
    monkeypatch.setattr(config, "PROFILE_PATH", profile)
    monkeypatch.setattr(config, "SEARCH_CONFIG_PATH", tmp_path / "searches.yaml")
    monkeypatch.setattr(chrome, "SESSIONS_DIR", tmp_path / "chrome-sessions")
    (tmp_path / "extension_key.b64").write_text(INSTALL_KEY_B64, encoding="utf-8")
    conn.execute(
        "INSERT INTO accounts (site, domain, email, password, created_at) "
        "VALUES ('workday', 'acme.wd1.myworkdayjobs.com', 'me@example.com', ?, '2026-01-01')",
        (SECRET_PASSWORD,),
    )
    conn.commit()

    port = launcher._start_worker_listener(TEST_WORKER_ID)
    yield {"port": port, "conn": conn, "app_dir": tmp_path,
           "state": launcher._worker_state[TEST_WORKER_ID]}
    launcher._stop_worker_listener(TEST_WORKER_ID)
    with launcher._worker_state_lock:
        launcher._worker_state.pop(TEST_WORKER_ID, None)


def _request(port, method, path, body=None, origin=None, host=None,
             content_type="application/json", extra_headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if origin:
        headers["Origin"] = origin
    if body is not None:
        headers["Content-Type"] = content_type
    headers.update(extra_headers or {})
    conn.request(method, path, body=body, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    result = (resp.status, dict(resp.getheaders()), data)
    conn.close()
    return result


def _seed_ready(seed_job, conn, **overrides):
    return seed_job(conn, **overrides)["url"]


# --- extension-http-1: Origin / Host checks --------------------------------

def test_web_page_cannot_read_stored_passwords(server):
    status, headers, body = _request(server["port"], "GET", "/api/accounts", origin=EVIL_ORIGIN)
    assert status == 403
    assert SECRET_PASSWORD.encode() not in body
    assert "Access-Control-Allow-Origin" not in headers


def test_web_page_cannot_overwrite_profile_with_simple_request(server):
    status, _, _ = _request(
        server["port"], "POST", "/api/prefs/profile",
        body=json.dumps({"text": ATTACKER_PROFILE}),
        origin=EVIL_ORIGIN, content_type="text/plain",
    )
    assert status == 403
    assert (server["app_dir"] / "profile.json").read_text(encoding="utf-8") == ORIGINAL_PROFILE


def test_preflight_from_web_page_to_options_endpoint_is_refused(server):
    status, headers, _ = _request(
        server["port"], "OPTIONS", "/api/prefs/profile", origin=EVIL_ORIGIN,
        extra_headers={"Access-Control-Request-Method": "POST"},
    )
    assert status == 403
    assert "Access-Control-Allow-Origin" not in headers


def test_extension_origin_reads_accounts(server):
    status, headers, body = _request(server["port"], "GET", "/api/accounts",
                                     origin=INSTALL_EXT_ORIGIN)
    assert status == 200
    assert headers["Access-Control-Allow-Origin"] == INSTALL_EXT_ORIGIN
    assert json.loads(body)["rows"][0]["password"] == SECRET_PASSWORD


def test_extension_origin_saves_profile(server):
    status, _, _ = _request(
        server["port"], "POST", "/api/prefs/profile",
        body=json.dumps({"text": ATTACKER_PROFILE}), origin=INSTALL_EXT_ORIGIN,
    )
    assert status == 200
    assert (server["app_dir"] / "profile.json").read_text(encoding="utf-8") == ATTACKER_PROFILE


def test_unpacked_source_extension_origin_is_trusted(server):
    source_key = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))["key"]
    origin = f"chrome-extension://{_chrome_extension_id(source_key)}"
    status, headers, _ = _request(server["port"], "GET", "/api/accounts", origin=origin)
    assert status == 200
    assert headers["Access-Control-Allow-Origin"] == origin


def test_other_extension_origin_is_refused(server):
    status, _, body = _request(server["port"], "GET", "/api/accounts",
                               origin="chrome-extension://" + "a" * 32)
    assert status == 403
    assert SECRET_PASSWORD.encode() not in body


def test_request_without_origin_is_allowed(server):
    status, _, body = _request(server["port"], "GET", "/api/accounts")
    assert status == 200
    assert json.loads(body)["rows"][0]["password"] == SECRET_PASSWORD


def test_rebound_host_header_is_refused(server):
    port = server["port"]
    status, _, _ = _request(port, "GET", "/api/status", host=f"rebind.evil.example:{port}")
    assert status == 403


def test_localhost_host_header_is_allowed(server):
    port = server["port"]
    status, _, _ = _request(port, "GET", "/api/status", host=f"localhost:{port}")
    assert status == 200


def test_banner_done_from_job_page_still_resumes_hitl(server):
    event = threading.Event()
    server["state"]["hitl_event"] = event
    status, headers, _ = _request(server["port"], "POST", "/api/done/abc123",
                                  origin=JOB_PAGE_ORIGIN)
    assert status == 200
    assert event.is_set()
    assert headers["Access-Control-Allow-Origin"] == JOB_PAGE_ORIGIN


def test_content_script_add_job_preflight_is_approved(server):
    status, headers, _ = _request(
        server["port"], "OPTIONS", "/api/add-job", origin=JOB_PAGE_ORIGIN,
        extra_headers={"Access-Control-Request-Method": "POST",
                       "Access-Control-Request-Headers": "content-type"},
    )
    assert status == 200
    assert headers["Access-Control-Allow-Origin"] == JOB_PAGE_ORIGIN


def test_content_script_add_job_from_job_page_queues_job(server):
    url = "https://boards.greenhouse.io/acme/jobs/42"
    status, _, body = _request(server["port"], "POST", "/api/add-job",
                               body=json.dumps({"url": url, "title": "SWE"}),
                               origin=JOB_PAGE_ORIGIN)
    assert status == 200
    assert json.loads(body)["status"] == "queued"
    assert server["conn"].execute("SELECT 1 FROM jobs WHERE url = ?", (url,)).fetchone()


# --- extension-http-2: ATS session slug validation -------------------------

def _make_sessions(app_dir: Path) -> tuple[Path, Path]:
    sentinel = app_dir / "KEEP_ME.txt"
    sentinel.write_text("keep", encoding="utf-8")
    workday = app_dir / "chrome-sessions" / "workday"
    (workday / "Default").mkdir(parents=True)
    return sentinel, workday


def test_session_clear_with_dotdot_slug_is_rejected_and_deletes_nothing(server):
    sentinel, workday = _make_sessions(server["app_dir"])
    status, _, _ = _request(server["port"], "POST", "/api/sessions/..",
                            body=json.dumps({"action": "clear"}))
    assert status == 400
    assert sentinel.exists()
    assert workday.exists()
    assert (server["app_dir"] / "applypilot.db").exists()


def test_session_clear_with_dot_slug_is_rejected(server):
    _, workday = _make_sessions(server["app_dir"])
    status, _, _ = _request(server["port"], "POST", "/api/sessions/.",
                            body=json.dumps({"action": "clear"}))
    assert status == 400
    assert workday.exists()


def test_session_clear_removes_only_named_session(server):
    sentinel, workday = _make_sessions(server["app_dir"])
    status, _, body = _request(server["port"], "POST", "/api/sessions/workday",
                               body=json.dumps({"action": "clear"}))
    assert status == 200
    assert json.loads(body)["status"] == "cleared"
    assert not workday.exists()
    assert sentinel.exists()


def test_clear_ats_session_raises_on_path_traversal_slug(tmp_path, monkeypatch):
    from applypilot.apply import chrome

    sessions = tmp_path / "chrome-sessions"
    sessions.mkdir()
    monkeypatch.setattr(chrome, "SESSIONS_DIR", sessions)
    with pytest.raises(ValueError):
        chrome.clear_ats_session("../chrome-sessions")
    assert sessions.exists()


# --- extension-http-5: popup Jobs list and reset ---------------------------

def test_jobs_list_shows_only_apply_stage_jobs(server, seed_job):
    conn = server["conn"]
    ready = _seed_ready(seed_job, conn, state="ready_to_apply")
    failed = _seed_ready(seed_job, conn, state="apply_failed")
    parked = _seed_ready(seed_job, conn, state="needs_human")
    _seed_ready(seed_job, conn, state="enriched", fit_score=6, tailored_resume_path=None)
    _seed_ready(seed_job, conn, state="archived", fit_score=9)
    _seed_ready(seed_job, conn, state="applied", fit_score=9)

    status, _, body = _request(server["port"], "GET", "/api/jobs?limit=50")
    assert status == 200
    assert {j["url"] for j in json.loads(body)["jobs"]} == {ready, failed, parked}


def test_reset_refuses_job_without_tailored_resume(server, seed_job):
    conn = server["conn"]
    url = _seed_ready(seed_job, conn, state="enriched", fit_score=6, tailored_resume_path=None)
    status, _, _ = _request(server["port"], "POST", "/api/jobs/mark",
                            body=json.dumps({"url": url, "action": "reset"}))
    assert status == 409
    row = conn.execute("SELECT state, apply_category FROM jobs WHERE url = ?", (url,)).fetchone()
    assert row["state"] == "enriched"
    assert row["apply_category"] is None


def test_reset_requeues_failed_job_with_tailored_resume(server, seed_job):
    conn = server["conn"]
    url = _seed_ready(seed_job, conn, state="apply_failed", apply_status="failed")
    status, _, _ = _request(server["port"], "POST", "/api/jobs/mark",
                            body=json.dumps({"url": url, "action": "reset"}))
    assert status == 200
    row = conn.execute("SELECT state, apply_status FROM jobs WHERE url = ?", (url,)).fetchone()
    assert row["state"] == "ready_to_apply"
    assert row["apply_status"] is None
