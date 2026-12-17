import json
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import AMOUNT, CURRENCY, MASKED_ACCT, dec, layout_text

SOURCE = {"folder": "fubon", "sender": "service@bhu.taipeifubon.com.tw", "match": None, "save": "bank", "bank": "fubon", "label": "台北富邦", "institution": "fubon", "settlement_memos": ["證券交割"]}

DATE = re.compile(r"^\d{4}/\d{2}/\d{2}$")
TABLE_COLS = ("日期", "摘要", "支出", "收入", "餘額")
TOKEN = re.compile(r"\S+")
LOAN_TOTAL = re.compile(r"貸款餘額總計\s*([\d,]+\.\d{2})")


@dataclass
class Account:
    product: str
    branch: str
    account: str
    currency: str
    balance: Decimal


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
    bank: str = "fubon"
    period_start: str = ""
    period_end: str = ""
    total_assets_twd: Decimal | None = None
    rates: dict = field(default_factory=dict)
    accounts: list = field(default_factory=list)
    opening_balances: list = field(default_factory=list)
    transactions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def iso(s):
    return s.replace("/", "-")


def parse_row(tokens, hdr, state, st, last_balance):
    d = next(((pos, tok) for pos, tok in tokens if DATE.match(tok)), None)
    if d is None:
        return
    acct = next(((pos, tok) for pos, tok in tokens if MASKED_ACCT.match(tok)), None)
    if acct is not None:
        state["account"] = acct[1]
    cur = next(((pos, tok) for pos, tok in tokens if CURRENCY.match(tok) and pos < d[0]), None)
    if cur is not None:
        state["currency"] = cur[1]

    amounts = [(pos, tok) for pos, tok in tokens if AMOUNT.match(tok)]
    if not amounts:
        raise ValueError(f"找不到餘額欄：{' '.join(tok for _, tok in tokens)}")
    balance = dec(amounts[-1][1])
    wd = dep = Decimal("0")
    key = (state["account"], state["currency"])
    prev = last_balance.get(key)
    for pos, tok in amounts[:-1]:
        amt = dec(tok)
        if prev is not None and balance - prev == amt:
            dep += amt
        elif prev is not None and balance - prev == -amt:
            wd += amt
        elif abs(pos - hdr["支出"]) <= abs(pos - hdr["收入"]):
            wd += amt
        else:
            dep += amt

    text_tokens = [
        (pos, tok)
        for pos, tok in tokens
        if not AMOUNT.match(tok)
        and pos != d[0]
        and not MASKED_ACCT.match(tok)
        and not (CURRENCY.match(tok) and pos < d[0])
    ]
    summary = "".join(tok for pos, tok in text_tokens if pos < hdr["支出"])
    memo = " ".join(tok for pos, tok in text_tokens if pos >= hdr["支出"])
    date = iso(d[1])

    if "承轉結餘" in summary:
        st.opening_balances.append(
            {"account": state["account"], "currency": state["currency"], "date": date, "balance": balance}
        )
        last_balance[key] = balance
        return
    st.transactions.append(
        Transaction(state["account"], state["currency"], date, summary, memo, wd, dep, balance)
    )
    last_balance[key] = balance


def parse_summary_row(tokens, st):
    acct = next(((pos, tok) for pos, tok in tokens if MASKED_ACCT.match(tok)), None)
    cur = next(((pos, tok) for pos, tok in tokens if CURRENCY.match(tok)), None)
    amt = next(((pos, tok) for pos, tok in tokens if AMOUNT.match(tok) and cur and pos > cur[0]), None)
    if not (acct and cur and amt):
        return
    before = [tok for pos, tok in tokens if pos < acct[0]]
    st.accounts.append(
        Account(before[0] if before else "", before[1] if len(before) > 1 else "", acct[1], cur[1], dec(amt[1]))
    )


