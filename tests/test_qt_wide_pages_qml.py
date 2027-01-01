"""The pages beside the sidebar follow the window: full width, and more columns as it widens."""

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
PAGES = ("preferencesDialog", "scheduleDialog", "connectionDialog", "shortcutHelp",
         "statisticsDialog", "runHistoryDialog", "savedSearchDialog")


def scene():
    import faulthandler

    # A layout that never settles would hang here rather than fail.
    faulthandler.dump_traceback_later(50, exit=True)
    from contextlib import ExitStack
    import tempfile
    import time
    from unittest.mock import patch

    from PySide6.QtCore import QMetaObject, QObject, QPointF, qInstallMessageHandler
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication
    from shiboken6 import delete

    sys.path.insert(0, str(ROOT))
    from luvbox.qt_app import ApplicationController
    from luvbox.qt_wheel import WheelInputFilter

    QQuickStyle.setStyle("Basic")
    application = QApplication([])
    messages = []
    previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
    controller = engine = window = wheel = None
    resources = ExitStack()

    def settle(milliseconds=60):
        until = time.monotonic() + milliseconds / 1000
        while time.monotonic() < until:
            application.processEvents()
            time.sleep(.003)

    def wait(predicate, label):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            application.processEvents()
            if predicate():
                return
            time.sleep(.003)
        raise AssertionError(label + ": timeout")

    def find(name):
        value = window.findChild(QObject, name)
        assert value is not None, name
        return value

    def corner(name):
        place = find(name).mapToScene(QPointF(0, 0))
        return place.x(), place.y()

    try:
        folder = resources.enter_context(tempfile.TemporaryDirectory(prefix="luvbox-wide-pages-"))
        resources.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": folder}))
        resources.enter_context(patch("luvbox.qt_schedule.task_status", return_value={"registered": False}))
        controller = ApplicationController()
        wheel = WheelInputFilter()
        engine = QQmlApplicationEngine()
        engine.addImageProvider("thumbs", controller.library.provider)
        engine.setInitialProperties({"appController": controller, "galleryModel": controller.library.model,
                                     "wheelInputFilter": wheel})
        engine.load(ROOT / "assets/qt/MainWindow.qml")
        assert engine.rootObjects(), messages
        window = engine.rootObjects()[0]
        wait(lambda: not controller.busy, "start")

        for width, height in ((680, 480), (1000, 720), (1280, 860), (1920, 1040)):
            window.resize(width, height)
            settle()
            # Saving: account and schedule stand beside the save itself once both fit.
            window.setProperty("currentScreen", 0)
            settle()
            connect, start, schedule = (corner(name) for name in (
                "saveConnectButton", "saveStartButton", "saveScheduleButton"))
            if width >= 1280:
                assert start[0] > connect[0] and schedule[1] > connect[1] and schedule[0] < start[0], (
                    width, connect, start, schedule)
            else:
                assert connect[1] < start[1] < schedule[1], (width, connect, start, schedule)

            # The folder tab without a folder starts under the title and fills the row.
            window.setProperty("currentScreen", 3)
            settle()
            empty = find("localFolderEmpty")
            assert empty.property("y") == 0 and empty.width() == empty.parentItem().width(), width

            for name in PAGES:
                page = find(name)
                assert QMetaObject.invokeMethod(page, "open"), name
                wait(lambda: page.property("visible"), name)
                settle()
                host = page.parentItem()
                assert abs(page.width() - host.width()) <= 1 and page.x() == 0, (name, width, page.width())
                assert page.height() <= host.height() + 1, (name, width)
                if name == "preferencesDialog":
                    # A third column leaves room for the advanced part, so nothing hides it there.
                    shown = find("preferencesScheduleButton").property("visible")
                    assert shown == (width == 1920), (width, shown)
                    assert find("advancedSettingsToggle").property("visible") != shown, width
                assert QMetaObject.invokeMethod(page, "close"), name
                settle(20)

        # On a very wide screen a page stops growing and stays in the middle.
        window.resize(2560, 1040)
        settle()
        page = find("statisticsDialog")
        assert QMetaObject.invokeMethod(page, "open")
        settle()
        host = page.parentItem()
        assert page.width() == page.property("preferredWidth") < host.width()
        assert abs(2 * page.x() + page.width() - host.width()) <= 2

        controller.requestClose()
        wait(lambda: controller.shutdownReady, "shutdown")
        window.close()
        wheel.close()
        delete(engine)
        engine = None
        delete(controller)
        controller = None
        errors = [message for message in messages if any(term in message for term in (
            "ReferenceError", "TypeError", "Binding loop", "polish", "recursive", "Cannot assign",
            "Cannot read", "is not a type", "Unable to assign", "is not defined"))]
        assert not errors, errors
        print(json.dumps({"ok": True}))
    finally:
        if controller is not None:
            controller.requestClose()
            wait(lambda: controller.shutdownReady, "cleanup")
        if engine is not None:
            delete(engine)
        qInstallMessageHandler(previous)
        resources.close()


@unittest.skipUnless(find_spec("PySide6") is not None, "Qt dependencies are not installed")
class WidePagesSceneTests(unittest.TestCase):
    def test_pages_use_the_width_of_the_window(self):
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"}
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scene"], cwd=ROOT, env=env,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    if "--scene" in sys.argv:
        scene()
    else:
        unittest.main()
