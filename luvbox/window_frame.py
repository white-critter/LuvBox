"""A custom title bar with Windows move, snap, resize and restore behavior.

Keep the native resizable frame; only reclaim its caption for the app's controls.
The optional Windows 11 corner and border colors are independent of that behavior.
"""

import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Qt, Slot
from PySide6.QtGui import QGuiApplication, QWindow

# dwmapi.h
_CORNER_PREFERENCE = 33
_BORDER_COLOR = 34
_ROUND = 2
_DO_NOT_ROUND = 1
_COLOR_DEFAULT = 0xFFFFFFFF
_COLOR_NONE = 0xFFFFFFFE

# winuser.h
_WM_NCCALCSIZE = 0x83
_WM_NCHITTEST = 0x84
_WM_NCMOUSEMOVE = 0xA0
_WM_NCLBUTTONDOWN = 0xA1
_WM_NCLBUTTONDBLCLK = 0xA3
_WM_NCMOUSELEAVE = 0x2A2
_WM_MOUSEMOVE = 0x200
_WM_LBUTTONDOWN = 0x201
_MK_LBUTTON = 1
_WM_SIZE = 0x05
_WM_WINDOWPOSCHANGED = 0x47
_WM_EXITSIZEMOVE = 0x232
_HTCLIENT, _HTCAPTION, _HTMAXBUTTON = 1, 2, 9
_HTTOP, _HTTOPLEFT, _HTTOPRIGHT = 12, 13, 14


class _WindowsCaption(QAbstractNativeEventFilter):
    """Only the main window has a custom caption. Leave all other native windows alone."""

    def __init__(self, window):
        super().__init__()
        import ctypes
        from ctypes import wintypes as wt

        self._ctypes = ctypes
        self._wt = wt
        self._window = window
        self._title_height = window.findChild(QObject, "titleBar").height()
        self._hover = False
        self._user = user = ctypes.WinDLL("user32", use_last_error=True)
        user.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user.DefWindowProcW.restype = wt.LPARAM
        user.SendMessageW.argtypes = user.DefWindowProcW.argtypes
        user.SendMessageW.restype = wt.LPARAM
        user.ScreenToClient.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
        user.ScreenToClient.restype = wt.BOOL
        user.IsZoomed.argtypes = [wt.HWND]
        user.IsZoomed.restype = wt.BOOL
        user.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wt.UINT]
        self._is_arranged = getattr(user, "IsWindowArranged", None)
        if self._is_arranged:
            self._is_arranged.argtypes = [wt.HWND]
            self._is_arranged.restype = wt.BOOL
        self._arranged = False
        self._hwnd = int(window.winId())

    def install(self):
        window = self._window
        original = window.flags()
        app = QGuiApplication.instance()
        app.installNativeEventFilter(self)
        try:
            # Changing the Qt flags also changes how Qt maximizes and restores the window.
            # A frameless Qt window can otherwise fill a screen without ever being zoomed.
            f = Qt.WindowType
            window.setFlags(f.Window | f.WindowTitleHint | f.WindowSystemMenuHint |
                            f.WindowMinMaxButtonsHint | f.WindowCloseButtonHint)
            self._hwnd = int(window.winId())
            # Recalculate the caption without moving, resizing, activating or reordering.
            if not self._user.SetWindowPos(self._hwnd, None, 0, 0, 0, 0, 0x37):
                raise self._ctypes.WinError(self._ctypes.get_last_error())
            window.setProperty("systemCaption", True)
        except (OSError, AttributeError, RuntimeError):
            app.removeNativeEventFilter(self)
            window.setFlags(original)
            raise

    def _client_point(self, position):
        # Signed screen coordinates are required for monitors above or left of the primary.
        point = self._wt.POINT(self._ctypes.c_short(position).value,
                               self._ctypes.c_short(position >> 16).value)
        if self._user.ScreenToClient(self._hwnd, self._ctypes.byref(point)):
            return point
        return None

    def _hit(self, position):
        point = self._client_point(position)
        if point is None:
            return None
        scale = self._window.devicePixelRatio()
        x, y = point.x / scale, point.y / scale
        width = self._window.width()
        if x < 0 or y < 0 or x >= width or y >= self._window.height():
            return None  # standard invisible side and bottom resize borders
        if y < 5 and not self._user.IsZoomed(self._hwnd):
            return _HTTOPLEFT if x < 10 else _HTTOPRIGHT if x >= width - 10 else _HTTOP
        if y >= self._title_height:
            return _HTCLIENT
        part = self._window.captionPart(x, y)
        return _HTMAXBUTTON if part == 2 else _HTCAPTION if part == 1 else _HTCLIENT

    def nativeEventFilter(self, event_type, message):
        msg = self._wt.MSG.from_address(int(message))
        if msg.hWnd != self._hwnd:
            return False, 0
        event = msg.message
        if event == _WM_NCCALCSIZE and msg.wParam:
            # Let Windows compute the actual per-monitor border sizes. Keep the top
            # resize border outside the work area when maximized, just like the sides.
            client = self._wt.RECT.from_address(msg.lParam)
            left, top = client.left, client.top
            self._user.DefWindowProcW(msg.hWnd, event, msg.wParam, msg.lParam)
            border = max(0, client.left - left) if self._user.IsZoomed(msg.hWnd) else 0
            client.top = top + border
            return True, 0
        if event == _WM_NCHITTEST:
            try:
                hit = self._hit(msg.lParam)
            except (AttributeError, RuntimeError, TypeError):
                return False, 0  # the scene is no longer available
            if hit is not None:
                return True, hit
        elif event in (_WM_NCLBUTTONDOWN, _WM_NCLBUTTONDBLCLK) and msg.wParam == _HTMAXBUTTON:
            # Windows owns snap-layout hover. Route the press to the visible Qt button,
            # which captures the mouse and also handles cancellation by dragging away.
            point = self._client_point(msg.lParam)
            if point is not None:
                coords = ((point.y & 0xFFFF) << 16) | (point.x & 0xFFFF)
                self._user.SendMessageW(self._hwnd, _WM_LBUTTONDOWN, _MK_LBUTTON, coords)
                return True, 0
        elif event in (_WM_WINDOWPOSCHANGED, _WM_EXITSIZEMOVE) and self._is_arranged:
            # Snapped windows still have Windowed visibility. A temporary details
            # panel must not stretch a window out of its assigned part of the screen.
            arranged = bool(self._is_arranged(msg.hWnd))
            if arranged != self._arranged:
                self._arranged = arranged
                self._window.setProperty("systemArranged", arranged)
        elif event in (_WM_NCMOUSEMOVE, _WM_NCMOUSELEAVE, _WM_MOUSEMOVE, _WM_SIZE):
            hover = event == _WM_NCMOUSEMOVE and msg.wParam == _HTMAXBUTTON
            if self._hover != hover:
                self._hover = hover
                self._window.setProperty("systemMaxHover", hover)
        return False, 0


