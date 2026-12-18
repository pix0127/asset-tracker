import hashlib
import http.client
import imaplib
import json
import threading
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import pytest

import paths
import secrets_file
from gmail import client as gmail_client
from gmail import imap
from parsers import senders
from web import server as web_server


def test_credentials_strips_spaces():
    creds = imap.credentials(
        {"GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"}
    )
    assert creds == ("me@example.com", "abcdefghijklmnop")
    assert imap.credentials({}) is None
    assert imap.credentials({"GMAIL_ADDRESS": "me@example.com"}) is None
    assert imap.credentials({"GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "   "}) is None
    assert imap.credentials({"GMAIL_APP_PASSWORD": "abcd efgh"}) is None


def test_fetch_extracts_attachments_with_encoded_names():
    msg = EmailMessage()
    msg["From"] = "Bank <bank@example.com>"
    msg["To"] = "me@example.com"
    msg["Subject"] = "台新銀行對帳單"
    msg.set_content("body")
    pdf = b"%PDF-1.4 fake statement"
    zip_bytes = b"PK\x03\x04 fake zip"
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=("utf-8", "", "對帳單.pdf"))
    msg.add_attachment(zip_bytes, maintype="application", subtype="zip", filename="附件.zip")
    msg.add_attachment(b"plain text", maintype="text", subtype="plain", filename="note.txt")
    raw = msg.as_bytes()

    class FakeConn:
        def __init__(self):
            self.calls = []

        def uid(self, *args):
            self.calls.append(args)
            prefix = f'1 (INTERNALDATE "05-Dec-2026 10:00:00 +0800" BODY[] {{{len(raw)}}}'.encode()
            return ("OK", [(prefix, raw), b")"])

    conn = FakeConn()
    result = imap.fetch(conn, b"1")
    assert conn.calls == [("FETCH", b"1", "(INTERNALDATE BODY.PEEK[])")]
    assert "BODY.PEEK[]" in conn.calls[0][2]
    assert "bank@example.com" in result["from"]
    assert result["subject"] == "台新銀行對帳單"
    expected = int(datetime(2026, 12, 5, 10, 0, tzinfo=timezone(timedelta(hours=8))).timestamp())
    assert result["date"] == expected
    atts = dict(result["attachments"])
    assert set(atts) == {"對帳單.pdf", "附件.zip"}
    assert atts["對帳單.pdf"] == pdf
    assert atts["附件.zip"] == zip_bytes


def test_connect_selects_all_folder_readonly(monkeypatch):
    created = {}

    class FakeIMAP:
        def __init__(self, host, timeout=None):
            self.host = host
            self.login_args = None
            self.selected = None
            created["conn"] = self

        def login(self, address, password):
            self.login_args = (address, password)
            return ("OK", [b"Logged in"])

        def list(self, reference, pattern):
            assert reference == '""'
            assert pattern == "*"
            return (
                "OK",
                [
                    b'(\\HasNoChildren \\All) "/" "[Gmail]/&YkBnCZCuTvY-"',
                    b'(\\HasNoChildren) "/" "INBOX"',
                ],
            )

        def select(self, mailbox, readonly=False):
            self.selected = (mailbox, readonly)
            return ("OK", [b"1"])

        def logout(self):
            return ("BYE", [])

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeIMAP)
    conn = imap.connect("me@example.com", "pw")
    assert conn is created["conn"]
    assert conn.host == "imap.gmail.com"
    assert conn.login_args == ("me@example.com", "pw")
    assert conn.selected == ('"[Gmail]/&YkBnCZCuTvY-"', True)


def test_secrets_update_preserves_other_lines(tmp_path, monkeypatch):
    p = tmp_path / "secrets.env"
    original = [
        "# 註解",
        "ID_NUMBER=x",
        "GMAIL_ADDRESS=old@example.com",
        "BIRTHDAY=0101",
        "",
        "# 另一段註解",
    ]
    p.write_text("\n".join(original) + "\n", encoding="utf-8")
    monkeypatch.setattr(paths, "SECRETS", p)
    secrets_file.update({"GMAIL_ADDRESS": "new@example.com", "GMAIL_APP_PASSWORD": "abcdefghijklmnop"})
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "# 註解",
        "ID_NUMBER=x",
        "GMAIL_ADDRESS=new@example.com",
        "BIRTHDAY=0101",
        "",
        "# 另一段註解",
        "GMAIL_APP_PASSWORD=abcdefghijklmnop",
    ]
    assert p.stat().st_mode & 0o777 == 0o600
    assert secrets_file.load() == {
        "ID_NUMBER": "x",
        "GMAIL_ADDRESS": "new@example.com",
        "BIRTHDAY": "0101",
        "GMAIL_APP_PASSWORD": "abcdefghijklmnop",
    }


