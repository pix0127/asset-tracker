import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec, page_text

SOURCE = {"folder": "cathay_sec", "sender": "e-notification@ebill1.cathaysec.com.tw", "match": "有價證券對帳單", "save": "holdings", "bank": "cathay_sec", "label": "國泰證券", "institution": "cathay_sec"}

HOLDING = re.compile(
    r"(\S+) (.+?) (\S+?) ([A-Z]{2,3}) ([\d.]+) ([A-Z]{3}) ([\d,]+\.\d+) (\d{4}/\d\d/\d\d) ([\d.]+) ([\d,]+\.\d+)"
    r" (-?[\d,]+\.\d+) (-?[\d.]+%) (-?[\d.]+%|NA) ([A-Z]{3}) ([\d,]+\.\d+) (\d{4}/\d\d/\d\d) ([\d.]+) ([\d,]+\.\d+)"
    r" (-?[\d,]+\.\d+) (-?[\d.]+%) (\S+)"
)


@dataclass
class Holding:
    ticker: str
    name: str
    currency: str
    shares: Decimal
    cost: Decimal
    price: Decimal
    market_value: Decimal
    fx: Decimal | None
    market_value_twd: Decimal | None
    cash: Decimal = Decimal(0)


@dataclass
class Statement:
    bank: str = "cathay_sec"
    as_of: str = ""
    account: str = ""
    holdings: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def iso(s):
    return s.replace("/", "-")


def parse(path):
    doc = pymupdf.open(path)
    st = Statement()
    text = "\n".join(page_text(p) for p in doc)
    m = re.search(r"截至\s*(\d{4})年(\d\d)月(\d\d)日\s*前投資組合明細", text)
    if not m:
        st.warnings.append("找不到「截至…投資組合明細」，可能不是月對帳單")
        return st
    st.as_of = f"{m[1]}-{m[2]}-{m[3]}"
    a = re.search(r"帳號[：:]\s*([A-Z0-9*\-]+)", text)
    st.account = a[1][-3:] if a else ""
    body = text[text.index("保管機構", m.end()) + 4:]
    body = body[: body.index("《重要公告》")] if "《重要公告》" in body else body
    flat = re.sub(r"\s+", " ", body).strip().removeprefix("Custodian").strip()
    for h in HOLDING.finditer(flat):
        (tk, name, _mk, _ex, shares, ccy, cost, _d1, price, mv, _p, _r, _ri, actual, _ct, _d2, fx, mvt, *_rest) = h.groups()
        twd = actual == "TWD"
        st.holdings.append(Holding(tk, name, ccy, dec(shares), dec(cost), dec(price), dec(mv),
                                   dec(fx) if twd else None, dec(mvt) if twd else None))
    if flat and not st.holdings:
        st.warnings.append(f"投資組合區塊有內容但解析不到持股: {flat[:80]}")
    if not st.warnings:
        validate(st)
    return st


def validate(st):
    for h in st.holdings:
        if abs(h.shares * h.price - h.market_value) > Decimal("0.02") * max(1, abs(h.market_value)) / 100 + 1:
            st.warnings.append(f"{h.ticker}: 股數×收盤價 {h.shares * h.price} ≠ 參考市值 {h.market_value}")
        if h.fx is not None and abs(h.market_value * h.fx - h.market_value_twd) > 1 + len(st.holdings):
            st.warnings.append(f"{h.ticker}: 市值×匯率 {h.market_value * h.fx} ≠ 台幣市值 {h.market_value_twd}")


def _default(o):
    return str(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.cathay_sec 對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
