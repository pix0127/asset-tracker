import json
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import AMOUNT, CURRENCY, MASKED_ACCT, dec, layout_text

SOURCE = {"folder": "esun", "sender": "estatement@esunbank.com", "match": None, "save": "bank", "bank": "esun", "label": "玉山", "institution": "esun"}

ROC_DATE = re.compile(r"^(\d{2,3})/(\d{2})/(\d{2})$")
TX_ROW = re.compile(r"^\s*(\d{2,3}/\d{2}/\d{2})(?=\s|$)")
ACCT_IN_TEXT = re.compile(r"\d+\*+\d+")
TOKEN = re.compile(r"\S+")
MISSING_HEADER_WARNING = "交易明細表頭缺少提款/存款欄，版面可能改版"


@dataclass
class Account:
    product: str
    account: str
    currency: str
    balance: Decimal


@dataclass
class Transaction:
    account: str
    date: str
    summary: str
    withdrawal: Decimal
    deposit: Decimal
    counterparty: str
    counterparty_bank: str
    counterparty_account: str
    balance: Decimal


@dataclass
class Statement:
    bank: str = "esun"
    period_start: str = ""
    period_end: str = ""
    as_of: str = ""
    total_assets_twd: Decimal | None = None
    accounts: list = field(default_factory=list)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def roc_to_iso(s):
    mt = ROC_DATE.match(s)
    if mt is None:
        raise ValueError(f"日期格式不符：{s}")
    y, m, d = mt.groups()
    return f"{int(y) + 1911}-{m}-{d}"


def slash_to_iso(s):
    return s.replace("/", "-")


def parse_transaction(line, date, date_pos, account, hdr, last_balance):
    tokens = [(m.start(), m.group()) for m in TOKEN.finditer(line)]
    amount_tokens = [(pos, tok) for pos, tok in tokens if AMOUNT.match(tok)]
    if not amount_tokens:
        raise ValueError(f"找不到餘額欄：{line.strip()}")
    balance = dec(amount_tokens[-1][1])
    wd = dep = Decimal("0")
    prev = last_balance.get(account)
    for pos, tok in amount_tokens[:-1]:
        amt = dec(tok)
        if prev is not None and balance - prev == amt:
            dep += amt
        elif prev is not None and balance - prev == -amt:
            wd += amt
        elif abs(pos - hdr["提款"]) <= abs(pos - hdr["存款"]):
            wd += amt
        else:
            dep += amt

    amount_positions = {pos for pos, _ in amount_tokens}
    rest = [(pos, tok) for pos, tok in tokens if pos != date_pos and pos not in amount_positions]
    summary_cut = (
        ((hdr["摘要"] + len("摘要")) + hdr["提款"]) / 2 if "摘要" in hdr else hdr["提款"]
    )
    acct_col = hdr.get("對方帳號")
    if "轉入帳戶/備註" in hdr and acct_col is not None:
        bank_cut = ((hdr["轉入帳戶/備註"] + len("轉入帳戶/備註")) + acct_col) / 2
    else:
        bank_cut = acct_col if acct_col is not None else float("inf")
    summary = "".join(tok for pos, tok in rest if pos < summary_cut)
    memo = " ".join(tok for pos, tok in rest if summary_cut <= pos < bank_cut)
    bank = next(
        (
            tok
            for pos, tok in rest
            if pos >= bank_cut and (acct_col is None or pos < acct_col) and re.fullmatch(r"\d{3}", tok)
        ),
        "",
    )
    if acct_col is None:
        cp_acct = ""
    else:
        cp_acct = next(
            (
                tok
                for pos, tok in rest
                if pos >= acct_col and ("餘額" not in hdr or pos < hdr["餘額"])
            ),
            "",
        )
    last_balance[account] = balance
    return Transaction(
        account, roc_to_iso(date), summary, wd, dep, memo, bank, cp_acct, balance
    )


