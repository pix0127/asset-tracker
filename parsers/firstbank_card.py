import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec

SOURCE = {"folder": "firstbank_card", "sender": "service@ebill.firstbank.tw", "match": "電子對帳單", "save": "card", "bank": "firstbank_card", "label": "第一銀行信用卡", "institution": "firstbank_card"}

ROC_DATE = re.compile(r"^(\d{3})/(\d{2})/(\d{2})$")
MMDD = re.compile(r"^(\d{2})/(\d{2})$")
MMDD_DESC = re.compile(r"^(\d{2})/(\d{2})\s+(.+)$")
AMOUNT = re.compile(r"^-?[\d,]+$")
PAYMENT_WORDS = re.compile(r"繳款|扣繳|自動轉帳|自動扣繳|已收到")
FEE_WORDS = re.compile(r"手續費")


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
    bank: str = "firstbank_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def roc_iso(s):
    y, m, d = s.split("/")
    yy = int(y)
    if yy < 1900:
        yy += 1911
    return f"{yy:04d}-{int(m):02d}-{int(d):02d}"


def with_year(mmdd, ref_iso):
    m, d = mmdd.split("/")
    if not ref_iso:
        return f"{m}-{d}"
    y, mon = int(ref_iso[:4]), int(ref_iso[5:7])
    return f"{y - 1 if int(m) > mon else y}-{int(m):02d}-{int(d):02d}"


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if PAYMENT_WORDS.search(desc) else "refund"
    if FEE_WORDS.search(desc):
        return "fee"
    if amount == 0:
        return "waived"
    return "purchase"


def parse_text(text):
    st = Statement()
    lines = [ln.rstrip("\r") for ln in text.splitlines()]
    stripped = [ln.strip() for ln in lines]
    if "信用卡消費明細" not in text:
        st.warnings.append("不是第一銀行信用卡電子對帳單")
        return st

    # 帳單摘要列：新臺幣 + 上期/已繳/新增/回饋/應繳 + 結帳日
    summary_idx = None
    for i, line in enumerate(stripped):
        if line not in ("新臺幣", "新台幣"):
            continue
        vals = []
        j = i + 1
        while j < len(stripped) and len(vals) < 6:
            if stripped[j]:
                vals.append(stripped[j])
            j += 1
        if len(vals) == 6 and all(AMOUNT.match(v) for v in vals[:5]) and ROC_DATE.match(vals[5]):
            st.summary["prev_due"] = dec(vals[0])
            st.summary["paid"] = dec(vals[1])
            st.summary["new_charges"] = dec(vals[2])
            st.summary["adjust"] = dec(vals[3])
            st.summary["total_due"] = dec(vals[4])
            st.statement_date = roc_iso(vals[5])
            summary_idx = i
            break
    if not st.statement_date:
        st.warnings.append("找不到帳單摘要（新臺幣／金額列）")
        return st

    # 繳款截止日：摘要表之前出現的另一個日期
    for line in stripped[:summary_idx]:
        m = re.match(r"^(\d{3}/\d{2}/\d{2})$", line)
        if m and roc_iso(m.group(1)) != st.statement_date:
            st.due_date = roc_iso(m.group(1))
            break
    if not st.due_date:
        m = re.search(r"繳款截止日[：:]\s*(\d{3}/\d{2}/\d{2})", text)
        if m:
            st.due_date = roc_iso(m.group(1))

    # 最低應繳金額
    min_due = None
    for i, line in enumerate(stripped):
        m = re.search(r"最低應繳[：:]\s*([\d,]+)", line)
        if m:
            min_due = dec(m.group(1))
            break
        if line == "最低應繳金額":
            for j in range(i + 1, min(len(stripped), i + 4)):
                if AMOUNT.match(stripped[j]):
                    min_due = dec(stripped[j])
                    break
            if min_due is not None:
                break
    if min_due is None:
        if "無須繳款" in text or st.summary.get("total_due", Decimal(0)) <= 0:
            min_due = Decimal(0)
        else:
            st.warnings.append("找不到最低應繳金額")
            min_due = Decimal(0)
    st.summary["min_due"] = min_due

    # 交易明細：從摘要表之後到「您的本期金額總計」為止
    start = summary_idx + 1
    end = next((i for i in range(start, len(stripped)) if "您的本期金額總計" in stripped[i] or stripped[i].startswith("---------") and "結束" in stripped[i]), len(stripped))
    current_card = None
    pending_date1 = None
    pending_date2 = None
    pending_tx = None
    for i in range(start, end):
        line = stripped[i]
        if not line:
            continue
        if "卡號" in line and "****" in line:
            digits = re.findall(r"\d{4}", line)
            if digits:
                current_card = digits[-1]
            continue
        if line in ("消費日", "入帳", "起息日", "消費明細說明", "新臺幣金額", "後四碼", "消費", "國家", "幣別", "外幣金額", "折算日", "小計"):
            continue
        if line.startswith("本期將於"):
            continue
        m = MMDD.match(line)
        if m:
            if pending_date1 is None:
                pending_date1 = line
            elif pending_date2 is None and pending_tx is None:
                pending_date2 = line
            else:
                st.warnings.append(f"連續兩個日期列：{pending_date1} / {line}")
            continue
        m = MMDD_DESC.match(line)
        if m:
            if pending_tx is not None:
                st.warnings.append(f"交易列未取得金額：{pending_tx['desc'][:40]}")
                pending_tx = None
            if pending_date1 is not None:
                d1 = pending_date1
                d2 = f"{m.group(1)}/{m.group(2)}"
                desc = m.group(3).strip()
                pending_date1 = pending_date2 = None
            else:
                d1 = d2 = f"{m.group(1)}/{m.group(2)}"
                desc = m.group(3).strip()
            pending_tx = {"d1": d1, "d2": d2, "desc": desc}
            continue
        if pending_tx is not None and AMOUNT.match(line):
            amount = dec(line)
            d1 = with_year(pending_tx["d1"], st.statement_date)
            d2 = with_year(pending_tx["d2"], st.statement_date)
            desc = pending_tx["desc"]
            st.transactions.append(
                Transaction(
                    current_card,
                    kind_of(desc, amount),
                    d1,
                    d2,
                    desc,
                    amount,
                )
            )
            pending_tx = None
            continue
        # 舊版版面：日期、說明各自獨立一行（有時只有一個日期）
        if pending_date1 is not None and pending_tx is None:
            pending_tx = {"d1": pending_date1, "d2": pending_date2 or pending_date1, "desc": line}
            pending_date1 = pending_date2 = None
            continue

    if pending_tx is not None:
        st.warnings.append(f"交易列未取得金額：{pending_tx['desc'][:40]}")

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text("\n".join(page.get_text() for page in doc))


