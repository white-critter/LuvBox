"""The media folder is moved or renamed in Explorer and chosen again at its new place.

Through the application's own steps (ApplicationController._prepare_save, then
the real worker with the offline fakes of tests.test_core). Until 1.10.7 the new
place started from the records copy inside the folder: every photo showed as
"파일 없음" and no save connected them again.
"""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests import test_core
from luvbox import core
from luvbox.core import JobOptions
from luvbox.history import HistoryStore
from luvbox.qt_app import ApplicationController
from luvbox.qt_library import LibraryRepository, _Request
from luvbox.storage import migrate_records, resolve_storage

ROWS = [(str(1000 + index), 1, "photo", "alice", f"2026-09-{1 + index:02d}T12:00:00") for index in range(12)]


class _Provider:
    def register(self, key, path):
        pass


class MovedFolderTests(unittest.TestCase):
    setUp = test_core.CoreTests.setUp
    tearDown = test_core.CoreTests.tearDown
    set_session = test_core.CoreTests.set_session

    def save(self, options, rows=ROWS):
        test_core.FakeHttpDownloader.downloaded = []
        events = []
        with patch("gallery_dl.extractor.find", side_effect=lambda url: test_core.FakeLikesExtractor(url, rows)), \
                patch("gallery_dl.downloader.find", return_value=test_core.FakeHttpDownloader):
            code = core.run_worker(options, events.append)
        self.assertEqual(events[-1]["type"], "finished")
        return code, events[-1], len(test_core.FakeHttpDownloader.downloaded)

    def gallery(self, output):
        """Tiles, tiles with their file, and tiles showing "파일 없음"."""
        repository = LibraryRepository()
        repository.provider = _Provider()
        repository.configure(_Request(generation=1, account="myaccount", output_dir=str(output),
                                      separate_accounts=False))
        try:
            total, rows = repository.read("1", 0, 500)
        finally:
            repository.configure(None)
        self.assertTrue(all("favorite" not in row for row in rows))
        return (total, sum(not row["missing"] for row in rows), sum(row["missing"] for row in rows))

    def store(self, output):
        return closing(HistoryStore.for_storage(resolve_storage(output, "myaccount", False), create_media=False))

    def chosen(self, output, consents):
        snapshot = {"account": "myaccount", "output_dir": str(output), "folder_mode": "flat", "scan_mode": "quick",
                    "include_videos": False, "include_gifs": False, "max_video_mb": 200, "separate_accounts": False,
                    "gif_format": "gif", "gif_size": "original", "confirm_each": False,
                    "record_locations": {"myaccount": str(self.output)}}
        return ApplicationController._prepare_save(snapshot, set(consents))

    def library(self):
        """Twelve saved photos, five of them recorded under two folder layouts with one path, as real libraries are."""
        options = JobOptions("@MyAccount", str(self.output), folder_mode="flat", include_videos=False,
                             include_gifs=False, separate_accounts=False)
        code, done, fetched = self.save(options)
        self.assertEqual((code, fetched), (0, 12), done.get("message"))
        with self.store(self.output) as store:
            for row in store.records()[:5]:
                store.record_media("author", {"tweet_id": row["tweet_id"], "num": row["num"], "type": "photo",
                                              "author": {"name": "alice"}}, row["path"], status="existing")
        # A later ordinary save writes the records copy into the folder.
        self.save(replace(options, scan_mode="quick"))
        self.assertEqual(self.gallery(self.output), (12, 12, 0))
        return options

    def move(self):
        moved = self.base / "photos-moved"
        self.output.rename(moved)                       # what the person does in Explorer
        return moved

    @staticmethod
    def legacy_mark(store, tweet):
        with store._db as db:
            db.execute("CREATE TABLE IF NOT EXISTS favorites(folder_mode, tweet_id, num, media_type)")
            db.execute("INSERT INTO favorites VALUES('flat', ?, 1, 'photo')", (tweet,))

    def assert_no_marks(self, store):
        self.assertFalse(store._db.execute("SELECT 1 FROM sqlite_master WHERE name='favorites'").fetchone())

    def test_the_photos_stay_connected_without_importing_retired_marks(self):
        self.library()
        with self.store(self.output) as store:
            self.legacy_mark(store, "1003")
        moved = self.move()
        asked = self.chosen(moved, ())
        self.assertEqual(asked.get("choice"), "relocate")
        prepared = self.chosen(moved, {"relocate"})
        self.assertIn("options", prepared)
        # Every photo is there once with its file.
        self.assertEqual(self.gallery(moved), (12, 12, 0))
        with self.store(moved) as store:
            rows = store.records()
            self.assertEqual(len(rows), 17)                               # 12 files, 5 of them twice
            self.assertTrue(all(Path(row["path"]).is_relative_to(moved) for row in rows))
            self.assert_no_marks(store)
            self.assertEqual(store.lost_count(), 0)
        # The next save has nothing to fetch again and changes nothing.
        code, done, fetched = self.save(prepared["options"])
        self.assertEqual((code, fetched, done["saved"]), (0, 0, 0), done.get("message"))
        self.assertEqual(self.gallery(moved), (12, 12, 0))
        self.assertEqual(len(list(moved.glob("*.jpg"))), 12)

    def test_importing_an_earlier_snapshot_retains_missing_records_but_not_retired_marks(self):
        self.library()
        older = self.base / "earlier-location"
        older.mkdir()
        picture = older / "alice_99_1.jpg"
        picture.write_bytes(b"earlier photo")
        with self.store(older) as store:
            store.record_media("flat", {"tweet_id": "99", "num": 1, "type": "photo"}, picture)
            picture.unlink()
            store.import_legacy(refresh=True)
        migrate_records(resolve_storage(older, "myaccount"), resolve_storage(self.output, "myaccount"))
        with self.store(self.output) as store:
            self.legacy_mark(store, "1001")
        moved = self.move()
        with self.store(moved) as store:
            earlier = store.media_record("flat", {"tweet_id": "99", "num": 1})
            self.assertEqual((earlier["path"], Path(earlier["last_path"])), ("", picture.resolve()))
        prepared = self.chosen(moved, {"relocate"})
        self.assertIn("options", prepared)
        self.assertEqual(self.gallery(moved), (13, 12, 1))
        with self.store(moved) as store:
            self.assert_no_marks(store)

    def test_different_retired_marks_in_both_locations_do_not_block_relocation(self):
        options = self.library()
        self.save(replace(options, scan_mode="quick"))
        with self.store(self.output) as store:
            self.legacy_mark(store, "1003")

        moved = self.move()
        with self.store(moved) as store:
            self.assertEqual(len(store.records()), 17)
            self.legacy_mark(store, "1004")
        self.assertIn("options", self.chosen(moved, {"relocate"}))
        self.assertEqual(self.gallery(moved), (12, 12, 0))
        with self.store(moved) as store:
            self.assert_no_marks(store)

    def test_a_file_that_is_not_at_the_new_place_keeps_its_old_record(self):
        self.library()
        moved = self.move()
        with self.store(self.output) as store:
            gone = next(row for row in store.records() if row["tweet_id"] == "1007")
        (moved / Path(gone["path"]).name).unlink()
        self.assertIn("options", self.chosen(moved, {"relocate"}))
        self.assertEqual(self.gallery(moved), (12, 11, 1))
        with self.store(moved) as store:
            left = [row for row in store.records() if not Path(row["path"]).is_relative_to(moved)]
        # Only that photo's records (it may have one per folder layout) still name the old place.
        self.assertEqual({(row["tweet_id"], row["path"]) for row in left}, {("1007", gone["path"])})

    def test_the_records_of_the_old_place_are_left_as_they_were(self):
        self.library()
        before = resolve_storage(self.output, "myaccount", False).record_dir
        names = sorted(path.name for path in before.iterdir())
        moved = self.move()
        self.chosen(moved, {"relocate"})
        self.assertEqual(sorted(path.name for path in before.iterdir()), names)
        with closing(HistoryStore(before, media_dir=self.output, output_dir=self.output)) as store:
            self.assertEqual(len(store.records()), 17)

    def test_a_place_that_already_has_its_own_records_keeps_them(self):
        """Choosing again a folder this PC already keeps records for must not replace those records."""
        self.library()
        other = self.base / "other-place"
        other.mkdir()
        with self.store(other) as store:
            picture = other / "bob_2000_1.jpg"
            picture.write_bytes(b"picture")
            store.record_media("flat", {"tweet_id": "2000", "num": 1, "type": "photo", "author": {"name": "bob"}},
                               picture)
        self.output.rename(self.base / "gone")
        self.assertIn("options", self.chosen(other, {"relocate"}))
        with self.store(other) as store:
            self.assertEqual([row["tweet_id"] for row in store.records()], ["2000"])

if __name__ == "__main__":
    unittest.main()
