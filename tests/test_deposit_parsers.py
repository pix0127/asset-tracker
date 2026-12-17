from decimal import Decimal

from parsers import esun, fubon, taishin_bank

TWD_TX_HEADER = (
    "    帳號                日期              摘要            支票號碼              支出金額              存入金額              帳戶餘額                備註"
)


def twd_text(summary_balance, total, richart, tx_lines):
    return "\n".join(
        [
            "資料期間：2026/01/01~2026/01/31",
            f"Richart總資產 ${richart}",
            "新臺幣帳戶概要區",
            "    帳號類別          帳戶號碼              定存/專案起迄日                    帳戶餘額            備註",
            f"    活期存款          111111****2222                                ${summary_balance}         測試",
            f"    合計                                                          ${total}",
            "新臺幣帳戶的往來明細",
            TWD_TX_HEADER,
            *tx_lines,
        ]
    )


def test_twd_account_three_transactions():
    text = twd_text(
        "10,000",
        "10,000",
        "10,000",
        [
            "    111111****2222    2026/01/02      提款            --                $200                                $9,800",
            "    111111****2222    2026/01/05      存款            --                                  $500              $10,300",
            "    111111****2222    2026/01/08      繳費            --                $300                                $10,000",
        ],
    )
    st = taishin_bank.parse_text(text)

    assert st.warnings == []
    assert st.period_start == "2026-01-01"
    assert st.period_end == "2026-01-31"
    assert st.total_assets_twd == Decimal("10000")
    assert st.totals == {"nt": Decimal("10000")}
    assert len(st.accounts) == 1
    account = st.accounts[0]
    assert (account.product, account.account, account.currency) == ("活期存款", "111111****2222", "TWD")
    assert account.balance == Decimal("10000")
    assert account.balance_twd == Decimal("10000")

    assert len(st.transactions) == 3
    first, second, third = st.transactions
    assert (first.date, first.withdrawal, first.deposit, first.balance) == (
        "2026-01-02",
        Decimal("200"),
        Decimal("0"),
        Decimal("9800"),
    )
    assert (second.date, second.withdrawal, second.deposit, second.balance) == (
        "2026-01-05",
        Decimal("0"),
        Decimal("500"),
        Decimal("10300"),
    )
    assert (third.date, third.withdrawal, third.deposit, third.balance) == (
        "2026-01-08",
        Decimal("300"),
        Decimal("0"),
        Decimal("10000"),
    )
    assert (first.account, first.currency, first.summary) == ("111111****2222", "TWD", "提款")


def test_first_transaction_in_deposit_column_is_deposit():
    text = twd_text(
        "10,500",
        "10,500",
        "10,500",
        [
            "    111111****2222    2026/01/02      存款            --                                  $500              $10,500",
        ],
    )
    st = taishin_bank.parse_text(text)

    assert st.warnings == []
    assert len(st.transactions) == 1
    tx = st.transactions[0]
    assert tx.withdrawal == Decimal("0")
    assert tx.deposit == Decimal("500")
    assert tx.balance == Decimal("10500")


def test_fx_summary_currency_and_rate_on_next_line():
    text = "\n".join(
        [
            "資料期間：2026/01/01~2026/01/31",
            "Richart總資產 $6,300",
            "外幣帳戶概要區",
            "    帳號類別          帳戶號碼          存單號碼          定存/專案起迄日          幣別/匯率           備註",
            "    外幣活存          333333****4444                                  $200            $6,300  測試",
            "                                                                USD 31.5",
            "    合計                                                          $6,300",
        ]
    )
    st = taishin_bank.parse_text(text)

    assert st.warnings == []
    assert len(st.accounts) == 1
    account = st.accounts[0]
    assert (account.product, account.account, account.currency) == ("外幣活存", "333333****4444", "USD")
    assert account.balance == Decimal("200")
    assert account.balance_twd == Decimal("6300")
    assert account.rate == Decimal("31.5")
    assert st.totals == {"fx": Decimal("6300")}


