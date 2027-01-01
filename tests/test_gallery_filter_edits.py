"""Editing a filter's marks must not hide the last page behind stale rows."""
from contextlib import closing
from pathlib import Path
import tempfile
import time
import unittest

from tests import app_data_isolation  # noqa: F401
from PySide6.QtCore import QCoreApplication
from luvbox.history import HistoryStore
from luvbox.qt_library import LibraryController
from luvbox.storage import resolve_storage


class GalleryFilterEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="luvbox-filter-edit-")
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.paths = resolve_storage(self.output, "offline")
        with closing(HistoryStore.for_storage(self.paths)) as store:
            for number in range(101, 108):
                path = self.output / f"offline_{number}_1.jpg"
                path.write_bytes(b"fixture")
                store.record_media("flat", {"tweet_id": str(number), "num": 1,
                                           "type": "photo", "author": "offline"}, path)
        self.library = LibraryController()
        self.library.model._batch_size = 3
        self.addCleanup(self.close)
        self.library.setLibrary("offline", str(self.output), False)
        self.wait(lambda: not self.library.model.busy and self.library.model.count == 3)

    def wait(self, predicate):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.003)
        self.fail("gallery did not settle")

    def close(self):
        self.library.shutdown()
        self.wait(lambda: self.library.shutdownComplete)

    def open_first(self):
        self.wait(lambda: not self.library.model.busy and self.library.model.count == 3)
        key = self.library.model._rows[0]["key"]
        self.library.selectItem(key)
        self.wait(lambda: not self.library.selectionBusy and self.library.selectedKey == key)
        return key.split("_")[2]

    def assert_remaining(self, removed, total=6):
        self.wait(lambda: not self.library.model.busy)
        while self.library.model.canFetchMore():
            self.library.model.loadMore()
            self.wait(lambda: not self.library.model.busy)
        actual = {row["key"].split("_")[2] for row in self.library.model._rows}
        self.assertEqual(actual, {str(n) for n in range(101, 108)} - {removed})
        self.assertEqual(self.library.model.total, total)
        self.assertEqual(len(list(self.output.glob("*.jpg"))), 7)

    def remove_from_catalog(self):
        key = self.library.selectedKey
        with closing(HistoryStore.for_storage(self.paths)) as store, store._db as db:
            db.execute("DELETE FROM media WHERE tweet_id=?", (key.split("_")[2],))
        self.assertTrue(self.library.removeDeleted([key]))

    def test_removal_updates_the_filtered_list_and_preserves_the_last_page(self):
        self.library.search("offline")
        removed = self.open_first()
        self.remove_from_catalog()
        self.assert_remaining(removed)

    def test_an_edit_that_takes_a_photo_out_of_the_filter_keeps_the_place_in_the_list(self):
        """1.10.5 read the list again: back to the top, the preview closed. Now only that tile goes."""
        resets = []
        self.library.model.modelReset.connect(lambda: resets.append(1))
        self.library.search("offline")
        self.wait(lambda: not self.library.model.busy and self.library.model.count == 3)
        self.library.model.loadMore()                      # the person has scrolled on: six tiles
        self.wait(lambda: not self.library.model.busy and self.library.model.count == 6)
        rows = [row["key"] for row in self.library.model._rows]
        self.library.selectItem(rows[4])                    # the fifth photo is open
        self.wait(lambda: not self.library.selectionBusy and self.library.selectedKey == rows[4])
        before = len(resets)
        self.remove_from_catalog()
        self.wait(lambda: not self.library.selectionBusy and self.library.selectedKey == rows[5])
        self.assertEqual(len(resets), before)               # the list was not read again
        self.assertEqual([row["key"] for row in self.library.model._rows],
                         rows[:4] + rows[5:])
        self.assert_remaining(rows[4].split("_")[2])

    def test_only_picks_still_eligible_as_copies_survive_a_change_of_keeper(self):
        import hashlib
        keys = [("flat", str(n), 1, "photo") for n in range(101, 104)]
        with closing(HistoryStore.for_storage(self.paths)) as store:
            store.save_image_hashes([(*key, 7, hashlib.sha256(b"fixture").hexdigest(), "0" * 16)
                                     for key in keys])
            store.save_clusters([keys], rule="exact")
        library = self.library
        library.setDuplicateOnly(True)

        def items():
            self.wait(lambda: not library.model.busy and not library.duplicatesSettling
                      and library.model.count == 3 and bool(library.duplicateGroups))
            return library.duplicateGroups[0]["items"]

        self.assertTrue(items()[0]["keeper"])
        self.assertEqual(library.selectDuplicateCopies(), 2)
        with closing(HistoryStore.for_storage(self.paths)) as store, store._db as db:
            db.execute("UPDATE image_hashes SET filesize=10 WHERE tweet_id='102'")
        library._duplicate_marks_changed("")
        current = items()
        self.assertTrue(current[0]["keeper"])
        self.assertFalse(library.isSelected(current[0]["key"]))
        self.assertEqual(library.selectedKeys, [current[2]["key"]])
        self.assertIn("선택을 해제했습니다", library.status)
        # A repeated refresh must not turn an automatic pick into an explicit selection.
        library._duplicate_marks_changed("")
        self.assertTrue(items()[0]["keeper"])
        with closing(HistoryStore.for_storage(self.paths)) as store, store._db as db:
            db.execute("UPDATE image_hashes SET filesize=20 WHERE tweet_id='101'")
        library._duplicate_marks_changed("")
        self.assertTrue(items()[0]["keeper"])
        self.assertEqual(library.selectedKeys, [])

    def test_near_duplicate_copies_only_allows_subcopy_deletion_with_near_keeper(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            rows = store.records()
            p0 = next(r for r in rows if r["tweet_id"] == "103")
            p1 = next(r for r in rows if r["tweet_id"] == "102")
            p2 = next(r for r in rows if r["tweet_id"] == "101")
            for p, content in ((p0["path"], b"alpha" * 30), (p1["path"], b"beta" * 20), (p2["path"], b"beta" * 20)):
                Path(p).write_bytes(content)
            import hashlib
            h_a = hashlib.sha256(b"alpha" * 30).hexdigest()
            h_b = hashlib.sha256(b"beta" * 20).hexdigest()
            store.save_image_hashes([
                ("flat", "103", 1, "photo", 150, h_a, "0" * 16),
                ("flat", "102", 1, "photo", 80, h_b, "0" * 16),
                ("flat", "101", 1, "photo", 80, h_b, "0" * 16),
            ])
            store.set_duplicate_rule("near")
            store.save_clusters([[("flat", "103", 1, "photo"), ("flat", "102", 1, "photo"), ("flat", "101", 1, "photo")]])
        self.library.setDuplicateOnly(True)
        self.wait(lambda: not self.library.model.busy and self.library.model.count == 3)
        subcopy_key = next(r["key"] for r in self.library.model._rows if r["key"].endswith("_101_1_photo"))
        near_key = next(r["key"] for r in self.library.model._rows if r["key"].endswith("_102_1_photo"))
        manifest = self.library._repository.deletion_manifest([subcopy_key, near_key])
        self.assertEqual(manifest["kept"], 0)
        by_id = {m["tweet_id"]: m for m in manifest["rows"]}
        self.assertEqual(by_id["101"]["_copy_near"], False)
        self.assertIn(by_id["102"]["path"], by_id["101"]["_copy_keepers"])
        self.assertEqual(by_id["102"]["_copy_near"], True)


if __name__ == "__main__":
    unittest.main()
