"""Rules for records that travel between this PC and a phone."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox.history import HistoryStore
from luvbox.record_share_rules import (apply_incoming_deletions, in_other_notation, local_style,
                                       prepare_incoming_history, repoint_path, same_path)
from luvbox.storage import _merge_database

HISTORY = ".luvbox-history.sqlite3"
PHONE_OUTPUT = "/storage/emulated/0/DCIM/퍼리"


class RepointTests(unittest.TestCase):
    PC = dict(source_output=r"D:\Google Drive\사진\퍼리", source_style="windows")
    PHONE = dict(source_output="/storage/emulated/0/DCIM/퍼리", source_style="posix")
    TO_PHONE = dict(local_output="/storage/emulated/0/DCIM/퍼리", local_style="posix")
    TO_PC = dict(local_output=r"D:\Google Drive\사진\퍼리", local_style="windows")

    def test_windows_paths_move_under_the_phone_folder(self):
        self.assertEqual(repoint_path(r"D:\Google Drive\사진\퍼리\bob_1_1.jpg", **self.PC, **self.TO_PHONE),
                         "/storage/emulated/0/DCIM/퍼리/bob_1_1.jpg")
        self.assertEqual(repoint_path(r"d:/google drive/사진/퍼리/alice/a b_2_1.mp4", **self.PC, **self.TO_PHONE),
                         "/storage/emulated/0/DCIM/퍼리/alice/a b_2_1.mp4")

    def test_phone_paths_move_under_the_pc_folder(self):
        self.assertEqual(repoint_path("/storage/emulated/0/DCIM/퍼리/2026-12/c_3_1.gif", **self.PHONE, **self.TO_PC),
                         r"D:\Google Drive\사진\퍼리\2026-12\c_3_1.gif")

    def test_anything_outside_the_save_folder_becomes_empty(self):
        for raw in ("/storage/emulated/0/DCIM/퍼리2/x.jpg", "/storage/emulated/0/DCIM/퍼리/../x.jpg",
                    "/storage/emulated/0/DCIM/퍼리", "relative/x.jpg", "",
                    "/storage/emulated/0/dcim/퍼리/x.jpg"):   # posix keeps case
            self.assertEqual(repoint_path(raw, **self.PHONE, **self.TO_PC), "", raw)
        for raw in (r"\\server\share\퍼리\x.jpg", r"D:\Other\x.jpg", r"D:\Google Drive\사진\퍼리\..\x.jpg", "x.jpg"):
            self.assertEqual(repoint_path(raw, **self.PC, **self.TO_PHONE), "", raw)

    def test_names_this_device_cannot_hold_become_empty(self):
        # A phone name may hold "\" or ":"; on this PC it would split into new
        # parts, and "..\" would climb out of the save folder.
        for raw in ("/storage/emulated/0/DCIM/퍼리/..\\..\\x.jpg", "/storage/emulated/0/DCIM/퍼리/a\\b.jpg",
                    "/storage/emulated/0/DCIM/퍼리/c:x.jpg", "/storage/emulated/0/DCIM/퍼리/.../x.jpg",
                    "/storage/emulated/0/DCIM/퍼리//x.jpg"):
            self.assertEqual(repoint_path(raw, **self.PHONE, **self.TO_PC), "", raw)

    def test_same_path_follows_each_style(self):
        self.assertTrue(same_path(r"D:\A\b.jpg", "d:/a/B.JPG", "windows"))
        self.assertFalse(same_path("/a/b.jpg", "/a/B.jpg", "posix"))
        self.assertTrue(same_path("/a/b.jpg", "/a/b.jpg", "posix"))
        self.assertFalse(same_path("", "", "windows"))
        self.assertFalse(same_path(r"D:\A\..\b.jpg", r"D:\b.jpg", "windows"))

    def test_this_device_style(self):
        self.assertEqual(local_style(), "windows" if os.name == "nt" else "posix")


class NotationTests(unittest.TestCase):
    def test_a_place_in_the_other_notation(self):
        self.assertTrue(in_other_notation("/storage/emulated/0/DCIM/퍼리/a_1_1.jpg", "windows"))
        self.assertFalse(in_other_notation("D:\\Google Drive\\사진\\a_1_1.jpg", "windows"))
        self.assertFalse(in_other_notation("\\\\server\\share\\a_1_1.jpg", "windows"))
        for place in ("D:\\Google Drive\\사진\\a_1_1.jpg", "d:/사진/a_1_1.jpg", "\\\\server\\share\\a_1_1.jpg"):
            self.assertTrue(in_other_notation(place, "posix"), place)
        self.assertFalse(in_other_notation("/storage/emulated/0/DCIM/퍼리/a_1_1.jpg", "posix"))
        self.assertFalse(in_other_notation("", "posix"))
        self.assertFalse(in_other_notation("relative/a_1_1.jpg", "windows"))


class DeletionWorkTests(unittest.TestCase):
    """The phone's deletions are applied with work in step with their number, not its square."""

    COUNT = 3000

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        protection = patch("luvbox.protection.state_directory", return_value=self.root / "pc" / "request-protection")
        protection.start()
        self.addCleanup(protection.stop)
        self.output = self.root / "사진"
        for side in ("pc", "phone"):
            with closing(HistoryStore(self.root / side)):
                pass   # the tables this version makes

    def test_work_follows_the_number_of_deletions(self):
        tweets = [str(10000 + number) for number in range(self.COUNT)]
        with closing(sqlite3.connect(self.root / "pc" / HISTORY)) as db, db:
            db.executemany("INSERT INTO media(folder_mode,tweet_id,num,media_type,filename,path,status,record_source,"
                           "updated_at) VALUES ('flat',?,1,'photo',?,?,'saved','saved','2026-12-15T00:00:00')",
                           [(tweet, f"bob_{tweet}_1.jpg", str(self.output / f"bob_{tweet}_1.jpg")) for tweet in tweets])
        with closing(sqlite3.connect(self.root / "phone" / HISTORY)) as db, db:
            sent = [(tweet, f"{PHONE_OUTPUT}/bob_{tweet}_1.jpg") for tweet in tweets]
            db.executemany("INSERT INTO media(folder_mode,tweet_id,num,media_type,filename,path,last_path,"
                           "missing_since,status,record_source,updated_at) VALUES ('flat',?,1,'photo','x','',?,"
                           "'2026-12-15T00:00:01','saved','saved','2026-12-15T00:00:01')", sent)
            db.executemany("INSERT INTO deletion_items(id,batch_id,tweet_id,num,media_type,folder_mode,path,filename,"
                           "signature,created_at,finished_at,status,recycle_path,keep_deleted) VALUES ('d'||?,'b',?,1,"
                           "'photo','flat',?,'x','[]','2026-12-15T00:00:00','2026-12-15T00:00:01','recycled','',1)",
                           [(tweet, tweet, path) for tweet, path in sent])
        steps = [0]

        def count():
            steps[0] += 1
            return 0

        manifest = {"output_dir": PHONE_OUTPUT, "path_style": "posix"}
        with closing(sqlite3.connect(self.root / "pc" / HISTORY)) as target, \
                closing(sqlite3.connect((self.root / "phone" / HISTORY).as_uri() + "?mode=ro", uri=True)) as incoming:
            for db in (target, incoming):
                db.set_progress_handler(count, 1000)
            with target:
                apply_incoming_deletions(target, incoming, manifest, str(self.output), local_style())
            marked = target.execute("SELECT COUNT(*) FROM media WHERE path=''").fetchone()[0]
        self.assertEqual(marked, self.COUNT)   # every deletion still applied
        self.assertLess(steps[0], 3 * self.COUNT)   # thousands of SQLite steps per deletion when each read the table


