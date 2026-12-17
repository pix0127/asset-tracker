# asset-tracker

銀行對帳單（Gmail）→ 解密 → 解析 → SQLite → 本機網頁。

Gmail 連線（應用程式密碼，IMAP）：

到 Google 帳號開啟兩步驟驗證，再到 https://myaccount.google.com/apppasswords 產生應用程式密碼，然後在網頁「資料來源」頁填 Gmail 地址與密碼按「連線」。會存進 `secrets.env` 的 `GMAIL_ADDRESS`、`GMAIL_APP_PASSWORD`，也可以手動寫進去。以唯讀方式開信箱、不改已讀狀態。網頁「資料來源」頁可按「中斷連線」刪除本機存的密碼；要讓密碼失效請到 https://myaccount.google.com/apppasswords 刪除。

注意：應用程式密碼有完整信箱權限，`secrets.env` 權限請維持 600。

    .venv/bin/python -m store.sync        # 抓信 + 入庫（等於 gmail.client archive + store.ingest）
    .venv/bin/python -m store.ingest      # 只處理 inbox 裡的對帳單檔
    .venv/bin/python -m store.ingest --rebuild  # parser 更新後清掉已解析的對帳單，重新解析 inbox（保留行情）
    .venv/bin/python -m web.server [port] # http://127.0.0.1:8780，只綁本機

- 路徑（集中在 `paths.py`，都可用環境變數覆蓋）：

| 用途 | 預設 | 環境變數 |
|---|---|---|
| 資料根目錄 | `~/.local/share/asset-tracker` | `ASSET_TRACKER_DATA` |
| 設定根目錄 | `~/.config/asset-tracker` | `ASSET_TRACKER_CONFIG` |
| 資料庫（700／600） | `<資料根目錄>/assets.db` | `ASSET_TRACKER_DB` |
| 對帳單 inbox | `<資料根目錄>/inbox` | `ASSET_TRACKER_INBOX` |
| 密碼規則與身分資料 | `<設定根目錄>/secrets.env` | `ASSET_TRACKER_SECRETS` |

- 解析有警告的 PDF 不入庫，記在 `ingest_log`，網頁最上方會顯示。
- `secrets.env` 不放進專案資料夾。
- `samples/` 只放去識別化樣本，不要 commit。

## 新增一家銀行／券商

在 `parsers/` 新增一個檔案，其他程式（入庫、Gmail 抓信、網頁標籤）不用改。檔案要有 `SOURCE` dict 與 `parse`：

| 欄位 | 必填 | 說明 |
|---|---|---|
| `folder` | 是 | inbox 底下的子資料夾名稱（同一個 folder 的所有 parser 必須使用同一個 `sender`） |
| `sender` | 是 | Gmail 寄件人，用來抓信 |
| `match` | 是 | 檔名需包含的字串；`None` 表示該 folder 內全部都收 |
| `save` | 是 | 入庫方式，對應 `store/db.py` 的 `save_<名稱>`（`bank`、`card`、`holdings`、`trades`） |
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

commit 前跑測試與型別檢查（`pip install -r requirements-dev.txt`）：

    .venv/bin/pytest -q
    pyright

## Docker

單一容器：網頁（只開本機 `127.0.0.1:8780`）加每天 19:00 自動同步（抓信、入庫、更新行情）。資料不進映像檔，掛載三個資料夾，預設放在專案旁的 `./data/`：

| 容器內 | 預設（`./data/…`，可用 `.env` 的 `AT_*_DIR` 覆蓋） | 內容 |
|---|---|---|
| `/data/db` | `data/db` | SQLite 資料庫 |
| `/data/inbox` | `data/inbox` | 下載的 PDF／zip |
| `/config` | `data/config` | `secrets.env` |

### 安裝（用現成映像檔，不用下載整個專案）

需要 Docker（含 compose；Windows／Mac 裝 Docker Desktop）。映像檔支援 x86_64 與 Apple Silicon。

1. 建一個資料夾，放進本 repo 的 `compose.yaml`，再建 `data/config/`。
2. 把 `secrets.env.example` 複製成 `data/config/secrets.env`，填身分證字號與生日（PDF 解密用；不要經過會留紀錄的管道傳）。
3. `docker compose pull && docker compose up -d`，打開 http://127.0.0.1:8780 ，到「資料來源」頁連線 Gmail：
   - 先在 Google 帳號開啟兩步驟驗證，到 https://myaccount.google.com/apppasswords 產生應用程式密碼，在網頁填 Gmail 地址與應用程式密碼按「連線」（存進 `secrets.env` 的 `GMAIL_ADDRESS`、`GMAIL_APP_PASSWORD`；也可以手動寫進去）。以唯讀方式開信箱、不改已讀狀態。
   - 注意：應用程式密碼有完整信箱權限，`secrets.env` 權限請維持 600。
4. `docker compose run --rm app python -m store.sync`（第一次完整抓回所有對帳單，需要幾分鐘）。

更新：`docker compose pull && docker compose up -d`。

之後：
- 電腦睡眠或關機錯過 19:00 沒關係，開機啟動容器後，若今天 19:00 之後還沒同步過，會先補跑。
- 要把容器設成開機自動啟動，Docker 本身要開機自動啟動（Docker Desktop：Settings → General → Start Docker Desktop when you sign in）。
- 有些銀行不會主動寄對帳單（例如 Richart 要在 App 申請寄送明細），信到之後下次同步會自動解析。
- 資料夾權限：`data/` 底下建議 `chmod -R go-rwx data`（Linux／macOS）。

常用指令：

    docker compose logs -f app                             # 看同步紀錄
    docker compose run --rm app python -m store.sync       # 立刻同步一次
    docker compose pull && docker compose up -d            # 更新到最新映像檔
    docker compose build && docker compose up -d           # 改程式後用本機原始碼重建

- 網頁沒有登入，所以埠只映射到 `127.0.0.1`；不要改成對區網開放。
- 要停掉直接用 `python -m web.server` 的版本，否則埠 8780 會衝突。
