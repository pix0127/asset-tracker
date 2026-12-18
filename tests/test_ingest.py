import hashlib
import types

import pytest

import parsers
from store import db, ingest


def source(**kw):
    s = {
        "folder": "bank",
        "sender": "s@example.com",
        "match": None,
        "save": "fake",
        "bank": "bank",
        "label": None,
    }
    s.update(kw)
    return s


def write_pdf(tmp_path, folder="bank", name="a.pdf"):
    p = tmp_path / folder / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"fake bytes")
    return p


def logs(conn):
    return conn.execute("SELECT status, message FROM ingest_log").fetchall()


def st(warnings=None):
    return types.SimpleNamespace(warnings=warnings or [])


def test_ingest_ok(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    record = []
    s = st()
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)
    m = types.SimpleNamespace(SOURCE=source(save="fake"), parse=lambda p: record.append(("parse", p)) or s)
    monkeypatch.setattr(parsers, "SOURCES", [m])
    monkeypatch.setattr(db, "save_fake", lambda conn, sha, src, s: record.append(("save", sha, src, s)), raising=False)
    assert ingest.ingest_file(conn, path, {}) == "入庫"
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert record == [("parse", path), ("save", sha, "bank/a.pdf", s)]
    rows = logs(conn)
    assert len(rows) == 1
    assert rows[0]["status"] == "ok"


def test_ingest_already_done(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    db.log(conn, sha, "bank/a.pdf", "ok")
    calls = []
    m = types.SimpleNamespace(SOURCE=source(save="fake"), parse=lambda p: calls.append(p) or st())
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert ingest.ingest_file(conn, path, {}) == "已處理"
    assert calls == []


def test_ingest_already_skipped(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    db.log(conn, sha, "bank/a.pdf", "skipped", "x")
    calls = []
    m = types.SimpleNamespace(SOURCE=source(save="fake"), parse=lambda p: calls.append(p) or st())
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert ingest.ingest_file(conn, path, {}) == "已處理"
    assert calls == []


def test_ingest_second_call(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    calls = []
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)
    m = types.SimpleNamespace(SOURCE=source(save="fake"), parse=lambda p: calls.append(p) or st())
    monkeypatch.setattr(parsers, "SOURCES", [m])
    monkeypatch.setattr(db, "save_fake", lambda *a: None, raising=False)
    assert ingest.ingest_file(conn, path, {}) == "入庫"
    assert ingest.ingest_file(conn, path, {}) == "已處理"
    assert len(calls) == 1


def test_ingest_out_of_scope(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path, folder="other")
    monkeypatch.setattr(parsers, "SOURCES", [types.SimpleNamespace(SOURCE=source())])
    assert ingest.ingest_file(conn, path, {}) == "略過"
    rows = logs(conn)
    assert rows[0]["status"] == "skipped"
    assert rows[0]["message"] == "不在目前範圍"


def test_ingest_multiple_parsers(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    a = types.SimpleNamespace(SOURCE=source(), __name__="parsers.a")
    b = types.SimpleNamespace(SOURCE=source(), __name__="parsers.b")
    monkeypatch.setattr(parsers, "SOURCES", [a, b])
    assert ingest.ingest_file(conn, path, {}) == "失敗"
    rows = logs(conn)
    assert rows[0]["status"] == "error"
    assert rows[0]["message"].startswith("多個 parser 符合：")


def test_ingest_load_used(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    calls = []
    s = st()

    def bad_parse(p):
        pytest.fail("parse should not be called")

    m = types.SimpleNamespace(
        SOURCE=source(save="fake"),
        load=lambda p, secrets: calls.append((p, secrets)) or s,
        parse=bad_parse,
    )
    monkeypatch.setattr(parsers, "SOURCES", [m])
    monkeypatch.setattr(db, "save_fake", lambda *a: None, raising=False)
    assert ingest.ingest_file(conn, path, {"k": "v"}) == "入庫"
    assert calls == [(path, {"k": "v"})]


def test_ingest_exception(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)

    def boom(p, secrets):
        raise ValueError("xxx")

    m = types.SimpleNamespace(SOURCE=source(), load=boom)
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert ingest.ingest_file(conn, path, {}) == "失敗"
    rows = logs(conn)
    assert rows[0]["status"] == "error"
    assert rows[0]["message"] == "ValueError: xxx"


def test_ingest_skip_reason(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    saved = []
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)
    m = types.SimpleNamespace(
        SOURCE=source(save="fake"),
        parse=lambda p: st(),
        skip_reason=lambda s: "重複",
    )
    monkeypatch.setattr(parsers, "SOURCES", [m])
    monkeypatch.setattr(db, "save_fake", lambda *a: saved.append(a), raising=False)
    assert ingest.ingest_file(conn, path, {}) == "略過"
    rows = logs(conn)
    assert rows[0]["status"] == "skipped"
    assert rows[0]["message"] == "重複"
    assert saved == []


def test_ingest_warnings(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    order = []
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)
    m = types.SimpleNamespace(
        SOURCE=source(save="fake"),
        parse=lambda p: st(["w1", "w2"]),
        prepare=lambda conn, s: order.append("prepare"),
    )
    monkeypatch.setattr(parsers, "SOURCES", [m])
    monkeypatch.setattr(db, "save_fake", lambda *a: order.append("save"), raising=False)
    assert ingest.ingest_file(conn, path, {}) == "有警告，未入庫"
    rows = logs(conn)
    assert rows[0]["status"] == "warning"
    assert rows[0]["message"] == "w1; w2"
    assert order == []


def test_ingest_prepare_before_saver(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    order = []
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)
    m = types.SimpleNamespace(
        SOURCE=source(save="fake"),
        parse=lambda p: st(),
        prepare=lambda conn, s: order.append("prepare"),
    )
    monkeypatch.setattr(parsers, "SOURCES", [m])
    monkeypatch.setattr(db, "save_fake", lambda conn, sha, src, s: order.append("save"), raising=False)
    assert ingest.ingest_file(conn, path, {}) == "入庫"
    assert order == ["prepare", "save"]


@pytest.mark.parametrize("which", ["one", "two"])
def test_ingest_saver_selected_by_source(monkeypatch, tmp_path, which):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    hit = []
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)

    def rec(tag):
        return lambda conn, sha, src, s: hit.append((tag, sha, src, s))

    monkeypatch.setattr(db, "save_one", rec("one"), raising=False)
    monkeypatch.setattr(db, "save_two", rec("two"), raising=False)
    s = st()
    m = types.SimpleNamespace(SOURCE=source(save=which), parse=lambda p: s)
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert ingest.ingest_file(conn, path, {}) == "入庫"
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert hit == [(which, sha, "bank/a.pdf", s)]


def test_ingest_retries_out_of_scope_when_parser_added(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "t.db")
    path = write_pdf(tmp_path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    db.log(conn, sha, "bank/a.pdf", "skipped", db.OUT_OF_SCOPE)
    monkeypatch.setattr(ingest, "decrypt", lambda path, secrets, tmp: path)
    m = types.SimpleNamespace(SOURCE=source(save="fake"), parse=lambda p: st())
    monkeypatch.setattr(parsers, "SOURCES", [m])
    monkeypatch.setattr(db, "save_fake", lambda *a: None, raising=False)
    assert ingest.ingest_file(conn, path, {}) == "入庫"


def test_run_returns_counts(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    inbox = tmp_path / "inbox"
    (inbox / "bank").mkdir(parents=True)
    (inbox / "bank" / "a.pdf").write_bytes(b"fake bytes")
    assert ingest.run(conn, inbox, {}) == {"略過": 1}