class IncomingCopyTests(unittest.TestCase):
    """A phone's records, unpacked on this PC, are made safe to merge."""

    MANIFEST = {"device": "휴대폰", "output_dir": PHONE_OUTPUT, "path_style": "posix"}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        protection = patch("luvbox.protection.state_directory", return_value=self.root / "pc" / "request-protection")
        protection.start()
        self.addCleanup(protection.stop)
        self.output = self.root / "사진"
        self.output.mkdir()
        phone = self.root / "phone"
        with closing(HistoryStore(phone)):
            pass   # the tables this version makes
        self.copy = phone / HISTORY

    def write(self, sql, *rows):
        with closing(sqlite3.connect(self.copy)) as db, db:
            db.executemany(sql, rows or [()])

    def media(self, tweet, path, last_path="", missing_since=""):
        self.write("INSERT INTO media(folder_mode,tweet_id,num,media_type,filename,path,last_path,missing_since,"
                   "status,record_source,updated_at) VALUES ('flat',?,1,'photo',?,?,?,?,'saved','saved',"
                   "'2026-12-15T00:00:00')",
                   (tweet, f"bob_{tweet}_1.jpg", path, last_path, missing_since))

    def deletion(self, ident, tweet, path, status, recycle_path=""):
        self.write("INSERT INTO deletion_items(id,batch_id,tweet_id,num,media_type,folder_mode,path,filename,"
                   "signature,created_at,finished_at,status,recycle_path,keep_deleted) "
                   "VALUES (?,'b',?,1,'photo','flat',?,?,'[]','2026-12-15T00:00:00',?,?,?,1)",
                   (ident, tweet, path, f"bob_{tweet}_1.jpg",
                    None if status == "pending" else "2026-12-15T00:00:01", status, recycle_path))

    def read(self, sql):
        with closing(sqlite3.connect(self.copy)) as db:
            return db.execute(sql).fetchall()

    def prepare(self):
        prepare_incoming_history(self.copy, self.MANIFEST, str(self.output), "windows")

    def test_rows_with_files_point_into_this_save_folder(self):
        self.media("1", PHONE_OUTPUT + "/bob_1_1.jpg", last_path=PHONE_OUTPUT + "/bob_1_1.jpg")
        self.media("2", "/storage/emulated/0/Download/bob_2_1.jpg", last_path="/storage/emulated/0/Download/bob_2_1.jpg")
        self.prepare()
        rows = dict((tweet, (path, last)) for tweet, path, last in self.read("SELECT tweet_id,path,last_path FROM media"))
        self.assertEqual(rows["1"], (str(self.output / "bob_1_1.jpg"), str(self.output / "bob_1_1.jpg")))
        self.assertEqual(rows["2"], ("", ""))

    def test_removed_rows_keep_the_senders_notation(self):
        self.media("3", "", last_path=PHONE_OUTPUT + "/bob_3_1.jpg", missing_since="2026-12-15T00:00:01")
        self.deletion("d3", "3", PHONE_OUTPUT + "/bob_3_1.jpg", "recycled", recycle_path="/storage/emulated/0/.Trash/x")
        self.prepare()
        self.assertEqual(self.read("SELECT path,last_path,missing_since FROM media"),
                         [("", PHONE_OUTPUT + "/bob_3_1.jpg", "2026-12-15T00:00:01")])
        self.assertEqual(self.read("SELECT path,recycle_path FROM deletion_items"), [(PHONE_OUTPUT + "/bob_3_1.jpg", "")])

    def test_device_tables_are_emptied(self):
        self.write("INSERT INTO image_hashes(folder_mode,tweet_id,num,media_type,filesize,file_hash,dhash,"
                   "cluster_id,updated_at) VALUES ('flat','1',1,'photo',9,'h','d',7,'x')")
        self.write("INSERT INTO ai_embeddings(folder_mode,tweet_id,num,media_type,embedding,confidence,updated_at) "
                   "VALUES ('flat','1',1,'photo',x'00',0.5,'x')")
        self.write("INSERT INTO ai_unreadable(folder_mode,tweet_id,num,media_type,filesize,mtime_ns,updated_at) "
                   "VALUES ('flat','1',1,'photo',9,1,'x')")
        self.prepare()
        for name in ("image_hashes", "ai_embeddings", "ai_unreadable"):
            self.assertEqual(self.read(f"SELECT * FROM {name}"), [], name)

    def test_unfinished_deletions_do_not_travel(self):
        self.media("4", PHONE_OUTPUT + "/bob_4_1.jpg")
        self.deletion("d4", "4", PHONE_OUTPUT + "/bob_4_1.jpg", "pending")
        self.deletion("d5", "5", PHONE_OUTPUT + "/bob_5_1.jpg", "failed")
        self.deletion("d6", "6", PHONE_OUTPUT + "/bob_6_1.jpg", "cancelled")
        self.prepare()
        self.assertEqual(self.read("SELECT id FROM deletion_items"), [])
        # This PC merges the copy and settles unfinished deletions as a save start does.
        receiver = self.root / "pc" / "records" / "alice"
        with closing(HistoryStore(receiver, media_dir=self.output, output_dir=self.output)):
            pass
        _merge_database(HISTORY, receiver / HISTORY, self.copy, allowed_roots=[str(self.output)])
        with closing(HistoryStore(receiver, media_dir=self.output, output_dir=self.output)) as store:
            self.assertEqual(store.reconcile_deletions(), {"interrupted": 0, "missing": 0})
            [row] = [row for row in store.records() if row["tweet_id"] == "4"]
            self.assertEqual(row["path"], str(self.output / "bob_4_1.jpg"))

    def test_triggers_are_dropped_before_any_change(self):
        self.media("7", PHONE_OUTPUT + "/bob_7_1.jpg")
        self.write("CREATE TRIGGER planted AFTER UPDATE ON media BEGIN "
                   "INSERT INTO favorites(folder_mode,tweet_id,num,media_type,created_at) "
                   "VALUES ('flat','999',1,'photo','x'); END")
        self.prepare()
        self.assertEqual(self.read("SELECT name FROM sqlite_master WHERE type='trigger'"), [])
        self.assertEqual(self.read("SELECT * FROM favorites"), [])
        self.assertEqual(self.read("SELECT path FROM media"), [(str(self.output / "bob_7_1.jpg"),)])


if __name__ == "__main__":
    unittest.main()