def test_broken_balance_chain_warns():
    text = twd_text(
        "10,350",
        "10,350",
        "10,350",
        [
            "    111111****2222    2026/01/02      提款            --                $200                                $9,800",
            "    111111****2222    2026/01/05      存款            --                                  $500              $10,350",
        ],
    )
    st = taishin_bank.parse_text(text)

    assert any("餘額對不上" in w for w in st.warnings)
    assert st.transactions[1].deposit == Decimal("500")

ESUN_TX_HEADER = (
    "           交易日期               摘要                        提款                          存款            轉入帳戶/備註                       對方帳號                                            餘額"
)


def esun_text(total_assets, account_balance, tx_lines, header=ESUN_TX_HEADER):
    return "\n".join(
        [
            "資料參考日：2026/01/31",
            "對帳單期間：2026/01/01－2026/01/31",
            f"總資產現值 TWD {total_assets}",
            "           項目                          銀行帳號                    幣別                          存款餘額(元)",
            f"           活期存款                      1234567***890               TWD                            {account_balance}",
            "           銀行帳號\u30001234567***890",
            header,
            *tx_lines,
        ]
    )


def test_esun_three_transactions():
    text = esun_text(
        "10,000",
        "10,000.00",
        [
            "           115/01/02          提款                         200.00                                                                                                                 9,800.00",
            "           115/01/03          存入                                                       500.00                                                                                   10,300.00",
            "           115/01/04          扣款                         300.00                                                                                                                 10,000.00",
        ],
    )
    st = esun.parse_text(text)

    assert st.warnings == []
    assert (st.period_start, st.period_end, st.as_of) == ("2026-01-01", "2026-01-31", "2026-01-31")
    assert st.total_assets_twd == Decimal("10000")
    assert len(st.accounts) == 1
    account = st.accounts[0]
    assert (account.product, account.account, account.currency) == (
        "活期存款",
        "1234567***890",
        "TWD",
    )
    assert account.balance == Decimal("10000")
    assert len(st.transactions) == 3
    first, second, third = st.transactions
    assert (first.withdrawal, first.deposit, first.balance) == (
        Decimal("200"),
        Decimal("0"),
        Decimal("9800"),
    )
    assert (second.withdrawal, second.deposit, second.balance) == (
        Decimal("0"),
        Decimal("500"),
        Decimal("10300"),
    )
    assert (third.withdrawal, third.deposit, third.balance) == (
        Decimal("300"),
        Decimal("0"),
        Decimal("10000"),
    )


def test_esun_first_transaction_in_deposit_column():
    text = esun_text(
        "10,500",
        "10,500.00",
        [
            "           115/01/02          存款                                                       500.00                                                                                   10,500.00",
        ],
    )
    st = esun.parse_text(text)

    assert st.warnings == []
    assert len(st.transactions) == 1
    tx = st.transactions[0]
    assert (tx.withdrawal, tx.deposit, tx.balance) == (
        Decimal("0"),
        Decimal("500"),
        Decimal("10500"),
    )


def test_esun_missing_withdrawal_deposit_header_warns():
    header = "           交易日期               摘要                                                                  轉入帳戶/備註                       對方帳號                                            餘額"
    st = esun.parse_text(esun_text("10,000", "10,000.00", [], header=header))

    assert any("交易明細表頭缺少提款/存款欄" in w for w in st.warnings)


def test_esun_total_assets_with_decimal():
    st = esun.parse_text(esun_text("1,000.00", "1,000.00", []))

    assert st.total_assets_twd == Decimal("1000.00")


def test_esun_total_assets_layout_fallback_near_label():
    text = "\n".join(
        [
            "            活期存款            1234567***890                         100.0%",
            "                            總資產現值                                  9,999,999",
            "            TWD",
            "                1,234,567",
        ]
    )
    st = esun.parse_text(text)

    assert st.total_assets_twd == Decimal("1234567")


