import json
import re
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import dec, layout_text
from .firstbank import Account, Statement, Transaction, _default, prepare

SOURCE = {"folder": "firstbank_ileo", "sender": "fcbibank@firstbank.com.tw", "match": None, "save": "bank", "bank": "firstbank", "label": "第一銀行", "institution": "firstbank"}

ROW = re.compile(r"^\s*(\d{4}/\d{2}/\d{2})\s+(-?[\d,]+)\s+([\d,]+)\s+(\S+)\s*(.*?)\s*$")


def mask_account(number):
    number = number.strip()
    if len(number) >= 7:
        return f"{number[:3]}-**-**{number[-4:]}"
    return number


def parse_text(text):
    st = Statement(bank="firstbank")
    if "iLEO數位存摺" not in text:
        st.skip = "不在目前範圍"
        return st
    m = re.search(r"交易明細期間：\s*(\d{4})/(\d{2})/(\d{2})\s*[~～]\s*(\d{4})/(\d{2})/(\d{2})", text)
    if not m:
        st.skip = "不在目前範圍"
        return st
    st.period_start = f"{m[1]}-{m[2]}-{m[3]}"
    st.period_end = st.as_of = f"{m[4]}-{m[5]}-{m[6]}"
    acc = re.search(r"帳號：\s*(\d+)", text)
    if not acc:
        st.warnings.append("找不到 iLEO 帳號")
        return st
    account = mask_account(acc.group(1))

    last_balance = None
    for line in text.splitlines():
        rm = ROW.match(line)
        if not rm:
            continue
        date = rm.group(1).replace("/", "-")
        amount = dec(rm.group(2))
        balance = dec(rm.group(3))
        kind = rm.group(4)
        rest = rm.group(5).strip()
        tokens = rest.split()
        remark = ""
        summary = kind
        if tokens:
            summary = tokens[-1]
            remark = " ".join(tokens[:-1])
        memo = " ".join(x for x in (kind if summary != kind else "", remark) if x)
        if last_balance is not None and last_balance + amount != balance:
            st.warnings.append(f"{date} 餘額對不上：{last_balance} + {amount} ≠ {balance}")
        last_balance = balance
        st.transactions.append(
            Transaction(
                account,
                "TWD",
                date,
                summary,
                memo,
                -amount if amount < 0 else Decimal(0),
                amount if amount > 0 else Decimal(0),
                balance,
            )
        )
    if not st.transactions:
        st.warnings.append("沒有解析到 iLEO 交易明細")
        return st
    st.accounts.append(
        Account("數位綜合管理帳戶", account, "TWD", last_balance, last_balance, Decimal(1))
    )
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text(layout_text(doc))


def skip_reason(st):
    return st.skip or None


def validate(st):
    if not st.accounts:
        st.warnings.append("沒有解析到 iLEO 帳戶")


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.firstbank_ileo iLEO.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
