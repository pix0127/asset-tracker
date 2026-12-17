import email
import email.policy
import imaplib
import re
import time

HOST = "imap.gmail.com"


def credentials(secrets):
    address = str(secrets.get("GMAIL_ADDRESS") or "").strip()
    password = "".join(str(secrets.get("GMAIL_APP_PASSWORD") or "").split())
    if address and password:
        return address, password
    return None


def _parse_list(line):
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    m = re.match(r'^\((?P<flags>[^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.*)$', line)
    if not m:
        return None
    flags = m.group("flags").split()
    name = m.group("name").strip()
    if len(name) >= 2 and name[0] == '"' and name[-1] == '"':
        name = re.sub(r"\\(.)", r"\1", name[1:-1])
    return flags, name


def _quote(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def connect(address, password):
    conn = imaplib.IMAP4_SSL(HOST, timeout=30)
    conn.login(address, password)
    folder = None
    try:
        typ, data = conn.list('""', "*")
    except imaplib.IMAP4.error:
        data = []
    for line in data or []:
        if not line:
            continue
        parsed = _parse_list(line)
        if parsed and "\\All" in parsed[0]:
            folder = parsed[1]
            break
    typ, data = conn.select(_quote(folder) if folder else "INBOX", readonly=True)
    if typ != "OK":
        raise imaplib.IMAP4.error(f"無法開啟信箱資料夾：{data}")
    return conn


def uidvalidity(conn):
    try:
        typ, data = conn.response("UIDVALIDITY")
    except Exception:
        return None
    if typ not in ("OK", "UIDVALIDITY") or not data:
        return None
    value = data[0]
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    value = str(value).strip()
    return value or None


def search(conn, gmail_query):
    typ, data = conn.uid("SEARCH", "X-GM-RAW", '"' + gmail_query.replace('"', '\\"') + '"')
    if typ != "OK":
        raise imaplib.IMAP4.error(f"搜尋失敗：{data}")
    if not data or not data[0]:
        return []
    return data[0].split()


def fetch(conn, uid):
    typ, data = conn.uid("FETCH", uid, "(INTERNALDATE BODY.PEEK[])")
    if typ != "OK":
        raise imaplib.IMAP4.error(f"讀取信件 {uid} 失敗：{data}")
    raw = None
    internal = None
    for item in data or []:
        if isinstance(item, tuple):
            internal = item[0]
            raw = item[1]
            break
    if raw is None:
        return {"from": "", "date": 0, "subject": "", "attachments": []}
    if internal is not None:
        t = imaplib.Internaldate2tuple(internal)
        date = int(time.mktime(t)) if t else 0
    else:
        date = 0
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    attachments = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        if name and name.lower().endswith((".pdf", ".zip")):
            payload = part.get_payload(decode=True)
            if payload is not None:
                attachments.append((name, payload))
    return {
        "from": str(msg["From"] or ""),
        "date": date,
        "subject": str(msg["Subject"] or ""),
        "attachments": attachments,
    }


def status(secrets):
    creds = credentials(secrets)
    if not creds:
        return None
    address, password = creds
    try:
        conn = connect(address, password)
    except Exception:
        return {"state": "expired", "email": address, "method": "imap"}
    try:
        conn.logout()
    except Exception:
        pass
    return {"state": "ok", "email": address, "method": "imap"}


def verify(address, password):
    try:
        conn = imaplib.IMAP4_SSL(HOST, timeout=30)
    except Exception as e:
        return f"連不上 {HOST}：{type(e).__name__}"
    try:
        conn.login(address, password)
    except Exception:
        return "登入失敗：請確認 Gmail 已開啟兩步驟驗證，並使用應用程式密碼（不是 Google 帳號密碼）"
    try:
        conn.logout()
    except Exception:
        pass
    return None
