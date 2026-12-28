"""Private, per-library receipts. Keep only identifiers and bounded public facts.

The failures list still has its own 500-row limit. A receipt retains all of
one run's remaining work, including selected posts a stop never reached.
"""
from contextlib import closing, contextmanager
from datetime import datetime
import re
import sqlite3

from . import unsaved
from .activity import _now, _plain
from .file_mutex import file_mutex
from .history import _MODE_LIST, _SAME_TEXT, archive_key
from .settings import app_directory

KEEP = 20
WAITING = "waiting"
INCOMPLETE = "incomplete"
INTERRUPTED = (INCOMPLETE, "rate", "login")
_REASONS = (WAITING, unsaved.FAILED, unsaved.SIZE, *INTERRUPTED)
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
                db.execute("CREATE INDEX IF NOT EXISTS recent ON results(account,folder,separate,id)")
                db.execute("CREATE TABLE IF NOT EXISTS carried (account TEXT,folder TEXT,separate INTEGER,"
                           "id INTEGER,tweet TEXT,num INTEGER,kind TEXT,reason TEXT,author TEXT,size INTEGER,lim INTEGER,"
                           "PRIMARY KEY(account,folder,separate,tweet,num,kind))")
                # 1.17–2.0 stored only photos. The existing key already includes the
                # media type. Keep the table and read old receipts without guessing.
                db.execute("CREATE TABLE IF NOT EXISTS saved_photos (id INTEGER,mode TEXT,tweet TEXT,num INTEGER,"
                           "kind TEXT,PRIMARY KEY(id,mode,tweet,num,kind))")
                db.execute("CREATE TABLE IF NOT EXISTS details (id INTEGER PRIMARY KEY,incomplete INTEGER,recovered INTEGER)")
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


def _take_over(db, library, identities):
    # A newer attempt owns these identities as soon as it starts. A crash
    # cannot leave an older failure actionable along with the unfinished retry.
    if not identities:
        return
    db.executemany("DELETE FROM outstanding WHERE id IN (SELECT id FROM results WHERE " + _WHERE +
                   ") AND tweet=? AND num=? AND kind=?", ((*library, *k) for k in identities))
    db.executemany("DELETE FROM carried WHERE " + _WHERE + " AND tweet=? AND num=? AND kind=?",
                   ((*library, *k) for k in identities))


def _remove_receipt(db, result_id):
    for table in ("outstanding", "saved_photos", "details", "results"):
        db.execute(f"DELETE FROM {table} WHERE id=?", (result_id,))


def begin(library, run_id, targets):
    with _write() as db:
        cur = db.execute("INSERT INTO results(account,folder,separate,run,stamp,status,saved,skipped,failed,limited,waiting) "
                         "VALUES(?,?,?,?,?,'running',0,0,0,0,?)", (*library, run_id, _now(), len(targets)))
        result_id = cur.lastrowid
        entries = {key: (WAITING, "", 0, 0) for key in targets}
        _take_over(db, library, entries)
        _insert(db, result_id, entries)
        old = db.execute("SELECT id FROM results WHERE " + _WHERE +
                         " ORDER BY id DESC LIMIT -1 OFFSET ?", (*library, KEEP)).fetchall()
        for (expired,) in reversed(old):
            # Only remaining work survives the 20-receipt window. Keep the
            # original id so a stale selection never targets a replacement.
            db.execute("INSERT OR REPLACE INTO carried SELECT ?,?,?,o.* FROM outstanding o WHERE o.id=?",
                       (*library, expired))
            _remove_receipt(db, expired)
        known = db.execute("SELECT tweet,num,kind FROM outstanding JOIN results USING(id) WHERE " + _WHERE +
                           " UNION ALL SELECT tweet,num,kind FROM carried WHERE " + _WHERE, library * 2)
        return result_id, set(known)


