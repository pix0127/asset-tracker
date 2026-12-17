import calendar
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import AMOUNT, CURRENCY, dec, layout_text

SOURCE = {"folder": "ubot_card", "sender": "ubot.com.tw", "match": None, "save": "card", "bank": "ubot_card", "label": "聯邦信用卡", "institution": "ubot_card"}

MMDD = re.compile(r"^\d{2}/\d{2}$")
NT_AMOUNT = re.compile(r"^-?[\d,]+$")
COUNTRY = re.compile(r"^[A-Z]{2}$")
CARD = re.compile(r"(?:正卡|附卡)\D*(\d{4})\s*$")
DATE_SRC = r"(?<!\d)(\d{3}|\d{4})(?!\d)\s*[/年]\s*(\d{1,2})\s*[/月]\s*(\d{1,2})\s*日?"
FULL_DATE = re.compile(DATE_SRC)


@dataclass
class Transaction:
    card: str | None
    kind: str
    date: str
    post_date: str
    description: str
    amount_twd: Decimal
    country: str = ""
    currency: str = ""
    foreign_amount: Decimal | None = None


@dataclass
class Statement:
    bank: str = "ubot_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def iso_date(y, m, d):
    year = int(y) + 1911 if len(y) == 3 else int(y)
    return f"{year:04d}-{int(m):02d}-{int(d):02d}"


def _find_date(label, text):
    m = re.search(label + r"[ \t:：]*" + DATE_SRC, text)
    return iso_date(*m.groups()) if m else None


def with_year(mmdd, ym):
    y, m = ym
    mm, dd = mmdd.split("/")
    return f"{y - 1 if int(mm) > m else y}-{mm}-{dd}"


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if re.search(r"繳款|扣繳|自動轉帳|自扣|已入帳|付款", desc) else "refund"
    if re.search(r"手續費|服務費", desc):
        return "fee"
    return "purchase"


def _strip_tail(tokens):
    end = len(tokens)
    country = ""
    currency = ""
    fx = None
    if end >= 3 and MMDD.match(tokens[end - 3]) and CURRENCY.match(tokens[end - 2]) and AMOUNT.match(tokens[end - 1]):
        fx = dec(tokens[end - 1])
        currency = tokens[end - 2]
        end -= 3
        if end > 0 and COUNTRY.match(tokens[end - 1]):
            country = tokens[end - 1]
            end -= 1
    elif end > 0 and COUNTRY.match(tokens[end - 1]):
        country = tokens[end - 1]
        end -= 1
    return "".join(tokens[:end]), country, currency, fx


def parse_text(text):
    st = Statement()
    m_month = re.search(r"以下為您\s*(\d{1,2})\s*月份", text)
    m_year = FULL_DATE.search(text)
    bill_ym = None
    if m_month and m_year and 1 <= int(m_month.group(1)) <= 12:
        year = int(m_year.group(1)) + 1911 if len(m_year.group(1)) == 3 else int(m_year.group(1))
        bill_ym = (year, int(m_month.group(1)))
    else:
        st.warnings.append("找不到帳單年月")

    statement_date = _find_date("結帳日", text)
    if statement_date:
        st.statement_date = statement_date
    elif bill_ym:
        last = calendar.monthrange(*bill_ym)[1]
        st.statement_date = f"{bill_ym[0]:04d}-{bill_ym[1]:02d}-{last:02d}"
        st.warnings.append(f"找不到帳單日期，改用帳單年月最後一天 {st.statement_date}")
    else:
        st.warnings.append("找不到帳單日期")
    if due_date := _find_date("繳款截止日", text):
        st.due_date = due_date

    base_ym = bill_ym
    if base_ym is None and st.statement_date:
        base_ym = (int(st.statement_date[:4]), int(st.statement_date[5:7]))

    card = None
    for line in text.splitlines():
        if m := CARD.search(line):
            card = m.group(1)
            continue
        if m := re.search(r"上期付款金額.*?(-?\d[\d,]*)", line):
            st.summary["paid"] = dec(m.group(1))
            continue
        if m := re.match(r"^\s*上期金額\s+(-?[\d,]+)", line):
            st.summary["prev_due"] = dec(m.group(1))
            continue
        if m := re.match(r"^\s*總計\s+(-?[\d,]+)", line):
            st.summary["total_due"] = dec(m.group(1))
            continue
        m = re.match(r"^\s*(\d{2}/\d{2})\s+(\d{2}/\d{2})\s+(\S.*?)\s*$", line)
        if not m:
            continue
        tokens = re.findall(r"\S+", m.group(3))
        if not tokens or not NT_AMOUNT.match(tokens[-1]):
            st.warnings.append(f"找不到金額：{''.join(tokens)}")
            continue
        desc, country, currency, fx = _strip_tail(tokens[:-1])
        if not desc:
            st.warnings.append(f"找不到消費明細：{line.strip()}")
            continue
        amount = dec(tokens[-1])
        dates = [m.group(1), m.group(2)]
        date = with_year(dates[1], base_ym) if base_ym else dates[1]
        post_date = with_year(dates[0], base_ym) if base_ym else dates[0]
        st.transactions.append(
            Transaction(card, kind_of(desc, amount), date, post_date, desc, amount, country, currency, fx)
        )

    st.summary["new_charges"] = sum((t.amount_twd for t in st.transactions), Decimal("0"))
    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text(layout_text(doc))


def validate(st):
    s = st.summary
    if not st.transactions:
        st.warnings.append("沒有解析到任何交易，版面可能改版")
    missing = [k for k in ("prev_due", "paid", "total_due") if k not in s]
    if missing:
        if "total_due" in missing:
            st.warnings.append("找不到應繳總額（總計）")
        others = [k for k in missing if k != "total_due"]
        if others:
            st.warnings.append(f"帳單總額欄位缺少：{others}")
        return
    charges = sum((t.amount_twd for t in st.transactions), Decimal("0"))
    if s["prev_due"] + s["paid"] + charges != s["total_due"]:
        st.warnings.append(
            f"上期金額 {s['prev_due']} + 已付款 {s['paid']} + 本期明細 {charges} ≠ 總計 {s['total_due']}"
        )


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.ubot_card 帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
