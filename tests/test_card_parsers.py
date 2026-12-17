import sqlite3
from decimal import Decimal

import pymupdf

from parsers import cathay_card, taishin_card
from parsers.common import LAYOUT_CHAR_PT, layout_text
from store import db


def _transactions(*rows):
    return [
        cathay_card.Transaction(None, kind, "2026-11-01", "2026-11-01", "d", Decimal(str(amount)))
        for kind, amount in rows
    ]


def test_cathay_kind_of():
    assert cathay_card.kind_of("本行自動扣繳", -100) == "payment"
    assert cathay_card.kind_of("某商店退貨", -70) == "refund"
    assert cathay_card.kind_of("國外交易手續費-GOOGLE", 7) == "fee"
    assert cathay_card.kind_of("GOOGLE", 100) == "purchase"
    assert cathay_card.kind_of("CUBE卡年費優惠", 0) == "waived"


def test_taishin_kind_of():
    assert taishin_card.kind_of("台新銀行帳戶自動轉帳扣繳台新信用卡款", -100) == "payment"
    assert taishin_card.kind_of("某商店退貨", -70) == "refund"
    assert taishin_card.kind_of("國外交易服務費－326.00", 5) == "fee"
    assert taishin_card.kind_of("全聯福利中心", 100) == "purchase"


def test_cathay_validate_refund():
    st = cathay_card.Statement(
        summary={
            "prev_due": Decimal("1000"),
            "paid": Decimal("-1000"),
            "new_charges": Decimal("230"),
            "total_due": Decimal("230"),
        },
        transactions=_transactions(("purchase", 300), ("refund", -70), ("payment", -1000)),
    )
    cathay_card.validate(st)
    assert st.warnings == []

    st.transactions[1].kind = "payment"
    cathay_card.validate(st)
    assert st.warnings


def test_cathay_validate_no_nonpayment():
    st = cathay_card.Statement(
        summary={
            "prev_due": Decimal("1000"),
            "paid": Decimal("-1000"),
            "total_due": Decimal("0"),
        },
        transactions=_transactions(("payment", -1000)),
    )
    cathay_card.validate(st)
    assert st.warnings == []


def _taishin_statement():
    return "\n".join(
        [
            "帳單結帳日 115/11/12",
            "繳款截止日 115/11/27",
            "上期應繳總額 1,070",
            "已繳退款總額 1,070",
            "前期餘額 0",
            "本期新增款項 300",
            "本期累計應繳金額 300",
            "本期最低應繳金額 100",
            "信用額度(NT$) 100,000",
            "消費日 入帳起息日 消費明細 新臺幣金額 消費地 幣別 外幣金額",
            "卡號末四碼:1234",
            "115/11/01 115/11/03 甲商店 300 1234 TW TWD",
            "115/11/02 115/11/04 某商店退貨 -70 1234 TW TWD",
            "115/11/05 115/11/05 台新銀行帳戶自動轉帳扣繳台新信用卡款 -1,000",
            "本期消費回饋",
        ]
    )


def test_taishin_full_statement():
    st = taishin_card.parse_text(_taishin_statement())
    assert st.statement_date == "2026-11-12"
    assert st.due_date == "2026-11-27"
    assert st.warnings == []
    assert [t.kind for t in st.transactions] == ["purchase", "refund", "payment"]
    assert st.transactions[0].card == "1234"
    assert st.transactions[0].description == "甲商店"
    assert st.transactions[0].amount_twd == Decimal("300")
    assert st.transactions[1].description == "某商店退貨"
    assert st.transactions[1].amount_twd == Decimal("-70")
    assert st.transactions[2].description == "台新銀行帳戶自動轉帳扣繳台新信用卡款"
    assert st.transactions[2].amount_twd == Decimal("-1000")


def test_taishin_undated_fee_rows():
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            "消費日 入帳起息日 消費明細 新臺幣金額",
            "卡號末四碼：1234",
            "循環信用利息" + " " * 10 + "100",
            "違約金" + " " * 13 + "300",
            "國外交易手續費" + " " * 9 + "20",
            "循環信用利息" + " " * 10 + "0",
            "本期消費回饋",
        ]
    )
    st = taishin_card.parse_text(text)
    fees = [t for t in st.transactions if t.kind == "fee"]
    assert [(t.description, t.amount_twd) for t in fees] == [
        ("循環信用利息", Decimal("100")),
        ("違約金", Decimal("300")),
        ("國外交易手續費", Decimal("20")),
    ]
    assert all(t.date == t.post_date == "2026-11-12" for t in fees)
    assert all(t.card == "1234" for t in fees)


def test_taishin_description_continuation():
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            "消費日 入帳起息日 消費明細 新臺幣金額",
            "115/11/01 115/11/03 甲商店 100",
            "第二行說明",
            "本期消費回饋",
        ]
    )
    st = taishin_card.parse_text(text)
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "甲商店第二行說明"


