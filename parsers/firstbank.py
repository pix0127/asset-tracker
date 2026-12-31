import json
import re
import sys
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import MASKED_ACCT, dec

SOURCE = {"folder": "firstbank", "sender": "fcbsms.adm@mail.firstbank.com.tw", "match": None, "save": "bank", "bank": "firstbank", "label": "第一銀行", "institution": "firstbank"}

ROC_DATE = re.compile(r"^(\d{3})/(\d{2})/(\d{2})$")
ACCOUNT = re.compile(r"^\d[\d*\-]*\*[\d*\-]*\d$")
NUM = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
DEC_AMOUNT = re.compile(r"^-?[\d,]+\.\d{2}$")
CURRENCIES = {"NTD": "TWD", "TWD": "TWD", "USD": "USD", "JPY": "JPY", "EUR": "EUR", "CNY": "CNY"}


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
    bank: str = "firstbank"
    as_of: str = ""
    period_start: str = ""
    period_end: str = ""
    accounts: list = field(default_factory=list)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    skip: str = ""


def roc_iso(s):
    y, m, d = s.split("/")
    return f"{int(y) + 1911}-{m}-{d}"


def _currency(s):
    t = re.sub(r"\s+", "", s).upper()
    return CURRENCIES.get(t, t if re.fullmatch(r"[A-Z]{3}", t) else "")


