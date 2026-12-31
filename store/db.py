import re
import sqlite3
from bisect import bisect_right
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import parsers
from paths import DB

SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes (
    ticker TEXT PRIMARY KEY,
    currency TEXT NOT NULL,
    price REAL NOT NULL,
    price_date TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_history (
    ticker TEXT NOT NULL,
    date TEXT NOT NULL,
    close REAL NOT NULL,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS statements (
    id INTEGER PRIMARY KEY,
    sha256 TEXT UNIQUE NOT NULL,
    bank TEXT NOT NULL,
    ref_date TEXT NOT NULL,
    source TEXT,
    imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
    account TEXT NOT NULL DEFAULT '',
    UNIQUE (bank, ref_date, account)
);
CREATE TABLE IF NOT EXISTS balances (
    statement_id INTEGER NOT NULL REFERENCES statements(id) ON DELETE CASCADE,
    bank TEXT NOT NULL,
    account TEXT NOT NULL,
    product TEXT,
    currency TEXT NOT NULL,
    as_of TEXT NOT NULL,
    balance REAL NOT NULL,
    balance_twd REAL
);
CREATE TABLE IF NOT EXISTS liabilities (
    statement_id INTEGER NOT NULL REFERENCES statements(id) ON DELETE CASCADE,
    bank TEXT NOT NULL,
    statement_date TEXT NOT NULL,
    due_date TEXT,
    total_due REAL NOT NULL,
    new_charges REAL,
    paid REAL,
    min_due REAL
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    statement_id INTEGER NOT NULL REFERENCES statements(id) ON DELETE CASCADE,
    bank TEXT NOT NULL,
    account TEXT NOT NULL,
    currency TEXT NOT NULL,
    date TEXT NOT NULL,
    summary TEXT,
    memo TEXT,
    kind TEXT NOT NULL,
    amount REAL NOT NULL,
    amount_twd REAL,
    category TEXT
);
CREATE INDEX IF NOT EXISTS tx_date ON transactions(date);
CREATE TABLE IF NOT EXISTS holdings (
    statement_id INTEGER NOT NULL REFERENCES statements(id) ON DELETE CASCADE,
    bank TEXT NOT NULL,
    account TEXT NOT NULL DEFAULT '',
    as_of TEXT NOT NULL,
    ticker TEXT NOT NULL,
    name TEXT,
    currency TEXT NOT NULL,
    shares REAL NOT NULL,
    price REAL,
    market_value REAL,
    fx REAL,
    market_value_twd REAL,
    cash REAL
);
CREATE TABLE IF NOT EXISTS stock_trades (
    statement_id INTEGER NOT NULL REFERENCES statements(id) ON DELETE CASCADE,
    bank TEXT NOT NULL,
    date TEXT NOT NULL,
    settle_date TEXT,
    side TEXT NOT NULL,
    name TEXT NOT NULL,
    shares REAL NOT NULL,
    price REAL,
    amount REAL,
    fee REAL,
    tax REAL,
    receivable REAL,
    payable REAL,
    credit REAL
);
CREATE TABLE IF NOT EXISTS settlements (
    statement_id INTEGER NOT NULL REFERENCES statements(id) ON DELETE CASCADE,
    bank TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    settle_date TEXT NOT NULL,
    amount REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ingest_log (
    sha256 TEXT PRIMARY KEY,
    source TEXT,
    status TEXT NOT NULL,
    message TEXT,
    at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

OUT_OF_SCOPE = "不在目前範圍"
SEC_WORDS = re.compile(r"股款|證券|交割")
CARD_WORDS = re.compile(r"卡費|信用卡")


def connect(path=None):
    path = Path(path or DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    for table, col in (("stock_trades", "credit"), ("holdings", "cash")):
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} REAL")
    conn.execute("UPDATE stock_trades SET side = CASE side WHEN '普買' THEN 'buy' WHEN '普賣' THEN 'sell' ELSE side END "
                 "WHERE side IN ('普買', '普賣')")
    conn.commit()
    path.chmod(0o600)
    return conn


def f(x):
    return None if x is None or x == "" else float(Decimal(str(x)))


def log(conn, sha, source, status, message=""):
    conn.execute(
        "INSERT OR REPLACE INTO ingest_log (sha256, source, status, message) VALUES (?,?,?,?)",
        (sha, source, status, message),
    )
    conn.commit()


def is_done(conn, sha):
    r = conn.execute("SELECT status, message FROM ingest_log WHERE sha256=?", (sha,)).fetchone()
    return bool(r) and (r["status"] == "ok" or (r["status"] == "skipped" and r["message"] != OUT_OF_SCOPE))


def _new_statement(conn, sha, bank, ref_date, source, account=""):
    old = conn.execute(
        "SELECT id FROM statements WHERE bank=? AND ref_date=? AND account=?", (bank, ref_date, account)
    ).fetchone()
    if old:
        conn.execute("DELETE FROM statements WHERE id=?", (old["id"],))
    return conn.execute(
        "INSERT INTO statements (sha256, bank, ref_date, source, account) VALUES (?,?,?,?,?)",
        (sha, bank, ref_date, source, account)
    ).lastrowid


def _rate_table(st):
    rates = {k: Decimal(v) for k, v in getattr(st, "rates", {}).items()}
    for a in st.accounts:
        r = getattr(a, "rate", None)
        if r:
            rates[a.currency] = Decimal(str(r))
    return rates


def save_bank(conn, sha, source, st):
    sid = _new_statement(conn, sha, st.bank, st.period_end, source)
    as_of = getattr(st, "as_of", "") or st.period_end
    rates = _rate_table(st)
    others = [a for a in st.accounts if a.currency != "TWD" and getattr(a, "balance_twd", None) is None]
    twd_sum = sum((Decimal(str(a.balance)) for a in st.accounts if a.currency == "TWD"), Decimal(0))
    for a in st.accounts:
        bal = Decimal(str(a.balance))
        if a.currency == "TWD":
            twd = bal
        elif getattr(a, "balance_twd", None) is not None:
            twd = Decimal(str(a.balance_twd))
        elif bal == 0:
            twd = Decimal(0)
        elif a.currency in rates:
            twd = (bal * rates[a.currency]).quantize(Decimal(1))
        elif len(others) == 1 and st.total_assets_twd is not None:
            twd = Decimal(str(st.total_assets_twd)) - twd_sum
        else:
            twd = None
        conn.execute(
            "INSERT INTO balances VALUES (?,?,?,?,?,?,?,?)",
            (sid, st.bank, a.account, a.product, a.currency, as_of, f(bal), f(twd)),
        )
    for t in st.transactions:
        cur = getattr(t, "currency", None) or "TWD"
        amt = Decimal(str(t.deposit)) - Decimal(str(t.withdrawal))
        rate = Decimal(1) if cur == "TWD" else rates.get(cur)
        conn.execute(
            "INSERT INTO transactions (statement_id,bank,account,currency,date,summary,memo,kind,amount,amount_twd)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (sid, st.bank, t.account, cur, t.date, t.summary, getattr(t, "memo", "") or getattr(t, "counterparty", ""),
             "bank", f(amt), f(amt * rate) if rate else None),
        )
    conn.commit()


def save_card(conn, sha, source, st):
    sid = _new_statement(conn, sha, st.bank, st.statement_date, source)
    s = st.summary
    conn.execute(
        "INSERT INTO liabilities VALUES (?,?,?,?,?,?,?,?)",
        (sid, st.bank, st.statement_date, st.due_date or None, f(s.get("total_due")) or 0.0,
         f(s.get("new_charges")), f(s.get("paid")), f(s.get("min_due"))),
    )
    for t in st.transactions:
        amt = Decimal(str(t.amount_twd))
        conn.execute(
            "INSERT INTO transactions (statement_id,bank,account,currency,date,summary,memo,kind,amount,amount_twd)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (sid, st.bank, f"卡 {t.card}" if t.card else "卡 —", "TWD", t.date, t.description,
             "".join([t.country, f" {t.currency} {t.foreign_amount}" if t.foreign_amount else ""]).strip(),
             t.kind, f(-amt), f(-amt)),
        )
    conn.commit()


def save_holdings(conn, sha, source, st):
    sid = _new_statement(conn, sha, st.bank, st.as_of, source, st.account)
    for h in st.holdings:
        conn.execute(
            "INSERT INTO holdings (statement_id, bank, account, as_of, ticker, name, currency, shares, price, market_value,"
            " fx, market_value_twd, cash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, st.bank, st.account, st.as_of, h.ticker, h.name, h.currency, f(h.shares), f(h.price), f(h.market_value),
             f(h.fx), f(h.market_value_twd), f(getattr(h, "cash", 0))),
        )
    conn.commit()


def save_trades(conn, sha, source, st):
    sid = _new_statement(conn, sha, st.bank, st.period_end, source)
    for t in st.trades:
        conn.execute(
            "INSERT INTO stock_trades (statement_id, bank, date, settle_date, side, name, shares, price, amount, fee, tax,"
            " receivable, payable, credit) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, st.bank, t.date, t.settle_date, t.side, t.name, f(t.shares), f(t.price), f(t.amount), f(t.fee),
             f(t.tax), f(t.receivable), f(t.payable), f(getattr(t, "credit", 0))),
        )
    conn.commit()


