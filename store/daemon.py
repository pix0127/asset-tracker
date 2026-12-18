import os
import threading
import time
from datetime import datetime

import accounts
from store import runner
from web import server

HOUR = int(os.environ.get("SYNC_HOUR", "19"))


def tick(now=None):
    ran = []
    for name in accounts.list_users():
        if runner.ready(name) and runner.due(name, HOUR, now) and runner.run(name):
            ran.append(name)
    return ran


def loop():
    while True:
        try:
            tick()
        except Exception as e:
            print(f"[{datetime.now():%F %T}] 同步失敗: {type(e).__name__}: {e}", flush=True)
        time.sleep(900)


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    server.main()
