import calendar
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec, layout_text

SOURCE = {"folder": "sinopac_card", "sender": "banksinopac.com.tw", "match": "信用卡", "save": "card", "bank": "sinopac_card", "label": "永豐信用卡", "institution": "sinopac_card"}

NT_AMOUNT = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
DATE_BODY = r"(?<!\d)(\d{3}|\d{4})\s*(?:/|\s*年\s*)\s*(\d{1,2})\s*(?:/|\s*月\s*)\s*(\d{1,2})\s*日?(?!\d)"
BILL_YM_NAMED = re.compile(r"(?<!\d)(\d{3}|\d{4})\s*年\s*(\d{1,2})\s*月[^\n]{0,40}?信用卡")
BILL_YM = re.compile(r"(?<!\d)(\d{3}|\d{4})\s*年\s*(\d{1,2})\s*月")
CLOSING = re.compile(r"結帳日\s*[:：]?\s*" + DATE_BODY)
DUE = re.compile(r"繳款截止日\s*[:：]?\s*" + DATE_BODY)
FX_TAIL = re.compile(r"\s+(\d{2}/\d{2})\s+([A-Z]{3})\s*(-?[\d,]+(?:\.\d+)?)\s*$")
HEADER_WORDS = ("消費日", "入帳起息日", "卡號末四碼", "帳單說明", "臺幣金額", "外幣折算日", "外幣金額")
SUMMARY_LABELS = ("本期應繳金額合計", "本期應繳總金額", "本期應繳總額", "最低應繳金額")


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
    bank: str = "sinopac_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def _year(y):
    return int(y) + 1911 if len(y) == 3 else int(y)


def _ymd_iso(m):
    y, mo, d = _year(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{y:04d}-{mo:02d}-{d:02d}"


def with_year(mmdd, stmt_iso):
    y, mo = int(stmt_iso[:4]), int(stmt_iso[5:7])
    mm, dd = mmdd.split("/")
    return f"{y - 1 if int(mm) > mo else y:04d}-{mm}-{dd}"


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if re.search(r"繳款|扣繳|自動轉帳|自扣|已入帳|付款", desc) else "refund"
    if re.search(r"手續費|服務費", desc):
        return "fee"
    return "purchase"


def _ignore_line(flat):
    if any(w in flat for w in HEADER_WORDS):
        return True
    if any(flat.startswith(k) for k in SUMMARY_LABELS):
        return True
    return "結帳日" in flat or "繳款截止日" in flat


def _prefix_text(line):
    tokens = line.split()
    if not tokens:
        return None
    flat = re.sub(r"\s+", "", line)
    if _ignore_line(flat):
        return None
    if any(re.fullmatch(r"\d{2}/\d{2}", t) or NT_AMOUNT.fullmatch(t) for t in tokens):
        return None
    return "".join(tokens)


def parse_text(text):
    st = Statement()
    ym = BILL_YM_NAMED.search(text) or BILL_YM.search(text)
    if ym:
        y, mo = _year(ym.group(1)), int(ym.group(2))
        if not 1 <= mo <= 12:
            y, mo = None, None
    else:
        y, mo = None, None

    if m := CLOSING.search(text):
        st.statement_date = _ymd_iso(m)
    elif y is not None and mo is not None:
        st.statement_date = f"{y:04d}-{mo:02d}-{calendar.monthrange(y, mo)[1]:02d}"
        st.warnings.append("找不到結帳日，用帳單月底代替")
    else:
        st.warnings.append("找不到帳單日期")

    if m := DUE.search(text):
        st.due_date = _ymd_iso(m)
    if m := re.search(r"本期應繳金額合計\s*[:：]?\s*(-?[\d,]+)", text):
        st.summary["new_charges"] = dec(m.group(1))
    if m := re.search(r"本期應繳總(?:金)?額\s*[:：]?\s*(-?[\d,]+)", text):
        st.summary["total_due"] = dec(m.group(1))
    if m := re.search(r"最低應繳金額\s*[:：]?\s*(-?[\d,]+)", text):
        st.summary["min_due"] = dec(m.group(1))

    in_table = False
    pending = []
    for line in text.splitlines():
        flat = re.sub(r"\s+", "", line)
        if not in_table:
            if flat == "消費日" or (
                "消費日" in flat and any(k in flat for k in ("入帳起息日", "卡號末四碼", "帳單說明", "臺幣金額"))
            ):
                in_table = True
            continue
        m = re.match(r"^\s*(\d{2}/\d{2})\s+(\d{2}/\d{2})(?:\s+(.*?))?\s*$", line)
        if not m:
            if _ignore_line(flat):
                continue
            prefix = _prefix_text(line)
            if prefix:
                pending.append(prefix)
            continue

        dates = [m.group(1), m.group(2)]
        rest = m.group(3) or ""
        card = None
        cm = re.match(r"^(\d{4})\s+(.*)$", rest)
        if cm:
            card, body = cm.group(1), cm.group(2)
        else:
            body = rest

        currency, fx = "", None
        if tm := FX_TAIL.search(body):
            currency, fx_tok = tm.group(2), tm.group(3)
            fx = dec(fx_tok)
            body = body[:tm.start()]

        tokens = body.split()
        if not tokens or not NT_AMOUNT.fullmatch(tokens[-1]):
            desc = "".join(pending) + "".join(tokens)
            st.warnings.append(f"找不到金額：{desc}")
            pending = []
            continue
        amount = dec(tokens[-1])
        own = re.sub(r"^[A-Z]-\s*", "", "".join(tokens[:-1]))
        desc = "".join(pending) + own
        pending = []
        kind = kind_of(desc, amount)
        date = with_year(dates[0], st.statement_date) if st.statement_date else dates[0]
        post_date = with_year(dates[1], st.statement_date) if st.statement_date else dates[1]
        st.transactions.append(
            Transaction(card, kind, date, post_date, desc, amount, "", currency, fx)
        )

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
        st.warnings.append("找不到本期應繳總金額")
    if not st.transactions:
        st.warnings.append("沒有解析到任何交易，版面可能改版")
    if "new_charges" not in s:
        st.warnings.append("找不到本期應繳金額合計")
        return
    charges = sum((t.amount_twd for t in st.transactions if t.kind != "payment"), Decimal("0"))
    if charges != s["new_charges"]:
        st.warnings.append(
            f"非繳款交易合計 {charges} ≠ 本期應繳金額合計 {s['new_charges']}（可能漏讀或多讀）"
        )


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.sinopac_card 帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
