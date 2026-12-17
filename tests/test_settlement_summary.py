import parsers
from store import db


def tank(conn, seq):
    return conn.execute(
        "INSERT INTO statements (sha256, bank, ref_date, source) VALUES (?,?,?,?)",
        (f"sha{seq}", "bankA", f"2026-03-{seq:02d}", "test"),
    ).lastrowid


def add_balance(conn, seq, as_of, amount=100000):
    sid = tank(conn, seq)
    conn.execute(
        "INSERT INTO balances VALUES (?,?,?,?,?,?,?,?)",
        (sid, "bankA", "acct1", "活存", "TWD", as_of, amount, amount),
    )


def add_hold(conn, seq):
    sid = tank(conn, seq)
    conn.execute(
        "INSERT INTO holdings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, "bankA", "", "2026-03-06", "0050", "元大台灣50", "TWD", 1, 0, 0, None, 0, 0),
    )


def add_settlement(conn, seq, td, sd, amount):
    sid = tank(conn, seq)
    conn.execute(
        "INSERT INTO settlements VALUES (?,?,?,?,?)",
        (sid, "fubon_sec_settle", td, sd, amount),
    )


def pending_parts(day):
    return [p for p in day["parts"] if p["label"] == "未交割股款（估計）"]


def test_settlement_pending_and_covered(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "settlement_memos", lambda: {"bankA": ["證券交割"]})
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    add_hold(conn, 2)
    add_settlement(conn, 3, "2026-03-05", "2026-03-09", -50100)
    conn.commit()

    s = db.summary(conn)
    by_date = {d["date"]: d for d in s["series"]}
    parts = pending_parts(by_date["2026-03-06"])
    assert len(parts) == 1
    assert parts[0]["v"] == -50100
    assert parts[0]["bank"] == "bankA"
    for d in s["series"]:
        if d["date"] < "2026-03-05":
            assert pending_parts(d) == []

    add_balance(conn, 4, "2026-03-10")
    conn.commit()
    s = db.summary(conn)
    by_date = {d["date"]: d for d in s["series"]}
    assert pending_parts(by_date["2026-03-06"])[0]["v"] == -50100
    assert "2026-03-10" in by_date
    assert pending_parts(by_date["2026-03-10"]) == []


def test_rebuild_cascade(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    add_settlement(conn, 1, "2026-03-05", "2026-03-09", -50100)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM settlements").fetchone()[0] == 1
    conn.execute("DELETE FROM statements")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM settlements").fetchone()[0] == 0


def test_pending_stays_until_bank_covers_settle_date(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "settlement_memos", lambda: {"bankA": ["證券交割"]})
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    add_settlement(conn, 3, "2026-03-05", "2026-03-09", -50100)
    sid = tank(conn, 4)
    conn.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "", "2026-03-11", "0050", "x", "TWD", 1, 0, 0, None, 0, 0))
    conn.commit()
    by_date = {d["date"]: d for d in db.summary(conn)["series"]}
    assert pending_parts(by_date["2026-03-11"])[0]["v"] == -50100
    add_balance(conn, 5, "2026-03-09")
    conn.commit()
    by_date = {d["date"]: d for d in db.summary(conn)["series"]}
    assert pending_parts(by_date["2026-03-11"]) == []
    assert pending_parts(by_date["2026-03-09"]) == []


