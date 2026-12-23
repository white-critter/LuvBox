"""A modal update flow preserves the active page and respects pending decisions.

The real MainWindow.qml and application controller run against a local release
server and a stand-in LuvBox.exe in a temporary folder. `--screenshots DIR`
keeps pictures of each step; without QT_QPA_PLATFORM it opens a real window.
"""

from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
try:
    from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
except ModuleNotFoundError:      # run as a script: the tests folder is the path
    import app_data_isolation  # noqa: F401


ROOT = Path(__file__).resolve().parents[1]


def scene(screenshot_dir=None):
    from contextlib import ExitStack
    import tempfile
    import time
    from unittest.mock import patch

    from PySide6.QtCore import QObject, QPoint, QPointF, Qt, qInstallMessageHandler
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    sys.path.insert(0, str(ROOT))
    from luvbox import updater
    from luvbox.qt_app import ApplicationController
    from luvbox.qt_updater import UpdateController
    from luvbox.qt_wheel import WheelInputFilter
    from tests.release_server import ReleaseServer, make_program

    QQuickStyle.setStyle("Basic")
    application = QApplication([])
    for filename in ("Pretendard-Regular.ttf", "Pretendard-Bold.ttf"):
        QFontDatabase.addApplicationFont(str(ROOT / "assets/fonts/Pretendard" / filename))
    font = QFont("Pretendard")
    font.setPixelSize(14)
    application.setFont(font)
    messages = []
    previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
    resources = ExitStack()
    server = ReleaseServer()
    resources.callback(server.close)
    report = {"platform": application.platformName()}

    def wait(predicate, what, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            application.processEvents()
            if predicate():
                return
            time.sleep(.003)
        raise AssertionError("The scene did not reach: " + what)

    with resources:
        folder = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix="luvbox-update-notice-")))
        launcher = folder / "place" / "LuvBox.exe"
        launcher.parent.mkdir()
        original = make_program("1.8.0")
        launcher.write_bytes(original)
        resources.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": str(folder)}))
        resources.enter_context(patch("luvbox.qt_schedule.task_status", return_value={"registered": False}))
        resources.enter_context(patch(
            "luvbox.qt_app.UpdateController",
            side_effect=lambda parent, **options: UpdateController(
                parent, current="1.8.0", source=server.source, launcher=lambda: launcher,
                folder=folder / "updates", **options)))
        controller = ApplicationController()
        updates = controller.updates

        def release_transfer():
            # A failed assertion during a stalled transfer must not leave the
            # test program open when the temporary directory is cleaned up.
            updates.shutdown()
            server.slow.set()
            wait(updates.worker_stopped, "download thread stopped")

        resources.callback(release_transfer)
        wheel = WheelInputFilter()
        engine = QQmlApplicationEngine()
        engine.addImageProvider("thumbs", controller.library.provider)
        engine.setInitialProperties({"appController": controller, "galleryModel": controller.library.model,
                                     "wheelInputFilter": wheel})
        engine.load(ROOT / "assets/qt" / "MainWindow.qml")
        assert engine.rootObjects(), messages
        window = engine.rootObjects()[0]
        controller.shutdownFinished.connect(window.close)   # as luvbox.qt_app.launch does
        window.setWidth(1080)
        window.setHeight(760)
        window.requestActivate()
        wait(lambda: not controller.busy, "idle application")

        def find(name):
            value = window.findChild(QObject, name)
            assert value is not None, name
            return value

        def bounds(item):
            origin = item.mapToScene(QPointF(0, 0))
            return [round(origin.x()), round(origin.y()), round(item.width()), round(item.height())]

        def dialog_bounds():
            content = notice.property("contentItem")
            origin = content.mapToScene(QPointF(-content.x(), -content.y()))
            return [round(origin.x()), round(origin.y()),
                    round(notice.property("width")), round(notice.property("height"))]

        def click(name):
            item = find(name)
            assert item.property("visible") and item.property("enabled"), name
            left, top, width, height = bounds(item)
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(left + width // 2, top + height // 2))
            QTest.qWait(40)

        def screenshot(name):
            if screenshot_dir:
                destination = Path(screenshot_dir)
                destination.mkdir(parents=True, exist_ok=True)
                assert window.grabWindow().save(str(destination / (name + ".png")))

        notice = find("updateNotice")
        title = find("updateNoticeTitle")
        # Nothing was asked of the server by opening the window, and nothing is shown.
        assert not notice.property("visible") and not window.property("modalOpen")
        assert server.requests == []

        before_save = bounds(find("saveScroll"))
        long_change = "사진을 여러 장 정리할 때 보고 있던 위치를 유지하고 다음 사진으로 바로 넘어갈 수 있어요. " * 4
        server.publish("1.9.0", notes="### 주요 변경 사항\n\n- **새 기능**: 첫 번째 변경\n- 두 번째 변경\n"
                       f"- 세 번째 변경. {long_change}\n- 네 번째 변경. {long_change}\n")
        updates.checkNow()
        wait(lambda: updates.state == "available", "a found release")
        QTest.qWait(80)
        assert notice.property("visible") and window.property("currentScreen") == 0
        assert title.property("text") == "새 버전이 나왔어요 · 1.9.0"
        assert "지금 버전 1.8.0" in find("updateNoticeHint").property("text")
        for name in ("updateInstallButton", "updateLaterButton", "updateNotes"):
            assert find(name).property("visible"), name
        assert not find("updateRestartButton").property("visible")
        assert not find("updateReleasePageButton").property("visible")
        assert notice.property("modal") and window.property("modalOpen")
        report["notice_save"] = dialog_bounds()
        assert bounds(find("saveScroll")) == before_save
        screenshot("1-notice-save")
        click("navGallery")
        assert window.property("currentScreen") == 0, "click reached the dimmed gallery button"
        notes = find("updateNotes")
        assert notes.property("visible") and notes.height() > 20
        assert updates.notes.splitlines()[:2] == ["· 새 기능: 첫 번째 변경", "· 두 번째 변경"]
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: not notice.property("visible") and not window.property("modalOpen"), "deferred by Escape")
        assert launcher.read_bytes() == original

        # An explicit check in settings reopens the same release above the page.
        click("settingsButton")
        prefs = find("preferencesDialog")
        wait(lambda: prefs.property("visible") and not window.property("modalOpen"), "settings page")
        before_settings = bounds(prefs)

        # A background response must not take focus from an open list. Closing the
        # list with Escape should present the update without leaving settings.
        click("preferencesFolderMode")
        assert prefs.property("listOpen")
        updates.checkNow()
        wait(lambda: updates.state == "available" and updates.noticeVisible, "response during folder choice")
        QTest.qWait(80)
        assert prefs.property("listOpen") and not notice.property("visible")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: not prefs.property("listOpen") and notice.property("visible"), "notice after folder choice")
        assert prefs.property("visible")
        click("updateLaterButton")
        wait(lambda: not window.property("modalOpen"), "back to settings after folder choice")

        # A response arriving while typing must not commit just the first digit.
        click("advancedSettingsToggle")
        limit = find("videoLimitField")
        limit.forceActiveFocus()
        prior = controller.preferences["max_video_mb"]
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(window, Qt.Key.Key_3)
        assert limit.property("text") == "3" and prior != 3
        updates.checkNow()
        wait(lambda: updates.state == "available" and updates.noticeVisible, "response while typing")
        QTest.qWait(80)
        assert limit.hasActiveFocus() and not notice.property("visible")
        assert controller.preferences["max_video_mb"] == prior
        QTest.keyClick(window, Qt.Key.Key_7)
        QTest.keyClick(window, Qt.Key.Key_5)
        QTest.keyClick(window, Qt.Key.Key_Return)
        wait(lambda: notice.property("visible"), "notice after committing the whole limit")
        assert controller.preferences["max_video_mb"] == 375
        click("updateLaterButton")
        click("advancedSettingsToggle")
        QTest.qWait(80)
        assert bounds(prefs) == before_settings
        click("updateCheckButton")
        wait(lambda: notice.property("visible") and updates.state == "available", "manual check in settings")
        QTest.qWait(80)
        assert prefs.property("visible") and bounds(prefs) == before_settings
        assert window.property("modalOpen") and not find("workspaceBack").property("enabled")
        assert title.property("text") == "새 버전이 나왔어요 · 1.9.0"
        screenshot("2-notice-settings")
        window.setWidth(680)
        window.setHeight(480)
        QTest.qWait(120)
        small = dialog_bounds()
        report["notice_small"] = small
        assert small[0] >= 0 and small[0] + small[2] <= 680
        assert 60 <= small[1] and small[1] + small[3] <= 480, small
        assert abs(2 * small[0] + small[2] - window.width()) <= 2, small
        install = bounds(find("updateInstallButton"))
        assert install[0] + install[2] <= small[0] + small[2] and install[1] + install[3] <= small[1] + small[3]
        assert title.height() >= title.property("implicitHeight") - 1
        screenshot("4-notice-small-window")

        # Read long notes without reaching controls behind the modal dialog.
        wait(lambda: notes.height() > 0 and notes.property("contentHeight") > notes.height(), "overflowing notes")
        assert window.activeFocusItem() == find("updateLaterButton")
        QTest.keyClick(window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        assert window.activeFocusItem() == notes, "Tab skipped the scrollable update notes"
        QTest.keyClick(window, Qt.Key.Key_PageDown)
        assert notes.property("contentY") > 0, "Page Down did not scroll the update notes"
        QTest.keyClick(window, Qt.Key.Key_End)
        assert abs(notes.property("contentY") + notes.height() - notes.property("contentHeight")) < 1
        QTest.keyClick(window, Qt.Key.Key_Home)
        assert notes.property("contentY") == 0

        click("updateLaterButton")
        wait(lambda: not notice.property("visible") and prefs.property("visible"), "return to settings")
        assert "새 버전이 나왔어요 · 1.9.0" in updates.status
        assert not window.property("modalOpen")
        click("navGallery")
        wait(lambda: not controller.library.model.busy and not prefs.property("visible"), "gallery")

        # With all the optional rows open, the duplicate list and actions
        # must remain visible. Keyboard focus can reveal each row above them.
        click("galleryDuplicateFilter")
        wait(lambda: controller.library.filterDuplicateOnly and not controller.library.model.busy,
             "duplicate mode")
        click("galleryFilterToggle")
        click("gallerySelectionToggle")
        tools = find("galleryTools")
        selection = find("gallerySelectionBar")
        review = find("duplicateReview")
        wait(lambda: selection.isVisible() and tools.height() > 0, "visible gallery controls")
        QTest.qWait(80)
        assert review.height() >= 90
        assert bounds(review)[1] + review.height() <= bounds(selection)[1]
        assert bounds(selection)[1] + selection.height() <= window.height()

        def fully_visible(control):
            y = control.mapToItem(tools, QPointF(0, 0)).y()
            return 0 <= y and y + control.height() <= tools.height() + 1

        for name in ("galleryDuplicateNear", "galleryDateTo", "gallerySelectionToggle"):
            control = find(name)
            control.forceActiveFocus(Qt.FocusReason.TabFocusReason)
            wait(lambda: control.hasActiveFocus() and fully_visible(control), name + " visible by keyboard")
        click("gallerySelectionToggle")
        click("navGallery")
        wait(lambda: not controller.library.filterDuplicateOnly and not controller.library.model.busy,
             "ordinary gallery")
        # Keep the active date picker in place until its own action has finished.
        QTest.qWait(100)
        click("galleryDateFrom")
        popup = find("galleryDatePickerPopup")
        wait(lambda: popup.property("visible"), "calendar before the release arrives")
        field = find("galleryDateFrom")
        before = bounds(field)[1]
        program = server.publish("1.9.1", make_program("1.9.1", os.urandom(1024 * 1024)),
                                 notes="### 주요 변경 사항\n\n- 다음 변경\n")
        updates.checkNow()
        wait(lambda: updates.version == "1.9.1" and updates.state == "available", "the next release")
        QTest.qWait(60)
        assert not notice.property("visible") and popup.property("visible")
        assert bounds(field)[1] == before
        host = popup.property("parent")
        assert popup.property("x") + popup.property("width") <= host.width()
        assert popup.property("y") + popup.property("height") <= host.height()
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: not popup.property("visible") and notice.property("visible"), "notice after calendar")
        assert title.property("text") == "새 버전이 나왔어요 · 1.9.1"
        screenshot("3-notice-gallery")
        window.resize(1080, 760)
        QTest.qWait(80)

        # A removed asset and failed latest check leave a retry directly in the notice.
        del server.files["/download/v1.9.1/SHA256-1.9.1.txt"]
        with patch.object(updater, "check", side_effect=updater.UpdateError("limited")):
            click("updateInstallButton")
            wait(lambda: updates.state == "failed", "an unavailable release")
            assert title.property("text") == updater.MESSAGES["limited"]
            assert not updates.canInstall and not updates.version
            assert find("updateInstallButton").property("visible")
            assert find("updateInstallButton").property("text") == "다시 시도"
        server.publish("1.9.1", program)

        # One click fetches and verifies the program. Escape cannot hide an active transfer.
        server.slow.clear()
        before = len(server.requests)
        click("updateInstallButton")
        wait(lambda: len(server.requests) == before + 3, "fresh check, checksum and download request")
        assert updates.state == "downloading"
        assert title.property("text").startswith("1.9.1 받는 중")
        assert find("updateProgress").property("visible") and find("updateCancelButton").property("visible")
        assert not find("updateInstallButton").property("visible")
        screenshot("5-downloading")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        QTest.qWait(40)
        assert notice.property("visible") and window.property("modalOpen")
        assert find("updateLaterButton").property("text") == "창만 닫기"
        click("updateLaterButton")
        assert not window.property("modalOpen") and updates.state == "downloading"
        click("settingsButton")
        assert prefs.property("visible") and find("updateCheckButton").property("text") == "진행 상황 보기"
        click("updateCheckButton")
        wait(lambda: notice.property("visible") and find("updateProgress").property("visible"), "progress reopened")
        assert updates.state == "downloading" and len(server.requests) == before + 3
        click("updateLaterButton")
        click("navGallery")
        assert window.property("currentScreen") == 1
        server.slow.set()
        wait(lambda: updates.state == "ready", "the installed release")
        QTest.qWait(80)
        assert launcher.read_bytes() == program
        assert sorted(path.name for path in launcher.parent.iterdir()) == ["LuvBox.exe"]
        assert title.property("text") == "1.9.1 준비 완료"
        restart = find("updateRestartButton")
        assert restart.property("visible") and restart.property("enabled")
        assert not find("updateCancelButton").property("visible")
        controller.download._running = True
        controller.download.changed.emit()
        wait(lambda: not restart.property("enabled"), "no restart while saving")
        assert "저장이 끝나면" in find("updateNoticeHint").property("text")
        controller.download._running = False
        controller.download.changed.emit()
        wait(lambda: restart.property("enabled"), "restart after save")
        screenshot("6-ready")

        click("updateLaterButton")
        assert not notice.property("visible")

        # Settings can reopen the restart notice after it was dismissed.
        click("settingsButton")
        QTest.qWait(120)
        status = find("updateStatusLabel")
        assert "지금 버전 1.8.0" in status.property("text") and "1.9.1 준비 완료" in status.property("text")
        switch = find("updateAutoCheckSwitch")
        assert switch.property("checked") is True
        assert find("updateCheckButton").property("text") == "업데이트 안내 보기"
        click("updateAutoCheckSwitch")
        wait(lambda: updates.autoCheck is False, "the switch")
        assert switch.property("checked") is False
        screenshot("7-settings")
        click("updateCheckButton")
        wait(lambda: notice.property("visible") and prefs.property("visible"),
             "the reopened restart notice")
        assert updates.state == "ready" and launcher.read_bytes() == program
        screenshot("8-ready-reopened")

        # Restart: the window closes as usual, and only then is the launcher due to start.
        assert not updates.restart_pending
        click("updateRestartButton")
        wait(lambda: controller.shutdownReady and not window.isVisible(), "the closed window")
        assert updates.restart_pending
        report["requests"] = [path for path, _headers in server.requests]
        warnings = [message for message in messages if any(
            mark in message for mark in (".qml", "QQml", "ReferenceError", "TypeError", "Binding loop"))]
        assert not warnings, warnings
        wheel.close()
        controller._library.provider = None
        report.update(installed=True, restart_requested=True)
    qInstallMessageHandler(previous)
    return report


