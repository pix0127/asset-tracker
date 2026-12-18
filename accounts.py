import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import paths

NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
RESERVED = {"users", "inbox"}
ITERATIONS = 600_000

_LOCK = threading.Lock()


class AccountError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class UserPaths:
    db: Path
    inbox: Path
    secrets: Path
    stamp: Path


def user_paths(name: str) -> UserPaths:
    db_root = paths.DB.parent
    return UserPaths(
        db=db_root / name / "assets.db",
        inbox=paths.INBOX / name,
        secrets=paths.CONFIG / "users" / name / "secrets.env",
        stamp=db_root / name / "last_sync",
    )


def users_file() -> Path:
    return paths.CONFIG / "users.json"


def _load_users() -> dict[str, dict[str, object]]:
    p = users_file()
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    users = data.get("users") if isinstance(data, dict) else None
    if not isinstance(users, dict):
        raise ValueError(f"{p} 格式錯誤")
    return users


def list_users() -> list[str]:
    return sorted(_load_users().keys())


def _ensure_dir_700(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)
    p.chmod(0o700)


def _write_users(users: dict[str, dict[str, object]]) -> None:
    p = users_file()
    _ensure_dir_700(p.parent)
    text = json.dumps({"users": users}, indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
        p.chmod(0o600)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _hash_password(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def _check_password(password: str) -> None:
    if len(password) < 8:
        raise AccountError(400, "密碼至少需要 8 個字元")


def _migrate_legacy(name: str) -> None:
    inbox_root = paths.INBOX
    if inbox_root.is_dir():
        target = inbox_root / name
        staging = inbox_root / f".migrate-{name}"
        if staging.exists():
            for child in list(staging.iterdir()):
                os.replace(child, inbox_root / child.name)
            staging.rmdir()
        entries = list(inbox_root.iterdir())
        if entries:
            _ensure_dir_700(staging)
            for entry in entries:
                os.replace(entry, staging / entry.name)
            if target.exists():
                _ensure_dir_700(target)
                for child in list(staging.iterdir()):
                    os.replace(child, target / child.name)
                staging.rmdir()
            else:
                os.replace(staging, target)
                target.chmod(0o700)

    db_root = paths.DB.parent
    db_target = db_root / name
    for filename in ("assets.db", "assets.db-wal", "assets.db-shm", "last_sync"):
        src = db_root / filename
        if src.exists():
            _ensure_dir_700(db_target)
            os.replace(src, db_target / filename)

    legacy_secrets = paths.CONFIG / "secrets.env"
    if legacy_secrets.exists():
        target = user_paths(name).secrets
        _ensure_dir_700(target.parent.parent)
        _ensure_dir_700(target.parent)
        os.replace(legacy_secrets, target)


def register(name: str, password: str) -> UserPaths:
    if not NAME_RE.fullmatch(name) or name in RESERVED:
        raise AccountError(400, "帳號名稱只能使用小寫英文字母、數字、底線和連字號，長度 1 到 32")
    _check_password(password)
    with _LOCK:
        users = _load_users()
        if name in users:
            raise AccountError(409, "這個帳號名稱已經被使用")
        if not users:
            _migrate_legacy(name)
        up = user_paths(name)
        _ensure_dir_700(up.db.parent)
        _ensure_dir_700(up.inbox)
        _ensure_dir_700(up.secrets.parent.parent)
        _ensure_dir_700(up.secrets.parent)
        salt = secrets.token_bytes(16)
        iterations = ITERATIONS
        digest = _hash_password(password, salt, iterations)
        users[name] = {
            "salt": salt.hex(),
            "hash": digest.hex(),
            "iterations": iterations,
            "created": datetime.now(timezone.utc).isoformat(),
        }
        _write_users(users)
        return up


def authenticate(name: str, password: str) -> bool:
    record = _load_users().get(name)
    if not isinstance(record, dict):
        return False
    try:
        salt = bytes.fromhex(str(record["salt"]))
        expected = str(record["hash"])
        iterations = int(record["iterations"])  # pyright: ignore[reportArgumentType]
        digest = _hash_password(password, salt, iterations)
    except (KeyError, ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


def set_password(name: str, password: str) -> None:
    with _LOCK:
        users = _load_users()
        record = users.get(name)
        if not isinstance(record, dict):
            raise AccountError(404, "找不到這個帳號")
        _check_password(password)
        salt = secrets.token_bytes(16)
        iterations = ITERATIONS
        digest = _hash_password(password, salt, iterations)
        users[name] = {
            "salt": salt.hex(),
            "hash": digest.hex(),
            "iterations": iterations,
            "created": record.get("created", datetime.now(timezone.utc).isoformat()),
        }
        _write_users(users)
