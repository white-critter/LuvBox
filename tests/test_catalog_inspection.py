"""The duplicate count and view always agree."""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox.history import HistoryStore


class _Store(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.store = HistoryStore(self.root)
        self.addCleanup(self.store.close)

    def photo(self, tweet, content=b"image-sample"):
        path = self.root / f"a_{tweet}_1.jpg"
        path.write_bytes(content)
        self.store.record_media("flat", {"tweet_id": str(tweet), "num": 1, "type": "photo", "author": "a"}, path)
        return ("flat", str(tweet), 1, "photo")


class DuplicateCountMatchesTheViewTests(_Store):
    def test_counting_duplicates_does_not_rank_photos(self):
        first, second = self.photo(91), self.photo(92)
        self.store.save_image_hashes([(*first, 12, "same", "0123456789abcdef"),
                                      (*second, 12, "same", "0123456789abcdef")])
        self.store.save_clusters([[first, second]])
        total = self.store.duplicate_page(0, 100)["total"]

        def deny_ranking(action, _first, second, *_):
            if action == sqlite3.SQLITE_FUNCTION and second == "row_number":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.store._db.set_authorizer(deny_ranking)
        try:
            self.assertEqual(self.store.duplicate_counts(), total)
        finally:
            self.store._db.set_authorizer(None)

    def test_hashes_of_a_scan_that_never_grouped_are_not_counted(self):
        """A stopped scan has saved hashes but no groups: the chip must not promise photos the view cannot list."""
        first, second, third = self.photo(101), self.photo(102), self.photo(103, b"another")
        self.store.save_image_hashes([(*first, 12, "same", "0123456789abcdef"),
                                      (*second, 12, "same", "0123456789abcdef"),
                                      (*third, 7, "other", "fedcba9876543210")])
        self.assertEqual(self.store.duplicate_page(0, 100)["total"], 0)
        self.assertEqual(self.store.duplicate_counts(), 0)
        # Once the scan has grouped them, both say the same again.
        self.store.save_clusters([[first, second]])
        self.assertEqual(self.store.duplicate_page(0, 100)["total"], 2)
        self.assertEqual(self.store.duplicate_counts(), 2)

    def test_a_group_whose_other_file_is_gone_counts_nothing(self):
        first, second = self.photo(201), self.photo(202)
        self.store.save_image_hashes([(*first, 12, "same", "0123456789abcdef"),
                                      (*second, 12, "same", "0123456789abcdef")])
        self.store.save_clusters([[first, second]])
        self.assertEqual(self.store.duplicate_counts(), 2)
        with self.store._db:
            self.store._db.execute("UPDATE media SET path='' WHERE tweet_id='202'")
        self.assertEqual((self.store.duplicate_counts(), self.store.duplicate_page(0, 100)["total"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