def validate(st):
    if not st.statement_date:
        st.warnings.append("找不到帳單結帳日")
    if not st.transactions:
        st.warnings.append("沒有解析到任何交易")
    s = st.summary
    if "new_charges" not in s or "total_due" not in s:
        return
    charges = sum((t.amount_twd for t in st.transactions if t.amount_twd > 0), Decimal(0))
    paid = sum((-t.amount_twd for t in st.transactions if t.kind == "payment"), Decimal(0))
    adjust = sum((t.amount_twd for t in st.transactions if t.kind != "payment" and t.amount_twd < 0), Decimal(0))
    if charges != s.get("new_charges"):
        st.warnings.append(f"本期新增合計 {charges} ≠ 本期新增金額 {s.get('new_charges')}（可能漏讀或多讀）")
    if paid != s.get("paid"):
        st.warnings.append(f"繳款合計 {paid} ≠ 已繳金額 {s.get('paid')}")
    if adjust != s.get("adjust", Decimal(0)):
        st.warnings.append(f"回饋及調整 {adjust} ≠ 對帳單 {s.get('adjust')}")
    if s.get("prev_due", Decimal(0)) - s.get("paid", Decimal(0)) + s.get("new_charges", Decimal(0)) + s.get("adjust", Decimal(0)) != s.get("total_due"):
        st.warnings.append("上期應繳 - 已繳 + 本期新增 + 回饋調整 ≠ 本期應繳金額")
    for t in st.transactions:
        if t.kind == "payment" and len(t.description) == 0:
            st.warnings.append("付款交易缺少摘要")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.firstbank_card 電子對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