def _total_assets(text):
    if m := re.search(r"總資產現值\s*TWD\s*([\d,]+(?:\.\d+)?)", text):
        return dec(m.group(1))
    lines = text.splitlines()
    token_re = re.compile(r"^[\d,]+(?:\.\d+)?$")
    for i, line in enumerate(lines):
        label_pos = line.find("總資產現值")
        if label_pos < 0:
            continue
        label_end = label_pos + len("總資產現值")
        best = None
        for j in range(i, min(i + 6, len(lines))):
            for m in TOKEN.finditer(lines[j]):
                tok = m.group()
                if not token_re.match(tok):
                    continue
                if "," not in tok and sum(ch.isdigit() for ch in tok) < 3:
                    continue
                if j == i and m.start() < label_end:
                    continue
                dist = abs(m.start() - label_pos)
                if best is None or dist < best[0]:
                    best = (dist, tok)
        if best is not None:
            return dec(best[1])
    return None


def parse_text(text):
    st = Statement()
    if m := re.search(
        r"對帳單期間\s*[:：]\s*(\d{4}/\d{2}/\d{2})\s*[－\-~～]\s*(\d{4}/\d{2}/\d{2})", text
    ):
        st.period_start, st.period_end = slash_to_iso(m.group(1)), slash_to_iso(m.group(2))
    if m := re.search(r"資料參考日\s*[:：]\s*(\d{4}/\d{2}/\d{2})", text):
        st.as_of = slash_to_iso(m.group(1))
    st.total_assets_twd = _total_assets(text)

    cur_account, hdr, in_table = None, None, False
    last_balance = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("銀行帳號"):
            if m := ACCT_IN_TEXT.search(line):
                cur_account = m.group(0)
            hdr, in_table = None, False
            continue
        if "交易日期" in line:
            hdr = {}
            for name in ("提款", "存款", "餘額", "摘要", "轉入帳戶/備註", "對方帳號"):
                m = re.search(re.escape(name), line)
                if m:
                    hdr[name] = m.start()
            in_table = bool(
                cur_account and "提款" in hdr and "存款" in hdr
            )
            if cur_account and not in_table:
                st.warnings.append(MISSING_HEADER_WARNING)
            continue
        if in_table and (m := TX_ROW.match(line)):
            st.transactions.append(
                parse_transaction(line, m.group(1), m.start(1), cur_account, hdr, last_balance)
            )
            continue
        acct = next(
            (m for m in TOKEN.finditer(line) if MASKED_ACCT.match(m.group())), None
        )
        cur = next(
            (m for m in TOKEN.finditer(line) if CURRENCY.match(m.group())), None
        )
        amt = next(
            (m for m in TOKEN.finditer(line) if AMOUNT.match(m.group())), None
        )
        if acct and cur and amt and not in_table:
            product = "".join(line[: acct.start()].split())
            st.accounts.append(Account(product, acct.group(), cur.group(), dec(amt.group())))

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text(layout_text(doc))


def validate(st):
    by_acct = defaultdict(list)
    for t in st.transactions:
        by_acct[t.account].append(t)
    known = {a.account: a for a in st.accounts}

    for acct, txs in by_acct.items():
        if acct not in known:
            st.warnings.append(f"交易明細的帳號 {acct} 不在存款總表")
            continue
        for prev, cur in zip(txs, txs[1:]):
            if prev.balance - cur.withdrawal + cur.deposit != cur.balance:
                st.warnings.append(f"{acct} {cur.date} 餘額對不上（可能漏讀或欄位判斷錯）")
        if txs[-1].balance != known[acct].balance:
            st.warnings.append(
                f"{acct} 最後一筆餘額 {txs[-1].balance} ≠ 帳戶餘額 {known[acct].balance}"
            )

    if st.total_assets_twd is None:
        st.warnings.append("找不到「總資產現值」，無法交叉檢查")
    elif all(a.currency == "TWD" or a.balance == 0 for a in st.accounts):
        total = sum((a.balance for a in st.accounts if a.currency == "TWD"), Decimal("0"))
        if total != st.total_assets_twd:
            st.warnings.append(
                f"存款合計 {total} ≠ 總資產現值 {st.total_assets_twd}，可能有基金/保險等資產未解析"
            )
    else:
        st.warnings.append("有外幣餘額，未做總資產交叉檢查（需匯率）")

    if not st.accounts:
        st.warnings.append("沒有解析到任何存款帳戶，版面可能改版")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.esun 對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