def save_tw(conn, sha, source, st):
    sid = _new_statement(conn, sha, st.bank, st.period_end or st.as_of, source, st.account)
    as_of = st.as_of or st.period_end
    for h in st.holdings:
        conn.execute(
            "INSERT INTO holdings (statement_id, bank, account, as_of, ticker, name, currency, shares, price, market_value,"
            " fx, market_value_twd, cash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, st.bank, st.account, as_of, h.ticker, h.name, h.currency, f(h.shares), f(h.price), f(h.market_value),
             f(h.fx), f(h.market_value_twd), f(getattr(h, "cash", 0))),
        )
    for t in st.trades:
        conn.execute(
            "INSERT INTO stock_trades (statement_id, bank, date, settle_date, side, name, shares, price, amount, fee, tax,"
            " receivable, payable, credit) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, st.bank, t.date, t.settle_date, t.side, t.name, f(t.shares), f(t.price), f(t.amount), f(t.fee),
             f(t.tax), f(t.receivable), f(t.payable), f(getattr(t, "credit", 0))),
        )
    conn.commit()


def save_settlements(conn, sha, source, st):
    sid = _new_statement(conn, sha, st.bank, st.trade_date, source)
    for s in st.settlements:
        conn.execute(
            "INSERT INTO settlements VALUES (?,?,?,?,?)",
            (sid, st.bank, s.trade_date, s.settle_date, f(s.amount)),
        )
    conn.commit()


