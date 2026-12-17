import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import CURRENCY, dec, layout_text

SOURCE = {"folder": "esun_card", "sender": "esunbank.com.tw", "match": None, "save": "card", "bank": "esun_card", "label": "玉山信用卡", "institution": "esun_card"}

MMDD = re.compile(r"^\d{2}/\d{2}$")
NUM = re.compile(r"^-?\d{1,3}(?:,\d{3})*(?:\.\d+)?$")
FULL_DATE = re.compile(
    r"(?<!\d)(\d{3}|\d{4})(?:/(\d{2})/(\d{2})|年\s*(\d{1,2})月\s*(\d{1,2})日)(?!\d)"
)
CARD = re.compile(r"卡號[:：]\s*([0-9xX*\-]+)")
PAYMENT_WORDS = re.compile(r"繳款|扣繳|自動轉帳|自扣|已入帳|付款")
FEE_WORDS = re.compile(r"手續費|服務費")
SUMMARY_LABELS = (
    ("上期應繳金額", "prev_due"),
    ("本期合計", "new_charges"),
    ("本期應繳總金額", "total_due"),
    ("臺幣應繳總金額", "total_due"),
    ("最低應繳金額", "min_due"),
)
COUNTRY_ALIASES = {
    "USA": "US",
    "JPN": "JP",
    "GBR": "GB",
    "KOR": "KR",
    "HKG": "HK",
    "SGP": "SG",
    "CHN": "CN",
    "DEU": "DE",
    "FRA": "FR",
    "THA": "TH",
    "MYS": "MY",
    "AUS": "AU",
    "CAN": "CA",
    "NZL": "NZ",
    "美國": "US",
    "日本": "JP",
    "韓國": "KR",
    "香港": "HK",
    "新加坡": "SG",
    "中國": "CN",
    "德國": "DE",
    "法國": "FR",
    "泰國": "TH",
    "馬來西亞": "MY",
    "澳洲": "AU",
    "加拿大": "CA",
    "紐西蘭": "NZ",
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
    bank: str = "esun_card"
    statement_date: str = ""
    due_date: str = ""
    summary: dict = field(default_factory=dict)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def norm_date(m):
    y = int(m.group(1))
    if len(m.group(1)) == 3:
        y += 1911
    month = m.group(2) or m.group(4)
    day = m.group(3) or m.group(5)
    return f"{y:04d}-{int(month):02d}-{int(day):02d}"


def full_dates(text):
    return [norm_date(m) for m in FULL_DATE.finditer(text)]


def label_date(text, label):
    for line in text.splitlines():
        idx = line.find(label)
        if idx < 0:
            continue
        m = FULL_DATE.search(line, idx + len(label))
        if m:
            return norm_date(m)
    return ""


def with_year(mmdd, ref_iso):
    mm, dd = mmdd.split("/")
    if not ref_iso:
        return f"{mm}/{dd}"
    year, month = int(ref_iso[:4]), int(ref_iso[5:7])
    return f"{year - 1 if int(mm) > month else year}-{mm}-{dd}"


def kind_of(desc, amount):
    if amount < 0:
        return "payment" if PAYMENT_WORDS.search(desc) else "refund"
    if FEE_WORDS.search(desc):
        return "fee"
    return "purchase"


def header_columns(line):
    if not re.search(r"消\s*費\s*明\s*細", line) or not re.search(r"消\s*費\s*日", line):
        return None
    country = re.search(r"消\s*費\s*地", line)
    fxdate = re.search(r"外\s*幣\s*折\s*算\s*日", line)
    return {
        "country": country.start() if country else -1,
        "fxdate": fxdate.start() if fxdate else -1,
    }


def join_tokens(tokens):
    out = ""
    for tok in tokens:
        if out and out[-1].isascii() and out[-1].isalnum() and tok[0].isascii() and tok[0].isalnum():
            out += " "
        out += tok
    return out


def country_code(tokens):
    for tok in tokens:
        if re.fullmatch(r"[A-Z]{2}", tok):
            return tok
        code = COUNTRY_ALIASES.get(tok.upper()) or COUNTRY_ALIASES.get(tok)
        if code:
            return code
    return ""


def currency_pairs(tokens):
    pairs = []
    i = 0
    while i < len(tokens) - 1:
        if CURRENCY.match(tokens[i][1]) and NUM.match(tokens[i + 1][1]):
            pairs.append((i, tokens[i][1], dec(tokens[i + 1][1])))
            i += 2
        else:
            i += 1
    return pairs


def analyze_tokens(tokens, header):
    pairs = currency_pairs(tokens)
    if not pairs:
        return None
    if pairs[-1][1] != "TWD":
        return None
    prefix = tokens[: pairs[0][0]]
    while prefix and MMDD.match(prefix[-1][1]):
        prefix = prefix[:-1]
    desc_tokens, country_tokens = prefix, []
    if header and header["country"] >= 0:
        split = header["country"]
        fxpos = header["fxdate"]
        desc_tokens = [t for t in prefix if t[0] < split]
        country_tokens = [
            t for t in prefix if t[0] >= split and (fxpos < 0 or t[0] < fxpos)
        ]
    desc = join_tokens([t for _, t in desc_tokens])
    country = country_code([t for _, t in country_tokens])
    currency, foreign_amount = "", None
    for _, cur, amt in pairs[:-1]:
        if cur != "TWD":
            currency, foreign_amount = cur, amt
    return desc, pairs[-1][2], country, currency, foreign_amount


def parse_summary(text, st):
    for line in text.splitlines():
        flat = re.sub(r"\s+", "", line)
        for label, key in SUMMARY_LABELS:
            if key in st.summary:
                continue
            idx = flat.find(label)
            if idx < 0:
                continue
            rest = flat[idx + len(label):]
            m = re.match(r"[:：]?(?:TWD|\$)?(-?\d[\d,]*(?:\.\d+)?)", rest)
            if m:
                st.summary[key] = dec(m.group(1))


def parse_text(text):
    st = Statement()
    st.statement_date = label_date(text, "結帳日")
    if not st.statement_date:
        st.warnings.append("找不到帳單日期")
    st.due_date = label_date(text, "繳款截止日")
    parse_summary(text, st)

    dates = full_dates(text)
    ref = max(dates) if dates else ""
    if not ref:
        st.warnings.append("找不到可判斷交易年份的日期")

    header = None
    card = None
    for line in text.splitlines():
        if m := CARD.search(line):
            digits = re.sub(r"\D", "", m.group(1))
            if len(digits) >= 4:
                card = digits[-4:]
            continue
        cols = header_columns(line)
        if cols is not None:
            header = cols
            continue
        m = re.match(r"^\s*(\d{2}/\d{2})\s+(\d{2}/\d{2})\s+", line)
        if m:
            offset = m.end()
            tokens = [(w.start() + offset, w.group()) for w in re.finditer(r"\S+", line[offset:])]
            result = analyze_tokens(tokens, header)
            if result is None:
                desc = join_tokens([t for _, t in tokens])
                st.warnings.append(f"找不到金額：{desc}")
                continue
            desc, amount, country, currency, foreign_amount = result
            st.transactions.append(
                Transaction(
                    card,
                    kind_of(desc, amount),
                    with_year(m.group(1), ref),
                    with_year(m.group(2), ref),
                    desc,
                    amount,
                    country,
                    currency,
                    foreign_amount,
                )
            )
            continue
        m = re.match(r"^\s*(\d{2}/\d{2})\s+", line)
        if m and PAYMENT_WORDS.search(line):
            offset = m.end()
            tokens = [(w.start() + offset, w.group()) for w in re.finditer(r"\S+", line[offset:])]
            result = analyze_tokens(tokens, None)
            if result is None:
                desc = join_tokens([t for _, t in tokens])
                st.warnings.append(f"找不到金額：{desc}")
                continue
            desc, amount, _, _, _ = result
            if amount < 0 and PAYMENT_WORDS.search(desc):
                date = with_year(m.group(1), ref)
                st.transactions.append(
                    Transaction(card, "payment", date, date, desc, amount)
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
        st.warnings.append("沒有解析到任何交易")
    if "new_charges" not in s:
        st.warnings.append("找不到本期合計")
        return
    charges = sum(
        (t.amount_twd for t in st.transactions if t.kind != "payment"), Decimal("0")
    )
    if charges != s["new_charges"]:
        st.warnings.append(
            f"交易合計 {charges} ≠ 本期合計 {s['new_charges']}（可能漏讀或多讀）"
        )


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.esun_card 帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
