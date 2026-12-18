import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from store import db, quotes

import accounts
import secrets_file
from gmail import imap
from web import auth

import parsers

PAGE = Path(__file__).with_name("index.html")


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, ctype, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status, data, headers=None):
        body = json.dumps(data, ensure_ascii=False).encode()
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _local_host(self):
        host = self.headers.get("Host", "")
        hostname = host.strip().split(":")[0].lower()
        return host if hostname in ("127.0.0.1", "localhost") else None

    def _session_token(self):
        header = self.headers.get("Cookie", "")
        for part in header.split(";"):
            name, _, value = part.strip().partition("=")
            if name == auth.COOKIE:
                return value
        return None

    def _current_user(self):
        return auth.lookup(self._session_token())

    def _cookie_header(self, token, max_age):
        return f"{auth.COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}"

    def _send_session(self, status, user):
        token = auth.create(user)
        self._send_json(
            status,
            {"user": user},
            {"Set-Cookie": self._cookie_header(token, auth.MAX_AGE)},
        )

    def do_GET(self):
        parts = urlsplit(self.path)
        path = parts.path
        if path == "/healthz":
            self._send(200, b"ok", "text/plain; charset=utf-8")
            return
        if path in ("/", "/index.html"):
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            return
        if not path.startswith("/api/"):
            self.send_error(404)
            return
        user = self._current_user()
        if user is None:
            self._send_json(401, {"error": "請先登入"})
            return
        if path == "/api/me":
            self._send_json(200, {"user": user})
            return
        if path == "/api/summary":
            conn = db.connect(accounts.user_paths(user).db)
            try:
                data = db.summary(conn)
            finally:
                conn.close()
            data["labels"] = parsers.labels()
            self._send_json(200, data)
            return
        if path == "/api/gmail/status":
            try:
                data = imap.status(secrets_file.load(accounts.user_paths(user).secrets))
                if data is None:
                    data = {"state": "missing", "email": None, "method": "imap"}
            except Exception:
                data = {"state": "expired", "email": None}
            self._send_json(200, data)
            return
        self.send_error(404)

    def _read_post_body(self):
        host = self._local_host()
        if not host:
            self._send_json(403, {"error": "只接受來自本機的要求"})
            return None
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{host}":
            self._send_json(403, {"error": "不接受跨來源的要求"})
            return None
        ctype = self.headers.get("Content-Type", "")
        if not ctype.startswith("application/json"):
            self._send_json(415, {"error": "Content-Type 必須是 application/json"})
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send_json(400, {"error": "Content-Length 無效"})
            return None
        if length < 0:
            self._send_json(400, {"error": "Content-Length 無效"})
            return None
        if length > 4096:
            self._send_json(413, {"error": "請求內容過大"})
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "請求內容不是有效的 JSON"})
            return None
        if not isinstance(data, dict):
            self._send_json(400, {"error": "請求內容格式錯誤"})
            return None
        return data

    def do_POST(self):
        path = urlsplit(self.path).path
        data = self._read_post_body()
        if data is None:
            return
        if path == "/api/register":
            username = str(data.get("username") or "")
            password = str(data.get("password") or "")
            try:
                accounts.register(username, password)
            except accounts.AccountError as e:
                self._send_json(e.status, {"error": str(e)})
                return
            except (OSError, ValueError) as e:
                self._send_json(500, {"error": f"無法建立帳號：{type(e).__name__}"})
                return
            self._send_session(200, username)
            return
        if path == "/api/login":
            username = str(data.get("username") or "")
            password = str(data.get("password") or "")
            if not accounts.authenticate(username, password):
                time.sleep(1)
                self._send_json(401, {"error": "帳號或密碼錯誤"})
                return
            self._send_session(200, username)
            return
        if path == "/api/logout":
            auth.drop(self._session_token())
            self._send_json(
                200,
                {},
                {"Set-Cookie": self._cookie_header("", 0)},
            )
            return
        if path not in ("/api/gmail/imap", "/api/gmail/disconnect"):
            self.send_error(404)
            return
        user = self._current_user()
        if user is None:
            self._send_json(401, {"error": "請先登入"})
            return
        secrets_path = accounts.user_paths(user).secrets
        if path == "/api/gmail/disconnect":
            try:
                secrets_file.update({"GMAIL_ADDRESS": None, "GMAIL_APP_PASSWORD": None}, secrets_path)
            except OSError as e:
                self._send_json(500, {"error": f"無法寫入設定檔：{type(e).__name__}"})
                return
            self._send_json(200, {"state": "missing", "email": None, "method": "imap"})
            return
        email = str(data.get("email") or "").strip()
        password = "".join(str(data.get("password") or "").split())
        if "@" not in email or not password:
            self._send_json(400, {"error": "請輸入有效的 Gmail 地址與應用程式密碼"})
            return
        err = imap.verify(email, password)
        if err:
            self._send_json(400, {"error": err})
            return
        try:
            secrets_file.update({"GMAIL_ADDRESS": email, "GMAIL_APP_PASSWORD": password}, secrets_path)
        except OSError as e:
            self._send_json(500, {"error": f"無法寫入設定檔：{type(e).__name__}"})
            return
        self._send_json(200, {"state": "ok", "email": email, "method": "imap"})

    def log_message(self, format, *args):
        pass


def due(conn, now=None):
    now = now or datetime.now()
    cut = now.replace(hour=18, minute=0, second=0, microsecond=0)
    if now < cut:
        cut -= timedelta(days=1)
    last = conn.execute("SELECT MAX(fetched_at) FROM quotes").fetchone()[0]
    return last is None or datetime.fromisoformat(last) < cut


def refresh_loop():
    while True:
        for name in accounts.list_users():
            try:
                conn = db.connect(accounts.user_paths(name).db)
                if due(conn):
                    quotes.refresh(conn)
                conn.close()
            except Exception:
                pass
        time.sleep(1800)


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8780
    host = os.environ.get("ASSET_TRACKER_HOST", "127.0.0.1")
    threading.Thread(target=refresh_loop, daemon=True).start()
    print(f"http://{host}:{port}  （預設只綁本機，Ctrl+C 結束）", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