@unittest.skipUnless(find_spec("PySide6") is not None, "Qt dependencies are not installed")
class UpdateNoticeQmlTests(unittest.TestCase):
    def test_update_modal_from_settings_and_gallery_through_install_and_restart(self):
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                           PYTHONIOENCODING="utf-8")
        run = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scene"], cwd=ROOT,
                             env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertTrue(report["installed"] and report["restart_requested"])
        # Each check reads the release once. Opening a deferred notice, closing the
        # progress window and showing it again must never start another transfer.
        self.assertEqual(report["requests"], [
            "/latest",  # Initial check
            "/latest",  # Incoming result while choosing a folder layout
            "/latest",  # Incoming result while typing the size limit
            "/latest",  # Manual check in settings
            "/latest",  # New release while the calendar is open
            "/download/v1.9.1/SHA256-1.9.1.txt",  # Removed checksum
            "/latest", "/download/v1.9.1/SHA256-1.9.1.txt", "/download/v1.9.1/LuvBox.exe"])


if __name__ == "__main__":
    if "--scene" in sys.argv:
        shots = sys.argv[sys.argv.index("--screenshots") + 1] if "--screenshots" in sys.argv else None
        print(json.dumps(scene(shots), ensure_ascii=False))
    else:
        unittest.main()
