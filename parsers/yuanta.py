import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import MASKED_ACCT, dec

SOURCE = {"folder": "yuanta", "sender": "billhunter@bill01u.yuantabank.tw", "match": None, "save": "bank", "bank": "yuanta", "label": "元大銀行", "institution": "yuanta"}

DATE = re.compile(r"^(\d{3})/(\d{2})/(\d{2})$")
NUMBER = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
TOTAL_NAMES = {
    "存款、原始投資及保險商品總額": "assets",
    "存款及原始投資總額": "assets",
    "臺幣存款總額": "twd_deposits",
    "外幣存款總額": "fx_deposits",
    "原始投資總額": "investment",
    "保險商品總額": "insurance",
    "車貸總額": "car_loan",
}


@dataclass
class Account:
    product: str
    account: str
    currency: str
    balance: Decimal
    balance_twd: Decimal
    rate: Decimal | None = None


@dataclass
class Transaction:
    account: str
    currency: str
    date: str
    summary: str
    memo: str
    withdrawal: Decimal
    deposit: Decimal
    balance: Decimal


@dataclass
class Statement:
    bank: str = "yuanta"
    as_of: str = ""
    period_start: str = ""
    period_end: str = ""
    total_assets_twd: Decimal | None = None
    accounts: list = field(default_factory=list)
    transactions: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


def roc_date(s):
    y, m, d = s.split("/")
    return f"{int(y) + 1911}-{m}-{d}"


def _next_nonempty(lines, i):
    for j in range(i + 1, len(lines)):
        if lines[j]:
            return j
    return None


def parse_text(text):
    st = Statement()
    lines = [ln.strip() for ln in text.splitlines()]
    if m := re.search(r"以下是您\s*(\d{2,3})年\s*(\d{1,2})月", text):
        st.period_start = f"{int(m[1]) + 1911}-{int(m[2]):02d}-01"
    if m := re.search(r"基準日：\s*(\d{2,3})年\s*(\d{1,2})月\s*(\d{1,2})日", text):
        st.as_of = st.period_end = f"{int(m[1]) + 1911}-{int(m[2]):02d}-{int(m[3]):02d}"
    if not st.as_of:
        st.warnings.append("找不到基準日，可能不是元大綜合對帳單")
        return st

    candidates = []
    for idx, line in enumerate(lines):
        if MASKED_ACCT.match(line):
            candidates.append(idx)
    for idx in candidates:
        if idx == 0:
            continue
        product = lines[idx - 1] if lines[idx - 1] else ""
        cur_idx = _next_nonempty(lines, idx)
        amt_idx = _next_nonempty(lines, cur_idx) if cur_idx is not None else None
        if cur_idx is None or amt_idx is None:
            continue
        currency = lines[cur_idx].replace(" ", "")
        amt = lines[amt_idx]
        if not NUMBER.match(amt):
            continue
        if currency == "新臺幣":
            v = dec(amt)
            st.accounts.append(Account(product, lines[idx], "TWD", v, v, Decimal(1)))
        else:
            st.warnings.append(f"尚未支援外幣帳戶欄位：{product} {lines[idx]}")

    # 帳戶總覽的合計
    for i, line in enumerate(lines):
        key = TOTAL_NAMES.get(line)
        if not key:
            continue
        j = i + 1
        while j < len(lines) and (not lines[j] or lines[j] in ("新臺幣", "臺幣")):
            j += 1
        if j < len(lines) and NUMBER.match(lines[j]):
            st.totals[key] = dec(lines[j])
    st.total_assets_twd = st.totals.get("assets")

    # 貸款明細 -> 負債帳戶
    if "貸款明細" in lines:
        start = lines.index("貸款明細") + 1
        try:
            end = lines.index("註：", start)
        except ValueError:
            end = len(lines)
        loan_lines = [l for l in lines[start:end] if l]
        headers = {"產品名稱", "帳號", "貸款起日", "到期日", "每月繳款日", "貸款餘額"}
        loan_lines = [l for l in loan_lines if l not in headers]
        for i, line in enumerate(loan_lines):
            if not MASKED_ACCT.match(line) or i == 0 or i + 4 >= len(loan_lines):
                continue
            product = loan_lines[i - 1]
            balance = loan_lines[i + 4]
            if not NUMBER.match(balance):
                st.warnings.append(f"貸款餘額無法解析：{line} {balance}")
                continue
            v = dec(balance)
            st.accounts.append(Account(product, line, "TWD", -v, -v, Decimal(1)))

    # 語音暨網路銀行交易明細
    if "語音暨網路銀行交易明細" in lines:
        start = lines.index("語音暨網路銀行交易明細") + 1
        end = len(lines)
        for stop in ("註：", "貸款明細"):
            try:
                pos = lines.index(stop, start)
                end = min(end, pos)
            except ValueError:
                pass
        block = lines[start:end]
        account = ""
        currency = "TWD"
        i = 0
        while i < len(block):
            line = block[i]
            if line.startswith("臺幣帳戶"):
                currency = "TWD"
            elif line.startswith("外幣帳戶"):
                currency = "USD"
            if line.startswith("帳號："):
                account = line.split("：", 1)[1].strip()
            m = DATE.match(line)
            if m:
                d = roc_date(line)
                parts = [line]
                i += 1
                while i < len(block) and not DATE.match(block[i]) and not block[i].startswith("註："):
                    parts.append(block[i])
                    i += 1
                if not account:
                    st.warnings.append(f"交易列缺少帳號：{d}")
                    continue
                if len(parts) < 4 or not NUMBER.match(parts[1]) or not NUMBER.match(parts[2]):
                    st.warnings.append(f"交易列格式不符：{' '.join(parts)[:80]}")
                    continue
                fee, amount = dec(parts[1]), dec(parts[2])
                text_parts = [x for x in parts[3:] if x]
                summary = text_parts[0] if text_parts else ""
                memo = " ".join(text_parts[1:])
                if fee:
                    memo = (memo + f"（手續費 {fee}）").strip()
                cur = "TWD" if currency == "TWD" else currency
                st.transactions.append(
                    Transaction(account, cur, d, summary, memo, amount, Decimal(0), Decimal(0))
                )
                continue
            i += 1

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text("\n".join(page.get_text() for page in doc))


def validate(st):
    if not st.accounts:
        st.warnings.append("沒有解析到任何帳戶，版面可能改版")
    total = st.totals.get("assets")
    if total is None:
        st.warnings.append("找不到存款及原始投資總額，無法交叉檢查")
    else:
        deposits = sum((a.balance_twd for a in st.accounts if a.balance >= 0), Decimal(0))
        if deposits != total:
            st.warnings.append(f"帳戶合計 {deposits} ≠ 存款及原始投資總額 {total}，可能有其他資產未解析")
    if "car_loan" in st.totals:
        loans = sum((-a.balance for a in st.accounts if a.balance < 0), Decimal(0))
        if loans != st.totals["car_loan"]:
            st.warnings.append(f"貸款明細合計 {loans} ≠ 車貸總額 {st.totals['car_loan']}")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.yuanta 綜合對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
