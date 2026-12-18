import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from typing import Any

import accounts
import secrets_file

REQUIRED = ("ID_NUMBER", "BIRTHDAY", "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD")
COMMAND = [sys.executable, "-m", "store.sync", "--one"]

_META = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}
_STATUS: dict[str, dict[str, object]] = {}


def _lock_for(name: str) -> threading.Lock:
    with _META:
        lock = _LOCKS.get(name)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[name] = lock
        return lock


def _entry(name: str) -> dict[str, object]:
    entry = _STATUS.get(name)
    if entry is None:
        entry = {"state": "idle", "stage": None, "started": None, "last": None}
        _STATUS[name] = entry
    return entry


def ready(name: str) -> bool:
    secrets = secrets_file.load(accounts.user_paths(name).secrets)
    return all(str(secrets.get(k) or "").strip() for k in REQUIRED)


def due(name: str, hour: int, now: datetime | None = None) -> bool:
    try:
        last: datetime | None = datetime.fromisoformat(accounts.user_paths(name).stamp.read_text().strip())
    except (OSError, ValueError):
        last = None
    now = now or datetime.now()
    cut = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if now < cut:
        cut -= timedelta(days=1)
    return last is None or last < cut


def _num(value: object) -> int:
    return int(value) if isinstance(value, (int, float, str)) else 0


def run(name: str) -> bool:
    lock = _lock_for(name)
    if not lock.acquire(blocking=False):
        return False
    try:
        with _META:
            entry = _entry(name)
            if entry["state"] != "running":
                entry["state"] = "running"
                entry["stage"] = None
                entry["started"] = datetime.now().isoformat(timespec="seconds")
        up = accounts.user_paths(name)
        env = os.environ.copy()
        env.update(
            {
                "ASSET_TRACKER_DB": str(up.db),
                "ASSET_TRACKER_INBOX": str(up.inbox),
                "ASSET_TRACKER_SECRETS": str(up.secrets),
            }
        )
        tail: list[str] = []
        result: dict[str, object] | None = None
        unauthorized = False
        with subprocess.Popen(
            COMMAND, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env
        ) as proc:
            assert proc.stdout is not None
            try:
                for raw in proc.stdout:
                    line = raw.rstrip("\r\n")
                    if "尚未授權" in line:
                        unauthorized = True
                    if line.startswith("@stage "):
                        stage = line[len("@stage ") :].strip()
                        with _META:
                            _entry(name)["stage"] = stage if stage in ("fetch", "ingest", "quotes") else None
                    elif line.startswith("@result "):
                        try:
                            parsed = json.loads(line[len("@result ") :])
                        except ValueError:
                            parsed = None
                        if isinstance(parsed, dict):
                            result = parsed
                        else:
                            tail.append(line)
                            tail = tail[-6:]
                    else:
                        tail.append(line)
                        tail = tail[-6:]
            except BaseException:
                proc.kill()
                raise
            code = proc.wait()
        for line in tail:
            print(f"[{name}] {line}", flush=True)
        finished = datetime.now().isoformat(timespec="seconds")
        if result is not None:
            last: dict[str, object] = {
                "finished": finished,
                "new": _num(result.get("new", 0)),
                "ok": _num(result.get("ok", 0)),
                "failed": _num(result.get("failed", 0)),
                "error": None,
            }
        else:
            last = {
                "finished": finished,
                "new": 0,
                "ok": 0,
                "failed": 0,
                "error": tail[-1] if tail else f"exit {code}",
            }
        if not (code != 0 and unauthorized):
            up.stamp.parent.mkdir(parents=True, exist_ok=True)
            up.stamp.write_text(finished)
        with _META:
            entry = _entry(name)
            entry["state"] = "idle"
            entry["stage"] = None
            entry["started"] = None
            entry["last"] = last
        return True
    except BaseException:
        with _META:
            entry = _entry(name)
            entry["state"] = "idle"
            entry["stage"] = None
            entry["started"] = None
        raise
    finally:
        lock.release()


def start(name: str) -> bool:
    lock = _lock_for(name)
    with _META:
        entry = _entry(name)
        if entry["state"] == "running" or lock.locked():
            return False
        entry["state"] = "running"
        entry["stage"] = None
        entry["started"] = datetime.now().isoformat(timespec="seconds")
    threading.Thread(target=run, args=(name,), daemon=True).start()
    return True


def status(name: str) -> dict[str, Any]:
    with _META:
        entry = _STATUS.get(name)
        if entry is None:
            return {"state": "idle", "stage": None, "started": None, "last": None}
        last = entry["last"]
        return {
            "state": entry["state"],
            "stage": entry["stage"],
            "started": entry["started"],
            "last": dict(last) if isinstance(last, dict) else None,
        }
