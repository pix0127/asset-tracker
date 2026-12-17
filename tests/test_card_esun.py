from decimal import Decimal

import parsers
from parsers.esun_card import parse_text

HEADER = "消費日    入帳日    消費明細            消費地            外幣折算日  幣別  金額    繳款幣別  金額    行動支付"

COMPLETE = f"""卡號：xxxx-xxxx-xxxx-9999（正卡）
{HEADER}
02/27  03/02  Some Shop       USA Mountain   02/27  USD  1.00  TWD  33
03/13  03/13  某分期商店 分06期之第06期      TWD  12,000  TWD  2,000
02/28  03/02  國外交易服務費          TWD  2
03/05  感謝您辦理自動轉帳繳款  TWD  -3,000

結帳日 115/03/30
繳款截止日 115/04/15
上期應繳金額 TWD 1,000
本期合計 TWD 2,035
本期應繳總金額 TWD 3,035
最低應繳金額 TWD 300
"""


def test_complete_statement_no_warnings():
    st = parse_text(COMPLETE)
    assert st.warnings == []
    assert st.statement_date == "2026-03-30"
    assert st.due_date == "2026-04-15"
    assert st.summary == {
        "prev_due": Decimal("1000"),
        "new_charges": Decimal("2035"),
        "total_due": Decimal("3035"),
        "min_due": Decimal("300"),
    }
    assert len(st.transactions) == 4
    assert all(t.card == "9999" for t in st.transactions)
    installment = st.transactions[1]
    assert installment.amount_twd == Decimal("2000")
    assert installment.currency == ""
    assert installment.foreign_amount is None
    fee = st.transactions[2]
    assert fee.kind == "fee"
    assert fee.amount_twd == Decimal("2")
    payment = st.transactions[3]
    assert payment.kind == "payment"
    assert payment.amount_twd == Decimal("-3000")
    assert payment.date == "2026-03-05"
    assert payment.post_date == "2026-03-05"


def test_foreign_transaction_fields():
    st = parse_text(COMPLETE)
    tx = st.transactions[0]
    assert tx.kind == "purchase"
    assert tx.description == "Some Shop"
    assert tx.country == "US"
    assert tx.currency == "USD"
    assert tx.foreign_amount == Decimal("1.00")
    assert tx.amount_twd == Decimal("33")
    assert tx.date == "2026-02-27"
    assert tx.post_date == "2026-03-02"


def test_totals_mismatch_warns():
    text = COMPLETE.replace("本期合計 TWD 2,035", "本期合計 TWD 9,999")
    st = parse_text(text)
    assert any("本期合計" in w for w in st.warnings)


def test_missing_total_due_warns():
    text = COMPLETE.replace("本期應繳總金額 TWD 3,035\n", "")
    st = parse_text(text)
    assert any("本期應繳總金額" in w for w in st.warnings)


def test_refund_kind():
    text = f"""{HEADER}
03/04  03/05  商店退款    TWD  -500

結帳日 115/03/30
繳款截止日 115/04/15
本期合計 TWD -500
本期應繳總金額 TWD -500
"""
    st = parse_text(text)
    assert st.warnings == []
    assert st.transactions[0].kind == "refund"
    assert st.transactions[0].amount_twd == Decimal("-500")


def test_cross_year_date():
    text = f"""{HEADER}
12/20  12/22  Old Shop    TWD  100
01/05  01/06  New Shop    TWD  200

結帳日 115/01/31
繳款截止日 115/02/15
本期合計 TWD 300
本期應繳總金額 TWD 300
"""
    st = parse_text(text)
    assert st.warnings == []
    old, new = st.transactions
    assert old.date == "2025-12-20"
    assert old.post_date == "2025-12-22"
    assert new.date == "2026-01-05"
    assert new.post_date == "2026-01-06"


def test_roc_and_western_years():
    roc = f"""{HEADER}
02/27  03/02  Shop    TWD  100

結帳日 115/03/30
繳款截止日 115/04/15
本期合計 TWD 100
本期應繳總金額 TWD 100
"""
    st_roc = parse_text(roc)
    assert st_roc.statement_date == "2026-03-30"
    assert st_roc.due_date == "2026-04-15"

    western = f"""{HEADER}
02/27  03/02  Shop    TWD  100

結帳日 2027/11/15
繳款截止日 2027/11/30
本期合計 TWD 100
本期應繳總金額 TWD 100
"""
    st_western = parse_text(western)
    assert st_western.statement_date == "2027-11-15"
    assert st_western.due_date == "2027-11-30"


def test_missing_statement_date_warns():
    text = f"""{HEADER}
02/27  03/02  Shop    TWD  100

繳款截止日 115/04/15
本期合計 TWD 100
本期應繳總金額 TWD 100
"""
    st = parse_text(text)
    assert st.statement_date == ""
    assert any("找不到帳單日期" in w for w in st.warnings)


def test_registered_in_sources():
    mods = [
        m for m in parsers.SOURCES
        if getattr(m, "SOURCE", {}).get("folder") == "esun_card"
    ]
    assert len(mods) == 1
    source = mods[0].SOURCE
    assert source["sender"] == "esunbank.com.tw"
    assert source["save"] == "card"
    assert source["bank"] == "esun_card"
    assert source["institution"] == "esun_card"
    senders = parsers.senders()
    assert senders["esun_card"] == "esunbank.com.tw"
    assert senders["esun"] == "estatement@esunbank.com"


def test_summary_without_digits_is_missing_not_crash():
    st = parse_text(COMPLETE.replace("本期合計 TWD 2,035", "本期合計 ,"))
    assert "new_charges" not in st.summary
    assert any("找不到本期合計" in w for w in st.warnings)


def test_chinese_full_dates():
    text = COMPLETE.replace("結帳日 115/03/30", "結帳日 2026年3月30日").replace("繳款截止日 115/04/15", "繳款截止日 115年4月15日")
    st = parse_text(text)
    assert (st.statement_date, st.due_date) == ("2026-03-30", "2026-04-15")
    assert st.warnings == []


def test_row_without_twd_amount_warns():
    text = COMPLETE.replace("02/27  USD  1.00  TWD  33", "02/27  USD  1.00")
    st = parse_text(text)
    assert any("找不到金額" in w for w in st.warnings)
    assert len(st.transactions) == 3


def test_no_rows_warns():
    st = parse_text("結帳日 115/03/30\n本期應繳總金額 TWD 0\n")
    assert any("沒有解析到任何交易" in w for w in st.warnings)
    assert any("找不到本期合計" in w for w in st.warnings)


def test_single_date_rows_need_negative_payment():
    text = COMPLETE.replace(
        "03/05  感謝您辦理自動轉帳繳款  TWD  -3,000",
        "03/05  感謝您辦理自動轉帳繳款  TWD  -3,000\n03/06  某說明列  TWD  -50\n03/07  繳款手續說明  TWD  50",
    )
    st = parse_text(text)
    assert [t.kind for t in st.transactions].count("payment") == 1
    assert len(st.transactions) == 4
