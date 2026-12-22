"""Duplicates are identical files; "nearly identical" needs the pixels to agree as well."""
from contextlib import closing
from itertools import combinations
from pathlib import Path
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFilter

from tests import app_data_isolation  # noqa: F401  Never open the user's app data.
from luvbox import duplicates
from luvbox.duplicates import (ScanCancelled, cluster_images, compute_dhash, compute_file_hash, hamming_distance,
                               nearly_identical, pixel_vector)
from luvbox.history import HistoryStore
from luvbox.qt_library import LibraryRepository, _Request
from luvbox.storage import resolve_storage


def _photo(seed, size=(900, 700)):
    """A busy synthetic picture: blurred colour blocks with discs on top."""
    import random

    randomizer = random.Random(seed)
    image = Image.new("RGB", (9, 7))
    image.putdata([tuple(randomizer.randrange(256) for _ in range(3)) for _ in range(63)])
    image = image.resize(size, Image.Resampling.BICUBIC)
    draw = ImageDraw.Draw(image)
    for _ in range(25):
        x, y, radius = randomizer.randrange(size[0]), randomizer.randrange(size[1]), randomizer.randrange(20, 120)
        draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill=tuple(randomizer.randrange(256) for _ in range(3)))
    return image.filter(ImageFilter.GaussianBlur(2))


