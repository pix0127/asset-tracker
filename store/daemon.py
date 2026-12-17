import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

from paths import DB
from web import server

HOUR = int(os.environ.get("SYNC_HOUR", "19"))
STAMP = DB.parent / "last_sync"


def last_sync():
    try:
        return datetime.fromisoformat(STAMP.read_text().strip())
    except (OSError, ValueError):
        return None


def due(now=None):
    now = now or datetime.now()
    cut = now.replace(hour=HOUR, minute=0, second=0, microsecond=0)
    if now < cut:
        cut -= timedelta(days=1)
    last = last_sync()
    return last is None or last < cut


def run_sync():
    print(f"[{datetime.now():%F %T}] 開始同步", flush=True)
    r = subprocess.run([sys.executable, "-m", "store.sync"], capture_output=True, text=True)
    tail = (r.stdout + r.stderr).strip().splitlines()[-6:]
    print(*tail, sep="\n", flush=True)
    if r.returncode == 0 or "尚未授權" not in r.stderr:
        STAMP.write_text(datetime.now().isoformat(timespec="seconds"))
    print(f"[{datetime.now():%F %T}] 同步結束（exit {r.returncode}）", flush=True)


def loop():
    while True:
        try:
            if due():
                run_sync()
        except Exception as e:
            print(f"同步失敗: {type(e).__name__}: {e}", flush=True)
        time.sleep(900)


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    server.main()
