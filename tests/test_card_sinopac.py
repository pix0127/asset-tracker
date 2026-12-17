from decimal import Decimal

import pytest

import parsers
from parsers import sinopac_card

HEADER = "消費日  入帳起息日  卡號末四碼  帳單說明        臺幣金額  外幣折算日  外幣金額"
FOREIGN_ROW = "05/14  05/15  1234  某海外商店         461  05/15  THB472.00"


def _statement():
    return "\n".join(
        [
            "永豐銀行信用卡帳單",
            "2026年 6月 信用卡電子帳單",
            "結帳日 2026/06/15",
            "繳款截止日 2026/06/30",
            "本期應繳金額合計 1,541",
            "本期應繳總金額 1,541",
            "最低應繳金額 310",
            HEADER,
            FOREIGN_ROW,
            "05/16  05/17  1234  A- 某網路書店      1,250",
            "05/18  05/19  1234  某商店退貨           -170",
            "06/02  06/02  永豐自扣已入帳，謝謝！  -3,000",
        ]
    )


def test_sinopac_full_statement():
    st = sinopac_card.parse_text(_statement())
    assert st.bank == "sinopac_card"
    assert st.statement_date == "2026-06-15"
    assert st.due_date == "2026-06-30"
    assert st.summary == {
        "new_charges": Decimal("1541"),
        "total_due": Decimal("1541"),
        "min_due": Decimal("310"),
    }
    assert st.warnings == []
    assert [t.kind for t in st.transactions] == ["purchase", "purchase", "refund", "payment"]
    assert [t.card for t in st.transactions] == ["1234", "1234", "1234", None]
    assert [t.date for t in st.transactions] == [
        "2026-05-14",
        "2026-05-16",
        "2026-05-18",
        "2026-06-02",
    ]
    assert [t.post_date for t in st.transactions] == [
        "2026-05-15",
        "2026-05-17",
        "2026-05-19",
        "2026-06-02",
    ]
    assert [t.description for t in st.transactions] == [
        "某海外商店",
        "某網路書店",
        "某商店退貨",
        "永豐自扣已入帳，謝謝！",
    ]
    assert [t.amount_twd for t in st.transactions] == [
        Decimal("461"),
        Decimal("1250"),
        Decimal("-170"),
        Decimal("-3000"),
    ]
    foreign = st.transactions[0]
    assert foreign.country == ""
    assert foreign.currency == "THB"
    assert foreign.foreign_amount == Decimal("472.00")


def test_sinopac_identity_mismatch_warns_with_both_numbers():
    text = _statement().replace("本期應繳金額合計 1,541", "本期應繳金額合計 1,500")
    st = sinopac_card.parse_text(text)
    assert len(st.warnings) == 1
    assert "1541" in st.warnings[0]
    assert "1500" in st.warnings[0]


def test_sinopac_missing_total_due_warns():
    text = _statement().replace("本期應繳總金額 1,541\n", "")
    st = sinopac_card.parse_text(text)
    assert len(st.warnings) == 1
    assert "本期應繳總金額" in st.warnings[0]


@pytest.mark.parametrize("tail", ["THB472.00", "THB 472.00"])
def test_sinopac_foreign_transaction_and_roc_dates(tail):
    text = "\n".join(
        [
            "115年6月 信用卡電子帳單",
            "結帳日 115/06/15",
            "繳款截止日 115/06/30",
            "本期應繳金額合計 461",
            "本期應繳總額 461",
            HEADER,
            f"05/14  05/15  1234  某海外商店       461  05/15  {tail}",
        ]
    )
    st = sinopac_card.parse_text(text)
    assert st.statement_date == "2026-06-15"
    assert st.due_date == "2026-06-30"
    assert st.warnings == []
    assert len(st.transactions) == 1
    t = st.transactions[0]
    assert t.card == "1234"
    assert t.date == "2026-05-14"
    assert t.post_date == "2026-05-15"
    assert t.description == "某海外商店"
    assert t.amount_twd == Decimal("461")
    assert t.country == ""
    assert t.currency == "THB"
    assert t.foreign_amount == Decimal("472.00")


def test_sinopac_previous_line_description_prefix():
    text = _statement().replace(
        FOREIGN_ROW,
        "\n".join(["某海外商店", "05/14  05/15  1234  本店       461  05/15  THB472.00"]),
    )
    st = sinopac_card.parse_text(text)
    assert st.warnings == []
    assert st.transactions[0].description == "某海外商店本店"
    assert st.transactions[1].description == "某網路書店"