def _accent_border():
    """The accent colour as a COLORREF when Windows puts it on window borders, else None."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            if winreg.QueryValueEx(key, "ColorPrevalence")[0] != 1:
                return None
            accent = winreg.QueryValueEx(key, "AccentColor")[0]
    except (OSError, ValueError, TypeError):
        return None
    # Stored as 0xAABBGGRR; a COLORREF is 0x00BBGGRR.
    return accent & 0xFFFFFF if isinstance(accent, int) else None


class WindowFrame(QObject):
    def __init__(self, window, parent=None):
        super().__init__(parent or window)
        self._window = window
        self._set = None
        self._caption = None
        self.native = False
        if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
            try:
                caption = _WindowsCaption(window)
                caption.install()
                self._caption = caption
            except (OSError, AttributeError, RuntimeError):
                pass  # keep the QML move, resize and caption controls
            try:
                import ctypes
                from ctypes import wintypes

                dwm = ctypes.WinDLL("dwmapi")
                dwm.DwmSetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
                dwm.DwmSetWindowAttribute.restype = ctypes.c_long

                def set_attribute(attribute, value):
                    data = ctypes.c_uint32(value)
                    return dwm.DwmSetWindowAttribute(int(window.winId()), attribute, ctypes.byref(data), 4) == 0

                # Windows 10 does not know the corner attribute: the window keeps its own hairline there.
                if set_attribute(_CORNER_PREFERENCE, _ROUND):
                    self._set = set_attribute
                    self.native = True
            except (OSError, AttributeError):
                self._set = None
        window.setProperty("nativeFrame", self.native)
        if self.native:
            window.visibilityChanged.connect(self.refresh)
            window.activeChanged.connect(self.refresh)
            self.refresh()

    def close(self):
        if self._caption is not None:
            QGuiApplication.instance().removeNativeEventFilter(self._caption)
            self._caption = None

    @Slot()
    def refresh(self):
        if self._set is None:
            return
        try:
            full = self._window.visibility() in (QWindow.Visibility.Maximized, QWindow.Visibility.FullScreen)
            active = self._window.isActive()
            self._set(_CORNER_PREFERENCE, _DO_NOT_ROUND if full else _ROUND)
            if full:
                border = _COLOR_NONE
            else:
                accent = _accent_border() if active else None
                border = _COLOR_DEFAULT if accent is None else accent
            self._set(_BORDER_COLOR, border)
        except RuntimeError:
            self._set = None  # the window is being torn down
