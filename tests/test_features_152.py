import unittest
import tempfile
import pathlib
from contextlib import closing
from datetime import datetime, timezone
from PIL import Image

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox.history import HistoryStore
from luvbox.storage import resolve_storage
from luvbox.duplicates import compute_dhash, hamming_distance
from luvbox.qt_library import LibraryRepository, _Request, _format_size


class Features152Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp_dir.name)
        self.paths = resolve_storage(self.root / "Test152", "offline")

    def tearDown(self):
        self.temp_dir.cleanup()

    def register(self, key, path):
        pass

    def test_format_size(self):
        self.assertEqual(_format_size(None), "")
        self.assertEqual(_format_size(0), "")
        self.assertEqual(_format_size(500), "500 B")
        self.assertEqual(_format_size(1024), "1.0 KB")
        self.assertEqual(_format_size(1536), "1.5 KB")
        self.assertEqual(_format_size(1024 * 1024), "1.0 MB")
        self.assertEqual(_format_size(1024 * 1024 * 1024 * 2), "2.00 GB")

    def test_library_overview_statistics(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            p1 = self.paths.output_dir / "user1_101_1.jpg"
            p2 = self.paths.output_dir / "user2_102_1.jpg"
            Image.new("RGB", (50, 50), color="blue").save(p1)
            Image.new("RGB", (50, 50), color="yellow").save(p2)
            store.record_media("flat", {"tweet_id": "101", "num": 1, "type": "photo", "author": {"name": "user1"},
                                        "date": datetime(2026, 8, 15, tzinfo=timezone.utc)}, p1)
            store.record_media("flat", {"tweet_id": "102", "num": 1, "type": "photo", "author": {"name": "user2"},
                                        "date": datetime(2026, 9, 20, tzinfo=timezone.utc)}, p2)

        repo = LibraryRepository()
        self.addCleanup(repo.configure, None)
        repo.provider = self
        req = _Request(generation=1, account="offline", output_dir=str(self.paths.output_dir), separate_accounts=False)
        repo.configure(req)

        stats = repo.overview(1)
        self.assertIsInstance(stats, dict)
        self.assertEqual(stats["files"], 2)
        self.assertIn("formatted_bytes", stats)
        self.assertEqual(stats["photo"], 2)
        self.assertEqual(len(stats["authors"]), 2)
        authors = {a["author"] for a in stats["authors"]}
        self.assertEqual(authors, {"user1", "user2"})
        months = {m["month"] for m in stats["monthly"]}
        self.assertIn("2026-08", months)
        self.assertIn("2026-09", months)

    def test_preview_metadata_and_hashtags(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            p = self.paths.output_dir / "artist_501_1.jpg"
            Image.new("RGB", (128, 64), color="orange").save(p)
            store.record_media("flat", {"tweet_id": "501", "num": 1, "type": "photo", "author": {"name": "art_creator"},
                                        "date": datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)}, p)
            store.record_tweets([("501", "Great artwork! #art #digital")])

        repo = LibraryRepository()
        self.addCleanup(repo.configure, None)
        repo.provider = self
        req = _Request(generation=1, account="offline", output_dir=str(self.paths.output_dir), separate_accounts=False)
        repo.configure(req)

        selected = repo.selected("g1_flat_501_1_photo", 1)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["author"], "art_creator")
        self.assertIn("128×64", selected["public_info"])
        self.assertIn("artist_501_1.jpg", selected["public_info"])
        self.assertEqual(selected["body"], "Great artwork! #art #digital")
        self.assertNotIn("hashtags", selected)

    def test_similar_image_detection_and_progress(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            # Original 100x100
            p_orig = self.paths.output_dir / "dup_601_1.jpg"
            img = Image.new("RGB", (100, 100), color="teal")
            for x in range(30, 70):
                for y in range(30, 70):
                    img.putpixel((x, y), (255, 0, 0))
            img.save(p_orig, "JPEG", quality=95)

            # Resized 60x60
            p_resized = self.paths.output_dir / "dup_602_1.jpg"
            img_small = img.resize((60, 60), Image.Resampling.LANCZOS)
            img_small.save(p_resized, "JPEG", quality=85)

            # Unrelated image
            p_unrelated = self.paths.output_dir / "dup_603_1.jpg"
            img_diff = Image.new("RGB", (100, 100), color="white")
            for x in range(10, 20):
                for y in range(10, 20):
                    img_diff.putpixel((x, y), (0, 0, 0))
            img_diff.save(p_unrelated, "JPEG", quality=90)

            store.record_media("flat", {"tweet_id": "601", "num": 1, "type": "photo", "author": "u1"}, p_orig)
            store.record_media("flat", {"tweet_id": "602", "num": 1, "type": "photo", "author": "u2"}, p_resized)
            store.record_media("flat", {"tweet_id": "603", "num": 1, "type": "photo", "author": "u3"}, p_unrelated)

        dh1 = compute_dhash(p_orig)
        dh2 = compute_dhash(p_resized)
        dist = hamming_distance(dh1, dh2)
        self.assertLessEqual(dist, 4)

        repo = LibraryRepository()
        self.addCleanup(repo.configure, None)
        repo.provider = self
        req = _Request(generation=1, account="offline", output_dir=str(self.paths.output_dir), separate_accounts=False)
        repo.configure(req)

        progress_calls = []
        def on_progress(cur, tot):
            progress_calls.append((cur, tot))

        # A resized copy is not an identical file, so the default scan leaves it alone.
        self.assertEqual(repo.scan_duplicates(1, progress_callback=on_progress), 0)
        self.assertTrue(len(progress_calls) > 0)
        self.assertEqual(repo.duplicate_copy_keys(1), [])
        # Asked to, the scan compares the pixels of photos with close hashes and groups the same picture.
        compared = []
        dup_count = repo.scan_duplicates(1, near=True, compare_callback=lambda done, total: compared.append((done, total)))
        self.assertEqual(dup_count, 2)
        self.assertEqual(compared[-1], (1, 1))

        # A resized copy has bytes of its own (1.10.4): it groups, but is not offered as a copy to clear.
        self.assertEqual(repo.duplicate_copy_keys(1), [])
        # The larger file (601) is still the one the group keeps.
        with closing(HistoryStore.for_storage(self.paths)) as store:
            ranks = {row["tweet_id"]: row["cluster_rank"] for row in store.duplicate_page(0, 10)["rows"]}
        self.assertEqual(ranks, {"601": 1, "602": 2})

    def test_overview_and_repository_duplicate_counts_match(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            p1 = self.paths.output_dir / "u1_701_1.jpg"
            p2 = self.paths.output_dir / "u1_702_1.jpg"
            im = Image.new("RGB", (48, 48), color="navy")
            im.save(p1)
            im.save(p2)
            store.record_media("flat", {"tweet_id": "701", "num": 1, "type": "photo", "author": "u1"}, p1)
            store.record_media("flat", {"tweet_id": "702", "num": 1, "type": "photo", "author": "u1"}, p2)

        repo = LibraryRepository()
        self.addCleanup(repo.configure, None)
        repo.provider = self
        req = _Request(generation=1, account="offline", output_dir=str(self.paths.output_dir), separate_accounts=False)
        repo.configure(req)

        self.assertEqual(repo.scan_duplicates(1), 2)
        self.assertEqual(repo.duplicate_counts(1), 2)

        stats = repo.overview(1)
        self.assertEqual(stats["duplicates"], 2)
        self.assertNotIn("ai_categories", stats)
        self.assertNotIn("user_tags", stats)


if __name__ == "__main__":
    unittest.main()