def parse_text(text):
    st = Statement()
    if m := re.search(r"對帳單期間\s*[:：]\s*(\d{4}/\d{2}/\d{2})\s*[~～\-]\s*(\d{4}/\d{2}/\d{2})", text):
        st.period_start, st.period_end = iso(m.group(1)), iso(m.group(2))
    if m := re.search(r"資產總計\s*([\d,]+\.\d{2})", text):
        st.total_assets_twd = dec(m.group(1))
    if "外幣幣別參考匯率" in text:
        seg = text.split("外幣幣別參考匯率", 1)[1]
        for m in re.finditer(r"([A-Z]{3})\s+[一-鿿]+\s+(\d+(?:\.\d+)?)", seg):
            st.rates[m.group(1)] = Decimal(m.group(2))

    lines = text.splitlines()
    in_tx, hdr = False, None
    state = {"account": None, "currency": "TWD"}
    last_balance = {}
    loan_balances = []
    for idx, line in enumerate(lines):
        flat = re.sub(r"\s+", "", line)
        if flat.startswith("當月交易明細"):
            in_tx, hdr = True, None
            continue
        if "訊息公告" in flat:
            in_tx, hdr = False, None
            continue
        tokens = [(m.start(), m.group()) for m in TOKEN.finditer(line)]
        if in_tx:
            names = {tok: pos for pos, tok in tokens}
            if all(c in names for c in TABLE_COLS):
                hdr = names
                state.update(account=None, currency="TWD")
            elif hdr:
                parse_row(tokens, hdr, state, st, last_balance)
            continue
        if (
            tokens
            and tokens[0][1].endswith("貸款")
            and (acct := next((tok for _, tok in tokens if MASKED_ACCT.match(tok)), None))
            and not any(CURRENCY.match(tok) for _, tok in tokens)
        ):
            nxt = lines[idx + 1] if idx + 1 < len(lines) else ""
            amt = None
            if not LOAN_TOTAL.search(nxt) and not any(MASKED_ACCT.match(m.group()) for m in TOKEN.finditer(nxt)):
                amt = next((m.group() for m in TOKEN.finditer(nxt) if AMOUNT.match(m.group())), None)
            if amt is None:
                st.warnings.append(f"貸款 {acct} 找不到貸款餘額")
            else:
                loan_balances.append(dec(amt))
                same = next((a for a in st.accounts if a.account == acct and a.product.endswith("貸款")), None)
                if same:
                    same.balance -= dec(amt)
                else:
                    st.accounts.append(Account(tokens[0][1], "", acct, "TWD", -dec(amt)))
            continue
        parse_summary_row(tokens, st)

    if loan_balances:
        if m := LOAN_TOTAL.search(text):
            loan_total = dec(m.group(1))
            loan_sum = sum((abs(b) for b in loan_balances), Decimal("0"))
            if loan_sum != loan_total:
                st.warnings.append(f"貸款餘額合計 {loan_sum} ≠ 貸款餘額總計 {loan_total}")
        else:
            st.warnings.append("有貸款列但找不到「貸款餘額總計」")

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text(layout_text(doc))


def validate(st):
    known = {(a.account, a.currency): a for a in st.accounts}
    opening = {(o["account"], o["currency"]): o["balance"] for o in st.opening_balances}
    by_acct = defaultdict(list)
    for t in st.transactions:
        by_acct[(t.account, t.currency)].append(t)

    for key, txs in by_acct.items():
        if key not in known:
            st.warnings.append(f"交易明細的帳戶 {key} 不在資產持有明細")
            continue
        prev = opening.get(key)
        for t in txs:
            if prev is not None and prev - t.withdrawal + t.deposit != t.balance:
                st.warnings.append(f"{key[0]} {key[1]} {t.date} 餘額對不上（可能漏讀或欄位判斷錯）")
            prev = t.balance
        if txs[-1].balance != known[key].balance:
            st.warnings.append(f"{key} 最後一筆餘額 {txs[-1].balance} ≠ 帳戶餘額 {known[key].balance}")
    for key in opening:
        if key not in by_acct and opening[key] != known.get(key, Account("", "", "", "", opening[key])).balance:
            st.warnings.append(f"{key} 沒有交易但承轉結餘 ≠ 帳戶餘額")

    if not st.accounts:
        st.warnings.append("沒有解析到任何存款帳戶，版面可能改版")
    if st.total_assets_twd is None:
        st.warnings.append("找不到「資產總計」，無法交叉檢查")
        return
    total, foreign = Decimal("0"), 0
    for a in st.accounts:
        if a.product.endswith("貸款"):
            continue
        if a.currency == "TWD":
            total += a.balance
        elif a.currency in st.rates:
            total += a.balance * st.rates[a.currency]
            foreign += 1
        elif a.balance != 0:
            st.warnings.append(f"找不到 {a.currency} 的參考匯率，無法交叉檢查")
            return
    if abs(total - st.total_assets_twd) > 1 + foreign:
        st.warnings.append(
            f"存款折合 {total:.2f} ≠ 資產總計 {st.total_assets_twd}，可能有基金/證券等資產未解析"
        )


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.fubon 對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
