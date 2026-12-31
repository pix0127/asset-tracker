import json
import re
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec

SOURCE = {"folder": "dbs_card", "sender": "eservicetw@dbs.com", "match": None, "save": "card", "bank": "dbs_card", "label": "星展信用卡", "institution": "dbs_card"}

TITLE = re.compile(r"(\d{4})年(\d{2})月信用卡帳單")
DATE = re.compile(r"^\d{4}/\d{2}/\d{2}$")
TX_START = re.compile(r"^(\d{4}/\d{2}/\d{2})\s+(\d{4}/\d{2}/\d{2})\s+(.+)$")
AMOUNT = re.compile(r"^-?[\d,]+$")
FOREIGN = re.compile(r"^([\d,.]+)/([A-Z]{3})$")
CARD_MARKER = re.compile(r"卡號末\s*[4４]\s*碼\s*([0-9０-９]{4})")
PAYMENT_WORDS = re.compile(r"繳款|扣繳|自動轉帳|扣款|已入帳")
FEE_WORDS = re.compile(r"手續費|年費|利息|違約金")
COUNTRIES = {
    "USA": "US", "JPN": "JP", "GBR": "GB", "KOR": "KR", "HKG": "HK", "SGP": "SG", "CHN": "CN",
    "DEU": "DE", "FRA": "FR", "THA": "TH", "MYS": "MY", "AUS": "AU", "CAN": "CA", "NZL": "NZ",
    "NLD": "NL", "ITA": "IT", "ESP": "ES", "VNM": "VN", "PHL": "PH", "IDN": "ID", "MAC": "MO",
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
    bank: str = "dbs_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def iso(s):
    return s.replace("/", "-")


def parse_amount_line(line):
    t = line.replace(" ", "")
    t = re.sub(r"〈.*?〉", "", t)
    m = re.match(r"-?[\d,]+", t)
    if not m:
        return None
    return dec(m.group(0))


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if PAYMENT_WORDS.search(desc) else "refund"
    if FEE_WORDS.search(desc):
        return "fee"
    if amount == 0:
        return "waived"
    return "purchase"


def clean_country(raw):
    raw = raw.strip()
    if not raw:
        return ""
    first = raw.split()[0].upper()
    if first in COUNTRIES:
        return COUNTRIES[first]
    if re.fullmatch(r"[A-Z]{2}", first):
        return first
    return ""


def split_desc(raw):
    raw = raw.strip()
    if " / " in raw:
        desc, loc = raw.split(" / ", 1)
        return desc.strip(), clean_country(loc)
    return raw, ""


def parse_text(text):
    st = Statement()
    lines = [ln.strip() for ln in text.splitlines()]
    if not TITLE.search(text):
        st.warnings.append("不是星展信用卡對帳單")
        return st

    # 帳務明細摘要區
    try:
        s0 = next(i for i, l in enumerate(lines) if l.startswith("帳務明細"))
    except StopIteration:
        st.warnings.append("找不到帳務明細區塊")
        return st
    s1 = next((i for i in range(s0 + 1, len(lines)) if lines[i].startswith("回饋獎勵計畫")), len(lines))
    block = [l for l in lines[s0:s1] if l]
    dates = [iso(l) for l in block if DATE.match(l)]
    st.statement_date = dates[0] if dates else ""
    if len(dates) >= 2:
        st.due_date = dates[1]
    if not st.statement_date:
        st.warnings.append("找不到帳單結帳日")
        return st
    if not st.due_date:
        m = re.search(r"繳交截止日[：:]\s*(\d{4})年(\d{2})月(\d{2})日", text)
        if m:
            st.due_date = f"{m[1]}-{m[2]}-{m[3]}"

    rate_i = next((i for i, l in enumerate(block) if "%至" in l or "至" in l and "%" in l), None)
    if rate_i is None:
        st.warnings.append("找不到利率列，無法定位帳單金額")
        return st
    vals = []
    for l in block[rate_i + 1:]:
        v = parse_amount_line(l)
        if v is not None:
            vals.append(v)
        if len(vals) == 5:
            break
    if len(vals) < 5:
        st.warnings.append("帳單摘要金額不足 5 項")
        return st
    st.summary["prev_due"] = vals[0]
    st.summary["paid"] = vals[1]
    st.summary["new_charges"] = vals[2]
    st.summary["total_due"] = vals[3]
    st.summary["min_due"] = vals[4]

    # 交易明細
    current_card = None
    pending = None
    started = False
    for raw_line in lines:
        line = raw_line
        if not line:
            continue
        if "您本期的消費明細如下" in line:
            started = True
            continue
        if not started:
            continue
        norm = unicodedata.normalize("NFKC", line)
        mcard = CARD_MARKER.search(norm)
        if mcard:
            current_card = mcard.group(1)
            continue
        m = TX_START.match(line)
        if m:
            if pending is not None and pending.get("amount") is None:
                st.warnings.append(f"交易列缺少金額：{pending['desc'][:60]}")
            pending = {
                "date": iso(m.group(1)),
                "post_date": iso(m.group(2)),
                "raw_desc": m.group(3).strip(),
                "amount": None,
                "currency": "",
                "foreign_amount": None,
            }
            continue
        if pending is None:
            continue
        if DATE.match(line):
            continue
        if amount := AMOUNT.match(line):
            pending["amount"] = dec(line)
            desc, country = split_desc(pending["raw_desc"])
            amount_val = pending["amount"]
            st.transactions.append(
                Transaction(
                    current_card,
                    kind_of(desc, amount_val),
                    pending["date"],
                    pending["post_date"],
                    desc,
                    amount_val,
                    country,
                    pending["currency"],
                    pending["foreign_amount"],
                )
            )
            pending = None
            continue
        mfx = FOREIGN.match(line)
        if mfx:
            pending["foreign_amount"] = dec(mfx.group(1))
            pending["currency"] = mfx.group(2)
            continue
        # 其餘文字列：續行的城市、分隔線、小計標題等
        if line.startswith("- 續下頁") or line.startswith("注意事項") or "信用卡各項計費說明" in line:
            if pending.get("amount") is None:
                st.warnings.append(f"交易列缺少金額：{pending['desc'][:60]}")
            pending = None
            started = False

    if pending is not None and pending.get("amount") is None:
        st.warnings.append(f"交易列缺少金額：{pending['desc'][:60]}")

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text("\n".join(page.get_text() for page in doc))


def validate(st):
    s = st.summary
    if "total_due" not in s:
        st.warnings.append("找不到本期應繳金額")
        return
    if not st.transactions:
        st.warnings.append("沒有解析到任何交易")
    charges = sum((t.amount_twd for t in st.transactions if t.amount_twd > 0), Decimal(0))
    credits = sum((-t.amount_twd for t in st.transactions if t.amount_twd < 0), Decimal(0))
    if charges != s.get("new_charges"):
        st.warnings.append(f"消費合計 {charges} ≠ 本期新增消費 {s.get('new_charges')}（可能漏讀或多讀）")
    if credits != s.get("paid"):
        st.warnings.append(f"繳款與退款合計 {credits} ≠ 已繳/貸項 {s.get('paid')}")
    if s.get("prev_due", Decimal(0)) - s.get("paid", Decimal(0)) + s.get("new_charges", Decimal(0)) != s.get("total_due"):
        st.warnings.append("上期帳單 - 已繳 + 本期新增 ≠ 本期應繳金額")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.dbs_card 帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
