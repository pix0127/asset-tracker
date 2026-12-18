import threading
from types import SimpleNamespace

import pytest

import accounts
import paths
import secrets_file
import web.users as users_cli


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_root = tmp_path / "db"
    inbox = tmp_path / "inbox"
    config = tmp_path / "config"
    monkeypatch.setattr(paths, "DB", db_root / "assets.db")
    monkeypatch.setattr(paths, "INBOX", inbox)
    monkeypatch.setattr(paths, "CONFIG", config)
    monkeypatch.setattr(accounts, "ITERATIONS", 1000)
    return SimpleNamespace(db_root=db_root, inbox=inbox, config=config)


def test_register_and_authenticate(env):
    up = accounts.register("alice", "correct horse")
    assert up.db == env.db_root / "alice" / "assets.db"
    assert up.inbox.is_dir() and up.secrets.parent.is_dir() and up.db.parent.is_dir()
    assert accounts.authenticate("alice", "correct horse")
    assert not accounts.authenticate("alice", "wrong pass")
    assert not accounts.authenticate("nobody", "correct horse")
    assert accounts.users_file().stat().st_mode & 0o777 == 0o600
    for d in (up.inbox, up.secrets.parent, up.db.parent):
        assert d.stat().st_mode & 0o777 == 0o700
    assert "correct horse" not in accounts.users_file().read_text()


@pytest.mark.parametrize("name", ["", "Alice", "a" * 33, "a.b", "../x", "users", "inbox"])
def test_register_rejects_bad_names(env, name):
    with pytest.raises(accounts.AccountError) as e:
        accounts.register(name, "longenough")
    assert e.value.status == 400


def test_register_rejects_short_password_and_duplicate(env):
    with pytest.raises(accounts.AccountError):
        accounts.register("bob", "short")
    accounts.register("bob", "longenough")
    with pytest.raises(accounts.AccountError) as e:
        accounts.register("bob", "longenough")
    assert e.value.status == 409


def test_first_user_adopts_legacy_data(env):
    env.db_root.mkdir(parents=True)
    (env.db_root / "assets.db").write_bytes(b"DB")
    (env.db_root / "assets.db-wal").write_bytes(b"WAL")
    (env.db_root / "last_sync").write_text("2026-01-01\n")
    env.config.mkdir(parents=True)
    (env.config / "secrets.env").write_text("ID_NUMBER=A123456789\n")
    (env.inbox / "esun_card").mkdir(parents=True)
    (env.inbox / "esun_card" / "x.pdf").write_bytes(b"PDF")
    (env.inbox / ".imap_state.json").write_text("{}\n")

    up = accounts.register("alice", "longenough")
    assert up.db.read_bytes() == b"DB"
    assert (up.db.parent / "assets.db-wal").exists() and up.stamp.exists()
    assert (up.inbox / "esun_card" / "x.pdf").exists() and (up.inbox / ".imap_state.json").exists()
    assert secrets_file.load(up.secrets) == {"ID_NUMBER": "A123456789"}
    assert not (env.db_root / "assets.db").exists() and not (env.config / "secrets.env").exists()


def test_second_user_gets_nothing(env):
    accounts.register("alice", "longenough")
    env.db_root.mkdir(parents=True, exist_ok=True)
    (env.db_root / "assets.db").write_bytes(b"OLD")
    up = accounts.register("bob", "longenough")
    assert not up.db.exists() and list(up.inbox.iterdir()) == []
    assert (env.db_root / "assets.db").exists()


def test_migrate_when_name_equals_institution_folder(env):
    (env.inbox / "esun").mkdir(parents=True)
    (env.inbox / "esun" / "x.pdf").write_bytes(b"PDF")
    up = accounts.register("esun", "longenough")
    assert (up.inbox / "esun" / "x.pdf").exists()


def test_concurrent_register_migrates_once(env):
    env.db_root.mkdir(parents=True)
    (env.db_root / "assets.db").write_bytes(b"DB")
    barrier = threading.Barrier(2)
    errors = []

    def worker(name: str) -> None:
        barrier.wait()
        try:
            accounts.register(name, "longenough")
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(n,)) for n in ("alice", "bob")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sum(accounts.user_paths(n).db.exists() for n in ("alice", "bob")) == 1
    assert accounts.list_users() == ["alice", "bob"]


def test_set_password(env):
    accounts.register("alice", "longenough")
    accounts.set_password("alice", "newpassword")
    assert accounts.authenticate("alice", "newpassword")
    with pytest.raises(accounts.AccountError):
        accounts.set_password("nobody", "newpassword")


def test_users_cli_reset(env, monkeypatch):
    accounts.register("alice", "longenough")
    values = iter(["newpassword", "newpassword"])
    monkeypatch.setattr(users_cli.getpass, "getpass", lambda prompt="": next(values))
    assert users_cli.main(["reset", "alice"]) == 0
    assert accounts.authenticate("alice", "newpassword")

    values2 = iter(["anotherpassword", "different"])
    monkeypatch.setattr(users_cli.getpass, "getpass", lambda prompt="": next(values2))
    assert users_cli.main(["reset", "alice"]) == 1

    values3 = iter(["newpassword", "newpassword"])
    monkeypatch.setattr(users_cli.getpass, "getpass", lambda prompt="": next(values3))
    assert users_cli.main(["reset", "nobody"]) == 1
    assert accounts.authenticate("alice", "newpassword")


def test_corrupt_users_file_is_not_treated_as_empty(env):
    accounts.register("alice", "longenough")
    accounts.users_file().write_text("{broken")
    with pytest.raises(ValueError):
        accounts.register("bob", "longenough")


def test_migrate_recovers_leftover_staging(env):
    staging = env.inbox / ".migrate-alice"
    (staging / "esun_card").mkdir(parents=True)
    (staging / "esun_card" / "x.pdf").write_bytes(b"PDF")
    up = accounts.register("alice", "longenough")
    assert (up.inbox / "esun_card" / "x.pdf").exists()
    assert not staging.exists()
