import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import AMOUNT, CURRENCY, dec, layout_text

SOURCE = {"folder": "taishin", "sender": "webmaster@bhurecv.taishinbank.com.tw", "match": "Creditcard", "save": "card", "bank": "taishin_card", "label": "台新信用卡", "institution": "taishin_card"}

ROC = re.compile(r"^(\d{3})/(\d{2})/(\d{2})$")
NT_AMOUNT = re.compile(r"^-?[\d,]+$")
CARD = re.compile(r"卡號末四碼[:：](\d{4})")
LABELS = {
    "prev_due": "上期應繳總額",
    "paid": "已繳退款總額",
    "prev_balance": "前期餘額",
    "new_charges": "本期新增款項",
    "total_due": "本期累計應繳金額",
    "min_due": "本期最低應繳金額",
    "credit_limit": "信用額度\\(NT\\$?\\)",
}
REQUIRED = ("prev_due", "paid", "prev_balance", "new_charges", "total_due")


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
    bank: str = "taishin_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def roc_iso(s):
    mt = ROC.match(s)
    if mt is None:
        raise ValueError(f"日期格式不符：{s}")
    y, m, d = mt.groups()
    return f"{int(y) + 1911}-{m}-{d}"


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if re.search(r"繳款|扣繳|自動轉帳", desc) else "refund"
    if desc.startswith("國外交易服務費"):
        return "fee"
    return "purchase"


def _parse_tail(tokens):
    i, n = 0, len(tokens)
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
    if i != n:
        return None
    return country, currency, fx


def parse_text(text):
    st = Statement()
    if m := re.search(r"帳單結帳日\s*(\d{3}/\d{2}/\d{2})", text):
        st.statement_date = roc_iso(m.group(1))
    else:
        st.warnings.append("找不到帳單結帳日")
    if m := re.search(r"繳款截止日\s*(\d{3}/\d{2}/\d{2})", text):
        st.due_date = roc_iso(m.group(1))
    for key, label in LABELS.items():
        if m := re.search(label + r"\s*(-?[\d,]+)", text):
            st.summary[key] = dec(m.group(1))

    in_table, header, card = False, None, None
    rows, conts = [], []
    for line_no, line in enumerate(text.splitlines()):
        flat = re.sub(r"\s+", "", line)
        if "消費日入帳起息日消費明細" in flat:
            in_table = True
            header = line
            continue
        if not in_table:
            continue
        if "本期消費回饋" in flat or "本年度截至" in flat:
            in_table = False
            continue
        if m := CARD.search(flat):
            card = m.group(1)
            continue
        amt_col = header.find("新臺幣金額") if header else -1
        m = re.match(r"^\s*(\d{3}/\d{2}/\d{2})\s+(\d{3}/\d{2}/\d{2})(?:\s+|$)", line)
        if m:
            dates = [m.group(1), m.group(2)]
            offset = m.end()
            tokens = [(w.start() + offset, w.group()) for w in re.finditer(r"\S+", line[offset:])]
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
                rows.append({
                    "line": line_no, "card": card, "dates": dates, "own": desc, "desc": [],
                    "amount": None, "country": "", "currency": "", "fx": None,
                })
                continue
            j, tok, (country, cur, fx) = chosen
            amount = dec(tok)
            rows.append({
                "line": line_no, "card": card, "dates": dates, "own": desc, "desc": [],
                "amount": amount, "country": country, "currency": cur, "fx": fx,
            })
            continue
        tokens = [(w.start(), w.group()) for w in re.finditer(r"\S+", line)]
        if amt_col >= 0:
            nt = [
                (j, pos, tok) for j, (pos, tok) in enumerate(tokens)
                if pos >= amt_col and (NT_AMOUNT.match(tok) or AMOUNT.match(tok))
            ]
        else:
            nt = [(j, pos, tok) for j, (pos, tok) in enumerate(tokens) if NT_AMOUNT.match(tok)]
        if nt:
            j, pos, tok = nt[-1]
            desc = "".join(t for _, t in tokens[:j])
            if flat.startswith("循環信用利息") or flat.startswith("違約金") or "手續費" in desc:
                fee = dec(tok)
                if fee != 0:
                    st.transactions.append(
                        Transaction(card, "fee", st.statement_date, st.statement_date, desc, fee)
                    )
            continue
        if amt_col >= 0:
            desc = "".join(tok for pos, tok in tokens if pos < amt_col)
            conts.append((line_no, desc))
        else:
            has_amount = any(AMOUNT.match(tok) or NT_AMOUNT.match(tok) for pos, tok in tokens)
            if not has_amount:
                desc = "".join(tok for pos, tok in tokens)
                conts.append((line_no, desc))

    for line_no, desc in conts:
        if rows:
            target = min(rows, key=lambda r: (abs(r["line"] - line_no), bool(r["own"]), r["line"]))
            target["desc"].append((line_no, desc))

    for r in rows:
        if r["amount"] is None:
            continue
        desc = "".join(
            t for _, t in sorted([(r["line"], r["own"])] + r["desc"]) if t
        )
        amount = r["amount"]
        kind = kind_of(desc, amount)
        st.transactions.append(
            Transaction(
                r["card"], kind, roc_iso(r["dates"][0]), roc_iso(r["dates"][1]), desc, amount,
                r["country"], r["currency"], r["fx"],
            )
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
    missing = [k for k in REQUIRED if k not in s]
    if missing:
        st.warnings.append(f"帳務資訊缺少欄位：{missing}")
        return
    charges = sum((t.amount_twd for t in st.transactions if t.amount_twd > 0), Decimal("0"))
    payments = -sum((t.amount_twd for t in st.transactions if t.amount_twd < 0), Decimal("0"))
    if charges != s["new_charges"]:
        st.warnings.append(f"消費合計 {charges} ≠ 本期新增款項 {s['new_charges']}（可能漏讀或多讀）")
    if payments != s["paid"]:
        st.warnings.append(f"還款合計 {payments} ≠ 已繳退款總額 {s['paid']}")
    if s["prev_due"] - s["paid"] != s["prev_balance"]:
        st.warnings.append("上期應繳 − 已繳退款 ≠ 前期餘額")
    if s["prev_balance"] + s["new_charges"] != s["total_due"]:
        st.warnings.append("前期餘額 + 本期新增 ≠ 本期累計應繳")
    if not st.transactions:
        st.warnings.append("沒有解析到任何消費，版面可能改版")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.taishin_card 帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
