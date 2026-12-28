"""The "폴더 정리" tab's controller over a real folder: the gallery's behaviour with another source.

Only the Recycle Bin is replaced with a folder in the fixture. The listing,
catalog, duplicate detection and recycling checks use the product's code.
"""

from contextlib import closing
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QCoreApplication, QUrl

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox.local_store import LocalFolderStore
from luvbox.qt_local_folder import LocalFolderController, LocalFolderRepository, LocalManagementController
from luvbox.recycling import RecyclingError, file_signature


def picture(path, color=(200, 30, 50), size=(40, 30)):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, color)
    image.putpixel((1, 1), (color[2], color[0], color[1]))
    image.save(path)
    return path


def files_under(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


class FolderControllerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="luvbox-folder-tab-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        environment = patch.dict(os.environ, {"LOCALAPPDATA": str(self.base / "appdata")})
        environment.start()
        self.addCleanup(environment.stop)
        self.folder = self.base / "내 사진"
        self.folder.mkdir()
        self.controller = None

    def open(self, **expected):
        self.controller = LocalFolderController()
        self.addCleanup(self.close)
        self.assertTrue(self.controller.openFolder(str(self.folder)))
        self.settle()

    def close(self):
        if self.controller is not None:
            self.controller.shutdown()
            self.wait(lambda: self.controller.shutdownComplete, "shutdown")

    def wait(self, predicate, label="", timeout=10):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.003)
        self.fail("timeout: " + label)

    def settle(self):
        model = self.controller.model

        def quiet():
            return not self.controller.openingFolder and not self.controller.filesLocked and not model.busy

        # Quiet twice, a moment apart: a finished folder read reloads the list right after.
        for _ in range(2):
            self.wait(quiet, "folder read")
            until = time.monotonic() + 0.05
            while time.monotonic() < until:
                self.app.processEvents()
                time.sleep(0.005)
        self.wait(quiet, "folder read")
        while model.canFetchMore():
            model.loadMore()
            self.wait(lambda: not model.busy, "page")

    def captions(self):
        return sorted(row["caption"] for row in self.controller.model._rows)


