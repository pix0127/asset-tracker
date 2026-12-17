from pathlib import Path

import pytest

from parsers import fubon_sec, fubon_sec_tw

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "fubonsec_1_redacted.pdf"


def synthetic(inv, credit):
    return (
        "這是您 2026/12/15 的現貨對帳單 帳號：123-7-9 "
        "庫存動態: 單位: 新台幣元 證券代號名稱 集保股數 融資股數 融券股數 當日 收盤價 漲/跌 庫存市值 "
        + inv
        + " 信用維持率: 單位: 新台幣元 類別 證券代號名稱 股數餘額 均價 融資餘額 融券擔保 個股維持率 "
        + credit
        + " 異動日期 證券名稱 股數/台錢 異動類別"
    )


@pytest.mark.skipif(not SAMPLE.exists(), reason="samples/ 不在 repo 裡")
def test_fubonsec_1_credit_trades():
    st = fubon_sec.parse(SAMPLE)
    assert st.warnings == []
    cash = [t for t in st.trades if t.side in ("buy", "sell")]
    assert len(cash) == 8
    credit = [t for t in st.trades if t.side not in ("buy", "sell")]
    assert [t.side for t in credit] == ["short", "cover", "cover"]
    assert [t.credit for t in credit] == [100613, 456951, 867716]
    assert [t.receivable for t in credit] == [0, 223184, 459309]
    assert [t.payable for t in credit] == [47800, 0, 0]
    assert st.credit_totals["receivable"] == 682493
    assert st.credit_totals["payable"] == 47800


def test_fubon_sec_tw_margin():
    st = fubon_sec_tw.parse_text(synthetic(
        "2330台積電 1,000 2,000 0 100.00 ▲ 1.00 300,000",
        "融資 2330台積電 2,000 100.00 120,000 0 166.67%",
    ))
    assert st.warnings == []
    assert len(st.holdings) == 2
    cash, margin = st.holdings
    assert cash.shares == 1000
    assert cash.market_value == 100000
    assert margin.shares == 2000
    assert margin.cash == -120000
    assert margin.market_value == 80000


def test_fubon_sec_tw_short():
    st = fubon_sec_tw.parse_text(synthetic(
        "2330台積電 0 0 1,000 50.00 ▲ 0.50 0",
        "融券 2330台積電 1,000 50.00 0 95,000 190.00%",
    ))
    assert st.warnings == []
    assert len(st.holdings) == 1
    h = st.holdings[0]
    assert h.shares == -1000
    assert h.cash == 95000
    assert h.market_value == 45000


def test_fubon_sec_tw_share_mismatch_warns():
    st = fubon_sec_tw.parse_text(synthetic(
        "2330台積電 0 2,000 0 100.00 ▲ 1.00 0",
        "融資 2330台積電 1,000 100.00 60,000 0 166.67%",
    ))
    assert st.warnings


def test_fubon_sec_tw_short_mismatch_warns():
    st = fubon_sec_tw.parse_text(synthetic(
        "2330台積電 0 0 2,000 50.00 ▲ 0.50 0",
        "融券 2330台積電 1,000 50.00 0 95,000 190.00%",
    ))
    assert any("融券股數" in w for w in st.warnings)


def test_fubon_sec_tw_credit_ticker_missing_warns():
    st = fubon_sec_tw.parse_text(synthetic(
        "2330台積電 1,000 0 0 100.00 ▲ 1.00 100,000",
        "融資 2317鴻海 1,000 100.00 60,000 0 166.67%",
    ))
    assert any("2317" in w and "找不到" in w for w in st.warnings)


def test_fubon_sec_tw_credit_leftover_warns():
    st = fubon_sec_tw.parse_text(synthetic(
        "2330台積電 1,000 0 0 100.00 ▲ 1.00 100,000",
        "融資 2330 台積電 1,000",
    ))
    assert any("信用區塊有無法辨識" in w for w in st.warnings)


def test_fubon_sec_margin_buy_row(tmp_path):
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=1200)
    lines = [
        "這是您 1 0 月份 的現貨對帳單",
        "有價證券買賣融資/融券:",
        "115/10/02 115/10/06 資買 台積電 1 1,000 600.0000 600,000 855 0 240,855 360,000 0 0 0 0 0 0 0 0 240,855",
        "本期合計 600,000 855 0 0 240,855",
    ]
    for i, t in enumerate(lines):
        page.insert_text((20, 40 + 20 * i), t, fontname="china-t", fontsize=8)
    path = tmp_path / "m.pdf"
    doc.save(path)
    st = fubon_sec.parse(path)
    assert st.warnings == []
    t = st.trades[0]
    assert (t.side, t.credit, t.payable, t.receivable) == ("margin_buy", 360000, 240855, 0)
