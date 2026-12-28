"""Retire 2.0 marks in idle, live app catalogs, including folders that are no longer open.

Never walk a media tree or modify an exported snapshot or a recovery source.
Locked catalogs are retried on next launch and on normal writable open.
"""

from contextlib import closing
from pathlib import Path
import re
import sqlite3
import stat

from .app_settings import SettingsRepository
from .file_safety import is_link_stat, regular_file_stat
from .local_store import _remove_old_stars
from .settings import app_directory, settings_path
from .storage import _HISTORY_DB


_OUTPUT = r"[\w.-]{1,41}-[0-9a-f]{12}"


def _children(folder: Path, pattern: str):
    try:
        info = folder.lstat()
        if stat.S_ISDIR(info.st_mode) and not is_link_stat(info):
            for child in folder.iterdir():
                if re.fullmatch(pattern, child.name):
                    yield child
    except OSError:
        return


def _catalogs(root):
    for folder in _children(root / "records", _OUTPUT):
        for account in _children(folder, r"[a-z0-9_]{1,16}"):
            yield account / _HISTORY_DB, False
    for path in _children(root / "local-folders", _OUTPUT + r"\.sqlite3"):
        yield path, True


def _safe(path, root):
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or is_link_stat(info):
            return False
        if parent == root:
            break
    else:
        return False
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            info = Path(str(path) + suffix).lstat()
        except FileNotFoundError:
            if not suffix:
                return False
            continue
        if info.st_nlink != 1 or not stat.S_ISREG(info.st_mode) or is_link_stat(info):
            return False
    return True


def _retire(db, local):
    db.execute("PRAGMA trusted_schema=OFF")
    tables = {name for schema, name, kind, *_ in db.execute("PRAGMA table_list")
              if schema == "main" and kind == "table"}
    if local:
        if not {"local_files", "local_meta"} <= tables or db.execute("PRAGMA user_version").fetchone()[0] > 2:
            return
        columns = {r[1] for r in db.execute("PRAGMA table_info(local_files)")}
        if not {"rel_path", "filename", "media_type", "favorite", "cluster_id", "present"} <= columns:
            return
    elif not {"media", "runs", "catalog_meta", "favorites"} <= tables:
        return
    elif {r[1] for r in db.execute("PRAGMA table_info(favorites)")} != {
            "folder_mode", "tweet_id", "num", "media_type", "created_at"}:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        if local:
            _remove_old_stars(db)
        else:
            db.execute("DROP TABLE IF EXISTS favorites")


def upgrade_private_records():
    """Yield between catalogs so normal work and shutdown always take priority."""
    try:
        root = app_directory()
    except OSError:
        return
    try:
        info = regular_file_stat(settings_path())
        if info and info.st_nlink == 1:
            SettingsRepository().prune_retired_searches()
    except (OSError, ValueError):
        pass
    yield True
    for path, local in _catalogs(root):
        try:
            if _safe(path, root):
                with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.1)) as db:
                    _retire(db, local)
        except (OSError, ValueError, sqlite3.Error):
            pass
        yield True
