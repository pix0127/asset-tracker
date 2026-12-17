import calendar
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec, group_lines

SOURCE = {"folder": "fubon_sec", "sender": "admin@bhu.fbs.com.tw", "match": "月對帳單", "save": "trades", "bank": "fubon_sec", "label": None, "institution": "fubon_sec"}

TRADE = re.compile(
    r"^(\d{3}/\d\d/\d\d) (\d{3}/\d\d/\d\d) (普買|普賣|\S+) (.+?) (\d+) ([\d,]+) ([\d.]+) ([\d,]+) ([\d,]+) ([\d,]+)"
    r" ([\d,]+) ([\d,]+)(?: 沖)?$"
)
CREDIT = re.compile(
    r"^(\d{3}/\d\d/\d\d) (\d{3}/\d\d/\d\d) (資買|資賣|券買|券賣) (.+?) (\d+) ([\d,]+) ([\d.]+) ([\d,]+)"
    r" ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+)$"
)
CREDIT_SIDES = {"資買": "margin_buy", "資賣": "margin_sell", "券賣": "short", "券買": "cover"}
SIDES = {"普買": "buy", "普賣": "sell"}
TOTAL = re.compile(r"^本期合計 ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+) ([\d,]+)$")


@dataclass
class Trade:
    date: str
    settle_date: str
    side: str
    name: str
    shares: Decimal
    price: Decimal
    amount: Decimal
    fee: Decimal
    tax: Decimal
    receivable: Decimal
    payable: Decimal
    credit: Decimal = Decimal(0)


@dataclass
class Statement:
    bank: str = "fubon_sec"
    period_end: str = ""
    trades: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    credit_totals: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


def roc(s):
    y, m, d = s.split("/")
    return f"{int(y) + 1911}-{m}-{d}"


def parse(path):
    doc = pymupdf.open(path)
    st = Statement()
    month = None
    text_year = None
    in_credit = False
    for page in doc:
        for ln in group_lines(page):
            t = ln["text"]
            if month is None:
                m = re.search(r"這是您\s*(\d)\s*(\d)?\s*月份", t)
                if m:
                    month = int(m[1] + (m[2] or ""))
            if text_year is None:
                m = re.search(r"截至\s*(\d{4})\s*年", t)
                if m:
                    text_year = int(m[1])
            if "有價證券買賣融資/融券" in t:
                in_credit = True
            m = CREDIT.match(t)
            if m:
                g = m.groups()
                side = CREDIT_SIDES[g[2]]
                credit = dec(g[11]) if g[2].startswith("資") else dec(g[13]) + dec(g[14])
                st.trades.append(Trade(roc(g[0]), roc(g[1]), side, g[3], dec(g[5]), Decimal(g[6]), dec(g[7]),
                                       dec(g[8]), dec(g[9]), dec(g[19]), dec(g[20]), credit))
                continue
            m = TRADE.match(t)
            if m:
                g = m.groups()
                if g[2] not in SIDES:
                    st.warnings.append(f"未知買賣別: {g[2]}")
                st.trades.append(Trade(roc(g[0]), roc(g[1]), SIDES.get(g[2], g[2]), g[3], dec(g[5]), Decimal(g[6]), dec(g[7]),
                                       dec(g[8]), dec(g[9]), dec(g[10]), dec(g[11])))
                continue
            m = TOTAL.match(t)
            if m:
                keys = ("amount", "fee", "tax", "receivable", "payable")
                (st.credit_totals if in_credit else st.totals).update({k: dec(v) for k, v in zip(keys, m.groups())})
            elif re.search(r"[買賣]", t) and re.match(r"^\d{3}/", t):
                st.warnings.append(f"疑似交易列但格式不符: {t[:80]}")
    if month is None:
        st.warnings.append("找不到對帳月份，可能不是現貨月對帳單")
        return st
    years = {t.date[:4] for t in st.trades}
    year = int(sorted(years)[0]) if years else text_year
    if year is None:
        st.warnings.append("沒有交易，無法推算年份")
        return st
    st.period_end = f"{year}-{month:02d}-{calendar.monthrange(year, month)[1]}"
    if not st.warnings:
        validate(st)
    return st


def validate(st):
    if not st.trades and not st.totals and not st.credit_totals:
        return
    cash = [t for t in st.trades if t.side in ("buy", "sell")]
    credit = [t for t in st.trades if t.side not in ("buy", "sell")]
    if cash or st.totals:
        for k in ("amount", "fee", "tax", "receivable", "payable"):
            s = sum(getattr(t, k) for t in cash)
            if s != st.totals.get(k):
                st.warnings.append(f"{k} 合計 {s} ≠ 對帳單本期合計 {st.totals.get(k)}")
    if credit or st.credit_totals:
        for k in ("amount", "fee", "tax", "receivable", "payable"):
            s = sum(getattr(t, k) for t in credit)
            if s != st.credit_totals.get(k):
                st.warnings.append(f"信用 {k} 合計 {s} ≠ 對帳單本期合計 {st.credit_totals.get(k)}")


def _default(o):
    return str(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.fubon_sec 對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
