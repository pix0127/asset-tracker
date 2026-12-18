import hashlib
import imaplib
import json
import sys
from collections import defaultdict
from datetime import datetime

import parsers
import secrets_file
from paths import INBOX
from . import imap

DISCOVER_QUERY = "has:attachment filename:pdf (對帳單 OR 帳單 OR 電子帳單 OR statement OR estatement) newer_than:400d"


def discover():
    secrets = secrets_file.load()
    creds = imap.credentials(secrets)
    if not creds:
        sys.exit("尚未授權：到網頁「資料來源」頁填 Gmail 地址與應用程式密碼")
    address, password = creds
    conn = imap.connect(address, password)
    groups = defaultdict(list)
    count = 0
    try:
        for uid in imap.search(conn, DISCOVER_QUERY)[-200:]:
            d = imap.fetch(conn, uid)
            groups[d["from"]].append(d)
            count += 1
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    print(f"共 {count} 封，{len(groups)} 個寄件人\n")
    for sender, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        items.sort(key=lambda d: d["date"], reverse=True)
        latest = items[0]
        when = datetime.fromtimestamp(latest["date"]).strftime("%Y-%m-%d")
        print(f"[{len(items):>2} 封] {sender}")
        print(f"        最新 {when}｜主旨：{latest['subject']}")
        print(f"        附件：{[a[0] for a in latest['attachments']]}")


SENDERS = parsers.senders()
ARCHIVE_QUERY = "in:anywhere has:attachment (filename:pdf OR filename:zip) from:(" + " OR ".join(SENDERS.values()) + ")"


def store(key, day, name, raw):
    folder = INBOX / key
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    tag = hashlib.sha1(raw).hexdigest()[:8]
    if any(p.read_bytes() == raw for p in folder.glob(f"*_{tag}_*")):
        return False
    dest = folder / f"{day}_{tag}_{name}"
    dest.write_bytes(raw)
    dest.chmod(0o600)
    return True


def archive():
    secrets = secrets_file.load()
    creds = imap.credentials(secrets)
    if not creds:
        sys.exit("尚未授權：到網頁「資料來源」頁填 Gmail 地址與應用程式密碼")
    address, password = creds
    by_addr = {v: k for k, v in SENDERS.items()}
    new = skipped = old = 0
    state_path = INBOX / ".imap_state.json"
    try:
        conn = imap.connect(address, password)
    except imaplib.IMAP4.error:
        sys.exit("尚未授權：Gmail 應用程式密碼登入失敗，請到網頁重新設定")
    except OSError as e:
        sys.exit(f"連不上 {imap.HOST}：{type(e).__name__}")
    try:
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = None
        if not isinstance(state, dict):
            state = None
        current_uidvalidity = imap.uidvalidity(conn)
        if (
            state
            and current_uidvalidity is not None
            and state.get("address") == address
            and state.get("uidvalidity") == current_uidvalidity
            and state.get("query") == ARCHIVE_QUERY
        ):
            try:
                last_uid = int(state.get("last_uid", 0))
            except (TypeError, ValueError):
                last_uid = 0
        else:
            last_uid = 0
        uids = imap.search(conn, ARCHIVE_QUERY)
        for uid in uids:
            if int(uid) <= last_uid:
                old += 1
                continue
            d = imap.fetch(conn, uid)
            key = next((k for a, k in by_addr.items() if a in d["from"]), "other")
            day = datetime.fromtimestamp(d["date"]).strftime("%Y%m%d")
            for name, raw in d["attachments"]:
                if store(key, day, name, raw):
                    new += 1
                else:
                    skipped += 1
        max_uid = max((int(uid) for uid in uids), default=0)
        new_last_uid = max(last_uid, max_uid)
        INBOX.mkdir(parents=True, exist_ok=True, mode=0o700)
        state_path.write_text(
            json.dumps(
                {
                    "address": address,
                    "uidvalidity": current_uidvalidity,
                    "query": ARCHIVE_QUERY,
                    "last_uid": new_last_uid,
                }
            ),
            encoding="utf-8",
        )
        state_path.chmod(0o600)
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    print(f"新增 {new} 個 PDF，略過重複 {skipped} 個，略過已處理的信 {old} 封 → {INBOX}")
    return new


if __name__ == "__main__":
    if sys.argv[1:] == ["discover"]:
        discover()
    elif sys.argv[1:] == ["archive"]:
        archive()
    else:
        sys.exit("用法: python -m gmail.client discover|archive")