def test_taishin_foreign_transaction():
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            "消費日 入帳起息日 消費明細 新臺幣金額 外幣折算日 消費地 幣別 外幣金額",
            "115/11/03 115/11/04 海外書店 1,250 1102 US USD 39.99",
            "本期消費回饋",
        ]
    )
    st = taishin_card.parse_text(text)
    assert len(st.transactions) == 1
    t = st.transactions[0]
    assert t.description == "海外書店"
    assert t.amount_twd == Decimal("1250")
    assert t.country == "US"
    assert t.currency == "USD"
    assert t.foreign_amount == Decimal("39.99")


def test_taishin_credit_limit_formats():
    for label in ("信用額度(NT$) 100,000", "信用額度(NT) 100,000"):
        text = _taishin_statement().replace("信用額度(NT$) 100,000", label)
        st = taishin_card.parse_text(text)
        assert st.summary["credit_limit"] == Decimal("100000")


def test_taishin_missing_statement_date():
    text = _taishin_statement().replace("帳單結帳日 115/11/12\n", "")
    st = taishin_card.parse_text(text)
    assert any("找不到帳單結帳日" in w for w in st.warnings)


def test_classify_refund_is_spend():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    conn.execute(
        "INSERT INTO transactions (statement_id, bank, account, currency, date, summary, memo, kind, amount, amount_twd)"
        " VALUES (1, 'cathay_card', '', 'TWD', '2026-11-01', '退貨', '', 'refund', 70, 70)"
    )
    db.classify(conn)
    assert conn.execute("SELECT category FROM transactions").fetchone()["category"] == "spend"


def test_cathay_full_statement():
    st = cathay_card.parse_text(_cathay_statement())
    assert st.statement_date == "2026-11-17"
    assert st.due_date == "2026-12-02"
    assert st.summary == {
        "prev_due": Decimal("1000"),
        "paid": Decimal("-230"),
        "new_charges": Decimal("230"),
        "total_due": Decimal("1000"),
        "min_due": Decimal("100"),
    }
    assert st.warnings == []
    assert [t.kind for t in st.transactions] == ["purchase", "refund", "payment"]
    assert st.transactions[1].description == "某商店退貨"
    assert st.transactions[1].amount_twd == Decimal("-70")
    assert st.transactions[2].description == "本行自動扣繳"


def test_cathay_summary_mismatch_warns():
    text = _cathay_statement().replace("正卡本期消費 230", "正卡本期消費 999").replace(
        "本期應繳總額 1,000", "本期應繳總額 1,769"
    )
    st = cathay_card.parse_text(text)
    assert len(st.warnings) == 1
    assert "正卡本期消費" in st.warnings[0]


def test_cathay_foreign_transaction():
    text = "\n".join(
        [
            "115/11/17",
            "消費日 交易說明 新臺幣金額 幣別 外幣金額 折算日",
            "10/05 10/07 海外書店 1,250 5678 US USD 39.99 10/06",
        ]
    )
    st = cathay_card.parse_text(text)
    assert len(st.transactions) == 1
    t = st.transactions[0]
    assert t.card == "5678"
    assert t.kind == "purchase"
    assert t.date == "2026-10-05"
    assert t.post_date == "2026-10-07"
    assert t.description == "海外書店"
    assert t.amount_twd == Decimal("1250")
    assert t.country == "US"
    assert t.currency == "USD"
    assert t.foreign_amount == Decimal("39.99")


def test_cathay_description_with_digits():
    text = "\n".join(
        [
            "115/11/17",
            "消費日 交易說明 新臺幣金額 幣別 外幣金額 折算日",
            "10/05 10/07 超商 123 繳費 456 1234 TW TWD",
        ]
    )
    st = cathay_card.parse_text(text)
    assert st.transactions[0].description == "超商123繳費"
    assert st.transactions[0].amount_twd == Decimal("456")


def test_cathay_no_statement_date():
    text = "\n".join(
        [
            "交易說明",
            "11/01 11/03 某商店 100",
        ]
    )
    st = cathay_card.parse_text(text)
    assert st.statement_date == ""
    assert any("找不到帳單日期" in w for w in st.warnings)
    assert st.transactions[0].date == "11/01"
    assert st.transactions[0].post_date == "11/03"


def test_cathay_bill_month_mismatch():
    text = "\n".join(
        [
            "信用卡帳單115年10月",
            "115/11/17",
            "交易說明",
        ]
    )
    st = cathay_card.parse_text(text)
    assert any("帳單年月" in w for w in st.warnings)


def test_cathay_only_payment_no_missing_warning():
    text = "\n".join(
        [
            "115/11/17",
            "交易說明",
            "11/05 11/05 本行自動扣繳 -500",
            "上期帳單總額 500",
            "繳款小計 -500",
            "本期應繳總額 0",
            "----END----",
        ]
    )
    st = cathay_card.parse_text(text)
    assert not any("缺少" in w for w in st.warnings)
    assert st.warnings == []


