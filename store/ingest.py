import hashlib
import sys
import tempfile
from pathlib import Path

import pymupdf

import accounts
import parsers
import secrets_file
from paths import INBOX
from tools.redact import password_candidates

from . import db


def load_secrets():
    return secrets_file.load()


def decrypt(path, secrets, tmpdir):
    doc = pymupdf.open(path)
    if doc.needs_pass:
        for _, pw in password_candidates(secrets.get("ID_NUMBER", ""), secrets.get("BIRTHDAY", "")):
            if doc.authenticate(pw):
                break
        else:
            raise ValueError("密碼規則都不符")
    out = Path(tmpdir) / "plain.pdf"
    doc.save(out, encryption=pymupdf.PDF_ENCRYPT_NONE)  # pyright: ignore[reportAttributeAccessIssue]
    return out


def ingest_file(conn, path, secrets):
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    src = f"{path.parent.name}/{path.name}"
    if db.is_done(conn, sha):
        return "已處理"
    found = parsers.pick(path.parent.name, path.name)
    if not found:
        db.log(conn, sha, src, "skipped", db.OUT_OF_SCOPE)
        return "略過"
    if len(found) > 1:
        db.log(conn, sha, src, "error", "多個 parser 符合：" + ", ".join(m.__name__ for m in found))
        return "失敗"
    module = found[0]
    with tempfile.TemporaryDirectory() as tmp:
        try:
            load = getattr(module, "load", None)
            st = load(path, secrets) if load else module.parse(decrypt(path, secrets, tmp))
        except Exception as e:
            db.log(conn, sha, src, "error", f"{type(e).__name__}: {e}")
            return "失敗"
    skip_reason = getattr(module, "skip_reason", None)
    reason = skip_reason(st) if skip_reason else None
    if reason:
        db.log(conn, sha, src, "skipped", reason)
        return "略過"
    if st.warnings:
        db.log(conn, sha, src, "warning", "; ".join(st.warnings))
        return "有警告，未入庫"
    prepare = getattr(module, "prepare", None)
    if prepare:
        prepare(conn, st)
    saver = getattr(db, "save_" + module.SOURCE["save"])
    saver(conn, sha, src, st)
    db.log(conn, sha, src, "ok")
    return "入庫"


def run(conn, inbox: Path, secrets: dict, rebuild: bool = False) -> dict[str, int]:
    exts = parsers.extensions()
    files = sorted((p for p in inbox.glob("*/*") if p.suffix.lower() in exts), key=lambda p: (p.name, p.parent.name))
    if rebuild:
        if not files:
            sys.exit(f"{inbox} 沒有可解析的檔案，不重建（設定 ASSET_TRACKER_INBOX 指向原本的 inbox）")
        conn.execute("DELETE FROM statements")
        conn.execute("DELETE FROM ingest_log")
        conn.commit()
    counts: dict[str, int] = {}
    for path in files:
        r = ingest_file(conn, path, secrets)
        counts[r] = counts.get(r, 0) + 1
        print(f"{r:<8}{path.parent.name}/{path.name[:40]}")
    db.classify(conn)
    print("\n" + "、".join(f"{k} {v}" for k, v in counts.items()))
    return counts


def main():
    args = sys.argv[1:]
    user = None
    if "--user" in args:
        i = args.index("--user")
        if i + 1 >= len(args):
            sys.exit("用法: python -m store.ingest [--rebuild] [--user <帳號>]")
        user = args[i + 1]
    if user is None and accounts.list_users():
        sys.exit("已有帳號，請加 --user <帳號>")
    if user is not None:
        if user not in accounts.list_users():
            sys.exit(f"找不到帳號：{user}")
        up = accounts.user_paths(user)
        secrets = secrets_file.load(up.secrets)
        conn = db.connect(up.db)
        inbox = up.inbox
    else:
        secrets = load_secrets()
        conn = db.connect()
        inbox = INBOX
    run(conn, inbox, secrets, rebuild="--rebuild" in args)
    bad = conn.execute("SELECT source, status, message FROM ingest_log WHERE status IN ('warning','error')").fetchall()
    for b in bad:
        print(f"- [{b['status']}] {b['source']}: {b['message'][:200]}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
