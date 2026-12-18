import http.client
import json
import threading

import pytest

import accounts
import paths
import secrets_file
from store import db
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
    assert data == {"state": "missing", "email": None, "method": "imap"}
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
    assert data == {"state": "missing", "email": None, "method": "imap"}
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
