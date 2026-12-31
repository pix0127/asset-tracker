import calendar
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec

SOURCE = {"folder": "cathay_sec", "sender": "e-notification@ebill1.cathaysec.com.tw", "match": None, "save": "tw", "bank": "cathay_sec_tw", "label": "國泰證券（國內）", "institution": "cathay_sec"}

SIDE = {
    "集買": "buy", "集賣": "sell", "普買": "buy", "普賣": "sell",
    "現買": "buy", "現賣": "sell", "資買": "margin_buy", "資賣": "margin_sell",
    "券買": "cover", "券賣": "short",
}
HOLD_CODE = re.compile(r"^[0-9]{4,6}[A-Z]?$")
NUMBER = re.compile(r"^-?[\d,]+(?:\.\d+)?$")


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
    bank: str = "cathay_sec_tw"
    as_of: str = ""
    period_end: str = ""
    account: str = ""
    holdings: list = field(default_factory=list)
    trades: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def accepts(name):
    return ("日對帳單" in name or "月對帳單" in name) and "有價證券對帳單" not in name


def parse_iso_date(s):
    y, m, d = s.split("/")
    yy = int(y)
    if yy < 1900:
        yy += 1911
    return f"{yy:04d}-{int(m):02d}-{int(d):02d}"


def parse_text(text):
    st = Statement()
    m = re.search(r"以下是您\s*(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(?:(\d{1,2})\s*日)?\s*於.*?帳號[：:]\s*([A-Z0-9*\-]+)", text)
    if not m:
        st.warnings.append("找不到對帳單日期或帳號")
        return st
    year = int(m.group(1)) + 1911
    month = int(m.group(2))
    day = m.group(3)
    is_daily = day is not None
    if is_daily:
        date = f"{year:04d}-{month:02d}-{int(day):02d}"
    else:
        date = f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
    st.as_of = st.period_end = date
    st.account = m.group(4)[-3:]

    lines = [ln.strip() for ln in text.splitlines()]

    # 交易表
    header_idxs = [i for i, l in enumerate(lines) if l == "委託書號"]
    if header_idxs:
        start = header_idxs[0] + 1
        end = next((i for i in range(start, len(lines)) if lines[i] == "總合計"), len(lines))
        tokens = [l for l in lines[start:end] if l]
        step = 14 if is_daily else 15
        for k in range(0, len(tokens) - step + 1, step):
            row = tokens[k:k + step]
            if is_daily:
                name, side_s, shares_s, price_s, amount_s, fee_s, tax_s, net_s = row[0:8]
                trade_date = date
            else:
                trade_date = parse_iso_date(row[0])
                name, side_s, shares_s, price_s, amount_s, fee_s, tax_s, net_s = row[1:9]
            side = SIDE.get(side_s)
            if side is None:
                st.warnings.append(f"未知買賣類別：{side_s}")
                continue
            try:
                shares = dec(shares_s)
                price = Decimal(price_s)
                amount = dec(amount_s)
                fee = dec(fee_s)
                tax = dec(tax_s)
                net = dec(net_s)
            except Exception:
                st.warnings.append(f"交易列無法解析：{' | '.join(row[:9])}")
                continue
            st.trades.append(
                Trade(
                    trade_date,
                    "",
                    side,
                    name,
                    shares,
                    price,
                    amount,
                    fee,
                    tax,
                    net if net > 0 else Decimal(0),
                    -net if net < 0 else Decimal(0),
                )
            )

    # 集保持股表
    hold_idxs = [i for i, l in enumerate(lines) if l == "代碼"]
    if hold_idxs:
        start = hold_idxs[0] + 1
        # 跳過表頭
        while start < len(lines) and lines[start] in (
            "商品名稱", "股票名稱", "當日收盤價", "月底收盤價", "集保股數", "集保市值",
            "融資股數", "融券股數", "理財資訊", "",
        ):
            start += 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("集保市值總計")), len(lines))
        noise = {"停損/停利通知", "個股分析", "我要下單"}
        i = start
        while i < len(lines) and i < end:
            line = lines[i]
            if not line or line in noise:
                i += 1
                continue
            if not HOLD_CODE.match(line) or i + 6 >= len(lines):
                i += 1
                continue
            code = line
            name = lines[i + 1]
            price_s = lines[i + 2].replace("▲", "").replace("▼", "").replace(",", "").strip()
            try:
                shares = dec(lines[i + 3])
                mv = dec(lines[i + 4])
                price = Decimal(price_s) if price_s and price_s != "-" else Decimal(0)
            except Exception:
                st.warnings.append(f"持股列無法解析：{code} {name}")
                i += 1
                continue
            # i+5 融資股數, i+6 融券股數; 之後可能接 3 行理財資訊
            if shares > 0:
                st.holdings.append(Holding(code, name, "TWD", shares, Decimal(0), price, mv, Decimal(1), mv))
            i += 7
            if i < end and not HOLD_CODE.match(lines[i]):
                # 跳過理財資訊等非代碼列
                while i < end and lines[i] and not HOLD_CODE.match(lines[i]):
                    i += 1

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text("\n".join(page.get_text() for page in doc))


def validate(st):
    if not st.trades and not st.holdings:
        st.warnings.append("沒有解析到交易或持股")
    for h in st.holdings:
        if h.price and abs(h.shares * h.price - h.market_value) > Decimal("0.02") * max(1, abs(h.market_value)) / 100 + 1:
            st.warnings.append(f"{h.ticker}: 股數×收盤價 {h.shares * h.price} ≠ 集保市值 {h.market_value}")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.cathay_sec_tw 日對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