def test_esun_date_range_line_after_table_is_not_transaction():
    text = esun_text(
        "9,800",
        "9,800.00",
        [
            "           115/01/02          提款                         200.00                                                                                                                 9,800.00",
            "           115/11/01~115/11/30 說明",
        ],
    )
    st = esun.parse_text(text)

    assert st.warnings == []
    assert len(st.transactions) == 1


FUBON_COLS = (8, 39, 59, 88, 129, 170)
FUBON_HOLD_COLS = (7, 24, 40, 56, 68, 100)


def _aligned(columns, *cells):
    line = ""
    for col, text in zip(columns, cells):
        if text:
            line = line.ljust(col) + text
    return line


def fubon_text(accounts, tx_lines, *, total, rates=None, loan_lines=()):
    lines = ["對帳單期間：2026/01/01~2026/01/31", f"資產總計 {total}"]
    if rates:
        lines.append(
            "外幣幣別參考匯率："
            + ";   ".join(f"{cur}   {name}   {rate}" for cur, name, rate in rates)
        )
    lines.extend(
        [
            "    資產持有明細",
            "       帳戶種類             分行                 帳號              幣別        存單號碼                    餘額",
            *accounts,
            *loan_lines,
        ]
    )
    if tx_lines is not None:
        lines.extend(
            [
                "                                                                                  當     月    交     易     明     細",
                "    台幣活存",
                _aligned(FUBON_COLS, "帳號", "日期", "摘要", "支出", "收入", "餘額"),
                *tx_lines,
            ]
        )
    return "\n".join(lines)


def fubon_loan_lines(total_line: str | None = "貸款餘額總計                              30,000.00"):
    return [
        "   貸款類型                  貸款帳號                    原貸金額                每月應繳月付金",
        "                                                 貸款餘額                  適用利率             已繳期數",
        "   就學貸款               55555555****55                 10,000.00           次月不須繳款          1日",
        "                          112下學期                     10,000.00            0.000000%",
        "   就學貸款               55555555****55                 20,000.00           次月不須繳款          2日",
        "                          112下學期                     20,000.00            0.000000%",
        *([total_line] if total_line else []),
    ]


def test_fubon_twd_account_direction_and_memo():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/01", "承轉結餘", "", "", "9,800.00"),
        _aligned(FUBON_COLS, "", "2026/01/03", "提領測試", "500.00", "備註收入欄", "9,300.00"),
        _aligned(FUBON_COLS, "", "2026/01/04", "存入測試", "備註支出欄", "700.00", "10,000.00"),
    ]
    st = fubon.parse_text(fubon_text([account], tx_lines, total="10,000.00"))

    assert st.warnings == []
    assert st.period_start == "2026-01-01"
    assert st.period_end == "2026-01-31"
    assert st.total_assets_twd == Decimal("10000.00")
    assert len(st.accounts) == 1
    assert st.accounts[0].balance == Decimal("10000.00")
    assert len(st.opening_balances) == 1
    opening = st.opening_balances[0]
    assert (opening["account"], opening["currency"], opening["date"], opening["balance"]) == (
        "88888888****66",
        "TWD",
        "2026-01-01",
        Decimal("9800.00"),
    )
    assert len(st.transactions) == 2
    out, inc = st.transactions
    assert (out.date, out.summary, out.memo) == ("2026-01-03", "提領測試", "備註收入欄")
    assert (out.withdrawal, out.deposit, out.balance) == (
        Decimal("500.00"),
        Decimal("0"),
        Decimal("9300.00"),
    )
    assert (inc.date, inc.summary, inc.memo) == ("2026-01-04", "存入測試", "備註支出欄")
    assert (inc.withdrawal, inc.deposit, inc.balance) == (
        Decimal("0"),
        Decimal("700.00"),
        Decimal("10000.00"),
    )