def test_notice_not_double_counted_with_monthly_trades(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "settlement_memos", lambda: {"bankA": ["證券交割"]})
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    add_hold(conn, 2)
    add_settlement(conn, 3, "2026-03-05", "2026-03-09", -50100)
    sid = tank(conn, 4)
    conn.execute("INSERT INTO stock_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "secA", "2026-03-05", "2026-03-09", "buy", "x", 1000, 50, 50000, 100, 0, 0, 50100, 0))
    sid = tank(conn, 9)
    conn.execute("INSERT INTO transactions (statement_id,bank,account,currency,date,summary,memo,kind,amount,amount_twd,category)"
                 " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "acct1", "TWD", "2026-03-09", "股款交割", "證券交割", "bank", -50100, -50100, "securities"))
    conn.commit()
    parts = pending_parts({d["date"]: d for d in db.summary(conn)["series"]}["2026-03-06"])
    assert [(p["bank"], p["v"]) for p in parts] == [("bankA", -50100)]


def test_save_settlements_roundtrip(tmp_path):
    from parsers.fubon_sec_settle import Settlement, Statement
    from decimal import Decimal
    conn = db.connect(tmp_path / "t.db")
    st = Statement(trade_date="2026-03-05", settlements=[Settlement("2026-03-05", "2026-03-09", Decimal("-50100"))])
    db.save_settlements(conn, "sha", "fubon_sec/a.pdf", st)
    assert [tuple(r) for r in conn.execute("SELECT bank, trade_date, settle_date, amount FROM settlements")] == [
        ("fubon_sec_settle", "2026-03-05", "2026-03-09", -50100.0)]
    assert tuple(conn.execute("SELECT bank, ref_date FROM statements").fetchone()) == ("fubon_sec_settle", "2026-03-05")


def test_credit_trade_does_not_affect_rewind(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    sid = tank(conn, 2)
    conn.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "", "2026-03-06", "0050", "x", "TWD", 2000, 10, 20000, 1, 20000, 0))
    sid = tank(conn, 3)
    conn.execute("INSERT INTO stock_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "2026-03-05", "2026-03-09", "short", "x", 1000, 50, 50000, 50, 0, 0, 50100, 100613))
    conn.execute("INSERT INTO price_history VALUES (?,?,?)", ("0050", "2026-03-01", 10))
    conn.commit()
    by_date = {d["date"]: d for d in db.summary(conn)["series"]}
    holds = [p for p in by_date["2026-03-02"]["parts"] if p["kind"] == "hold"]
    assert holds[0]["v"] == 20000


def test_credit_receivable_pending(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "settlement_memos", lambda: {"bankA": ["證券交割"]})
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    add_hold(conn, 2)
    sid = tank(conn, 3)
    conn.execute("INSERT INTO stock_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "secA", "2026-03-05", "2026-03-09", "cover", "x", 5000, 40, 200000, 200, 0, 200000, 0, 456951))
    sid = tank(conn, 4)
    conn.execute("INSERT INTO transactions (statement_id,bank,account,currency,date,summary,memo,kind,amount,amount_twd,category)"
                 " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "acct1", "TWD", "2026-03-09", "股款交割", "證券交割", "bank", 200000, 200000, "securities"))
    conn.commit()
    by_date = {d["date"]: d for d in db.summary(conn)["series"]}
    assert pending_parts(by_date["2026-03-06"]) == [
        {"kind": "acct", "bank": "bankA", "label": "未交割股款（估計）", "v": 200000, "est": True}]
    assert pending_parts(by_date["2026-03-02"]) == []


def test_holding_cash_reprice(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    sid = tank(conn, 2)
    conn.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "", "2026-03-06", "0050", "x（融券）", "TWD", -1000, 50, 45000, 1, 45000, 95000))
    conn.execute("INSERT INTO price_history VALUES (?,?,?)", ("0050", "2026-03-06", 40))
    conn.commit()
    s = db.summary(conn)
    assert s["holdings"][0]["market_value_twd"] == 55000
    by_date = {d["date"]: d for d in s["series"]}
    holds = [p for p in by_date["2026-03-06"]["parts"] if p["kind"] == "hold"]
    assert holds[0]["v"] == 55000


def test_bank_receivable_not_double_counted_with_trades(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "settlement_memos", lambda: {"bankA": ["證券交割"]})
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-06")
    sid = tank(conn, 2)
    conn.execute("INSERT INTO stock_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "secA", "2026-03-05", "2026-03-09", "cover", "x", 5000, 40, 200000, 200, 0, 200000, 0, 456951))
    sid = tank(conn, 3)
    conn.execute("INSERT INTO transactions (statement_id,bank,account,currency,date,summary,memo,kind,amount,amount_twd,category)"
                 " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "acct1", "TWD", "2026-03-09", "股款交割", "證券交割", "bank", 200000, 200000, "securities"))
    conn.commit()
    day = {d["date"]: d for d in db.summary(conn)["series"]}["2026-03-06"]
    assert sum(p["v"] for p in day["parts"] if p.get("est")) == 200000


def test_credit_holding_kept_before_snapshot(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    sid = tank(conn, 2)
    conn.execute("INSERT INTO holdings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "", "2026-03-06", "0050", "x（融券）", "TWD", -1000, 50, 45000, 1, 45000, 95000))
    conn.execute("INSERT INTO price_history VALUES (?,?,?)", ("0050", "2026-03-01", 40))
    conn.commit()
    day = {d["date"]: d for d in db.summary(conn)["series"]}["2026-03-02"]
    assert [p["v"] for p in day["parts"] if p["kind"] == "hold"] == [55000]


def test_credit_net_offsets_sell_proceeds(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "settlement_memos", lambda: {"bankA": ["證券交割"]})
    conn = db.connect(tmp_path / "t.db")
    add_balance(conn, 1, "2026-03-02")
    add_hold(conn, 2)
    sid = tank(conn, 3)
    conn.execute("INSERT INTO stock_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "secA", "2026-03-05", "2026-03-09", "cover", "x", 5000, 40, 200000, 200, 0, 200000, 0, 456951))
    conn.execute("INSERT INTO stock_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "secA", "2026-03-05", "2026-03-09", "sell", "y", 1000, 50, 50000, 70, 150, 49780, 0, 0))
    sid = tank(conn, 4)
    conn.execute("INSERT INTO transactions (statement_id,bank,account,currency,date,summary,memo,kind,amount,amount_twd,category)"
                 " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "bankA", "acct1", "TWD", "2026-03-09", "股款交割", "證券交割", "bank", 249780, 249780, "securities"))
    conn.commit()
    day = {d["date"]: d for d in db.summary(conn)["series"]}["2026-03-06"]
    assert pending_parts(day)[0]["v"] == 249780