def parse_text(text):
    st = Statement()
    lines = [ln.strip() for ln in text.splitlines()]
    if "綜合業務對帳單" not in text:
        st.skip = "不在目前範圍"
        return st

    for i, line in enumerate(lines):
        if "資料基準日期" in line:
            for j in range(i + 1, min(len(lines), i + 3)):
                if ROC_DATE.match(lines[j]):
                    st.as_of = st.period_end = roc_iso(lines[j])
                    break
            break
    for i, line in enumerate(lines):
        if "列印期間" in line:
            m = re.search(r"(\d{3}/\d{2}/\d{2})\s*[~～]\s*(\d{3}/\d{2}/\d{2})", line + " " + (lines[i + 1] if i + 1 < len(lines) else ""))
            if m:
                st.period_start, st.period_end = roc_iso(m[1]), roc_iso(m[2])
            break
    if not st.as_of:
        st.warnings.append("找不到資料基準日期")
        return st

    # 活期性存款餘額
    if "活期性存款餘額" in lines:
        start = lines.index("活期性存款餘額") + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("說明：")), len(lines))
        block = lines[start:end]
        skip_headers = {"存款種類", "帳戶號碼", "幣別", "餘額", "備註"}
        for i, line in enumerate(block):
            if not ACCOUNT.match(line):
                continue
            product = ""
            for j in range(i - 1, -1, -1):
                if block[j] and block[j] not in skip_headers:
                    product = block[j]
                    break
            currency = next((_currency(x) for x in block[i + 1:] if _currency(x)), "")
            amt = next((x for x in block[i + 1:] if NUM.match(x)), None)
            if not product or not currency or amt is None:
                st.warnings.append(f"活期存款列無法解析：{line}")
                continue
            v = dec(amt)
            if currency == "TWD":
                st.accounts.append(Account(product, line, currency, v, v, Decimal(1)))
            else:
                st.accounts.append(Account(product, line, currency, v, v))
                st.warnings.append(f"尚未解析 {currency} 匯率：{product} {line}")

    # 定期存款餘額
    if any(l.startswith("定期存款餘額") for l in lines):
        start = next(i for i, l in enumerate(lines) if l.startswith("定期存款餘額")) + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("說明：")), len(lines))
        block = lines[start:end]
        skip_headers = {"存款種類", "帳號", "幣別", "筆數", "餘額"}
        for i, line in enumerate(block):
            if not ACCOUNT.match(line):
                continue
            dtype = next((x for x in reversed(block[:i]) if x and x not in skip_headers and not ACCOUNT.match(x) and not _currency(x) and not re.match(r"^[\d\s]+$", x)), "")
            currency = next((_currency(x) for x in block[i + 1:] if _currency(x)), "")
            amt = next((x for x in block[i + 1:] if DEC_AMOUNT.match(x) and dec(x) != 0), None)
            if amt is None:
                continue
            if not dtype:
                dtype = "定期存款"
            v = dec(amt)
            product = dtype if "定期" in dtype else f"{dtype}定期存款"
            if currency == "TWD":
                st.accounts.append(Account(product, "定存:" + line, currency, v, v, Decimal(1)))
            else:
                st.accounts.append(Account(product, "定存:" + line, currency, v, v))
                st.warnings.append(f"尚未解析 {currency} 匯率：{product} {line}")

    # 電子銀行轉帳交易清單
    i = 0
    while i < len(lines):
        line = lines[i]
        if "電子銀行轉帳交易清單" not in line:
            i += 1
            continue
        account = ""
        m = re.search(r"帳號：\s*([0-9*\-]+)", line)
        if m:
            account = m.group(1)
        elif i + 1 < len(lines):
            m = re.search(r"帳號：\s*([0-9*\-]+)", lines[i + 1])
            if m:
                account = m.group(1)
        i += 1
        while i < len(lines):
            line = lines[i]
            if line.startswith("本交易清單明細") or line.startswith("本行聲明"):
                break
            if "電子銀行轉帳交易清單" in line or "綜合業務對帳單" in line:
                break
            if account and (m := re.search(r"帳號：\s*([0-9*\-]+)", line)) and not line.startswith("－帳號"):
                pass
            if not ROC_DATE.match(line):
                i += 1
                continue
            d = roc_iso(line)
            parts = [line]
            i += 1
            while i < len(lines) and not ROC_DATE.match(lines[i]) and not lines[i].startswith(("本交易清單明細", "本行聲明", "電子銀行轉帳交易清單")):
                if lines[i]:
                    parts.append(lines[i])
                i += 1
            if not account:
                st.warnings.append(f"轉帳明細缺少帳號：{d}")
                continue
            # date, time, summary[/serial], currency, amount[, dest]
            if len(parts) < 5:
                st.warnings.append(f"轉帳列格式不符：{' '.join(parts)[:80]}")
                continue
            time = parts[1]
            cur_i = next((k for k in range(2, len(parts)) if _currency(parts[k])), None)
            if cur_i is None or cur_i + 1 >= len(parts) or not NUM.match(parts[cur_i + 1]):
                st.warnings.append(f"轉帳列找不到幣別或金額：{' '.join(parts)[:80]}")
                continue
            currency = _currency(parts[cur_i])
            amount = dec(parts[cur_i + 1])
            dest = parts[cur_i + 2] if cur_i + 2 < len(parts) else ""
            pre = parts[2:cur_i]
            serial = ""
            if len(pre) >= 2 and re.fullmatch(r"[A-Z0-9]{6,}", pre[-1]):
                serial = pre.pop()
            summary = " ".join(pre)
            memo = " ".join(x for x in (serial, dest) if x and x != "－")
            if time and time not in memo:
                memo = f"{time} {memo}".strip()
            if currency != "TWD":
                st.warnings.append(f"尚未支援外幣交易匯率：{currency} {line}")
                continue
            st.transactions.append(
                Transaction(account, currency, d, summary, memo, amount, Decimal(0), Decimal(0))
            )
        continue

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text("\n".join(page.get_text() for page in doc))


def skip_reason(st):
    return st.skip or None


def prepare(conn, st):
    # iLEO 明細与月對帳單的轉帳明細可能重疊：同帳戶/同日期/同金額只留一筆
    for t in st.transactions:
        amt = t.deposit - t.withdrawal
        conn.execute(
            "DELETE FROM transactions WHERE bank=? AND account=? AND currency=? AND date=? AND amount=?",
            (st.bank, t.account, t.currency, t.date, float(amt)),
        )
    conn.commit()


def validate(st):
    if not st.accounts:
        st.warnings.append("沒有解析到任何存款帳戶，版面可能改版")
    accts = {a.account for a in st.accounts}
    for t in st.transactions:
        if t.account not in accts:
            st.warnings.append(f"交易明細的帳戶 {t.account} 不在帳戶餘額")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.firstbank 綜合業務對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
