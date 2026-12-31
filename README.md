# asset-tracker

從 Gmail 自動收台灣銀行、信用卡、券商的 PDF 對帳單，解密、解析後存進本機 SQLite，用一頁網頁看總資產。

- **全部在本機**：資料不上傳，不用雲端服務或 LLM；對外只有唯讀的 Gmail IMAP 和公開股價。
- **不用手動記帳**：每天 19:00 自動抓新信、入庫、更新股價。
- **對不上就不入庫**：解析結果會和帳單上的合計核對，對不上或讀不到的列在網頁上，不會悄悄寫進錯的數字。

## 支援的機構

| 類型 | 機構 |
|---|---|
| 存款 | 台新、玉山、台北富邦、元大、第一銀行 |
| 信用卡 | 國泰世華、台新、玉山、台北富邦、永豐、聯邦、星展、第一銀行 |
| 證券 | 國泰證券（國內、外國）、富邦證券（國內、複委託） |

永豐、玉山、台北富邦、聯邦信用卡尚未用真實帳單驗證過。想加別家見 [docs/adding-a-parser.md](docs/adding-a-parser.md)。

## 安裝

需要 [Docker Desktop](https://www.docker.com/products/docker-desktop/)（支援 x86_64 與 Apple Silicon）。

1. 建一個資料夾，放進本 repo 的 [`compose.yaml`](compose.yaml)。
2. 啟動：

   ```sh
   docker compose pull && docker compose up -d
   ```

3. 打開 http://127.0.0.1:8780 ，註冊一個帳號，到「資料來源」頁填好身分證字號、生日、Gmail 地址與[應用程式密碼](https://myaccount.google.com/apppasswords)（要先開兩步驟驗證），按「儲存並開始同步」就會自動開始抓。

之後容器開著就會每天自動同步；錯過 19:00 會在下次啟動時補跑。

## 多人使用

- 每人註冊自己的帳號，登入後只看得到自己的資料。
- 從舊的單人版升級時，第一個註冊的帳號會接收原本的資料，所以請由原本的資料主人先註冊。
- 忘記密碼時用指令重設：

  ```sh
  docker compose run --rm app python -m web.users reset <帳號>
  ```

## 常用指令

```sh
docker compose pull && docker compose up -d        # 更新
docker compose logs -f app                         # 看同步紀錄
docker compose run --rm app python -m store.sync   # 立刻同步一次（所有帳號）
docker compose run --rm app python -m store.sync --user <帳號>   # 只同步一個帳號
```

## 更新

新版本以 tag 發布（`v1.0.0` 這類），`latest` 永遠指向最新發布的版本；main 上的改動要打 tag 後才會出現在 image。要退回舊版，把 `compose.yaml` 的 `latest` 改成版本號再執行更新指令。

在 Synology NAS 上可以用「控制台 → 任務排程表」更新，不必 SSH：

1. 新增「排定的任務 → 使用者定義的指令碼」，使用者選 `root`。
2. 「任務設定」的指令填（路徑換成放 `compose.yaml` 的資料夾）：

   ```sh
   cd /volume1/docker/asset-tracker && docker compose pull && docker compose up -d && docker image prune -f
   ```

3. 想手動更新：取消勾選「啟用」，要更新時選這個任務按「執行」。想自動更新：保持啟用，排在每天固定時間，避開 19:00 的同步。

## 安全

- 網頁有登入，但仍只綁在 `127.0.0.1`，請不要對區網開放。
- 應用程式密碼有完整信箱權限，設定存在各帳號的 `secrets.env`（檔案權限 600，所在目錄 700）；不用時可在「資料來源」頁中斷連線，並到 Google 帳號刪除該密碼。
- 資料都在 `data/`：`db/`（各帳號資料庫）、`inbox/`（各帳號下載的 PDF）、`config/`（`users.json` 與各帳號 `secrets.env`）。資料庫可隨時從 Gmail 重建。

## 開發

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m store.sync          # 抓信＋入庫
.venv/bin/python -m web.server          # http://127.0.0.1:8780
.venv/bin/pytest -q && pyright          # commit 前
```

發布新版：`git tag v1.2.0 && git push origin v1.2.0`，GitHub Actions 會跑測試、建 amd64／arm64 image 並推到 GHCR。

不用 Docker 時，資料預設在 `~/.local/share/asset-tracker`、設定在 `~/.config/asset-tracker`，可用 `ASSET_TRACKER_DATA`、`ASSET_TRACKER_CONFIG` 等環境變數覆蓋（見 [`paths.py`](paths.py)）。parser 改版後可用 `python -m store.ingest --rebuild` 重新解析 inbox。

## 授權

[MIT](LICENSE)
