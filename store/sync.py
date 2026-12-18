import json
import sys

import accounts
import paths
from gmail.client import archive

from . import db, ingest, quotes, runner


def one():
    print("@stage fetch", flush=True)
    new = archive()
    print("@stage ingest", flush=True)
    conn = db.connect()
    counts = ingest.run(conn, paths.INBOX, ingest.load_secrets())
    bad = conn.execute("SELECT source, status, message FROM ingest_log WHERE status IN ('warning','error')").fetchall()
    for b in bad:
        print(f"- [{b['status']}] {b['source']}: {b['message'][:200]}")
    print("@stage quotes", flush=True)
    n, qbad = quotes.refresh(conn)
    print(f"行情更新 {n} 檔", *qbad, sep="\n- " if qbad else "")
    print(
        "@result "
        + json.dumps(
            {
                "new": new,
                "ok": counts.get("入庫", 0),
                "failed": counts.get("失敗", 0) + counts.get("有警告，未入庫", 0),
            }
        ),
        flush=True,
    )
    if bad:
        sys.exit(1)


def main():
    args = sys.argv[1:]
    if "--one" in args:
        one()
        return
    if "--user" in args:
        i = args.index("--user")
        if i + 1 >= len(args):
            sys.exit("用法: python -m store.sync [--one] [--user <帳號>]")
        name = args[i + 1]
        if name not in accounts.list_users():
            sys.exit(f"找不到帳號：{name}")
        runner.run(name)
        return
    for name in accounts.list_users():
        if runner.ready(name):
            runner.run(name)


if __name__ == "__main__":
    main()
