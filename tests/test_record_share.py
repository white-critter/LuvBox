"""Records this PC and a phone hand each other through the synced save folder."""

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from tests.share_fixtures import PHONE_OUTPUT, phone_package, phone_side_merge, repack_package, signature
import luvbox
from luvbox import local_store, run_history
from luvbox.core import JobOptions
from luvbox.history import _ARCHIVES, HistoryStore, archive_key
from luvbox.protection import _BUSY_HELP, AccountGuard, ProtectionError
from luvbox.record_share import (DAMAGED, EXPORTED, LAYOUT, LOCKED, NEWER, NO_RECORDS, NONE_FOUND, UNREADABLE,
                                 device_id,
                                 export_records, foreign_runs, import_records, merge_shared_records)
from luvbox.recovery import _catalog_backups
from luvbox.storage import _merge_database, migrate_records, missing_media_help, records_root, resolve_storage
from luvbox.user_errors import UserRuntimeError, UserValueError

HISTORY = ".luvbox-history.sqlite3"
FLAT_ARCHIVE = ".luvbox-archive.flat.sqlite3"
PC_FILE = "LuvBox 기록 (PC, @alice).luvrec"
T1 = "2026-12-15T01:00:00+00:00"
T2 = "2026-12-15T02:00:00+00:00"


def tree(folder):
    """Every file below a folder, with a digest of its bytes and its time."""
    return {str(path.relative_to(folder)): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in Path(folder).rglob("*") if path.is_file()}


def table(path, name, columns="*"):
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)) as db:
        return sorted(db.execute(f"SELECT {columns} FROM {name}").fetchall())