def _caption(text):
    """The same template with a different line of text: alike on average, different locally."""
    image = Image.new("RGB", (900, 700), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((80, 80, 820, 380), fill=(228, 228, 228))
    for index, letter in enumerate(text):
        draw.rectangle((90 + index * 34, 470, 116 + index * 34, 540), fill="black" if ord(letter) % 2 else "gray")
    return image


class NearIdenticalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="luvbox-duplicate-rules-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def save(self, name, image, **options):
        path = self.root / name
        image.save(path, **options)
        return path

    def item(self, path, key=None, favorite=False):
        return {"key": key or path.stem, "path": path, "file_hash": compute_file_hash(path),
                "dhash": compute_dhash(path), "filesize": path.stat().st_size, "favorite": favorite}

    def test_the_same_picture_at_another_quality_or_size_matches(self):
        original = _photo(1)
        first = pixel_vector(self.save("a.jpg", original, quality=95))
        for name, image, options in (
                ("b.jpg", original, {"quality": 40}),
                ("c.jpg", original.resize((450, 350), Image.Resampling.LANCZOS), {"quality": 80}),
                ("d.png", original, {}),
                ("e.webp", original.resize((300, 233), Image.Resampling.LANCZOS), {"quality": 75})):
            with self.subTest(name=name):
                self.assertTrue(nearly_identical(first, pixel_vector(self.save(name, image, **options))))

    def test_pictures_that_only_look_alike_do_not_match(self):
        original = _photo(1)
        first = pixel_vector(self.save("a.jpg", original, quality=95))
        marked = original.copy()
        ImageDraw.Draw(marked).rectangle((720, 620, 880, 680), fill="white")
        shifted = original.transform(original.size, Image.Transform.AFFINE, (1, 0, 12, 0, 1, 0))
        for name, image in (("other.jpg", _photo(2)), ("watermark.jpg", marked), ("shift.jpg", shifted),
                            ("crop.jpg", original.crop((30, 20, 870, 680))),
                            ("wide.jpg", original.crop((0, 60, 900, 640))),
                            ("flip.jpg", original.transpose(Image.Transpose.FLIP_LEFT_RIGHT))):
            with self.subTest(name=name):
                self.assertFalse(nearly_identical(first, pixel_vector(self.save(name, image, quality=92))))
        # The case that made a plain average useless: one template, two captions.
        one = pixel_vector(self.save("caption-1.png", _caption("hello world 12345")))
        two = pixel_vector(self.save("caption-2.png", _caption("hello there 67890")))
        self.assertFalse(nearly_identical(one, two))
        self.assertFalse(nearly_identical(first, None))
        self.assertIsNone(pixel_vector(self.root / "missing.jpg"))

    def test_a_pixel_doubled_picture_is_only_a_comparison_candidate(self):
        import random

        # Fine, high-contrast pixels expose rounding from the intermediate reduction.
        data = random.Random(20261222).randbytes(32 * 24 * 3)
        with Image.frombytes("RGB", (32, 24), data) as pattern:
            with pattern.resize((128, 96), Image.Resampling.NEAREST) as small:
                first = self.save("small.png", small)
                with small.resize((256, 192), Image.Resampling.NEAREST) as large:
                    second = self.save("large.png", large)
                    ImageDraw.Draw(large).rectangle((24, 18, 55, 47), fill="white")
                    edited = self.save("edited.png", large)
        items = [self.item(first, favorite=True), self.item(second), self.item(edited)]
        self.assertEqual(cluster_images(items), [])
        self.assertTrue(nearly_identical(pixel_vector(first), pixel_vector(second)))
        self.assertFalse(nearly_identical(pixel_vector(first), pixel_vector(edited)))
        groups = cluster_images(items, near=True)
        self.assertEqual([[row["key"] for row in group] for group in groups], [["small", "large"]])

    def test_groups_are_identical_files_unless_near_is_asked_for(self):
        original = _photo(3)
        first = self.save("first.jpg", original, quality=95)
        twin = self.root / "twin.jpg"
        twin.write_bytes(first.read_bytes())
        smaller = self.save("smaller.jpg", original.resize((450, 350), Image.Resampling.LANCZOS), quality=80)
        different = self.save("different.jpg", _photo(4), quality=90)
        items = [self.item(path) for path in (first, twin, smaller, different)]
        self.assertLessEqual(hamming_distance(items[0]["dhash"], items[2]["dhash"]), 4)

        exact = cluster_images(items)
        self.assertEqual([sorted(entry["key"] for entry in group) for group in exact], [["first", "twin"]])

        seen = []
        near = cluster_images(items, near=True, progress=lambda done, total: seen.append((done, total)))
        self.assertEqual([sorted(entry["key"] for entry in group) for group in near],
                         [["first", "smaller", "twin"]])
        self.assertEqual(seen[-1][0], seen[-1][1])
        # A favorite is kept first, then the larger file.
        items[2]["favorite"] = True
        self.assertEqual(cluster_images(items, near=True)[0][0]["key"], "smaller")

    def test_black_silhouettes_use_the_alpha_channel_and_still_find_real_resizes(self):
        square = Image.new("RGBA", (256, 256))
        circle = square.copy()
        ImageDraw.Draw(square).rectangle((16, 16, 239, 239), fill="black")
        ImageDraw.Draw(circle).ellipse((16, 16, 239, 239), fill="black")
        a = self.save("square.png", square)
        b = self.save("circle.png", circle)
        c = self.save("half.png", square.resize((128, 128)))
        self.assertEqual(compute_dhash(a), compute_dhash(b))
        self.assertFalse(nearly_identical(pixel_vector(a), pixel_vector(b)))
        cache = duplicates._GreyCache()
        self.assertFalse(duplicates.same_in_detail(a, b, greys=cache))
        self.assertTrue(duplicates.same_in_detail(a, c, greys=cache))
        groups = cluster_images([self.item(path) for path in (b, c, a)], near=True)
        self.assertEqual([sorted(entry["key"] for entry in group) for group in groups], [["half", "square"]])

    def test_small_changes_to_a_transparent_mask_are_checked_at_full_size(self):
        image = Image.new("LA", (640, 640), (0, 0))
        ImageDraw.Draw(image).rectangle((32, 32, 605, 605), fill=(0, 255))
        a = self.save("mask.png", image)
        ImageDraw.Draw(image).rectangle((300, 300, 305, 305), fill=(0, 0))
        b = self.save("cutout.png", image)
        self.assertTrue(nearly_identical(pixel_vector(a), pixel_vector(b)))
        self.assertFalse(duplicates.same_in_detail(a, b))
        self.assertEqual(cluster_images([self.item(a), self.item(b)], near=True), [])

    def test_palette_and_transparency_keys_are_preserved_in_detail(self):
        mono = Image.new("P", (128, 128))
        mono.putpalette([0, 0, 0, 0, 0, 0])
        ImageDraw.Draw(mono).rectangle((32, 32, 95, 95), fill=1)
        palette = self.save("palette.png", mono, transparency=0)
        rgb = Image.new("RGB", mono.size, "white")
        ImageDraw.Draw(rgb).rectangle((32, 32, 95, 95), fill="black")
        keyed = self.save("keyed.png", rgb, transparency=(255, 255, 255))
        opaque = self.save("opaque.png", rgb)
        self.assertTrue(duplicates.same_in_detail(palette, keyed))
        self.assertFalse(duplicates.same_in_detail(keyed, opaque))

    def test_an_animation_needs_matching_file_bytes_even_with_an_old_first_frame_hash(self):
        cover = Image.new("RGB", (100, 100), "white")
        for suffix in ("png", "gif", "webp"):
            with self.subTest(suffix=suffix):
                a, b = [self.save(colour + "." + suffix, cover, save_all=True, duration=100,
                                  append_images=[Image.new("RGB", cover.size, colour)])
                        for colour in ("red", "blue")]
                self.assertIsNone(pixel_vector(a))
                self.assertFalse(duplicates.same_in_detail(a, b))
                self.assertEqual(compute_dhash(a), "")
                twin = self.root / ("twin." + suffix)
                twin.write_bytes(a.read_bytes())
                items = [dict(self.item(path), dhash="0" * 16) for path in (a, twin, b)]
                groups = cluster_images(items, near=True)
                self.assertEqual([sorted(entry["key"] for entry in group) for group in groups],
                                 [["red", "twin"]])

    def test_a_close_hash_without_matching_pixels_never_groups(self):
        first = self.save("one.png", _caption("hello world 12345"))
        second = self.save("two.png", _caption("hello there 67890"))
        items = [self.item(first), self.item(second)]
        # Force the hashes together: only the pixel check may decide.
        items[1]["dhash"] = items[0]["dhash"]
        self.assertEqual(cluster_images(items, near=True), [])
        # A vector that cannot be made is not a match either.
        self.assertEqual(cluster_images(items, near=True, vector_for=lambda path: None), [])

    def test_the_comparison_stage_can_be_cancelled(self):
        original = _photo(5)
        items = [self.item(self.save(f"copy{index}.jpg", original, quality=95 - index * 5)) for index in range(3)]
        calls = []

        def cancel():
            calls.append(1)
            if len(calls) > 2:
                raise ScanCancelled("stop")

        with self.assertRaises(ScanCancelled):
            cluster_images(items, near=True, check_cancel=cancel)

    def test_perceptual_hash_collisions_can_start_comparison_with_bounded_memory(self):
        items = [{"key": str(index), "path": str(index), "dhash": "0000000000000000"} for index in range(750)]

        def compare(done, total):
            self.assertEqual((done, total), (0, 280_875))
            raise ScanCancelled("stop")

        tracemalloc.start()
        try:
            with self.assertRaises(ScanCancelled):
                cluster_images(items, near=True, progress=compare)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 5 * 1024 * 1024)

    def test_distinct_but_close_hashes_can_start_comparison_with_bounded_memory(self):
        # Every two-bit hash is within four bits of every other hash.
        hashes = [f"{(1 << first) | (1 << second):016x}" for first, second in combinations(range(26), 2)][:312]
        items = [{"key": str(index), "path": str(index), "dhash": value} for index, value in enumerate(hashes)]

        def compare(done, total):
            self.assertEqual((done, total), (0, 48_516))
            raise ScanCancelled("stop")

        tracemalloc.start()
        try:
            with self.assertRaises(ScanCancelled):
                cluster_images(items, near=True, progress=compare)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 5 * 1024 * 1024)

    def test_near_checks_visit_each_candidate_once_in_decode_order(self):
        items = [{"key": str(index), "path": str(index), "dhash": f"{value:016x}"}
                 for index, value in enumerate([1, 1, 0, 31, 0, 15, 0])]
        checked = []
        progress = []

        def detail(first, second):
            checked.append((int(first), int(second)))
            return False

        with patch.object(duplicates, "NEAR_CANDIDATE_BITS", 1), patch.object(duplicates, "_DETAIL_BLOCK", 2), \
                patch.object(duplicates, "nearly_identical", return_value=True):
            self.assertEqual(cluster_images(items, near=True, vector_for=int, detail_for=detail,
                                            progress=lambda done, total: progress.append((done, total))), [])

        self.assertEqual(checked, [(0, 1), (0, 2), (1, 2), (0, 4), (1, 4), (0, 6), (1, 6),
                                   (2, 4), (3, 5), (2, 6), (4, 6)])
        self.assertEqual(progress[-1], (11, 11))


class StoredGroupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="luvbox-duplicate-groups-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for name in ("luvbox.storage.records_root", "luvbox.qt_library.records_root"):
            replacement = patch(name, return_value=self.root / "records")
            replacement.start()
            self.addCleanup(replacement.stop)
        self.paths = resolve_storage(self.root / "Likes", "offline")
        self.files = {}
        with closing(HistoryStore.for_storage(self.paths)) as store:
            for tweet, content in (("301", b"same-bytes"), ("302", b"same-bytes"), ("303", b"same-bytes"),
                                   ("304", b"alike-1"), ("305", b"alike-2"), ("306", b"alone")):
                path = self.paths.output_dir / f"user_{tweet}_1.jpg"
                path.write_bytes(content)
                self.files[tweet] = path
                store.record_media("flat", {"tweet_id": tweet, "num": 1, "type": "photo", "author": "user"}, path)
            store.save_image_hashes([
                ("flat", tweet, 1, "photo", self.files[tweet].stat().st_size, digest, perceptual)
                for tweet, digest, perceptual in (
                    ("301", "aa", "0000000000000001"), ("302", "aa", "0000000000000001"),
                    ("303", "aa", "0000000000000001"), ("304", "bb", "00000000000000f0"),
                    ("305", "cc", "00000000000000f1"), ("306", "dd", "ffffffffffffffff"))])
            # What 1.6.x stored: the identical files, plus two photos that only looked alike.
            store.save_clusters([[("flat", "301", 1, "photo"), ("flat", "302", 1, "photo"), ("flat", "303", 1, "photo")],
                                 [("flat", "304", 1, "photo"), ("flat", "305", 1, "photo")]])
            self.assertEqual(store.duplicate_counts(), 5)
            self.assertEqual(store.duplicate_rule(), "")

    def repository(self):
        repository = LibraryRepository()
        self.addCleanup(repository.configure, None)
        repository.provider = self
        repository.configure(_Request(generation=1, account="offline", output_dir=str(self.paths.output_dir),
                                      separate_accounts=False, duplicate_only=True))
        return repository

    def register(self, key, path):
        pass

    def test_groups_from_the_earlier_rule_are_rebuilt_from_stored_hashes(self):
        repository = self.repository()
        self.assertEqual(repository.duplicate_counts(1), 3)
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertEqual(store.duplicate_rule(), "exact")
            self.assertEqual(store.duplicate_counts(), 3)
            self.assertEqual({item[1] for item in store.duplicate_copy_identities()}, {"301", "302"})
        # The second read finds the marker and changes nothing.
        self.assertEqual(repository.duplicate_counts(1), 3)

    def test_the_duplicate_page_keeps_groups_together_with_the_photo_to_keep_first(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            store.regroup_exact_duplicates()
            store.toggle_favorite("flat", "302", 1, "photo")
            page = store.duplicate_page(0, 10)
            self.assertEqual([(row["tweet_id"], row["cluster_rank"], row["cluster_size"]) for row in page["rows"]],
                             [("302", 1, 3), ("303", 2, 3), ("301", 3, 3)])
            self.assertEqual((page["total"], page["pages"]), (3, 1))
            # A filter that hides the kept photo must not promote a copy.
            hidden = store.duplicate_page(0, 10, query="303")
            self.assertEqual([(row["tweet_id"], row["cluster_rank"]) for row in hidden["rows"]], [("303", 2)])
            self.assertEqual(store.duplicate_page(0, 2)["pages"], 2)
        repository = self.repository()
        total, rows = repository.read("1", 0, 10)
        self.assertEqual(total, 3)
        self.assertEqual([(row["keeper"], row["group_size"]) for row in rows], [(True, 3), (False, 3), (False, 3)])
        self.assertTrue(all(row["group"] == rows[0]["group"] and row["detail"] for row in rows))
        self.assertTrue(rows[0]["favorite"])

    def test_a_scan_records_which_rule_made_the_groups(self):
        repository = self.repository()
        # The fixture files are not pictures, so only their bytes can match.
        self.assertEqual(repository.scan_duplicates(1), 3)
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertEqual(store.duplicate_rule(), "exact")
        self.assertEqual(repository.scan_duplicates(1, near=True), 3)
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertEqual(store.duplicate_rule(), "near")

    def test_a_scan_without_the_save_folder_keeps_what_earlier_scans_found(self):
        """A drive that is not connected looks like every photo deleted; the found groups were thrown away."""
        repository = self.repository()
        self.assertEqual(repository.scan_duplicates(1), 3)
        away = self.root / "away"
        self.paths.output_dir.rename(away)
        with self.assertRaisesRegex(RuntimeError, "저장 폴더를 확인한 뒤 다시 시도해 주세요"):
            repository.scan_duplicates(1)
        away.rename(self.paths.output_dir)
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertEqual(store.duplicate_counts(), 3)
            self.assertEqual(len(store.get_image_hashes()), 6)

    def test_exact_scan_skips_image_decoding_and_near_scan_fills_the_cache(self):
        with _photo(3) as original:
            original.save(self.files["301"], quality=95)
            self.files["302"].write_bytes(self.files["301"].read_bytes())
            with original.resize((450, 350), Image.Resampling.LANCZOS) as smaller:
                smaller.save(self.files["304"], quality=80)
        repository = self.repository()

        with patch.object(duplicates, "_dhash_from_stream", wraps=duplicates._dhash_from_stream) as decode:
            self.assertEqual(repository.scan_duplicates(1), 2)
            self.assertEqual(decode.call_count, 0)

        with closing(HistoryStore.for_storage(self.paths)) as store:
            _, digest, dhash, signature = store.get_image_hashes(include_signatures=True)[("flat", "301", 1, "photo")]
            self.assertEqual(digest, compute_file_hash(self.files["301"]))
            self.assertEqual(dhash, "")
            # Older readers compare the signature literally to decide whether to compute both hashes.
            self.assertNotEqual(signature, duplicates.image_signature(self.files["301"]))

        def cancel_after_hashing(current, total):
            if current == total:
                repository.cancel_duplicate_scan()

        with self.assertRaises(ScanCancelled):
            repository.scan_duplicates(1, near=True, progress_callback=cancel_after_hashing)
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertEqual(store.duplicate_rule(), "exact")
            self.assertEqual(store.duplicate_counts(), 2)

        repository._duplicate_cancel.clear()
        with patch.object(duplicates, "_dhash_from_stream", wraps=duplicates._dhash_from_stream) as decode:
            self.assertEqual(repository.scan_duplicates(1, near=True), 3)
            self.assertEqual(repository.scan_duplicates(1), 2)
            self.assertEqual(repository.scan_duplicates(1, near=True), 3)
            self.assertEqual(decode.call_count, 0)


if __name__ == "__main__":
    unittest.main()