def test_archive_uses_imap_when_configured(tmp_path, monkeypatch):
    sec = tmp_path / "secrets.env"
    sec.write_text(
        "GMAIL_ADDRESS=me@example.com\nGMAIL_APP_PASSWORD=abcd efgh ijkl mnop\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "SECRETS", sec)
    monkeypatch.setattr(gmail_client, "INBOX", tmp_path / "inbox")
    key, address = next(iter(senders().items()))
    ts = int(datetime(2026, 12, 5, 10, 0, tzinfo=timezone(timedelta(hours=8))).timestamp())
    pdf = b"%PDF-1.4 fake statement"
    calls = {"connect": 0, "logout": 0, "search": [], "fetch": []}

    class FakeConn:
        def logout(self):
            calls["logout"] += 1

    def fake_connect(addr, password):
        calls["connect"] += 1
        assert (addr, password) == ("me@example.com", "abcdefghijklmnop")
        return FakeConn()

    def fake_search(conn, query):
        calls["search"].append(query)
        return [b"42"]

    def fake_fetch(conn, uid):
        calls["fetch"].append(uid)
        return {
            "from": f"Bank <{address}>",
            "date": ts,
            "attachments": [("對帳單.pdf", pdf)],
        }

    monkeypatch.setattr(imap, "connect", fake_connect)
    monkeypatch.setattr(imap, "search", fake_search)
    monkeypatch.setattr(imap, "fetch", fake_fetch)
    monkeypatch.setattr(imap, "uidvalidity", lambda conn: "12345")

    assert gmail_client.archive() == 1
    day = datetime.fromtimestamp(ts).strftime("%Y%m%d")
    dest = tmp_path / "inbox" / key / f"{day}_{hashlib.sha1(pdf).hexdigest()[:8]}_對帳單.pdf"
    assert dest.read_bytes() == pdf
    assert calls["connect"] == 1
    assert calls["logout"] == 1
    assert calls["search"] == [gmail_client.ARCHIVE_QUERY]
    assert calls["fetch"] == [b"42"]

    assert gmail_client.archive() == 0
    files = [p for p in (tmp_path / "inbox").rglob("*") if p.is_file() and p.name != ".imap_state.json"]
    assert files == [dest]
    assert calls["connect"] == 2
    assert calls["logout"] == 2
    assert calls["fetch"] == [b"42"]


def test_archive_fetches_only_new_uids(tmp_path, monkeypatch):
    sec = tmp_path / "secrets.env"
    sec.write_text(
        "GMAIL_ADDRESS=me@example.com\nGMAIL_APP_PASSWORD=abcd efgh ijkl mnop\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "SECRETS", sec)
    monkeypatch.setattr(gmail_client, "INBOX", tmp_path / "inbox")
    searches = [[b"5", b"9"], [b"5", b"9", b"12"]]
    fetched = []

    class FakeConn:
        def logout(self):
            pass

    monkeypatch.setattr(imap, "connect", lambda addr, password: FakeConn())
    monkeypatch.setattr(imap, "search", lambda conn, query: searches.pop(0))
    monkeypatch.setattr(imap, "uidvalidity", lambda conn: "12345")

    def fake_fetch(conn, uid):
        fetched.append(uid)
        return {"from": "Bank <bank@example.com>", "date": 1_700_000_000, "attachments": []}

    monkeypatch.setattr(imap, "fetch", fake_fetch)
    assert gmail_client.archive() == 0
    assert fetched == [b"5", b"9"]
    assert gmail_client.archive() == 0
    assert fetched == [b"5", b"9", b"12"]


def test_archive_rescans_when_query_or_uidvalidity_changes(tmp_path, monkeypatch):
    sec = tmp_path / "secrets.env"
    sec.write_text(
        "GMAIL_ADDRESS=me@example.com\nGMAIL_APP_PASSWORD=abcd efgh ijkl mnop\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "SECRETS", sec)
    monkeypatch.setattr(gmail_client, "INBOX", tmp_path / "inbox")
    fetched = []
    uidvalidity_value = ["1"]

    class FakeConn:
        def logout(self):
            pass

    monkeypatch.setattr(imap, "connect", lambda addr, password: FakeConn())
    monkeypatch.setattr(imap, "search", lambda conn, query: [b"5"])
    monkeypatch.setattr(imap, "uidvalidity", lambda conn: uidvalidity_value[0])

    def fake_fetch(conn, uid):
        fetched.append(uid)
        return {"from": "Bank <bank@example.com>", "date": 1_700_000_000, "attachments": []}

    monkeypatch.setattr(imap, "fetch", fake_fetch)
    assert gmail_client.archive() == 0
    assert fetched == [b"5"]

    uidvalidity_value[0] = "2"
    assert gmail_client.archive() == 0
    assert fetched == [b"5", b"5"]

    monkeypatch.setattr(gmail_client, "ARCHIVE_QUERY", gmail_client.ARCHIVE_QUERY + " newer_than:1d")
    assert gmail_client.archive() == 0
    assert fetched == [b"5", b"5", b"5"]


def test_archive_keeps_state_on_failure(tmp_path, monkeypatch):
    sec = tmp_path / "secrets.env"
    sec.write_text(
        "GMAIL_ADDRESS=me@example.com\nGMAIL_APP_PASSWORD=abcd efgh ijkl mnop\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "SECRETS", sec)
    monkeypatch.setattr(gmail_client, "INBOX", tmp_path / "inbox")
    searches = [[b"5", b"9"], [b"5", b"9", b"12"]]

    class FakeConn:
        def logout(self):
            pass

    monkeypatch.setattr(imap, "connect", lambda addr, password: FakeConn())
    monkeypatch.setattr(imap, "search", lambda conn, query: searches.pop(0))
    monkeypatch.setattr(imap, "uidvalidity", lambda conn: "12345")

    def fake_fetch(conn, uid):
        if uid == b"12":
            raise imaplib.IMAP4.error("boom")
        return {"from": "Bank <bank@example.com>", "date": 1_700_000_000, "attachments": []}

    monkeypatch.setattr(imap, "fetch", fake_fetch)
    gmail_client.archive()
    state_path = tmp_path / "inbox" / ".imap_state.json"
    assert json.loads(state_path.read_text(encoding="utf-8"))["last_uid"] == 9
    with pytest.raises(imaplib.IMAP4.error):
        gmail_client.archive()
    assert json.loads(state_path.read_text(encoding="utf-8"))["last_uid"] == 9


def test_uidvalidity_reads_select_response():
    class FakeConn:
        def __init__(self, reply):
            self.reply = reply

        def response(self, code):
            assert code == "UIDVALIDITY"
            return self.reply

    assert imap.uidvalidity(FakeConn(("UIDVALIDITY", [b"12345"]))) == "12345"
    assert imap.uidvalidity(FakeConn(("UIDVALIDITY", [None]))) is None
    assert imap.uidvalidity(FakeConn(("NO", []))) is None


@pytest.fixture
def running_server(tmp_path, monkeypatch):
    secret_path = tmp_path / "secrets.env"
    monkeypatch.setattr(paths, "SECRETS", secret_path)
    srv = web_server.ThreadingHTTPServer(("127.0.0.1", 0), web_server.Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv.server_address[1], secret_path
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def post(port, body, content_type="application/json", origin=None, path="/api/gmail/imap", host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": content_type}
    if origin is not None:
        headers["Origin"] = origin
    if host is not None:
        headers["Host"] = host
    data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
    conn.request("POST", path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    return resp.status, raw


def test_post_imap_rejects_cross_origin(running_server, monkeypatch):
    port, secret_path = running_server
    monkeypatch.setattr(imap, "verify", lambda address, password: None)
    body = {"email": "me@example.com", "password": "abcd efgh ijkl mnop"}
    status, raw = post(port, body, origin="http://evil.example")
    assert status == 403
    assert "error" in json.loads(raw)
    status, raw = post(port, body, content_type="text/plain")
    assert status == 415
    assert "error" in json.loads(raw)
    assert not secret_path.exists()


def test_post_imap_saves_on_success(running_server, monkeypatch):
    port, secret_path = running_server
    seen = []

    def fail_verify(address, password):
        seen.append((address, password))
        return "登入失敗：請確認 Gmail 已開啟兩步驟驗證，並使用應用程式密碼（不是 Google 帳號密碼）"

    monkeypatch.setattr(imap, "verify", fail_verify)
    body = {"email": "me@example.com", "password": "abcd efgh ijkl mnop"}
    status, raw = post(port, body)
    assert status == 400
    assert json.loads(raw)["error"].startswith("登入失敗")
    assert not secret_path.exists()
    assert seen == [("me@example.com", "abcdefghijklmnop")]

    monkeypatch.setattr(imap, "verify", lambda address, password: None)
    status, raw = post(port, body, origin=f"http://127.0.0.1:{port}")
    assert status == 200
    assert json.loads(raw) == {"state": "ok", "email": "me@example.com", "method": "imap"}
    saved = secrets_file.load(secret_path)
    assert saved == {"GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "abcdefghijklmnop"}
    assert secret_path.stat().st_mode & 0o777 == 0o600


class _NoConn:
    def __init__(self, typ, data):
        self.reply = (typ, data)

    def uid(self, *args):
        return self.reply

    def select(self, *args, **kw):
        return self.reply


def test_search_and_fetch_raise_on_no():
    with pytest.raises(imaplib.IMAP4.error):
        imap.search(_NoConn("NO", [b"bad query"]), "x")
    with pytest.raises(imaplib.IMAP4.error):
        imap.fetch(_NoConn("NO", [b"gone"]), b"1")
    assert imap.search(_NoConn("OK", [b"3 7"]), "x") == [b"3", b"7"]


def test_connect_raises_when_select_fails(monkeypatch):
    class FakeIMAP(_NoConn):
        def __init__(self, host, timeout=None):
            super().__init__("NO", [b"no such folder"])

        def login(self, *a):
            return ("OK", [])

        def list(self, *a):
            return ("OK", [])

    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeIMAP)
    with pytest.raises(imaplib.IMAP4.error):
        imap.connect("me@example.com", "pw")


def test_status_reports_missing_and_expired_imap(running_server, monkeypatch):
    port, secret_path = running_server

    def get():
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/api/gmail/status")
        r = c.getresponse()
        body = json.loads(r.read())
        c.close()
        return body

    assert get() == {"state": "missing", "email": None, "method": "imap"}
    secrets_file.update({"GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "pw"}, secret_path)
    monkeypatch.setattr(imap, "connect", lambda a, p: (_ for _ in ()).throw(imaplib.IMAP4.error("x")))
    assert get() == {"state": "expired", "email": "me@example.com", "method": "imap"}


def test_archive_without_credentials_exits(monkeypatch):
    monkeypatch.setattr(secrets_file, "load", lambda: {})
    with pytest.raises(SystemExit) as exc:
        gmail_client.archive()
    assert "應用程式密碼" in str(exc.value)
    assert "尚未授權" in str(exc.value)


def test_discover_without_credentials_exits(monkeypatch):
    monkeypatch.setattr(secrets_file, "load", lambda: {})
    with pytest.raises(SystemExit) as exc:
        gmail_client.discover()
    assert "應用程式密碼" in str(exc.value)


def test_oauth_start_returns_404(running_server):
    port, _ = running_server
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    for path in ("/oauth/start", "/oauth/callback"):
        c.request("GET", path)
        r = c.getresponse()
        r.read()
        assert r.status == 404
    c.close()


def test_post_imap_rejects_remote_host_and_bad_input(running_server, monkeypatch):
    port, secret_path = running_server
    monkeypatch.setattr(imap, "verify", lambda address, password: None)
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("POST", "/api/gmail/imap", body=b"{}", headers={"Host": "nas.example:8780", "Content-Type": "application/json"})
    assert c.getresponse().status == 403
    c.close()
    assert post(port, b"not json")[0] == 400
    assert post(port, {"email": "no-at-sign", "password": "pw"})[0] == 400
    assert post(port, {"email": "me@example.com", "password": "  "})[0] == 400
    assert post(port, {"email": "me@example.com", "password": "x" * 5000})[0] == 413
    assert not secret_path.exists()


def test_secrets_update_creates_private_dir(tmp_path):
    p = tmp_path / "new" / "secrets.env"
    secrets_file.update({"A": "1"}, p)
    assert p.read_text() == "A=1\n"
    assert p.parent.stat().st_mode & 0o777 == 0o700


def test_secrets_update_deletes_none_keys(tmp_path):
    p = tmp_path / "secrets.env"
    p.write_text(
        "# 註解\nID_NUMBER=x\nGMAIL_ADDRESS=me@example.com\nBIRTHDAY=0101\nGMAIL_APP_PASSWORD=pw\n",
        encoding="utf-8",
    )
    secrets_file.update({"GMAIL_ADDRESS": None, "GMAIL_APP_PASSWORD": None, "NOT_THERE": None}, p)
    assert p.read_text(encoding="utf-8") == "# 註解\nID_NUMBER=x\nBIRTHDAY=0101\n"
    assert p.stat().st_mode & 0o777 == 0o600
    secrets_file.update({"NOT_THERE": None}, p)
    assert p.read_text(encoding="utf-8") == "# 註解\nID_NUMBER=x\nBIRTHDAY=0101\n"


def test_post_disconnect_removes_gmail_credentials(running_server):
    port, secret_path = running_server
    secrets_file.update(
        {
            "ID_NUMBER": "x",
            "GMAIL_ADDRESS": "me@example.com",
            "GMAIL_APP_PASSWORD": "pw",
        },
        secret_path,
    )
    status, raw = post(port, {}, path="/api/gmail/disconnect")
    assert status == 200
    assert json.loads(raw) == {"state": "missing", "email": None, "method": "imap"}
    saved = secrets_file.load(secret_path)
    assert saved == {"ID_NUMBER": "x"}
    assert secret_path.stat().st_mode & 0o777 == 0o600
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", "/api/gmail/status")
    r = c.getresponse()
    body = json.loads(r.read())
    c.close()
    assert body == {"state": "missing", "email": None, "method": "imap"}


def test_post_disconnect_rejects_bad_requests(running_server):
    port, secret_path = running_server
    secrets_file.update(
        {"ID_NUMBER": "x", "GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "pw"},
        secret_path,
    )
    before = secret_path.read_text(encoding="utf-8")
    path = "/api/gmail/disconnect"
    assert post(port, {}, path=path, host="nas.example:8780")[0] == 403
    assert post(port, {}, path=path, origin="http://evil.example")[0] == 403
    status, raw = post(port, {}, path=path, content_type="text/plain")
    assert status == 415
    assert "error" in json.loads(raw)
    assert secret_path.read_text(encoding="utf-8") == before


def test_store_skips_same_content_with_other_date(tmp_path, monkeypatch):
    from gmail import client
    monkeypatch.setattr(client, "INBOX", tmp_path)
    assert client.store("k", "20261106", "a.pdf", b"x")
    assert not client.store("k", "20261107", "a.pdf", b"x")
    assert client.store("k", "20261107", "a.pdf", b"y")
    assert len(list((tmp_path / "k").iterdir())) == 2


def test_discover_groups_by_sender(monkeypatch, capsys):
    monkeypatch.setattr(secrets_file, "load", lambda: {"GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "pw"})

    class FakeConn:
        def logout(self):
            pass

    monkeypatch.setattr(imap, "connect", lambda a, p: FakeConn())
    monkeypatch.setattr(imap, "search", lambda conn, q: [str(i).encode() for i in range(250)])
    seen = []

    def fake_fetch(conn, uid):
        seen.append(uid)
        n = int(uid)
        return {"from": "A <a@x>" if n % 2 else "B <b@x>", "date": 1_700_000_000 + n, "subject": f"s{n}",
                "attachments": [("f.pdf", b"x")]}

    monkeypatch.setattr(imap, "fetch", fake_fetch)
    gmail_client.discover()
    out = capsys.readouterr().out
    assert seen[0] == b"50" and len(seen) == 200
    assert "共 200 封，2 個寄件人" in out
    assert "s249" in out and "s248" in out


def test_post_disconnect_bad_body_and_write_error(running_server, monkeypatch):
    port, secret_path = running_server
    secrets_file.update({"GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "pw"}, secret_path)
    before = secret_path.read_text(encoding="utf-8")
    path = "/api/gmail/disconnect"
    assert post(port, b"not json", path=path)[0] == 400
    assert post(port, [], path=path)[0] == 400
    assert post(port, b"x" * 5000, path=path)[0] == 413
    assert secret_path.read_text(encoding="utf-8") == before

    def boom(values, path=None):
        raise PermissionError("ro")

    monkeypatch.setattr(secrets_file, "update", boom)
    status, raw = post(port, {}, path=path)
    assert status == 500
    assert "error" in json.loads(raw)


def test_post_unknown_path_404(running_server):
    port, _ = running_server
    assert post(port, {}, path="/api/gmail/other")[0] == 404


def _archive_env(tmp_path, monkeypatch, searches, uidv: str | None = "1"):
    sec = tmp_path / "secrets.env"
    sec.write_text("GMAIL_ADDRESS=me@example.com\nGMAIL_APP_PASSWORD=abcdefghijklmnop\n", encoding="utf-8")
    monkeypatch.setattr(paths, "SECRETS", sec)
    monkeypatch.setattr(gmail_client, "INBOX", tmp_path / "inbox")
    fetched = []

    class FakeConn:
        def logout(self):
            pass

    monkeypatch.setattr(imap, "connect", lambda addr, password: FakeConn())
    monkeypatch.setattr(imap, "search", lambda conn, query: searches.pop(0))
    monkeypatch.setattr(imap, "uidvalidity", lambda conn: uidv)

    def fake_fetch(conn, uid):
        fetched.append(uid)
        return {"from": "Bank <bank@example.com>", "date": 1_700_000_000, "attachments": []}

    monkeypatch.setattr(imap, "fetch", fake_fetch)
    return sec, fetched


def test_archive_rescans_after_address_change(tmp_path, monkeypatch):
    sec, fetched = _archive_env(tmp_path, monkeypatch, [[b"5"], [b"5"]])
    gmail_client.archive()
    sec.write_text("GMAIL_ADDRESS=other@example.com\nGMAIL_APP_PASSWORD=abcdefghijklmnop\n", encoding="utf-8")
    gmail_client.archive()
    assert fetched == [b"5", b"5"]


def test_archive_always_rescans_without_uidvalidity(tmp_path, monkeypatch):
    _, fetched = _archive_env(tmp_path, monkeypatch, [[b"5"], [b"5"]], uidv=None)
    gmail_client.archive()
    gmail_client.archive()
    assert fetched == [b"5", b"5"]


def test_archive_keeps_watermark_when_search_shrinks(tmp_path, monkeypatch):
    _, fetched = _archive_env(tmp_path, monkeypatch, [[], [b"5", b"9"], [b"5"], [b"5", b"9"]])
    gmail_client.archive()
    state_path = tmp_path / "inbox" / ".imap_state.json"
    assert json.loads(state_path.read_text(encoding="utf-8"))["last_uid"] == 0
    gmail_client.archive()
    gmail_client.archive()
    assert json.loads(state_path.read_text(encoding="utf-8"))["last_uid"] == 9
    gmail_client.archive()
    assert fetched == [b"5", b"9"]


@pytest.mark.parametrize("content", ["", "{broken", "[1, 2]", '{"address": "me@example.com", "uidvalidity": "1", "last_uid": "x"}'])
def test_archive_treats_bad_state_as_full_scan(tmp_path, monkeypatch, content):
    _, fetched = _archive_env(tmp_path, monkeypatch, [[b"5"]])
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / ".imap_state.json").write_text(
        content.replace('"last_uid"', f'"query": {json.dumps(gmail_client.ARCHIVE_QUERY)}, "last_uid"'), encoding="utf-8"
    )
    gmail_client.archive()
    assert fetched == [b"5"]


def test_archive_state_file_is_private(tmp_path, monkeypatch):
    _archive_env(tmp_path, monkeypatch, [[b"5"]])
    gmail_client.archive()
    assert (tmp_path / "inbox").stat().st_mode & 0o777 == 0o700
    assert (tmp_path / "inbox" / ".imap_state.json").stat().st_mode & 0o777 == 0o600