class ShareTestCase(unittest.TestCase):
    """This PC, with its own app data, and a save folder synced with a phone."""

    account = "alice"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        protection = patch("luvbox.protection.state_directory", return_value=self.root / "pc" / "request-protection")
        protection.start()
        self.addCleanup(protection.stop)
        self.output = self.root / "Google Drive" / "사진"
        self.output.mkdir(parents=True)
        self.paths = resolve_storage(self.output, self.account)

    def store(self):
        return closing(HistoryStore.for_storage(self.paths, protected=True))

    def save(self, tweet, name=None, mode="flat", archive=True):
        """What a save leaves behind: a file, its record and its line in the downloaded list."""
        path = self.output / (name or f"bob_{tweet}_1.jpg")
        path.write_bytes(b"photo " + tweet.encode())
        with self.store() as store:
            store.record_media(mode, {"tweet_id": tweet, "num": 1, "type": "photo",
                                      "author": {"name": "bob"}}, path)
        if archive:
            self.archive(mode, "twitter" + archive_key(tweet, 1, "photo"))
        return path

    def archive(self, mode, *entries):
        with closing(sqlite3.connect(self.paths.record_dir / _ARCHIVES[mode])) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS archive(entry TEXT PRIMARY KEY)")
            db.executemany("INSERT OR IGNORE INTO archive(entry) VALUES (?)", [(entry,) for entry in entries])

    def unpack(self, package, member):
        """One member of a record file, written out where a test can open it."""
        destination = self.root / "unpacked" / package.stem / member
        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(package) as opened:
            destination.write_bytes(opened.read(member))
        return destination

    def everything(self):
        """Every record this PC keeps for the account, to compare before and after.

        What it remembers about other devices' files is left out: a refused
        file is remembered so the next save does not warn about it again.
        """
        found = {}
        history = self.paths.record_dir / HISTORY
        with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True)) as db:
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                rows = db.execute(f"SELECT * FROM {name}").fetchall()
                if name == "catalog_meta":
                    rows = [row for row in rows if row[0] != "record_share"]
                found[name] = sorted(rows, key=repr)
        for archive in _ARCHIVES.values():
            path = self.paths.record_dir / archive
            found[archive] = table(path, "archive") if path.is_file() else None
        return found

    def memory(self):
        """What this PC remembers about records it took from other devices."""
        with closing(sqlite3.connect((self.paths.record_dir / HISTORY).as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT value FROM catalog_meta WHERE key='record_share'").fetchone()
        return json.loads(row[0]) if row else None

    def entries(self, mode="flat"):
        path = self.paths.record_dir / _ARCHIVES[mode]
        return [entry for (entry,) in table(path, "archive")] if path.is_file() else []

    def delete_here(self, tweet, keep=True):
        """This PC's own delete, with a folder standing in for the Recycle Bin."""
        with self.store() as store:
            row = next(row for row in store.records() if row["tweet_id"] == tweet and row["path"])
            ident = store.begin_deletion("pc-batch", row, keep, signature(row["path"]))
            parked = self.root / "bin" / row["filename"]
            parked.parent.mkdir(exist_ok=True)
            Path(row["path"]).rename(parked)
            store.finish_deletion(ident, "recycled", "pc receipt", str(parked))


class ExportTests(ShareTestCase):
    def test_export_writes_one_file_with_its_description(self):
        self.save("100")
        result = export_records("alice", self.output, folder_mode="flat")
        file = self.output / PC_FILE
        self.assertEqual(result, {"message": EXPORTED["PC"], "path": str(file)})
        with zipfile.ZipFile(file) as package:
            self.assertEqual(package.namelist()[0], "manifest.json")
            self.assertEqual(set(package.namelist()), {"manifest.json", HISTORY, FLAT_ARCHIVE})
            manifest = json.loads(package.read("manifest.json"))
        self.assertEqual(manifest, {"format": 1, "device": "PC", "device_id": device_id(), "account": "alice",
                                    "folder_mode": "flat", "separate_accounts": False,
                                    "output_dir": str(self.paths.output_dir), "media_dir": str(self.paths.media_dir),
                                    "path_style": "windows", "made_at": manifest["made_at"],
                                    "app_version": luvbox.__version__})
        self.assertEqual(datetime.fromisoformat(manifest["made_at"]).utcoffset(), timedelta(0))
        self.assertEqual(table(self.unpack(file, FLAT_ARCHIVE), "archive"), [("twitter100_1",)])

    def test_device_tables_and_unfinished_deletions_are_left_out(self):
        self.save("100")
        history = self.paths.record_dir / HISTORY
        with closing(sqlite3.connect(history)) as db, db:
            db.execute("INSERT INTO image_hashes(folder_mode,tweet_id,num,media_type,filesize,file_hash,dhash,"
                       "cluster_id,updated_at) VALUES ('flat','100',1,'photo',9,'h','d',7,'2026-12-15T00:00:00')")
            db.execute("INSERT INTO ai_embeddings(folder_mode,tweet_id,num,media_type,embedding,confidence,"
                       "updated_at) VALUES ('flat','100',1,'photo',x'00',0.5,'2026-12-15T00:00:00')")
            db.execute("INSERT INTO ai_unreadable(folder_mode,tweet_id,num,media_type,filesize,mtime_ns,"
                       "updated_at) VALUES ('flat','100',1,'photo',9,1,'2026-12-15T00:00:00')")
            for number, status in enumerate(("pending", "failed", "cancelled", "recycled"), start=1):
                db.execute("INSERT INTO deletion_items(id,batch_id,tweet_id,num,media_type,folder_mode,path,"
                           "filename,signature,created_at,finished_at,status,keep_deleted) "
                           "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)",
                           (f"d{number}", "b", f"20{number}", 1, "photo", "flat", str(self.output / f"x{number}.jpg"),
                            f"x{number}.jpg", "[]", "2026-12-15T00:00:00",
                            None if status == "pending" else "2026-12-15T00:00:01", status))
            db.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('record_share','{}')")
        counts = {name: len(table(history, name)) for name in
                  ("image_hashes", "ai_embeddings", "ai_unreadable", "deletion_items")}
        export_records("alice", self.output)
        copied = self.unpack(self.output / PC_FILE, HISTORY)
        for name in ("image_hashes", "ai_embeddings", "ai_unreadable"):
            self.assertEqual(table(copied, name), [], name)
        self.assertEqual(table(copied, "deletion_items", "DISTINCT status"), [("recycled",)])
        self.assertNotIn(("record_share",), table(copied, "catalog_meta", "key"))
        self.assertIn(("record_share",), table(history, "catalog_meta", "key"))
        self.assertEqual(table(copied, "media", "tweet_id"), [("100",)])
        self.assertEqual({name: len(table(history, name)) for name in counts}, counts)

    def test_export_again_replaces_the_file_and_leaves_no_temporary_file(self):
        self.save("100")
        export_records("alice", self.output)
        first = json.loads(zipfile.ZipFile(self.output / PC_FILE).read("manifest.json"))
        names = sorted(path.name for path in self.output.iterdir())
        export_records("alice", self.output)
        second = json.loads(zipfile.ZipFile(self.output / PC_FILE).read("manifest.json"))
        self.assertGreater(datetime.fromisoformat(second["made_at"]), datetime.fromisoformat(first["made_at"]))
        self.assertEqual(sorted(path.name for path in self.output.iterdir()), names)
        self.assertEqual([name for name in names if name.startswith("LuvBox 기록")], [PC_FILE])
        self.assertEqual([path for path in self.output.rglob("*.partial")], [])
        self.assertEqual([path.name for path in records_root().iterdir() if path.name.startswith(".share-")], [])

    def test_other_files_in_the_folder_stay_as_they_were(self):
        self.save("100")
        (self.output / "sub").mkdir()
        self.save("101", name="sub/bob_101_1.jpg")
        (self.output / "메모.txt").write_text("그대로", encoding="utf-8")
        before = tree(self.output)
        export_records("alice", self.output)
        after = tree(self.output)
        self.assertIn(PC_FILE, after)
        after.pop(PC_FILE)
        self.assertEqual(after, before)

    def test_no_records_yet_is_refused_with_a_reason(self):
        with self.assertRaises(UserValueError) as caught:
            export_records("alice", self.output)
        self.assertEqual(str(caught.exception), NO_RECORDS)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_locked_record_file_keeps_the_old_one(self):
        self.save("100")
        export_records("alice", self.output)
        old = (self.output / PC_FILE).read_bytes()
        real_replace = os.replace

        def locked(source, destination, *args, **kwargs):
            if str(destination).endswith(".luvrec"):
                raise PermissionError(13, "in use by the sync app")
            return real_replace(source, destination, *args, **kwargs)

        with patch.object(os, "replace", side_effect=locked):
            with self.assertRaises(UserRuntimeError) as caught:
                export_records("alice", self.output)
        self.assertEqual(str(caught.exception), LOCKED)
        self.assertEqual((self.output / PC_FILE).read_bytes(), old)
        self.assertEqual([path for path in self.output.rglob("*.partial")], [])

    def test_busy_save_refuses_export(self):
        self.save("100")
        guard = AccountGuard("alice", sleep=lambda *_: None)
        guard.acquire(respect_cooldown=False)
        self.addCleanup(guard.close)
        with self.assertRaises(ProtectionError) as caught:
            export_records("alice", self.output)
        self.assertEqual(str(caught.exception), _BUSY_HELP)
        self.assertFalse((self.output / PC_FILE).exists())

    def test_other_features_leave_the_file_alone(self):
        self.save("100")
        export_records("alice", self.output)
        data = (self.output / PC_FILE).read_bytes()
        with self.store() as store:
            before = store.records()
            store.import_legacy(refresh=True)
            self.assertEqual(store.records(), before)
        self.assertEqual(local_store.media_type_for(PC_FILE), local_store.media_type_for("notes.txt"))
        moved = self.root / "새 폴더"
        moved.mkdir()
        migrate_records(self.paths, resolve_storage(moved, "alice"))
        self.assertEqual((self.output / PC_FILE).read_bytes(), data)
        self.assertEqual([path for path in moved.rglob("*.luvrec")], [])

    def test_missing_save_folder_uses_the_usual_message(self):
        self.save("100")
        shutil.rmtree(self.output)
        with self.assertRaises(UserValueError) as caught:
            export_records("alice", self.output)
        self.assertEqual(str(caught.exception), missing_media_help(self.paths))

    def test_device_id_is_made_once_and_kept(self):
        first = device_id()
        self.assertRegex(first, r"^[0-9a-f]{32}$")
        self.assertEqual(device_id(), first)
        (records_root() / "device-id").write_text("x", encoding="ascii")
        second = device_id()
        self.assertRegex(second, r"^[0-9a-f]{32}$")
        self.assertEqual(device_id(), second)


class ImportTests(ShareTestCase):
    def test_phone_records_are_merged_and_counted(self):
        self.save("100")

        def build(phone):
            phone.save("100")  # the same media, saved on the phone at another time
            phone.save("101")
            phone.save("102", kind="animated_gif")

        phone_package(self.output, "alice", build, made_at=T1)
        result = import_records("alice", self.output)
        self.assertEqual(result, {"message": "휴대폰 기록을 합쳤습니다. 새로 알게 된 미디어 2개.",
                                  "imported": 1, "new_media": 2})
        self.assertEqual(self.entries(), ["twitter100_1", "twitter101_1", "twitter102_animated_gif_1"])
        with self.store() as store:
            rows = {row["tweet_id"]: row for row in store.records()}
        self.assertEqual(rows["101"]["path"], str(self.output / "bob_101_1.jpg"))
        backups = _catalog_backups("alice", self.paths.record_dir)
        self.assertTrue((backups / f"history-{date.today():%Y%m%d}.sqlite3").is_file())
        self.assertTrue((self.paths.snapshot_dir / HISTORY).is_file())
        self.assertEqual(self.memory()["imported"], {"b" * 32: T1})

    def test_import_into_a_folder_with_no_records_yet(self):
        phone_package(self.output, "alice", lambda phone: phone.save("200"), made_at=T1)
        result = import_records("alice", self.output)
        self.assertEqual(result["message"], "휴대폰 기록을 합쳤습니다. 새로 알게 된 미디어 1개.")
        self.assertEqual(self.entries(), ["twitter200_1"])

    def test_a_new_downloaded_list_is_made_here_not_copied(self):
        package = phone_package(self.output, "alice", lambda phone: phone.save("220"), made_at=T1)
        archive = self.unpack(package, FLAT_ARCHIVE)
        with closing(sqlite3.connect(archive)) as db, db:
            db.execute("CREATE TRIGGER planted AFTER INSERT ON archive BEGIN DELETE FROM archive; END")
        with zipfile.ZipFile(package) as opened:
            members = {name: opened.read(name) for name in opened.namelist()}
        members[FLAT_ARCHIVE] = archive.read_bytes()
        with zipfile.ZipFile(package, "w") as rewritten:
            for name, data in members.items():
                rewritten.writestr(name, data)
        import_records("alice", self.output)
        self.assertEqual(self.entries(), ["twitter220_1"])
        self.assertEqual(table(self.paths.record_dir / FLAT_ARCHIVE, "sqlite_master", "type,name"),
                         [("table", "archive")])

    def test_all_targets_refused_is_an_error_with_the_reason(self):
        package = phone_package(self.output, "alice", lambda phone: phone.save("210"), made_at=T1)
        data = package.read_bytes()
        package.write_bytes(data[: len(data) // 2])
        with self.assertRaises(UserValueError) as caught:
            import_records("alice", self.output)
        self.assertEqual(str(caught.exception), DAMAGED)

    def test_second_import_changes_nothing(self):
        self.save("100")
        phone_package(self.output, "alice", lambda phone: [phone.save(t) for t in ("100", "101")], made_at=T1)
        import_records("alice", self.output)
        before = self.everything()
        result = import_records("alice", self.output)
        self.assertEqual(result["message"], "휴대폰 기록이 이미 모두 들어와 있습니다.")
        self.assertEqual(result["new_media"], 0)
        self.assertEqual(self.everything(), before)

    def test_only_the_other_kind_of_device_this_account_is_a_target(self):
        self.save("100")
        export_records("alice", self.output)
        phone_package(self.output, "bob", lambda phone: phone.save("300"), made_at=T1, phone="bob")
        for number, changes in enumerate(({"account": "bob"}, {"device": "PC"}, {"path_style": "windows"}), start=2):
            phone_package(self.output, "alice", lambda phone: phone.save("301"), made_at=T1, phone=f"odd{number}",
                          manifest_changes=changes, name=f"LuvBox 기록 (휴대폰, @alice) ({number}).luvrec")
        before = self.everything()
        with self.assertRaises(UserValueError) as caught:
            import_records("alice", self.output)
        self.assertEqual(str(caught.exception), NONE_FOUND)
        self.assertEqual(self.everything(), before)

    def test_conflict_copies_merge_only_the_newest(self):
        phone_package(self.output, "alice", lambda phone: phone.save("400"), made_at=T1, phone="early",
                      name="LuvBox 기록 (휴대폰, @alice) (1).luvrec")
        phone_package(self.output, "alice", lambda phone: phone.save("401"), made_at=T2, phone="late")
        result = import_records("alice", self.output)
        self.assertEqual(result["imported"], 1)
        self.assertEqual(self.entries(), ["twitter401_1"])
        self.assertEqual(self.memory()["imported"], {"b" * 32: T2})

    def test_newer_format_is_refused_and_records_stay(self):
        phone_package(self.output, "alice", lambda phone: phone.save("500"), made_at=T1)
        phone_package(self.output, "alice", lambda phone: phone.save("501"), made_at=T1, phone="future",
                      device_id="c" * 32, manifest_changes={"format": 2},
                      name="LuvBox 기록 (휴대폰, @alice) (2).luvrec")
        result = import_records("alice", self.output)
        self.assertEqual(result["message"], NEWER + " 휴대폰 기록을 합쳤습니다. 새로 알게 된 미디어 1개.")
        self.assertEqual(self.entries(), ["twitter500_1"])
        self.assertEqual(self.memory()["imported"], {"b" * 32: T1})

    def test_truncated_or_broken_file_is_refused_and_records_stay(self):
        self.save("100")
        package = phone_package(self.output, "alice", lambda phone: phone.save("510"), made_at=T1)
        good = package.read_bytes()
        before = self.everything()
        # Half a file, as a sync app leaves it while still copying.
        package.write_bytes(good[: len(good) // 2])
        with self.assertRaises(UserValueError) as caught:
            import_records("alice", self.output)
        self.assertEqual(str(caught.exception), DAMAGED)
        self.assertEqual(self.everything(), before)
        # A whole file whose records inside are damaged.
        package.write_bytes(good)
        with zipfile.ZipFile(package) as opened:
            members = {name: opened.read(name) for name in opened.namelist()}
        history = bytearray(members[HISTORY])
        history[4096:] = b"\xa5" * (len(history) - 4096)
        members[HISTORY] = bytes(history)
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as rewritten:
            for name, data in members.items():
                rewritten.writestr(name, data)
        with self.assertRaises(UserValueError) as caught:
            import_records("alice", self.output)
        self.assertEqual(str(caught.exception), DAMAGED)
        self.assertEqual(self.everything(), before)

    def test_unexpected_members_are_ignored(self):
        package = phone_package(self.output, "alice", lambda phone: phone.save("520"), made_at=T1)
        with zipfile.ZipFile(package, "a") as opened:
            for name in ("../evil.txt", "C:/evil.txt", "extra.bin", "sub/../../evil.txt"):
                opened.writestr(name, b"not for you")
        result = import_records("alice", self.output)
        self.assertEqual(result["message"], "휴대폰 기록을 합쳤습니다. 새로 알게 된 미디어 1개.")
        self.assertEqual([path for path in self.root.rglob("evil.txt")], [])
        self.assertEqual([path for path in self.root.rglob("extra.bin")], [])
        self.assertEqual([path.name for path in records_root().iterdir() if path.name.startswith(".share-")], [])

    def test_a_different_folder_layout_merges_with_a_warning(self):
        # What the phone saved under another layout does not stop this PC
        # downloading it again, so it is not counted as known here.
        phone_package(self.output, "alice", lambda phone: phone.save("600"), made_at=T1, folder_mode="author")
        result = import_records("alice", self.output, folder_mode="flat")
        self.assertEqual(result["message"], "휴대폰 기록이 이미 모두 들어와 있습니다. " + LAYOUT)
        self.assertEqual(self.entries("author"), ["twitter600_1"])

    def test_only_a_different_account_folder_choice_gives_no_warning(self):
        phone_package(self.output, "alice", lambda phone: phone.save("610"), made_at=T1,
                      manifest_changes={"separate_accounts": True})
        result = import_records("alice", self.output, folder_mode="flat")
        self.assertEqual(result["message"], "휴대폰 기록을 합쳤습니다. 새로 알게 된 미디어 1개.")

    def test_duplicate_groups_and_ai_data_on_this_pc_stay(self):
        self.save("700")
        history = self.paths.record_dir / HISTORY
        with closing(sqlite3.connect(history)) as db, db:
            db.execute("INSERT INTO image_hashes(folder_mode,tweet_id,num,media_type,filesize,file_hash,dhash,"
                       "cluster_id,updated_at) VALUES ('flat','700',1,'photo',9,'h','d',5,'2026-12-15T00:00:00')")
            db.execute("INSERT INTO ai_embeddings(folder_mode,tweet_id,num,media_type,embedding,confidence,"
                       "updated_at) VALUES ('flat','700',1,'photo',x'01',0.9,'2026-12-15T00:00:00')")
        kept = {name: table(history, name) for name in ("image_hashes", "ai_embeddings")}

        def planted(db):
            db.execute("INSERT INTO image_hashes(folder_mode,tweet_id,num,media_type,filesize,file_hash,dhash,"
                       "cluster_id,updated_at) VALUES ('flat','700',1,'photo',9,'o','o',2,'2026-12-16T00:00:00')")

        phone_package(self.output, "alice", lambda phone: phone.save("700"), made_at=T1, edit=planted)
        import_records("alice", self.output)
        self.assertEqual({name: table(history, name) for name in kept}, kept)

    def test_no_media_file_is_touched(self):
        self.save("800")
        (self.output / "sub").mkdir()
        (self.output / "sub" / "메모.txt").write_text("그대로", encoding="utf-8")
        phone_package(self.output, "alice", lambda phone: [phone.save(t) for t in ("800", "801")], made_at=T1)

        def media():
            return {name: value for name, value in tree(self.output).items()
                    if not name.endswith(".luvrec") and not name.startswith(".luvbox")}

        before = media()
        import_records("alice", self.output)
        self.assertEqual(media(), before)

    def test_the_memory_does_not_travel_in_a_merge(self):
        # Another PC's records, merged in through the shared folder, carry
        # what that PC took from a phone; this PC has taken nothing yet.
        self.save("900")
        other = self.root / "other-pc" / HISTORY
        other.parent.mkdir()
        shutil.copyfile(self.paths.record_dir / HISTORY, other)
        with closing(sqlite3.connect(other)) as db, db:
            db.execute("INSERT INTO catalog_meta(key,value) VALUES ('record_share',?)",
                       (json.dumps({"version": 1, "imported": {"d" * 32: T2}, "runs": [], "refused": []}),))
        _merge_database(HISTORY, self.paths.record_dir / HISTORY, other, allowed_roots=[self.paths.output_dir])
        self.assertIsNone(self.memory())



def deleted_on_phone(tweet):
    def build(phone):
        phone.save(tweet)
        phone.delete(tweet)
    return build


class IncomingDeletionTests(ShareTestCase):
    """What a phone deleted looks deleted here too, and stays as each device decided."""
    N, C = ("1000", 1, "photo"), ("1001", 1, "photo")

    def assert_looks_deleted_here(self, imported, control):
        with self.store() as store:
            missing = {(item["tweet_id"], item["num"], item["media_type"]): item for item in store.missing_media()}
            listed = {(row["tweet_id"], row["num"], row["media_type"])
                      for row in store.record_page(page_size=1000, include_deleted=False)["rows"]}
        for key in (imported, control):
            self.assertEqual((missing[key]["removed"], missing[key]["ignored"]), ("recycled", True), key)
            self.assertNotIn(key, listed)

    def rows(self, history, identity):
        """Every row about one media in a device's records, to compare."""
        with closing(sqlite3.connect(Path(history).as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return {name: sorted((dict(row) for row in db.execute(
                f"SELECT * FROM {name} WHERE tweet_id=? AND num=? AND media_type=?", identity)), key=repr)
                for name in ("media", "missing_choices", "deletion_items")}

    def test_deletion_from_the_phone_shows_as_deleted_when_this_pc_never_had_it(self):
        self.save("1001")
        self.delete_here("1001")
        phone_package(self.output, "alice", deleted_on_phone("1000"), made_at=T1)
        import_records("alice", self.output)
        self.assert_looks_deleted_here(self.N, self.C)

    def test_deletion_from_the_phone_shows_as_deleted_while_the_file_is_still_here(self):
        synced = self.save("1000")  # the sync app has not removed it here yet
        self.save("1001")
        with self.store() as store:
            store.import_legacy()  # this PC has saved before
        self.delete_here("1001")
        phone_package(self.output, "alice", deleted_on_phone("1000"), made_at=T1)
        import_records("alice", self.output)
        self.assert_looks_deleted_here(self.N, self.C)
        self.assertTrue(synced.is_file())
        with self.store() as store:
            store.import_legacy()  # as every save starts
        self.assert_looks_deleted_here(self.N, self.C)
        self.assertTrue(synced.is_file())

    def test_a_newer_save_here_is_not_undone(self):
        phone_package(self.output, "alice", deleted_on_phone("1000"), made_at=T1)
        saved = self.save("1000")  # saved here again after the phone deleted it
        import_records("alice", self.output)
        with self.store() as store:
            self.assertEqual([row["path"] for row in store.records() if row["tweet_id"] == "1000"], [str(saved)])

    def test_a_delete_the_phone_cut_short_is_not_applied(self):
        # The phone stopped before removing the file, so its records still
        # have the file; the finished entry alone changed nothing there.
        saved = self.save("1000")

        def build(phone):
            phone.save("1000")
            with phone.store() as store:
                row = phone.row(store, "1000")
                ident = store.begin_deletion("phone-batch", row, True, signature(row["path"]))
                store.finish_deletion(ident, "interrupted", "cut short")

        phone_package(self.output, "alice", build, made_at=T1)
        import_records("alice", self.output)
        with self.store() as store:
            self.assertEqual([row["path"] for row in store.records() if row["tweet_id"] == "1000"], [str(saved)])

    def test_round_trip_leaves_the_senders_deletion_as_it_was(self):
        self.save("1000")  # still here when this PC takes the phone's records
        package = phone_package(self.output, "alice", deleted_on_phone("1000"), made_at=T1)
        phone_history = self.unpack(package, HISTORY)
        before = self.rows(phone_history, self.N)
        import_records("alice", self.output)
        export_records("alice", self.output)
        phone_side_merge(phone_history, self.output / PC_FILE, PHONE_OUTPUT)
        self.assertEqual(self.rows(phone_history, self.N), before)

    def test_round_trip_leaves_the_pc_deletion_as_it_was(self):
        self.save("1000")
        package = phone_package(self.output, "alice", lambda phone: phone.save("1000"), made_at=T1)
        self.delete_here("1000")  # after the phone saved it; the phone still has its file
        history = self.paths.record_dir / HISTORY
        before = self.rows(history, self.N)
        export_records("alice", self.output)
        phone_history = self.unpack(package, HISTORY)
        phone_side_merge(phone_history, self.output / PC_FILE, PHONE_OUTPUT)
        mine, theirs = before["media"][0], self.rows(phone_history, self.N)["media"][0]
        self.assertEqual((theirs["path"], theirs["last_path"], theirs["missing_since"]),
                         ("", mine["last_path"], mine["missing_since"]))
        repack_package(package, phone_history, made_at=T2)
        import_records("alice", self.output)
        after = self.rows(history, self.N)
        self.assertEqual((after["media"], after["missing_choices"]), (before["media"], before["missing_choices"]))


class DecisionTests(ShareTestCase):
    """The later decision about a media wins on both devices, whatever the lists say."""
    N = ("1100", 1, "photo")
    LINE = "twitter1100_1"

    def choice(self):
        with closing(sqlite3.connect((self.paths.record_dir / HISTORY).as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT ignored,updated_at FROM missing_choices "
                              "WHERE tweet_id=? AND num=? AND media_type=?", self.N).fetchone()

    def review_pending(self):
        with closing(sqlite3.connect((self.paths.record_dir / HISTORY).as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT value FROM catalog_meta WHERE key='review_pending'").fetchone()
        return {tuple(item) for item in json.loads(row[0])} if row else set()

    def release_here(self):
        with self.store() as store:
            store.release_excluded([self.N])

    def test_a_box_off_delete_on_the_phone_keeps_the_media_out_here(self):
        # The phone deleted with the box off, and the sync app has removed the
        # file here already. Only the phone fetches it again (the owner's
        # choice): this PC keeps its line and does not look for the media.
        self.save("1100").unlink()

        def build(phone):
            phone.save("1100")
            phone.delete("1100", keep=False)

        phone_package(self.output, "alice", build, made_at=T1)
        import_records("alice", self.output)
        self.assertIn(self.LINE, self.entries())
        self.assertNotIn(self.N, self.review_pending())

    def test_a_box_off_delete_on_the_phone_keeps_out_media_never_saved_here(self):
        # The phone's list lost the line with its delete, so the merged lists
        # alone would let this PC's next full save fetch the media.
        self.save("100")

        def build(phone):
            phone.save("1100")
            phone.delete("1100", keep=False)

        phone_package(self.output, "alice", build, made_at=T1)
        import_records("alice", self.output)
        self.assertIn(self.LINE, self.entries())
        self.assertNotIn(self.N, self.review_pending())

    def test_a_box_off_delete_here_is_not_undone_by_the_union(self):
        # The phone saved it before this PC deleted it, and its list still has the line.
        phone_package(self.output, "alice", lambda phone: phone.save("1100"), made_at=T1)
        self.save("1100")
        self.delete_here("1100", keep=False)
        self.assertNotIn(self.LINE, self.entries())
        import_records("alice", self.output)
        self.assertNotIn(self.LINE, self.entries())
        self.assertNotIn(self.N, self.review_pending())   # as after the delete alone

    def test_a_box_off_delete_here_survives_the_round_trip(self):
        # The phone takes in this PC's delete and keeps the media out with its
        # line. The line comes back with the phone's lists; this PC made the
        # delete, so its full save may still fetch the media again.
        self.save("1100")
        package = phone_package(self.output, "alice", lambda phone: phone.save("1100"), made_at=T1)
        self.delete_here("1100", keep=False)
        export_records("alice", self.output)
        phone_history = self.unpack(package, HISTORY)
        phone_side_merge(phone_history, self.output / PC_FILE, PHONE_OUTPUT)
        repack_package(package, phone_history, made_at=T2)
        import_records("alice", self.output)
        self.assertNotIn(self.LINE, self.entries())
        self.assertNotIn(self.N, self.review_pending())

    def test_release_on_the_other_device_reaches_here_without_a_file(self):
        self.save("1100").unlink()

        def build(phone):
            phone.save("1100")
            phone.delete("1100")
            phone.release("1100")

        phone_package(self.output, "alice", build, made_at=T1)
        import_records("alice", self.output)
        self.assertNotIn(self.LINE, self.entries())
        self.assertIn(self.N, self.review_pending())

    def test_a_file_here_keeps_its_entry(self):
        self.save("1100")  # the sync app has not removed it here yet

        def build(phone):
            phone.save("1100")
            phone.delete("1100", keep=False)

        phone_package(self.output, "alice", build, made_at=T1)
        import_records("alice", self.output)
        self.assertIn(self.LINE, self.entries())
        self.assertNotIn(self.N, self.review_pending())

    def test_a_release_here_is_not_undone_by_the_union(self):
        # The phone kept it out earlier, and its list still has the line.
        phone_package(self.output, "alice", deleted_on_phone("1100"), made_at=T1)
        self.save("1100")
        self.delete_here("1100")
        self.release_here()
        self.assertNotIn(self.LINE, self.entries())
        import_records("alice", self.output)
        self.assertNotIn(self.LINE, self.entries())
        self.assertEqual(self.choice()[0], 0)

    def test_a_newer_keep_on_the_other_device_wins(self):
        self.save("1100")
        self.delete_here("1100")
        self.release_here()
        phone_package(self.output, "alice", deleted_on_phone("1100"), made_at=T1)
        import_records("alice", self.output)
        self.assertEqual(self.choice()[0], 1)
        self.assertIn(self.LINE, self.entries())

    def test_equal_times_keep_the_media_out(self):
        stamp = "2026-12-15T10:00:00.000000+09:00"
        with self.store():
            pass
        with closing(sqlite3.connect(self.paths.record_dir / HISTORY)) as db, db:
            db.execute("INSERT INTO missing_choices(tweet_id,num,media_type,ignored,updated_at) "
                       "VALUES ('1100',1,'photo',0,?)", (stamp,))

        def kept_out(db):
            db.execute("INSERT OR REPLACE INTO missing_choices(tweet_id,num,media_type,ignored,updated_at) "
                       "VALUES ('1100',1,'photo',1,?)", (stamp,))

        phone_package(self.output, "alice", lambda phone: phone.save("1100"), made_at=T1, edit=kept_out)
        import_records("alice", self.output)
        self.assertEqual(self.choice(), (1, stamp))
        self.assertIn(self.LINE, self.entries())

    def test_a_spent_release_is_not_applied_again(self):
        self.save("1100").unlink()

        def build(phone):
            phone.save("1100")
            phone.delete("1100")
            phone.release("1100")

        phone_package(self.output, "alice", build, made_at=T1)
        import_records("alice", self.output)
        self.assertNotIn(self.LINE, self.entries())
        self.save("1100")  # downloaded here again
        import_records("alice", self.output)  # the same file once more
        self.assertIn(self.LINE, self.entries())

    def test_a_release_the_other_device_already_used_is_spent(self):
        # The phone deleted with the box off and then downloaded it again;
        # its file is on its way here, so this PC must not fetch a second copy.
        def build(phone):
            phone.save("1100")
            phone.delete("1100", keep=False)
            phone.save("1100")

        phone_package(self.output, "alice", build, made_at=T1)
        import_records("alice", self.output)
        self.assertIn(self.LINE, self.entries())
        self.assertNotIn(self.N, self.review_pending())


def odd_layout_column(db):
    """Records whose layout column has another name, which no LuvBox writes."""
    db.execute("ALTER TABLE media RENAME COLUMN folder_mode TO layout")


def odd_times(db):
    """Times kept as bytes, which no LuvBox writes."""
    db.execute("UPDATE missing_choices SET updated_at=x'00ff'")
    db.execute("UPDATE deletion_items SET finished_at=x'00ff'")


def finished_run(db, started, signature):
    db.execute("INSERT INTO runs(folder_mode,started_at,finished_at,status,saved,skipped,size_skipped,visited,"
               "last_tweet_id,message,scan_mode,media_signature) VALUES ('flat',?,?,'finished',1,0,0,1,'','',"
               "'full',?)", (started, started.replace("T21:00", "T21:05"), signature))


class MergeFailureTests(ShareTestCase):
    """A file that cannot be merged is refused once, stops nothing and leaves no trace."""

    def test_a_file_that_cannot_be_merged_is_refused_and_remembered(self):
        self.save("100")
        phone_package(self.output, "alice", lambda phone: phone.save("510"), made_at=T1, edit=odd_layout_column)
        with self.assertRaises(UserValueError) as caught:
            import_records("alice", self.output)
        self.assertEqual(str(caught.exception), DAMAGED)
        # A save starting does not open it again until it changes.
        result = merge_shared_records(self.paths, device="PC", folder_mode="flat", only_changed=True)
        self.assertEqual((result.imported, result.lines, result.refused), (0, (), ()))

    def refused_without_a_trace(self, build, edit):
        self.save("100")
        phone_package(self.output, "alice", build, made_at=T1, edit=edit)
        before = self.everything()
        with self.assertRaises(UserValueError):
            import_records("alice", self.output)
        self.assertEqual(self.everything(), before)

    def test_records_in_another_shape_change_nothing(self):
        self.refused_without_a_trace(lambda phone: phone.save("510"), odd_layout_column)

    def test_a_file_failing_late_changes_nothing(self):
        # Fails after the records are merged, while the phone's deletion is applied.
        self.refused_without_a_trace(lambda phone: (phone.save("100"), phone.delete("100")), odd_times)

    def test_a_downloaded_list_made_by_a_failed_merge_goes_again(self):
        self.save("100", archive=False)   # records here, but no downloaded list yet
        phone_package(self.output, "alice", lambda phone: (phone.save("100"), phone.delete("100")), made_at=T1,
                      edit=odd_times)
        before = self.everything()
        self.assertIsNone(before[FLAT_ARCHIVE])
        with self.assertRaises(UserValueError):
            import_records("alice", self.output)
        self.assertEqual(self.everything(), before)

    def test_a_good_file_after_a_refused_one_is_merged_in_full(self):
        started = "2026-12-14T21:00:00.000000+09:00"
        self.save("100")
        phone_package(self.output, "alice", lambda phone: (phone.save("100"), phone.delete("100")), made_at=T1,
                      edit=lambda db: (finished_run(db, started, "x"), odd_times(db)))
        with self.assertRaises(UserValueError):
            import_records("alice", self.output)
        phone_package(self.output, "alice", lambda phone: None, made_at=T2,
                      edit=lambda db: finished_run(db, started, "x"))
        import_records("alice", self.output)
        self.assertEqual(foreign_runs(self.paths), {("flat", started)})   # still kept off this PC's list
        with self.store() as store:
            self.assertEqual([row["path"] for row in store.records() if row["tweet_id"] == "100"], [""])

    def test_a_file_that_cannot_be_opened_now_is_tried_again(self):
        self.save("100")
        phone_package(self.output, "alice", lambda phone: phone.save("510"), made_at=T1)
        real = zipfile.ZipFile

        def in_use(path, *args, **kwargs):
            if Path(path).suffix == ".luvrec":
                raise PermissionError(13, "in use by the sync app")
            return real(path, *args, **kwargs)

        with patch("luvbox.record_share.zipfile.ZipFile", side_effect=in_use), \
                self.assertRaises(UserValueError) as caught:
            import_records("alice", self.output)
        self.assertEqual(str(caught.exception), UNREADABLE)
        # Nothing is remembered against it: the next save opens it again.
        result = merge_shared_records(self.paths, device="PC", folder_mode="flat", only_changed=True)
        self.assertEqual((result.imported, result.refused), (1, ()))

    def test_records_here_in_use_are_put_back_and_tried_again(self):
        self.save("100")
        phone_package(self.output, "alice", lambda phone: [phone.save(tweet) for tweet in ("100", "511")],
                      made_at=T1)
        before = self.everything()
        busy = sqlite3.OperationalError("database is locked")
        busy.sqlite_errorcode, busy.sqlite_errorname = 5, "SQLITE_BUSY"
        with patch("luvbox.record_share._apply_rules", side_effect=busy):
            first = merge_shared_records(self.paths, device="PC", folder_mode="flat", only_changed=True)
        self.assertEqual((first.imported, first.refused), (0, (("휴대폰", "unreadable"),)))
        self.assertEqual(self.everything(), before)
        again = merge_shared_records(self.paths, device="PC", folder_mode="flat", only_changed=True)
        self.assertEqual((again.imported, again.refused), (1, ()))


class RunListTests(ShareTestCase):
    """The phone's saves come in with its records but stay off this PC's list of saves."""
    PHONE_STARTED = "2026-12-14T21:00:00.000000+09:00"
    PC_STARTED = "2026-12-13T21:00:00.000000+09:00"

    def started(self, paths):
        return [row["started_at"] for row in run_history.run_page(paths)["rows"]]

    def test_phone_saves_are_merged_but_not_listed(self):
        signature = JobOptions("alice", str(self.output)).validate().media_signature
        with self.store():
            pass
        with closing(sqlite3.connect(self.paths.record_dir / HISTORY)) as db, db:
            finished_run(db, self.PC_STARTED, signature)
        phone_package(self.output, "alice", lambda phone: phone.save("1200"), made_at=T1,
                      edit=lambda db: finished_run(db, self.PHONE_STARTED, signature))
        import_records("alice", self.output)
        self.assertEqual(self.started(self.paths), [self.PC_STARTED])
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertEqual(store.quick_scan_readiness("flat", signature), "ready")  # the phone's run counts

    def test_the_memory_follows_a_move_to_a_new_folder(self):
        phone_package(self.output, "alice", lambda phone: phone.save("1200"), made_at=T1,
                      edit=lambda db: finished_run(db, self.PHONE_STARTED, "x"))
        import_records("alice", self.output)
        folder = self.root / "새 폴더"
        folder.mkdir()
        moved = resolve_storage(folder, "alice")
        migrate_records(self.paths, moved)
        self.assertEqual(foreign_runs(moved), {("flat", self.PHONE_STARTED)})
        self.assertEqual(foreign_runs(moved), foreign_runs(self.paths))
        self.assertNotIn(self.PHONE_STARTED, self.started(moved))

if __name__ == "__main__":
    unittest.main()
