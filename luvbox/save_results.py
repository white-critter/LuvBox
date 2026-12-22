"""Private, per-library receipts. Keep only identifiers and bounded public facts.

The failures list still has its own 500-row limit. A receipt retains all of
one run's remaining work, including selected posts a stop never reached.
"""
from contextlib import closing, contextmanager
import re
import sqlite3

from . import unsaved
from .activity import _now, _plain
from .file_mutex import file_mutex
from .history import archive_key
from .settings import app_directory

KEEP = 20
WAITING = "waiting"
_REASONS = (WAITING, unsaved.FAILED, unsaved.SIZE)
_ERROR = "저장 결과를 확인할 수 없습니다. 기록 폴더의 권한과 여유 공간을 확인해 주세요."


def _path():
    return app_directory() / "save-results.sqlite3"


def scope(account, output, separate):
    return (*unsaved._scope(account, output), int(bool(separate)))


@contextmanager
def _write():
    try:
        path = _path()
        with unsaved._WRITE_LOCK, file_mutex(path):
            _plain(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(path, timeout=5)) as db, db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE IF NOT EXISTS results (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                           "account TEXT,folder TEXT,separate INTEGER,run INTEGER,stamp TEXT,status TEXT,"
                           "saved INTEGER,skipped INTEGER,failed INTEGER,limited INTEGER,waiting INTEGER)")
                db.execute("CREATE TABLE IF NOT EXISTS outstanding (id INTEGER, tweet TEXT, num INTEGER, "
                           "kind TEXT, reason TEXT,author TEXT, size INTEGER,lim INTEGER,"
                           "PRIMARY KEY(id,tweet,num,kind))")
                db.execute("CREATE TABLE IF NOT EXISTS retry_tail (account TEXT,folder TEXT,separate INTEGER,"
                           "view TEXT, item TEXT, PRIMARY KEY(account,folder,separate,view,item))")
                db.execute("BEGIN IMMEDIATE")
                yield db
    except (OSError, ValueError, sqlite3.Error):
        raise unsaved.UnsavedError(_ERROR) from None


_WHERE = "account=? AND folder=? AND separate=?"


def remember_tail(library, view, keys):
    with _write() as db:
        db.execute("DELETE FROM retry_tail WHERE " + _WHERE + " AND view=?", (*library, view))
        db.executemany("INSERT OR IGNORE INTO retry_tail VALUES(?,?,?,?,?)",
                       ((*library, view, key) for key in keys))


def read_tail(library, view):
    with unsaved._reader(_path()) as db:
        return frozenset(row["item"] for row in unsaved._rows(db,
            "SELECT item FROM retry_tail WHERE " + _WHERE + " AND view=?", (*library, view)))


def _insert(db, result_id, entries):
    db.executemany("INSERT INTO outstanding VALUES(?,?,?,?,?,?,?,?)",
                   ((result_id, *identity, reason, author, size, limit)
                    for identity, (reason, author, size, limit) in entries.items()))


def begin(library, run_id, targets):
    with _write() as db:
        cur = db.execute("INSERT INTO results(account,folder,separate,run,stamp,status,saved,skipped,failed,limited,waiting) "
                         "VALUES(?,?,?,?,?,'running',0,0,0,0,?)", (*library, run_id, _now(), len(targets)))
        result_id = cur.lastrowid
        _insert(db, result_id, {key: (WAITING, "", 0, 0) for key in targets})
        old = db.execute("SELECT id FROM results WHERE " + _WHERE +
                         " ORDER BY id DESC LIMIT -1 OFFSET ?", (*library, KEEP)).fetchall()
        db.executemany("DELETE FROM outstanding WHERE id=?", old)
        db.executemany("DELETE FROM results WHERE id=?", old)
        known = db.execute("SELECT tweet,num,kind FROM outstanding JOIN results USING(id) WHERE " + _WHERE,
                           library).fetchall()
        return result_id, set(known)


def finish(library, result_id, status, saved, skipped, entries, resolved):
    with _write() as db:
        if not db.execute("SELECT 1 FROM results WHERE id=? AND " + _WHERE, (result_id, *library)).fetchone():
            return
        # A later attempt supersedes earlier unresolved entries. Historical
        # totals stay intact, even after every photo has been recovered.
        db.executemany("DELETE FROM outstanding WHERE id IN (SELECT id FROM results WHERE " + _WHERE +
                       ") AND tweet=? AND num=? AND kind=?", ((*library, *k) for k in set(entries) | resolved))
        db.execute("DELETE FROM outstanding WHERE id=?", (result_id,))
        _insert(db, result_id, entries)
        counts = [sum(row[0] == reason for row in entries.values()) for reason in _REASONS]
        db.execute("UPDATE results SET status=?,saved=?,skipped=?,waiting=?,failed=?,limited=? WHERE id=?",
                   (status, saved, skipped, *counts, result_id))


def forget(library, result_id):
    with _write() as db:
        if db.execute("DELETE FROM results WHERE id=? AND " + _WHERE,
                      (result_id, *library)).rowcount:
            db.execute("DELETE FROM outstanding WHERE id=?", (result_id,))


def kept_runs(library):
    with unsaved._reader(_path()) as db:
        return {r["run"] for r in unsaved._rows(db, "SELECT run FROM results WHERE " + _WHERE, library)}


def read(library, result_id=0, run_id=0):
    with unsaved._reader(_path()) as db:
        runs = unsaved._rows(db, "SELECT id,run,stamp,status,saved,skipped,failed,limited,waiting FROM results WHERE " +
                             _WHERE + " ORDER BY id DESC LIMIT ?", (*library, KEEP))
        picked = next((r for r in runs if (not result_id or r["id"] == result_id)
                       and (not run_id or r["run"] == run_id)), None)
        rows = unsaved._rows(db, "SELECT * FROM outstanding WHERE id=? ORDER BY rowid", (picked["id"],)) if picked else []
    return runs, picked, rows


def available(rows, store, limit, *, ignored=None):
    """Recheck every identity, even for an interrupted run with a stale receipt."""
    if ignored is None:
        ignored = store.ignored_media() if store else set()
    existing = {(r["tweet"], r["num"], r["kind"]) for r in rows
                if store and store.has_media_record((r["tweet"], r["num"], r["kind"]))}
    unavailable = existing - set(store._lost_targets(list(existing))) if existing else set()
    result = []
    for row in rows:
        identity = (row["tweet"], row["num"], row["kind"])
        if (identity in ignored or row["reason"] not in _REASONS or not isinstance(identity[0], str)
                or not re.fullmatch(r"[0-9]{1,20}", identity[0]) or type(identity[1]) is not int
                or not 1 <= identity[1] <= 10000 or identity[2] not in ("photo", "video", "animated_gif")):
            continue
        if identity in unavailable:
            continue
        allowed = row["reason"] != unsaved.SIZE or not limit or (
            row["lim"] > 0 and limit > row["lim"] and row["size"] <= limit * 1048576)
        result.append(dict(key=archive_key(*identity), author=row["author"], reason=row["reason"], kind=row["kind"],
                           eligible=allowed, size=row["size"], tweet=row["tweet"], number=row["num"]))
    return result
