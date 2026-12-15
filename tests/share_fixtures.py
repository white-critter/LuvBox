"""A phone's record file, made on this PC the way the phone makes it.

The phone runs the same engine, so its records are made here with the real
history store and the real ‘기록 내보내기’, in a separate app data folder.
Only the file locations are then rewritten into the phone's notation, as the
phone itself would have written them.
"""

import json
import sqlite3
import uuid
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox.history import _ARCHIVES, HistoryStore, archive_key
from luvbox.record_share import HISTORY, MANIFEST, export_records, record_file_name
from luvbox.record_share_rules import apply_incoming_deletions, prepare_incoming_history
from luvbox.storage import _merge_database, resolve_storage

PHONE_OUTPUT = "/storage/emulated/0/DCIM/퍼리"
_PATH_COLUMNS = (("media", "path"), ("media", "last_path"), ("deletion_items", "path"))


def signature(path):
    value = Path(path).stat()
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns


class PhoneSide:
    """One phone's own records, kept between packages so a test can go on using it."""

    def __init__(self, root: Path, account: str, folder_mode: str):
        self.root = root
        self.folder = root / "folder"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.account = account
        self.mode = folder_mode

    @property
    def paths(self):
        """Resolved inside ``app_data()``, where the phone's own records live."""
        return resolve_storage(self.folder, self.account)

    def app_data(self):
        """While building, the phone's app data stands in for this PC's."""
        return patch("luvbox.protection.state_directory", return_value=self.root / "app" / "request-protection")

    def store(self):
        return closing(HistoryStore.for_storage(self.paths, protected=True))

    def archive(self, mode, *entries):
        with closing(sqlite3.connect(self.paths.record_dir / _ARCHIVES[mode])) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS archive(entry TEXT PRIMARY KEY) WITHOUT ROWID")
            db.executemany("INSERT OR IGNORE INTO archive(entry) VALUES (?)", [(entry,) for entry in entries])

    def save(self, tweet, *, name=None, num=1, kind="photo", author="bob", mode=None):
        """A save on the phone: the file, its record and its line in the downloaded list."""
        mode = mode or self.mode
        path = self.folder / (name or f"{author}_{tweet}_{num}.jpg")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"phone {tweet} {num}".encode())
        with self.store() as store:
            store.record_media(mode, {"tweet_id": tweet, "num": num, "type": kind, "author": {"name": author}}, path)
        self.archive(mode, "twitter" + archive_key(tweet, num, kind))
        return path

    def row(self, store, tweet, num=1, kind="photo", mode=None):
        mode = mode or self.mode
        return next(row for row in store.records() if (row["tweet_id"], row["num"], row["media_type"],
                                                       row["folder_mode"]) == (tweet, num, kind, mode))

    def delete(self, tweet, *, keep=True, num=1, kind="photo", mode=None):
        """The gallery's delete on the phone, with a folder standing in for the trash."""
        with self.store() as store:
            row = self.row(store, tweet, num, kind, mode)
            ident = store.begin_deletion("phone-batch", row, keep, signature(row["path"]))
            parked = self.root / "trash" / row["filename"]
            parked.parent.mkdir(parents=True, exist_ok=True)
            Path(row["path"]).rename(parked)
            store.finish_deletion(ident, "recycled", "phone receipt", str(parked))

    def decline(self, tweet, *, num=1, kind="photo", author="bob"):
        """‘저장 안 함’ in the phone's save check."""
        with self.store() as store:
            store.record_declined(self.mode, {"tweet_id": tweet, "num": num, "type": kind,
                                              "author": {"name": author}}, self.folder / f"{author}_{tweet}_{num}.jpg")
        self.archive(self.mode, "twitter" + archive_key(tweet, num, kind))

    def release(self, tweet, *, num=1, kind="photo"):
        """‘제외 해제’ on the phone."""
        with self.store() as store:
            store.release_excluded([(tweet, num, kind)])

    def vanish(self, tweet, *, num=1, kind="photo", mode=None):
        """The file goes away outside the app; its record and downloaded line stay."""
        with self.store() as store:
            Path(self.row(store, tweet, num, kind, mode)["path"]).unlink()


def phone_package(pc_output, account, build, *, made_at, device_id="b" * 32, phone_output=PHONE_OUTPUT,
                  folder_mode="flat", name=None, phone="phone", manifest_changes=None, edit=None) -> Path:
    """Write the phone's record file into this PC's save folder and return its path.

    ``build(phone)`` adds to the phone's records; calls with the same ``phone``
    name go on with the same phone. ``manifest_changes`` and ``edit`` (called
    with the copied history's connection) make deliberately odd files.
    """
    pc_output = Path(pc_output)
    side = PhoneSide(pc_output.parent.parent / "phones" / phone, account, folder_mode)
    with side.app_data():
        build(side)
        export_records(account, side.folder, folder_mode=folder_mode, device="휴대폰")
    account = account.strip().lstrip("@").lower()
    source = side.folder / record_file_name("휴대폰", account)
    with zipfile.ZipFile(source) as package:
        members = {info.filename: package.read(info.filename) for info in package.infolist()}
    source.unlink()
    manifest = json.loads(members.pop(MANIFEST))
    prefix = manifest["output_dir"]
    manifest.update(path_style="posix", output_dir=phone_output, media_dir=phone_output,
                    device_id=device_id, made_at=made_at)
    manifest.update(manifest_changes or {})
    work = side.root / "rewrite" / HISTORY
    work.parent.mkdir(parents=True, exist_ok=True)
    work.write_bytes(members[HISTORY])
    with closing(sqlite3.connect(work)) as db:
        with db:
            for table, column in _PATH_COLUMNS:
                for rowid, value in db.execute(f"SELECT rowid,{column} FROM {table} WHERE {column}!=''").fetchall():
                    if value.startswith(prefix):
                        db.execute(f"UPDATE {table} SET {column}=? WHERE rowid=?",
                                   (phone_output + value[len(prefix):].replace("\\", "/"), rowid))
            if edit is not None:
                edit(db)
        db.execute("PRAGMA journal_mode=DELETE")
    members[HISTORY] = work.read_bytes()
    destination = pc_output / (name or record_file_name("휴대폰", account))
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False))
        for member, data in members.items():
            package.writestr(member, data)
    return destination


def phone_side_merge(phone_history, package, phone_output: str) -> None:
    """What the phone does with this PC's record file, at the level of its records."""
    phone_history = Path(phone_history)
    copy = phone_history.parent / f"incoming-{uuid.uuid4().hex[:8]}.sqlite3"
    with zipfile.ZipFile(package) as opened:
        manifest = json.loads(opened.read(MANIFEST))
        copy.write_bytes(opened.read(HISTORY))
    prepare_incoming_history(copy, manifest, phone_output, "posix")
    _merge_database(HISTORY, phone_history, copy, allowed_roots=[phone_output])
    with closing(sqlite3.connect(phone_history)) as target, \
            closing(sqlite3.connect(copy.as_uri() + "?mode=ro", uri=True)) as incoming:
        with target:
            apply_incoming_deletions(target, incoming, manifest, phone_output, "posix")


def repack_package(package, history, *, made_at: str) -> None:
    """The phone exports again: its records as they are now, at a later time."""
    with closing(sqlite3.connect(history)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
    with zipfile.ZipFile(package) as opened:
        members = {name: opened.read(name) for name in opened.namelist()}
    manifest = json.loads(members.pop(MANIFEST))
    manifest["made_at"] = made_at
    members[HISTORY] = Path(history).read_bytes()
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as rewritten:
        rewritten.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False))
        for name, data in members.items():
            rewritten.writestr(name, data)
