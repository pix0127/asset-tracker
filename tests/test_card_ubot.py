from decimal import Decimal

import parsers
from parsers import ubot_card


def _statement(
    year="115",
    date_fmt="{y}/{m}/{d}",
    bill_month="06",
    statement_date="06/05",
    due_date="06/20",
    total="790",
    rows=None,
    include_summary=True,
):
    lines = [
        "聯邦銀行信用卡帳單",
        f"以下為您{bill_month}月份之信用卡消費帳單",
    ]
    if statement_date:
        lines.append("結帳日 " + date_fmt.format(y=year, m=statement_date[:2], d=statement_date[3:]))
    if due_date:
        lines.append("繳款截止日 " + date_fmt.format(y=year, m=due_date[:2], d=due_date[3:]))
    lines.append("某信用卡 －正卡 9999")
    lines.append("入帳日 消費日 消費明細 消費地 結匯日 幣別 外幣金額 新臺幣金額")
    if rows is None:
        rows = [
            "05/21 05/18 SomeShop Inc US 05/18 USD 20.00 620",
            "05/26 05/23 某餐廳 TW 178",
            "05/30 05/30 刷卡現金回饋 -8",
        ]
    lines.extend(rows)
    if include_summary:
        lines.extend(
            [
                "上期金額 842",
                "上期付款金額已收到，謝謝！ -842",
                f"總計 {total}",
            ]
        )
    return "\n".join(lines)


def test_ubot_full_statement():
    st = ubot_card.parse_text(_statement())
    assert st.statement_date == "2026-06-05"
    assert st.due_date == "2026-06-20"
    assert st.warnings == []
    assert st.summary == {
        "prev_due": Decimal("842"),
        "paid": Decimal("-842"),
        "new_charges": Decimal("790"),
        "total_due": Decimal("790"),
    }
    assert [t.kind for t in st.transactions] == ["purchase", "purchase", "refund"]
    assert all(t.card == "9999" for t in st.transactions)
    t = st.transactions[0]
    assert t.post_date == "2026-05-21"
    assert t.date == "2026-05-18"
    assert t.description == "SomeShopInc"
    assert t.amount_twd == Decimal("620")
    assert (t.country, t.currency, t.foreign_amount) == ("US", "USD", Decimal("20.00"))
    assert st.transactions[1].description == "某餐廳"
    assert st.transactions[1].post_date == "2026-05-26"
    assert st.transactions[1].date == "2026-05-23"
    assert st.transactions[1].country == "TW"
    assert st.transactions[2].description == "刷卡現金回饋"
    assert st.transactions[2].amount_twd == Decimal("-8")


def test_ubot_identity_mismatch_warns():
    st = ubot_card.parse_text(_statement(total="999"))
    assert any("≠" in w and "790" in w and "999" in w for w in st.warnings)


def test_ubot_foreign_transaction():
    st = ubot_card.parse_text(_statement(rows=["05/21 05/18 SomeShop Inc US 05/18 USD 20.00 620"]))
    t = st.transactions[0]
    assert t.description == "SomeShopInc"
    assert t.amount_twd == Decimal("620")
    assert t.country == "US"
    assert t.currency == "USD"
    assert t.foreign_amount == Decimal("20.00")


def test_ubot_refund_kind():
    st = ubot_card.parse_text(_statement())
    t = st.transactions[-1]
    assert t.description == "刷卡現金回饋"
    assert t.amount_twd == Decimal("-8")
    assert t.kind == "refund"


def test_ubot_cross_year_dates():
    text = _statement(
        bill_month="01",
        statement_date="01/05",
        due_date="01/20",
        rows=["12/30 12/28 跨年商店 TW 100"],
        total="100",
    ).replace("上期金額 842", "上期金額 0").replace("-842", "0")
    st = ubot_card.parse_text(text)
    t = st.transactions[0]
    assert t.post_date == "2025-12-30"
    assert t.date == "2025-12-28"


def test_ubot_roc_and_western_years():
    roc = ubot_card.parse_text(_statement(year="115"))
    western = ubot_card.parse_text(_statement(year="2026"))
    assert roc.statement_date == "2026-06-05"
    assert roc.due_date == "2026-06-20"
    assert roc.warnings == []
    assert western.statement_date == "2026-06-05"
    assert western.due_date == "2026-06-20"
    assert western.warnings == []


def test_ubot_missing_statement_date_warns():
    text = _statement().replace("結帳日 115/06/05\n", "").replace("以下為您06月份之信用卡消費帳單\n", "")
    st = ubot_card.parse_text(text)
    assert st.statement_date == ""
    assert any("找不到帳單日期" in w for w in st.warnings)
    assert any("找不到帳單年月" in w for w in st.warnings)


def test_ubot_statement_date_falls_back_to_bill_month_end():
    text = _statement().replace("結帳日 115/06/05\n", "")
    st = ubot_card.parse_text(text)
    assert st.statement_date == "2026-06-30"
    assert any("找不到帳單日期" in w for w in st.warnings)


def test_ubot_missing_total_warns():
    st = ubot_card.parse_text(_statement(include_summary=True, total="").replace("\n總計 ", ""))
    assert any("應繳總額" in w for w in st.warnings)


def test_ubot_registered():
    assert ubot_card in parsers.SOURCES
    assert parsers.senders()["ubot_card"] == "ubot.com.tw"


def test_ubot_bad_bill_month_warns():
    text = _statement(bill_month="13").replace("結帳日 115/06/05\n", "")
    st = ubot_card.parse_text(text)
    assert any("找不到帳單年月" in w for w in st.warnings)


def test_ubot_paid_line_with_ascii_comma():
    text = _statement().replace("上期付款金額已收到，謝謝！ -842", "上期付款金額已收到, 謝謝！ -842")
    st = ubot_card.parse_text(text)
    assert st.summary["paid"] == Decimal("-842")


def test_ubot_payment_and_fee_kinds():
    st = ubot_card.parse_text(_statement(rows=["05/21 05/21 國外交易服務費 TW 9", "05/25 05/25 自動轉帳扣繳 TW -500"]))
    assert [t.kind for t in st.transactions] == ["fee", "payment"]
