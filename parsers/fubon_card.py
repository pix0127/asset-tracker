import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import CURRENCY, MASKED_ACCT, dec, layout_text

SOURCE = {"folder": "fubon_card", "sender": "taipeifubon.com.tw", "match": None, "save": "card", "bank": "fubon_card", "label": "台北富邦信用卡", "institution": "fubon_card"}

DATE = r"(?<!\d)(\d{4}|\d{3})[/年](\d{1,2})[/月](\d{1,2})日?"
DATE_FULL = re.compile(r"^" + DATE + r"$")
START = re.compile(r"^\s*" + DATE + r"(?=\s|$)")
MMDD = re.compile(r"^\d{2}/\d{2}$")
NT_AMOUNT = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
NUMBER = re.compile(r"^-?\d[\d,]*(?:\.\d+)?$")
CARD = re.compile(r"末\s*[4四]\s*碼\s*[:：]?\s*(\d{4})")
FW = str.maketrans("０１２３４５６７８９", "0123456789")
TOTAL_LABELS = ("本期應繳總額", "本期應繳金額")
AMOUNT_SEARCH = re.compile(r"-?[\d,]+(?:\.\d+)?")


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
    bank: str = "fubon_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def date_iso(m):
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 1000:
        y += 1911
    return f"{y:04d}-{mo:02d}-{d:02d}"


def with_year(mmdd, stmt_iso):
    y, m = int(stmt_iso[:4]), int(stmt_iso[5:7])
    mm, dd = mmdd.split("/")
    return f"{y - 1 if int(mm) > m else y}-{mm}-{dd}"


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if re.search(r"繳款|扣繳|自動轉帳|自扣|已入帳|付款", desc) else "refund"
    if re.search(r"手續費|服務費", desc):
        return "fee"
    return "purchase"


def _after_label(text, label):
    for line in text.splitlines():
        idx = line.find(label)
        if idx >= 0:
            return line[idx + len(label):]
    return None


def parse_text(text):
    text = text.translate(FW)
    st = Statement()
    if m := re.search(r"帳單結帳日\s*[:：]?\s*" + DATE, text):
        st.statement_date = date_iso(m)
    else:
        st.warnings.append("找不到帳單日期")
    if m := re.search(r"繳款截止日\s*[:：]?\s*" + DATE, text):
        st.due_date = date_iso(m)

    no_payment = False
    if (rest := _after_label(text, "前期應繳總額")) is not None:
        if amt := AMOUNT_SEARCH.search(rest):
            st.summary["prev_due"] = dec(amt.group())
    total_rest = None
    for label in TOTAL_LABELS:
        if (rest := _after_label(text, label)) is not None:
            total_rest = rest
            break
    if total_rest is not None:
        if "無需繳款" in total_rest:
            st.summary["total_due"] = Decimal("0")
            no_payment = True
        elif amt := AMOUNT_SEARCH.search(total_rest):
            st.summary["total_due"] = dec(amt.group())
    if "total_due" not in st.summary and "無需繳款" in text:
        st.summary["total_due"] = Decimal("0")
        no_payment = True
    if no_payment:
        st.due_date = ""
    if (rest := _after_label(text, "最低應繳金額")) is not None:
        if amt := AMOUNT_SEARCH.search(rest):
            st.summary["min_due"] = dec(amt.group())

    card = None
    for line in text.splitlines():
        if m := CARD.search(line):
            card = m.group(1)
            continue
        m = START.match(line)
        if not m:
            continue
        offset = m.end()
        tokens = [(w.start() + offset, w.group()) for w in re.finditer(r"\S+", line[offset:])]
        if not tokens or not NT_AMOUNT.match(tokens[-1][1]):
            continue
        amount = dec(tokens[-1][1])
        tail_start = len(tokens) - 1
        currency = ""
        fx = None
        if tail_start >= 2 and CURRENCY.match(tokens[tail_start - 2][1]) and NUMBER.match(tokens[tail_start - 1][1]):
            cur = tokens[tail_start - 2][1]
            if cur != "TWD":
                currency = cur
                fx = dec(tokens[tail_start - 1][1])
            tail_start -= 2
        post_idx = None
        for j in range(tail_start):
            tok = tokens[j][1]
            if DATE_FULL.match(tok) or MMDD.match(tok):
                post_idx = j
                break
        if post_idx is not None:
            tok = tokens[post_idx][1]
            if DATE_FULL.match(tok):
                post_date = date_iso(DATE_FULL.match(tok))
            elif st.statement_date:
                post_date = with_year(tok, st.statement_date)
            else:
                post_date = tok
        else:
            post_date = date_iso(m)
        desc_parts = []
        for j, (_, tok) in enumerate(tokens[:tail_start]):
            if j == post_idx or MASKED_ACCT.match(tok):
                continue
            desc_parts.append(tok)
        desc = "".join(desc_parts)
        date = date_iso(m)
        kind = kind_of(desc, amount)
        if post_idx is None and kind == "purchase" and "費" in desc:
            kind = "fee"
        st.transactions.append(Transaction(card, kind, date, post_date, desc, amount, "", currency, fx))

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text(layout_text(doc))


def validate(st):
    s = st.summary
    if "total_due" not in s:
        st.warnings.append("找不到應繳總額")
    if "prev_due" not in s:
        st.warnings.append("找不到前期應繳總額")
    if not st.transactions:
        st.warnings.append("沒有解析到任何交易，版面可能改版")
    if "prev_due" in s and "total_due" in s:
        detail = sum((t.amount_twd for t in st.transactions), Decimal("0"))
        expected = s["prev_due"] + detail
        if expected != s["total_due"]:
            st.warnings.append(
                f"前期應繳總額 {s['prev_due']} + 明細合計 {detail} = {expected} ≠ 本期應繳總額 {s['total_due']}"
            )


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.fubon_card 帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
