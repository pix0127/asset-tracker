from decimal import Decimal

from parsers.fubon_sec_settle import parse_text

BASE = """當日交易之交割金額試算通知
分公司： XX 分公司 帳號： 123*-45**67-8
親愛的客戶您好，這是您 2026/03/05 交易之交割金額試算通知，敬請核對。
單位: 新台幣元
成交日期
交割日期
應收/應付
應收(+)/付(-)金額
20260305
20260309
0/-50,100
-50,100
【請留意 ! 本信件僅為當日交易試算】
"""
DETAIL = """現股:
單位: 新台幣元
成交日期
交割日期
類別
證券代號名稱
股數
單價
成交金額
手續費
交易稅
客戶應收(+)/付(-)金額
20260305
20260309
現買
0050元大台灣50
1,000
50.0000
50,000
100
0
-50,100
興櫃:
"""


def test_buy():
    st = parse_text(BASE + DETAIL)
    assert st.trade_date == "2026-03-05"
    assert st.warnings == []
    assert len(st.settlements) == 1
    s = st.settlements[0]
    assert s.trade_date == "2026-03-05"
    assert s.settle_date == "2026-03-09"
    assert s.amount == Decimal("-50100")


def test_buy_and_sell_net():
    text = BASE.replace("0/-50,100\n-50,100", "30,000/-50,100\n-20,100") + DETAIL
    st = parse_text(text)
    assert st.warnings == []
    assert len(st.settlements) == 1
    assert st.settlements[0].amount == Decimal("-20100")


def test_no_trade():
    text = """當日交易之交割金額試算通知
親愛的客戶您好，這是您 2026/03/05 交易之交割金額試算通知，敬請核對。
單位: 新台幣元
成交日期
交割日期
應收/應付
應收(+)/付(-)金額
【請留意 ! 本信件僅為當日交易試算】
現股:
單位: 新台幣元
興櫃:
"""
    st = parse_text(text)
    assert st.trade_date == "2026-03-05"
    assert st.settlements == []
    assert st.warnings == []


def test_missing_date():
    st = parse_text("不相關的文件")
    assert st.warnings == ["找不到成交日期，可能不是交割金額試算通知"]


def test_detail_without_summary():
    text = """親愛的客戶您好，這是您 2026/03/05 交易之交割金額試算通知，敬請核對。
單位: 新台幣元
【請留意 ! 本信件僅為當日交易試算】
""" + DETAIL
    st = parse_text(text)
    assert st.settlements == []
    assert st.warnings == ["找不到交割金額摘要"]


def test_multiple_groups_and_mismatched_date():
    text = BASE.replace("-50,100\n【", "-50,100\n20260304\n20260310\n30,000/0\n30,000\n【")
    st = parse_text(text)
    assert [(s.trade_date, s.settle_date, s.amount) for s in st.settlements] == [
        ("2026-03-05", "2026-03-09", Decimal("-50100")),
        ("2026-03-04", "2026-03-10", Decimal("30000")),
    ]
    assert any("2026-03-04" in w for w in st.warnings)


def test_unparseable_amount_warns():
    st = parse_text(BASE.replace("\n-50,100\n【", "\n- 5O,1OO\n【"))
    assert st.settlements == []
    assert any("無法解析" in w for w in st.warnings)
