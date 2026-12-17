import json
import re
import sys
from dataclasses import asdict
from pathlib import Path

import pymupdf

from .cathay_sec import Holding, Statement
from .common import dec, group_lines, page_text

SOURCE = {"folder": "fubon_sec", "sender": "admin@bhu.fbs.com.tw", "match": "複委託", "save": "holdings", "bank": "fubon_sec_os", "label": "富邦複委託", "institution": "fubon_sec"}

ROW = re.compile(r"^(\w+) (\S+) (.+?) ([\d,]+) ([\d,]+) ([A-Z]{3}) [A-Z]{3} ([A-Z]{3}) ([\d,]+\.\d+) TWD ([\d,]+)$")
PRICE_FX = re.compile(r"^(\d+\.\d+) (\d+\.\d+)$")


def parse(path):
    doc = pymupdf.open(path)
    st = Statement(bank="fubon_sec_os")
    rows, pf = [], []
    a = re.search(r"帳號[：:]\s*([A-Z0-9*\-]+)", "\n".join(page_text(p) for p in doc))
    st.account = a[1][-3:] if a else ""
    for page in doc:
        lines = group_lines(page)
        for i, ln in enumerate(lines):
            t = ln["text"]
            m = re.search(r"收盤日期.*", t)
            if m is None and st.as_of == "":
                d = re.match(r"^(\d{3})\.(\d\d)\.(\d\d) \d{3}\.\d\d\.\d\d$", t)
                if d:
                    st.as_of = f"{int(d[1]) + 1911}-{d[2]}-{d[3]}"
            if row := ROW.match(t):
                rows.append(row.groups())
            elif price_fx := PRICE_FX.match(t):
                pf.append(price_fx.groups())
    if not st.as_of:
        st.warnings.append("找不到收盤日期，可能不是複委託月對帳單")
        return st
    if len(rows) != len(pf):
        st.warnings.append(f"庫存列 {len(rows)} 筆，但價格/匯率列 {len(pf)} 筆")
        return st
    for (mk, tk, name, shares, _e, _c, ccy, mv, mvt), (price, fx) in zip(rows, pf):
        st.holdings.append(Holding(tk, name, ccy, dec(shares), dec("0"), dec(price), dec(mv), dec(fx), dec(mvt)))
    if not st.warnings:
        validate(st)
    return st


def validate(st):
    for h in st.holdings:
        if abs(h.shares * h.price - h.market_value) > 1:
            st.warnings.append(f"{h.ticker}: 股數×收盤價 {h.shares * h.price} ≠ 參考市值 {h.market_value}")
        if abs(h.market_value * h.fx - h.market_value_twd) > 1 + len(st.holdings):
            st.warnings.append(f"{h.ticker}: 市值×匯率 {h.market_value * h.fx} ≠ 台幣市值 {h.market_value_twd}")


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.fubon_sec_os 對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=str))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
