import json
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

import pymupdf

from .common import CURRENCY, MASKED_ACCT, dec, layout_text

SOURCE = {"folder": "taishin", "sender": "webmaster@bhurecv.taishinbank.com.tw", "match": "對帳單", "save": "bank", "bank": "taishin", "label": "台新", "institution": "taishin"}

MONEY = re.compile(r"^\$-?[\d,]+(?:\.\d+)?$")
DATE = re.compile(r"^\d{4}/\d{2}/\d{2}$")
RATE = re.compile(r"^\d+\.\d+$")
TOKEN = re.compile(r"\S+")
SUMMARY_HEADER_HINTS = ("帳號類別", "幣別", "匯率")


def money(s):
    return dec(s.lstrip("$"))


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
    bank: str = "taishin"
    period_start: str = ""
    period_end: str = ""
    total_assets_twd: Decimal | None = None
    accounts: list = field(default_factory=list)
    transactions: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


def iso(s):
    return s.replace("/", "-")


def _find_near(lines, idx, cols, targets, pred):
    if not targets:
        return None
    best = None
    for j in range(max(0, idx - 1), min(len(lines), idx + 2)):
        for m in TOKEN.finditer(lines[j]):
            if not pred(m.group()):
                continue
            pos = m.start()
            owner = min(cols, key=lambda c: abs(c[1] - pos))
            if owner[1] not in targets:
                continue
            cand = (min(abs(pos - t) for t in targets), j, pos, m.group())
            if best is None or cand < best:
                best = cand
    return best


def summary_row(tokens, fx, st, lines, idx, cols):
    acct = next(((pos, tok) for pos, tok in tokens if MASKED_ACCT.match(tok)), None)
    amts = [(pos, tok) for pos, tok in tokens if MONEY.match(tok)]
    if not acct or not amts:
        return
    product = "".join(tok for pos, tok in tokens if pos < acct[0])
    if not fx:
        st.accounts.append(Account(product, acct[1], "TWD", money(amts[0][1]), money(amts[0][1])))
        return
    if len(amts) < 2:
        return
    cur_cols = [pos for name, pos in cols if "幣別" in name]
    rate_cols = [pos for name, pos in cols if "匯率" in name] or cur_cols
    cur = _find_near(lines, idx, cols, cur_cols, CURRENCY.match)
    rate = _find_near(lines, idx, cols, rate_cols, RATE.match)
    st.accounts.append(
        Account(
            product, acct[1], cur[3] if cur else "?", money(amts[0][1]), money(amts[1][1]),
            Decimal(rate[3]) if rate else None,
        )
    )


def tx_row(tokens, hdr, fx, st, last_balance):
    d = next(((pos, tok) for pos, tok in tokens if DATE.match(tok)), None)
    if d is None:
        return
    acct = next(((pos, tok) for pos, tok in tokens if MASKED_ACCT.match(tok)), None)
    if acct is None:
        return
    currency = "TWD"
    if fx:
        c = next(((pos, tok) for pos, tok in tokens if pos >= hdr["幣別"] and CURRENCY.match(tok)), None)
        currency = c[1] if c else "?"
    money_tokens = [(pos, tok) for pos, tok in tokens if MONEY.match(tok)]
    if not money_tokens:
        raise ValueError(f"找不到餘額欄：{' '.join(tok for _, tok in tokens)}")
    balance = money(money_tokens[-1][1])
    nonbal = [(pos, tok) for pos, tok in money_tokens[:-1] if money(tok) != 0]
    wd = dep = Decimal("0")
    prev = last_balance.get((acct[1], currency))
    for pos, tok in nonbal:
        amt = money(tok)
        if prev is not None and balance - prev == amt:
            dep += amt
        elif prev is not None and balance - prev == -amt:
            wd += amt
        elif abs(pos - hdr["支出金額"]) <= abs(pos - hdr["存入金額"]):
            wd += amt
        else:
            dep += amt

    summary_cut = hdr["幣別"] if fx else hdr["支票號碼"]
    memo_cut = hdr["帳戶餘額"] + len("帳戶餘額")
    text_tokens = [
        (pos, tok) for pos, tok in tokens
        if not MONEY.match(tok) and pos not in (d[0], acct[0])
        and not (fx and CURRENCY.match(tok) and pos >= hdr["幣別"])
    ]
    summary = " ".join(tok for pos, tok in text_tokens if pos < summary_cut)
    memo = " ".join(tok for pos, tok in text_tokens if pos > memo_cut)
    st.transactions.append(Transaction(acct[1], currency, iso(d[1]), summary, memo, wd, dep, balance))
    last_balance[(acct[1], currency)] = balance


