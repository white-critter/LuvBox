"""Product Qt shell over the existing downloader, accounts and local library."""

from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import os
import re
from pathlib import Path
from queue import Queue
import threading
import uuid

from PySide6.QtCore import QObject, Property, QPoint, QRectF, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontDatabase, QGuiApplication, QIcon, QPalette

from . import __version__, settings
from .app_settings import SettingsRepository, default_settings
from .core import JobOptions, _normal_account
from .protection import ProtectionError
from .qt_accounts import AccountController
from .qt_browser_setup import BrowserSetupController
from .qt_download import DownloadController
from .qt_library import LibraryController
from .qt_local_folder import LocalFolderController, LocalManagementController
from .qt_schedule import ScheduleController
from .qt_management import ManagementController
from .qt_records import PREVIEW_PROVIDER, RecordsController
from .qt_updater import UpdateController
from .qt_wheel import WheelInputFilter
from .user_errors import UserValueError, safe_ui_error


_ROOT = Path(__file__).resolve().parents[1]
_CHOICES = {
    "folder_mode": {"flat", "author", "date"},
    "scan_mode": {"quick", "full"},
    "gif_format": {"gif", "mp4"},
    "gif_size": {"original", "720", "480"},
}
_BOOLEANS = {"include_videos", "include_gifs", "separate_accounts", "confirm_each", "detailed_progress",
             "auto_classify", "update_check"}
_PUBLIC_PREFERENCES = {*_CHOICES, *_BOOLEANS, "max_video_mb", "gallery_density"}
# Screen-only choices: they change nothing a save reads, so a running save does not lock them.
_VIEW_PREFERENCES = {"confirm_each", "detailed_progress", "gallery_density", "auto_classify", "update_check"}
_NON_SAVE_PREFERENCES = _VIEW_PREFERENCES | {
    "local_folder_last", "local_folder_recent", "local_folder_subfolders", "local_folder_share_learning"
}
_SETTINGS_ERROR = "설정을 저장하지 못했습니다. 설정 파일과 저장 권한을 확인해 주세요."
# The settings file could not be read, so the window opened with the first settings (the file is
# kept under another name at the first change, see app_settings).
_SETTINGS_RESET = ("설정 파일이 손상되어 처음 설정으로 열었습니다. "
                   "저장 위치의 ‘폴더 선택’으로 저장 폴더를 다시 고르고, 설정을 확인해 주세요.")
_REPAIR_ERROR = ("기록을 복구하지 못했습니다. 손상된 원본은 그대로 두었습니다. "
                 "저장 폴더 권한을 확인하고 다시 시도해 주세요.")
# How often the running program looks whether a scheduled save has ended (one stat).
_SCHEDULED_POLL_MS = 60 * 1000


def _file_stamp(path):
    """Size and change time of a file, or None while it is missing or unreadable."""
    if path is None:
        return None
    try:
        details = path.stat()
    except OSError:
        return None
    return details.st_mtime_ns, details.st_size


