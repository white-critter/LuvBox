"""A folder on this PC opened in the "폴더 정리" tab, and what LuvBox knows about it.

Nothing is written into the folder itself. Every list, hash, star and
"not duplicates" mark of a folder lives in one SQLite file of the app
data folder (``local-folders/<folder key>.sqlite3``), independent of the X
records (``HistoryStore``): a file here is named by its path relative to the
folder (``rel_path``), never by a tweet.

A scan walks the folder (``os.scandir``, no recursion limit) and keeps what it
knew of a file whose size and modification time did not change, including its
hashes. A file that is gone is kept as "present = 0" with its star,
and comes back with it when restored. Links, junctions,
the app's own data and a few system folders are never entered; a file that is
only in the cloud (OneDrive placeholder) is listed but never opened.

Listing a folder does not load the image decoders or the pixel comparison code.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
import threading

from .file_safety import is_link_stat, is_reparse_or_link
from .settings import app_directory
from .user_errors import UserFacingError

PHOTO_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp"})
GIF_SUFFIXES = frozenset({".gif"})
SUFFIXES = PHOTO_SUFFIXES | GIF_SUFFIXES
SKIPPED_FOLDERS = frozenset({".git", ".luvbox", ".xlikesaver", "$recycle.bin", "system volume information"})
ORDERS = {
    "modified": "f.mtime_ns DESC, f.rel_path ASC",
    "name": "f.filename COLLATE NOCASE ASC, f.rel_path ASC",
    "size": "f.filesize DESC, f.rel_path ASC",
}
_DUPLICATE_KEEP_ORDER = "f.favorite DESC, f.filesize DESC, f.rel_path ASC"
_DUPLICATE_GROUPS = (
    "SELECT cluster_id FROM local_files INDEXED BY local_files_cluster "
    "WHERE present=1 AND cluster_id>0 GROUP BY cluster_id HAVING COUNT(*) >= 2"
)
_KOREA = timezone(timedelta(hours=9))
_CLOUD_ATTRIBUTES = 0x00400000 | 0x00040000 | 0x00001000      # recall on access, recall on open, offline
# Name-surrogate reparse points (links, junctions, mount points) name another place. A cloud
# service's own kind (OneDrive, Dropbox) holds the file itself, also once it is downloaded,
# so only the first are links (as recycling._linked decides before a file is moved).
_NAME_SURROGATE = 0x20000000
_ERROR = "폴더 정보를 읽거나 저장하지 못했습니다. LuvBox 기록 폴더의 권한을 확인해 주세요."
_FOLDER_READ_ERROR = "폴더를 끝까지 읽지 못했습니다. 폴더의 연결과 읽기 권한을 확인한 뒤 새로고침해 주세요."
_FOLDER_CHANGED_ERROR = "다른 작업에서 폴더 목록을 바꾸고 있습니다. 잠시 뒤 새로고침해 주세요."
_SCAN_ATTEMPTS = 3
_WRITE_LOCK = threading.RLock()
_WRITE_LOCKS_GUARD = threading.Lock()
_WRITE_LOCKS: dict[str, threading.RLock] = {}


def _write_lock_for(path: Path) -> threading.RLock:
    key = os.path.normcase(os.path.abspath(str(path)))
    with _WRITE_LOCKS_GUARD:
        lock = _WRITE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _WRITE_LOCKS[key] = lock
        return lock


class LocalFolderError(UserFacingError, RuntimeError):
    """A fixed, user-facing message; the cause may name a path."""


def _now() -> str:
    return datetime.now(_KOREA).isoformat(timespec="microseconds")


def _is_link(details) -> bool:
    """A stat result (``lstat`` or a directory entry's) of a link or junction."""
    return is_link_stat(details)


def _linked(path: Path) -> bool:
    try:
        details = path.lstat()
    except FileNotFoundError:
        return False
    return is_reparse_or_link(path, status=details)


def folder_key(root: Path | str) -> str:
    """The database name of a folder: readable, and unique for its full path."""
    from .storage import _output_key

    return _output_key(Path(root))


def check_root(path) -> Path:
    """The folder to open, resolved: an existing folder reached without any link or junction.

    The app's own data folder (and anything inside it) is refused.
    """
    if not isinstance(path, (str, Path)) or not str(path).strip():
        raise LocalFolderError("열 폴더를 골라 주세요.")
    try:
        candidate = Path(str(path).strip()).expanduser()
        if not candidate.is_absolute():
            raise LocalFolderError("폴더의 전체 경로를 골라 주세요.")
        for part in (candidate, *candidate.parents):
            if _linked(part):
                raise LocalFolderError("바로 가기나 다른 폴더로 연결된 폴더는 열 수 없습니다. 실제 폴더를 골라 주세요.")
        root = candidate.resolve(strict=True)
    except LocalFolderError:
        raise
    except (OSError, ValueError, RuntimeError):
        raise LocalFolderError("폴더를 찾을 수 없습니다. 위치를 확인해 주세요.") from None
    try:
        is_dir = root.is_dir()
    except OSError:
        is_dir = False
    if not is_dir:
        raise LocalFolderError("폴더를 골라 주세요.")
    try:
        own = app_directory().resolve()
    except OSError:
        own = None
    if own is not None and (root == own or root.is_relative_to(own)):
        raise LocalFolderError("LuvBox가 기록을 보관하는 폴더는 열 수 없습니다.")
    return root


def store_path(root: Path) -> Path:
    return app_directory() / "local-folders" / f"{folder_key(root)}.sqlite3"


def forget_folder_record(root) -> bool:
    """Delete what LuvBox keeps about a folder (its database in the app data folder).

    The folder and its photos are not touched. A database reached through a
    link or junction, or anything that is not an ordinary file, is left alone.
    Returns whether anything was deleted.
    """
    try:
        path = store_path(Path(root))
        top = app_directory()
    except (OSError, ValueError):
        return False
    try:
        for part in (path.parent, *path.parent.parents):
            if _linked(part):
                return False
            if part == top:
                break
    except OSError:
        return False
    removed = False
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            details = candidate.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return removed
        if _is_link(details) or not stat.S_ISREG(details.st_mode):
            continue
        try:
            os.remove(candidate)
            removed = True
        except OSError:
            return removed
    return removed


def media_type_for(name: str) -> str:
    suffix = os.path.splitext(name)[1].lower()
    if suffix in PHOTO_SUFFIXES:
        return "photo"
    if suffix in GIF_SUFFIXES:
        return "animated_gif"
    return ""


def _scan_entries(entries, check_cancel):
    if check_cancel is None:
        yield from entries
        return
    for index, entry in enumerate(entries):
        if index % 128 == 0:
            check_cancel()
        yield entry


def _executemany_chunked(db, statement: str, rows, check_cancel, chunk: int = 64) -> None:
    if not rows:
        return
    for start in range(0, len(rows), chunk):
        if check_cancel is not None:
            check_cancel()
        db.executemany(statement, rows[start:start + chunk])
    if check_cancel is not None:
        check_cancel()


class LocalFolderStore:
    """One opened folder's database. Every method keeps its own short transaction."""

    def __init__(self, root, *, path: Path | None = None):
        self.root = check_root(root)
        self._tx_lock = threading.RLock()
        self._folder_cache: dict | None = None
        try:
            self.path = Path(path) if path is not None else store_path(self.root)
            self._write_lock = _write_lock_for(self.path)
            top = app_directory()
        except OSError as exc:
            raise LocalFolderError(_ERROR) from exc
        try:
            for part in (self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm"),
                         Path(str(self.path) + "-journal"), *self.path.parents):
                if _linked(part):
                    raise LocalFolderError(_ERROR)
                if part == top:
                    break
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and (not self.path.is_file() or self.path.stat().st_nlink > 1):
                raise LocalFolderError(_ERROR)
            self._db = sqlite3.connect(self.path, timeout=5, check_same_thread=False)
        except LocalFolderError:
            raise
        except (OSError, sqlite3.Error) as exc:
            raise LocalFolderError(_ERROR) from exc
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.execute("PRAGMA synchronous=FULL")
            # The window opens a folder's list for each small edit, often while a worker writes to
            # it: a list already made opens without writing anything, so it waits for no writer.
            if not self._schema_ready():
                # Made once, by one opener at a time: the list, the folder reader and the window
                # often open a new folder's list together, and two of them switching a new database
                # to WAL at once found it locked (the first list of a folder came back empty).
                with self._write_lock, self._tx_lock:
                    if not self._schema_ready():
                        self._db.execute("PRAGMA journal_mode=WAL")
                        with self._db:
                            self._db.execute("BEGIN IMMEDIATE")
                            for statement in _SCHEMA:
                                self._db.execute(statement)
                            self._db.execute("INSERT OR REPLACE INTO local_meta(key, value) VALUES ('root_path', ?)",
                                             (str(self.root),))
                            self._db.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
        except sqlite3.Error as exc:
            self._db.close()
            raise LocalFolderError(_ERROR) from exc

    def _schema_ready(self) -> bool:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version != _SCHEMA_VERSION:
            return False
        # Duplicate queries require this index even if the schema version is current.
        return self._db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name='local_files_cluster'"
        ).fetchone() is not None

    # -- lifecycle ---------------------------------------------------------------------------
    def close(self):
        try:
            self._db.close()
        except sqlite3.Error:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def _read(self, statement, parameters=()) -> list[dict]:
        try:
            with self._tx_lock, closing(self._db.execute(statement, parameters)) as rows:
                return [dict(row) for row in rows]
        except sqlite3.Error as exc:
            raise LocalFolderError(_ERROR) from exc

    def _read_snapshot(self, queries) -> list[list[dict]]:
        """Run multiple SELECT queries against a single consistent WAL snapshot."""
        results = []
        with self._tx_lock:
            started = not self._db.in_transaction
            try:
                if started:
                    self._db.execute("BEGIN DEFERRED")
                for statement, parameters in queries:
                    with closing(self._db.execute(statement, parameters)) as rows:
                        results.append([dict(row) for row in rows])
                if started and self._db.in_transaction:
                    self._db.rollback()
                return results
            except sqlite3.Error as exc:
                if started and self._db.in_transaction:
                    try:
                        self._db.rollback()
                    except sqlite3.Error:
                        pass
                raise LocalFolderError(_ERROR) from exc

    def _write(self):
        store = self

        class _Transaction:
            def __enter__(self):
                store._write_lock.acquire()
                store._tx_lock.acquire()
                try:
                    store._db.execute("BEGIN IMMEDIATE")
                except sqlite3.Error as exc:
                    store._tx_lock.release()
                    store._write_lock.release()
                    raise LocalFolderError(_ERROR) from exc
                return store._db

            def __exit__(self, kind, value, _trace):
                try:
                    if kind is None:
                        store._db.commit()
                    else:
                        store._db.rollback()
                except sqlite3.Error as exc:
                    if kind is None:
                        try:
                            store._db.rollback()
                        except sqlite3.Error:
                            pass
                        raise LocalFolderError(_ERROR) from exc
                finally:
                    store._tx_lock.release()
                    store._write_lock.release()
                if isinstance(value, sqlite3.Error):
                    raise LocalFolderError(_ERROR) from value
                return False

        return _Transaction()

    def meta(self, key, default=""):
        rows = self._read("SELECT value FROM local_meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def _meta_with(self, db, key, default=""):
        if db is None:
            return self.meta(key, default)
        row = db.execute("SELECT value FROM local_meta WHERE key=?", (key,)).fetchone()
        return row[0] if row is not None else default

    def set_meta(self, key, value):
        with self._write() as db:
            db.execute("INSERT OR REPLACE INTO local_meta(key, value) VALUES (?,?)", (key, str(value)))

    # -- the folder -------------------------------------------------------------------------
    def path_of(self, rel_path: str) -> Path | None:
        """The file of a row, only inside the folder and never through a link."""
        if not isinstance(rel_path, str) or not rel_path or rel_path.startswith(("/", "\\")) or ".." in rel_path.split("/"):
            return None
        path = self.root.joinpath(*rel_path.split("/"))
        cache = getattr(self, "_folder_cache", None)
        if cache is None:
            try:
                for part in (path, *path.parents):
                    if part == self.root:
                        break
                    if _linked(part):
                        return None
                if not path.resolve().is_relative_to(self.root):
                    return None
            except (OSError, ValueError):
                return None
            return path
        try:
            parent = path.parent
            safe_parent = cache.get(parent)
            if safe_parent is None:
                safe_parent = True
                for part in (parent, *parent.parents):
                    if part == self.root:
                        break
                    if _linked(part):
                        safe_parent = False
                        break
                if safe_parent and not parent.resolve().is_relative_to(self.root):
                    safe_parent = False
                cache[parent] = safe_parent
            if not safe_parent or _linked(path) or not path.resolve().is_relative_to(self.root):
                return None
        except (OSError, ValueError):
            return None
        return path

    def is_media_path(self, path) -> bool:
        """For ``deletion.kept_copy`` / ``kept_alike``: a regular file inside this folder."""
        try:
            candidate = Path(os.path.abspath(str(path)))
            root_key = os.path.normcase(str(self.root))
            for part in (candidate, *candidate.parents):
                if _linked(part):
                    return False
                if os.path.normcase(str(part)) == root_key:
                    break
            rel = candidate.resolve().relative_to(self.root).as_posix()
        except (OSError, ValueError, TypeError):
            return False
        found = self.path_of(rel)
        return found is not None and found.is_file() and not _linked(found)

    def walk(self, include_subfolders: bool, check_cancel=None):
        """Every photo or GIF under the folder: ``{rel_path: (size, mtime_ns, cloud, media_type, name)}``."""
        try:
            own = app_directory().resolve()
        except OSError:
            own = None
        found = {}
        stack = [(self.root, "")]
        while stack:
            if check_cancel:
                check_cancel()
            folder, rel_prefix = stack.pop()
            try:
                with os.scandir(folder) as entries:
                    for entry in _scan_entries(entries, check_cancel):
                        try:
                            if entry.is_symlink() or entry.is_junction():
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if not include_subfolders or entry.name.lower() in SKIPPED_FOLDERS:
                                    continue
                                path = Path(entry.path)
                                if _is_link(entry.stat(follow_symlinks=False)) or path == own:
                                    continue
                                next_prefix = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
                                stack.append((path, next_prefix))
                                continue
                            kind = media_type_for(entry.name)
                            if not kind or not entry.is_file(follow_symlinks=False):
                                continue
                            info = entry.stat(follow_symlinks=False)
                            if _is_link(info):
                                continue
                            cloud = bool(getattr(info, "st_file_attributes", 0) & _CLOUD_ATTRIBUTES)
                            rel = f"{rel_prefix}/{entry.name}" if rel_prefix else entry.name
                            found[rel] = (int(info.st_size), int(info.st_mtime_ns), cloud, kind, entry.name)
                        except FileNotFoundError:
                            continue                    # entry disappeared during the scan
            except OSError as exc:
                # An incomplete scan cannot establish which files were removed.
                raise LocalFolderError(_FOLDER_READ_ERROR) from exc
        return found

    @staticmethod
    def _bump_scan_seq(db) -> None:
        row = db.execute("SELECT value FROM local_meta WHERE key='folder_scan_seq'").fetchone()
        try:
            current = int(row[0]) if row else 0
        except (TypeError, ValueError):
            current = 0
        db.execute("INSERT OR REPLACE INTO local_meta(key, value) VALUES ('folder_scan_seq', ?)",
                   (str(current + 1),))

    @staticmethod
    def _prune_singleton_clusters(db) -> None:
        """Clear positive cluster_id when fewer than two present files remain and no distinct twin holds -cid."""
        # Use the cluster index for both passes so unclustered files are skipped.
        db.execute(
            "UPDATE local_files INDEXED BY local_files_cluster SET cluster_id=0 WHERE present=1 AND cluster_id>0 "
            "AND cluster_id IN ("
            "SELECT cluster_id FROM local_files INDEXED BY local_files_cluster WHERE present=1 AND cluster_id>0 "
            "GROUP BY cluster_id HAVING COUNT(*) < 2) "
            "AND NOT EXISTS (SELECT 1 FROM local_files AS neg "
            "WHERE neg.present=1 AND neg.cluster_id = -local_files.cluster_id)"
        )

    def _scan_version(self) -> tuple[str, tuple[tuple[str, str], ...]]:
        """Version stamp for structural folder state; ignores unrelated favorite edits."""
        try:
            with self._tx_lock:
                seq = self._meta_with(self._db, "folder_scan_seq", "0")
                meta = tuple(
                    (row[0], row[1])
                    for row in self._db.execute(
                        "SELECT key, value FROM local_meta "
                        "WHERE key != 'folder_scan_seq' ORDER BY key"
                    )
                )
                return seq, meta
        except sqlite3.Error as exc:
            raise LocalFolderError(_ERROR) from exc

    def sync_folder(self, include_subfolders: bool = True, check_cancel=None) -> dict:
        """Bring the list up to date with the folder. Unchanged files keep everything known of them.

        Returns counts for files found, added, modified, removed, restored, renamed,
        or moved between cloud-only and local storage.
        """
        for _ in range(_SCAN_ATTEMPTS):
            version = self._scan_version()
            found = self.walk(include_subfolders, check_cancel)
            if check_cancel:
                check_cancel()
            with self._write() as db:
                if check_cancel:
                    check_cancel()
                # An older walk can miss a file another scan just added, or carry its old size.
                # Check structural/metadata changes across connections before committing.
                if self._scan_version() == version:
                    result = self._apply_folder_scan(db, found, include_subfolders, check_cancel)
                    if check_cancel:
                        check_cancel()
                    return result
        raise LocalFolderError(_FOLDER_CHANGED_ERROR)

    def _apply_folder_scan(self, db, found, include_subfolders: bool, check_cancel) -> dict:
        now = _now()
        added = changed = gone = restored = cloud_changes = 0
        cloud_offloaded = False
        with closing(db.execute("SELECT rel_path, filesize, mtime_ns, present, cloud FROM local_files")) as rows:
            known = {row["rel_path"]: row for row in _scan_entries(rows, check_cancel)}
        # A case-only rename keeps the file's star and duplicate decisions.
        by_case = {}
        for rel in _scan_entries(known, check_cancel):
            by_case.setdefault(os.path.normcase(rel), []).append(rel)
        renamed = {}
        claimed_olds = set()
        for rel in _scan_entries(found, check_cancel):
            if rel in known:
                continue
            olds = [old for old in by_case.get(os.path.normcase(rel), ())
                    if old not in found and old not in claimed_olds]
            if len(olds) == 1:
                renamed[rel] = olds[0]
                claimed_olds.add(olds[0])
        if renamed:
            self._rename_rows(db, renamed, check_cancel)
            for rel, old in _scan_entries(renamed.items(), check_cancel):
                known[rel] = known.pop(old)
        inserts = []
        content_updates = []
        presence_updates = []
        cloud_offload_updates = []
        for rel, (size, mtime, cloud, kind, name) in _scan_entries(found.items(), check_cancel):
            old = known.get(rel)
            if old is None:
                inserts.append((rel, name, kind, size, mtime, int(cloud), now))
                added += 1
                continue
            contents_changed = old["filesize"] != size or old["mtime_ns"] != mtime
            cloud_changed = bool(old["cloud"]) != cloud
            if contents_changed:
                # The bytes may differ: what was computed from them is computed again.
                content_updates.append((size, mtime, int(cloud), now, rel))
                changed += 1
            elif not old["present"] or cloud_changed:
                if cloud and not old["cloud"]:
                    cloud_offload_updates.append((int(cloud), now, rel))
                    cloud_offloaded = True
                else:
                    presence_updates.append((int(cloud), now, rel))
                restored += 0 if old["present"] else 1
            if old["present"] and cloud_changed:
                cloud_changes += 1
        gone_updates = []
        for rel, old in _scan_entries(known.items(), check_cancel):
            if rel not in found and old["present"]:
                gone_updates.append((now, rel))
                gone += 1
        if inserts:
            _executemany_chunked(
                db,
                "INSERT INTO local_files(rel_path, filename, media_type, filesize, mtime_ns, cloud, present, "
                "updated_at) VALUES (?,?,?,?,?,?,1,?)", inserts, check_cancel)
        if content_updates:
            _executemany_chunked(
                db,
                "UPDATE local_files SET filesize=?, mtime_ns=?, cloud=?, present=1, file_hash='', dhash='', "
                "file_signature='', cluster_id=0, updated_at=? WHERE rel_path=?", content_updates, check_cancel)
        if presence_updates:
            _executemany_chunked(
                db,
                "UPDATE local_files SET present=1, cloud=?, updated_at=? WHERE rel_path=?",
                presence_updates, check_cancel)
        if cloud_offload_updates:
            _executemany_chunked(
                db,
                "UPDATE local_files SET present=1, cloud=?, cluster_id=0, updated_at=? WHERE rel_path=?",
                cloud_offload_updates, check_cancel)
        if gone_updates:
            _executemany_chunked(
                db,
                "UPDATE local_files SET present=0, cluster_id=0, updated_at=? WHERE rel_path=?",
                gone_updates, check_cancel)
        if changed or gone or cloud_offloaded:
            self._prune_singleton_clusters(db)
        db.execute(
            "INSERT INTO local_meta(key, value) VALUES ('include_subfolders', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value WHERE local_meta.value<>excluded.value",
            ("1" if include_subfolders else "0",))
        self._bump_scan_seq(db)
        return {"found": len(found), "added": added, "changed": changed, "gone": gone, "restored": restored,
                "renamed": len(renamed), "cloud_changed": cloud_changes}

    def _rename_rows(self, db, renamed, check_cancel):
        """``{new rel_path: old rel_path}``: everything kept under the old name moves to the new one."""
        for rel, old in _scan_entries(renamed.items(), check_cancel):
            db.execute("UPDATE local_files SET rel_path=?, filename=? WHERE rel_path=?",
                       (rel, rel.rsplit("/", 1)[-1], old))
        name = {old: rel for rel, old in renamed.items()}
        sets = [frozenset(name.get(member, member) for member in group) for group in self._distinct_sets()]
        marks = [(frozenset(name.get(member, member) for member in photos),
                  frozenset(name.get(member, member) for member in group)) for photos, group in self._photo_marks()]
        self._store_marks(db, sets, marks)

    def mark_gone(self, rel_paths) -> int:
        """Files sent to the Recycle Bin: no longer present, out of their group, everything else kept."""
        rels = [rel for rel in rel_paths if isinstance(rel, str)]
        if not rels:
            return 0
        now = _now()
        with self._write() as db:
            removed = sum(db.execute("UPDATE local_files SET present=0, cluster_id=0, updated_at=? WHERE rel_path=?",
                                     (now, rel)).rowcount for rel in rels)
            if removed:
                self._prune_singleton_clusters(db)
                self._bump_scan_seq(db)
            return removed

    # -- listing ----------------------------------------------------------------------------
    def _filter(self, *, query="", favorite_only=False, duplicate_only=False, media_type="all"):
        clauses, params = ["f.present=1"], []
        if media_type in ("photo", "animated_gif"):
            clauses.append("f.media_type=?")
            params.append(media_type)
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("f.rel_path LIKE ? ESCAPE '\\'")
            params.append("%" + escaped + "%")
        if favorite_only:
            clauses.append("f.favorite=1")
        if duplicate_only:
            clauses.append(f"f.cluster_id>0 AND f.cluster_id IN ({_DUPLICATE_GROUPS})")
        return " WHERE " + " AND ".join(clauses), params

    @staticmethod
    def _after_clause(order: str, after) -> tuple[str, tuple]:
        if after is None:
            return "", ()
        if order == "name":
            if isinstance(after, (tuple, list)) and len(after) == 2:
                return "(f.filename COLLATE NOCASE > ? OR (f.filename COLLATE NOCASE = ? AND f.rel_path > ?))", (
                    str(after[0]), str(after[0]), str(after[1]))
        elif order == "size":
            if isinstance(after, (tuple, list)) and len(after) == 2:
                return "(f.filesize < ? OR (f.filesize = ? AND f.rel_path > ?))", (
                    int(after[0]), int(after[0]), str(after[1]))
        else:
            if isinstance(after, (tuple, list)) and len(after) == 2:
                return "(f.mtime_ns < ? OR (f.mtime_ns = ? AND f.rel_path > ?))", (
                    int(after[0]), int(after[0]), str(after[1]))
        return "", ()

    def records(self, offset=0, limit=200, *, order="modified", **filters) -> tuple[int, list[dict]]:
        where, params = self._filter(**filters)
        order_by = ORDERS.get(order, ORDERS["modified"])
        count_rows, rows = self._read_snapshot([
            ("SELECT COUNT(*) AS n FROM local_files f" + where, params),
            ("SELECT f.rowid AS rowid, f.* FROM local_files f" + where +
             f" ORDER BY {order_by} LIMIT ? OFFSET ?", (*params, int(limit), int(offset))),
        ])
        total = count_rows[0]["n"]
        return int(total), rows

    def record_cursor(self, limit=200, *, order="modified", after=None, count_total: bool = True, **filters) -> dict:
        """Keyset-paginated records matching ``HistoryStore.record_page`` contract."""
        limit = max(1, min(int(limit), 1000))
        where, params = self._filter(**filters)
        order_by = ORDERS.get(order, ORDERS["modified"])
        extra, extra_params = self._after_clause(order, after)
        row_where = (where + " AND " + extra) if extra else where
        row_params = (*params, *extra_params, limit + 1)
        row_sql = ("SELECT f.rowid AS rowid, f.* FROM local_files f" + row_where +
                   f" ORDER BY {order_by} LIMIT ?")
        if not count_total:
            rows = self._read(row_sql, row_params)
            has_more = len(rows) > limit
            return {"rows": rows[:limit], "total": None, "has_more": has_more}
        count_rows, rows = self._read_snapshot([
            ("SELECT COUNT(*) AS n FROM local_files f" + where, params),
            (row_sql, row_params),
        ])
        has_more = len(rows) > limit
        return {"rows": rows[:limit], "total": int(count_rows[0]["n"]), "has_more": has_more}

    @staticmethod
    def _ranked_duplicates(clusters: str) -> str:
        return (
            f"SELECT f.rowid AS rowid, f.*, ROW_NUMBER() OVER (PARTITION BY f.cluster_id "
            f"ORDER BY {_DUPLICATE_KEEP_ORDER}) AS cluster_rank, COUNT(*) OVER (PARTITION BY f.cluster_id) "
            f"AS cluster_size, ROW_NUMBER() OVER (PARTITION BY f.cluster_id, f.file_hash "
            f"ORDER BY {_DUPLICATE_KEEP_ORDER}) AS hash_rank "
            "FROM local_files f INDEXED BY local_files_cluster WHERE f.present=1 "
            f"AND f.cluster_id IN ({clusters})"
        )

    def duplicate_page(self, offset=0, limit=200, **filters) -> tuple[int, list[dict]]:
        """Present photos of the stored groups, each group together, the photo it keeps first.

        ``cluster_rank`` 1 is the photo kept ("남김"): a starred one first, then
        the largest file. ``hash_rank`` above 1 is a copy: a photo before it in
        the group has its very bytes. Ranks are over the whole group, whatever
        the filters show of it.
        """
        where, params = self._filter(**{**filters, "duplicate_only": True})
        candidates = f"FROM local_files f INDEXED BY local_files_cluster{where}"
        # The page order is the rank order. Find the visible rows first, then
        # rank all present members of just those groups, including hidden rows.
        page = (f"SELECT f.rowid, f.cluster_id {candidates} "
                f"ORDER BY f.cluster_id, {_DUPLICATE_KEEP_ORDER} LIMIT ? OFFSET ?")
        ranked = self._ranked_duplicates("SELECT cluster_id FROM page")
        count_rows, rows = self._read_snapshot([
            (f"SELECT COUNT(*) AS n {candidates}", params),
            (f"WITH page AS MATERIALIZED ({page}) SELECT g.* FROM ({ranked}) AS g "
             "WHERE g.rowid IN (SELECT rowid FROM page) ORDER BY g.cluster_id, g.cluster_rank",
             (*params, int(limit), int(offset))),
        ])
        total = count_rows[0]["n"]
        for row in rows:
            if not row.get("file_hash"):
                row["hash_rank"] = 1
        return int(total), rows

    def duplicate_cursor(self, limit=200, *, after=None, count_total: bool = True, **filters) -> dict:
        """Page duplicate groups by their keep order, even if an earlier member vanishes."""
        limit = max(1, min(int(limit), 1000))
        where, params = self._filter(**{**filters, "duplicate_only": True})
        candidates = f"FROM local_files f INDEXED BY local_files_cluster{where}"
        after_clause = ""
        after_params = ()
        if isinstance(after, (tuple, list)) and len(after) == 4:
            cluster_id, favorite, size, rel_path = after
            after_clause = " AND (f.cluster_id, -f.favorite, -f.filesize, f.rel_path) > (?, ?, ?, ?)"
            after_params = (int(cluster_id), -int(favorite), -int(size), str(rel_path))
        page = (f"SELECT f.rowid, f.cluster_id {candidates}{after_clause} "
                f"ORDER BY f.cluster_id, {_DUPLICATE_KEEP_ORDER} LIMIT ?")
        ranked = self._ranked_duplicates("SELECT cluster_id FROM page")
        row_sql = (f"WITH page AS MATERIALIZED ({page}) SELECT g.* FROM ({ranked}) AS g "
                   "WHERE g.rowid IN (SELECT rowid FROM page) ORDER BY g.cluster_id, g.cluster_rank")
        row_params = (*params, *after_params, limit + 1)
        if not count_total:
            rows = self._read(row_sql, row_params)
            total = None
        else:
            count_rows, rows = self._read_snapshot([
                (f"SELECT COUNT(*) AS n {candidates}", params),
                (row_sql, row_params),
            ])
            total = int(count_rows[0]["n"])
        has_more = len(rows) > limit
        rows = rows[:limit]
        for row in rows:
            if not row.get("file_hash"):
                row["hash_rank"] = 1
        return {"rows": rows, "total": total, "has_more": has_more}

    def duplicate_members(self) -> dict[int, list[str]]:
        """``{group: [rel_path, ...]}``, the photo kept first."""
        groups: dict[int, list[str]] = {}
        for row in self._read(
                "SELECT rel_path, cluster_id FROM local_files INDEXED BY local_files_cluster "
                f"WHERE present=1 AND cluster_id IN ({_DUPLICATE_GROUPS}) "
                "ORDER BY cluster_id, favorite DESC, filesize DESC, rel_path"):
            groups.setdefault(int(row["cluster_id"]), []).append(row["rel_path"])
        return groups

    def duplicate_copies(self, **filters) -> list[dict]:
        """The copies of the shown groups: photos with the bytes of a photo before them."""
        where, params = self._filter(**{**filters, "duplicate_only": True})
        shown = f"SELECT f.rowid FROM local_files f INDEXED BY local_files_cluster{where}"
        ranked = self._ranked_duplicates(_DUPLICATE_GROUPS)
        return self._read(
            f"SELECT * FROM (SELECT g.* FROM ({ranked}) AS g WHERE g.rowid IN ({shown}) "
            "ORDER BY g.cluster_id, g.cluster_rank LIMIT 1000000) "
            "WHERE file_hash<>'' AND hash_rank>1 AND favorite=0 ORDER BY cluster_id, cluster_rank", params,
        )

    def duplicate_copy_rel_paths(self) -> list[str]:
        return [row["rel_path"] for row in self.duplicate_copies()]

    def ranked_duplicate_members(self, rel_paths) -> list[dict]:
        """All present members of the duplicate groups touched by these files."""
        ranked = self._ranked_duplicates(
            "SELECT cluster_id FROM local_files WHERE present=1 AND cluster_id>0 "
            "AND rel_path IN (SELECT value FROM json_each(?))"
        )
        return self._read(
            f"SELECT rel_path, cluster_id, file_hash, hash_rank FROM ({ranked}) "
            "WHERE cluster_size>1 ORDER BY cluster_id, cluster_rank",
            (json.dumps(rel_paths),),
        )

    def alike_pair(self, rel_path: str) -> tuple[dict, dict] | None:
        """The similar photo and its keeper from the same current group."""
        ranked = self._ranked_duplicates(
            "SELECT cluster_id FROM local_files WHERE rel_path=? AND present=1 AND cluster_id>0"
        )
        rows = self._read(
            f"SELECT * FROM ({ranked}) WHERE cluster_size>1 AND (cluster_rank=1 OR rel_path=?) "
            "ORDER BY cluster_rank", (rel_path, rel_path),
        )
        if len(rows) != 2:
            return None
        keeper, selected = rows
        if selected["file_hash"] and selected["hash_rank"] > 1:
            return None
        return selected, keeper

    def row(self, rowid) -> dict | None:
        rows = self._read("SELECT rowid AS rowid, * FROM local_files WHERE rowid=?", (int(rowid),))
        return rows[0] if rows else None

    def row_by_rel(self, rel_path) -> dict | None:
        rows = self._read("SELECT rowid AS rowid, * FROM local_files WHERE rel_path=?", (rel_path,))
        return rows[0] if rows else None

    def rows_for(self, rowids) -> dict[int, dict]:
        found = {}
        ids = [int(item) for item in rowids]
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            marks = ",".join("?" for _ in chunk)
            for row in self._read(f"SELECT rowid AS rowid, * FROM local_files WHERE rowid IN ({marks})", chunk):
                found[int(row["rowid"])] = row
        return found

    def toggle_favorite(self, rowid) -> bool | None:
        with self._write() as db:
            row = db.execute("SELECT favorite FROM local_files WHERE rowid=?", (int(rowid),)).fetchone()
            if row is None:
                return None
            value = 0 if row["favorite"] else 1
            db.execute("UPDATE local_files SET favorite=? WHERE rowid=?", (value, int(rowid)))
        return bool(value)

    # -- duplicates -------------------------------------------------------------------------
    def photos_to_hash(self, *, near=False) -> list[dict]:
        """Present local photos missing a hash needed by this scan."""
        missing = "(file_signature='' AND (file_hash='' OR dhash=''))"
        parameters = ()
        if near:
            from .duplicates import DEFERRED_DHASH_SUFFIX

            missing = f"({missing} OR file_signature GLOB ?)"
            parameters = ("*" + DEFERRED_DHASH_SUFFIX,)
        return self._read("SELECT rowid AS rowid, rel_path, filesize, mtime_ns, file_hash, favorite FROM local_files "
                          f"WHERE present=1 AND cloud=0 AND media_type='photo' AND {missing}", parameters)

    def save_hashes(self, rows) -> int:
        """rows are (rel_path, file_hash, dhash, file_signature[, filesize, mtime_ns])."""
        plain, sized = [], []
        for row in rows:
            rel, file_hash, dhash, signature = row[:4]
            if len(row) >= 6:
                sized.append((file_hash, dhash, signature, int(row[4]), int(row[5]), rel))
            else:
                plain.append((file_hash, dhash, signature, rel))
        if not (plain or sized):
            return 0
        stamp = _now()
        with self._write() as db:
            if plain:
                db.executemany("UPDATE local_files SET file_hash=?, dhash=?, file_signature=? WHERE rel_path=?",
                               plain)
            changed = False
            for file_hash, _dhash, _signature, size, mtime, rel in sized:
                updated = db.execute(
                    "UPDATE local_files SET filesize=?, mtime_ns=?, cluster_id=0, updated_at=? "
                    "WHERE rel_path=? AND (filesize<>? OR mtime_ns<>? OR (file_hash<>'' AND file_hash<>?))",
                    (size, mtime, stamp, rel, size, mtime, file_hash))
                if updated.rowcount:
                    changed = True
            if changed:
                self._prune_singleton_clusters(db)
                self._bump_scan_seq(db)
            if sized:
                db.executemany("UPDATE local_files SET file_hash=?, dhash=?, file_signature=?, filesize=?, mtime_ns=? "
                               "WHERE rel_path=?", sized)
        return len(plain) + len(sized)

    def hashed_photos(self) -> list[dict]:
        return self._read("SELECT rowid AS rowid, rel_path, filesize, mtime_ns, file_hash, dhash, file_signature, favorite "
                          "FROM local_files WHERE present=1 AND cloud=0 AND media_type='photo' AND file_hash!=''")

    def duplicate_rule(self) -> str:
        value = self.meta("duplicate_rule")
        return value if value in ("exact", "near") else ""

    def _distinct_sets(self, db=None) -> list[frozenset]:
        try:
            stored = json.loads(self._meta_with(db, "duplicate_distinct", "[]"))
        except (TypeError, ValueError):
            return []
        sets = []
        for group in stored if isinstance(stored, list) else ():
            members = frozenset(item for item in group if isinstance(item, str)) if isinstance(group, list) else frozenset()
            if len(members) >= 2 and members not in sets:
                sets.append(members)
        return sets

    def _photo_marks(self, db=None) -> list[tuple[frozenset, frozenset]]:
        try:
            stored = json.loads(self._meta_with(db, "duplicate_distinct_photos", "[]"))
        except (TypeError, ValueError):
            return []
        marks = []
        for entry in stored if isinstance(stored, list) else ():
            if not isinstance(entry, dict):
                continue
            group = frozenset(item for item in entry.get("group") or () if isinstance(item, str))
            photos = frozenset(item for item in entry.get("photos") or () if isinstance(item, str)) & group
            if photos and len(photos) < len(group) and (photos, group) not in marks:
                marks.append((photos, group))
        return marks

    @staticmethod
    def _distinct_with(sets, marks) -> list:
        from .duplicates import distinct_pairs
        return distinct_pairs(sets, marks)

    @staticmethod
    def _store_marks(db, sets=None, marks=None):
        if sets is not None:
            if sets:
                db.execute("INSERT OR REPLACE INTO local_meta(key, value) VALUES ('duplicate_distinct', ?)",
                           (json.dumps([sorted(group) for group in sets], ensure_ascii=False),))
            else:
                db.execute("DELETE FROM local_meta WHERE key='duplicate_distinct'")
        if marks is not None:
            if marks:
                db.execute("INSERT OR REPLACE INTO local_meta(key, value) VALUES ('duplicate_distinct_photos', ?)",
                           (json.dumps([{"photos": sorted(photos), "group": sorted(group)} for photos, group in marks],
                                       ensure_ascii=False),))
            else:
                db.execute("DELETE FROM local_meta WHERE key='duplicate_distinct_photos'")

    def save_clusters(self, clusters, rule, *, check_cancel=None) -> int:
        """Store the groups of a scan (lists of rel_path), apart where the person said "not duplicates"."""
        from .duplicates import split_distinct

        with self._write() as db:
            if check_cancel:
                check_cancel()
            # Apply the current marks under the same transaction that publishes the groups.
            distinct = self._distinct_with(self._distinct_sets(db), self._photo_marks(db))
            marked = {member for group in distinct for member in group}
            updates, grouped, number = [], 0, 1
            for group in _scan_entries(clusters, check_cancel):
                if len(group) < 2:
                    continue
                parts = split_distinct(list(group), distinct) if marked.intersection(group) else [list(group)]
                base, placed = number, set()
                for part in parts:
                    updates.extend((number, rel) for rel in part)
                    placed.update(part)
                    grouped += len(part)
                    number += 1
                if not parts:
                    number += 1
                updates.extend((-base, rel) for rel in group if rel not in placed)
            db.execute("UPDATE local_files SET cluster_id=0 WHERE cluster_id!=0")
            db.executemany("UPDATE local_files SET cluster_id=? WHERE rel_path=?", updates)
            db.execute("INSERT OR REPLACE INTO local_meta(key, value) VALUES ('duplicate_rule', ?)",
                       (rule if rule in ("exact", "near") else "exact",))
            self._bump_scan_seq(db)
            if check_cancel:
                check_cancel()
        return grouped

    def _group_members(self, number, db=None) -> list[str]:
        sql = ("SELECT rel_path FROM local_files WHERE cluster_id=? AND present=1 "
               "ORDER BY favorite DESC, filesize DESC, rel_path")
        rows = db.execute(sql, (number,)).fetchall() if db is not None else self._read(sql, (number,))
        return [row["rel_path"] for row in rows]

    def _regroup_numbers(self, db, numbers, sets) -> None:
        from .duplicates import plan_regroup_members

        nums = sorted({abs(int(n)) for n in numbers if n})
        if not nums:
            return
        pool = nums + [-n for n in nums]
        marks = ",".join("?" for _ in pool)
        rows = db.execute(
            "SELECT rel_path, cluster_id FROM local_files INDEXED BY local_files_cluster "
            f"WHERE cluster_id IN ({marks}) AND present=1 "
            "ORDER BY favorite DESC, filesize DESC, rel_path",
            pool,
        ).fetchall()
        members = [row["rel_path"] for row in rows]
        if not members:
            return
        current = {row["rel_path"]: row["cluster_id"] for row in rows}
        # Separate aggregates can seek to both ends of the existing cluster index.
        minimum, maximum = db.execute(
            "SELECT (SELECT MIN(cluster_id) FROM local_files), (SELECT MAX(cluster_id) FROM local_files)"
        ).fetchone()
        max_id = max(abs(minimum), abs(maximum))
        updates = plan_regroup_members(members, sets, current, nums[0], max_id)
        if updates:
            db.executemany("UPDATE local_files SET cluster_id=? WHERE rel_path=?", updates)

    def _regroup(self, db, number, sets) -> None:
        self._regroup_numbers(db, [number], sets)

    def distinct_duplicate_count(self) -> int:
        return len(self._distinct_sets()) + len(self._photo_marks())

    def duplicate_count(self) -> int:
        return int(self._read(
            "SELECT COUNT(*) AS n FROM local_files INDEXED BY local_files_cluster "
            f"WHERE present=1 AND cluster_id IN ({_DUPLICATE_GROUPS})")[0]["n"])

    def set_group_distinct(self, rel_path) -> list | None:
        with self._write() as db:
            row = db.execute("SELECT cluster_id FROM local_files WHERE rel_path=?", (rel_path,)).fetchone()
            if row is None or row["cluster_id"] <= 0:
                return None
            number = row["cluster_id"]
            members = self._group_members(number, db)
            if len(members) < 2:
                return None
            sets = self._distinct_sets(db)
            if frozenset(members) not in sets:
                sets.append(frozenset(members))
            self._store_marks(db, sets=sets)
            self._regroup_numbers(db, [number], self._distinct_with(sets, self._photo_marks(db)))
            return sorted(members)

    def set_photos_distinct(self, rel_paths) -> dict | None:
        chosen = sorted({rel for rel in rel_paths if isinstance(rel, str)})
        if not chosen:
            return None
        with self._write() as db:
            numbers = set()
            found = 0
            for start in range(0, len(chosen), 500):
                batch = chosen[start:start + 500]
                marks_sql = ",".join("?" for _ in batch)
                rows = db.execute(f"SELECT cluster_id FROM local_files WHERE rel_path IN ({marks_sql})", batch).fetchall()
                found += len(rows)
                for row in rows:
                    if row["cluster_id"] <= 0:
                        return None
                    numbers.add(row["cluster_id"])
            if found != len(chosen) or len(numbers) != 1:
                return None
            number = numbers.pop()
            members = self._group_members(number, db)
            chosen_set = set(chosen)
            photos = [member for member in members if member in chosen_set]
            if len(photos) != len(chosen_set) or len(photos) >= len(members):
                return None
            marks = self._photo_marks(db)
            mark = (frozenset(photos), frozenset(members))
            if mark not in marks:
                marks.append(mark)
            self._store_marks(db, marks=marks)
            self._regroup_numbers(db, [number], self._distinct_with(self._distinct_sets(db), marks))
            return {"photos": sorted(photos), "group": sorted(members)}

    def _numbers_of(self, db, members) -> set[int]:
        items = [member for member in members if isinstance(member, str)]
        if not items:
            return set()
        numbers = set()
        for start in range(0, len(items), 500):
            batch = items[start:start + 500]
            marks_sql = ",".join("?" for _ in batch)
            for row in db.execute(f"SELECT cluster_id FROM local_files WHERE rel_path IN ({marks_sql})", batch):
                if row[0]:
                    numbers.add(abs(row[0]))
        return numbers

    def undo_photos_distinct(self, mark) -> bool:
        try:
            target = (frozenset(mark["photos"]), frozenset(mark["group"]))
        except (TypeError, KeyError):
            return False
        with self._write() as db:
            marks = self._photo_marks(db)
            if target not in marks:
                return False
            marks.remove(target)
            self._store_marks(db, marks=marks)
            effective = self._distinct_with(self._distinct_sets(db), marks)
            numbers = self._numbers_of(db, target[1])
            if numbers:
                self._regroup_numbers(db, numbers, effective)
        return True

    def undo_group_distinct(self, members) -> bool:
        target = frozenset(item for item in members or () if isinstance(item, str))
        with self._write() as db:
            sets = self._distinct_sets(db)
            if target not in sets:
                return False
            sets.remove(target)
            self._store_marks(db, sets=sets)
            effective = self._distinct_with(sets, self._photo_marks(db))
            numbers = self._numbers_of(db, target)
            if numbers:
                self._regroup_numbers(db, numbers, effective)
        return True

    def clear_distinct(self) -> int:
        from .duplicates import merge_group_components

        with self._write() as db:
            sets = self._distinct_sets(db)
            marks = self._photo_marks(db)
            count = len(sets) + len(marks)
            groups = list(sets) + [group for _photos, group in marks]
            components = merge_group_components(self._numbers_of(db, group) for group in groups)
            for comp in components:
                self._regroup_numbers(db, comp, ())
            self._store_marks(db, sets=[], marks=[])
            db.execute("UPDATE local_files SET cluster_id=-cluster_id WHERE cluster_id<0")
            self._prune_singleton_clusters(db)
        return count


# Raised whenever _SCHEMA changes, so lists made before get the new tables once.
_SCHEMA_VERSION = 2
_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS local_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS local_files ("
    " rel_path TEXT PRIMARY KEY, filename TEXT NOT NULL, media_type TEXT NOT NULL, filesize INTEGER NOT NULL,"
    " mtime_ns INTEGER NOT NULL, file_signature TEXT NOT NULL DEFAULT '', file_hash TEXT NOT NULL DEFAULT '',"
    " dhash TEXT NOT NULL DEFAULT '', cluster_id INTEGER NOT NULL DEFAULT 0, favorite INTEGER NOT NULL DEFAULT 0,"
    " present INTEGER NOT NULL DEFAULT 1, cloud INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS local_files_cluster ON local_files(cluster_id)",
    "CREATE INDEX IF NOT EXISTS local_files_present_mtime ON local_files(present, mtime_ns DESC, rel_path ASC)",
    "CREATE INDEX IF NOT EXISTS local_files_present_name ON local_files(present, filename COLLATE NOCASE ASC, rel_path ASC)",
    "CREATE INDEX IF NOT EXISTS local_files_present_size ON local_files(present, filesize DESC, rel_path ASC)",
    "CREATE INDEX IF NOT EXISTS local_files_present_fav ON local_files(rel_path) WHERE present=1 AND favorite=1",
    "CREATE INDEX IF NOT EXISTS local_files_hash ON local_files(file_hash)",
)