def parse_text(text):
    st = Statement()
    if m := re.search(r"資料期間\s*[:：]\s*(\d{4}/\d{2}/\d{2})\s*[~～]\s*(\d{4}/\d{2}/\d{2})", text):
        st.period_start, st.period_end = iso(m.group(1)), iso(m.group(2))
    if m := re.search(r"Richart總資產\s*\$([\d,]+)", text):
        st.total_assets_twd = dec(m.group(1))

    mode, hdr, cols = None, None, []
    last_balance = {}
    lines = text.splitlines()
    headings = {
        "新臺幣帳戶概要區": "nt_sum",
        "外幣帳戶概要區": "fx_sum",
        "新臺幣帳戶的往來明細": "nt_tx",
        "外幣帳戶的往來明細": "fx_tx",
    }
    for idx, line in enumerate(lines):
        flat = re.sub(r"\s+", "", line)
        if key := next((k for k in headings if flat.startswith(k)), None):
            mode, hdr, cols = headings[key], None, []
            continue
        if flat.startswith("合計") and mode:
            if m := re.search(r"\$([\d,]+)", flat):
                st.totals[mode.split("_")[0]] = dec(m.group(1))
            continue
        tokens = [(m.start(), m.group()) for m in TOKEN.finditer(line)]
        if mode in ("nt_tx", "fx_tx"):
            if all(k in flat for k in ("帳號", "日期", "摘要")):
                hdr = {tok: pos for pos, tok in tokens}
                continue
            if hdr:
                tx_row(tokens, hdr, mode == "fx_tx", st, last_balance)
        elif mode in ("nt_sum", "fx_sum"):
            if any(h in flat for h in SUMMARY_HEADER_HINTS):
                cols.extend((tok, pos) for pos, tok in tokens)
            summary_row(tokens, mode == "fx_sum", st, lines, idx, cols)

    validate(st)
    return st


def parse(path):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("PDF 仍有加密，請先解密")
    return parse_text(layout_text(doc))


def validate(st):
    known = {(a.account, a.currency): a for a in st.accounts}
    by_acct = defaultdict(list)
    for t in st.transactions:
        by_acct[(t.account, t.currency)].append(t)
    for key, txs in by_acct.items():
        if key not in known:
            st.warnings.append(f"交易明細的帳戶 {key} 不在帳戶概要")
            continue
        for prev, cur in zip(txs, txs[1:]):
            if prev.balance - cur.withdrawal + cur.deposit != cur.balance:
                st.warnings.append(f"{key[0]} {key[1]} {cur.date} 餘額對不上（可能漏讀或欄位判斷錯）")
        if txs[-1].balance != known[key].balance:
            st.warnings.append(f"{key} 最後一筆餘額 {txs[-1].balance} ≠ 帳戶餘額 {known[key].balance}")

    for a in st.accounts:
        if a.rate is not None and abs(a.balance * a.rate - a.balance_twd) > 1:
            st.warnings.append(f"{a.account} {a.currency} 餘額×匯率 {a.balance * a.rate:.2f} ≠ 折合台幣 {a.balance_twd}")
    for kind, cur_filter in (("nt", lambda a: a.currency == "TWD"), ("fx", lambda a: a.currency != "TWD")):
        total = sum((a.balance_twd for a in st.accounts if cur_filter(a)), Decimal("0"))
        if kind in st.totals and total != st.totals[kind]:
            st.warnings.append(f"{kind} 帳戶合計 {total} ≠ 對帳單合計 {st.totals[kind]}")
    if not st.accounts:
        st.warnings.append("沒有解析到任何帳戶，版面可能改版")
    elif st.total_assets_twd is None:
        st.warnings.append("找不到「Richart總資產」，無法交叉檢查")
    else:
        total = sum((a.balance_twd for a in st.accounts), Decimal("0"))
        if total != st.total_assets_twd:
            st.warnings.append(f"帳戶合計 {total} ≠ Richart總資產 {st.total_assets_twd}，可能有基金/信託等資產未解析")


def _default(o):
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(o)


def main():
    if len(sys.argv) != 2:
        sys.exit("用法: python -m parsers.taishin_bank 對帳單.pdf")
    st = parse(Path(sys.argv[1]))
    print(json.dumps(asdict(st), ensure_ascii=False, indent=2, default=_default))
    if st.warnings:
        print("\n警告：", *st.warnings, sep="\n- ", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
