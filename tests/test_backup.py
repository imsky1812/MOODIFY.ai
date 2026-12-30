"""Data has to survive a host that wipes its disk on every restart."""
import os
import sqlite3

import pytest

import main
from backup import Backup


def make_db(path, *names):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")  # same mode as the app
    conn.execute("CREATE TABLE IF NOT EXISTS users (email TEXT)")
    conn.executemany("INSERT INTO users VALUES (?)", [(n,) for n in names])
    conn.commit()
    return conn  # left open, so recent writes are still only in the -wal file


def users(path):
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute("SELECT email FROM users ORDER BY rowid")]
    finally:
        conn.close()


@pytest.fixture
def place(tmp_path):
    (tmp_path / "bucket").mkdir()
    return tmp_path


def backup(place, disk):
    (place / disk).mkdir(exist_ok=True)
    return Backup(str(place / disk / "app.db"), str(place / "bucket"))


def test_data_comes_back_after_the_disk_is_wiped(place):
    first = backup(place, "disk1")
    conn = make_db(first.db_path, "asha")
    first.snapshot()
    conn.close()

    second = backup(place, "disk2")
    second.restore()
    assert users(second.db_path) == ["asha"]


def test_existing_database_is_never_overwritten(place):
    old = backup(place, "disk1")
    make_db(old.db_path, "old").close()
    old.snapshot()
    live = backup(place, "disk2")
    make_db(live.db_path, "newer").close()
    live.restore()
    assert users(live.db_path) == ["newer"]


@pytest.mark.parametrize("damage", [b"", b"SQLite format 3\x00 cut off"])
def test_damaged_snapshot_falls_back_to_the_one_before(place, damage):
    b = backup(place, "disk1")
    make_db(b.db_path, "asha").close()
    b.snapshot()
    (place / "bucket" / "moodify-99999999999999.db").write_bytes(damage)

    after = backup(place, "disk2")
    after.restore()
    assert users(after.db_path) == ["asha"]


def test_unreadable_backups_are_not_replaced_by_an_empty_database(place):
    bad = place / "bucket" / "moodify-00000000000001.db"
    bad.write_bytes(b"unreadable")
    b = backup(place, "disk1")
    b.restore()
    make_db(b.db_path).close()
    for _ in range(4):
        b.snapshot()
    assert os.listdir(place / "bucket") == [bad.name]


def test_only_recent_snapshots_are_kept(place):
    b = backup(place, "disk1")
    conn = make_db(b.db_path, "asha")
    for i in range(5):
        conn.execute("INSERT INTO users VALUES (?)", (str(i),))
        conn.commit()
        b.snapshot()
    conn.close()
    assert len(os.listdir(place / "bucket")) == 2


def test_nothing_is_written_when_nothing_changed(place):
    b = backup(place, "disk1")
    make_db(b.db_path, "asha").close()
    b.snapshot()
    before = os.listdir(place / "bucket")
    b.snapshot_if_changed()
    assert os.listdir(place / "bucket") == before
    make_db(b.db_path, "ravi").close()
    b.snapshot_if_changed()
    assert os.listdir(place / "bucket") != before


def test_missing_folder_turns_backups_off_without_breaking_the_app(place):
    b = Backup(str(place / "app.db"), str(place / "not-attached"))
    b.restore()
    make_db(b.db_path, "asha").close()
    b.snapshot()
    assert not (place / "not-attached").exists()


def test_deleting_an_account_removes_it_from_every_snapshot(login, place, monkeypatch):
    b = Backup(main.DB_PATH, str(place / "bucket"))
    monkeypatch.setattr(main, "backup", b)
    client = login("leaving@example.test")
    b.snapshot()
    b.snapshot()
    assert client.delete("/api/account").status_code == 200
    files = list((place / "bucket").iterdir())
    assert files and all("leaving@example.test" not in users(f) for f in files)
    assert all(b"leaving@example.test" not in f.read_bytes() for f in files)


# ---------- moving an existing database off the bucket ----------

def old_live_database(place, *names):
    """The live site ran SQLite straight on the bucket, mostly in its -wal file."""
    source = place / "source.db"
    conn = make_db(source, *names)
    for end in ("", "-wal"):
        (place / "bucket" / f"moodify.db{end}").write_bytes((place / f"source.db{end}").read_bytes())
    conn.close()


def test_existing_bucket_database_is_imported_with_its_unmerged_writes(place):
    old_live_database(place, "asha", "ravi")
    b = backup(place, "disk1")
    b.restore()
    assert users(b.db_path) == ["asha", "ravi"]
    b.snapshot()
    assert (place / "bucket" / "moodify.db").exists()  # the original is left alone


def test_snapshots_win_over_the_old_database(place):
    old_live_database(place, "stale")
    b = backup(place, "disk1")
    make_db(b.db_path, "current").close()
    b.snapshot()
    after = backup(place, "disk2")
    after.restore()
    assert users(after.db_path) == ["current"]


def test_unreadable_old_database_turns_backups_off(place):
    (place / "bucket" / "moodify.db").write_bytes(b"unreadable")
    b = backup(place, "disk1")
    b.restore()
    make_db(b.db_path).close()
    assert b.snapshot() is False


def test_deleting_an_account_also_removes_the_old_database(place):
    old_live_database(place, "leaving")
    b = backup(place, "disk1")
    b.restore()
    conn = sqlite3.connect(b.db_path)
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    b.forget_deleted()
    left = list((place / "bucket").iterdir())
    assert len(left) == 1 and b"leaving" not in left[0].read_bytes()