def finish(library, result_id, status, saved, skipped, entries, resolved, *, media=()):
    with _write() as db:
        current = db.execute("SELECT stamp FROM results WHERE id=? AND status='running' AND " + _WHERE,
                             (result_id, *library)).fetchone()
        if not current:
            return
        _take_over(db, library, set(entries) | resolved)
        db.execute("DELETE FROM outstanding WHERE id=?", (result_id,))
        _insert(db, result_id, entries)
        counts = [sum(row[0] == reason for row in entries.values()) for reason in _REASONS]
        db.execute("UPDATE results SET status=?,saved=?,skipped=?,waiting=?,failed=?,limited=? WHERE id=?",
                   (status, saved, skipped, *counts[:3], result_id))
        db.execute("INSERT OR REPLACE INTO details VALUES(?,?,0)", (result_id, sum(counts[3:])))
        db.executemany("INSERT OR IGNORE INTO saved_photos VALUES(?,?,?,?,?)",
                       ((result_id, *key) for key in media))
        # The shortcut after a manual save must never open a different, newer run.
        return {"id": result_id, "stamp": current[0]} if media else None


def recover(library, store):
    """Only call while holding the account lock, with no save in progress."""
    with unsaved._reader(_path()) as db:
        stale = unsaved._rows(db, "SELECT id,run,stamp FROM results WHERE status='running' AND " + _WHERE, library)
    if not stale:
        return
    with _write() as db:
        for row in stale:
            # Only accept a run started together with the receipt. Numeric run
            # ids can repeat after rebuilding a lost catalog.
            actual = store._db.execute(
                "SELECT status,saved,skipped FROM runs WHERE id=? AND "
                "ABS(julianday(started_at)-julianday(?)) < 1.0/1440", (row["run"], row["stamp"])).fetchone()
            status, saved, skipped = tuple(actual) if actual else ("interrupted", 0, 0)
            if status == "running":
                status = "interrupted"
            result_id = row["id"]
            if not db.execute("UPDATE results SET status=?,saved=?,skipped=?,waiting=0 "
                              "WHERE id=? AND status='running' AND " + _WHERE,
                              (status, saved, skipped, result_id, *library)).rowcount:
                continue
            # A 1.16 retry that stopped before finish() may still have an
            # older failure for the same file. It must not reappear when this
            # receipt expires, is dismissed, or is deleted by the user.
            overlap = " AND (tweet,num,kind) IN (SELECT tweet,num,kind FROM outstanding WHERE id=?)"
            db.execute("DELETE FROM outstanding WHERE id IN (SELECT id FROM results WHERE " + _WHERE +
                       " AND id<?)" + overlap, (*library, result_id, result_id))
            db.execute("DELETE FROM carried WHERE " + _WHERE + " AND id<?" + overlap,
                       (*library, result_id, result_id))
            count = db.execute("UPDATE outstanding SET reason=? WHERE id=? AND reason=?",
                               (INCOMPLETE, result_id, WAITING)).rowcount
            db.execute("INSERT OR REPLACE INTO details VALUES(?,?,1)", (result_id, count))


def forget(library, result_id):
    with _write() as db:
        if db.execute("SELECT 1 FROM results WHERE id=? AND status!='running' AND " + _WHERE,
                      (result_id, *library)).fetchone():
            _remove_receipt(db, result_id)


def dismiss(library, selected):
    """Forget exactly these outstanding entries. No file or exclusion changes."""
    with _write() as db:
        params = [(*library, mark, *k) for k, mark in selected.items()]
        where = " AND id=? AND tweet=? AND num=? AND kind=?"
        db.executemany("DELETE FROM outstanding WHERE id IN (SELECT id FROM results WHERE " + _WHERE +
                       " AND status!='running')" + where, params)
        db.executemany("DELETE FROM carried WHERE " + _WHERE + where, params)
        return db.total_changes


def resolve(library, identities):
    with _write() as db:
        _take_over(db, library, identities)


