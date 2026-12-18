import sys
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

import accounts
import paths
import secrets_file
from store import runner


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_root = tmp_path / "db"
    inbox = tmp_path / "inbox"
    config = tmp_path / "config"
    monkeypatch.setattr(paths, "DB", db_root / "assets.db")
    monkeypatch.setattr(paths, "INBOX", inbox)
    monkeypatch.setattr(paths, "CONFIG", config)
    monkeypatch.setattr(accounts, "ITERATIONS", 1000)
    accounts.register("alice", "longenough")
    return SimpleNamespace(tmp_path=tmp_path, db_root=db_root, inbox=inbox, config=config)


@pytest.fixture
def fake_sync(monkeypatch):
    def install(script):
        monkeypatch.setattr(runner, "COMMAND", [sys.executable, "-c", script])

    return install


def test_ready_requires_all_four(env):
    up = accounts.user_paths("alice")
    secrets_file.update(
        {"ID_NUMBER": "A123456789", "BIRTHDAY": "19900101", "GMAIL_ADDRESS": "a@example.com"},
        up.secrets,
    )
    assert not runner.ready("alice")
    secrets_file.update({"GMAIL_APP_PASSWORD": "pw"}, up.secrets)
    assert runner.ready("alice")


def test_run_reports_stages_and_result(env, fake_sync):
    fake_sync('print("@stage fetch");print("@stage ingest");print("@result {\\"new\\": 3, \\"ok\\": 2, \\"failed\\": 1}")')
    assert runner.run("alice")
    s = runner.status("alice")
    assert s["state"] == "idle"
    assert s["last"]["new"] == 3 and s["last"]["ok"] == 2 and s["last"]["failed"] == 1 and s["last"]["error"] is None
    assert accounts.user_paths("alice").stamp.exists()


def test_run_passes_user_paths_in_env(env, fake_sync):
    out = env.tmp_path / "env.txt"
    script = (
        "import os, pathlib\n"
        f"pathlib.Path({str(out)!r}).write_text('\\n'.join(os.environ[k] for k in "
        "('ASSET_TRACKER_DB', 'ASSET_TRACKER_INBOX', 'ASSET_TRACKER_SECRETS')))\n"
        'print("@result {\\"new\\": 0, \\"ok\\": 0, \\"failed\\": 0}")\n'
    )
    fake_sync(script)
    assert runner.run("alice")
    up = accounts.user_paths("alice")
    assert out.read_text().splitlines() == [str(up.db), str(up.inbox), str(up.secrets)]


def test_unauthorized_does_not_stamp(env, fake_sync):
    fake_sync('import sys;sys.exit("尚未授權：x")')
    runner.run("alice")
    assert not accounts.user_paths("alice").stamp.exists()


def test_crashed_sync_releases_and_reports_error(env, fake_sync):
    fake_sync('print("@stage fetch");raise SystemExit(3)')
    runner.run("alice")
    s = runner.status("alice")
    assert s["state"] == "idle" and s["last"]["error"]
    fake_sync('print("@result {\\"new\\": 0, \\"ok\\": 0, \\"failed\\": 0}")')
    assert runner.run("alice")


