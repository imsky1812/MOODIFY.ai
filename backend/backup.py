"""Keeps the database alive on hosts that wipe their disk on every restart.

SQLite runs on the local disk. Snapshots go to BACKUP_DIR, which should be a
private, persistent folder such as an attached Hugging Face Storage Bucket. The
live database can't sit there itself: SQLite needs file locking that mounted
object storage doesn't promise.
"""
import filecmp
import os
import shutil
import sqlite3
import threading
import time

INTERVAL = 30  # seconds between checks; a crash loses at most about this much
KEEP = 2


class Backup:
    def __init__(self, db_path, folder):
        self.db_path = db_path
        self.folder = folder
        self.enabled = bool(folder)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        # A database that ran directly in this folder before snapshots existed
        self._legacy = os.path.join(folder, "moodify.db") if folder else None
        self._saved = None  # fingerprint of the database at the last snapshot
        self._purge = False  # an account was deleted, so old snapshots must go
        if folder and not os.path.isdir(folder):
            self._disable(f"{folder} does not exist. Is the storage attached?")

    def _disable(self, why):
        self.enabled = False
        print(f"[WARN] Backups are OFF: {why}")

    def _snapshots(self):
        """Paths of all snapshots, newest first."""
        names = [n for n in os.listdir(self.folder)
                 if n.startswith("moodify-") and n.endswith(".db")]
        return [os.path.join(self.folder, n) for n in sorted(names, reverse=True)]

    # ---------- restore ----------

    def restore(self):
        """Bring back the newest good snapshot. Call before opening the database."""
        if not self.enabled or os.path.exists(self.db_path):
            return
        try:
            found = self._snapshots()
            if not found and os.path.exists(self._legacy):
                found = [self._legacy]
        except OSError as e:
            return self._disable(f"could not read {self.folder}: {e}")

        local = self.db_path + ".restore"
        for path in found:
            try:
                shutil.copyfile(path, local)
                if path == self._legacy and os.path.exists(path + "-wal"):
                    # Recent writes that SQLite hasn't merged into the main file
                    shutil.copyfile(path + "-wal", local + "-wal")
                if _is_healthy(local):
                    os.replace(local, self.db_path)
                    print(f"[DB] Restored {os.path.basename(path)}")
                    return
            except OSError as e:
                print(f"[WARN] Could not read {os.path.basename(path)}: {e}")
        _remove(local)
        _remove(local + "-wal")
        if found:
            # Carrying on would replace backups that may be recoverable with an
            # empty database.
            self._disable("snapshots exist but none could be restored")

    # ---------- save ----------

    def snapshot(self):
        """Save a copy now. Returns True if it was written."""
        if not self.enabled or not os.path.exists(self.db_path):
            return False
        with self._lock:
            local = self.db_path + ".snapshot"
            try:
                fingerprint = self._fingerprint()
                _remove(local)
                _copy_database(self.db_path, local)
                old = self._snapshots()
                # Names must keep rising even if the clock is wrong
                newest = _number(old[0]) if old else 0
                number = max(int(time.time() * 1000), newest + 1)
                target = os.path.join(self.folder, f"moodify-{number:014d}.db")
                shutil.copyfile(local, target)
                if not filecmp.cmp(local, target, shallow=False):
                    raise OSError("the saved copy does not match")
                for path in old[0 if self._purge else KEEP - 1:]:
                    os.remove(path)
                if self._purge:
                    for end in ("", "-wal", "-shm"):
                        _remove(self._legacy + end)
                self._purge = False
                self._saved = fingerprint
                return True
            except (OSError, sqlite3.Error) as e:
                print(f"[WARN] Backup failed, will retry: {e}")
                return False
            finally:
                _remove(local)

    def snapshot_if_changed(self):
        if self._purge or self._fingerprint() != self._saved:
            self.snapshot()

    def forget_deleted(self):
        """After an account is deleted, drop every snapshot that still has it."""
        self._purge = True  # stays set until a snapshot succeeds
        self.snapshot()

    def _fingerprint(self):
        parts = []
        for path in (self.db_path, self.db_path + "-wal"):
            try:
                st = os.stat(path)
                parts.append((st.st_mtime_ns, st.st_size))
            except FileNotFoundError:
                parts.append(None)
        return tuple(parts)

    # ---------- background ----------

    def start(self):
        if self.enabled:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _run(self):
        while not self._stop.wait(INTERVAL):
            self.snapshot_if_changed()

    def stop(self):
        """Stop the background thread and save anything still unsaved."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
            self.snapshot_if_changed()


def _number(path):
    digits = os.path.basename(path)[len("moodify-"):-len(".db")]
    return int(digits) if digits.isdigit() else 0


def _copy_database(source, target):
    """A consistent copy that leaves out the remains of deleted rows."""
    conn = sqlite3.connect(source)
    try:
        conn.execute("VACUUM INTO ?", (target,))
    finally:
        conn.close()


def _is_healthy(path):
    conn = sqlite3.connect(path)
    try:
        # An empty file is a valid database to SQLite, so look for a real table
        conn.execute("SELECT 1 FROM users LIMIT 1")
        # Merges any -wal file, so that the main file is complete on its own
        conn.execute("PRAGMA journal_mode=DELETE")
        return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
