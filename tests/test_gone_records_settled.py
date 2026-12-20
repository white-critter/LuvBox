"""A record that names a missing file gives up its place when nothing can be decided about it.

The gallery shows a "파일 없음" tile for a record whose file is gone, and the
missing-file list offers it for download or exclusion. That list leaves out a
media the person already excluded and one that is present under another record.
A record can still name a missing file in both cases (a list merged from another
device left 1,208 of them in one library): a tile nobody could clear. Each save
starts by putting such records away, the way an exclusion or a file found under
another layout does. Nothing is deleted, the person's choices stay as they are,
and a place that is only out of reach is never given up.
"""

from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401  Never open the user's app data.
from luvbox.history import HistoryStore
from luvbox.storage import resolve_storage

ACCOUNT = "offline"
PHOTO = "photo"
GIF = "animated_gif"
STEPS = 300  # hundreds of database steps: about 70 as written, about 1,600 when every record reads the table


class GoneRecords(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="luvbox-gone-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        environment = patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "appdata")})
        environment.start()
        self.addCleanup(environment.stop)
        self.paths = resolve_storage(self.root / "Likes", ACCOUNT)
        self.files = {}
        with closing(HistoryStore.for_storage(self.paths)) as store:
            store.import_legacy()                                  # the first import; later calls only tidy
            self.record(store, "flat", "101", "writer_101_1.jpg")              # a photo that is here
            # Excluded by the person, and its record still names the missing file.
            self.record(store, "flat", "301", "writer_301_1.jpg")
            store.save_image_hashes([("flat", "301", 1, PHOTO, 11, "digest-301", "", "")])
            self.assertEqual(store.remember_unreadable([("flat", "301", 1, PHOTO, 11, 5)]), 1)
            # Excluded through the other layout's record; a second record names a missing file.
            self.record(store, "author", "302", "writer_302_1.jpg")
            self.files[("author", "302")].unlink()
            self.assertEqual(store.exclude_lost([("302", 1, PHOTO)]), 1)
            self.record(store, "flat", "302", "other_302_1.jpg")
            # Here under one name; another record names a file that never came.
            self.record(store, "author", "401", "writer_401_1.gif", GIF)
            self.record(store, "flat", "401", "writer_401_gif_1.gif", GIF)
            self.assertTrue(store.toggle_favorite("flat", "401", 1, GIF))
            self.record(store, "flat", "501", "writer_501_1.jpg")              # deleted in Explorer, undecided
            self.record(store, "flat", "601", "writer_601_1.jpg")              # excluded once, but the file is here
            # Two real copies of one photo.
            self.record(store, "author", "701", "writer_701_1.jpg")
            self.record(store, "flat", "701", "copy_701_1.jpg")
            # Two records of one photo, both files deleted in Explorer, undecided.
            self.record(store, "author", "801", "writer_801_1.jpg")
            self.record(store, "flat", "801", "copy_801_1.jpg")
            # Excluded and here under one record; the other record names a missing file
            # and holds what the person set on the photo.
            self.record(store, "author", "901", "writer_901_1.jpg")
            self.record(store, "flat", "901", "other_901_1.jpg")
            self.assertTrue(store.toggle_favorite("flat", "901", 1, PHOTO))
            self.assertTrue(store.add_tag("flat", "901", 1, PHOTO, "bear"))
            # Saved under all three layouts; one file is left.
            self.record(store, "author", "951", "writer_951_1.jpg")
            self.record(store, "flat", "951", "flat_951_1.jpg")
            self.record(store, "date", "951", "date_951_1.jpg")
            store.set_missing_ignored([("301", 1, PHOTO), ("601", 1, PHOTO), ("901", 1, PHOTO)], True)
            store.set_missing_ignored([("501", 1, PHOTO)], False)               # a choice taken back
        for key in (("flat", "301"), ("flat", "302"), ("flat", "401"), ("flat", "501"),
                    ("author", "801"), ("flat", "801"), ("flat", "901"), ("flat", "951"), ("date", "951")):
            self.files[key].unlink()

    def record(self, store, mode, tweet, name, kind=PHOTO):
        path = self.paths.output_dir / name
        path.write_bytes(b"picture " + name.encode())
        self.files[(mode, tweet)] = path
        store.record_media(mode, {"tweet_id": tweet, "num": 1, "type": kind, "author": {"name": "writer"},
                                  "date": "2026-09-01T12:00:00+09:00"}, path)

    def store(self):
        return closing(HistoryStore.for_storage(self.paths, create_media=False))

    def listed(self, store):
        rows = store.record_page(0, 100, include_deleted=False)["rows"]
        return sorted((row["tweet_id"], row["folder_mode"]) for row in rows)

    def lost(self, store):
        return sorted(row["tweet_id"] for row in store.lost_media()["rows"])

    def row(self, store, mode, tweet):
        return store._db.execute("SELECT * FROM media WHERE folder_mode=? AND tweet_id=?", (mode, tweet)).fetchone()

    def table(self, store, name):
        return sorted(tuple(row) for row in store._db.execute("SELECT * FROM " + name))

    def test_before_a_save_the_tiles_are_there_and_the_list_cannot_offer_them(self):
        with self.store() as store:
            self.assertEqual(self.listed(store), [
                ("101", "flat"), ("301", "flat"), ("302", "flat"), ("401", "author"), ("401", "flat"),
                ("501", "flat"), ("601", "flat"), ("701", "author"), ("701", "flat"),
                ("801", "author"), ("801", "flat"), ("901", "author"), ("901", "flat"),
                ("951", "author"), ("951", "date"), ("951", "flat")])
            self.assertEqual(self.lost(store), ["501", "801"])

    def test_a_save_puts_them_away_and_leaves_the_rest(self):
        with self.store() as store:
            records = store._db.execute("SELECT COUNT(*) FROM media").fetchone()[0]
            store.import_legacy()
            self.assertEqual(self.listed(store), [
                ("101", "flat"), ("401", "author"), ("501", "flat"), ("601", "flat"),
                ("701", "author"), ("701", "flat"), ("801", "author"), ("801", "flat"),
                ("901", "author"), ("951", "author")])
            # The undecided ones are still offered, and nothing was deleted.
            self.assertEqual(self.lost(store), ["501", "801"])
            self.assertEqual(store.lost_count(), 2)
            self.assertEqual(store._db.execute("SELECT COUNT(*) FROM media").fetchone()[0], records)

    def test_an_excluded_photo_keeps_where_its_file_was(self):
        with self.store() as store:
            store.import_legacy()
            for mode, tweet in (("flat", "301"), ("flat", "302")):
                row = self.row(store, mode, tweet)
                self.assertEqual((row["path"], row["last_path"], row["filesize"]),
                                 ("", str(self.files[(mode, tweet)]), None), tweet)
                self.assertTrue(row["missing_since"], tweet)
            # A hash of a file that is gone no longer takes part in duplicate groups.
            self.assertIsNone(store._db.execute("SELECT 1 FROM image_hashes WHERE tweet_id='301'").fetchone())
            # Nor is it kept as a photo the classifier could not read.
            self.assertIsNone(store._db.execute("SELECT 1 FROM ai_unreadable WHERE tweet_id='301'").fetchone())
            # The record put away earlier is as it was.
            self.assertEqual(self.row(store, "author", "302")["last_path"], str(self.files[("author", "302")]))

    def test_the_persons_choices_are_not_changed(self):
        with self.store() as store:
            before = self.table(store, "missing_choices")
            store.import_legacy()
            self.assertEqual(self.table(store, "missing_choices"), before)
            self.assertEqual(store.excluded_media()["total"], 4)

    def test_a_photo_here_under_another_name_is_listed_once_with_what_was_set_on_it(self):
        with self.store() as store:
            kept = tuple(self.row(store, "author", "401"))
            store.import_legacy()
            row = self.row(store, "flat", "401")
            self.assertEqual((row["path"], row["last_path"]), ("", str(self.files[("flat", "401")])))
            self.assertEqual(tuple(self.row(store, "author", "401")), kept)
            self.assertTrue(store.is_favorite("author", "401", 1, GIF))

    def test_an_excluded_photo_that_is_here_keeps_what_was_set_on_the_record_put_away(self):
        with self.store() as store:
            kept = tuple(self.row(store, "author", "901"))
            store.import_legacy()
            row = self.row(store, "flat", "901")
            self.assertEqual((row["path"], row["last_path"]), ("", str(self.files[("flat", "901")])))
            self.assertEqual(tuple(self.row(store, "author", "901")), kept)
            self.assertTrue(store.is_favorite("author", "901", 1, PHOTO))
            self.assertEqual([tuple(tag) for tag in store._db.execute(
                "SELECT tag,source FROM media_tags WHERE folder_mode='author' AND tweet_id='901'")], [("bear", "user")])

    def test_a_photo_saved_under_three_layouts_is_listed_once(self):
        with self.store() as store:
            store.import_legacy()
            for mode in ("flat", "date"):
                row = self.row(store, mode, "951")
                self.assertEqual((row["path"], row["last_path"]), ("", str(self.files[(mode, "951")])), mode)
            self.assertEqual(self.row(store, "author", "951")["path"], str(self.files[("author", "951")]))

    def test_a_record_that_found_its_file_meanwhile_is_left_alone(self):
        # Another window's save may write between the look and the change.
        with self.store() as store:
            found = self.paths.output_dir / "found_301_1.jpg"
            found.write_bytes(b"found meanwhile")
            real = store._write_batches

            def late(items, apply):
                if any(isinstance(item, tuple) and item[1] == "301" for item in items):
                    with store._db:
                        store._db.execute("UPDATE media SET path=? WHERE folder_mode='flat' AND tweet_id='301'",
                                          (str(found),))
                real(items, apply)

            with patch.object(store, "_write_batches", side_effect=late):
                store.import_legacy()
            row = self.row(store, "flat", "301")
            self.assertEqual((row["path"], row["missing_since"]), (str(found), ""))
            self.assertIsNotNone(store._db.execute("SELECT 1 FROM image_hashes WHERE tweet_id='301'").fetchone())
            self.assertEqual(self.row(store, "flat", "302")["path"], "")

    def test_an_unfinished_removal_is_still_closed_after_its_place_was_given_up(self):
        # 601 is excluded and its file is here. A removal is begun, the file goes, and the app stops.
        with self.store() as store:
            row = dict(self.row(store, "flat", "601"))
            info = self.files[("flat", "601")].stat()
            store.begin_deletion("offline-batch", row, True, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
            self.files[("flat", "601")].unlink()
            store.import_legacy()
            self.assertEqual(self.row(store, "flat", "601")["path"], "")
            self.assertEqual(store.reconcile_deletions(), {"interrupted": 1, "missing": 1})
            row = self.row(store, "flat", "601")
            self.assertEqual((row["path"], row["last_path"]), ("", str(self.files[("flat", "601")])))
            self.assertEqual(store.pending_deletions(), [])
            self.assertNotIn(("601", "flat"), self.listed(store))
            self.assertIn(("601", 1, PHOTO), store.ignored_media())

    def test_files_that_exist_and_undecided_missing_files_keep_their_records(self):
        with self.store() as store:
            before = {key: tuple(self.row(store, *key)) for key in (
                ("flat", "101"), ("flat", "601"), ("author", "701"), ("flat", "701"), ("flat", "501"),
                ("author", "801"), ("flat", "801"), ("author", "901"), ("author", "951"))}
            store.import_legacy()
            self.assertEqual({key: tuple(self.row(store, *key)) for key in before}, before)

    def test_doing_it_again_changes_nothing(self):
        with self.store() as store:
            store.import_legacy()
            before = self.table(store, "media")
            store.import_legacy()
            self.assertEqual(self.table(store, "media"), before)

    def test_a_drive_that_is_not_connected_keeps_every_place(self):
        with self.store() as store:
            before = self.table(store, "media")
            with patch.object(HistoryStore, "_drive_disconnected", staticmethod(lambda path, cache=None: True)):
                store.import_legacy()
            self.assertEqual(self.table(store, "media"), before)

    def test_a_record_in_a_former_folder_keeps_its_place(self):
        with self.store() as store:
            real = store.is_download_path
            with patch.object(store, "is_download_path",
                              side_effect=lambda path: "_301_" not in str(path) and "_401_" not in str(path)
                              and real(path)):
                store.import_legacy()
            self.assertEqual(self.row(store, "flat", "301")["path"], str(self.files[("flat", "301")]))
            self.assertEqual(self.row(store, "flat", "401")["path"], str(self.files[("flat", "401")]))
            self.assertEqual(self.row(store, "flat", "302")["path"], "")

    def test_a_missing_media_folder_is_not_every_file_deleted(self):
        moved = self.paths.output_dir.with_name("Likes moved")
        self.paths.output_dir.rename(moved)
        try:
            with closing(HistoryStore(self.paths.record_dir, media_dir=self.paths.media_dir,
                                      output_dir=self.paths.output_dir, legacy_dir=self.paths.legacy_dir)) as store:
                before = self.table(store, "media")
                store.import_legacy()
                self.assertEqual(self.table(store, "media"), before)
        finally:
            moved.rename(self.paths.output_dir)

    def test_a_file_that_returns_to_its_place_is_connected_again(self):
        with self.store() as store:
            choices = self.table(store, "missing_choices")
            store.import_legacy()
            self.files[("flat", "301")].write_bytes(b"put back by hand")
            store.import_legacy()
            row = self.row(store, "flat", "301")
            self.assertEqual((row["path"], row["missing_since"]), (str(self.files[("flat", "301")]), ""))
            self.assertIn(("301", "flat"), self.listed(store))
            # It stays excluded: only the person takes an exclusion back.
            self.assertEqual(self.table(store, "missing_choices"), choices)


class EveryFileThere(unittest.TestCase):
    """A library saved under two layouts with every file there: the usual case, passed at every save."""

    COPIES = 60

    def test_two_whole_copies_cost_one_look_at_each_file_and_a_lookup_by_key(self):
        folder = tempfile.TemporaryDirectory(prefix="luvbox-gone-")
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        environment = patch.dict(os.environ, {"LOCALAPPDATA": str(root / "appdata")})
        environment.start()
        self.addCleanup(environment.stop)
        paths = resolve_storage(root / "Likes", ACCOUNT)
        with closing(HistoryStore.for_storage(paths)) as store:
            store.import_legacy()
            for number in range(self.COPIES):
                for mode, name in (("author", f"writer_{number}_1.jpg"), ("flat", f"copy_{number}_1.jpg")):
                    place = paths.output_dir / name
                    place.write_bytes(b"picture")
                    store.record_media(mode, {"tweet_id": str(5000 + number), "num": 1, "type": PHOTO,
                                              "author": {"name": "writer"}, "date": "2026-09-01T12:00:00+09:00"}, place)
            before = sorted(tuple(row) for row in store._db.execute("SELECT * FROM media"))
            steps = []
            store._db.set_progress_handler(lambda: steps.append(1), 100)
            try:
                with patch.object(HistoryStore, "_deletion_path_absent") as careful, \
                        patch("luvbox.history.os.path.lexists", side_effect=os.path.lexists) as looks:
                    store._settle_gone_records()
            finally:
                store._db.set_progress_handler(None, 0)
            self.assertEqual(sorted(tuple(row) for row in store._db.execute("SELECT * FROM media")), before)
            # The careful check is for a file that one look did not find.
            careful.assert_not_called()
            self.assertEqual(looks.call_count, 2 * self.COPIES)
            # Each record finds its other by key. Reading the whole table for
            # every record took over twenty times as many steps here, and 80
            # seconds at each save for a library of 14,000 records.
            self.assertLess(len(steps), STEPS)


if __name__ == "__main__":
    unittest.main()