class ApplicationController(QObject):
    changed = Signal()
    preferencesChanged = Signal()
    loginRequested = Signal()
    storageConfirmationRequested = Signal()
    reviewReady = Signal()
    reviewCleared = Signal()
    retryStarted = Signal()
    shutdownFinished = Signal()
    shutdownStarted = Signal()
    _completed = Signal(str, bool, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._settings = SettingsRepository()
        self._preferences = self._settings.load()
        last_damaged = getattr(self._settings, "last_damaged", None)
        settings_broken = last_damaged if type(last_damaged) is bool else settings.settings_damaged()
        defaults = default_settings()
        for name, choices in _CHOICES.items():
            value = self._preferences.get(name)
            if not isinstance(value, str) or value not in choices:
                self._preferences[name] = defaults[name]
        for name in _BOOLEANS:
            if type(self._preferences.get(name)) is not bool:
                self._preferences[name] = defaults[name]
        limit = self._preferences.get("max_video_mb")
        if type(limit) is not int or not 0 <= limit <= 1_000_000:
            self._preferences["max_video_mb"] = defaults["max_video_mb"]
        if self._preferences.get("gallery_density") not in (0, 1, 2) or type(self._preferences["gallery_density"]) is not int:
            self._preferences["gallery_density"] = defaults["gallery_density"]
        # The 폴더 정리 tab's own settings; a damaged value is the first setting again.
        if not isinstance(self._preferences.get("local_folder_last"), str):
            self._preferences["local_folder_last"] = defaults["local_folder_last"]
        recent = self._preferences.get("local_folder_recent")
        self._preferences["local_folder_recent"] = (
            [item for item in recent if isinstance(item, str) and item][:10] if isinstance(recent, list) else [])
        for name in ("local_folder_subfolders", "local_folder_share_learning"):
            if type(self._preferences.get(name)) is not bool:
                self._preferences[name] = defaults[name]
        self._account = str(self._preferences.get("account") or "")
        self._output = str(self._preferences.get("output_dir") or defaults["output_dir"])
        locations = self._preferences.get("record_locations", {})
        locations = dict(locations) if isinstance(locations, dict) else {}
        try:
            if self._output:
                locations.setdefault(_normal_account(self._account), self._output)
        except ValueError:
            pass
        self._preferences["record_locations"] = locations
        self._committed_preferences = dict(self._preferences)
        self._message = ""
        self._error = _SETTINGS_RESET if settings_broken else ""
        self._preparing = False
        self._repairing = False
        self._repair_target = None
        self._overlap_generation = 0
        self._local_refresh_pending = False
        self._search_review = None
        self._search_serial = 0
        self._search_error = ""
        self._settings_revision = 0
        self._settings_failure_revision = 0
        self._pending_settings = {}
        self._settings_versions = {}
        self._pending_download = None
        self._save_after_settings = False
        self._closing = False
        self._shutdown_ready = False
        self._pending_start = None
        self._confirmation = ""
        self._review = {}
        self._gallery_dirty = False
        self._gallery_visible = False
        self._shutdown_parts = set()
        self._io_shutdown_queued = False
        self._activity_info = None
        self._activity_terminal = {}
        self._browser_setup = BrowserSetupController(self, settings=self._settings)
        self._accounts = AccountController(self, settings=self._settings, browser_setup=self._browser_setup,
                                           persist_preferences=False)
        self._download = DownloadController(self)
        self._download.setDetailsEnabled(self._preferences["detailed_progress"])
        self._library = LibraryController(self)
        # Newly saved photos get their AI category without being asked, unless switched off.
        self._library.setAutoClassify(self._preferences.get("auto_classify") is not False)
        self._management = ManagementController(self._library, self)
        # The 폴더 정리 tab: a folder of this PC, with the gallery's tools and the same AI tags.
        self._local_folder = LocalFolderController(self)
        self._local_folder.setAutoClassify(self._preferences.get("auto_classify") is not False)
        self._local_folder.restore_preferences(self._preferences["local_folder_last"],
                                               self._preferences["local_folder_recent"],
                                               self._preferences["local_folder_subfolders"],
                                               self._preferences["local_folder_share_learning"])
        self._local_management = LocalManagementController(self._local_folder, self)
        self._records = RecordsController(self)
        self._records.setVideoLimit(self._preferences["max_video_mb"])
        self._schedule = ScheduleController(self)
        self._updates = UpdateController(self, settings=self._settings, preferences=self._preferences)
        self._accounts.changed.connect(self._state_changed)
        self._accounts.accountChanged.connect(self._account_changed)
        self._download.changed.connect(self._state_changed)
        self._schedule.changed.connect(self._state_changed)
        self._management.changed.connect(self._state_changed)
        self._management.libraryChanged.connect(self._managed_library_changed)
        self._local_management.changed.connect(self._state_changed)
        self._local_management.libraryChanged.connect(self._local_library_changed)
        self._local_folder.overlapChanged.connect(self._state_changed)
        self._local_folder.stateChanged.connect(self._flush_local_refresh)
        # An AI tag added, switched or taught in one tab is the other tab's too (one shared profile).
        self._library.aiProfileChanged.connect(self._local_folder.reloadAiProfile)
        self._local_folder.aiProfileChanged.connect(self._library.reloadAiProfile)
        for signal in (self._local_folder.folderChanged, self._local_folder.recentFoldersChanged,
                       self._local_folder.shareLearningChanged):
            signal.connect(self._remember_local_folder)
        self._local_folder.folderForgotten.connect(self._forget_local_folder)
        self._records.retryRequested.connect(self.retryUnsaved)
        self._records.catalogChanged.connect(self._records_changed_gallery)
        self._download.eventReceived.connect(self._download_event)
        self._download.authenticationChanged.connect(self._accounts.updateAuthentication)
        self._download.reviewRequested.connect(self._prepare_review)
        self._download.reviewDismissed.connect(self._dismiss_review)
        self._accounts.shutdownFinished.connect(lambda: self._part_closed("accounts"))
        self._download.shutdownFinished.connect(lambda: self._part_closed("download"))
        self._library.shutdownFinished.connect(lambda: self._part_closed("library"))
        self._browser_setup.shutdownFinished.connect(lambda: self._part_closed("browser_setup"))
        self._schedule.shutdownFinished.connect(lambda: self._part_closed("schedule"))
        self._management.shutdownFinished.connect(lambda: self._part_closed("management"))
        self._records.shutdownFinished.connect(lambda: self._part_closed("records"))
        self._local_folder.shutdownFinished.connect(lambda: self._part_closed("local_folder"))
        self._local_management.shutdownFinished.connect(lambda: self._part_closed("local_management"))
        self._updates.shutdownFinished.connect(lambda: self._part_closed("updates"))
        self._completed.connect(self._accept, Qt.ConnectionType.QueuedConnection)
        self._commands = Queue()
        self._io_thread = threading.Thread(target=self._work, name="qt-app-storage", daemon=True)
        self._io_thread.start()
        self._close_timer = QTimer(self)
        self._close_timer.setInterval(50)
        self._close_timer.timeout.connect(self._finish_close)
        # Since 1.11.0 the program usually stays in the tray, so a scheduled save (a process of its
        # own) often ends while it runs. What it saved is noticed as an own save would be.
        try:
            from .scheduled import last_run_path

            self._scheduled_file = last_run_path()
        except (OSError, settings.AppDataError):
            self._scheduled_file = None
        self._scheduled_stamp = _file_stamp(self._scheduled_file)
        self._scheduled_timer = QTimer(self)
        self._scheduled_timer.setInterval(_SCHEDULED_POLL_MS)
        self._scheduled_timer.timeout.connect(self.checkScheduledRun)
        self._scheduled_timer.start()
        identity = self._accounts.identity
        if identity:
            self._use_account(identity["handle"])
        self._load_library()

    @Property(str, constant=True)
    def version(self):
        return __version__

    @Property(QObject, constant=True)
    def accounts(self):
        return self._accounts

    @Property(QObject, constant=True)
    def download(self):
        return self._download

    @Property(QObject, constant=True)
    def library(self):
        return self._library

    @Property(QObject, constant=True)
    def browserSetup(self):
        return self._browser_setup

    @Property(QObject, constant=True)
    def schedule(self):
        return self._schedule

    @Property(QObject, constant=True)
    def management(self):
        return self._management

    @Property(QObject, constant=True)
    def localFolder(self):
        return self._local_folder

    @Property(QObject, constant=True)
    def localManagement(self):
        return self._local_management

    @Property(QObject, constant=True)
    def records(self):
        return self._records

    @Property(QObject, constant=True)
    def updates(self):
        return self._updates

    @Slot(result=bool)
    def prepareRestart(self):
        """The person chose to restart into the fetched version; the window then closes as usual.

        Closing ends every part first. Only then, as the last thing this
        process does, is the launcher started again (see `launch`).
        """
        if (self._closing or self.operationBusy or self._local_management.mutating
                or self._updates.state != "ready"):
            return False
        self._updates.confirm_restart()
        return True

    @Property("QVariantMap", notify=preferencesChanged)
    def preferences(self):
        return {name: self._preferences[name] for name in _PUBLIC_PREFERENCES}

    @Slot(result=bool)
    def viewResultPhotos(self):
        report = self._records.saveResult
        if self._closing or self._records.resultBusy or not report.get("photos"):
            return False
        return self._library.show_result(report["id"], report["date"])

    def _search_scope(self):
        return (self._account.strip().lstrip("@").lower() + "|" +
                str(int(self._preferences["separate_accounts"])) + "|" + os.path.normcase(os.path.normpath(self._output)))

    def _saved_searches(self):
        groups = self._preferences.get("saved_searches")
        searches = groups.get(self._search_scope()) if isinstance(groups, dict) else None
        return searches if isinstance(searches, dict) else {}

    @Property(str, notify=changed)
    def searchError(self):
        return self._search_error

    @Property("QStringList", notify=changed)
    def savedSearchNames(self):
        return [key for key in self._saved_searches()
                if isinstance(key, str) and 0 < len(key) <= 40 and key.isprintable() and key == key.strip()]

    @Slot(str, result=str)
    def searchSummary(self, name):
        if not name and self._library.showingResult:
            return "이번에 저장한 사진을 보는 중입니다. 필터를 지우면 검색을 저장할 수 있습니다."
        saved = self._saved_searches().get(name) if name else self._library.search_settings()
        return self._library.describe_search(saved)

    @Slot(str, result="QVariantMap")
    def reviewSearch(self, name):
        if name not in self.savedSearchNames or self._closing:
            return {}
        self._search_serial += 1
        saved = self._saved_searches()[name]
        current = self._library.search_settings()
        self._search_review = (self._search_scope(), name, saved, current, self._library.showingResult)
        return dict(token=self._search_serial, name=name, saved=self.searchSummary(name),
                    current=self.searchSummary(""), canReplace=self._library.can_replace_search(saved, current))

    @Slot(int, str, str, result=str)
    def changeSearch(self, token, action, value):
        """A confirmation applies only to the pair of conditions just previewed."""
        stale = "검색 또는 보관함이 바뀌었습니다. 목록에서 다시 선택해 주세요."
        if self._closing or not self._search_review or token != self._search_serial:
            return stale
        scope, name, saved, current, scoped = self._search_review
        searches = dict(self._saved_searches())
        if scope != self._search_scope() or name not in searches or searches[name] != saved:
            return stale
        if action == "rename":
            value = value.strip()
            if not value or len(value) > 40 or not value.isprintable():
                return "검색 이름을 40자 이내로 입력해 주세요."
            if value in searches:
                return "같은 이름의 검색이 있습니다. 다른 이름을 입력해 주세요."
            searches = {value if key == name else key: entry for key, entry in searches.items()}
        elif action == "replace":
            if (scoped or current != self._library.search_settings()
                    or not self._library.can_replace_search(saved, current)):
                return stale
            searches[name] = current
        elif action == "delete":
            del searches[name]
        else:
            return stale
        return self._commit_searches(searches)

    @Slot(str, bool, result=str)
    def editSearch(self, name, remove):
        name = name.strip()
        if not self._account or not self._output or self._closing:
            return "먼저 계정과 저장 위치를 선택해 주세요."
        if not name or len(name) > 40 or not name.isprintable():
            return "검색 이름을 40자 이내로 입력해 주세요."
        searches = dict(self._saved_searches())
        if remove:
            searches.pop(name, None)
        elif self._library.showingResult:
            return "이번에 저장한 사진을 보는 중입니다. 필터를 지운 뒤 검색을 저장해 주세요."
        else:
            if name in searches:
                return "같은 이름의 검색이 있습니다. 다른 이름을 입력해 주세요."
            if len(searches) >= 50:
                return "저장한 검색이 50개입니다. 쓰지 않는 검색을 먼저 지워 주세요."
            searches[name] = self._library.search_settings()
        return self._commit_searches(searches)

    def _commit_searches(self, searches):
        self._search_review = None
        groups = self._preferences.get("saved_searches")
        groups = dict(groups) if isinstance(groups, dict) else {}
        if searches:
            groups[self._search_scope()] = searches
        else:
            groups.pop(self._search_scope(), None)
        self._persist({"saved_searches": groups})
        self._state_changed()
        return ""

    @Slot(str, result=bool)
    def openSearch(self, name):
        return self._library.restore_search(self._saved_searches().get(name))

    def window_geometry(self):
        """The size and place the window had when it was last closed, or {}."""
        saved = self._preferences.get("window")
        if not isinstance(saved, dict):
            return {}
        result = {}
        for name, low, high in (("width", 200, 20000), ("height", 200, 20000),
                                ("x", -20000, 20000), ("y", -20000, 20000)):
            value = saved.get(name)
            if type(value) is int and low <= value <= high:
                result[name] = value
        if type(saved.get("maximized")) is bool:
            result["maximized"] = saved["maximized"]
        return result

    @Slot(int, int, int, int, bool)
    def rememberWindow(self, x, y, width, height, maximized):
        """Keep the window's normal size and place, and whether it was maximized, for the next start.

        The numbers are the normal window's, also for a window that closes maximized or minimized
        (MainWindow.qml keeps them). A maximized window that has none to give sends a zero size and
        keeps the size and place read at start: one that opened maximized without a usable
        remembered place and was never a normal window since, or that was maximized within a
        moment of opening.
        """
        if any(type(value) is not int for value in (x, y, width, height)) or type(maximized) is not bool:
            return
        geometry = self.window_geometry()
        if 200 <= width <= 20000 and 200 <= height <= 20000 and -20000 <= x <= 20000 and -20000 <= y <= 20000:
            geometry.update(x=x, y=y, width=width, height=height)
        elif not maximized:
            return
        geometry["maximized"] = maximized
        if geometry == self._preferences.get("window"):
            return
        self._preferences["window"] = geometry
        # Written on the storage thread like other preferences, but not as a pending change: it
        # shows no "saving", locks nothing and reports no failure. Closing still lets it land
        # before that thread ends.
        self._commands.put(("settings", (0, {"window": dict(geometry)})))

    @Slot(int, int, int, int, int, int, result="QVariantList")
    def normalPlaceOnScreen(self, x, y, width, height, screen_x, screen_y):
        """The normal place of a window closing maximized on the screen at (screen_x, screen_y).

        QML knows a screen's whole area but not the part the taskbar leaves, so the window asks
        here; see `_onto_screen`. Without such a screen the place comes back as it was.
        """
        screen = _screen_at(screen_x, screen_y)
        if screen is None:
            return [x, y, width, height]
        return [int(value) for value in _onto_screen((x, y, width, height), screen.geometry(),
                                                     screen.availableGeometry())]

    @Slot(int, int, result="QVariantList")
    def screenArea(self, x, y):
        """The part of the screen at (x, y) that the taskbar leaves, as [x, y, width, height].

        MainWindow.qml grows the window for a saved-file card no taller than this part and not past
        its bottom; QML knows a screen's whole area but not this part. Without such a screen the
        answer is [].
        """
        screen = _screen_at(x, y)
        if screen is None:
            return []
        area = screen.availableGeometry()
        return [area.x(), area.y(), area.width(), area.height()]

    @Property(str, notify=changed)
    def account(self):
        return self._account

    @Property(str, notify=changed)
    def outputFolder(self):
        return self._output

    @Property(str, notify=changed)
    def outputFolderDisplay(self):
        """Keep the Windows account name out of the save screen and tooltip."""
        if not self._output:
            return ""
        try:
            relative = Path(os.path.normpath(self._output)).relative_to(Path.home())
        except (RuntimeError, ValueError, OSError):
            return self._output
        return "내 폴더" + (" › " + " › ".join(relative.parts) if relative.parts else "")

    @Property(QUrl, notify=changed)
    def outputUrl(self):
        return QUrl.fromLocalFile(self._output)

    @Property(bool, notify=changed)
    def operationBusy(self):
        return bool(self._closing or self._preparing or self._repairing
                    or self._pending_start is not None or self._pending_download is not None or self._save_after_settings
                    or self._accounts.busy or self._download.running
                    or self._schedule.mutating or self._management.mutating
                    or (self._local_folder.may_overlap_x_library and self._local_management.mutating))

    @Property(bool, notify=changed)
    def busy(self):
        return self.operationBusy or bool(self._pending_settings)

    @Property(bool, notify=changed)
    def closing(self):
        return self._closing

    @Property(bool, notify=changed)
    def shutdownReady(self):
        return self._shutdown_ready

    @Property(bool, notify=changed)
    def canStart(self):
        identity = self._accounts.identity
        matches = not identity or self._account.lower() == identity["handle"].lower()
        return not self.busy and self._accounts.connected and matches and bool(self._account and self._output)

    @Property(str, notify=changed)
    def status(self):
        if self._closing:
            return "작업을 정리하고 닫습니다"
        if self._preparing or self._save_after_settings or self._pending_download is not None:
            return "저장 폴더를 준비합니다"
        if self._repairing:
            return "저장 기록을 복구하는 중입니다"
        if self._accounts.busy:
            return self._accounts.status
        if self._schedule.mutating:
            return self._schedule.status
        if self._management.mutating:
            return self._management.status
        if self._local_folder.may_overlap_x_library and self._local_management.mutating:
            return self._local_management.status or "겹치는 폴더 정리 작업이 끝날 때까지 기다립니다"
        return self._message or self._download.status

    @Property(str, notify=changed)
    def error(self):
        return self._error or self._download.error or self._accounts.error

    @Property(str, notify=changed)
    def confirmation(self):
        return self._confirmation

    @Property("QVariantMap", notify=changed)
    def reviewItem(self):
        return dict(self._review)

    @Property(bool, notify=changed)
    def galleryChanged(self):
        return self._gallery_dirty

    def _state_changed(self):
        local_delete_overlap = self._local_folder.may_overlap_x_library and self._local_management.mutating
        save_pending = any(
            not (set(changes) <= _NON_SAVE_PREFERENCES)
            for changes, _rollback in self._pending_settings.values()
        )
        locked = (self._closing or self._preparing or self._repairing
                  or self._pending_start is not None or save_pending or self._download.running
                  or local_delete_overlap)
        account_locked = locked or self._schedule.mutating or self._management.mutating
        if self._accounts.locked != account_locked:
            self._accounts.setLocked(account_locked)
        schedule_locked = locked or self._accounts.busy or self._management.mutating
        if self._schedule.locked != schedule_locked:
            self._schedule.setLocked(schedule_locked)
        management_locked = locked or self._accounts.busy or self._schedule.mutating
        if self._management.locked != management_locked and not self._closing:
            self._management.setLocked(management_locked)
        # A folder inside the X save folder waits for save/prep/repair/gallery deletion before moving files.
        local_locked = self._local_folder.may_overlap_x_library and (
            self._download.running or self._preparing or self._repairing or self._management.mutating
            or self._pending_download is not None or self._pending_start is not None or self._save_after_settings
        )
        if self._local_management.locked != local_locked and not self._closing:
            self._local_management.setLocked(local_locked)
        self.changed.emit()

    def _persist(self, changes, *, rollback=None):
        self._settings_revision += 1
        revision = self._settings_revision
        self._pending_settings[revision] = (dict(changes), rollback or {})
        self._settings_versions.update({name: revision for name in changes})
        self._preferences.update(changes)
        self._commands.put(("settings", (revision, dict(changes))))
        return revision

    def _settings_finished(self, revision, success):
        pending = self._pending_settings.pop(revision, None)
        if pending is None:
            return
        changes, fields = pending
        if "saved_searches" in changes and self._settings_versions.get("saved_searches") == revision:
            self._search_error = "" if success else "검색을 저장하지 못해 이전 조건을 유지했습니다. 다시 시도해 주세요."
        if success:
            self._committed_preferences.update(changes)
            if self._error == _SETTINGS_ERROR and revision > self._settings_failure_revision:
                self._error = ""
        else:
            rejected = {name for name in changes if self._settings_versions.get(name) == revision}
            if rejected:
                self._save_after_settings = False
                self._error = _SETTINGS_ERROR
                # Writes queued before this failure cannot clear its feedback.
                self._settings_failure_revision = self._settings_revision
            for name in rejected:
                value = self._committed_preferences.get(name)
                if name == "account" and self._accounts.identity:
                    # A stored login changed successfully. Preferences cannot
                    # roll its screen label back to a different active session.
                    value = self._accounts.identity["handle"]
                if name in self._committed_preferences:
                    self._preferences[name] = value
                else:
                    self._preferences.pop(name, None)
                if name == "confirm_each":
                    self._download.setReviewEnabled(bool(value))
                if name == "detailed_progress":
                    self._download.setDetailsEnabled(bool(value))
                if name == "auto_classify":
                    self._library.setAutoClassify(value is not False)
                    self._local_folder.setAutoClassify(value is not False)
                if name == "update_check":
                    self._updates.set_auto_check(value)
                if name == "max_video_mb":
                    self._records.setVideoLimit(value)
            for field, (name, value) in fields.items():
                if name in rejected:
                    if field == "_account" and self._accounts.identity:
                        value = self._accounts.identity["handle"]
                    setattr(self, field, value)
            if "account" in rejected and self._accounts.identity:
                self._message = "연결한 계정은 유지했습니다. 저장 위치를 확인하고 다시 시도해 주세요."
            if rejected & {"account", "output_dir", "separate_accounts"}:
                self._load_library()
            if rejected & _PUBLIC_PREFERENCES:
                self.preferencesChanged.emit()
        pending_download = self._pending_download
        if pending_download is not None and pending_download[0] == revision:
            self._pending_download = None
            if success and not self._closing:
                options = pending_download[1]
                if self._local_folder.may_overlap_x_library and self._local_management.mutating:
                    message = "겹치는 폴더 정리 작업이 끝난 뒤 다시 시작해 주세요."
                    self._error = message
                    self._record_manual_outcome({"status": "error", "message": message})
                    self._state_changed()
                elif self._download.start(options):
                    if options.targets:
                        self._records.retry_start_result(True)
                    # A damaged catalog is reported for this save's records,
                    # even if the folder or account changes afterwards.
                    self._repair_target = (options.account, options.output_dir, options.separate_accounts)
                else:
                    message = "저장 작업을 시작하지 못했습니다."
                    self._error = message
                    self._record_manual_outcome({"status": "error", "message": message})
                    self._state_changed()
            elif not success:
                self._record_manual_outcome({"status": "error", "message": _SETTINGS_ERROR})
        if success and not self._pending_settings and self._save_after_settings:
            self._save_after_settings = False
            self.startSave()

    @Slot(str)
    def setAccount(self, value):
        if self.busy or self._accounts.identity:
            return
        account = value.strip().lstrip("@")[:15]
        if account == self._account:
            return
        previous_account, previous_output = self._account, self._output
        self._account = account
        self._output = self._last_folder(account)
        self._persist({"account": self._account, "output_dir": self._output},
                      rollback={"_account": ("account", previous_account),
                                "_output": ("output_dir", previous_output)})
        self._load_library()
        self._state_changed()

    @Slot(str)
    def setOutputFolder(self, value):
        if self.busy:
            return
        url = QUrl(value)
        if url.isLocalFile():
            value = url.toLocalFile()
        if not value.strip() or "\x00" in value:
            return
        cleaned = value.strip()
        if cleaned == self._output:
            return
        previous = self._output
        self._output = cleaned
        self._persist({"output_dir": self._output}, rollback={"_output": ("output_dir", previous)})
        self._load_library()
        self._state_changed()

    @Slot(str, "QVariant")
    def setPreference(self, name, value):
        if self._closing or (self.operationBusy and name not in _VIEW_PREFERENCES):
            return
        if name in _CHOICES:
            if not isinstance(value, str) or value not in _CHOICES[name]:
                return
        elif name in _BOOLEANS:
            if type(value) is not bool:
                return
        elif name == "max_video_mb":
            if type(value) not in (int, float) or not 0 <= value <= 1_000_000 or value != int(value):
                return
            value = int(value)
        elif name == "gallery_density":
            if type(value) not in (int, float) or value not in (0, 1, 2):
                return
            value = int(value)
        else:
            return
        if value == self._preferences.get(name):
            return
        self._persist({name: value})
        if name == "confirm_each":
            self._download.setReviewEnabled(value)
        if name == "detailed_progress":
            self._download.setDetailsEnabled(value)
        if name == "auto_classify":
            self._library.setAutoClassify(value)
            self._local_folder.setAutoClassify(value)
        if name == "update_check":
            self._updates.set_auto_check(value)
        if name == "separate_accounts":
            self._load_library()
        if name == "max_video_mb":
            self._records.setVideoLimit(value)
        self.preferencesChanged.emit()
        self._state_changed()

    def _last_folder(self, account):
        """The folder this account saved to last; the one shown now when it saved to none yet."""
        locations = self._preferences.get("record_locations", {})
        try:
            folder = locations.get(_normal_account(account)) if isinstance(locations, dict) else None
        except ValueError:
            folder = None
        return folder if isinstance(folder, str) else self._output

    def _use_account(self, handle):
        """Show this account with its own folder.

        For the account already shown the folder stays as it is: it can be one
        chosen since the last save, and only the next save moves the records.
        The settings on disk must name that account too: after a write that
        failed, the folder shown is still the one of the account before.
        """
        def names(account):
            try:
                return _normal_account(str(account or "")) == handle
            except ValueError:
                return False

        if not (names(self._account) and names(self._committed_preferences.get("account"))):
            self._output = self._last_folder(handle)
        self._account = handle

    def _account_changed(self):
        if self._closing:
            return
        if self._accounts.authenticationState != "reconnect_required":
            self._download.clearAuthenticationError()
        identity = self._accounts.identity
        if identity:
            previous_account, previous_output = self._account, self._output
            self._use_account(identity["handle"])
            preferences = {"account": self._account, "output_dir": self._output}
            browser_id = self._browser_setup.selectedBrowser
            if browser_id in {"chrome", "edge", "firefox"}:
                preferences["connection_browser"] = browser_id
            self._persist(preferences,
                          rollback={"_account": ("account", previous_account),
                                    "_output": ("output_dir", previous_output)})
        self._load_library()
        self._state_changed()

    def _load_library(self):
        try:
            account = _normal_account(self._account)
        except ValueError:
            account = ""
        self._library.setLibrary(account, self._output, self._preferences["separate_accounts"])
        self._management.setLibrary(account, self._output, self._preferences["separate_accounts"])
        self._records.setLibrary(account, self._output, self._preferences["separate_accounts"])
        # Every account's save folder: a photo recycled in the folder tab may be any account's saved photo.
        locations = self._preferences.get("record_locations", {})
        saved = [folder for folder in (locations.values() if isinstance(locations, dict) else ())
                 if isinstance(folder, str)]
        self._local_folder.checkXOverlap([self._output, *saved])
        self._overlap_generation += 1
        self._commands.put(("overlap_roots", (
            self._overlap_generation, self._account, account, self._output,
            self._preferences["separate_accounts"], dict(locations) if isinstance(locations, dict) else {},
        )))

    def _refresh_overlapping_local(self):
        if self._local_folder.may_overlap_x_library and self._local_folder.hasFolder:
            if self._local_folder.busy:
                self._local_refresh_pending = True
            else:
                self._local_refresh_pending = False
                self._local_folder.refreshFolder()

    def _flush_local_refresh(self):
        if (self._local_refresh_pending and not self._closing and not self._local_folder.busy
                and not self._local_folder.openingFolder):
            self._local_refresh_pending = False
            if self._local_folder.may_overlap_x_library and self._local_folder.hasFolder:
                self._local_folder.refreshFolder()

    @Slot(bool)
    def galleryVisible(self, visible):
        self._gallery_visible = visible
        if visible and self._gallery_dirty:
            self.refreshGallery()

    @Slot()
    def refreshGallery(self):
        if self._closing:
            return
        self._gallery_dirty = False
        self._library.refresh()
        self._records.refresh()
        self.changed.emit()

    @Slot()
    def checkScheduledRun(self):
        """A scheduled save ended since the last look: list what it saved, as after a save made here."""
        if self._closing or self._scheduled_file is None:
            return
        stamp = _file_stamp(self._scheduled_file)
        if stamp == self._scheduled_stamp:
            return
        from .scheduled import last_run

        outcome = last_run()
        # A sharing lock or a half-written file reads as nothing. Remembering the
        # new stamp then would skip this run until something else rewrote the file.
        if outcome is None and stamp is not None:
            return
        self._scheduled_stamp = stamp
        outcome = outcome or {}
        saved = outcome.get("saved")
        if type(saved) is not int or saved <= 0:
            self._records.refresh()                 # run history, lost and unsaved counts
            return
        self._library.classifyNewPhotos()           # what the run left, when the model is here
        self._refresh_overlapping_local()
        if self._gallery_visible:
            # Not reloaded under the person's eyes: the refresh button offers the new photos.
            self._records.refresh()
            self._gallery_dirty = True
            self.changed.emit()
        else:
            self.refreshGallery()

    def _records_changed_gallery(self):
        # Media was excluded, or an exclusion released: the gallery lists something else now.
        if self._closing:
            return
        self._gallery_dirty = True
        if self._gallery_visible:
            self.refreshGallery()
        else:
            self.changed.emit()

    def _managed_library_changed(self):
        # Take only the recycled tiles out, so a cleanup deep in the gallery
        # stays where it was. Anything less certain reloads the list.
        take = getattr(self._management, "takeRecycledKeys", None)
        keys = take() if callable(take) else None
        remove = getattr(self._library, "removeDeleted", None)
        refresh_records = getattr(getattr(self, "_records", None), "refresh", None)
        if callable(refresh_records):
            refresh_records()
        refresh_local = getattr(self, "_refresh_overlapping_local", None)
        if keys is not None and (not keys or (callable(remove) and remove(keys))):
            if callable(refresh_local):
                refresh_local()
            self.changed.emit()
            return
        self._gallery_dirty = False
        self._library.refresh()
        if callable(refresh_local):
            refresh_local()
        self.changed.emit()

    def _local_library_changed(self):
        """Files of the 폴더 정리 tab went to the Recycle Bin."""
        keys = self._local_management.takeRecycledKeys()
        if keys is None or (keys and not self._local_folder.removeDeleted(keys)):
            self._local_folder.refresh()
        if self._local_folder.may_overlap_x_library:
            # The same files are in the X save folder: the gallery lists them until it reads again.
            self._records.refresh()
            self._gallery_dirty = True
            if self._gallery_visible:
                self.refreshGallery()
        self.changed.emit()

    def _forget_local_folder(self, path):
        """A folder taken off the recent list is not the one opened at the next start either."""
        last = self._preferences.get("local_folder_last")
        if not self._closing and isinstance(last, str) and last and os.path.normcase(last) == os.path.normcase(path):
            self._persist({"local_folder_last": ""})
            self._state_changed()

    def _remember_local_folder(self):
        """Keep the 폴더 정리 tab's folder and switches for the next start."""
        if self._closing:
            return
        local = self._local_folder
        changes = {"local_folder_recent": list(local.recentFolders),
                   "local_folder_subfolders": bool(local.includeSubfolders),
                   "local_folder_share_learning": bool(local.shareLearning)}
        if local.folderPath:
            changes["local_folder_last"] = local.folderPath
        changes = {name: value for name, value in changes.items() if self._preferences.get(name) != value}
        if changes:
            self._persist(changes)
            self._state_changed()

    @Slot()
    def startSave(self):
        if self.busy:
            # The Save button commits a typed account immediately before this
            # call. Continue that click after the queued settings commit.
            if self._pending_settings and not self.operationBusy:
                self._save_after_settings = True
                self.changed.emit()
            return
        if not self._accounts.connected or self._accounts.authenticationState == "reconnect_required":
            self.loginRequested.emit()
            return
        identity = self._accounts.identity
        if identity and self._account.lower() != identity["handle"].lower():
            self._error = "연결한 X 계정을 다시 선택해 주세요."
            self.changed.emit()
            return
        snapshot = {**self._preferences, "account": self._account, "output_dir": self._output}
        self._begin_manual_outcome()
        self._preparing = True
        self._message = self._error = ""
        self._commands.put(("prepare", (snapshot, frozenset())))
        self._state_changed()

    @Slot(object)
    def retryUnsaved(self, targets):
        """Save chosen unsaved media again with the downloader's one-tweet-at-a-time retry."""
        if not self.canStart or self._accounts.authenticationState == "reconnect_required":
            self._records.retry_start_result(False)
            self._error = "계정을 연결하고 다른 작업이 끝난 뒤 다시 시도해 주세요."
            self.changed.emit()
            return
        snapshot = {**self._preferences, "account": self._account, "output_dir": self._output,
                    "targets": tuple(targets)}
        proof = self._records.retry_evidence
        if proof:
            context, view, marks = proof
            if context != (_normal_account(self._account), self._output, self._preferences["separate_accounts"]):
                self._records.retry_start_result(False)
                self._error = "보관함이 바뀌었습니다. 목록을 새로 고친 뒤 다시 선택해 주세요."
                self.changed.emit()
                return
            snapshot.update(retry_view=view, retry_marks=marks)
        self._begin_manual_outcome()
        self._preparing = True
        self._message = self._error = ""
        self._commands.put(("prepare", (snapshot, frozenset())))
        self._state_changed()
        self.retryStarted.emit()

    @Slot(bool)
    def confirmStorage(self, approved):
        pending, self._pending_start = self._pending_start, None
        self._confirmation = ""
        if pending is None or self._closing:
            return
        if approved:
            snapshot, consents, choice = pending
            self._preparing = True
            self._commands.put(("prepare", (snapshot, consents | {choice})))
        else:
            self._message = "저장 폴더를 유지했습니다"
            self._record_manual_outcome({"status": "cancelled", "message": self._message})
        self._state_changed()

    @Slot()
    def repairRecords(self):
        """Rebuild the records database the last save reported as damaged."""
        if self.busy or not self._download.repairNeeded or self._repair_target is None:
            return
        self._repairing = True
        self._message = self._error = ""
        self._commands.put(("repair", self._repair_target))
        self._state_changed()

    @staticmethod
    def _repair_records(account, output_dir, separate_accounts):
        from .recovery import repair_records
        return repair_records(account, output_dir, separate_accounts)

    @staticmethod
    def _prepare_save(snapshot, consents):
        from .storage import (adopt_moved_folder, initialize_storage, migrate_records, resolve_storage,
                              saved_media_missing)

        options = JobOptions(**{name: snapshot[name] for name in (
            "account", "output_dir", "folder_mode", "scan_mode", "include_videos", "include_gifs",
            "max_video_mb", "separate_accounts", "gif_format", "gif_size", "confirm_each")},
            targets=tuple(snapshot.get("targets", ())), unsaved_previews=True,
            retry_view=snapshot.get("retry_view", ""), retry_marks=snapshot.get("retry_marks", ())).validate()
        destination = resolve_storage(options.output_dir, options.account, options.separate_accounts)
        locations = snapshot.get("record_locations", {})
        previous = locations.get(options.account) if isinstance(locations, dict) else None
        migrated = False
        if isinstance(previous, str) and previous.strip():
            source = resolve_storage(previous, options.account, options.separate_accounts)
            if source.output_dir != destination.output_dir:
                if not source.output_dir.is_dir():
                    if "relocate" not in consents:
                        return {"choice": "relocate", "message": "이전 폴더가 연결되지 않았습니다. 새 위치에서 시작할까요? 기존 파일은 그대로 둡니다."}
                    if destination.output_dir.is_dir():
                        # The folder itself was moved or renamed: its records follow it, and the
                        # files found at the same places in it are connected again.
                        adopt_moved_folder(source, destination)
                    else:
                        initialize_storage(destination)
                    migrated = True
                else:
                    migrate_records(source, destination)
                    migrated = True
        if saved_media_missing(destination):
            if destination.media_dir.anchor and not Path(destination.media_dir.anchor).exists():
                raise UserValueError("저장 드라이브를 연결해 주세요.")
            if "recreate" not in consents:
                return {"choice": "recreate", "message": "저장 폴더를 찾을 수 없습니다. 이 위치에 새 폴더를 만들까요?"}
            options = replace(options, allow_recreate_media=True)
        return {"options": options, "migrated": migrated}

    def _work(self):
        while True:
            kind, payload = self._commands.get()
            if kind == "quit":
                return
            try:
                if kind == "settings":
                    revision, changes = payload
                    self._settings.update(changes)
                    result = {"revision": revision}
                elif kind == "activity":
                    from .activity import record_outcome
                    record_outcome(payload["outcome"], origin="manual", account=payload["account"],
                                   output_dir=payload["output_dir"], started_at=payload["started_at"])
                    result = {}
                elif kind == "prepare":
                    if self._closing:
                        continue
                    result = self._prepare_save(*payload)
                    result["request"] = payload
                elif kind == "repair":
                    if self._closing:
                        continue
                    result = self._repair_records(*payload)
                elif kind == "review":
                    from .recycling import file_signature
                    from .thumbcache import cloud_only
                    path = Path(payload["path"])
                    if (not path.is_absolute() or path.is_symlink() or path.resolve() != path
                            or tuple(payload.get("signature", ())) != file_signature(path) or cloud_only(path)):
                        raise UserValueError("저장 확인 중 파일이 바뀌었습니다.")
                    from .preview import gif_screen_size, photo_info
                    media_type = payload.get("media_type")
                    if media_type == "photo":
                        dimensions = photo_info(path)
                    elif media_type == "animated_gif" and path.suffix.lower() == ".gif":
                        screen_width, screen_height = gif_screen_size(path)
                        dimensions = ({"pixel_width": screen_width, "pixel_height": screen_height,
                                       "source_width": screen_width, "source_height": screen_height}
                                      if screen_width and screen_height else {})
                    else:
                        dimensions = {}
                    if (path.is_symlink() or path.resolve() != path or cloud_only(path)
                            or tuple(payload.get("signature", ())) != file_signature(path)):
                        raise UserValueError("저장 확인 중 파일이 바뀌었습니다.")
                    result = {"id": str(payload["id"]), "url": QUrl.fromLocalFile(str(path)).toString(),
                              "job_id": payload.get("job_id"),
                              "media_type": str(payload.get("media_type") or "photo"),
                              "pixel_width": dimensions.get("pixel_width", 0),
                              "pixel_height": dimensions.get("pixel_height", 0),
                              "source_width": dimensions.get("source_width", 0),
                              "source_height": dimensions.get("source_height", 0),
                              "author": str(payload.get("author") or ""), "filename": path.name}
                elif kind == "open":
                    path = payload() if callable(payload) else Path(payload)
                    if not path.is_dir():
                        raise UserValueError("폴더가 아직 없습니다. 먼저 사진을 저장해 주세요.")
                    result = QUrl.fromLocalFile(str(path))
                elif kind == "overlap_roots":
                    overlap_gen, active_raw, active_account, active_output, separate, locations = payload
                    from .qt_library import _ReadOnlyHistory
                    from .storage import resolve_storage

                    extra_roots = []
                    targets = []
                    if active_raw and active_output:
                        targets.append((active_account or active_raw, active_output))
                    if isinstance(locations, dict):
                        for loc_account, loc_dir in locations.items():
                            if (isinstance(loc_account, str) and loc_account
                                    and isinstance(loc_dir, str) and loc_dir):
                                pair = (loc_account, loc_dir)
                                if pair not in targets:
                                    targets.append(pair)
                    for target_account, target_dir in targets:
                        try:
                            paths = resolve_storage(target_dir, target_account, separate)
                            if (paths.record_dir / ".luvbox-history.sqlite3").is_file():
                                with closing(_ReadOnlyHistory(paths)) as store:
                                    for root in store.media_roots:
                                        text_root = str(root)
                                        if text_root and text_root not in extra_roots:
                                            extra_roots.append(text_root)
                        except Exception:
                            pass
                    result = {"generation": overlap_gen, "roots": extra_roots}
                else:
                    continue
                self._completed.emit(kind, True, result)
            except Exception as error:
                if kind == "settings":
                    message = _SETTINGS_ERROR
                elif kind == "review":
                    message = "저장 확인 중 파일이 바뀌었습니다."
                elif kind == "repair":
                    # Lock messages are fixed text; anything else may name a path.
                    message = str(error) if isinstance(error, ProtectionError) else _REPAIR_ERROR
                elif isinstance(error, ValueError) and kind in {"prepare", "open"}:
                    message = safe_ui_error(error, "설정을 확인하지 못했습니다. 저장 위치와 옵션을 다시 확인해 주세요.")
                else:
                    message = "작업을 마치지 못했습니다. 저장 위치와 권한을 확인해 주세요."
                if kind == "settings":
                    result = {"revision": payload[0], "message": message}
                elif kind == "review":
                    result = {"job_id": payload.get("job_id") if isinstance(payload, dict) else None,
                              "message": message}
                else:
                    result = message
                self._completed.emit(kind, False, result)

    @Slot(str, bool, object)
    def _accept(self, kind, success, value):
        if self._closing:
            return
        if not success:
            if kind == "settings":
                self._settings_finished(value["revision"], False)
            elif kind in {"activity", "overlap_roots"}:
                return
            elif kind == "review":
                job_id = value.get("job_id") if isinstance(value, dict) else None
                message = value.get("message", "") if isinstance(value, dict) else str(value)
                if (self._download.running and not self._download.stopping
                        and job_id == self._download.jobId):
                    self._error = str(message)
                    self._download.stop()
                else:
                    return
            else:
                self._error = str(value)
            if kind == "prepare":
                self._preparing = False
                self._record_manual_outcome({"status": "error", "message": str(value)})
            if kind == "repair":
                self._repairing = False
            self._state_changed()
            return
        if kind == "settings":
            self._settings_finished(value["revision"], True)
        elif kind == "activity":
            if hasattr(self._records, "refreshRuns"):
                self._records.refreshRuns()
            else:
                self._records.refresh()
        elif kind == "prepare":
            self._preparing = False
            if "choice" in value:
                snapshot, consents = value["request"]
                self._pending_start = (snapshot, consents, value["choice"])
                self._confirmation = value["message"]
                self._state_changed()
                self.storageConfirmationRequested.emit()
                return
            options = value["options"]
            if self._activity_info is not None:
                self._activity_info.update(account=options.account, output_dir=options.output_dir)
            locations = self._preferences.get("record_locations", {})
            prev_locations = dict(locations) if isinstance(locations, dict) else {}
            locations = dict(prev_locations)
            locations[options.account] = options.output_dir
            previous_account, previous_output = self._account, self._output
            self._account, self._output = options.account, options.output_dir
            revision = self._persist(
                {"account": options.account, "output_dir": options.output_dir, "record_locations": locations},
                rollback={"_account": ("account", previous_account), "_output": ("output_dir", previous_output)},
            )
            self._message = self._error = ""
            self._pending_download = (revision, options)
            if value.get("migrated") or (
                (options.account, options.output_dir, locations)
                != (previous_account, previous_output, prev_locations)
            ):
                self._load_library()
            if value.get("migrated"):
                self._library.refresh()
                self._records.refresh()
                self._library.reloadAiProfile()
                self._local_folder.reloadAiProfile()
        elif kind == "repair":
            self._repairing = False
            self._download.markRepaired()
            counts = value.get("counts", {})
            self._error = ""
            self._message = (f"기록 복구를 마쳤습니다 · 파일 기록 {counts.get('media', 0):,}개, "
                             f"실행 기록 {counts.get('runs', 0):,}개를 살렸습니다. "
                             "손상된 원본은 기록 폴더의 백업에 따로 보관했습니다.")
            warnings = [item for item in value.get("warnings") or [] if isinstance(item, str) and item]
            if warnings:
                self._message += " " + " ".join(warnings)
            self._library.refresh()
            self._records.refresh()
            self._library.reloadAiProfile()
            self._library.classifyNewPhotos()
        elif kind == "review":
            if (self._download.running and not self._download.stopping
                    and value.get("job_id") == self._download.jobId):
                self._review = value
                self.changed.emit()
                self.reviewReady.emit()
        elif kind == "open":
            if not QDesktopServices.openUrl(value):
                self._error = "폴더를 열지 못했습니다."
        elif kind == "overlap_roots":
            if value.get("generation") == self._overlap_generation:
                locations = self._preferences.get("record_locations", {})
                saved = [folder for folder in (locations.values() if isinstance(locations, dict) else ())
                         if isinstance(folder, str)]
                self._local_folder.checkXOverlap([self._output, *saved, *value.get("roots", ())])
                return
            return
        self._state_changed()

    def _download_event(self, event):
        kind = event.get("type")
        if kind == "saved":
            if not self._gallery_dirty:
                self._gallery_dirty = True
                self.changed.emit()
        elif kind == "finished":
            self._activity_terminal = dict(event)
        elif kind == "process_exit":
            outcome = dict(self._activity_terminal)
            status = outcome.get("status", "error")
            if event.get("forced"):
                status = "interrupted"
                outcome["message"] = "응답하지 않는 작업을 강제로 종료했습니다. 다음 저장에서 기록을 다시 확인합니다."
            elif event.get("code") != 0:
                status = "error"
            outcome.update(status=status, code=event.get("code"), **self._download.outcome_counts())
            self._record_manual_outcome(outcome)
            if self._download.savedCount and not self._closing:
                self._library.classifyNewPhotos()       # what this save brought, when the model is here
                self._refresh_overlapping_local()
            if not self._gallery_visible and not self._closing:
                self.refreshGallery()
            else:
                self._records.refresh()

    def _begin_manual_outcome(self):
        self._activity_info = dict(run_id=uuid.uuid4().hex, account=self._account, output_dir=self._output,
                                   started_at=datetime.now(timezone(timedelta(hours=9))).isoformat())
        self._activity_terminal = {}

    def _record_manual_outcome(self, outcome):
        info, self._activity_info = self._activity_info, None
        if info is not None:
            self._records.retry_start_result(False)
            self._commands.put(("activity", {**info, "outcome": {**outcome, "run_id": info["run_id"]}}))

    def _prepare_review(self, candidate):
        self._commands.put(("review", dict(candidate)))

    def _dismiss_review(self):
        self._review = {}
        self.changed.emit()
        self.reviewCleared.emit()

    @Slot(str)
    def respondReview(self, action):
        if not self._review:
            return
        ident = self._review["id"]
        if action == "all":
            self.setPreference("confirm_each", False)
            action = "save"
        if action not in {"save", "skip", "never", "stop"}:
            return
        self._dismiss_review()
        self._download.resolveReview(ident, action)

    @Slot()
    def openOutputFolder(self):
        if not self._closing:
            self._commands.put(("open", self._output))

    @Slot()
    def openRecordsFolder(self):
        from .storage import records_root
        if not self._closing:
            self._commands.put(("open", records_root))

    @Slot()
    def openSavedSource(self):
        source = self._download.currentSavedItem.get("source_url", "")
        if self._closing or not isinstance(source, str) or not re.fullmatch(
                r"https://x\.com/(?:i/web|[A-Za-z0-9_]{1,15})/status/[0-9]{1,20}", source):
            return
        if not QDesktopServices.openUrl(QUrl(source)):
            self._error = "원문을 열지 못했습니다. 브라우저 설정을 확인해 주세요."
            self.changed.emit()

    def _commit_focused_edit(self):
        """Write the field that still has the caret before quit ignores late edits.

        A limit or an account id is stored when its field loses focus. Quit
        closes the settings window only after it has marked itself closed, and
        that late write used to be dropped.
        """
        from PySide6.QtQuick import QQuickItem

        focus = QGuiApplication.focusObject()
        if isinstance(focus, QQuickItem):
            focus.setFocus(False)

    @Slot()
    def requestClose(self):
        if self._closing:
            return
        self._commit_focused_edit()
        self.shutdownStarted.emit()
        self._closing = True
        self._scheduled_timer.stop()
        self._pending_start = None
        self._pending_download = None
        self._save_after_settings = False
        self._accounts.setLocked(True)
        self._dismiss_review()
        if not self._download.running:
            self._record_manual_outcome({"status": "cancelled", "message": "앱을 닫아 저장 준비를 취소했습니다."})
        self._accounts.shutdown()
        self._download.shutdown()
        self._library.shutdown()
        self._browser_setup.shutdown()
        self._schedule.shutdown()
        self._management.shutdown()
        self._records.shutdown()
        self._updates.shutdown()
        self._local_folder.shutdown()
        self._local_management.shutdown()
        self._close_timer.start()
        self.changed.emit()

    def _part_closed(self, name):
        self._shutdown_parts.add(name)

    def _finish_close(self):
        if self._shutdown_parts >= {"accounts", "download", "library", "browser_setup", "schedule", "management",
                                     "records", "updates", "local_folder", "local_management"}:
            if not self._io_shutdown_queued:
                self._io_shutdown_queued = True
                self._commands.put(("quit", None))
        if self._io_shutdown_queued and not self._io_thread.is_alive():
            self._close_timer.stop()
            self._shutdown_ready = True
            self.changed.emit()
            self.shutdownFinished.emit()


def _place_window(application, window, saved):
    """Open at the last size and place when they still fit a connected screen."""
    width = saved.get("width", window.width())
    height = saved.get("height", window.height())
    target = window.screen()

    def fitted_width(area):
        return min(width, max(window.minimumWidth(), area.width() - 24))

    if "x" in saved and "y" in saved:
        # Use the remembered place only while enough of the title bar is on a screen.
        for screen in application.screens():
            area = screen.availableGeometry()
            if (area.left() - fitted_width(area) + 120 <= saved["x"] <= area.right() - 120
                    and area.top() <= saved["y"] <= area.bottom() - 80):
                target = screen
                break
        else:
            saved = {key: value for key, value in saved.items() if key not in ("x", "y")}
    available = target.availableGeometry()
    window.setWidth(fitted_width(available))
    window.setHeight(min(height, max(window.minimumHeight(), available.height() - 48)))
    if "x" in saved and "y" in saved:
        window.setX(saved["x"])
        window.setY(saved["y"])
    else:
        window.setX(available.left() + max(0, (available.width() - window.width()) // 2))
        window.setY(available.top() + max(0, (available.height() - window.height()) // 2))
    if saved.get("maximized"):
        if "x" in saved and "y" in saved:
            # MainWindow.qml keeps the normal size and place while the window is maximized; one that
            # opens maximized has not been a normal window yet, so it is given the remembered ones.
            # A place on no connected screen is not handed on: closing maximized then keeps it.
            window.setProperty("normalPlace", QRectF(window.x(), window.y(), window.width(), window.height()))
        window.showMaximized()


def _screen_at(x, y):
    """The connected screen at (x, y), or None; a process without a GUI application has none."""
    application = QGuiApplication.instance()
    if not isinstance(application, QGuiApplication):
        return None
    return application.screenAt(QPoint(x, y))


def _onto_screen(place, geometry, available):
    """The normal place to remember for a window that closes maximized on the screen `geometry`.

    `place` (x, y, width, height) is kept while its middle is on that screen. A window maximized
    onto another screen (Win+Shift+arrow, or dragged there in one go) gets its size, limited as at a
    first start, centred in that screen's free area `available`, so its title bar can be reached.
    """
    x, y, width, height = place
    if width <= 0 or height <= 0:
        return place
    middle_x, middle_y = x + width / 2, y + height / 2
    if (geometry.left() <= middle_x < geometry.left() + geometry.width()
            and geometry.top() <= middle_y < geometry.top() + geometry.height()):
        return place
    width = min(width, available.width() - 24)
    height = min(height, available.height() - 48)
    return (available.left() + max(0, (available.width() - width) // 2),
            available.top() + max(0, (available.height() - height) // 2), width, height)


class _FirstFrame(QObject):
    """Tell the launcher's splash to go once the window has actually drawn."""

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._seen = False
        # The render thread emits this; the slot runs on the window's thread.
        window.frameSwapped.connect(self._drawn, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def _drawn(self):
        from . import launcher

        # Several frames can be queued before the first one is handled here.
        if self._seen:
            return
        self._seen = True
        self._window.frameSwapped.disconnect(self._drawn)
        launcher.signal_ready()


def _start_controller(message_box, *, startup_probe=None, stop_listening=None):
    from . import launcher

    def halt_listener():
        if callable(stop_listening):
            stop_listening()

    try:
        return ApplicationController()
    except settings.AppDataConflict as exc:
        if startup_probe is not None:
            raise
        launcher.signal_ready()
        prompt = (f"{exc}\n\n"
                  "기존 LuvBox 데이터를 유지하고 이전 XlikeSaver 폴더를 별도 이름으로 옮겨 둔 뒤 계속할까요?\n"
                  "(직접 두 폴더를 확인한 뒤 결정하려면 '아니오'를 누르세요.)")
        if message_box.question(
                None, "LuvBox", prompt,
                message_box.StandardButton.Yes | message_box.StandardButton.No,
                message_box.StandardButton.No) == message_box.StandardButton.Yes:
            try:
                settings.set_aside_previous()
                return ApplicationController()
            except settings.AppDataError as retry_error:
                halt_listener()
                message_box.critical(None, "LuvBox", str(retry_error))
                return None
            except Exception:
                halt_listener()
                message_box.critical(
                    None, "LuvBox", "기존 앱 데이터를 열지 못했습니다. 다른 LuvBox 창을 닫고 다시 실행해 주세요.")
                return None
        halt_listener()
        return None
    except settings.AppDataError as exc:
        if startup_probe is not None:
            raise
        launcher.signal_ready()
        halt_listener()
        message_box.critical(None, "LuvBox", str(exc))
        return None
    except Exception:
        if startup_probe is not None:
            raise
        launcher.signal_ready()
        halt_listener()
        message_box.critical(
            None, "LuvBox", "기존 앱 데이터를 열지 못했습니다. 다른 LuvBox 창을 닫고 다시 실행해 주세요.")
        return None


def launch(*, startup_probe=None):
    import sys
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication, QMessageBox
    from shiboken6 import delete
    from . import launcher

    # One taskbar button for the launcher's splash and this window.
    launcher.set_process_identity()
    QQuickStyle.setStyle("Basic")
    application = QApplication(sys.argv)
    instance = None
    if startup_probe is None:
        from .single_instance import InstanceGuard

        # Closing the window keeps LuvBox in the tray: starting it again shows that window.
        instance = InstanceGuard()
        if not instance.claim():
            return 0
    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: "#101010",
        QPalette.ColorRole.WindowText: "#f4f1f1",
        QPalette.ColorRole.Base: "#121212",
        QPalette.ColorRole.AlternateBase: "#191919",
        QPalette.ColorRole.ToolTipBase: "#191919",
        QPalette.ColorRole.ToolTipText: "#f4f1f1",
        QPalette.ColorRole.Text: "#f4f1f1",
        QPalette.ColorRole.Button: "#252525",
        QPalette.ColorRole.ButtonText: "#f4f1f1",
        QPalette.ColorRole.BrightText: "#ff8791",
        QPalette.ColorRole.Highlight: "#d93645",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.Link: "#d93645",
        QPalette.ColorRole.LinkVisited: "#d93645",
        QPalette.ColorRole.Light: "#353535",
        QPalette.ColorRole.Midlight: "#252525",
        QPalette.ColorRole.Mid: "#353535",
        QPalette.ColorRole.Dark: "#101010",
        QPalette.ColorRole.Shadow: "#000000",
        QPalette.ColorRole.PlaceholderText: "#b9afb1",
    }.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText, QPalette.ColorRole.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#b9afb1"))
    application.setPalette(palette)
    application.setApplicationName("LuvBox")
    application.setApplicationVersion(__version__)
    application.setOrganizationName("LuvBox")
    application.setWindowIcon(QIcon(str(_ROOT / "assets/icons/luvbox.ico")))
    family = "Pretendard"
    registered = False
    for filename in ("Pretendard-Regular.ttf", "Pretendard-Bold.ttf"):
        font_id = QFontDatabase.addApplicationFont(str(_ROOT / "assets/fonts/Pretendard" / filename))
        registered = registered or (
            font_id >= 0 and family in QFontDatabase.applicationFontFamilies(font_id))
    if not registered:
        family = "Malgun Gothic"
    ui_font = QFont(family)
    ui_font.setPixelSize(14)
    ui_font.setWeight(QFont.Weight.Normal)
    ui_font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    application.setFont(ui_font)
    controller = _start_controller(
        QMessageBox, startup_probe=startup_probe,
        stop_listening=(instance.stopListening if instance is not None else None),
    )
    if controller is None:
        if instance is not None:
            instance.release()
        return 1
    wheel_input = WheelInputFilter()
    engine = QQmlApplicationEngine()
    engine.addImageProvider("thumbs", controller._library.provider)
    engine.addImageProvider("localthumbs", controller._local_folder.provider)
    engine.addImageProvider(PREVIEW_PROVIDER, controller._records.preview_provider())
    engine.setInitialProperties({"galleryModel": controller._library.model,
                                 "wheelInputFilter": wheel_input, "appController": controller,
                                 "uiFontFamily": family, "visible": False})
    engine.load(_ROOT / "assets/qt/MainWindow.qml")
    if not engine.rootObjects():
        if instance is not None:
            instance.stopListening()
        controller.shutdownFinished.connect(application.quit)
        controller.requestClose()
        application.exec()
        wheel_input.close()
        controller._library.provider = None
        controller._local_folder.provider = None
        delete(engine)
        if startup_probe is None:
            launcher.signal_ready()
            QMessageBox.critical(None, "LuvBox", "화면을 열지 못했습니다. LuvBox.exe를 다시 받아 실행해 주세요.")
        if instance is not None:
            instance.release()
        return 1
    window = engine.rootObjects()[0]
    window.setIcon(application.windowIcon())
    from .window_frame import WindowFrame
    frame = WindowFrame(window)  # noqa: F841  (kept for the window's lifetime: it follows activation and maximizing)
    from .qt_tray import TrayController
    tray = TrayController(application, window, controller)
    if instance is not None:
        def show_again():
            if controller.closing:
                return False
            tray.show()
            return True

        instance.attach(show_again)
        # From here a new start waits for this program to end, then opens its own window.
        controller.shutdownStarted.connect(instance.stopListening)
    first_frame = _FirstFrame(window)
    program = launcher.launcher_path() if startup_probe is None else None
    if program is not None:
        # Give Explorer the launcher icon and pin target before it sees the window.
        handle = int(window.winId())
        launcher.mark_window(handle, program)
        controller.shutdownFinished.connect(lambda: launcher.mark_window(handle, None))
    controller.shutdownFinished.connect(window.close)
    _place_window(application, window, {} if startup_probe is not None else controller.window_geometry())
    if not window.isVisible():
        window.show()
    if startup_probe is not None:
        startup_probe.attach(application, controller, window)
    elif getattr(sys, "frozen", False):
        # Source runs and the isolated startup checks never contact GitHub by themselves.
        controller.updates.startAutomaticCheck()
    result = application.exec()
    tray.close()
    wheel_input.close()
    controller._library.provider = None
    controller._local_folder.provider = None
    restart = controller.updates.restart_pending and launcher.launcher_path()
    del first_frame
    delete(engine)
    if instance is not None:
        # Before the restart: the version it starts must become the program, not wait for this one.
        instance.release()
    if restart:
        try:
            launcher.spawn_detached([str(restart)])
        except OSError:
            pass
    return result
