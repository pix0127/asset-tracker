import json
import re
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import pymupdf

from .cathay_sec import Holding, Statement
from .common import dec, page_text

SOURCE = {"folder": "fubon_sec", "sender": "admin@bhu.fbs.com.tw", "match": "日對帳單", "save": "holdings", "bank": "fubon_sec_tw", "label": "富邦證券（國內）", "institution": "fubon_sec"}

ROW = re.compile(r"(\d{4,6}[A-Z]?)([^\d\s].*?) ([\d,]+) ([\d,]+) ([\d,]+) (\d+\.\d+) (?:[▲▼]\s*-?[\d.]+|\S) ([\d,]+)")
CREDIT = re.compile(r"(融資|融券) (\d{4,6}[A-Z]?)(\S+) ([\d,]+) ([\d,.]+) ([\d,]+) ([\d,]+) ([\d.]+%|-)")
NOISE = ("理財資訊", "技術分析", "個股速覽", "個股新聞")


def parse(path):
    doc = pymupdf.open(path)
    text = " ".join(" ".join(page_text(p).split()) for p in doc)
    return parse_text(text)


def parse_text(text):
    st = Statement(bank="fubon_sec_tw")
    d = re.search(r"這是您 (\d{4})/(\d\d)/(\d\d) 的現貨對帳單", text)
    if not d:
        st.warnings.append("找不到日期，可能不是富邦現貨日對帳單")
        return st
    st.as_of = f"{d[1]}-{d[2]}-{d[3]}"
    a = re.search(r"帳號[：:]\s*([A-Z0-9*\-]+)", text)
    st.account = a[1][-3:] if a else ""
    sec = re.search(r"庫存動態:\s*單位: 新台幣元\s*證券代號名稱 集保股數 融資股數 融券股數 當日 收盤價 漲/跌 庫存市值(.*?)信用維持率", text)
    if not sec:
        st.warnings.append("找不到庫存動態區塊")
        return st
    body = sec[1]
    prices = {}
    inv_fin = {}
    inv_short = {}
    for m in ROW.finditer(body):
        tk, name, shares, fin, short, price, mv = m.groups()
        price = dec(price)
        prices[tk] = price
        inv_fin[tk] = dec(fin)
        inv_short[tk] = dec(short)
        if dec(shares) <= 0:
            continue
        value = dec(shares) * price if dec(fin) > 0 or dec(short) > 0 else dec(mv)
        st.holdings.append(Holding(tk, name.replace(" ", ""), "TWD", dec(shares), dec("0"), price, value, dec("1"), value))
    rest = ROW.sub("", body)
    for w in NOISE:
        rest = rest.replace(w, "")
    if re.search(r"\d", rest):
        st.warnings.append(f"庫存區塊有無法辨識的內容: {rest.strip()[:80]}")
    ci = text.find("信用維持率")
    cbody = text[ci:] if ci >= 0 else ""
    if "異動日期" in cbody:
        cbody = cbody[: cbody.index("異動日期")]
    credit_fin = {}
    credit_short = {}
    for m in CREDIT.finditer(cbody):
        kind, tk, name, bal, _avg, margin_bal, collateral, _rate = m.groups()
        price = prices.get(tk)
        if price is None:
            st.warnings.append(f"信用區代號 {tk} 在庫存動態找不到（沒有收盤價）")
            price = Decimal(0)
        if kind == "融資":
            shares = dec(bal)
            cash = -dec(margin_bal)
            credit_fin[tk] = credit_fin.get(tk, Decimal(0)) + shares
            suffix = "（融資）"
        else:
            shares = -dec(bal)
            cash = dec(collateral)
            credit_short[tk] = credit_short.get(tk, Decimal(0)) + dec(bal)
            suffix = "（融券）"
        mv = shares * price + cash
        st.holdings.append(Holding(tk, name + suffix, "TWD", shares, dec("0"), price, mv, dec("1"), mv, cash))
    crest = CREDIT.sub("", cbody)
    if re.search(r"\d", crest):
        st.warnings.append(f"信用區塊有無法辨識的內容: {crest.strip()[:80]}")
    for tk in set(inv_fin) | set(credit_fin):
        if credit_fin.get(tk, Decimal(0)) != inv_fin.get(tk, Decimal(0)):
            st.warnings.append(f"{tk}: 信用區融資股數 {credit_fin.get(tk, Decimal(0))} ≠ 庫存動態融資股數 {inv_fin.get(tk, Decimal(0))}")
    for tk in set(inv_short) | set(credit_short):
        if credit_short.get(tk, Decimal(0)) != inv_short.get(tk, Decimal(0)):
            st.warnings.append(f"{tk}: 信用區融券股數 {credit_short.get(tk, Decimal(0))} ≠ 庫存動態融券股數 {inv_short.get(tk, Decimal(0))}")
    if not st.warnings:
        validate(st)
    return st


def validate(st):
    for h in st.holdings:
        if abs(h.shares * h.price + h.cash - h.market_value) > 1:
            st.warnings.append(f"{h.ticker}: 股數×收盤價＋現金 {h.shares * h.price + h.cash} ≠ 庫存市值 {h.market_value}")


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.fubon_sec_tw 日對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=str))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
