"""Check the real Windows caption without moving the user's cursor or typing keys."""
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import app_data_isolation  # noqa: E402,F401


def scene():
    import ctypes
    from ctypes import wintypes as wt

    from PySide6.QtCore import QObject, QPointF
    from PySide6.QtGui import QGuiApplication, QWindow
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QTest
    from shiboken6 import delete

    from luvbox.qt_gallery import GalleryModel
    from luvbox.qt_wheel import WheelInputFilter
    from luvbox.window_frame import WindowFrame

    QQuickStyle.setStyle("Basic")
    application = QGuiApplication([])
    assert application.platformName() == "windows"
    model = GalleryModel(lambda query, offset, limit: (0, []), lazy=True)
    wheel = WheelInputFilter()
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"galleryModel": model, "wheelInputFilter": wheel, "visible": False})
    engine.load(ROOT / "assets/qt/MainWindow.qml")
    window = engine.rootObjects()[0]
    window.setOpacity(0)
    window.setProperty("_q_showWithoutActivating", True)
    frame = WindowFrame(window)
    hwnd = int(window.winId())
    user = ctypes.WinDLL("user32")
    user.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    user.GetWindowLongW.restype = wt.DWORD
    user.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user.SendMessageW.restype = wt.LPARAM
    user.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
    user.IsZoomed.argtypes = [wt.HWND]

    def point(x, y):
        scale = window.devicePixelRatio()
        pos = wt.POINT(round(x * scale), round(y * scale))
        assert user.ClientToScreen(hwnd, ctypes.byref(pos))
        return ((pos.y & 65535) << 16) | (pos.x & 65535)

    def center(name):
        item = window.findChild(QObject, name)
        assert item.isVisible(), name
        pos = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        return point(pos.x(), pos.y())

    def hit(coords):
        return user.SendMessageW(hwnd, 0x84, 0, coords)  # WM_NCHITTEST

    def check_rect(expected):
        actual = window.geometry().getRect()
        assert all(abs(a - b) <= 2 for a, b in zip(actual, expected.getRect())), (actual, expected)

    def command(cmd, state):
        user.SendMessageW(hwnd, 0x112, cmd, 0)  # WM_SYSCOMMAND
        QTest.qWait(300)
        assert window.visibility() == state, window.visibility()

    try:
        assert window.property("systemCaption")
        # WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX and WS_SYSMENU.
        assert user.GetWindowLongW(hwnd, -16) & 0x000F0000 == 0x000F0000
        assert window.minimumWidth() <= 464
        window.setProperty("currentScreen", 1)
        for screen in application.screens():
            area = screen.availableGeometry()
            if area.width() < 540 or area.height() < 510:
                continue
            window.setGeometry(area.x() + 12, area.y() + 12,
                               min(810, area.width() - 24), min(615, area.height() - 24))
            window.show()
            QTest.qWait(350)
            restored = window.geometry()
            assert hit(point(120, 1)) == 12  # HTTOP
            assert hit(point(120, 140)) == 1  # HTCLIENT
            assert hit(center("windowMaximizeButton")) == 9  # HTMAXBUTTON for Snap Layouts
            for key in ("windowMinimizeButton", "windowCloseButton", "searchBox", "themeToggle"):
                assert hit(center(key)) == 1, key
            drag = point(window.width() - 232, 30)
            assert hit(drag) == 2  # HTCAPTION delegates moving and edge snapping to Windows.
            user.SendMessageW(hwnd, 0xA3, 2, drag)  # WM_NCLBUTTONDBLCLK
            QTest.qWait(300)
            assert user.IsZoomed(hwnd) and window.visibility() == QWindow.Visibility.Maximized
            check_rect(area)
            assert hit(point(window.width() - 1, 0)) == 1  # close button reaches the top corner
            assert hit(point(window.width() - 72, 0)) == 9
            command(0xF020, QWindow.Visibility.Minimized)
            command(0xF120, QWindow.Visibility.Maximized)
            check_rect(area)
            command(0xF120, QWindow.Visibility.Windowed)
            assert not user.IsZoomed(hwnd)
            check_rect(restored)
    finally:
        window.hide()
        frame.close()
        wheel.close()
        model.shutdown()
        delete(engine)


@unittest.skipUnless(sys.platform == "win32" and find_spec("PySide6"), "Windows Qt caption")
class NativeWindowTests(unittest.TestCase):
    def test_caption_commands_hit_areas_and_restore_on_connected_screens(self):
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scene"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=60,
                                env={**os.environ, "QT_QPA_PLATFORM": "windows",
                                     "QT_QUICK_BACKEND": "software", "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    if "--scene" in sys.argv:
        scene()
    else:
        unittest.main()