def classify(conn):
    conn.execute("UPDATE transactions SET category = NULL")
    conn.execute("UPDATE transactions SET category='internal' WHERE kind='payment'")
    conn.execute("UPDATE transactions SET category='spend' WHERE kind='refund'")
    rows = conn.execute("SELECT id, kind, summary, memo, amount_twd FROM transactions WHERE category IS NULL").fetchall()
    for r in rows:
        text = f"{r['summary']} {r['memo']}"
        amt = r["amount_twd"]
        if r["kind"] == "bank" and amt is not None and amt < 0 and CARD_WORDS.search(text):
            cat = "internal"
        elif r["kind"] == "bank" and SEC_WORDS.search(text):
            cat = "securities"
        elif amt is None:
            cat = "unknown"
        elif amt >= 0:
            cat = "income"
        else:
            cat = "spend"
        conn.execute("UPDATE transactions SET category=? WHERE id=?", (cat, r["id"]))
    bank_tx = conn.execute(
        "SELECT id, bank, account, date, amount_twd FROM transactions WHERE kind='bank' AND category IN ('income','spend')"
    ).fetchall()
    used = set()
    for a in bank_tx:
        if a["amount_twd"] >= 0 or a["id"] in used:
            continue
        for b in bank_tx:
            if b["id"] in used or b["bank"] == a["bank"] or abs(b["amount_twd"] + a["amount_twd"]) > 1:
                continue
            if abs((_day(a["date"]) - _day(b["date"]))) <= 3:
                conn.execute("UPDATE transactions SET category='internal' WHERE id IN (?,?)", (a["id"], b["id"]))
                used |= {a["id"], b["id"]}
                break
    conn.commit()


