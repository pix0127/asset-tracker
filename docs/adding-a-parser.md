# 新增一家銀行／券商

在 `parsers/` 新增一個檔案，其他程式（入庫、Gmail 抓信、網頁標籤）不用改。檔案要有 `SOURCE` dict 與 `parse`：

| 欄位 | 必填 | 說明 |
|---|---|---|
| `folder` | 是 | inbox 底下的子資料夾名稱（同一個 folder 的所有 parser 必須使用同一個 `sender`） |
| `sender` | 是 | Gmail 寄件人，用來抓信 |
| `match` | 是 | 檔名需包含的字串；`None` 表示該 folder 內全部都收 |
| `save` | 是 | 入庫方式，對應 `store/db.py` 的 `save_<名稱>`（`bank`、`card`、`holdings`、`trades`、`tw` 同時存持股與交易） |
| `bank` | 是 | 寫入資料庫的 bank 值 |
| `label` | 是 | 網頁上顯示的機構名稱；`None` 表示不顯示 |
| `institution` | 否 | 同一家機構的多個 parser 填同一個值，預設為 `bank` |
| `settlement_memos` | 否 | 銀行 parser 用：memo 等於其中之一的交易視為證券交割款 |
| `ext` | 否 | 副檔名，預設 `".pdf"` |

可選的 hook（模組層級函式）：

- `accepts(name)`：取代 `match`，用檔名判斷這個 parser 是否處理該檔。
- `load(path, secrets)`：自己讀檔並回傳 statement，取代內建的解密加 `parse`。
- `prepare(conn, st)`：入庫前呼叫，例如與資料庫既有資料去重。
- `skip_reason(st)`：回傳字串表示略過該檔並記下原因，回傳 `None` 則照常處理。

`parse` 回傳的 statement 帶 `warnings`（非空就不入庫）。

測試請用合成文字呼叫 `parse_text`，不要把真實對帳單內容放進測試或 repo。