def test_start_does_not_double_run(env, fake_sync):
    fake_sync('import time;time.sleep(0.5);print("@result {\\"new\\": 0, \\"ok\\": 0, \\"failed\\": 0}")')
    assert runner.start("alice")
    assert not runner.start("alice")
    assert runner.status("alice")["state"] == "running"
    deadline = time.monotonic() + 5
    while runner.status("alice")["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
    assert runner.status("alice")["state"] == "idle"


def test_due_uses_per_user_stamp(env):
    assert runner.due("alice", 19)
    now = datetime(2026, 12, 18, 20, 0)
    accounts.user_paths("alice").stamp.write_text(datetime(2026, 12, 18, 19, 30).isoformat())
    assert not runner.due("alice", 19, now=now)


def test_ingest_cli_requires_user_once_accounts_exist(env, monkeypatch):
    from store import ingest

    monkeypatch.setattr(sys, "argv", ["ingest"])
    with pytest.raises(SystemExit) as e:
        ingest.main()
    assert "--user" in str(e.value)
    monkeypatch.setattr(sys, "argv", ["ingest", "--user", "nobody"])
    with pytest.raises(SystemExit) as e:
        ingest.main()
    assert "nobody" in str(e.value)
    assert not (env.db_root / "assets.db").exists()


def _wait(pred, timeout=5):
    deadline = time.monotonic() + timeout
    while not pred() and time.monotonic() < deadline:
        time.sleep(0.02)
    return pred()


def test_stage_visible_while_running_and_run_refuses_overlap(env, fake_sync, tmp_path):
    go = tmp_path / "go"
    fake_sync(
        "import os,time,sys\n"
        'print("@stage ingest", flush=True)\n'
        f"while not os.path.exists({str(go)!r}): time.sleep(0.02)\n"
        'print("@result {\\"new\\": 0, \\"ok\\": 0, \\"failed\\": 0}")\n'
    )
    assert runner.start("alice")
    assert _wait(lambda: runner.status("alice")["stage"] == "ingest")
    s = runner.status("alice")
    assert s["state"] == "running" and s["started"]
    assert runner.run("alice") is False
    go.write_text("")
    assert _wait(lambda: runner.status("alice")["state"] == "idle")


def test_due_before_sync_hour_looks_at_yesterday(env):
    accounts.user_paths("alice").stamp.write_text(datetime(2026, 12, 18, 19, 30).isoformat())
    assert not runner.due("alice", 19, now=datetime(2026, 12, 19, 8, 0))
    accounts.user_paths("alice").stamp.write_text(datetime(2026, 12, 18, 18, 30).isoformat())
    assert runner.due("alice", 19, now=datetime(2026, 12, 19, 8, 0))


def test_failed_sync_that_is_not_unauthorized_still_stamps(env, fake_sync):
    fake_sync('print("@result {\\"new\\": 1, \\"ok\\": 0, \\"failed\\": 1}");raise SystemExit(1)')
    runner.run("alice")
    assert accounts.user_paths("alice").stamp.exists()
    assert runner.status("alice")["last"]["failed"] == 1


def test_sync_one_prints_stages_and_result(env, monkeypatch, capsys):
    from store import ingest, quotes, sync

    monkeypatch.setattr(sync, "archive", lambda: 2)
    monkeypatch.setattr(sync.db, "connect", lambda *a: _mem())
    monkeypatch.setattr(ingest, "run", lambda conn, inbox, secrets: {"入庫": 1, "失敗": 1, "有警告，未入庫": 1})
    monkeypatch.setattr(ingest, "load_secrets", lambda: {})
    monkeypatch.setattr(quotes, "refresh", lambda conn: (0, []))
    sync.one()
    out = capsys.readouterr().out.splitlines()
    assert [l for l in out if l.startswith("@stage")] == ["@stage fetch", "@stage ingest", "@stage quotes"]
    assert out[-1] == '@result {"new": 2, "ok": 1, "failed": 2}'


def _mem():
    import sqlite3

    from store import db

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    return conn


def test_sync_main_modes(env, monkeypatch):
    from store import sync

    accounts.register("bob", "longenough")
    secrets_file.update({k: "x" for k in runner.REQUIRED}, accounts.user_paths("bob").secrets)
    ran = []
    monkeypatch.setattr(runner, "run", lambda n: ran.append(n) or True)
    monkeypatch.setattr(sys, "argv", ["sync"])
    sync.main()
    assert ran == ["bob"]
    monkeypatch.setattr(sys, "argv", ["sync", "--user", "alice"])
    sync.main()
    assert ran == ["bob", "alice"]
    monkeypatch.setattr(sys, "argv", ["sync", "--user", "nobody"])
    with pytest.raises(SystemExit):
        sync.main()


def test_ingest_cli_user_uses_account_paths(env, monkeypatch):
    from store import ingest

    up = accounts.user_paths("alice")
    (up.inbox / "bank").mkdir(parents=True)
    (up.inbox / "bank" / "a.pdf").write_bytes(b"fake")
    seen = {}

    def fake_run(conn, inbox, secrets, rebuild=False):
        seen.update(inbox=inbox, rebuild=rebuild)
        return {}

    monkeypatch.setattr(ingest, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["ingest", "--user", "alice", "--rebuild"])
    with pytest.raises(SystemExit):
        ingest.main()
    assert seen == {"inbox": up.inbox, "rebuild": True}
    assert up.db.exists() and not (env.db_root / "assets.db").exists()


def test_tick_runs_only_ready_and_due(env, monkeypatch):
    from store import daemon

    accounts.register("bob", "longenough")
    secrets_file.update({k: "x" for k in runner.REQUIRED}, accounts.user_paths("alice").secrets)
    ran = []
    monkeypatch.setattr(runner, "run", lambda n: ran.append(n) or True)
    assert daemon.tick() == ["alice"] and ran == ["alice"]
    accounts.user_paths("alice").stamp.write_text(datetime.now().isoformat())
    assert daemon.tick(datetime.now()) == []
