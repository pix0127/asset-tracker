import secrets
import threading
import time

import accounts

COOKIE = "at_session"
MAX_AGE = 30 * 86400

_LOCK = threading.Lock()
_SESSIONS: dict[str, tuple[str, float]] = {}


def create(name: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _LOCK:
        for t in [t for t, (_, exp) in _SESSIONS.items() if exp <= now]:
            del _SESSIONS[t]
        _SESSIONS[token] = (name, now + MAX_AGE)
    return token


def lookup(token: str | None) -> str | None:
    if not token:
        return None
    with _LOCK:
        entry = _SESSIONS.get(token)
        if entry is None:
            return None
        name, expires = entry
        if time.time() >= expires:
            del _SESSIONS[token]
            return None
    if name not in accounts.list_users():
        return None
    return name


def drop(token: str | None) -> None:
    if not token:
        return
    with _LOCK:
        _SESSIONS.pop(token, None)