class OpeningTests(FolderControllerCase):
    def setUp(self):
        super().setUp()
        picture(self.folder / "a.jpg")
        picture(self.folder / "b.png", (10, 200, 30))
        picture(self.folder / "sub" / "c.gif", (0, 0, 250))
        (self.folder / "notes.txt").write_text("not a photo", encoding="utf-8")

    def test_opening_a_folder_lists_its_photos_and_writes_nothing_into_it(self):
        before = files_under(self.folder)
        self.open()
        self.assertEqual(self.captions(), ["a.jpg", "b.png", "sub/c.gif"])
        for row in self.controller.model._rows:
            self.assertRegex(row["key"], r"\Ag[0-9]+_lf_[0-9]+\Z")
            self.assertTrue(self.controller.model.thumb_url(row["key"]).startswith("image://localthumbs/"))
        self.assertEqual(files_under(self.folder), before)
        self.assertEqual((self.controller.folderPath, self.controller.hasFolder), (str(self.folder), True))
        self.assertEqual(self.controller.recentFolders[0], str(self.folder))
        databases = list((self.base / "appdata" / "LuvBox" / "local-folders").glob("*.sqlite3"))
        self.assertEqual(len(databases), 1)

    def test_a_folder_that_cannot_be_opened_says_why_and_a_folder_url_opens(self):
        self.controller = LocalFolderController()
        self.addCleanup(self.close)
        own = self.base / "appdata" / "LuvBox"
        own.mkdir(parents=True, exist_ok=True)
        self.assertTrue(self.controller.openFolder(str(own)))
        self.wait(lambda: self.controller.folderError, "the app's folder is refused")
        self.assertTrue(self.controller.folderError)
        self.assertFalse(self.controller.hasFolder)
        self.assertTrue(self.controller.openFolder(QUrl.fromLocalFile(str(self.folder)).toString()))
        self.settle()
        self.assertEqual((self.controller.folderPath, self.controller.folderError), (str(self.folder), ""))

    def test_subfolders_can_be_left_out(self):
        self.open()
        self.controller.setIncludeSubfolders(False)
        self.settle()
        self.assertEqual(self.captions(), ["a.jpg", "b.png"])

    def test_reading_the_folder_again_shows_new_files_and_drops_removed_ones(self):
        self.open()
        (self.folder / "a.jpg").unlink()
        picture(self.folder / "d.webp", (50, 50, 50))
        self.controller.refreshFolder()
        self.settle()
        self.assertEqual(self.captions(), ["b.png", "d.webp", "sub/c.gif"])
        self.assertIn("폴더를 읽었습니다", self.controller.status)

    def test_a_file_removed_outside_the_app_shows_as_missing_until_the_folder_is_read(self):
        self.open()
        (self.folder / "a.jpg").unlink()
        self.controller.setFolderOrder("size")
        self.settle()
        row = next(row for row in self.controller.model._rows if row["caption"].startswith("a.jpg"))
        self.assertTrue(row["missing"])
        self.assertIn("파일 없음", row["caption"])
        self.assertEqual(self.controller.folderOrder, "size")

    def test_a_photo_that_went_to_the_cloud_after_listing_is_not_opened(self):
        """OneDrive can free a listed photo's space; opening it would download it again."""
        self.open()
        key = next(row["key"] for row in self.controller.model._rows if row["caption"] == "a.jpg")
        with patch("luvbox.qt_local_folder.cloud_only",
                   side_effect=lambda path, **_: Path(path).name == "a.jpg"):
            self.controller.selectItem(key)
            self.wait(lambda: not self.controller.selectionBusy and self.controller.selectedKey == key, "opened")
        self.assertTrue(self.controller.selectedMissing)
        self.assertIn("클라우드", self.controller.selectedMissingNote)
        self.assertEqual(self.controller.selectedPreviewUrl, "")

    def test_the_remembered_folder_is_looked_at_away_from_the_window(self):
        """A remembered folder on a sleeping network drive must not freeze the window."""
        from luvbox import qt_local_folder

        real = qt_local_folder.check_root

        def slow(path):
            time.sleep(1.5)
            return real(path)

        self.controller = LocalFolderController()
        self.addCleanup(self.close)
        self.controller.restore_preferences(str(self.folder), [str(self.folder)], True)
        with patch("luvbox.qt_local_folder.check_root", side_effect=slow):
            started = time.monotonic()
            self.assertTrue(self.controller.openLastFolder())
            self.assertLess(time.monotonic() - started, 0.5)
            self.wait(lambda: self.controller.hasFolder, "the remembered folder opened")
        self.settle()
        self.assertEqual(self.captions(), ["a.jpg", "b.png", "sub/c.gif"])

    def test_a_remembered_folder_that_is_gone_says_so(self):
        self.controller = LocalFolderController()
        self.addCleanup(self.close)
        self.controller.restore_preferences(str(self.base / "없어진 폴더"), [], True)
        self.assertTrue(self.controller.openLastFolder())
        self.wait(lambda: self.controller.folderError, "said why")
        self.assertFalse(self.controller.hasFolder)

    def test_a_slow_recent_folder_does_not_block_opening_a_different_folder(self):
        from luvbox import qt_local_folder

        self.open()
        slow_folder = self.base / "slow"
        slow_folder.mkdir()
        next_folder = self.base / "next"
        picture(next_folder / "x.jpg")
        checking = threading.Event()
        release = threading.Event()
        real = qt_local_folder.check_root

        def validate(path):
            if path == str(slow_folder):
                checking.set()
                release.wait(1.5)
            return real(path)

        with patch("luvbox.qt_local_folder.check_root", side_effect=validate):
            try:
                started = time.monotonic()
                self.assertTrue(self.controller.openFolder(str(slow_folder)))
                self.assertLess(time.monotonic() - started, 0.5)
                self.assertTrue(checking.wait(1))
                self.assertTrue(self.controller.openingFolder)
                self.assertEqual(self.controller.folderPath, str(self.folder))
                self.assertTrue(self.controller.openFolder(str(next_folder)))
                self.settle()
                self.assertEqual(self.controller.folderPath, str(next_folder))
            finally:
                release.set()
            self.wait(lambda: not any(worker.is_alive() for worker in self.controller._aux_threads), "folder checks done")
            self.app.processEvents()
        self.assertEqual(self.controller.folderPath, str(next_folder))

    def test_a_recent_folder_can_be_taken_off_the_list_with_or_without_its_record(self):
        """The "not duplicates" record goes only when asked, never the open folder's."""
        from luvbox import local_store

        other = self.base / "다른 폴더"
        picture(other / "x.jpg")
        self.open()
        record = local_store.store_path(self.folder)
        self.controller.openFolder(str(other))
        self.settle()
        self.assertEqual(self.controller.recentFolders, [str(other), str(self.folder)])
        forgotten = []
        self.controller.folderForgotten.connect(forgotten.append)
        self.assertTrue(self.controller.forgetFolder(str(self.folder), False))
        self.wait(lambda: forgotten, "taken off the list")
        self.assertEqual(self.controller.recentFolders, [str(other)])
        self.assertTrue(record.exists())                   # its record stays unless asked
        self.assertFalse(self.controller.forgetFolder(str(other), True))      # the open folder's record stays
        self.assertTrue(local_store.store_path(other).exists())
        self.controller.closeFolder()
        self.assertTrue(self.controller.forgetFolder(str(other), True))
        self.wait(lambda: len(forgotten) == 2, "taken off with its record")
        self.assertEqual(self.controller.recentFolders, [])
        record = local_store.store_path(other)
        self.assertFalse(any(Path(str(record) + suffix).exists() for suffix in ("", "-wal", "-shm")))
        self.assertTrue((other / "x.jpg").exists())                         # the photos themselves stay

    def test_a_record_that_cannot_be_erased_whole_does_not_lock_the_folder(self):

        other = self.base / "다른 폴더"
        picture(other / "x.jpg")
        self.open()
        self.controller.openFolder(str(other))
        self.settle()
        forgotten = []
        self.controller.folderForgotten.connect(forgotten.append)
        with patch("luvbox.qt_local_folder.forget_folder_record", side_effect=OSError("in use")):
            self.assertTrue(self.controller.forgetFolder(str(self.folder), True))
            self.wait(lambda: forgotten, "answered")
        self.assertIn("정리 기록을 지우지 못했습니다", self.controller.status)
        self.assertTrue(self.controller.openFolder(str(self.folder)))
        self.settle()
        self.assertEqual(self.controller.folderPath, str(self.folder))

    def test_the_tab_starts_its_workers_only_when_a_folder_opens(self):
        """Made at every start of the program, the folder tab costs no thread until it is used."""
        import threading

        names = {"qt-library-actions", "qt-library-browse", "qt-gallery-catalog"}

        def running():
            return sorted(thread.name for thread in threading.enumerate() if thread.name in names)

        before = running()
        idle = LocalFolderController()
        self.assertEqual(running(), before)
        idle.shutdown()
        self.wait(lambda: idle.shutdownComplete, "an idle tab closes")
        self.open()
        self.assertGreater(len(running()), len(before))

    def test_overlap_with_the_x_save_folder(self):
        self.open()
        self.controller.checkXOverlap(str(self.base))
        self.wait(lambda: not self.controller.checkingXOverlap, "overlap checked")
        self.assertTrue(self.controller.overlapsXLibrary)
        self.controller.checkXOverlap(str(self.base / "elsewhere"))
        self.wait(lambda: not self.controller.checkingXOverlap, "new overlap checked")
        self.assertFalse(self.controller.overlapsXLibrary)