def media_filter(db, library, receipt):
    """Join a result to a single read-only gallery connection, never to a writer."""
    try:
        path = _path()
        with unsaved._WRITE_LOCK, file_mutex(path):
            _plain(path)
            if not path.is_file():
                return "0", ()
            if not db.execute("PRAGMA query_only").fetchone()[0]:
                raise unsaved.UnsavedError(_ERROR)
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("ATTACH DATABASE ? AS receipts", (path.as_uri() + "?mode=ro",))
            tables = db.execute("SELECT COUNT(*) FROM receipts.sqlite_schema "
                                "WHERE type='table' AND name IN ('saved_photos','results')").fetchone()[0]
            if tables != 2:
                return "0", ()
            versioned = any(row[1] == "photo_stamp" for row in db.execute("PRAGMA main.table_info(media)"))
    except (OSError, ValueError, sqlite3.Error):
        raise unsaved.UnsavedError(_ERROR) from None
    # Keep the original membership. Another layout may now represent that
    # exact file, either at the same path or after a verified rename. A
    # matching post and attachment alone would also pick up separate copies.
    match = f"m.folder_mode=src.folder_mode OR (src.path!='' AND m.path=src.path{_SAME_TEXT})"
    if versioned:
        match += (
            " OR (src.path='' AND src.last_path!='' AND src.missing_since!='' AND src.photo_stamp!='' "
            "AND m.path!='' AND m.photo_stamp=src.photo_stamp AND NOT EXISTS ("
            f"SELECT 1 FROM main.media other WHERE other.folder_mode IN {_MODE_LIST} "
            "AND other.tweet_id=src.tweet_id AND other.num=src.num AND other.media_type=src.media_type "
            f"AND other.photo_stamp=src.photo_stamp AND other.path!='' AND other.path!=m.path{_SAME_TEXT}))"
        )
    # Start with this receipt even in a very large library. Enforce scope
    # on every page, including duplicate selection. Old catalogs stay read-only.
    return ("media.rowid IN (SELECT m.rowid FROM receipts.results r CROSS JOIN receipts.saved_photos p "
            "CROSS JOIN main.media src CROSS JOIN main.media m "
            "WHERE r.id=? AND r.account=? AND r.folder=? AND r.separate=? AND p.id=r.id "
            "AND p.kind IN ('photo','video','animated_gif') "
            "AND src.folder_mode=p.mode AND src.tweet_id=p.tweet AND src.num=p.num AND src.media_type=p.kind "
            f"AND m.folder_mode IN {_MODE_LIST} AND m.tweet_id=p.tweet AND m.num=p.num AND m.media_type=p.kind "
            f"AND ({match}))", (receipt, *library))


def saved_items(library, receipt):
    with unsaved._reader(_path()) as db:
        rows = unsaved._rows(db, "SELECT mode,tweet,num,kind FROM saved_photos JOIN results USING(id) "
                             "WHERE id=? AND " + _WHERE, (receipt, *library))
        return {(r["mode"], r["tweet"], r["num"], r["kind"]) for r in rows}


def remaining(library):
    with unsaved._reader(_path()) as db:
        rows = unsaved._rows(db, "SELECT id,tweet,num,kind,reason,author,size,lim FROM carried WHERE " +
                             _WHERE + " ORDER BY id,rowid", library)
        rows.extend(unsaved._rows(db, "SELECT o.*,r.status FROM outstanding o JOIN results r USING(id) WHERE "
                                   + _WHERE + " ORDER BY id,o.rowid", library))
    # Older versions could leave duplicates after interruption. Last attempt
    # wins. Untouched work goes first, followed by the oldest failures.
    current = {(r["tweet"], r["num"], r["kind"]): r for r in rows}
    return sorted((r for r in current.values() if r.get("status") != "running"),
                  key=lambda r: (r["reason"] != WAITING, r["id"]))


def kept_runs(library):
    with unsaved._reader(_path()) as db:
        rows = unsaved._rows(db, "SELECT id,run,stamp FROM results WHERE " + _WHERE, library)
    indexed = {}
    for row in rows:
        indexed.setdefault(row["run"], []).append(row)
    return indexed


def matching_result(indexed, outcome):
    """Run numbers can restart after a catalog is rebuilt. Bind to one exact receipt."""
    matches = indexed.get(outcome.get("history_run_id"), ())
    if not matches:
        return 0
    try:
        start = datetime.fromisoformat(outcome["started_at"])
        end = datetime.fromisoformat(outcome["finished_at"])
        # Scheduled outcomes have whole-second precision.
        if not end.microsecond:
            end = end.replace(microsecond=999999)
        found = [row["id"] for row in matches if start <= datetime.fromisoformat(row["stamp"]) <= end]
    except (KeyError, TypeError, ValueError, OverflowError):
        return 0
    return found[0] if len(found) == 1 else 0


