# asset-tracker

從 Gmail 自動收台灣銀行、信用卡、券商的 PDF 對帳單，解密、解析後存進本機 SQLite，用一頁網頁看總資產。

- **全部在本機**：資料不上傳，不用雲端服務或 LLM；對外只有唯讀的 Gmail IMAP 和公開股價。
- **不用手動記帳**：每天 19:00 自動抓新信、入庫、更新股價。
- **對不上就不入庫**：解析結果會和帳單上的合計核對，對不上或讀不到的列在網頁上，不會悄悄寫進錯的數字。

## 支援的機構

| 類型 | 機構 |
|---|---|
| 存款 | 台新、玉山、台北富邦 |
| 信用卡 | 國泰世華、台新、玉山、台北富邦、永豐、聯邦 |
| 證券 | 國泰證券、富邦證券（國內、複委託） |

永豐、玉山、台北富邦、聯邦信用卡尚未用真實帳單驗證過。想加別家見 [docs/adding-a-parser.md](docs/adding-a-parser.md)。

## 安裝

需要 [Docker Desktop](https://www.docker.com/products/docker-desktop/)（支援 x86_64 與 Apple Silicon）。

1. 建一個資料夾，放進本 repo 的 [`compose.yaml`](compose.yaml)。
2. 把 [`secrets.env.example`](secrets.env.example) 複製成 `data/config/secrets.env`，填身分證字號與生日（解密 PDF 用）。
3. 啟動：

   ```sh
   docker compose pull && docker compose up -d
   ```

4. 打開 http://127.0.0.1:8780 ，到「資料來源」頁填 Gmail 地址與[應用程式密碼](https://myaccount.google.com/apppasswords)（要先開兩步驟驗證）。
5. 第一次同步（抓回所有舊帳單，約幾分鐘）：

   ```sh
   docker compose run --rm app python -m store.sync
   ```

之後容器開著就會每天自動同步；錯過 19:00 會在下次啟動時補跑。

## 常用指令

```sh
docker compose pull && docker compose up -d        # 更新
docker compose logs -f app                         # 看同步紀錄
docker compose run --rm app python -m store.sync   # 立刻同步一次
```

## 安全

- 網頁沒有登入，只綁在 `127.0.0.1`，請不要對區網開放。
- 應用程式密碼有完整信箱權限，`secrets.env` 權限請維持 600；不用時可在「資料來源」頁中斷連線，並到 Google 帳號刪除該密碼。
- 資料都在 `data/`：`db/`（資料庫）、`inbox/`（下載的 PDF）、`config/`（`secrets.env`）。資料庫可隨時從 Gmail 重建。

## 開發

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m store.sync          # 抓信＋入庫
.venv/bin/python -m web.server          # http://127.0.0.1:8780
.venv/bin/pytest -q && pyright          # commit 前
```

不用 Docker 時，資料預設在 `~/.local/share/asset-tracker`、設定在 `~/.config/asset-tracker`，可用 `ASSET_TRACKER_DATA`、`ASSET_TRACKER_CONFIG` 等環境變數覆蓋（見 [`paths.py`](paths.py)）。parser 改版後可用 `python -m store.ingest --rebuild` 重新解析 inbox。

## 授權

[MIT](LICENSE)