def test_sinopac_cross_year_dates():
    text = "\n".join(
        [
            "2026年 1月 信用卡電子帳單",
            "結帳日 2026/01/15",
            "繳款截止日 2026/01/31",
            "本期應繳金額合計 200",
            "本期應繳總金額 200",
            HEADER,
            "12/28  12/29  1234  跨年商店  100",
            "01/02  01/03  1234  新年商店  100",
        ]
    )
    st = sinopac_card.parse_text(text)
    assert st.warnings == []
    assert [(t.date, t.post_date) for t in st.transactions] == [
        ("2025-12-28", "2025-12-29"),
        ("2026-01-02", "2026-01-03"),
    ]


@pytest.mark.parametrize(
    "cover,expected",
    [
        ("2026年 6月 信用卡電子帳單", "2026-06-30"),
        ("115年6月 信用卡電子帳單", "2026-06-30"),
    ],
)
def test_sinopac_missing_closing_date_uses_month_end(cover, expected):
    st = sinopac_card.parse_text(cover)
    assert st.statement_date == expected
    assert "找不到結帳日，用帳單月底代替" in st.warnings


def test_sinopac_missing_statement_date_warns():
    text = "\n".join(
        [
            HEADER,
            "05/14  05/15  1234  某商店  100",
            "本期應繳金額合計 100",
            "本期應繳總金額 100",
        ]
    )
    st = sinopac_card.parse_text(text)
    assert st.statement_date == ""
    assert len(st.warnings) == 1
    assert "找不到帳單日期" in st.warnings[0]
    assert st.transactions[0].date == "05/14"
    assert st.transactions[0].post_date == "05/15"


def test_sinopac_multiline_header():
    text = "\n".join(
        [
            "2026年 6月 信用卡電子帳單",
            "結帳日 2026/06/15",
            "本期應繳金額合計 100",
            "本期應繳總金額 100",
            "消費日 入帳起息日 卡號末四碼 帳單說明",
            "臺幣金額 外幣折算日 外幣金額",
            "05/14  05/15  1234  某商店  100",
        ]
    )
    st = sinopac_card.parse_text(text)
    assert st.warnings == []
    assert len(st.transactions) == 1
    assert st.transactions[0].description == "某商店"
    assert st.transactions[0].amount_twd == Decimal("100")


def test_sinopac_kind_of():
    assert sinopac_card.kind_of("永豐自扣已入帳，謝謝！", Decimal("-3000")) == "payment"
    assert sinopac_card.kind_of("自動轉帳扣繳", Decimal("-100")) == "payment"
    assert sinopac_card.kind_of("某商店退貨", Decimal("-170")) == "refund"
    assert sinopac_card.kind_of("國外交易手續費", Decimal("20")) == "fee"
    assert sinopac_card.kind_of("年費服務費", Decimal("100")) == "fee"
    assert sinopac_card.kind_of("全聯福利中心", Decimal("100")) == "purchase"


def test_sinopac_registered():
    assert sinopac_card in parsers.SOURCES
    assert sinopac_card.SOURCE == {
        "folder": "sinopac_card",
        "sender": "banksinopac.com.tw",
        "match": "信用卡",
        "save": "card",
        "bank": "sinopac_card",
        "label": "永豐信用卡",
        "institution": "sinopac_card",
    }
    senders = parsers.senders()
    assert senders["sinopac_card"] == "banksinopac.com.tw"


def test_sinopac_no_transactions_and_no_charges_total_warn():
    text = "\n".join(["2026年 6月 信用卡電子帳單", "結帳日 2026/06/15", "本期應繳總金額 0", HEADER])
    st = sinopac_card.parse_text(text)
    assert any("沒有解析到任何交易" in w for w in st.warnings)
    assert any("找不到本期應繳金額合計" in w for w in st.warnings)


def test_sinopac_dated_row_without_amount_warns():
    text = _statement().replace("06/02  06/02  永豐自扣已入帳，謝謝！  -3,000", "06/02  06/02  1234  某商店")
    st = sinopac_card.parse_text(text)
    assert any("找不到金額" in w and "某商店" in w for w in st.warnings)
    assert len(st.transactions) == 3


def test_sinopac_line_with_amount_is_not_a_prefix():
    text = _statement().replace(FOREIGN_ROW, "\n".join(["其他費用 99", FOREIGN_ROW]))
    st = sinopac_card.parse_text(text)
    assert st.transactions[0].description == "某海外商店"
