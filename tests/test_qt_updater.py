"""The update notice's controller: when it checks, what it shows, and the install on a click."""

from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
import os
from pathlib import Path
import shutil
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch
import weakref

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox import updater
from tests.release_server import ReleaseServer, make_program


_QT_AVAILABLE = find_spec("PySide6") is not None
if _QT_AVAILABLE:
    from PySide6.QtCore import QCoreApplication
    from luvbox.app_settings import default_settings
    from luvbox.qt_updater import UpdateController


@unittest.skipUnless(_QT_AVAILABLE, "optional Qt dependencies are not installed")
class UpdateControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.server = ReleaseServer()
        self.addCleanup(self.server.close)
        self.folder = Path(tempfile.mkdtemp(prefix="luvbox-qt-updater-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.launcher = self.folder / "place" / "LuvBox.exe"
        self.launcher.parent.mkdir()
        self.old = make_program("1.8.0")
        self.launcher.write_bytes(self.old)
        self.settings = Mock()

    def controller(self, *, launcher=True, current="1.8.0", **preferences):
        made = UpdateController(settings=self.settings, preferences={**default_settings(), **preferences},
                                current=current, source=self.server.source,
                                launcher=(lambda: self.launcher) if launcher else (lambda: None),
                                folder=self.folder / "updates")
        self.addCleanup(self.close, made)
        return made

    def close(self, controller):
        controller.shutdown()
        self.wait(lambda: controller._shutdown_complete and controller.worker_stopped())

    def wait(self, condition, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.application.processEvents()
            if condition():
                return
            time.sleep(0.005)
        self.fail("The update controller did not settle")

    def paths(self):
        return [path for path, _headers in self.server.requests]

    def test_nothing_is_requested_until_asked_and_never_when_the_check_is_off(self):
        self.server.publish("1.9.0")
        controller = self.controller(update_check=False)
        controller.startAutomaticCheck()
        controller._recheck_if_due()
        for _ in range(40):
            self.application.processEvents()
            time.sleep(0.005)
        self.assertEqual(self.paths(), [])
        self.assertEqual(controller.state, "idle")
        self.assertFalse(controller.noticeVisible)
        # Making the controller, reading its properties and closing it sends nothing either.
        self.assertEqual(self.controller().status, "아직 확인하지 않았어요")
        self.assertEqual(self.paths(), [])

    def test_every_start_checks_even_right_after_an_earlier_check(self):
        self.server.publish("1.9.0")
        recent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        controller = self.controller(update_checked_at=recent)
        controller.startAutomaticCheck()
        self.wait(lambda: controller.state == "available")
        self.assertEqual(self.paths(), ["/latest"])
        self.assertTrue(controller._recheck_timer.isActive())

    def test_an_unusable_saved_check_date_leaves_the_status_unchecked(self):
        stamps = ["bad timestamp", "0001-01-01T00:00:00+23:59", "9999-12-31T23:59:59-23:59"]
        if os.name == "nt":
            stamps.append("0001-01-01T00:00:00")
        for stamp in stamps:
            with self.subTest(stamp=stamp):
                controller = self.controller(update_checked_at=stamp, update_check=False)
                self.assertEqual(controller.status, "아직 확인하지 않았어요")
        self.assertEqual(self.paths(), [])

    def test_while_running_it_looks_again_only_when_due(self):
        self.server.publish("1.9.0")
        controller = self.controller()
        controller._checked_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        controller._recheck_if_due()
        for _ in range(40):
            self.application.processEvents()
            time.sleep(0.005)
        self.assertEqual(self.paths(), [])
        controller._checked_at = (datetime.now(timezone.utc) - updater.CHECK_INTERVAL).isoformat()
        controller._recheck_if_due()
        self.wait(lambda: controller.state == "available")
        self.assertEqual(self.paths(), ["/latest"])
        controller.shutdown()
        self.assertFalse(controller._recheck_timer.isActive())

    def test_the_check_at_start_finds_a_release_shows_it_and_remembers_it(self):
        program = self.server.publish("1.9.0")
        old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        controller = self.controller(update_checked_at=old)
        controller.startAutomaticCheck()
        self.wait(lambda: controller.state == "available")
        self.assertEqual(self.paths(), ["/latest"])
        self.assertTrue(controller.noticeVisible)
        self.assertEqual((controller.version, controller.notes, controller.canInstall),
                         ("1.9.0", "· 첫째: 고친 것\n· 둘째", True))
        self.assertEqual(controller.status, "새 버전이 나왔어요 · 1.9.0")
        self.wait(lambda: self.settings.update.called)
        saved = self.settings.update.call_args.args[0]
        self.assertEqual(saved["update_found"], {"version": "1.9.0", "notes": "· 첫째: 고친 것\n· 둘째",
                                                 "installable": True, "size": len(program)})
        self.assertFalse(updater.check_due(True, saved["update_checked_at"]))
        # Hidden for this session by "later"; settings still show it.
        controller.dismiss()
        self.assertFalse(controller.noticeVisible)
        self.assertEqual(controller.status, "새 버전이 나왔어요 · 1.9.0")

    def test_a_release_found_earlier_is_shown_at_start_before_the_new_check_answers(self):
        recent = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        remembered = {"version": "1.9.0", "notes": "· 기억한 변경", "installable": True, "size": 2_000_000}
        controller = self.controller(update_checked_at=recent, update_found=remembered, update_check=False)
        self.assertFalse(controller.noticeVisible)  # only once the window is up
        controller.startAutomaticCheck()
        self.assertTrue(controller.noticeVisible)
        self.assertEqual((controller.state, controller.version, controller.notes), ("available", "1.9.0", "· 기억한 변경"))
        self.assertEqual(self.paths(), [])
        # Already running that version or a later one: the stale note is ignored.
        for current in ("1.9.0", "1.10.0"):
            other = self.controller(current=current, update_checked_at=recent, update_found=remembered,
                                    update_check=False)
            other.startAutomaticCheck()
            self.assertFalse(other.noticeVisible)
            self.assertEqual(other.version, "")
        for damaged in ("1.9.0", ["1.9.0"], {"version": "v1.9.0"}, {"version": None}, {"notes": "x"}, None):
            other = self.controller(update_checked_at=recent, update_found=damaged, update_check=False)
            other.startAutomaticCheck()
            self.assertFalse(other.noticeVisible, damaged)

    def test_check_now_uses_the_background_check_already_in_progress(self):
        program = self.server.publish("1.9.1")
        remembered = {"version": "1.9.0", "notes": "", "installable": True, "size": len(program)}
        controller = self.controller(update_found=remembered)
        started, proceed = Event(), Event()
        check = updater.check

        def delayed_check(*args, **kwargs):
            started.set()
            if not proceed.wait(5):
                raise TimeoutError("The test did not release the running check")
            return check(*args, **kwargs)

        with patch.object(updater, "check", side_effect=delayed_check):
            try:
                controller.startAutomaticCheck()
                self.assertTrue(started.wait(5))
                self.assertTrue(controller.noticeVisible)
                controller.checkNow()
                self.assertEqual(controller.state, "checking")
            finally:
                proceed.set()
            self.wait(lambda: controller.state == "available" and controller.version == "1.9.1")
            controller.shutdown()
            controller._worker.join(5)
            self.assertFalse(controller._worker.is_alive())

        self.assertEqual(self.paths(), ["/latest"])

    def test_checking_by_hand_reports_the_latest_version_and_failures(self):
        self.server.publish("1.8.0")
        controller = self.controller()
        controller.checkNow()
        self.assertEqual(controller.state, "checking")
        self.assertTrue(controller.busy)
        self.wait(lambda: controller.state == "current")
        self.assertEqual(controller.status, "최신 버전이에요")
        self.assertFalse(controller.noticeVisible)
        self.server.status = 403
        controller.checkNow()
        self.wait(lambda: controller.state == "failed")
        self.assertEqual(controller.status, updater.MESSAGES["limited"])
        self.assertFalse(controller.noticeVisible)

    def test_a_failed_check_by_hand_keeps_the_release_found_earlier(self):
        self.server.publish("1.9.0")
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        self.server.status = 500
        controller.checkNow()
        self.wait(lambda: controller.state == "available" and controller.error)
        self.assertEqual(controller.status, updater.MESSAGES["network"])
        self.assertTrue(controller.noticeVisible)
        self.assertEqual(controller.version, "1.9.0")
        self.server.status = 200
        controller.checkNow()
        self.wait(lambda: controller.state == "available" and not controller.error)
        self.assertEqual(controller.status, "새 버전이 나왔어요 · 1.9.0")

    def test_a_failed_check_nobody_asked_for_stays_quiet(self):
        self.server.status = 500
        controller = self.controller()
        controller.startAutomaticCheck()
        self.wait(lambda: self.paths() == ["/latest"] and controller.state == "idle")
        self.assertEqual(controller.error, "")
        self.assertFalse(controller.noticeVisible)
        self.assertFalse(self.settings.update.called)

    def test_one_click_fetches_verifies_and_replaces_the_launcher(self):
        program = self.server.publish("1.9.0")
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        states = []
        app_data_isolation.connect_for_test(self, controller.changed, lambda: states.append(controller.state))
        controller.install()
        self.assertEqual(controller.state, "downloading")
        self.wait(lambda: controller.state == "ready")
        self.assertEqual(self.launcher.read_bytes(), program)
        self.assertEqual(sorted(path.name for path in self.launcher.parent.iterdir()), ["LuvBox.exe"])
        self.assertEqual(list((self.folder / "updates").iterdir()), [])
        self.assertEqual(controller.progress, 1.0)
        self.assertTrue(controller.noticeVisible)
        self.assertEqual(controller.status, "1.9.0 준비 완료")
        # The click reads the latest release once more before it downloads (1.10.4).
        self.assertEqual(self.paths(), ["/latest", "/latest", "/download/v1.9.0/SHA256-1.9.0.txt",
                                        "/download/v1.9.0/LuvBox.exe"])
        self.assertNotIn("failed", states)
        # Restarting is the application's decision; nothing is pending until it says so.
        self.assertFalse(controller.restart_pending)
        controller.confirm_restart()
        self.assertTrue(controller.restart_pending)
        # A second click or check cannot start another download over the finished one.
        controller.install()
        controller.checkNow()
        self.assertEqual(controller.state, "ready")

    def test_a_download_that_does_not_match_its_checksum_changes_nothing(self):
        self.server.publish("1.9.0", checksum="b" * 64)
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        controller.install()
        self.wait(lambda: controller.state == "failed")
        self.assertEqual(controller.error, updater.MESSAGES["checksum"])
        self.assertTrue(controller.noticeVisible)
        self.assertEqual(self.launcher.read_bytes(), self.old)
        self.assertEqual(list((self.folder / "updates").iterdir()), [])
        self.assertFalse(controller.restart_pending)
        # "다시 시도" runs the same install again once the release is right.
        program = self.server.publish("1.9.0")
        controller.install()
        self.wait(lambda: controller.state == "ready")
        self.assertEqual(self.launcher.read_bytes(), program)

    def test_cancelling_returns_to_the_notice_and_leaves_the_launcher(self):
        self.server.publish("1.9.0", make_program("1.9.0", os.urandom(2 * 1024 * 1024)))
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        self.server.slow.clear()   # the server holds the transfer until released
        controller.install()
        self.wait(lambda: "/download/v1.9.0/LuvBox.exe" in self.paths())
        controller.cancel()
        self.server.slow.set()
        self.wait(lambda: controller.state == "available")
        self.assertEqual(controller.progress, 0.0)
        self.assertEqual(self.launcher.read_bytes(), self.old)
        self.assertEqual(list((self.folder / "updates").iterdir()), [])

    def test_cancelling_while_the_checksum_response_is_interrupted_returns_to_the_notice(self):
        self.server.publish("1.9.0")
        checksum_path = "/download/v1.9.0/SHA256-1.9.0.txt"
        self.server.interrupted_chunks.add(checksum_path)
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        reading, resume = Event(), Event()
        read = updater._read_limited

        def hold_checksum(response, limit):
            if response.url.endswith(checksum_path):
                reading.set()
                resume.wait(5)
            return read(response, limit)

        with patch.object(updater, "_read_limited", side_effect=hold_checksum):
            controller.install()
            try:
                self.wait(reading.is_set)
                controller.cancel()
            finally:
                resume.set()
            self.wait(lambda: not controller.busy)

        self.assertEqual((controller.state, controller.error), ("available", ""))
        self.assertEqual(self.launcher.read_bytes(), self.old)
        self.assertEqual(self.paths(), ["/latest", "/latest", checksum_path])

    def test_without_a_launcher_or_the_release_files_the_page_is_offered_instead(self):
        self.server.publish("1.9.0")
        source_run = self.controller(launcher=False)
        source_run.checkNow()
        self.wait(lambda: source_run.state == "available")
        self.assertFalse(source_run.canInstall)
        source_run.install()
        self.assertEqual(source_run.state, "available")
        self.server.publish("1.9.0", with_program=False)
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        self.assertFalse(controller.canInstall)
        with patch("luvbox.qt_updater.QDesktopServices.openUrl") as opened:
            controller.openReleasePage()
        self.assertEqual(opened.call_args.args[0].toString(), "https://github.com/white-critter/LuvBox/releases/latest")

    def test_the_switch_controls_automatic_checks(self):
        controller = self.controller()
        self.assertTrue(controller.autoCheck)
        controller.set_auto_check(False)
        self.assertFalse(controller.autoCheck)
        controller.startAutomaticCheck()
        self.assertEqual(self.paths(), [])
        # A damaged saved value falls back to checking, the default.
        self.assertTrue(self.controller(update_check="yes").autoCheck)

    def test_closing_during_a_download_does_not_wait_for_the_network(self):
        self.server.publish("1.9.0", make_program("1.9.0", os.urandom(2 * 1024 * 1024)))
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        self.server.slow.clear()
        controller.install()
        self.wait(lambda: "/download/v1.9.0/LuvBox.exe" in self.paths())
        started = time.monotonic()
        finished = []
        controller.shutdownFinished.connect(lambda: finished.append(True))
        controller.shutdown()
        self.wait(lambda: finished, timeout=3)
        self.assertLess(time.monotonic() - started, 2)
        self.assertFalse(controller.noticeVisible)
        self.assertEqual(self.launcher.read_bytes(), self.old)
        self.assertFalse(controller.worker_stopped())
        self.server.slow.set()
        self.wait(controller.worker_stopped)

    def test_cancelling_or_closing_during_launcher_staging_keeps_the_old_program(self):
        self.server.publish("1.9.0")
        for action in ("cancel", "shutdown"):
            with self.subTest(action=action):
                self.launcher.write_bytes(self.old)
                controller = self.controller()
                controller.checkNow()
                self.wait(lambda: controller.state == "available")
                staging, resume = Event(), Event()
                fsync = os.fsync
                staged = self.launcher.with_name(self.launcher.name + ".new")

                def hold_staging(descriptor):
                    if staged.exists():
                        staging.set()
                        resume.wait(5)
                    return fsync(descriptor)

                with patch.object(updater.os, "fsync", side_effect=hold_staging):
                    controller.install()
                    try:
                        self.wait(staging.is_set)
                        if action == "cancel":
                            controller.cancel()
                        else:
                            closed = controller.shutdown()
                    finally:
                        resume.set()
                    if action == "cancel":
                        self.wait(lambda: controller.state != "downloading")
                        self.assertEqual(controller.state, "available")
                    else:
                        controller._worker.join(5)
                        self.assertFalse(controller._worker.is_alive())
                        self.assertTrue(closed)
                self.assertEqual(self.launcher.read_bytes(), self.old)
                self.assertFalse(staged.exists())
                self.assertEqual(list((self.folder / "updates").iterdir()), [])

    def test_closing_during_launcher_replacement_waits_for_the_new_program(self):
        program = self.server.publish("1.9.0")
        controller = self.controller()
        controller.checkNow()
        self.wait(lambda: controller.state == "available")
        replacing, resume = Event(), Event()
        replace = updater._replace_with_retry

        def hold_replacement(source, target):
            if target == self.launcher:
                replacing.set()
                resume.wait(5)
            return replace(source, target)

        with patch.object(updater, "_replace_with_retry", side_effect=hold_replacement):
            controller.install()
            try:
                self.wait(replacing.is_set)
                self.assertFalse(controller.shutdown())
            finally:
                resume.set()
            self.wait(lambda: controller._shutdown_complete)
        self.assertEqual(self.launcher.read_bytes(), program)

    def test_a_download_left_by_an_earlier_run_is_removed_at_the_next_start(self):
        updates = self.folder / "updates"
        updates.mkdir()
        an_hour_ago = time.time() - 3600
        (updates / "LuvBox-1.9.0.exe.part").write_bytes(b"cut off when the application closed")
        os.utime(updates / "LuvBox-1.9.0.exe.part", (an_hour_ago, an_hour_ago))
        (updates / "LuvBox-1.9.1.exe.part").write_bytes(b"another LuvBox is still fetching this")
        (updates / "notes.txt").write_bytes(b"not ours")
        controller = self.controller(update_check=False)
        controller.startAutomaticCheck()
        self.wait(lambda: not (updates / "LuvBox-1.9.0.exe.part").exists())
        self.assertEqual(sorted(path.name for path in updates.iterdir()), ["LuvBox-1.9.1.exe.part", "notes.txt"])
        # Tidying asks the network nothing, shows nothing, and happens once.
        self.assertEqual(self.paths(), [])
        self.assertEqual(controller.state, "idle")
        self.assertFalse(controller.noticeVisible)
        os.utime(updates / "LuvBox-1.9.1.exe.part", (an_hour_ago, an_hour_ago))
        controller.startAutomaticCheck()
        for _ in range(40):
            self.application.processEvents()
            time.sleep(0.005)
        self.assertTrue((updates / "LuvBox-1.9.1.exe.part").exists())


@unittest.skipUnless(_QT_AVAILABLE, "optional Qt dependencies are not installed")
class ApplicationUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])

    def test_finished_signals_do_not_keep_closed_controllers_alive(self):
        from luvbox.qt_app import ApplicationController

        with (tempfile.TemporaryDirectory() as folder,
              patch.dict(os.environ, {"LOCALAPPDATA": folder}),
              patch("luvbox.qt_schedule.task_status", return_value={"registered": False})):
            controller = ApplicationController()
            app_ref = weakref.ref(controller)
            child_ref = weakref.ref(controller.updates)
            controller.requestClose()
            deadline = time.monotonic() + 10
            while not (controller.shutdownReady and controller.updates.worker_stopped()) and time.monotonic() < deadline:
                self.application.processEvents()
                time.sleep(0.005)
            self.assertTrue(controller.shutdownReady)
            self.assertTrue(controller.updates.worker_stopped())
            del controller
            self.application.processEvents()
            self.assertIsNone(app_ref())
            self.assertIsNone(child_ref())

    def test_exiting_during_a_check_keeps_the_new_automatic_update_setting(self):
        from luvbox.app_settings import SettingsRepository
        from luvbox.qt_app import ApplicationController

        checking, finish_check, check_done = Event(), Event(), Event()

        def slow_check(*args, **kwargs):
            checking.set()
            finish_check.wait(10)
            check_done.set()
            raise updater.UpdateError("network")

        with (tempfile.TemporaryDirectory(prefix="luvbox-qt-update-app-") as folder,
              patch.dict(os.environ, {"LOCALAPPDATA": folder}),
              patch("luvbox.qt_schedule.task_status", return_value={"registered": False}),
              patch.object(updater, "check", side_effect=slow_check)):
            controller = ApplicationController()
            try:
                controller.updates.startAutomaticCheck()
                self.assertTrue(checking.wait(2))
                controller.setPreference("update_check", False)
                self.assertFalse(controller.updates.autoCheck)
                controller.requestClose()
                deadline = time.monotonic() + 5
                while not controller.shutdownReady and time.monotonic() < deadline:
                    self.application.processEvents()
                    time.sleep(0.005)
                self.assertTrue(controller.shutdownReady)
                self.assertFalse(check_done.is_set())
                self.assertFalse(SettingsRepository().load()["update_check"])
            finally:
                finish_check.set()
                controller.requestClose()
                controller.updates._worker.join(timeout=2)

    def test_the_application_owns_an_update_part_that_stays_offline_and_closes_with_it(self):
        from luvbox.qt_app import ApplicationController

        folder = tempfile.TemporaryDirectory(prefix="luvbox-qt-update-app-")
        self.addCleanup(folder.cleanup)
        settings = Mock()
        settings.load.return_value = {**default_settings(), "account": "example",
                                      "output_dir": str(Path(folder.name) / "media")}
        patches = [patch("luvbox.qt_app.SettingsRepository", return_value=settings),
                   patch("luvbox.qt_accounts.AccountController._read_state", new=staticmethod(lambda: {
                       "accounts": [], "identity": {}, "connected": True})),
                   patch("luvbox.qt_schedule.task_status", return_value={"registered": False}),
                   patch.dict(os.environ, {"LOCALAPPDATA": folder.name}),
                   patch.object(updater, "check", side_effect=AssertionError("no request at start")),
                   patch.object(updater.urllib.request, "build_opener", side_effect=AssertionError("no connection"))]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        controller = ApplicationController()
        self.assertIs(controller.updates, controller._updates)
        self.assertEqual(controller.updates.state, "idle")
        # Restarting is only possible once a fetched version is in place.
        self.assertFalse(controller.prepareRestart())
        self.assertFalse(controller.updates.restart_pending)
        controller.updates._state = "ready"
        self.assertTrue(controller.prepareRestart())
        self.assertTrue(controller.updates.restart_pending)
        controller.requestClose()
        deadline = time.monotonic() + 10
        while not controller.shutdownReady and time.monotonic() < deadline:
            self.application.processEvents()
            time.sleep(0.005)
        self.assertTrue(controller.shutdownReady)
        self.assertIn("updates", controller._shutdown_parts)
        self.assertFalse(controller.prepareRestart())


if __name__ == "__main__":
    unittest.main()
