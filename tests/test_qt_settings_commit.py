"""Settings failures must not silently change a save or the live controls."""

from importlib.util import find_spec
import os
from pathlib import Path
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch
try:
    from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
except ModuleNotFoundError:      # run as a script: the tests folder is the path
    import app_data_isolation  # noqa: F401


_QT_AVAILABLE = find_spec("PySide6") is not None
if _QT_AVAILABLE:
    from PySide6.QtCore import QCoreApplication
    from luvbox.app_settings import default_settings
    from luvbox.core import JobOptions
    from luvbox.qt_app import ApplicationController


@unittest.skipUnless(_QT_AVAILABLE, "optional Qt dependencies are not installed")
class SettingsCommitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="luvbox-qt-settings-")
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.entered, self.release = Event(), Event()
        self.addCleanup(self.release.set)
        self.settings = Mock()
        self.settings.load.return_value = {
            **default_settings(), "account": "example", "output_dir": str(self.folder / "media")}
        self.patch("luvbox.qt_app.SettingsRepository", return_value=self.settings)
        self.patch("luvbox.qt_accounts.AccountController._read_state", new=staticmethod(lambda: {
            "accounts": [], "identity": {}, "connected": True}))
        self.patch("luvbox.qt_schedule.task_status", return_value={"registered": False})
        self.patch_environment = patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder)})
        self.patch_environment.start()
        self.addCleanup(self.patch_environment.stop)
        self.controller = ApplicationController()
        self.controller.download.start = Mock(return_value=True)
        self.addCleanup(self.close_controller)

    def patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def wait_for(self, condition, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.application.processEvents()
            if condition():
                return
            time.sleep(.002)
        self.fail("Qt settings operation did not settle")

    def close_controller(self):
        self.release.set()
        self.controller.requestClose()
        self.wait_for(lambda: self.controller.shutdownReady)

    def blocked_update(self, changes):
        self.entered.set()
        if not self.release.wait(4):
            raise TimeoutError("fixture was not released")
        raise OSError("private settings contents must not be displayed")

    def test_invalid_saved_choice_types_do_not_block_startup_or_rewrite_the_file(self):
        self.close_controller()
        self.settings.load.return_value.update(
            folder_mode=[], scan_mode={}, gif_format=True, gif_size=None,
            custom={"preserved": True})
        self.controller = ApplicationController()
        self.wait_for(lambda: not self.controller.busy)
        defaults = default_settings()
        for name in ("folder_mode", "scan_mode", "gif_format", "gif_size"):
            with self.subTest(name=name):
                self.assertEqual(self.controller.preferences[name], defaults[name])
        self.assertEqual(self.controller._preferences["custom"], {"preserved": True})
        self.settings.update.assert_not_called()

    def test_thumbnail_size_is_remembered_even_while_a_save_runs(self):
        self.assertEqual(self.controller.preferences["gallery_density"], 1)
        self.controller.download._running = True
        self.assertTrue(self.controller.busy)
        self.controller.setPreference("gallery_density", 2)
        self.wait_for(lambda: self.settings.update.called)
        self.settings.update.assert_called_once_with({"gallery_density": 2})
        self.assertEqual(self.controller.preferences["gallery_density"], 2)
        # The same size again writes nothing; values outside the three sizes are ignored.
        for value in (2, 3, -1, 1.5, "0", True, None):
            self.controller.setPreference("gallery_density", value)
        self.wait_for(lambda: not self.controller._pending_settings)
        self.settings.update.assert_called_once()
        self.assertEqual(self.controller.preferences["gallery_density"], 2)
        self.controller.download._running = False

    def test_a_damaged_thumbnail_size_falls_back_to_normal(self):
        self.close_controller()
        self.settings.load.return_value.update(gallery_density="large")
        self.controller = ApplicationController()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.preferences["gallery_density"], 1)
        self.settings.update.assert_not_called()

    def test_output_folder_hides_account_name_only_for_display(self):
        actual = self.controller.outputFolder
        with patch.object(Path, "home", return_value=self.folder):
            self.assertEqual(self.controller.outputFolderDisplay, "내 폴더 › media")
            self.assertEqual(self.controller.outputFolder, actual)
        with patch.object(Path, "home", return_value=self.folder / "unrelated"):
            self.assertEqual(self.controller.outputFolderDisplay, actual)

    def test_failed_folder_change_restores_previous_folder_and_unlocks_controls(self):
        previous = self.controller.outputFolder
        self.settings.update.side_effect = self.blocked_update
        self.controller.setOutputFolder(str(self.folder / "other"))
        self.assertTrue(self.entered.wait(1))
        self.assertTrue(self.controller.busy)
        self.assertFalse(self.controller.canStart)
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.outputFolder, previous)
        self.assertEqual(self.controller._preferences["output_dir"], previous)
        self.assertTrue(self.controller.canStart)
        self.assertIn("설정을 저장하지 못했습니다", self.controller.error)
        self.assertNotIn("private", self.controller.error)

    def test_failed_video_limit_restores_retry_eligibility(self):
        previous = self.controller.preferences["max_video_mb"]
        self.settings.update.side_effect = self.blocked_update
        self.controller.setPreference("max_video_mb", 1)
        self.assertTrue(self.entered.wait(1))
        row = {"reason": "size", "limit_mb": 1}
        self.assertFalse(self.controller.records._can_retry(row))
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.preferences["max_video_mb"], previous)
        self.assertEqual(self.controller.records._limit_mb, previous)
        self.assertTrue(self.controller.records._can_retry(row))

    def test_failed_save_preferences_never_start_the_download(self):
        options = JobOptions("example", self.controller.outputFolder)
        self.patch("luvbox.qt_app.ApplicationController._prepare_save",
                   new=staticmethod(lambda *_args: {"options": options}))
        self.settings.update.side_effect = self.blocked_update
        self.controller.startSave()
        self.wait_for(lambda: self.entered.is_set())
        self.controller.download.start.assert_not_called()
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.controller.download.start.assert_not_called()
        self.assertIsNone(self.controller._pending_download)

    def test_successful_preferences_commit_starts_the_download_once(self):
        options = JobOptions("example", self.controller.outputFolder)
        self.patch("luvbox.qt_app.ApplicationController._prepare_save",
                   new=staticmethod(lambda *_args: {"options": options}))
        self.controller.startSave()
        self.wait_for(lambda: self.controller.download.start.called)
        self.controller.download.start.assert_called_once_with(options)
        self.assertFalse(self.controller.busy)

    def test_save_click_waits_for_the_account_edit_to_commit(self):
        self.patch("luvbox.qt_app.ApplicationController._prepare_save", new=staticmethod(
            lambda snapshot, _consents: {"options": JobOptions(snapshot["account"], snapshot["output_dir"])}))
        self.controller.setAccount("another")
        self.controller.startSave()
        self.wait_for(lambda: self.controller.download.start.called)
        options = self.controller.download.start.call_args.args[0]
        self.assertEqual(options.account, "another")
        self.controller.download.start.assert_called_once()

    def test_failed_account_preferences_keep_the_actual_session_and_previous_folder(self):
        previous_account, previous_output = self.controller.account, self.controller.outputFolder
        other = str(self.folder / "other-account")
        self.controller._preferences["record_locations"] = {"otheracct": other}
        self.controller._committed_preferences["record_locations"] = {"otheracct": other}
        self.settings.update.side_effect = self.blocked_update
        self.controller._accounts._identity = {"handle": "otheracct", "user_id": "9", "display_name": "Other"}
        self.controller._account_changed()
        self.assertTrue(self.entered.wait(1))
        self.assertEqual((self.controller.account, self.controller.outputFolder), ("otheracct", other))
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.account, "otheracct")
        self.assertEqual(self.controller.outputFolder, previous_output)
        self.assertEqual(self.controller._preferences["account"], "otheracct")
        self.assertEqual(self.controller._committed_preferences["account"], previous_account)
        self.assertEqual(self.controller._preferences["output_dir"], previous_output)
        self.assertIn("설정을 저장하지 못했습니다", self.controller.error)

    def test_failed_account_edit_cancels_the_waiting_save_click(self):
        self.settings.update.side_effect = self.blocked_update
        self.controller.setAccount("another")
        self.assertTrue(self.entered.wait(1))
        self.controller.startSave()
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.account, "example")
        self.controller.download.start.assert_not_called()
        self.assertFalse(self.controller._save_after_settings)

    def test_retry_preparation_failure_restores_whole_batch(self):
        from contextlib import closing
        from luvbox.history import HistoryStore
        from luvbox.storage import resolve_storage
        app = self.controller
        self.wait_for(lambda: app.canStart)
        paths = resolve_storage(app.outputFolder, "example", app._preferences["separate_accounts"])
        with closing(HistoryStore.for_storage(paths)) as store:
            store.set_missing_ignored([(str(i), 1, "photo") for i in range(10000, 12003)], True)
        records = app.records
        records.setActive("unsaved", True)
        records.setUnsavedView("excluded")
        self.wait_for(lambda: not records.unsavedBusy and records.unsavedTotal == 2003)
        with patch.object(app, "_prepare_save", side_effect=OSError("cannot open")):
            records.retryAll()
            self.wait_for(lambda: not app.busy and app.error)
        self.assertFalse(records.retryRemaining)
        app.download.start.assert_not_called()
        records.retryAll()
        self.wait_for(lambda: app.download.start.called)
        self.assertEqual(len(app.download.start.call_args.args[0].targets), 2000)
        self.assertEqual(records.retryRemaining, 3)

    def test_save_and_recall_search_in_its_library_only(self):
        from datetime import date, timedelta
        app = self.controller
        self.wait_for(lambda: not app.busy)
        library = app.library
        library.search("봄날")
        library.setFilters("photo", "posted", "sample")
        library.setFavoriteOnly(True)
        library.recentDays(7)
        self.assertEqual(app.editSearch("이번 주", False), "")
        self.wait_for(lambda: not app.busy)
        library.resetFilters()
        self.assertTrue(app.openSearch("이번 주"))
        self.assertTrue(library.filterFavoriteOnly)
        self.assertEqual(library.filterAuthor, "sample")
        self.assertEqual(library.dateFrom, (date.today() - timedelta(days=6)).isoformat())
        self.assertIn("봄날", library.filterSummary)
        self.assertTrue(app.editSearch("이번 주", False))
        saved = app._output
        app._output = saved + "2"
        self.assertFalse(app.openSearch("이번 주"))
        self.assertEqual(app.savedSearchNames, [])
        app._output = saved
        self.assertEqual(app.editSearch("이번 주", True), "")
        self.assertEqual(app.savedSearchNames, [])

    def test_a_new_day_does_not_make_a_relative_search_a_different_search(self):
        from datetime import date, timedelta
        app = self.controller
        self.wait_for(lambda: not app.busy)
        library = app.library
        library.recentDays(7)
        self.assertEqual(app.editSearch("최근", False), "")
        self.wait_for(lambda: not app.busy)
        saved = app._saved_searches()["최근"]
        for name, offset in (("first", 10), ("last", 4)):
            saved[name] = (date.today() - timedelta(days=offset)).isoformat()
        review = app.reviewSearch("최근")
        self.assertEqual(review["current"], review["saved"])
        self.assertFalse(review["canReplace"])
        self.assertTrue(app.changeSearch(review["token"], "replace", ""))
        library.recentDays(30)
        self.assertTrue(app.reviewSearch("최근")["canReplace"])

    def test_failed_replace_retains_the_saved_conditions_and_the_current_gallery(self):
        app = self.controller
        self.wait_for(lambda: not app.busy)
        library = app.library
        library.search("이전")
        self.assertEqual(app.editSearch("검색", False), "")
        self.wait_for(lambda: not app.busy)
        library.search("현재")
        review = app.reviewSearch("검색")
        self.settings.update.side_effect = OSError("private")
        self.assertEqual(app.changeSearch(review["token"], "replace", ""), "")
        self.wait_for(lambda: not app.busy)
        self.assertNotIn("private", app.searchError)
        self.assertTrue(app.searchError)
        self.assertIn("이전", app.searchSummary("검색"))
        self.assertIn("현재", app.searchSummary(""))
        self.assertTrue(app.reviewSearch("검색")["canReplace"])

    def test_rename_preview_and_overwrite_never_change_the_active_filters(self):
        app = self.controller
        self.wait_for(lambda: not app.busy)
        library = app.library
        library.search("봄날")
        library.recentDays(30)
        self.assertEqual(app.editSearch("기존", False), "")
        self.wait_for(lambda: not app.busy)
        library.resetFilters()
        library.setFilters("photo", "posted", "new")
        library.setFavoriteOnly(True)
        self.assertEqual(app.editSearch("중복", False), "")
        self.wait_for(lambda: not app.busy)
        snapshot = app.reviewSearch("기존")
        self.assertIn("봄날", snapshot["saved"])
        self.assertIn("최근 30일", snapshot["saved"])
        self.assertIn("작성자 @new", snapshot["current"])
        self.assertTrue(snapshot["canReplace"])
        requested = library.search_settings()
        for name in ("", "중복", "김" * 41):
            self.assertTrue(app.changeSearch(snapshot["token"], "rename", name))
        self.assertFalse(app.changeSearch(snapshot["token"], "rename", "바꾼 이름"))
        self.wait_for(lambda: not app.busy)
        self.assertEqual(app.savedSearchNames, ["바꾼 이름", "중복"])
        self.assertIn("봄날", app.searchSummary("바꾼 이름"))
        self.assertTrue(app.changeSearch(snapshot["token"], "replace", ""))
        current = app.reviewSearch("바꾼 이름")
        self.assertEqual(app.changeSearch(current["token"], "replace", ""), "")
        self.wait_for(lambda: not app.busy)
        self.assertEqual(library.search_settings(), requested)
        library.resetFilters()
        self.assertTrue(app.openSearch("바꾼 이름"))
        self.assertEqual(library.search_settings(), requested)

    def test_stale_previews_and_failed_writes_preserve_the_saved_conditions(self):
        app = self.controller
        self.wait_for(lambda: not app.busy)
        self.assertFalse(app.editSearch("원본", False))
        self.wait_for(lambda: not app.busy)
        app.library.search("새 조건")
        review = app.reviewSearch("원본")
        app.library.search("다른 조건")
        self.assertTrue(app.changeSearch(review["token"], "replace", ""))
        original = app._output
        app._output += "2"
        self.assertTrue(app.changeSearch(review["token"], "delete", ""))
        app._output = original
        current = app.reviewSearch("원본")
        self.settings.update.side_effect = OSError("private")
        self.assertFalse(app.changeSearch(current["token"], "rename", "신규"))
        self.wait_for(lambda: not app.busy)
        self.assertEqual(app.savedSearchNames, ["원본"])
        self.assertNotIn("private", app.searchError)
        self.assertIn("이전", app.searchError)
        self.settings.update.side_effect = None
        self.assertTrue(app.openSearch("원본"))
        self.assertEqual(app.library.search_settings()["query"], "")
        review = app.reviewSearch("원본")
        self.assertFalse(app.changeSearch(review["token"], "delete", ""))
        self.wait_for(lambda: not app.busy)
        self.assertFalse(app.searchError)
        self.assertFalse(app.savedSearchNames)

    def test_close_cancels_a_download_waiting_for_settings_commit(self):
        options = JobOptions("example", self.controller.outputFolder)
        self.patch("luvbox.qt_app.ApplicationController._prepare_save",
                   new=staticmethod(lambda *_args: {"options": options}))

        def commit(changes):
            self.entered.set()
            self.release.wait(4)

        self.settings.update.side_effect = commit
        self.controller.startSave()
        self.wait_for(lambda: self.entered.is_set())
        self.controller.requestClose()
        self.release.set()
        self.wait_for(lambda: self.controller.shutdownReady)
        self.controller.download.start.assert_not_called()

    def test_failed_older_toggle_does_not_replace_a_newer_successful_toggle(self):
        self.settings.update.side_effect = self.blocked_update
        self.controller.setPreference("confirm_each", True)
        self.assertTrue(self.entered.wait(1))
        self.controller.setPreference("confirm_each", False)
        # The first call already entered blocked_update; only the second call
        # uses this replacement side effect after the first is released.
        self.settings.update.side_effect = lambda changes: None
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertFalse(self.controller.preferences["confirm_each"])
        self.assertFalse(self.controller.download._service._review_enabled)
        self.assertEqual(self.controller.error, "")

    def test_two_failed_toggles_restore_the_last_committed_value(self):
        self.settings.update.side_effect = self.blocked_update
        self.controller.setPreference("confirm_each", True)
        self.assertTrue(self.entered.wait(1))
        self.controller.setPreference("confirm_each", False)
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertFalse(self.controller.preferences["confirm_each"])
        self.assertFalse(self.controller.download._service._review_enabled)

    def test_saving_one_preference_keeps_the_form_editable_and_reports_a_rollback(self):
        self.settings.update.side_effect = self.blocked_update
        previous = self.controller.status
        self.controller.setPreference("include_videos", False)
        self.assertTrue(self.entered.wait(1))
        self.assertTrue(self.controller.busy)
        self.assertFalse(self.controller.operationBusy)
        self.assertEqual(self.controller.status, previous)
        self.controller.setPreference("include_gifs", False)
        self.controller.setPreference("include_gifs", False)
        self.assertFalse(self.controller.preferences["include_gifs"])
        self.settings.update.side_effect = None
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.settings.update.call_count, 2)
        self.assertTrue(self.controller.preferences["include_videos"])
        self.assertFalse(self.controller.preferences["include_gifs"])
        self.assertIn("설정을 저장하지 못했습니다", self.controller.error)
        self.controller.setPreference("include_videos", False)
        self.wait_for(lambda: not self.controller.busy)
        self.assertFalse(self.controller.preferences["include_videos"])
        self.assertEqual(self.controller.error, "")

    def test_automatic_classification_follows_its_switch_and_a_failed_save_restores_it(self):
        library = self.controller.library
        self.assertTrue(library._auto_classify)                 # on unless switched off
        self.controller.setPreference("auto_classify", False)
        self.assertFalse(library._auto_classify)
        self.wait_for(lambda: not self.controller.busy)
        self.assertFalse(self.controller.preferences["auto_classify"])
        self.settings.update.assert_called_with({"auto_classify": False})
        # A save that fails puts the switch, and what the gallery does, back.
        self.settings.update.side_effect = self.blocked_update
        self.controller.setPreference("auto_classify", True)
        self.assertTrue(self.entered.wait(1))
        self.assertTrue(library._auto_classify)
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertFalse(self.controller.preferences["auto_classify"])
        self.assertFalse(library._auto_classify)

    def test_a_finished_save_that_brought_files_asks_the_gallery_to_classify_them(self):
        asked = []
        self.controller.library.classifyNewPhotos = lambda: asked.append(True)
        # Nothing saved: nothing to classify.
        self.controller._download._saved = 0
        self.controller._download_event({"type": "finished", "status": "finished"})
        self.controller._download_event({"type": "process_exit", "code": 0})
        self.assertEqual(asked, [])
        # Files were saved: one request when the save's process has ended, not at every saved file.
        self.controller._download._saved = 3
        self.controller._download_event({"type": "saved", "path": "x.jpg"})
        self.controller._download_event({"type": "finished", "status": "finished"})
        self.assertEqual(asked, [])
        self.controller._download_event({"type": "process_exit", "code": 0})
        self.assertEqual(asked, [True])
        # A save that ended with an error still classifies what it did bring.
        self.controller._download_event({"type": "process_exit", "code": 1})
        self.assertEqual(asked, [True, True])
        self.wait_for(lambda: not self.controller.busy)

    def test_abrupt_download_exit_keeps_observed_unsaved_reasons_in_history(self):
        from luvbox.activity import outcome_page

        self.controller._begin_manual_outcome()
        download = self.controller.download
        for kind in ("size-skipped", "failed", "failed"):
            download._service._emit(download.jobId, {"type": kind})
        download._service._emit(download.jobId, {"type": "process_exit", "code": 1})
        download._pump()

        self.wait_for(lambda: outcome_page(origin="manual")["total"] == 1)
        outcome = outcome_page(origin="manual")["rows"][0]
        self.assertEqual((outcome["status"], outcome["size_skipped"], outcome["failed_media"]), ("error", 1, 2))

    def test_saved_files_notify_the_gallery_once_until_it_is_refreshed(self):
        notices = []
        self.controller.changed.connect(lambda: notices.append(self.controller.galleryChanged))
        saved = {"type": "saved", "path": "photo.jpg"}
        for _ in range(3):
            self.controller._download_event(saved)
        self.assertEqual(notices, [True])
        self.controller.refreshGallery()
        self.controller._download_event(saved)
        self.assertEqual(notices, [True, False, True])

    def test_excluding_or_releasing_media_reloads_the_gallery(self):
        refreshed = []
        self.controller.library.refresh = lambda: refreshed.append(True)
        # Not looking at the gallery: it is read again when it is shown.
        self.controller.galleryVisible(False)
        self.controller.records.catalogChanged.emit()
        self.assertEqual(refreshed, [])
        self.assertTrue(self.controller._gallery_dirty)
        self.controller.galleryVisible(True)
        self.assertEqual(refreshed, [True])
        self.assertFalse(self.controller._gallery_dirty)
        # Looking at it: at once.
        self.controller.records.catalogChanged.emit()
        self.assertEqual(refreshed, [True, True])
        self.wait_for(lambda: not self.controller.busy)

    def test_failed_details_toggle_restores_the_hidden_state(self):
        self.settings.update.side_effect = self.blocked_update
        self.controller.setPreference("detailed_progress", True)
        self.assertTrue(self.entered.wait(1))
        self.assertTrue(self.controller.download.detailsEnabled)
        self.release.set()
        self.wait_for(lambda: not self.controller.busy)
        self.assertFalse(self.controller.preferences["detailed_progress"])
        self.assertFalse(self.controller.download.detailsEnabled)

    def test_details_toggle_is_available_during_a_save(self):
        self.controller.download._running = True
        try:
            self.controller.setPreference("detailed_progress", True)
            self.wait_for(lambda: not self.controller._pending_settings)
            self.assertTrue(self.controller.download.detailsEnabled)
            self.settings.update.assert_called_with({"detailed_progress": True})
        finally:
            self.controller.download._running = False