class DuplicateTests(FolderControllerCase):
    def setUp(self):
        super().setUp()
        original = picture(self.folder / "keep.jpg", size=(64, 48))
        shutil.copyfile(original, self.folder / "copy.jpg")
        picture(self.folder / "other.png", (5, 200, 5))
        self.bin = self.base / "bin"
        self.bin.mkdir()

        def recycle(path, expected=None):
            if expected is not None and file_signature(path) != tuple(expected):
                raise RecyclingError("changed")
            shutil.move(str(path), self.bin / Path(path).name)
            return str(self.bin / Path(path).name)

        stand_in = patch("luvbox.local_deletion.recycle_file", side_effect=recycle)
        stand_in.start()
        self.addCleanup(stand_in.stop)

    def test_stopping_after_folder_sync_refreshes_the_list_and_duplicate_count(self):
        self.open()
        self.assertTrue(self.controller.scanDuplicates(False))
        self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 2, "first scan")
        (self.folder / "copy.jpg").unlink()
        picture(self.folder / "new.jpg", (0, 30, 80))
        hashing, resume = threading.Event(), threading.Event()
        photos_to_hash = LocalFolderStore.photos_to_hash

        def pause_after_sync(store, **options):
            hashing.set()
            resume.wait(5)
            return photos_to_hash(store, **options)

        with patch.object(LocalFolderStore, "photos_to_hash", pause_after_sync):
            try:
                self.assertTrue(self.controller.scanDuplicates(False))
                self.assertTrue(hashing.wait(5))
                self.controller.cancelDuplicateScan()
            finally:
                resume.set()
            self.settle()

        self.assertEqual(self.captions(), ["keep.jpg", "new.jpg", "other.png"])
        self.assertEqual(self.controller.duplicateCount, 0)
        self.assertIn("중복 검사를 중단했습니다", self.controller.status)

    def test_stopping_after_comparison_keeps_the_previous_duplicate_rule(self):
        from luvbox.duplicates import cluster_images

        self.open()
        self.assertTrue(self.controller.scanDuplicates(False))
        self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 2, "first scan")
        compared, resume = threading.Event(), threading.Event()

        def pause_after_comparison(*args, **kwargs):
            groups = cluster_images(*args, **kwargs)
            compared.set()
            resume.wait(5)
            return groups

        with patch("luvbox.duplicates.cluster_images", side_effect=pause_after_comparison):
            try:
                self.assertTrue(self.controller.scanDuplicates(True))
                self.assertTrue(compared.wait(5))
                self.controller.cancelDuplicateScan()
            finally:
                resume.set()
            self.settle()

        with closing(LocalFolderStore(self.folder)) as store:
            self.assertEqual(store.duplicate_rule(), "exact")
        self.assertIn("중복 검사를 중단했습니다", self.controller.status)

    def test_exact_scan_skips_image_decoding_and_near_scan_fills_the_cache(self):
        from luvbox import duplicates

        with Image.open(self.folder / "keep.jpg") as original:
            with original.resize((128, 96), Image.Resampling.LANCZOS) as larger:
                larger.save(self.folder / "larger.png")
        self.open()

        with patch.object(duplicates, "_dhash_from_stream", wraps=duplicates._dhash_from_stream) as decode:
            self.assertTrue(self.controller.scanDuplicates(False))
            self.settle()
            self.assertEqual(self.controller.duplicateCount, 2)
            self.assertEqual(decode.call_count, 0)

        keeper = self.folder / "keep.jpg"
        with closing(LocalFolderStore(self.folder)) as store:
            row = store.row_by_rel(keeper.name)
            self.assertEqual(row["file_hash"], duplicates.compute_file_hash(keeper))
            self.assertEqual(row["dhash"], "")
            self.assertNotEqual(row["file_signature"], duplicates.image_signature(keeper))

        with patch.object(duplicates, "_dhash_from_stream", wraps=duplicates._dhash_from_stream) as decode:
            self.assertTrue(self.controller.scanDuplicates(True))
            self.settle()
            self.assertEqual(self.controller.duplicateCount, 3)
            self.assertGreater(decode.call_count, 0)
            decode.reset_mock()
            self.assertTrue(self.controller.scanDuplicates(False))
            self.settle()
            self.assertEqual(self.controller.duplicateCount, 2)
            self.assertTrue(self.controller.scanDuplicates(True))
            self.settle()
            self.assertEqual(self.controller.duplicateCount, 3)
            self.assertEqual(decode.call_count, 0)

    def test_duplicate_scan_updates_a_case_only_renamed_file_in_the_list(self):
        self.open()
        (self.folder / "keep.jpg").rename(self.folder / "temporary.jpg")
        (self.folder / "temporary.jpg").rename(self.folder / "KEEP.jpg")

        self.assertTrue(self.controller.scanDuplicates(False))
        self.settle()

        self.assertEqual(self.captions(), ["KEEP.jpg", "copy.jpg", "other.png"])

    def test_first_duplicate_scan_uses_size_of_the_file_it_hashed(self):
        other = self.folder / "other.png"
        keep = self.folder / "keep.jpg"
        self.open()
        self.assertNotEqual(other.stat().st_size, keep.stat().st_size)
        photos_to_hash = LocalFolderStore.photos_to_hash

        def change_after_listing(store, **options):
            rows = photos_to_hash(store, **options)
            shutil.copyfile(keep, other)
            return rows

        with patch.object(LocalFolderStore, "photos_to_hash", change_after_listing):
            self.assertTrue(self.controller.scanDuplicates(False))
            self.wait(lambda: not self.controller.filesLocked, "scan")
        with closing(LocalFolderStore(self.folder)) as store:
            self.assertEqual(store.duplicate_count(), 3)
            self.assertEqual(store.row_by_rel("other.png")["filesize"], keep.stat().st_size)
        self.settle()
        details = {row["caption"]: row["detail"] for row in self.controller.model._rows}
        self.assertEqual(details["other.png"], details["keep.jpg"])

    def test_alike_comparison_does_not_read_unrelated_duplicate_groups(self):
        resized = self.folder / "resized.png"
        with Image.open(self.folder / "keep.jpg") as image:
            image.resize((32, 24)).save(resized)
        self.open()
        with closing(LocalFolderStore(self.folder)) as store:
            store.save_hashes([("keep.jpg", "h1", "0" * 16, ""), ("resized.png", "h2", "0" * 16, "")])
            store.save_clusters([["keep.jpg", "resized.png"]], "near")
        self.controller.setDuplicateOnly(True)
        self.settle()
        key = next(row["key"] for row in self.controller.model._rows if row["caption"] == resized.name)

        with patch.object(LocalFolderStore, "duplicate_members", side_effect=AssertionError("whole catalog")):
            manifest = self.controller.alikeManifest(key)

        self.assertEqual(manifest["alike"]["keeper"]["name"], "keep.jpg")
        self.assertEqual(manifest["alike"]["alike"]["name"], resized.name)

    def test_large_copy_selection_resolves_each_staying_path_once(self):
        class Store:
            lookups = 0

            def ranked_duplicate_members(self, chosen):
                for index in range(3000):
                    yield {"rel_path": f"picture{index}", "cluster_id": 1,
                           "file_hash": "same", "hash_rank": index + 1}

            def path_of(self, name):
                self.lookups += 1
                return self_folder / name

            def duplicate_rule(self):
                return "exact"

        self_folder = self.folder
        store = Store()
        chosen = [{"rel_path": f"picture{index}"} for index in range(1, 1501)]
        rows, spared = LocalFolderRepository._copies_only(store, chosen)
        self.assertEqual((len(rows), spared), (1500, 0))
        self.assertEqual(store.lookups, 1500)
        keepers = rows[0]["_copy_keepers"]
        self.assertEqual(len(keepers), 1500)
        self.assertEqual(keepers[0], str(self.folder / "picture0"))
        self.assertNotIn(str(self.folder / "picture1"), keepers)
        self.assertTrue(all(row["_copy_keepers"] is keepers for row in rows))

    def test_copy_confirmation_does_not_read_unrelated_duplicate_groups(self):
        self.open()
        self.assertTrue(self.controller.scanDuplicates(False))
        self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 2, "scan")
        self.controller.setDuplicateOnly(True)
        self.settle()
        copy = next(row for row in self.controller.model._rows if row.get("copy"))
        keeper = next(row for row in self.controller.model._rows if row.get("keeper"))

        with (patch.object(LocalFolderStore, "duplicate_members", side_effect=AssertionError("whole catalog")),
              patch.object(LocalFolderStore, "duplicate_copy_rel_paths", side_effect=AssertionError("whole catalog"))):
            manifest = self.controller.deletionManifest([copy["key"]])

        self.assertEqual(manifest["kept"], 0)
        self.assertEqual(manifest["rows"][0]["_copy_keepers"], [str(self.folder / keeper["caption"])])

    def test_quick_scan_skips_unique_sizes_but_finds_a_copy_added_later(self):
        from luvbox.duplicates import compute_image_hashes

        self.open()
        with patch("luvbox.duplicates.compute_image_hashes", wraps=compute_image_hashes) as digest:
            self.assertTrue(self.controller.scanDuplicates(False))
            self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 2, "first")
            self.assertEqual({call.args[0].name for call in digest.call_args_list}, {"copy.jpg", "keep.jpg"})
            self.assertEqual(digest.call_count, 2)
            digest.reset_mock()
            shutil.copyfile(self.folder / "other.png", self.folder / "later.png")
            self.assertTrue(self.controller.scanDuplicates(False))
            self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 4, "second")
            self.assertEqual({call.args[0].name for call in digest.call_args_list}, {"other.png", "later.png"})
            self.assertEqual(digest.call_count, 2)

    def test_general_selection_and_copy_selection_have_distinct_scopes(self):
        shutil.copyfile(self.folder / "keep.jpg", self.folder / "extra.jpg")
        self.open()
        self.assertTrue(self.controller.scanDuplicates(False))
        self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 3, "scan")
        self.controller.setDuplicateOnly(True)
        self.settle()
        items = self.controller.duplicateGroups[0]["items"]
        self.assertTrue(items[0]["keeper"])
        self.assertEqual(items[0]["caption"], "copy.jpg")
        self.assertTrue(all("favorite" not in item for item in items))
        keys = [row["key"] for row in items]
        self.controller.selectLoaded()
        self.assertCountEqual(self.controller.selectedKeys, keys)
        self.controller.invertSelection()
        self.assertEqual(self.controller.selectedKeys, [])
        self.controller.invertSelection()
        self.assertCountEqual(self.controller.selectedKeys, keys)
        self.controller.clearSelection()
        self.assertEqual(self.controller.addToSelection(keys), 2)
        self.assertCountEqual(self.controller.selectedKeys, keys[1:])
        self.controller.clearSelection()
        self.assertEqual(self.controller.selectDuplicateCopies(), 2)
        self.assertCountEqual(self.controller.selectedKeys, keys[1:])

    def test_both_copy_buttons_release_a_new_keeper_but_manual_picks_are_identified(self):
        self.open()
        folder = self.controller
        self.assertTrue(folder.scanDuplicates(False))
        self.wait(lambda: not folder.filesLocked and folder.duplicateCount == 2, "scan")
        folder.setDuplicateOnly(True)
        self.settle()
        for action in ("all", "group", "manual"):
            with self.subTest(action=action):
                folder.clearSelection()
                keeper, copy = folder.duplicateGroups[0]["items"]
                self.assertTrue(keeper["keeper"] and copy["copy"])
                if action == "all":
                    folder.selectDuplicateCopies()
                else:
                    folder.addToSelection([copy["key"]])
                if action == "manual":
                    folder.toggleSelection(copy["key"])
                    folder.toggleSelection(copy["key"])
                self.assertEqual(folder.selectedKeys, [copy["key"]])
                # A refreshed catalog can change the proposed keeper.
                with LocalFolderStore(self.folder) as store, store._write() as db:
                    db.execute("UPDATE local_files SET filesize=filesize+10 WHERE rel_path=?", (copy["caption"],))
                folder._duplicate_marks_changed("")
                self.settle()
                keeper = folder.duplicateGroups[0]["items"][0]
                self.assertEqual(keeper["caption"], copy["caption"])
                if action != "manual":
                    self.assertEqual(folder.selectedKeys, [])
                    self.assertFalse(folder.selectionMode)
                    self.assertIn("선택을 해제했습니다", folder.status)
                else:
                    self.assertEqual(folder.selectedKeys, [keeper["key"]])
                    manager = LocalManagementController(folder)
                    self.addCleanup(lambda: (manager.shutdown(), self.wait(lambda: not manager._worker.is_alive())))
                    manager.prepareDelete(folder.selectedKeys)
                    self.wait(lambda: manager.deleteConfirmationPending, "manual keeper")
                    self.assertIn("‘남김’으로 표시된 사진 1장", manager.deleteSummary)
                    manager.cancelDelete()
        self.assertEqual(list(self.bin.iterdir()), [])

    def test_confirmation_distinguishes_equal_names_and_never_discloses_the_root(self):
        from luvbox.qt_management import _confirmation_name

        for folder in ("겨울", "여름"):
            picture(self.folder / folder / "첫날.jpg")
        before = files_under(self.folder)
        self.open()
        management = LocalManagementController(self.controller)
        self.addCleanup(lambda: (management.shutdown(), self.wait(lambda: not management._worker.is_alive())))
        keys = [row["key"] for row in self.controller.model._rows if row["caption"].endswith("첫날.jpg")]
        self.assertEqual(len(keys), 2)
        management.prepareDelete(keys)
        self.wait(lambda: management.deleteConfirmationPending or management.error)
        self.assertEqual(management.deleteCount, 2)
        for folder in ("겨울", "여름"):
            self.assertIn(folder + "  ›  첫날.jpg", management.deleteSummary)
        self.assertNotIn(str(self.folder), management.deleteSummary)
        management.cancelDelete()
        self.assertEqual(files_under(self.folder), before)
        for bad in (r"C:\Users\example\첫날.jpg", "../밖/첫날.jpg", r"\\server\share\첫날.jpg",
                    "뒤섞인/다른이름.jpg", "줄바꿈\n/첫날.jpg", "D:folder/첫날.jpg"):
            self.assertEqual(_confirmation_name({"filename": "첫날.jpg", "rel_path": bad}), "첫날.jpg")

    def test_copies_are_found_chosen_and_recycled_and_one_file_stays(self):
        self.open()
        self.assertTrue(self.controller.scanDuplicates(False))
        self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 2, "scan")
        self.controller.setDuplicateOnly(True)
        self.settle()
        self.assertEqual(self.controller.model.count, 2)
        kept = next(row["caption"] for row in self.controller.model._rows if row.get("keeper"))
        copy = next(row["caption"] for row in self.controller.model._rows if row.get("copy"))
        self.assertEqual({kept, copy}, {"keep.jpg", "copy.jpg"})
        self.controller.selectDuplicateCopies()
        self.assertEqual(len(self.controller.selectedKeys), 1)
        management = LocalManagementController(self.controller)
        self.addCleanup(lambda: (management.shutdown(), self.wait(lambda: not management._worker.is_alive())))
        management.prepareDelete(list(self.controller.selectedKeys))
        self.wait(lambda: management.deleteConfirmationPending or management.error, "manifest")
        self.assertEqual((management.error, management.deleteCount), ("", 1))
        management.confirmDelete(False)
        self.wait(lambda: not management.mutating, "recycled")
        self.assertEqual(management.error, "")
        self.assertEqual(sorted(path.name for path in self.bin.iterdir()), [copy])
        self.assertTrue((self.folder / kept).exists())
        self.controller.setDuplicateOnly(False)
        self.settle()
        self.assertNotIn(copy, self.captions())

    def test_choosing_every_file_of_a_group_still_leaves_one(self):
        self.open()
        self.controller.scanDuplicates(False)
        self.wait(lambda: not self.controller.filesLocked and self.controller.duplicateCount == 2, "scan")
        self.controller.setDuplicateOnly(True)
        self.settle()
        management = LocalManagementController(self.controller)
        self.addCleanup(lambda: (management.shutdown(), self.wait(lambda: not management._worker.is_alive())))
        management.prepareDelete([row["key"] for row in self.controller.model._rows])
        self.wait(lambda: management.deleteConfirmationPending or management.error, "manifest")
        # The confirmation already names one file and says the group keeps one.
        self.assertEqual(management.deleteCount, 1)
        self.assertIn("묶음마다 한 장씩 남깁니다", management.deleteSummary)
        management.confirmDelete(False)
        self.wait(lambda: not management.mutating, "recycled")
        self.assertEqual(management.error, "")
        self.assertEqual(len(list(self.bin.iterdir())), 1)
        self.assertEqual(len([name for name in ("keep.jpg", "copy.jpg") if (self.folder / name).exists()]), 1)


if __name__ == "__main__":
    unittest.main()