def _day(iso):
    from datetime import date
    return date.fromisoformat(iso).toordinal()


def summary(conn):
    bal = conn.execute("SELECT * FROM balances ORDER BY as_of").fetchall()
    hold = [dict(h) for h in conn.execute("SELECT * FROM holdings ORDER BY as_of")]
    fx = {}
    for h in hold:
        if h["fx"] and h["currency"] != "TWD":
            fx[h["currency"]] = h["fx"]
    for h in hold:
        if h["market_value_twd"] is None and h["market_value"] is not None and h["currency"] in fx:
            h["fx"] = fx[h["currency"]]
            h["market_value_twd"] = round(h["market_value"] * h["fx"])
    liab = conn.execute("SELECT * FROM liabilities ORDER BY statement_date").fetchall()
    quotes = {q["ticker"]: q for q in conn.execute("SELECT * FROM quotes")}
    hist = {}
    for r in conn.execute("SELECT ticker, date, close FROM price_history ORDER BY date"):
        ds, cs = hist.setdefault(r["ticker"], ([], []))
        ds.append(r["date"])
        cs.append(r["close"])
    for t, q in quotes.items():
        ds, cs = hist.setdefault(t, ([], []))
        if not ds or q["price_date"] > ds[-1]:
            ds.append(q["price_date"])
            cs.append(q["price"])
    fx_keys = {f'{h["currency"]}TWD' for h in hold if h["currency"] != "TWD"}
    dates = sorted({b["as_of"] for b in bal} | {l["statement_date"] for l in liab} | {h["as_of"] for h in hold}
                   | {d for t, (ds, _) in hist.items() if t not in fx_keys for d in ds})

    def close_at(ticker, day):
        ds, cs = hist.get(ticker, ([], []))
        i = bisect_right(ds, day) - 1
        return (ds[i], cs[i]) if i >= 0 else None

    def reprice(h, day):
        h = dict(h, price_date=h["as_of"], live=False)
        px = close_at(h["ticker"], day)
        if px is None:
            return h
        if h["currency"] == "TWD":
            rate = 1.0
        else:
            fxp = close_at(f'{h["currency"]}TWD', day)
            rate = fxp[1] if fxp else h["fx"]
        if not rate:
            return h
        mv = h["shares"] * px[1] + (h["cash"] or 0)
        return dict(h, price=px[1], market_value=mv, fx=rate, market_value_twd=round(mv * rate),
                    price_date=px[0], live=px[0] > h["as_of"])

    trades = [dict(t) for t in conn.execute("SELECT bank, date, name, side, shares FROM stock_trades")]

    def rewind(h, day):
        if h["as_of"] <= day or h["currency"] != "TWD" or h["cash"]:
            return h
        d = sum((t["shares"] if t["side"] == "buy" else -t["shares"]) for t in trades
                if t["name"] == h["name"] and t["side"] in ("buy", "sell") and day < t["date"] <= h["as_of"]
                and parsers.institution(t["bank"]) == parsers.institution(h["bank"]))
        return dict(h, shares=h["shares"] - d) if h["shares"] - d > 0 else None

    memos = parsers.settlement_memos()
    flows = {}
    recv_src = []
    for t in conn.execute("SELECT bank, account, currency, date, summary, memo, category, amount FROM transactions"):
        flows.setdefault((t["bank"], t["account"], t["currency"]), []).append((t["date"], t["amount"] or 0))
        if t["category"] == "securities" and (t["amount"] or 0) > 0 and t["memo"] in memos.get(t["bank"], ()):
            recv_src.append((t["bank"], t["date"], t["amount"]))

    def settle_of(d):
        x = date.fromisoformat(d)
        n = 0
        while n < 2:
            x += timedelta(days=1)
            if x.weekday() < 5:
                n += 1
        return x.isoformat()

    bank_settle = {}
    for t in conn.execute("SELECT bank, date, amount, memo FROM transactions WHERE category='securities'"):
        if t["memo"] in memos.get(t["bank"], ()):
            per = bank_settle.setdefault(t["date"], {})
            per[t["bank"]] = per.get(t["bank"], 0) + (t["amount"] or 0)
    groups = {}
    for t in conn.execute("SELECT date, settle_date, side, shares, price, payable, receivable FROM stock_trades"):
        groups.setdefault(t["settle_date"] or settle_of(t["date"]), []).append(dict(t))
    pending_src = []
    for sd, ts in groups.items():
        if sd not in bank_settle:
            continue
        buys = [t for t in ts if t["side"] == "buy"]
        sells = [t for t in ts if t["side"] == "sell"]
        pay = sum(t["payable"] or 0 for t in buys)
        per = bank_settle[sd]
        weight = sum(abs(v) for v in per.values())

        def add(td, v):
            for bk, a in per.items():
                pending_src.append((td, sd, bk, v * (abs(a) / weight if weight else 1 / len(per))))

        for t in buys:
            add(t["date"], -(t["payable"] or 0))
        credit_net = 0
        for t in ts:
            if t["side"] not in ("buy", "sell"):
                v = (t["receivable"] or 0) - (t["payable"] or 0)
                credit_net += v
                add(t["date"], v)
        if sells:
            proceeds = pay - credit_net + sum(per.values())
            gross = sum(t["shares"] * t["price"] for t in sells) or 1
            for t in sells:
                add(t["date"], proceeds * t["shares"] * t["price"] / gross)

    memo_banks = set(memos) or {b["bank"] for b in bal}
    bal_asof = max((b["as_of"] for b in bal if b["bank"] in memo_banks), default="")

    def covered(sd):
        return sd in bank_settle or bal_asof >= sd

    pending_set = []
    for s in conn.execute("SELECT bank, trade_date, settle_date, amount FROM settlements"):
        sd = s["settle_date"]
        if sd in groups and sd in bank_settle:
            continue
        v = s["amount"] or 0
        if sd in bank_settle:
            per = bank_settle[sd]
            weight = sum(abs(a) for a in per.values())
            for bk, a in per.items():
                pending_set.append((s["trade_date"], sd, bk, v * (abs(a) / weight if weight else 1 / len(per)), covered(sd)))
        elif len(memos) == 1:
            pending_set.append((s["trade_date"], sd, next(iter(memos)), v, covered(sd)))
        else:
            pending_set.append((s["trade_date"], sd, s["bank"], v, covered(sd)))

    def pending(day):
        out = {}
        for td, sd, bk, v in pending_src:
            if td <= day < sd:
                out[bk] = out.get(bk, 0) + v
        for td, sd, bk, v, cov in pending_set:
            if td <= day and (not cov or day < sd):
                out[bk] = out.get(bk, 0) + v
        return out

    def receivables(day):
        out = []
        for bank, tdate, amt in recv_src:
            snaps = [b["as_of"] for b in bal if b["bank"] == bank and b["as_of"] <= day]
            if not snaps or not (day < tdate) or tdate in groups:
                continue
            last = max(snaps)
            gap = (date.fromisoformat(tdate) - date.fromisoformat(last)).days
            if 0 < gap <= 5:
                out.append((bank, amt))
        return out

    def at(day):
        acct = {}
        for b in bal:
            if b["as_of"] <= day:
                acct[(b["bank"], b["account"], b["currency"])] = b
        for k, b in list(acct.items()):
            moved = sum(a for dt, a in flows.get(k, ()) if b["as_of"] < dt <= day)
            if moved and b["balance"]:
                rate = (b["balance_twd"] or b["balance"]) / b["balance"]
                acct[k] = dict(b, balance=b["balance"] + moved, balance_twd=round((b["balance"] + moved) * rate))
        cards = {}
        for l in liab:
            if l["statement_date"] <= day:
                cards[l["bank"]] = l
        latest = {}
        for h in hold:
            if h["as_of"] <= day:
                latest[(h["bank"], h["account"])] = h["as_of"]
        for h in hold:
            latest.setdefault((h["bank"], h["account"]), h["as_of"])
        held = [reprice(r, day) for r in (rewind(h, day) for h in hold if latest.get((h["bank"], h["account"])) == h["as_of"]) if r]
        return acct, cards, held

    firsts = {}
    for b in bal:
        firsts.setdefault(("bank", b["bank"]), b["as_of"])
    for h in hold:
        firsts.setdefault(("sec", h["bank"], h["account"]), h["as_of"])
    start = max((v for k, v in firsts.items() if k[0] == "bank"), default="")
    series = []
    for d in (x for x in dates if x >= start):
        acct, cards, held = at(d)
        parts = [{"kind": "acct", "bank": b["bank"],
                  "label": f'{b["product"] or "帳戶"} {b["account"][-3:]}' + ("" if b["currency"] == "TWD" else f' {b["currency"]}'),
                  "v": b["balance_twd"] or 0} for b in acct.values()]
        parts += [{"kind": "hold", "bank": h["bank"], "label": f'{h["ticker"]} {h["name"] or ""}'.strip(),
                   "currency": h["currency"], "v": h["market_value_twd"] or 0} for h in held]
        parts += [{"kind": "acct", "bank": bk, "label": "應收股款（估計）", "v": amt, "est": True} for bk, amt in receivables(d)]
        for bk, pv in pending(d).items():
            if pv:
                parts.append({"kind": "acct", "bank": bk, "label": "未交割股款（估計）", "v": round(pv), "est": True})
        a = sum(p["v"] for p in parts)
        l = sum(c["total_due"] for c in cards.values())
        series.append({"date": d, "assets": a, "liabilities": l, "net": a - l, "parts": parts,
                       "partial": any(v > d for v in firsts.values())})

    acct, cards, held = ({}, {}, []) if not dates else at(dates[-1])
    accounts = [dict(b) for b in acct.values()]
    holdings = [dict(h) for h in held]
    positions = {}
    for t in conn.execute("SELECT * FROM stock_trades ORDER BY date"):
        p = positions.setdefault(t["name"], {"name": t["name"], "shares": 0.0, "cost": 0.0, "last": t["date"]})
        if t["side"] == "buy":
            p["shares"] += t["shares"]
            p["cost"] += t["payable"] or 0
        elif t["side"] == "sell" and p["shares"]:
            p["cost"] -= p["cost"] / p["shares"] * t["shares"]
            p["shares"] -= t["shares"]
        p["last"] = t["date"]
    positions = [p for p in positions.values() if p["shares"] > 0]
    liabilities = [dict(c) for c in cards.values()]

    spend = conn.execute(
        "SELECT substr(date,1,7) m, category, SUM(amount_twd) s FROM transactions "
        "WHERE category IN ('spend','income','securities') GROUP BY m, category ORDER BY m"
    ).fetchall()
    months = {}
    for r in spend:
        months.setdefault(r["m"], {"month": r["m"]})[r["category"]] = r["s"]

    tx = [dict(r) for r in conn.execute(
        "SELECT date, bank, account, currency, summary, memo, kind, amount, amount_twd, category "
        "FROM transactions ORDER BY date DESC, id DESC")]
    stmts = [dict(r) for r in conn.execute(
        "SELECT bank, ref_date, source, imported_at FROM statements ORDER BY ref_date DESC")]
    issues = [dict(r) for r in conn.execute(
        "SELECT source, status, message, at FROM ingest_log WHERE status NOT IN ('ok','skipped') ORDER BY at DESC")]
    skipped = []
    for r in conn.execute("SELECT source, message FROM ingest_log WHERE status='skipped' AND message != ? ORDER BY source", (OUT_OF_SCOPE,)):
        m = re.match(r"[^/]+/(\d{4})(\d\d)(\d\d)_[0-9a-f]+_(.+)\.\w+$", r["source"])
        skipped.append({"name": m[4] if m else r["source"], "date": f"{m[1]}-{m[2]}-{m[3]}" if m else None, "reason": r["message"]})
    return {
        "as_of": dates[-1] if dates else None,
        "accounts": accounts,
        "liabilities": liabilities,
        "holdings": holdings,
        "positions": positions,
        "series": series,
        "months": list(months.values()),
        "transactions": tx,
        "statements": stmts,
        "issues": issues,
        "skipped": skipped,
        "quotes_at": max((q["fetched_at"] for q in quotes.values()), default=None),
    }