def test_fubon_student_loans_are_negative_accounts():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/01", "承轉結餘", "", "", "9,300.00"),
        _aligned(FUBON_COLS, "", "2026/01/04", "存入測試", "", "700.00", "10,000.00"),
    ]
    st = fubon.parse_text(
        fubon_text([account], tx_lines, total="10,000.00", loan_lines=fubon_loan_lines())
    )

    assert st.warnings == []
    assert len(st.accounts) == 2
    loans = [a for a in st.accounts if a.product == "就學貸款"]
    assert [(a.branch, a.account, a.currency, a.balance) for a in loans] == [
        ("", "55555555****55", "TWD", Decimal("-30000.00")),
    ]


def test_fubon_different_loan_accounts_stay_separate():
    loans = [
        "   貸款類型                  貸款帳號                    原貸金額                每月應繳月付金",
        "                                                 貸款餘額                  適用利率             已繳期數",
        "   就學貸款               55555555****55                 50,000.00           次月不須繳款          1日",
        "                          112下學期                     10,000.00            0.000000%",
        "   就學貸款               66666666****66                 40,000.00           次月不須繳款          2日",
        "                          112下學期                     20,000.00            0.000000%",
        "   貸款餘額總計                              30,000.00",
    ]
    st = fubon.parse_text(fubon_text([], None, total="0.00", loan_lines=loans))

    assert st.warnings == []
    loans = [a for a in st.accounts if a.product == "就學貸款"]
    assert [(a.branch, a.account, a.currency, a.balance) for a in loans] == [
        ("", "55555555****55", "TWD", Decimal("-10000.00")),
        ("", "66666666****66", "TWD", Decimal("-20000.00")),
    ]


def test_fubon_loan_reads_next_line_not_original_amount():
    loans = [
        "   貸款類型                  貸款帳號                    原貸金額                每月應繳月付金",
        "                                                 貸款餘額                  適用利率             已繳期數",
        "   就學貸款               55555555****55                 50,000.00           次月不須繳款          1日",
        "                          112下學期                     10,000.00            0.000000%",
        "   貸款餘額總計                              10,000.00",
    ]
    st = fubon.parse_text(fubon_text([], None, total="0.00", loan_lines=loans))

    assert st.warnings == []
    loans = [a for a in st.accounts if a.product == "就學貸款"]
    assert [(a.account, a.balance) for a in loans] == [
        ("55555555****55", Decimal("-10000.00")),
    ]


def test_fubon_loan_total_mismatch_warns():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/01", "承轉結餘", "", "", "9,300.00"),
        _aligned(FUBON_COLS, "", "2026/01/04", "存入測試", "", "700.00", "10,000.00"),
    ]
    loans = fubon_loan_lines("貸款餘額總計                              31,000.00")
    st = fubon.parse_text(
        fubon_text([account], tx_lines, total="10,000.00", loan_lines=loans)
    )

    assert len(st.warnings) == 1
    assert st.warnings[0].startswith("貸款餘額合計")
    assert "30000.00" in st.warnings[0] and "31000.00" in st.warnings[0]


def test_fubon_loans_without_total_warn():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    st = fubon.parse_text(
        fubon_text([account], None, total="10,000.00", loan_lines=fubon_loan_lines(None))
    )

    assert any("貸款餘額總計" in w for w in st.warnings)


def test_fubon_loan_next_line_is_total_warns():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    loans = [
        "   貸款類型                  貸款帳號                    原貸金額                每月應繳月付金",
        "                                                 貸款餘額                  適用利率             已繳期數",
        "   就學貸款               55555555****55                 10,000.00           次月不須繳款          1日",
        "   貸款餘額總計                              10,000.00",
    ]
    st = fubon.parse_text(
        fubon_text([account], None, total="10,000.00", loan_lines=loans)
    )

    assert any("找不到貸款餘額" in w for w in st.warnings)
    assert len(st.accounts) == 1
    assert st.accounts[0].product == "活期存款"


