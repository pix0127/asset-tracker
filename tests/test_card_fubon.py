from decimal import Decimal

import parsers
from parsers import fubon_card


def _statement(total="430", extra=""):
    return "\n".join(
        [
            "帳單結帳日 115/05/15",
            "繳款截止日 115/05/30",
            "前期應繳總額 1,000",
            f"本期應繳總額 {total}",
            "最低應繳金額 100",
            "115/05/05 本行自動扣繳 115/05/05 -1,000",
            "卡別 正卡末４碼９９９９",
            "115/05/01 某商店 115/05/03 300",
            "115/05/02 某商店退貨 115/05/04 -70",
            "115/05/20 掛失費 123456******7890 200",
            extra,
        ]
    )


def test_fubon_full_statement():
    st = fubon_card.parse_text(_statement())
    assert st.statement_date == "2026-05-15"
    assert st.due_date == "2026-05-30"
    assert st.summary == {
        "prev_due": Decimal("1000"),
        "total_due": Decimal("430"),
        "min_due": Decimal("100"),
    }
    assert st.warnings == []
    assert [t.kind for t in st.transactions] == ["payment", "purchase", "refund", "fee"]
    payment, purchase, refund, fee = st.transactions
    assert payment.card is None
    assert payment.description == "本行自動扣繳"
    assert payment.amount_twd == Decimal("-1000")
    assert payment.date == payment.post_date == "2026-05-05"
    assert purchase.card == "9999"
    assert purchase.date == "2026-05-01"
    assert purchase.post_date == "2026-05-03"
    assert refund.card == "9999"
    assert refund.kind == "refund"
    assert refund.amount_twd == Decimal("-70")
    assert fee.kind == "fee"
    assert fee.card == "9999"
    assert fee.description == "掛失費"
    assert fee.date == fee.post_date == "2026-05-20"
    assert fee.amount_twd == Decimal("200")


def test_fubon_identity_mismatch_warns():
    st = fubon_card.parse_text(_statement(total="999"))
    assert any("≠" in w and "430" in w and "999" in w for w in st.warnings)


def test_fubon_foreign_transaction():
    text = "\n".join(
        [
            "帳單結帳日 115/05/15",
            "繳款截止日 115/05/30",
            "前期應繳總額 0",
            "本期應繳總額 320",
            "卡別 正卡末4碼9999",
            "115/05/11 海外商店 115/05/13 USD 10.00 320",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.warnings == []
    t = st.transactions[0]
    assert t.currency == "USD"
    assert t.foreign_amount == Decimal("10.00")
    assert t.amount_twd == Decimal("320")
    assert t.card == "9999"
    assert t.date == "2026-05-11"
    assert t.post_date == "2026-05-13"


def test_fubon_refund_kind():
    text = "\n".join(
        [
            "帳單結帳日 115/05/15",
            "前期應繳總額 0",
            "本期應繳總額 -70",
            "115/05/02 某商店退貨 115/05/04 -70",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.warnings == []
    assert st.transactions[0].kind == "refund"


def test_fubon_cross_year_dates():
    text = "\n".join(
        [
            "帳單結帳日 115/01/05",
            "繳款截止日 115/01/20",
            "前期應繳總額 0",
            "本期應繳總額 100",
            "114/12/30 年前商店 115/01/02 100",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.warnings == []
    t = st.transactions[0]
    assert t.date == "2025-12-30"
    assert t.post_date == "2026-01-02"
    assert st.statement_date == "2026-01-05"


def test_fubon_western_year_with_chinese_date():
    text = "\n".join(
        [
            "帳單結帳日 2026年05月15日",
            "繳款截止日 2026年05月30日",
            "前期應繳總額 0",
            "本期應繳總額 350",
            "2026/05/10 某商店 2026/05/12 350",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.warnings == []
    assert st.statement_date == "2026-05-15"
    assert st.due_date == "2026-05-30"
    assert st.transactions[0].date == "2026-05-10"
    assert st.transactions[0].post_date == "2026-05-12"


def test_fubon_missing_statement_date():
    text = _statement().replace("帳單結帳日 115/05/15\n", "")
    st = fubon_card.parse_text(text)
    assert st.statement_date == ""
    assert any("找不到帳單日期" in w for w in st.warnings)


def test_fubon_no_payment():
    text = "\n".join(
        [
            "帳單結帳日 115/05/15",
            "前期應繳總額 100",
            "本期應繳金額 無需繳款",
            "115/05/05 本行自動扣繳 115/05/05 -100",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.warnings == []
    assert st.due_date == ""
    assert st.summary["total_due"] == Decimal("0")


def test_fubon_registered():
    assert fubon_card in parsers.SOURCES
    senders = parsers.senders()
    assert senders["fubon_card"] == "taipeifubon.com.tw"
    assert senders["fubon"] == "service@bhu.taipeifubon.com.tw"


def test_fubon_no_payment_clears_due_date():
    text = "\n".join(
        [
            "帳單結帳日 115/05/15",
            "繳款截止日 115/05/30",
            "前期應繳總額 100",
            "本期應繳金額 無需繳款",
            "115/05/05 本行自動扣繳 115/05/05 -100",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.due_date == ""


def test_fubon_no_payment_without_total_label():
    text = "\n".join(
        [
            "帳單結帳日 115/05/15",
            "前期應繳總額 100",
            "本期無需繳款",
            "115/05/05 本行自動扣繳 115/05/05 -100",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.summary["total_due"] == Decimal("0")
    assert st.warnings == []


def test_fubon_mmdd_post_date_uses_statement_year():
    text = "\n".join(
        [
            "帳單結帳日 115/01/15",
            "前期應繳總額 0",
            "本期應繳總額 100",
            "115/01/02 某商店 12/30 100",
        ]
    )
    st = fubon_card.parse_text(text)
    assert st.transactions[0].post_date == "2025-12-30"


def test_fubon_fee_by_keyword():
    st = fubon_card.parse_text(_statement(total="437", extra="115/05/10 國外交易手續費 115/05/12 7"))
    assert st.transactions[-1].kind == "fee"


def test_fubon_twd_currency_column():
    st = fubon_card.parse_text(_statement(total="530", extra="115/05/11 某商店 115/05/13 TWD 100 100"))
    t = st.transactions[-1]
    assert (t.description, t.currency, t.foreign_amount, t.amount_twd) == ("某商店", "", None, Decimal("100"))
    assert t.post_date == "2026-05-13"


def test_fubon_missing_summary_and_rows_warn():
    st = fubon_card.parse_text("帳單結帳日 115/05/15")
    assert any("找不到應繳總額" in w for w in st.warnings)
    assert any("找不到前期應繳總額" in w for w in st.warnings)
    assert any("沒有解析到任何交易" in w for w in st.warnings)
