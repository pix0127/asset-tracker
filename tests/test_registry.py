import types

import pytest

import parsers


def mod(**kw):
    source = {
        "folder": "bank",
        "sender": "s@example.com",
        "match": None,
        "save": "bank",
        "bank": "bank",
        "label": None,
    }
    source.update(kw)
    return types.SimpleNamespace(SOURCE=source)


def test_pick_single_match(monkeypatch):
    m = mod(match="stmt")
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.pick("bank", "stmt.pdf") == [m]


def test_pick_folder_mismatch(monkeypatch):
    m = mod(folder="bank")
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.pick("other", "stmt.pdf") == []


def test_pick_match_mismatch(monkeypatch):
    m = mod(match="stmt")
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.pick("bank", "other.pdf") == []


def test_pick_two_matches(monkeypatch):
    a = mod()
    b = mod()
    monkeypatch.setattr(parsers, "SOURCES", [a, b])
    assert parsers.pick("bank", "a.pdf") == [a, b]


def test_pick_ext_mismatch(monkeypatch):
    m = mod()
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.pick("bank", "a.zip") == []


def test_pick_ext_case_insensitive(monkeypatch):
    m = mod(ext=".zip")
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.pick("bank", "a.ZIP") == [m]


def test_pick_accepts_overrides_match(monkeypatch):
    m = types.SimpleNamespace(SOURCE=mod(match="never").SOURCE, accepts=lambda name: True)
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.pick("bank", "a.pdf") == [m]


def test_extensions(monkeypatch):
    m1 = mod()
    m2 = mod(folder="z", ext=".zip")
    monkeypatch.setattr(parsers, "SOURCES", [m1])
    assert parsers.extensions() == {".pdf"}
    monkeypatch.setattr(parsers, "SOURCES", [m1, m2])
    assert parsers.extensions() == {".pdf", ".zip"}


def test_senders_same_sender(monkeypatch):
    a = mod(folder="bank", sender="s@example.com")
    b = mod(folder="bank", sender="s@example.com", bank="bank2")
    monkeypatch.setattr(parsers, "SOURCES", [a, b])
    assert parsers.senders() == {"bank": "s@example.com"}


def test_senders_conflict(monkeypatch):
    a = mod(folder="bank", sender="s@example.com")
    b = mod(folder="bank", sender="t@example.com")
    monkeypatch.setattr(parsers, "SOURCES", [a, b])
    with pytest.raises(ValueError):
        parsers.senders()


def test_labels_skips_none(monkeypatch):
    a = mod(bank="a", label="A")
    b = mod(bank="b", label=None)
    monkeypatch.setattr(parsers, "SOURCES", [a, b])
    assert parsers.labels() == {"a": "A"}


def test_institution_declared(monkeypatch):
    m = mod(bank="b", institution="inst")
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.institution("b") == "inst"


def test_institution_undeclared(monkeypatch):
    m = mod(bank="b")
    monkeypatch.setattr(parsers, "SOURCES", [m])
    assert parsers.institution("b") == "b"


def test_institution_unknown(monkeypatch):
    monkeypatch.setattr(parsers, "SOURCES", [mod(bank="b")])
    assert parsers.institution("zzz") == "zzz"


def test_settlement_memos(monkeypatch):
    a = mod(bank="a", settlement_memos=["m1", "m2"])
    b = mod(bank="b")
    monkeypatch.setattr(parsers, "SOURCES", [a, b])
    memos = parsers.settlement_memos()
    assert memos == {"a": ["m1", "m2"]}
    assert isinstance(memos["a"], list)
