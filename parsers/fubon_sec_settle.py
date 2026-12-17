import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec, page_text

SOURCE = {"folder": "fubon_sec", "sender": "admin@bhu.fbs.com.tw", "match": "交割金額試算", "save": "settlements", "bank": "fubon_sec_settle", "label": None, "institution": "fubon_sec"}


@dataclass
class Settlement:
    trade_date: str
    settle_date: str
    amount: Decimal


@dataclass
class Statement:
    bank: str = "fubon_sec_settle"
    trade_date: str = ""
    settlements: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def parse(path):
    doc = pymupdf.open(path)
    text = "\n".join(page_text(page) for page in doc)
    return parse_text(text)


def _iso(s):
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def parse_text(text):
    st = Statement()
    m = re.search(r"這是您\s*(\d{4})/(\d\d)/(\d\d)\s*交易之交割金額試算", text)
    if not m:
        st.warnings.append("找不到成交日期，可能不是交割金額試算通知")
        return st
    st.trade_date = f"{m[1]}-{m[2]}-{m[3]}"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    start = end = None
    for i, ln in enumerate(lines):
        if start is None and "應收(+)/付(-)金額" in ln:
            start = i + 1
        elif start is not None and "【請留意" in ln:
            end = i
            break
    region = lines[start:end] if start is not None and end is not None else []
    i = 0
    while i + 3 < len(region):
        d1, d2, sep, net = region[i:i + 4]
        if re.fullmatch(r"\d{8}", d1) and re.fullmatch(r"\d{8}", d2) and "/" in sep:
            try:
                amount = dec(net)
            except Exception:
                st.warnings.append(f"交割金額無法解析: {net}")
                i += 4
                continue
            td = _iso(d1)
            if td != st.trade_date:
                st.warnings.append(f"摘要成交日 {td} 與通知成交日 {st.trade_date} 不符")
            st.settlements.append(Settlement(td, _iso(d2), amount))
            i += 4
        else:
            i += 1

    if not st.settlements:
        has_detail = False
        in_cash = False
        for ln in lines:
            if ln.startswith("現股:"):
                in_cash = True
                continue
            if in_cash and ln.startswith("興櫃:"):
                break
            if in_cash and re.match(r"^\d{8}\b", ln):
                has_detail = True
                break
        if has_detail:
            st.warnings.append("找不到交割金額摘要")
    return st


def _default(o):
    return str(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.fubon_sec_settle 試算通知.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
