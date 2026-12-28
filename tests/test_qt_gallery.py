from importlib.util import find_spec
import os
from pathlib import Path
import tempfile
from threading import Event, Thread, get_ident
import time
import unittest
from unittest.mock import patch

from PIL import Image
try:
    from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
except ModuleNotFoundError:      # run as a script: the tests folder is the path
    import app_data_isolation  # noqa: F401


_QT_AVAILABLE = find_spec("PySide6") is not None
if _QT_AVAILABLE:
    from PySide6.QtCore import QCoreApplication, QModelIndex, QObject, QSize, Signal
    from PySide6.QtQuick import QQuickImageProvider
    from luvbox.preview import Thumbnail, thumbnail
    from luvbox.qt_gallery import GalleryModel, SafeThumbnailProvider


@unittest.skipUnless(_QT_AVAILABLE, "optional Qt experiment dependencies are not installed")
class GalleryModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])

    def wait_for(self, predicate, timeout=2):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.application.processEvents()
            if predicate():
                return
            time.sleep(0.002)
        self.fail("Qt gallery condition did not settle")

    def model(self, reader, **kwargs):
        model = GalleryModel(reader, **kwargs)
        self.addCleanup(model.shutdown)
        return model

    @staticmethod
    def rows(count, prefix="item"):
        return [{"key": f"{prefix}{index}", "caption": f"사진 {index}"} for index in range(count)]

    def test_batches_keep_order_roles_and_reader_off_ui_thread(self):
        rows = self.rows(5)
        calls = []
        inserted_threads = []

        def reader(query, offset, limit):
            calls.append((query, offset, limit, get_ident()))
            return len(rows), rows[offset:offset + limit]

        model = self.model(reader, batch_size=2)
        model.rowsInserted.connect(lambda *_: inserted_threads.append(get_ident()))
        self.wait_for(lambda: not model.busy)
        self.assertEqual((model.count, model.total), (2, 5))
        self.assertEqual(model.roleNames()[model.ThumbUrlRole], b"thumbUrl")
        self.assertEqual(model.data(model.index(0), model.ThumbUrlRole),
                         "image://thumbs/item0?generation=0")
        model.loadMore()
        model.loadMore()
        self.wait_for(lambda: not model.busy)
        model.fetchMore()
        self.wait_for(lambda: not model.busy)
        self.assertEqual([model.data(model.index(index), model.KeyRole) for index in range(5)],
                         [row["key"] for row in rows])
        self.assertEqual([call[:3] for call in calls], [("", 0, 2), ("", 2, 2), ("", 4, 2)])
        self.assertTrue(all(call[3] != get_ident() for call in calls))
        self.assertTrue(all(thread == get_ident() for thread in inserted_threads))
        self.assertFalse(model.canFetchMore())
        self.assertEqual(model.rowCount(model.index(0)), 0)
        self.assertIsNone(model.data(QModelIndex()))

    def test_search_coalesces_pending_queries_and_discards_old_result(self):
        entered, release = Event(), Event()
        calls = []
        self.addCleanup(release.set)

        def reader(query, offset, limit):
            calls.append(query)
            if not query:
                entered.set()
                release.wait(3)
            return 1, [{"key": query or "old", "caption": query}]

        model = self.model(reader)
        self.assertTrue(entered.wait(1))
        model.search("intermediate")
        model.search("latest")
        release.set()
        self.wait_for(lambda: not model.busy)
        self.assertEqual(calls, ["", "latest"])
        self.assertEqual(model.count, 1)
        self.assertEqual(model.data(model.index(0), model.KeyRole), "latest")
        self.assertIn("generation=2", model.data(model.index(0), model.ThumbUrlRole))

    def test_queued_stale_batch_does_not_enter_new_search(self):
        complete = Event()

        def reader(query, offset, limit):
            complete.set()
            return 1, [{"key": query or "old", "caption": query}]

        model = self.model(reader)
        self.assertTrue(complete.wait(1))
        model.search("new")
        self.wait_for(lambda: not model.busy)
        self.assertEqual(model.data(model.index(0), model.KeyRole), "new")
        self.assertEqual(model.count, 1)

    def test_reader_error_is_fixed_and_does_not_expose_paths_or_tokens(self):
        def reader(*_):
            raise RuntimeError("C:/private/path auth_token=not-public")

        model = self.model(reader)
        self.wait_for(lambda: not model.busy)
        self.assertEqual(model.error, "미디어 목록을 불러오지 못했습니다.")
        self.assertEqual(model.count, 0)
        self.assertFalse(model.canFetchMore())

    def test_invalid_batches_fail_atomically_without_infinite_fetch(self):
        for result in ((True, []), (2, []), (1, self.rows(2)),
                       (2, [{"key": "same"}, {"key": "same"}]),
                       (1, [{"key": "../file"}]), (1, [{"key": "one", "caption": None}])):
            with self.subTest(result=result):
                model = self.model(lambda *_: result, batch_size=2)
                self.wait_for(lambda: not model.busy)
                self.assertEqual(model.count, 0)
                self.assertTrue(model.error)
                self.assertFalse(model.canFetchMore())

    def test_search_with_no_matches_resets_count_and_keeps_empty_state(self):
        model = self.model(lambda query, *_: (0, []) if query else (1, self.rows(1)))
        self.wait_for(lambda: not model.busy)
        model.search("absent")
        self.wait_for(lambda: not model.busy)
        self.assertEqual((model.count, model.total, model.error), (0, 0, ""))
        self.assertFalse(model.canFetchMore())

    def test_shutdown_is_bounded_and_discards_inflight_work(self):
        entered, release = Event(), Event()
        self.addCleanup(release.set)

        def reader(*_):
            entered.set()
            release.wait(3)
            return 1, self.rows(1)

        model = self.model(reader)
        self.assertTrue(entered.wait(1))
        started = time.monotonic()
        self.assertFalse(model.shutdown(timeout=0.01))
        self.assertLess(time.monotonic() - started, 0.5)
        release.set()
        self.assertTrue(model.shutdown())
        self.application.processEvents()
        self.assertEqual(model.count, 0)
        self.assertFalse(model.canFetchMore())

    def test_duplicate_key_in_later_batch_preserves_existing_rows_and_stops(self):
        model = self.model(lambda query, offset, limit: (2, self.rows(1)), batch_size=1)
        self.wait_for(lambda: not model.busy)
        model.loadMore()
        self.wait_for(lambda: not model.busy)
        self.assertEqual(model.count, 1)
        self.assertTrue(model.error)
        self.assertFalse(model.canFetchMore())

    def test_focus_keeps_all_visible_keys_before_bounded_lookahead(self):
        class RecordingProvider(QObject):
            ready = Signal(str)

            def __init__(self):
                super().__init__()
                self.calls = []

            def schedule(self, keys, width, height):
                self.calls.append((list(keys), width, height))

            def reset_notifications(self):
                self.calls.append("reset")

        provider = RecordingProvider()
        model = self.model(lambda *_: (200, self.rows(200)), provider=provider, batch_size=200)
        self.wait_for(lambda: model.count == 200)
        model.focusViewport(10, 12, 4, 80, 60)
        self.assertEqual(provider.calls[-1], (["item10", "item11", "item12", "item13", "item14", "item15", "item16"], 80, 60))
        before = len(provider.calls)
        for _ in range(60):  # pixel-level scroll updates within the same rows
            model.focusViewport(10, 12, 4, 80, 60)
        self.assertEqual(len(provider.calls), before)
        model.removeKeys(["item0"])
        model.focusViewport(10, 12, 4, 80, 60)
        self.assertEqual(provider.calls[-1][0], [f"item{index}" for index in range(11, 18)])
        model.search("restored")
        self.wait_for(lambda: not model.busy and model.count == 200)
        model.focusViewport(4, 6, -3, 80, 60)
        self.assertEqual(provider.calls[-1][0], ["item4", "item5", "item6", "item3", "item2", "item1"])
        model.focusViewport(0, 59, 10, 20, 16)
        self.assertEqual(provider.calls[-1][0], [f"item{index}" for index in range(70)])
        model.focusViewport(50, 109, 1000, 20, 16)
        self.assertEqual(provider.calls[-1][0], [f"item{index}" for index in range(50, 158)])
        model.focusViewport(50, 109, -1000, 20, 16)
        self.assertEqual(provider.calls[-1][0], [f"item{index}" for index in range(50, 110)]
                         + [f"item{index}" for index in range(49, 1, -1)])
        before = len(provider.calls)
        model.focusViewport(0, 1, 0, 0, 16)
        self.assertEqual(len(provider.calls), before)
        model.search("again")
        self.wait_for(lambda: not model.busy and model.count == 200)
        model.focusViewport(50, 109, -1000, 20, 16)
        self.assertEqual(provider.calls[before:], ["reset", provider.calls[before - 1]])

    def test_large_visible_range_becomes_ready_with_bounded_cache_and_lookahead(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name).resolve() / "photo.png"
        with Image.new("RGBA", (64, 48), (10, 20, 30, 255)) as image:
            image.save(path)
        provider = SafeThumbnailProvider(workers=2)
        self.addCleanup(provider.close)
        rows = self.rows(320)
        for row in rows:
            provider.register(row["key"], path)
        model = self.model(lambda *_: (len(rows), rows), provider=provider, batch_size=320)
        self.wait_for(lambda: model.count == len(rows))
        model.focusViewport(0, 259, 1000, 16, 12)
        self.wait_for(lambda: all(model.data(model.index(index), model.ThumbReadyRole)
                                 for index in range(260)))
        self.assertTrue(provider.wait_for_idle(2))
        snapshot = provider.snapshot()
        self.assertEqual(snapshot["focus_count"], 260 + 48)
        self.assertEqual(snapshot["decoded"], 260 + 48)
        self.assertEqual(snapshot["cache_count"], 240)
        self.assertLessEqual(snapshot["cache_bytes"], 240 * 16 * 12 * 4)
        self.assertEqual(snapshot["decode_workers"], 2)

    def test_cached_focus_publishes_ready_without_a_second_decode(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name).resolve() / "photo.png"
        image = Image.new("RGBA", (32, 32), (10, 20, 30, 255))
        image.save(path)
        image.close()
        provider = SafeThumbnailProvider(workers=1)
        self.addCleanup(provider.close)
        provider.register("photo", path)
        size = QSize()
        self.assertFalse(provider.requestImage("photo", size, QSize(24, 18)).isNull())
        decoded = []
        original = provider._decoder

        def counting(file, dimensions):
            decoded.append(file)
            return original(file, dimensions)

        provider._decoder = counting
        model = self.model(lambda *_: (1, [{"key": "photo", "caption": "사진"}]), provider=provider)
        self.wait_for(lambda: not model.busy and model.count == 1)
        model.focusViewport(0, 0, 0, 24, 18)
        self.wait_for(lambda: model.data(model.index(0), model.ThumbReadyRole) is True)
        self.assertEqual(decoded, [])
        self.assertEqual(provider.snapshot()["decoded"], 1)

    def test_density_round_trip_republishes_cached_images_without_decoding_again(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name).resolve() / "photo.png"
        with Image.new("RGBA", (64, 48), (10, 20, 30, 255)) as image:
            image.save(path)
        provider = SafeThumbnailProvider(workers=1)
        self.addCleanup(provider.close)
        provider.register("photo", path)
        for dimensions in ((24, 18), (40, 30)):
            self.assertFalse(provider.requestImage("photo", QSize(), QSize(*dimensions)).isNull())
        decoded = provider.snapshot()["decoded"]
        model = self.model(lambda *_: (1, [{"key": "photo", "caption": "사진"}]), provider=provider)
        self.wait_for(lambda: not model.busy and model.count == 1)
        for dimensions in ((24, 18), (40, 30), (24, 18), (40, 30)):
            with self.subTest(dimensions=dimensions):
                model.focusViewport(0, 0, 0, *dimensions)
                self.wait_for(lambda: model.data(model.index(0), model.ThumbReadyRole) is True)
        self.assertEqual(provider.snapshot()["decoded"], decoded)

    def test_search_reset_republishes_failed_thumbnails(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        corrupt = Path(folder.name).resolve() / "corrupt.png"
        corrupt.write_bytes(b"not-a-valid-image")
        provider = SafeThumbnailProvider(workers=1)
        self.addCleanup(lambda: provider.join_workers(2))
        self.addCleanup(provider.close)
        provider.register("broken", corrupt)
        model = self.model(lambda *_: (1, [{"key": "broken", "caption": "???"}]), provider=provider)
        self.wait_for(lambda: not model.busy and model.count == 1)
        model.focusViewport(0, 0, 0, 24, 18)
        self.wait_for(lambda: model.data(model.index(0), model.ThumbMissingRole) is True)
        model.search("again")
        self.wait_for(lambda: not model.busy and model.count == 1)
        model.focusViewport(0, 0, 0, 24, 18)
        self.wait_for(lambda: model.data(model.index(0), model.ThumbMissingRole) is True)

    def test_refresh_schedules_the_same_thumbnail_while_old_decode_is_running(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name).resolve() / "photo.png"
        with Image.new("RGBA", (32, 24), "purple") as image:
            image.save(path)
        entered, release = Event(), Event()
        calls = []

        def decoder(file, dimensions):
            calls.append((file, dimensions))
            if len(calls) == 1:
                entered.set()
                release.wait(3)
            return thumbnail(file, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        provider.register("photo", path)
        model = self.model(lambda *_: (1, [{"key": "photo"}]), provider=provider)
        self.addCleanup(release.set)
        self.wait_for(lambda: not model.busy and model.count == 1)
        model.focusViewport(0, 0, 0, 24, 18)
        self.assertTrue(entered.wait(1))

        provider.clear_registry()
        provider.register("photo", path)
        model.search("refreshed")
        self.wait_for(lambda: not model.busy and model.count == 1)
        model.focusViewport(0, 0, 0, 24, 18)
        release.set()
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(calls, [(path, (24, 18))] * 2)
        self.wait_for(lambda: model.data(model.index(0), model.ThumbReadyRole) is True)

    def test_old_density_failure_does_not_mark_current_thumbnail_missing(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name).resolve() / "photo.png"
        with Image.new("RGBA", (64, 48), "purple") as image:
            image.save(path)
        old_entered, old_release = Event(), Event()
        current_entered, current_release = Event(), Event()

        def decoder(file, dimensions):
            if dimensions == (24, 18):
                old_entered.set()
                old_release.wait(3)
                return Thumbnail(None, "old decode failed")
            current_entered.set()
            current_release.wait(3)
            return thumbnail(file, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        provider.register("photo", path)
        model = self.model(lambda *_: (1, [{"key": "photo"}]), provider=provider)
        self.addCleanup(old_release.set)
        self.addCleanup(current_release.set)
        self.wait_for(lambda: not model.busy and model.count == 1)
        model.focusViewport(0, 0, 0, 24, 18)
        self.assertTrue(old_entered.wait(1))
        model.focusViewport(0, 0, 0, 40, 30)
        old_release.set()
        self.assertTrue(current_entered.wait(1))

        self.application.processEvents()
        self.assertFalse(model.data(model.index(0), model.ThumbMissingRole))
        current_release.set()
        self.wait_for(lambda: model.data(model.index(0), model.ThumbReadyRole) is True)


@unittest.skipUnless(_QT_AVAILABLE, "optional Qt experiment dependencies are not installed")
class SafeThumbnailProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name).resolve()
        self.path = self.folder / "사진.png"
        image = Image.new("RGBA", (640, 320), (40, 80, 120, 100))
        image.save(self.path)
        image.close()
        self.provider = SafeThumbnailProvider(cache_size=2)
        self.addCleanup(self.provider.close)
        self.provider.register("photo", self.path)

    def request(self, key="photo", dimensions=(220, 168), provider=None):
        size = QSize()
        image = (provider or self.provider).requestImage(key, size, QSize(*dimensions))
        self.assertEqual(size, image.size())
        return image

    def test_unknown_ids_encoded_traversal_and_paths_never_reach_decoder(self):
        with patch.object(self.provider, "_decoder") as decoder:
            for key in ("unknown", "../photo", "%2e%2e%2fphoto", "%2fphoto", str(self.path), "file:///photo"):
                self.assertTrue(self.request(key).isNull())
            decoder.assert_not_called()
        with self.assertRaises(ValueError):
            self.provider.register("../photo", self.path)
        with self.assertRaises(ValueError):
            self.provider.register("relative", Path("photo.png"))
        with self.assertRaises(ValueError):
            self.provider.register("photo", self.folder / "other.png")

    def test_image_copy_preserves_alpha_source_and_bounded_size(self):
        before = self.path.read_bytes(), self.path.stat().st_mtime_ns
        image = self.request(dimensions=(5000, 5000))
        self.assertEqual((image.width(), image.height()), (384, 192))
        self.assertEqual(image.pixelColor(0, 0).alpha(), 100)
        self.assertEqual((self.path.read_bytes(), self.path.stat().st_mtime_ns), before)
        self.assertTrue(self.provider.flags() & QQuickImageProvider.Flag.ForceAsynchronousImageLoading)
        self.provider.close()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 100)

    def test_cache_reuses_stamp_but_not_other_sizes_and_is_bounded(self):
        first = self.request()
        second = self.request("photo?generation=5")
        self.assertEqual(first, second)
        self.assertEqual(self.provider.snapshot()["decoded"], 1)
        self.request(dimensions=(100, 80))
        self.request(dimensions=(80, 60))
        stats = self.provider.snapshot()
        self.assertEqual((stats["decoded"], stats["cache_count"]), (3, 2))
        self.assertLessEqual(stats["cache_bytes"], 2 * 384 * 384 * 4)
        self.assertGreaterEqual(stats["decode_ms"]["samples"], 1)
        self.assertGreaterEqual(stats["delivery_ms"]["samples"], 1)
        self.assertIsNotNone(stats["decode_ms"]["max_ms"])
        self.assertEqual(stats["cancelled"], 0)

    def test_modified_file_invalidates_image_cache(self):
        first = self.request()
        image = Image.new("RGBA", (100, 100), (200, 10, 20, 255))
        image.save(self.path)
        image.close()
        second = self.request()
        self.assertNotEqual(first.size(), second.size())
        self.assertEqual(second.pixelColor(0, 0).red(), 200)
        self.assertEqual(self.provider.snapshot()["decoded"], 2)

    def test_replaced_file_with_same_size_and_timestamp_invalidates_image_cache(self):
        with Image.new("RGBA", (24, 16), "red") as picture:
            picture.save(self.path, compress_level=0)
        first = self.request()
        before = self.path.stat()
        replacement = self.folder / "replacement.png"
        with Image.new("RGBA", (24, 16), "blue") as picture:
            picture.save(replacement, compress_level=0)
        self.assertEqual(replacement.stat().st_size, before.st_size)
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        replacement.replace(self.path)
        after = self.path.stat()
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))
        self.assertNotEqual(after.st_ino, before.st_ino)
        second = self.request()
        self.assertEqual(first.pixelColor(0, 0).red(), 255)
        self.assertEqual(second.pixelColor(0, 0).blue(), 255)
        self.assertEqual(self.provider.snapshot()["decoded"], 2)

    def test_cloud_and_redirected_file_do_not_decode(self):
        with patch("luvbox.qt_gallery.cloud_only", return_value=True), patch.object(self.provider, "_decoder") as decoder:
            self.assertTrue(self.request().isNull())
            decoder.assert_not_called()
        with patch.object(Path, "is_symlink", return_value=True), patch.object(self.provider, "_decoder") as decoder:
            self.assertTrue(self.request().isNull())
            decoder.assert_not_called()

    def test_unresolvable_path_returns_an_empty_thumbnail(self):
        self.assertFalse(self.request().isNull())
        with patch.object(Path, "resolve", side_effect=PermissionError), \
                patch.object(self.provider, "_decoder") as decoder:
            self.assertTrue(self.request().isNull())
            decoder.assert_not_called()
        self.assertFalse(self.request().isNull())
        self.assertEqual(self.provider.snapshot()["decoded"], 1)

    def test_close_discards_inflight_image_and_clears_registry_and_cache(self):
        entered, release = Event(), Event()
        self.addCleanup(release.set)

        def decoder(path, dimensions):
            entered.set()
            release.wait(3)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        results = []
        worker = Thread(target=lambda: results.append(self.request(provider=provider)))
        worker.start()
        self.assertTrue(entered.wait(1))
        self.assertEqual(provider.snapshot()["active"], 1)
        provider.close()
        started = time.monotonic()
        self.assertFalse(provider.wait_for_idle(0.01))
        self.assertLess(time.monotonic() - started, 0.5)
        release.set()
        self.assertTrue(provider.wait_for_idle(2))
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertTrue(results[0].isNull())
        stats = provider.snapshot()
        self.assertEqual((stats["active"], stats["cache_count"], stats["registered"]), (0, 0, 0))
        self.assertTrue(self.request(provider=provider).isNull())

    def test_late_image_request_cannot_displace_the_visible_density(self):
        # At 150%, a request from the outgoing delegate may reach us after the
        # new viewport was queued. Hold the first worker until both are pending.
        entered, release = Event(), Event()
        reads = []
        current, old = (384, 336), (384, 369)

        def decoder(path, dimensions):
            if path == first:
                entered.set()
                release.wait(4)
            else:
                reads.append(dimensions)
            return thumbnail(path, dimensions)

        first = self.folder / "first.png"
        first.write_bytes(self.path.read_bytes())
        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers)
        self.addCleanup(provider.close)
        self.addCleanup(release.set)
        provider.register("first", first)
        provider.register("photo", self.path)
        provider.schedule(["first", "photo"], *current)
        self.assertTrue(entered.wait(2))
        wait_for_cache = provider._wait_for_cached

        def after_enqueue(*args):
            release.set()
            return wait_for_cache(*args)

        with patch.object(provider, "_wait_for_cached", side_effect=after_enqueue):
            image = self.request(dimensions=old, provider=provider)
        self.assertFalse(image.isNull())
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(reads.count(current), 1)
        self.assertIn(("photo", *current), provider._published)
        self.assertNotIn(("photo", *old), provider._published)

    def test_direct_decode_already_in_progress_notifies_the_new_viewport(self):
        # A direct request can begin before the first focus notification.
        provider = self.provider
        ready = []
        provider.readyForSize.connect(lambda key, w, h: ready.append((key, w, h)))
        self.addCleanup(provider.join_workers)
        self.addCleanup(provider.close)

        def decoder(path, dimensions):
            provider.schedule(["photo"], *dimensions)
            return thumbnail(path, dimensions)

        with patch.object(provider, "_decoder", side_effect=decoder) as decode:
            self.assertFalse(self.request().isNull())
            self.assertTrue(provider.wait_for_idle(2))
            self.assertEqual(ready, [("photo", 220, 168)])
            provider.schedule(["photo"], 220, 168)
            self.assertEqual(ready, [("photo", 220, 168)])
            self.assertEqual(decode.call_count, 1)

    def test_slow_scheduled_decode_is_shared_with_a_waiting_image_request(self):
        entered, duplicate, release = Event(), Event(), Event()
        self.addCleanup(release.set)
        calls = []

        def decoder(path, dimensions):
            calls.append(path)
            (entered if len(calls) == 1 else duplicate).set()
            release.wait(4)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(lambda: provider.join_workers(2))
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(entered.wait(1))
        results = []
        request = Thread(target=lambda: results.append(self.request(provider=provider)))
        request.start()
        try:
            # requestImage used to launch a duplicate after its one-second
            # cache wait, exceeding the configured decode worker count.
            self.assertFalse(duplicate.wait(1.2))
            self.assertEqual(provider.snapshot()["active"], 1)
        finally:
            release.set()
            request.join(2)
        self.assertFalse(request.is_alive())
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(len(calls), 1)
        self.assertEqual(provider.snapshot()["decoded"], 1)
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].isNull())

    def test_link_detected_after_decode_discards_the_result_without_link_creation_privileges(self):
        redirected = Event()
        original = Path.is_symlink

        def after_decode(path):
            return redirected.is_set() if path == self.path else original(path)

        def decoder(path, dimensions):
            result = thumbnail(path, dimensions)
            redirected.set()
            return result

        provider = SafeThumbnailProvider(decoder=decoder)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        with patch.object(Path, "is_symlink", after_decode):
            self.assertTrue(self.request(provider=provider).isNull())
        self.assertTrue(redirected.is_set())
        self.assertEqual(provider.snapshot()["cache_count"], 0)

    def test_file_redirected_during_decode_is_not_returned_or_cached(self):
        original = self.path.with_name("original.png")
        supported = self.folder / "link-probe.png"
        app_data_isolation.fixture_symlink(supported, self.path)
        supported.unlink()

        def decoder(path, dimensions):
            result = thumbnail(path, dimensions)
            path.rename(original)
            path.symlink_to(original)
            return result

        provider = SafeThumbnailProvider(decoder=decoder)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        self.assertTrue(self.request(provider=provider).isNull())
        self.assertEqual(provider.snapshot()["cache_count"], 0)

    def test_registry_reset_discards_decode_from_the_previous_library(self):
        entered, release = Event(), Event()
        self.addCleanup(release.set)

        def decoder(path, dimensions):
            entered.set()
            release.wait(3)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(lambda: provider.join_workers(2))
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(entered.wait(1))
        provider.clear_registry()
        # A refresh may reuse an identity, even when its file is unchanged.
        provider.register("photo", self.path)
        release.set()
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(provider.snapshot()["cache_count"], 0)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(provider.snapshot()["cache_count"], 1)
        self.assertFalse(self.request(provider=provider).isNull())

    def test_wait_for_idle_observes_worker_completion_without_closing_provider(self):
        entered, release = Event(), Event()
        self.addCleanup(release.set)

        def decoder(path, dimensions):
            entered.set()
            release.wait(3)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        self.assertTrue(provider.wait_for_idle(0))
        worker = Thread(target=lambda: self.request(provider=provider))
        worker.start()
        self.assertTrue(entered.wait(1))
        self.assertFalse(provider.wait_for_idle(0))
        release.set()
        self.assertTrue(provider.wait_for_idle(2))
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(provider.snapshot()["closed"])
        self.assertEqual(provider.snapshot()["cache_count"], 1)

    def test_decoder_error_remains_retryable_without_caching_failure(self):
        with patch.object(self.provider, "_decoder", side_effect=OSError("private fixture path")):
            self.assertTrue(self.request().isNull())
        self.assertEqual(self.provider.snapshot()["cache_count"], 0)
        self.assertFalse(self.request().isNull())

    def test_scheduled_transient_read_lock_recovers_without_gallery_refresh(self):
        calls = []

        def decoder(path, dimensions):
            calls.append(path)
            if len(calls) == 1:
                return Thumbnail(None, "temporary sharing lock", retryable=True)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers, 2)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(len(calls), 2)
        self.assertEqual(provider.snapshot()["cache_count"], 1)
        self.assertFalse(self.request(provider=provider).isNull())

    def test_transient_retry_rejects_replacement_before_second_decode(self):
        calls = []

        def decoder(path, dimensions):
            calls.append(path)
            replacement = self.folder / "replacement.png"
            with Image.new("RGBA", (24, 16), "red") as image:
                image.save(replacement)
            replacement.replace(path)
            return Thumbnail(None, "temporary sharing lock", retryable=True)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers, 2)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(len(calls), 1)
        self.assertEqual(provider.snapshot()["cache_count"], 0)

    def test_persistent_lock_retries_are_bounded_and_permanent_errors_do_not_retry(self):
        for retryable, expected in ((True, 4), (False, 1)):
            with self.subTest(retryable=retryable):
                calls = []

                def decoder(path, dimensions):
                    calls.append(path)
                    return Thumbnail(None, "unavailable", retryable=retryable)

                provider = SafeThumbnailProvider(decoder=decoder, workers=1)
                self.addCleanup(provider.join_workers, 2)
                self.addCleanup(provider.close)
                provider.register("photo", self.path)
                provider.schedule(["photo"], 220, 168)
                self.assertTrue(provider.wait_for_idle(2))
                self.assertEqual(len(calls), expected)
                self.assertEqual(provider.snapshot()["cache_count"], 0)

    def test_close_interrupts_transient_retry_without_waiting_for_backoff(self):
        entered = Event()
        calls = []

        def decoder(path, dimensions):
            calls.append(path)
            entered.set()
            return Thumbnail(None, "temporary sharing lock", retryable=True)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers, 2)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(entered.wait(1))
        provider.close()
        self.assertTrue(provider.join_workers(.5))
        self.assertEqual(len(calls), 1)

    def test_scrolling_away_cancels_retry_without_caching_a_permanent_failure(self):
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        calls = []

        def decoder(path, dimensions):
            calls.append(path)
            if len(calls) == 1:
                entered.set()
                release.wait(2)
                return Thumbnail(None, "temporary sharing lock", retryable=True)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers, 2)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(entered.wait(1))
        provider.schedule([], 220, 168)
        release.set()
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(len(calls), 1)
        provider.schedule(["photo"], 220, 168)
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(len(calls), 2)
        self.assertEqual(provider.snapshot()["cache_count"], 1)

    @unittest.skipUnless(os.name == "nt", "Windows sharing modes")
    def test_native_sharing_lock_recovers_without_changing_media(self):
        from tests.test_preview_retries import NativePreviewLockTests

        entered = Event()
        calls = []

        def decoder(path, dimensions):
            result = thumbnail(path, dimensions)
            calls.append(result.retryable)
            entered.set()
            return result

        before = self.path.read_bytes(), self.path.stat().st_mtime_ns
        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers, 2)
        self.addCleanup(provider.close)
        provider.register("photo", self.path)
        with NativePreviewLockTests.exclusive_reader(self, self.path):
            provider.schedule(["photo"], 220, 168)
            self.assertTrue(entered.wait(1))
            self.assertEqual(calls, [True])
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(calls, [True, False])
        self.assertEqual(provider.snapshot()["cache_count"], 1)
        self.assertEqual((self.path.read_bytes(), self.path.stat().st_mtime_ns), before)

    def test_schedule_decodes_focus_order_off_the_caller_thread(self):
        folder = self.folder
        keys = []
        for name in ("a", "b", "c"):
            path = folder / f"{name}.png"
            image = Image.new("RGBA", (24, 16), (20, 40, 60, 255))
            image.save(path)
            image.close()
            self.provider.register(name, path)
            keys.append(name)
        threads = []
        original = self.provider._decoder

        def ordered(path, dimensions):
            threads.append(get_ident())
            keys_seen.append(path.stem)
            return original(path, dimensions)

        keys_seen = []
        provider = SafeThumbnailProvider(decoder=ordered, workers=1)
        self.addCleanup(lambda: provider.join_workers(2))
        self.addCleanup(provider.close)
        for name in keys:
            provider.register(name, folder / f"{name}.png")
        provider.schedule(keys, 20, 12)
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(keys_seen, keys)
        self.assertTrue(threads)
        self.assertNotEqual(threads[0], get_ident())
        stats = provider.snapshot()
        self.assertGreaterEqual(stats["queue_wait_ms"]["samples"], 1)
        self.assertGreaterEqual(stats["decode_ms"]["samples"], 1)
        self.assertEqual(stats["cancelled"], 0)

    def test_reschedule_cancels_queued_work_before_decode(self):
        folder = self.folder
        for name in ("one", "two", "three"):
            path = folder / f"{name}.png"
            image = Image.new("RGBA", (24, 16), (30, 60, 90, 255))
            image.save(path)
            image.close()
        started, release = Event(), Event()
        self.addCleanup(release.set)
        seen = []

        def decoder(path, dimensions):
            seen.append(path.stem)
            if len(seen) == 1:
                started.set()
                release.wait(3)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(lambda: provider.join_workers(2))
        self.addCleanup(provider.close)
        for name in ("one", "two", "three"):
            provider.register(name, folder / f"{name}.png")
        provider.schedule(["one", "two", "three"], 20, 12)
        self.assertTrue(started.wait(2))
        provider.schedule(["three"], 20, 12)
        release.set()
        self.assertTrue(provider.wait_for_idle(3))
        self.assertIn("three", seen)
        self.assertNotIn("two", seen)
        self.assertGreaterEqual(provider.snapshot()["cancelled"], 1)

    def test_cached_density_cancels_queued_decode_at_previous_density(self):
        entered, release = Event(), Event()
        small, large = (20, 12), (40, 24)
        blocker = self.folder / "blocker.png"
        blocker.write_bytes(self.path.read_bytes())
        calls = []

        def decoder(path, dimensions):
            calls.append((path, dimensions))
            if path == blocker:
                entered.set()
                release.wait(3)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers, 2)
        self.addCleanup(provider.close)
        self.addCleanup(release.set)
        provider.register("photo", self.path)
        provider.register("blocker", blocker)
        self.assertFalse(self.request(dimensions=small, provider=provider).isNull())
        provider.schedule(["blocker", "photo"], *large)
        self.assertTrue(entered.wait(1))
        provider.schedule(["photo"], *small)
        release.set()
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(calls, [(self.path, small), (blocker, large)])

    def test_density_change_stops_retry_of_obsolete_thumbnail_size(self):
        entered, release = Event(), Event()
        small, large = (20, 12), (40, 24)
        calls = []

        def decoder(path, dimensions):
            calls.append(dimensions)
            if dimensions == small:
                entered.set()
                release.wait(3)
                return Thumbnail(None, "temporary sharing lock", retryable=True)
            return thumbnail(path, dimensions)

        provider = SafeThumbnailProvider(decoder=decoder, workers=1)
        self.addCleanup(provider.join_workers, 2)
        self.addCleanup(provider.close)
        self.addCleanup(release.set)
        provider.register("photo", self.path)
        provider.schedule(["photo"], *small)
        self.assertTrue(entered.wait(1))
        provider.schedule(["photo"], *large)
        release.set()
        self.assertTrue(provider.wait_for_idle(2))
        self.assertEqual(calls, [small, large])


if __name__ == "__main__":
    unittest.main()