def test_fubon_adjacent_loan_rows_first_warns_second_reads_next_line():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    loans = [
        "   貸款類型                  貸款帳號                    原貸金額                每月應繳月付金",
        "                                                 貸款餘額                  適用利率             已繳期數",
        "   就學貸款               55555555****55                 10,000.00           次月不須繳款          1日",
        "   就學貸款               66666666****66                 20,000.00           次月不須繳款          2日",
        "                          112下學期                     20,000.00            0.000000%",
        "   貸款餘額總計                              20,000.00",
    ]
    st = fubon.parse_text(
        fubon_text([account], None, total="10,000.00", loan_lines=loans)
    )

    assert any("55555555****55" in w and "找不到貸款餘額" in w for w in st.warnings)
    loan_accounts = [a for a in st.accounts if a.product == "就學貸款"]
    assert [(a.account, a.balance) for a in loan_accounts] == [
        ("66666666****66", Decimal("-20000.00"))
    ]


def test_fubon_opening_summary_containing_carry_balance():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,500.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/01", "上期承轉結餘", "", "", "10,000.00"),
        _aligned(FUBON_COLS, "", "2026/01/02", "存入測試", "", "500.00", "10,500.00"),
    ]
    st = fubon.parse_text(fubon_text([account], tx_lines, total="10,500.00"))

    assert st.warnings == []
    assert len(st.opening_balances) == 1
    assert st.opening_balances[0]["balance"] == Decimal("10000.00")
    assert len(st.transactions) == 1
    tx = st.transactions[0]
    assert (tx.date, tx.summary, tx.withdrawal, tx.deposit, tx.balance) == (
        "2026-01-02",
        "存入測試",
        Decimal("0"),
        Decimal("500.00"),
        Decimal("10500.00"),
    )


def test_fubon_fx_account_with_reference_rate():
    account = _aligned(
        FUBON_HOLD_COLS, "外幣活期", "測試", "77777777****22", "USD", "", "100.00"
    )
    st = fubon.parse_text(
        fubon_text([account], None, total="3,250.00", rates=[("USD", "美金", "32.5")])
    )

    assert st.warnings == []
    assert st.rates == {"USD": Decimal("32.5")}
    assert len(st.accounts) == 1
    a = st.accounts[0]
    assert (a.product, a.branch, a.account, a.currency, a.balance) == (
        "外幣活期",
        "測試",
        "77777777****22",
        "USD",
        Decimal("100.00"),
    )


def test_twd_balance_diff_overrides_column_position():
    text = twd_text(
        "10,000",
        "10,000",
        "10,000",
        [
            "    111111****2222    2026/01/02      提款            --                $200                                $9,800",
            "    111111****2222    2026/01/05      存款            --                $500                                $10,300",
            "    111111****2222    2026/01/08      提款            --                                  $300              $10,000",
        ],
    )
    st = taishin_bank.parse_text(text)

    assert st.warnings == []
    assert len(st.transactions) == 3
    first, second, third = st.transactions
    assert (second.withdrawal, second.deposit, second.balance) == (
        Decimal("0"),
        Decimal("500"),
        Decimal("10300"),
    )
    assert (third.withdrawal, third.deposit, third.balance) == (
        Decimal("300"),
        Decimal("0"),
        Decimal("10000"),
    )


def test_esun_balance_diff_overrides_column_position():
    text = esun_text(
        "10,000",
        "10,000.00",
        [
            "           115/01/02          提款                         200.00                                                                                                                 9,800.00",
            "           115/01/03          存款                         500.00                                                                                                                 10,300.00",
            "           115/01/04          提款                                                       300.00                                                                                   10,000.00",
        ],
    )
    st = esun.parse_text(text)

    assert st.warnings == []
    assert len(st.transactions) == 3
    first, second, third = st.transactions
    assert (second.withdrawal, second.deposit, second.balance) == (
        Decimal("0"),
        Decimal("500"),
        Decimal("10300"),
    )
    assert (third.withdrawal, third.deposit, third.balance) == (
        Decimal("300"),
        Decimal("0"),
        Decimal("10000"),
    )