def _cathay_statement():
    return "\n".join(
        [
            "信用卡帳單115年11月",
            "115/11/17",
            "將於 115/12/02 扣款1,000元整",
            "$100元 新臺幣最低應繳",
            "消費日 交易說明 新臺幣金額 幣別 外幣金額 折算日",
            "11/01 11/03 甲商店 300 1234 TW TWD",
            "11/02 11/04 某商店退貨 -70 1234 TW TWD",
            "11/05 11/05 本行自動扣繳 -230",
            "上期帳單總額 1,000",
            "繳款小計 -230",
            "正卡本期消費 230",
            "本期應繳總額 1,000",
            "----END----",
        ]
    )


def test_layout_text_positions():
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((20, 50), "A", fontsize=8)
    page.insert_text((200, 50), "B", fontsize=8)
    lines = layout_text(doc).splitlines()
    assert LAYOUT_CHAR_PT == 3.0
    assert lines[0].find("B") == int(200 / 3.0)


def test_layout_text_adjacent_chars():
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((20, 50), "A", fontsize=3)
    page.insert_text((23, 50), "B", fontsize=3)
    lines = layout_text(doc).splitlines()
    assert lines[0] == "      A B"


def test_cathay_aligned_amount_with_description_digits():
    header = "交易說明".ljust(96) + "新臺幣金額"
    prefix = "11/01 11/03 "
    row = prefix + " " * (39 - len(prefix)) + "某商店 2024 分店"
    row = row + " " * (102 - len(row)) + "1,250"
    text = "\n".join(["115/11/17", header, row, "----END----"])
    st = cathay_card.parse_text(text)
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "某商店2024分店"
    assert st.transactions[0].amount_twd == Decimal("1250")


def test_cathay_stops_at_end_marker():
    text = "\n".join(
        [
            "115/11/17",
            "交易說明 新臺幣金額",
            "11/01 11/03 已解析商店 100",
            "----END----",
            "11/02 11/04 不該解析 200",
            "上期帳單總額 1,000",
        ]
    )
    st = cathay_card.parse_text(text)
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "已解析商店"
    assert "prev_due" not in st.summary


def _taishin_aligned_row(desc, amount):
    prefix = "115/11/01 115/11/03 "
    row = prefix + desc
    return row + " " * (44 - len(row)) + amount


def test_taishin_continuation_with_digits():
    header = "消費日 入帳起息日 消費明細".ljust(40) + "新臺幣金額"
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            header,
            _taishin_aligned_row("甲商店", "100"),
            "第二行 2024 說明",
            "本期消費回饋",
        ]
    )
    st = taishin_card.parse_text(text)
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "甲商店第二行2024說明"
    assert not any(t.kind == "fee" for t in st.transactions)


def test_taishin_fee_continuation_left_of_amount_column():
    header = "消費日 入帳起息日 消費明細".ljust(40) + "新臺幣金額"
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            header,
            _taishin_aligned_row("甲商店", "100"),
            "手續費說明 30",
            "本期消費回饋",
        ]
    )
    st = taishin_card.parse_text(text)
    assert len(st.transactions) == 1
    t = st.transactions[0]
    assert t.kind == "purchase"
    assert t.description == "甲商店手續費說明30"
    assert t.amount_twd == Decimal("100")


def test_taishin_missing_amount_placeholder_keeps_continuation():
    header = "消費日 入帳起息日 消費明細".ljust(40) + "新臺幣金額"
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            header,
            _taishin_aligned_row("前一筆", "100"),
            "115/11/02 115/11/05 無金額商店",
            "續行說明",
            "本期消費回饋",
        ]
    )
    st = taishin_card.parse_text(text)
    assert any("找不到金額" in w for w in st.warnings)
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "前一筆"


def test_taishin_table_stops_at_year_to_date_marker():
    header = "消費日 入帳起息日 消費明細".ljust(40) + "新臺幣金額"
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            header,
            _taishin_aligned_row("前面的商店", "100"),
            "本年度截至",
            _taishin_aligned_row("後面的商店", "200"),
        ]
    )
    st = taishin_card.parse_text(text)
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "前面的商店"


def test_taishin_aligned_amount_with_description_digits():
    header = "消費日 入帳起息日 消費明細".ljust(40) + "新臺幣金額"
    row = _taishin_aligned_row("商店 1234", "1250")
    text = "\n".join(
        [
            "帳單結帳日 115/11/12",
            header,
            row,
            "本期消費回饋",
        ]
    )
    st = taishin_card.parse_text(text)
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "商店1234"
    assert st.transactions[0].amount_twd == Decimal("1250")


def test_cathay_aligned_amount_with_description_digits_and_card():
    header = "交易說明".ljust(96) + "新臺幣金額"
    prefix = "11/01 11/03 "
    row = prefix + "某商店 1234"
    row = row + " " * (102 - len(row)) + "1250 5678"
    text = "\n".join(["115/11/17", header, row, "----END----"])
    st = cathay_card.parse_text(text)
    assert len(st.transactions) == 1
    t = st.transactions[0]
    assert t.description == "某商店1234"
    assert t.amount_twd == Decimal("1250")
    assert t.card == "5678"
