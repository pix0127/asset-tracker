import json
import urllib.request
from datetime import date, datetime, timezone

UA = {"User-Agent": "Mozilla/5.0 (compatible; asset-tracker)"}
TWSE = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}?range={}&interval=1d"


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return json.load(r)


def _roc(s):
    return f"{int(s[:-4]) + 1911}-{s[-4:-2]}-{s[-2:]}"


def tw_prices():
    out = {}
    for url, code, close in ((TWSE, "Code", "ClosingPrice"), (TPEX, "SecuritiesCompanyCode", "Close")):
        for r in _get(url):
            try:
                p = float(r[close])
            except (KeyError, ValueError):
                continue
            if p > 0:
                out[r[code]] = (p, _roc(r["Date"]))
    return out


SPANS = ((180, "6mo"), (365, "1y"), (730, "2y"), (1825, "5y"), (3650, "10y"))


def span_for(days):
    for limit, span in SPANS:
        if days <= limit:
            return span
    return "max"


def yahoo_history(symbol, span="6mo"):
    r = _get(YAHOO.format(symbol, span))["chart"]["result"][0]
    closes = r["indicators"]["quote"][0]["close"]
    return {datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d"): c for t, c in zip(r["timestamp"], closes) if c}


def tw_history(ticker, span="6mo"):
    for suffix in (".TW", ".TWO"):
        try:
            h = yahoo_history(ticker + suffix, span)
            if h:
                return h
        except Exception:
            pass
    return {}


def yahoo_price(symbol):
    m = _get(YAHOO.format(symbol, "5d"))["chart"]["result"][0]["meta"]
    p = float(m["regularMarketPrice"])
    d = datetime.fromtimestamp(m["regularMarketTime"], timezone.utc).strftime("%Y-%m-%d")
    return (p, d) if p > 0 else None


def refresh(conn):
    held = conn.execute("SELECT DISTINCT ticker, currency FROM holdings").fetchall()
    now = datetime.now().isoformat(timespec="seconds")
    got, bad = {}, []
    wanted_tw = [h["ticker"] for h in held if h["currency"] == "TWD"]
    if wanted_tw:
        try:
            tw = tw_prices()
            for t in wanted_tw:
                if t in tw:
                    got[t] = (*tw[t], "TWD")
                else:
                    bad.append(f"{t}: 證交所/櫃買查無")
        except Exception as e:
            bad.append(f"台股行情: {type(e).__name__}")
    foreign = [h for h in held if h["currency"] != "TWD"]
    for h in foreign:
        try:
            r = yahoo_price(h["ticker"])
            got[h["ticker"]] = (*r, h["currency"]) if r else None
        except Exception as e:
            bad.append(f'{h["ticker"]}: {type(e).__name__}')
    currencies = sorted({h["currency"] for h in foreign})
    for cur in currencies:
        try:
            r = yahoo_price(f"{cur}TWD=X")
            if r and r[0] > 0:
                got[f"{cur}TWD"] = (*r, "TWD")
        except Exception as e:
            bad.append(f"{cur}TWD: {type(e).__name__}")
    for t, v in got.items():
        if v:
            conn.execute("INSERT OR REPLACE INTO quotes VALUES (?,?,?,?,?)", (t, v[2], v[0], v[1], now))
    first = conn.execute("SELECT MIN(d) FROM (SELECT MIN(as_of) d FROM holdings UNION ALL SELECT MIN(as_of) FROM balances)").fetchone()[0]
    span = span_for((date.today() - date.fromisoformat(first)).days) if first else "6mo"
    for h in held:
        try:
            hist = tw_history(h["ticker"], span) if h["currency"] == "TWD" else yahoo_history(h["ticker"], span)
        except Exception as e:
            bad.append(f'{h["ticker"]} 歷史: {type(e).__name__}')
            continue
        if not hist:
            bad.append(f'{h["ticker"]} 歷史: 查無')
        conn.executemany("INSERT OR REPLACE INTO price_history VALUES (?,?,?)", [(h["ticker"], d, c) for d, c in hist.items()])
    for cur in currencies:
        try:
            conn.executemany("INSERT OR REPLACE INTO price_history VALUES (?,?,?)",
                             [(f"{cur}TWD", d, c) for d, c in yahoo_history(f"{cur}TWD=X", span).items() if c > 0])
        except Exception as e:
            bad.append(f"{cur}TWD 歷史: {type(e).__name__}")
    conn.commit()
    return len([v for v in got.values() if v]), bad


if __name__ == "__main__":
    from . import db
    n, bad = refresh(db.connect())
    print(f"更新 {n} 檔", *bad, sep="\n- " if bad else "")