def test_fubon_balance_diff_overrides_column_position():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/01", "承轉結餘", "", "", "9,800.00"),
        _aligned(FUBON_COLS, "", "2026/01/03", "存入測試", "500.00", "", "10,300.00"),
        _aligned(FUBON_COLS, "", "2026/01/04", "提領測試", "", "300.00", "10,000.00"),
    ]
    st = fubon.parse_text(fubon_text([account], tx_lines, total="10,000.00"))

    assert st.warnings == []
    assert len(st.transactions) == 2
    inc, out = st.transactions
    assert (inc.withdrawal, inc.deposit, inc.balance) == (
        Decimal("0"),
        Decimal("500.00"),
        Decimal("10300.00"),
    )
    assert (out.withdrawal, out.deposit, out.balance) == (
        Decimal("300.00"),
        Decimal("0"),
        Decimal("10000.00"),
    )


def test_fubon_first_transaction_uses_column_position():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/02", "存入測試", "", "500.00", "10,000.00"),
    ]
    st = fubon.parse_text(fubon_text([account], tx_lines, total="10,000.00"))

    assert st.warnings == []
    assert len(st.transactions) == 1
    tx = st.transactions[0]
    assert (tx.withdrawal, tx.deposit, tx.balance) == (
        Decimal("0"),
        Decimal("500.00"),
        Decimal("10000.00"),
    )

    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "9,800.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/02", "提領測試", "200.00", "", "9,800.00"),
    ]
    st = fubon.parse_text(fubon_text([account], tx_lines, total="9,800.00"))

    assert st.warnings == []
    assert len(st.transactions) == 1
    tx = st.transactions[0]
    assert (tx.withdrawal, tx.deposit, tx.balance) == (
        Decimal("200.00"),
        Decimal("0"),
        Decimal("9800.00"),
    )


def test_taishin_period_with_halfwidth_colon_and_fullwidth_tilde():
    text = twd_text(
        "10,000",
        "10,000",
        "10,000",
        [
            "    111111****2222    2026/01/02      提款            --                $200                                $9,800",
        ],
    ).replace("資料期間：2026/01/01~2026/01/31", "資料期間:2026/01/01～2026/01/31")
    st = taishin_bank.parse_text(text)

    assert (st.period_start, st.period_end) == ("2026-01-01", "2026-01-31")


def test_fubon_period_with_halfwidth_colon_and_hyphen():
    text = fubon_text(
        [],
        None,
        total="0.00",
    ).replace("對帳單期間：2026/01/01~2026/01/31", "對帳單期間:2026/01/01-2026/01/31")
    st = fubon.parse_text(text)

    assert (st.period_start, st.period_end) == ("2026-01-01", "2026-01-31")


def test_fubon_tx_header_with_trailing_text_enters_transaction_mode():
    account = _aligned(
        FUBON_HOLD_COLS, "活期存款", "測試", "88888888****66", "TWD", "", "10,000.00"
    )
    tx_lines = [
        _aligned(FUBON_COLS, "88888888****66", "2026/01/01", "承轉結餘", "", "", "9,800.00"),
        _aligned(FUBON_COLS, "", "2026/01/02", "存入測試", "", "200.00", "10,000.00"),
    ]
    text = fubon_text([account], tx_lines, total="10,000.00").replace(
        "當     月    交     易     明     細", "當月交易明細（續）"
    )
    st = fubon.parse_text(text)

    assert st.warnings == []
    assert len(st.transactions) == 1
    tx = st.transactions[0]
    assert (tx.withdrawal, tx.deposit, tx.balance) == (
        Decimal("0"),
        Decimal("200.00"),
        Decimal("10000.00"),
    )