def read(library, result_id=0, run_id=0):
    with unsaved._reader(_path()) as db:
        runs = unsaved._rows(db, "SELECT id,run,stamp,status,saved,skipped,failed,limited,waiting FROM results WHERE " +
                             _WHERE + " ORDER BY id DESC LIMIT ?", (*library, KEEP))
        extra = {r["id"]: r for r in unsaved._rows(db, "SELECT details.* FROM details JOIN results USING(id) "
                                                     "WHERE " + _WHERE, library)}
        for row in runs:
            row.update(extra.get(row["id"], {"incomplete": 0, "recovered": 0}))
        picked = next((r for r in runs if (not result_id or r["id"] == result_id)
                       and (not run_id or r["run"] == run_id)), None)
        rows = unsaved._rows(db, "SELECT * FROM outstanding WHERE id=? ORDER BY rowid", (picked["id"],)) if picked else []
        if picked:
            counts = {r["kind"]: r["n"] for r in unsaved._rows(
                db, "SELECT kind,COUNT(*) AS n FROM saved_photos WHERE id=? GROUP BY kind", (picked["id"],))
                if r["kind"] in ("photo", "video", "animated_gif")}
            picked["media_counts"] = counts
            picked["media_count"] = sum(counts.values())
    return runs, picked, rows


def unavailable(identities, store, *, ignored=None, cancelled=None, display=False):
    """A known media row is retriable only when all its copies really are missing.

    Use a fresh read for every action. Only a display pass shares parent checks,
    and that cache is discarded even on cancellation or a failed stat.
    """
    if not store:
        return set()
    if ignored is None:
        ignored = store.ignored_media()
    existing = []
    for index in range(0, len(identities), 250):
        if cancelled and cancelled():
            return set(identities)
        batch = [key for key in identities[index:index + 250] if key not in ignored]
        if batch:
            existing.extend(store.recorded_in(batch))
    if not existing:
        return ignored
    previous = store._folder_cache
    try:
        store._folder_cache = {} if display else None
        missing = store._lost_targets(existing, cancelled=cancelled)
    finally:
        store._folder_cache = previous
    return ignored | (set(existing) - set(missing))


def failure_rows(account, output, store, *, display=False):
    rows = unsaved.failures(account, output)
    identities = [(r["tweet_id"], r["num"], r["media_type"]) for r in rows]
    blocked = unavailable(identities, store, display=display) if identities else set()
    return {identity: row for identity, row in zip(identities, rows) if identity not in blocked}


def recheck(library, store, view, requested, limit):
    """Under the account and destination locks, after preparation and reconciliation."""
    if view == "missing":
        return set(store._lost_targets(list(requested), versions=requested))
    if view == "excluded":
        current = store._excluded_scope()
        return {k for k, mark in requested.items() if current.get(k) == mark}
    if view == "unsaved":
        rows = failure_rows(library[0], library[1], store)
        return {k for k, r in rows.items() if requested.get(k) == r["last_seen"]
                and unsaved.fits_limit(r["reason"], r["size_bytes"], r["limit_mb"], limit)}
    if view == "result":
        rows = [r for r in remaining(library)
                if requested.get((r["tweet"], r["num"], r["kind"])) == str(r["id"])]
        return {(r["tweet"], r["number"], r["kind"]) for r in available(rows, store, limit, display=False)
                if r["eligible"]}
    return set()


def available(rows, store, limit, *, ignored=None, cancelled=None, display=True, actions=()):
    """Recheck every identity, even for an interrupted run with a stale receipt."""
    identities = [(r["tweet"], r["num"], r["kind"]) for r in rows]
    if actions and display:
        selected = [k for k in identities if k in actions]
        others = [k for k in identities if k not in actions]
        blocked = unavailable(others, store, ignored=ignored, cancelled=cancelled, display=True)
        blocked = blocked | unavailable(selected, store, ignored=ignored, cancelled=cancelled)
    else:
        blocked = unavailable(identities, store, ignored=ignored, cancelled=cancelled, display=display)
    result = []
    for index, row in enumerate(rows):
        if cancelled and index % 250 == 0 and cancelled():
            return []
        identity = (row["tweet"], row["num"], row["kind"])
        if (identity in blocked or row["reason"] not in _REASONS or not isinstance(identity[0], str)
                or not re.fullmatch(r"[0-9]{1,20}", identity[0]) or type(identity[1]) is not int
                or not 1 <= identity[1] <= 10000 or identity[2] not in ("photo", "video", "animated_gif")):
            continue
        allowed = unsaved.fits_limit(row["reason"], row["size"], row["lim"], limit)
        result.append(dict(key=archive_key(*identity), version=str(row.get("id", "")), author=row["author"],
                           reason=row["reason"], kind=row["kind"], eligible=allowed, size=row["size"],
                           tweet=row["tweet"], number=row["num"]))
    return result
