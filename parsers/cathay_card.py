import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import AMOUNT, CURRENCY, dec, layout_text

SOURCE = {"folder": "cathay_bank", "sender": "service@pxbillrc01.cathaybk.com.tw", "match": None, "save": "card", "bank": "cathay_card", "label": "國泰世華信用卡", "institution": "cathay_card"}


def accepts(name):
    return "信用卡電子帳單" in name or "信用卡帳單" in name

MMDD = re.compile(r"^\d{2}/\d{2}$")
NT_AMOUNT = re.compile(r"^-?[\d,]+$")
SUMMARY_ROWS = {
    "上期帳單總額": "prev_due",
    "繳款小計": "paid",
    "正卡本期消費": "new_charges",
    "本期應繳總額": "total_due",
    "本期應繳總金額": "total_due",
}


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
    bank: str = "cathay_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def roc_iso(s):
    y, m, d = s.split("/")
    return f"{int(y) + 1911}-{m}-{d}"


def with_year(mmdd, stmt_iso):
    y, m = int(stmt_iso[:4]), int(stmt_iso[5:7])
    mm, dd = mmdd.split("/")
    return f"{y - 1 if int(mm) > m else y}-{mm}-{dd}"


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if re.search(r"繳款|扣繳|自動轉帳", desc) else "refund"
    if desc.startswith("國外交易手續費"):
        return "fee"
    if amount == 0:
        return "waived"
    return "purchase"


def _parse_tail(tokens):
    i = 0
    n = len(tokens)
    card = None
    if i < n and re.fullmatch(r"\d{4}", tokens[i]):
        card = tokens[i]
        i += 1
    while i < n and re.fullmatch(r"\d{4}", tokens[i]):
        i += 1
    country = ""
    if i < n and re.fullmatch(r"[A-Z]{2}", tokens[i]):
        country = tokens[i]
        i += 1
    currency = ""
    if i < n and CURRENCY.match(tokens[i]):
        currency = tokens[i]
        i += 1
    fx = None
    if i < n and AMOUNT.match(tokens[i]):
        fx = dec(tokens[i])
        i += 1
    while i < n and MMDD.match(tokens[i]):
        i += 1
    if i != n:
        return None
    return card, country, currency, fx


def parse_text(text):
    st = Statement()
    if m := re.search(r"\d{3}/\d{2}/\d{2}", text):
        st.statement_date = roc_iso(m.group(0))
    else:
        st.warnings.append("找不到帳單日期")
    if m := re.search(r"信用卡帳單\s*(\d{3})年\s*(\d{1,2})月", text):
        if st.statement_date:
            y, mo = int(m.group(1)) + 1911, int(m.group(2))
            if (y, mo) != (int(st.statement_date[:4]), int(st.statement_date[5:7])):
                st.warnings.append(f"帳單年月 {m.group(1)}年{m.group(2)}月 與結帳日 {st.statement_date} 不符")
    if m := re.search(r"將於\s*(\d{3}/\d{2}/\d{2}).*?扣款([\d,]+)元整", text, re.S):
        st.due_date = roc_iso(m.group(1))
    if m := re.search(r"\$([\d,]+)元\s*新臺幣最低應繳", text):
        st.summary["min_due"] = dec(m.group(1))

    in_table = False
    header = None
    for line in text.splitlines():
        flat = re.sub(r"\s+", "", line)
        if not in_table:
            if "交易說明" in flat:
                in_table = True
                header = line
            continue
        if "END" in flat and "----" in flat:
            in_table = False
            continue
        label = next((k for k in SUMMARY_ROWS if flat.startswith(k)), None)
        if label:
            amt = next(
                (w.group() for w in reversed(list(re.finditer(r"\S+", line))) if NT_AMOUNT.match(w.group())),
                None,
            )
            if amt:
                st.summary[SUMMARY_ROWS[label]] = dec(amt)
            continue
        m = re.match(r"^\s*(\d{2}/\d{2})\s+(\d{2}/\d{2})\s+", line)
        if not m:
            continue
        dates = [m.group(1), m.group(2)]
        offset = m.end()
        tokens = [(w.start(), w.group()) for w in re.finditer(r"\S+", line[offset:])]
        tokens = [(pos + offset, tok) for pos, tok in tokens]
        amt_col = header.find("新臺幣金額") if header else -1
        cands = [(j, pos, tok) for j, (pos, tok) in enumerate(tokens) if NT_AMOUNT.match(tok)]
        if amt_col >= 0:
            aligned = [c for c in cands if c[1] >= amt_col]
            if aligned:
                cands = aligned
        chosen = None
        for j, pos, tok in cands:
            tail = _parse_tail([t for _, t in tokens[j + 1:]])
            if tail is not None:
                chosen = (j, tok, tail)
                break
        desc = "".join(t for _, t in tokens[:chosen[0]]) if chosen else "".join(t for _, t in tokens)
        if chosen is None:
            st.warnings.append(f"找不到金額：{desc}")
            continue
        j, tok, (card, country, cur, fx) = chosen
        amount = dec(tok)
        kind = kind_of(desc, amount)
        date = with_year(dates[0], st.statement_date) if st.statement_date else dates[0]
        post_date = with_year(dates[1], st.statement_date) if st.statement_date else dates[1]
        st.transactions.append(
            Transaction(card, kind, date, post_date, desc, amount, country, cur, fx)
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
    nonpay = [t for t in st.transactions if t.kind != "payment"]
    missing = [
        k for k in ("new_charges", "total_due")
        if k not in s and not (k == "new_charges" and not nonpay)
    ]
    if missing:
        st.warnings.append(f"帳單總額欄位缺少：{missing}")
        return
    # 首期帳單可能沒有「上期帳單總額」與「繳款小計」列，視為 0
    prev_due = s.get("prev_due", Decimal("0"))
    paid = s.get("paid", Decimal("0"))
    new_charges = s.get("new_charges", Decimal("0"))
    charges = sum((t.amount_twd for t in nonpay), Decimal("0"))
    payments = sum((t.amount_twd for t in st.transactions if t.kind == "payment"), Decimal("0"))
    if charges != new_charges:
        st.warnings.append(f"消費合計 {charges} ≠ 正卡本期消費 {new_charges}（可能漏讀或多讀）")
    if payments != paid:
        st.warnings.append(f"還款合計 {payments} ≠ 繳款小計 {paid}")
    if prev_due + paid + new_charges != s["total_due"]:
        st.warnings.append("上期帳單 + 繳款 + 本期消費 ≠ 本期應繳總額")
    if not st.transactions:
        st.warnings.append("沒有解析到任何交易，版面可能改版")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.cathay_card 帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
