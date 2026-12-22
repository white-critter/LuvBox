"""Receipts, recovery after stopping, and explicit local photo matching."""
from contextlib import closing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401
from PIL import Image
from luvbox import relink, save_results as results
from luvbox.history import HistoryError, HistoryStore
from luvbox.storage import resolve_storage


class LibraryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        environment = patch.dict(os.environ, {"LOCALAPPDATA": str(self.base / "app")})
        environment.start()
        self.addCleanup(environment.stop)
        self.paths = resolve_storage(self.base / "내 사진", "writer")
        self.scope = results.scope("writer", self.paths.output_dir, False)

    def test_more_than_500_and_later_saves_keep_original_counts(self):
        rows = {(str(i), 1, "photo"): ("failed", "writer", 0, 0) for i in range(10, 761)}
        receipt, _ = results.begin(self.scope, 42, ())
        results.finish(self.scope, receipt, "stopped", 10, 2, rows, set())
        self.assertEqual(len(results.read(self.scope, run_id=42)[2]), 751)
        new, known = results.begin(self.scope, 43, ())
        self.assertEqual(known, set(rows))
        results.finish(self.scope, new, "finished", 750, 0, {}, set(list(rows)[1:]))
        _, run, pending = results.read(self.scope, receipt)
        self.assertEqual((run["failed"], len(pending), pending[0]["tweet"]), (751, 1, "10"))
        results.forget(self.scope, receipt)
        self.assertIsNone(results.read(self.scope, receipt)[1])

    def test_scope_retention_and_reopen_after_interruption(self):
        key = ("10", 1, "video")
        receipt, _ = results.begin(self.scope, 1, [key])
        results.remember_tail(self.scope, "missing", ["10_video_1"])
        for other in (results.scope("writer", self.paths.output_dir, True),
                      results.scope("other", self.paths.output_dir, False),
                      results.scope("writer", self.base / "다른 사진", False)):
            results.forget(other, receipt)
            self.assertFalse(results.read(other)[0])
            self.assertFalse(results.read_tail(other, "missing"))
        self.assertEqual(results.read_tail(self.scope, "missing"), {"10_video_1"})
        self.assertFalse(results.read_tail(self.scope, "excluded"))
        self.assertEqual(results.read(self.scope)[2][0]["reason"], "waiting")
        for i in range(results.KEEP):
            new, _ = results.begin(self.scope, i + 2, ())
            results.finish(self.scope, new, "finished", 0, 0, {}, set())
        runs, run, entries = results.read(self.scope, receipt)
        self.assertEqual((len(runs), run, entries), (20, None, []))
        results.forget(self.scope, new)
        self.assertIsNone(results.read(self.scope, new)[1])

    def test_size_limit_rechecked_and_already_saved_removed(self):
        receipt, _ = results.begin(self.scope, 1, ())
        results.finish(self.scope, receipt, "finished", 0, 0,
                       {("10", 1, "video"): ("size", "writer", 340 * 1048576, 200)}, set())
        rows = results.read(self.scope)[2]
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertFalse(results.available(rows, store, 300)[0]["eligible"])
            self.assertTrue(results.available(rows, store, 400)[0]["eligible"])
            path = self.paths.media_dir / "writer_10_video_1.mp4"
            path.write_bytes(b"clip")
            store.record_media("flat", dict(tweet_id="10", num=1, type="video", author={"name": "writer"}), path)
            self.assertFalse(results.available(rows, store, 400))

    def moved(self, store):
        self.key = ("10", 1, "photo")
        self.source = self.paths.media_dir / "writer_10_1.png"
        Image.new("RGB", (32, 32), "blue").save(self.source)
        store.record_media("flat", dict(tweet_id="10", num=1, type="photo", author={"name": "writer"}), self.source)
        store.toggle_favorite("flat", *self.key)
        store.add_tag("flat", *self.key, "여행")
        folder = self.paths.media_dir / "옮긴 사진"
        folder.mkdir()
        self.moved_path = self.source.rename(folder / "여름.png")
        self.original = self.moved_path.read_bytes()

    def test_relink_is_manual_preserves_annotations_and_leaves_files_alone(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            other = self.moved_path.with_name(self.source.name)
            other.write_bytes(self.original)
            taken = self.moved_path.with_name("이미 연결.png")
            taken.write_bytes(self.original)
            store.record_media("flat", dict(tweet_id="11", num=1, type="photo", author={"name": "writer"}), taken)
            (self.base / "밖.png").write_bytes(self.original)
            self.assertFalse(relink.candidates(store, self.key, lambda: True))
            found = relink.candidates(store, self.key)
            self.assertEqual([item.path for item, _ in found], [other, self.moved_path])
            self.assertEqual(store._lost_targets([self.key]), [self.key])
            relink.connect(store, found[1][0])
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertFalse(store._lost_targets([self.key]))
            self.assertTrue(store.is_favorite("flat", *self.key))
            self.assertIn("여행", [t["tag"] for t in store.item_tags("flat", *self.key)])
            self.assertNotIn(self.key, store.ignored_media())
            self.assertEqual(store._lost_locations(self.key)[0]["path"], str(self.moved_path))
            self.assertFalse(self.source.exists())
            for file in (self.moved_path, taken, other):
                self.assertEqual(file.read_bytes(), self.original)

    def test_a_known_different_picture_with_the_original_name_is_not_offered(self):
        from luvbox.duplicates import compute_file_hash
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            other = self.moved_path.with_name(self.source.name)
            Image.new("RGB", (32, 32), "red").save(other)
            store.save_image_hashes([("flat", *self.key, len(self.original), compute_file_hash(self.moved_path), "")])
            [(match, _)] = relink.candidates(store, self.key)
            self.assertEqual(match.path, self.moved_path)
            self.assertEqual(match.reason, "파일 내용 일치")
            relink.connect(store, match)
            self.assertFalse(store.get_image_hashes())

    def test_stale_candidate_returned_source_and_new_exclusion_are_protected(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            item = relink.candidates(store, self.key)[0][0]
            self.source.write_bytes(self.original)
            with self.assertRaises(HistoryError):
                relink.connect(store, item)
            self.source.unlink()
            self.moved_path.write_bytes(b"different")
            with self.assertRaises(HistoryError):
                relink.connect(store, item)
            self.moved_path.write_bytes(self.original)
            item = relink.candidates(store, self.key)[0][0]
            store.exclude_lost([self.key])
            with self.assertRaises(HistoryError):
                relink.connect(store, item)
            self.assertEqual(self.moved_path.read_bytes(), self.original)
            self.assertIn(self.key, store.ignored_media())
