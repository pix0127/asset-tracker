import http.client
import json
import threading

import pytest

import accounts
import paths
import secrets_file
from gmail import imap
from store import db, runner
from web import server as web_server


SLEPT = []


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DB", tmp_path / "db" / "assets.db")
    monkeypatch.setattr(paths, "INBOX", tmp_path / "inbox")
    monkeypatch.setattr(paths, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(accounts, "ITERATIONS", 1000)
    monkeypatch.setattr(web_server.time, "sleep", lambda s: SLEPT.append(s))
    server = web_server.ThreadingHTTPServer(("127.0.0.1", 0), web_server.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def started(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "start", lambda name: calls.append(name) or True)
    return calls


def _parse(raw):
    try:
        return json.loads(raw)
    except Exception:
        return raw.decode("utf-8", "replace")


def get(port, path, cookie=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {}
    if cookie is not None:
        headers["Cookie"] = cookie
    conn.request("GET", path, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    return resp.status, _parse(raw)


def post(port, body, content_type="application/json", origin=None, path="/api/gmail/imap", host=None, cookie=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": content_type}
    if origin is not None:
        headers["Origin"] = origin
    if host is not None:
        headers["Host"] = host
    if cookie is not None:
        headers["Cookie"] = cookie
    data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
    conn.request("POST", path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    set_cookie = resp.getheader("Set-Cookie")
    conn.close()
    return resp.status, _parse(raw), set_cookie


def register(port, name):
    status, _, cookie = post(port, {"username": name, "password": "longenough"}, path="/api/register")
    assert status == 200
    assert cookie is not None
    return cookie


def test_api_requires_login(srv):
    assert get(srv, "/api/summary")[0] == 401
    assert get(srv, "/api/me")[0] == 401
    assert get(srv, "/healthz")[0] == 200
    assert get(srv, "/")[0] == 200


def test_register_login_logout(srv):
    c = register(srv, "alice")
    assert get(srv, "/api/me", c) == (200, {"user": "alice"})
    SLEPT.clear()
    status, _, _ = post(srv, {"username": "alice", "password": "wrongpass"}, path="/api/login")
    assert status == 401 and SLEPT == [1]
    status, _, c2 = post(srv, {"username": "alice", "password": "longenough"}, path="/api/login")
    assert status == 200 and c2 is not None and get(srv, "/api/me", c2)[0] == 200
    status, _, cleared = post(srv, {}, path="/api/logout", cookie=c2)
    assert status == 200 and cleared is not None and "Max-Age=0" in cleared
    assert get(srv, "/api/me", c2)[0] == 401


def test_cookie_flags(srv):
    c = register(srv, "alice")
    assert "HttpOnly" in c
    assert "SameSite=Strict" in c
    assert "Path=/" in c
    assert "Max-Age=2592000" in c


def test_users_see_only_their_own_summary(srv):
    ca, cb = register(srv, "alice"), register(srv, "bob")
    conn = db.connect(accounts.user_paths("alice").db)
    sid = conn.execute(
        "INSERT INTO statements (sha256, bank, ref_date, source, account) VALUES ('x', 'esun', '2026-01-01', 'test', '')"
    ).lastrowid
    conn.execute(
        "INSERT INTO balances VALUES (?,?,?,?,?,?,?,?)",
        (sid, "esun", "acc", None, "TWD", "2026-01-01", 1000.0, 1000.0),
    )
    conn.commit()
    conn.close()
    assert get(srv, "/api/summary", ca)[1] != get(srv, "/api/summary", cb)[1]


def test_disconnect_only_touches_own_secrets(srv):
    ca, cb = register(srv, "alice"), register(srv, "bob")
    pa = accounts.user_paths("alice").secrets
    pb = accounts.user_paths("bob").secrets
    for p in (pa, pb):
        secrets_file.update({"ID_NUMBER": "A123456789", "GMAIL_ADDRESS": "a@example.com", "GMAIL_APP_PASSWORD": "pw"}, p)
    status, data, _ = post(srv, {}, path="/api/gmail/disconnect", cookie=ca)
    assert status == 200
    assert data == {"email": None, "gmail": "missing", "basic": False}
    assert secrets_file.load(pa) == {"ID_NUMBER": "A123456789"}
    assert secrets_file.load(pb) == {
        "ID_NUMBER": "A123456789",
        "GMAIL_ADDRESS": "a@example.com",
        "GMAIL_APP_PASSWORD": "pw",
    }


def test_forged_or_orphan_session_is_401(srv, monkeypatch):
    assert get(srv, "/api/me", "at_session=forged")[0] == 401
    c = register(srv, "alice")
    monkeypatch.setattr(accounts, "list_users", lambda: [])
    assert get(srv, "/api/me", c)[0] == 401


def test_register_post_checks_still_apply(srv):
    body = {"username": "bob", "password": "longenough"}
    assert post(srv, body, path="/api/register", origin="http://evil.example")[0] == 403
    assert post(srv, body, path="/api/register", host="evil.example")[0] == 403
    assert post(srv, body, path="/api/register", content_type="text/plain")[0] == 415
    register(srv, "alice")
    assert post(srv, {"username": "alice", "password": "longenough"}, path="/api/register")[0] == 409


def test_post_disconnect_removes_gmail_credentials(srv):
    c = register(srv, "alice")
    p = accounts.user_paths("alice").secrets
    secrets_file.update(
        {"ID_NUMBER": "x", "GMAIL_ADDRESS": "a@example.com", "GMAIL_APP_PASSWORD": "pw"},
        p,
    )
    status, data, _ = post(srv, {}, path="/api/gmail/disconnect", cookie=c)
    assert status == 200
    assert data == {"email": None, "gmail": "missing", "basic": False}
    assert secrets_file.load(p) == {"ID_NUMBER": "x"}
    assert p.stat().st_mode & 0o777 == 0o600


def test_post_disconnect_rejects_bad_requests(srv):
    c = register(srv, "alice")
    p = accounts.user_paths("alice").secrets
    secrets_file.update(
        {"ID_NUMBER": "x", "GMAIL_ADDRESS": "a@example.com", "GMAIL_APP_PASSWORD": "pw"},
        p,
    )
    before = p.read_text(encoding="utf-8")
    path = "/api/gmail/disconnect"
    assert post(srv, {}, path=path, cookie=c, host="nas.example:8780")[0] == 403
    assert post(srv, {}, path=path, cookie=c, origin="http://evil.example")[0] == 403
    status, raw, _ = post(srv, {}, path=path, cookie=c, content_type="text/plain")
    assert status == 415
    assert "error" in raw
    assert p.read_text(encoding="utf-8") == before
    assert post(srv, {}, path=path)[0] == 401


def test_post_disconnect_bad_body_and_write_error(srv, monkeypatch):
    c = register(srv, "alice")
    p = accounts.user_paths("alice").secrets
    secrets_file.update({"GMAIL_ADDRESS": "a@example.com", "GMAIL_APP_PASSWORD": "pw"}, p)
    before = p.read_text(encoding="utf-8")
    path = "/api/gmail/disconnect"
    assert post(srv, b"not json", path=path, cookie=c)[0] == 400
    assert post(srv, [], path=path, cookie=c)[0] == 400
    assert post(srv, b"x" * 5000, path=path, cookie=c)[0] == 413
    assert p.read_text(encoding="utf-8") == before

    def boom(values, path=None):
        raise PermissionError("ro")

    monkeypatch.setattr(secrets_file, "update", boom)
    status, raw, _ = post(srv, {}, path=path, cookie=c)
    assert status == 500
    assert "error" in raw


def test_post_unknown_path_404(srv):
    assert post(srv, {}, path="/api/gmail/other")[0] == 404


def test_oauth_start_returns_404(srv):
    for path in ("/oauth/start", "/oauth/callback"):
        assert get(srv, path)[0] == 404


def test_expired_session_is_401_and_pruned(srv, monkeypatch):
    from web import auth

    c = register(srv, "alice")
    token = c.split(";")[0].split("=", 1)[1]
    real = auth.time.time
    monkeypatch.setattr(auth.time, "time", lambda: real() + auth.MAX_AGE + 1)
    assert get(srv, "/api/me", c)[0] == 401
    auth.create("alice")
    assert token not in auth._SESSIONS


def test_register_write_error_is_500(srv, monkeypatch):
    def boom(name, password):
        raise OSError("disk full")

    monkeypatch.setattr(accounts, "register", boom)
    status, body, _ = post(srv, {"username": "alice", "password": "longenough"}, path="/api/register")
    assert status == 500 and "error" in body


def test_settings_requires_all_four(srv, started):
    c = register(srv, "alice")
    status, body, _ = post(
        srv,
        {"id_number": "A123456789", "birthday": "19900101", "email": "", "password": ""},
        path="/api/settings",
        cookie=c,
    )
    assert status == 400 and started == []
    assert body == {"error": "身分證字號、生日、Gmail 地址與應用程式密碼都要填"}


def test_settings_saves_and_starts_sync(srv, started, monkeypatch):
    monkeypatch.setattr(imap, "verify", lambda a, p: None)
    monkeypatch.setattr(imap, "status", lambda s: {"state": "ok", "email": "a@example.com", "method": "imap"})
    c = register(srv, "alice")
    status, body, _ = post(
        srv,
        {"id_number": "a123456789", "birthday": "19900101", "email": "a@example.com", "password": "abcd efgh"},
        path="/api/settings",
        cookie=c,
    )
    assert status == 200 and started == ["alice"]
    saved = secrets_file.load(accounts.user_paths("alice").secrets)
    assert saved == {
        "ID_NUMBER": "A123456789",
        "BIRTHDAY": "19900101",
        "GMAIL_ADDRESS": "a@example.com",
        "GMAIL_APP_PASSWORD": "abcdefgh",
    }
    assert isinstance(body, dict)
    assert body["settings"] == {"email": "a@example.com", "gmail": "ok", "basic": True}
    assert set(body["sync"]) == {"state", "stage", "started", "last"}
    dumped = json.dumps(body)
    assert "A123456789" not in dumped and "19900101" not in dumped and "abcdefgh" not in dumped


def test_settings_verify_failure_writes_nothing(srv, started, monkeypatch):
    monkeypatch.setattr(imap, "verify", lambda a, p: "登入失敗")
    c = register(srv, "alice")
    status, body, _ = post(
        srv,
        {"id_number": "A123456789", "birthday": "19900101", "email": "a@example.com", "password": "abcdefgh"},
        path="/api/settings",
        cookie=c,
    )
    assert status == 400 and body == {"error": "登入失敗"} and started == []
    assert not accounts.user_paths("alice").secrets.exists()


@pytest.mark.parametrize("field,value", [("id_number", "123"), ("birthday", "19901340"), ("birthday", "199011")])
def test_settings_rejects_bad_basic_data(srv, started, monkeypatch, field, value):
    monkeypatch.setattr(imap, "verify", lambda a, p: None)
    c = register(srv, "alice")
    data = {"id_number": "A123456789", "birthday": "19900101", "email": "a@example.com", "password": "abcdefgh"}
    data[field] = value
    status, _, _ = post(srv, data, path="/api/settings", cookie=c)
    assert status == 400 and started == []
    assert not accounts.user_paths("alice").secrets.exists()


def test_settings_partial_update_skips_verify(srv, started, monkeypatch):
    monkeypatch.setattr(imap, "verify", lambda a, p: None)
    monkeypatch.setattr(imap, "status", lambda s: {"state": "ok", "email": "a@example.com", "method": "imap"})
    c = register(srv, "alice")
    status, _, _ = post(
        srv,
        {"id_number": "A123456789", "birthday": "19900101", "email": "a@example.com", "password": "abcdefgh"},
        path="/api/settings",
        cookie=c,
    )
    assert status == 200

    def boom(a, p):
        raise AssertionError("verify should not be called")

    monkeypatch.setattr(imap, "verify", boom)
    status, _, _ = post(
        srv,
        {"id_number": "B223456789", "birthday": "", "email": "", "password": ""},
        path="/api/settings",
        cookie=c,
    )
    assert status == 200 and started == ["alice", "alice"]
    saved = secrets_file.load(accounts.user_paths("alice").secrets)
    assert saved["ID_NUMBER"] == "B223456789"
    assert saved["GMAIL_APP_PASSWORD"] == "abcdefgh"


def test_get_settings_never_returns_values(srv, started, monkeypatch):
    monkeypatch.setattr(imap, "verify", lambda a, p: None)
    monkeypatch.setattr(imap, "status", lambda s: {"state": "ok", "email": "a@example.com", "method": "imap"})
    c = register(srv, "alice")
    post(
        srv,
        {"id_number": "A123456789", "birthday": "19900101", "email": "a@example.com", "password": "abcdefgh"},
        path="/api/settings",
        cookie=c,
    )
    assert get(srv, "/api/settings", c) == (
        200,
        {"email": "a@example.com", "gmail": "ok", "basic": True},
    )


def test_sync_status_is_per_user(srv, monkeypatch):
    def status(name):
        return {"state": "idle", "stage": None, "started": None, "last": {"user": name}}

    monkeypatch.setattr(runner, "status", status)
    ca, cb = register(srv, "alice"), register(srv, "bob")
    _, a = get(srv, "/api/sync/status", ca)
    _, b = get(srv, "/api/sync/status", cb)
    assert isinstance(a, dict) and isinstance(b, dict)
    assert a["last"] == {"user": "alice"}
    assert b["last"] == {"user": "bob"}


def test_settings_password_only_verifies_merged_values(srv, started, monkeypatch):
    seen = []
    monkeypatch.setattr(imap, "verify", lambda a, p: seen.append((a, p)))
    monkeypatch.setattr(imap, "status", lambda s: {"state": "ok", "email": "a@example.com", "method": "imap"})
    c = register(srv, "alice")
    full = {"id_number": "A123456789", "birthday": "19900101", "email": "a@example.com", "password": "abcdefgh"}
    post(srv, full, path="/api/settings", cookie=c)
    status, _, _ = post(srv, {"id_number": "", "birthday": "", "email": "", "password": "newpass1"}, path="/api/settings", cookie=c)
    assert status == 200 and seen[-1] == ("a@example.com", "newpass1")


def test_settings_reports_expired_and_missing(srv, monkeypatch):
    c = register(srv, "alice")
    secrets_file.update({"GMAIL_ADDRESS": "a@example.com"}, accounts.user_paths("alice").secrets)
    assert get(srv, "/api/settings", c)[1] == {"email": None, "gmail": "missing", "basic": False}
    secrets_file.update({"GMAIL_APP_PASSWORD": "pw"}, accounts.user_paths("alice").secrets)

    def boom(s):
        raise OSError("down")

    monkeypatch.setattr(imap, "status", boom)
    assert get(srv, "/api/settings", c)[1] == {"email": "a@example.com", "gmail": "expired", "basic": False}


def test_old_gmail_routes_are_gone(srv):
    c = register(srv, "alice")
    assert get(srv, "/api/gmail/status", c)[0] == 404
    status, _, _ = post(srv, {"email": "a@example.com", "password": "x"}, path="/api/gmail/imap", cookie=c)
    assert status == 404
