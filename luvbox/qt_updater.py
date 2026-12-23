"""Qt controls for the update notice: check, fetch on a click, and restart into the new version."""

from datetime import datetime, timezone
from queue import Queue
from threading import Event, Lock, Thread
import time

from PySide6.QtCore import QObject, Property, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from . import __version__, updater
from .launcher import launcher_path


# A download cut off by closing the application stays on disk (up to the size
# of a release). The next start removes what has not been touched this long.
_LEFTOVER_AGE = 10 * 60
# How often the running program asks whether a check is due again.
_RECHECK_POLL_MS = 10 * 60 * 1000


class UpdateController(QObject):
    changed = Signal()
    shutdownFinished = Signal()
    _delivered = Signal(object)

    def __init__(self, parent=None, *, settings=None, preferences=None, current=__version__,
                 source=updater.GITHUB, launcher=launcher_path, folder=None):
        super().__init__(parent)
        self._settings = settings
        self._current = current
        self._source = source
        self._launcher = launcher
        self._folder = folder
        preferences = preferences if isinstance(preferences, dict) else {}
        # A damaged saved value means the default: checking.
        self._auto = preferences["update_check"] if type(preferences.get("update_check")) is bool else True
        self._checked_at = preferences.get("update_checked_at") if isinstance(
            preferences.get("update_checked_at"), str) else ""
        self._found = self._remembered(preferences.get("update_found"))
        # idle, checking, current, available, downloading, ready, failed
        self._state = "idle"
        self._error = ""
        self._progress = 0.0
        self._dismissed = False
        # The release a click was fetching turned out to be taken down, and nothing
        # newer replaced it: the notice stays to say so instead of vanishing.
        self._withdrawn = False
        self._retry_latest = False
        self._check_pending = False
        self._manual = False
        self._restart = False
        self._closing = False
        self._shutdown_complete = False
        self._lock = Lock()
        self._cached_launcher = None
        self._launcher_known = False
        self._swapping = False
        self._swept = False
        self._cancel = Event()
        self._jobs = Queue()
        self._worker = None
        self._delivered.connect(self._accept, Qt.ConnectionType.QueuedConnection)
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(50)
        self._shutdown_timer.timeout.connect(self._poll_shutdown)
        # Closing the window leaves the program in the tray, possibly for days:
        # look again now and then, not only when it starts.
        self._recheck_timer = QTimer(self)
        self._recheck_timer.setInterval(_RECHECK_POLL_MS)
        self._recheck_timer.timeout.connect(self._recheck_if_due)

    def _remembered(self, value):
        """A newer release found by an earlier check, if it is still newer than this program."""
        if not isinstance(value, dict):
            return None
        version = updater.parse_version(value.get("version"))
        installed = updater.parse_version(self._current)
        if version is None or installed is None or version <= installed or str(value.get("version")).startswith("v"):
            return None
        notes = value.get("notes") if isinstance(value.get("notes"), str) else ""
        size = value.get("size") if type(value.get("size")) is int and value.get("size") > 0 else 0
        return {"version": value["version"], "notes": notes[:4000],
                "installable": value.get("installable") is True, "size": size}

    @Property(str, constant=True)
    def currentVersion(self):
        return self._current

    @Property(str, notify=changed)
    def state(self):
        return self._state

    @Property(bool, notify=changed)
    def busy(self):
        return self._state in {"checking", "downloading"}

    @Property(str, notify=changed)
    def version(self):
        return self._found["version"] if self._found else ""

    @Property(str, notify=changed)
    def notes(self):
        return self._found["notes"] if self._found else ""

    def _probe_launcher(self):
        path = self._launcher()
        with self._lock:
            changed = (not self._launcher_known) or (self._cached_launcher != path)
            self._cached_launcher = path
            self._launcher_known = True
        return path, changed

    @Property(bool, notify=changed)
    def canInstall(self):
        """This release can be fetched here: it has the files, and a launcher to replace is known."""
        if not (self._found and self._found["installable"]):
            return False
        with self._lock:
            known = self._launcher_known
            cached = self._cached_launcher
        if not known:
            if self._launcher is launcher_path:
                if not self._swept and not self._closing:
                    self._swept = self._queue("sweep")
                return False
            cached, _ = self._probe_launcher()
        return cached is not None

    @Property(bool, notify=changed)
    def retryLatest(self):
        return self._retry_latest and self._state == "failed"

    @Property(float, notify=changed)
    def progress(self):
        return self._progress

    @Property(bool, notify=changed)
    def autoCheck(self):
        return self._auto

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Property(bool, notify=changed)
    def noticeVisible(self):
        return bool((self._found or self._withdrawn) and not self._dismissed and not self._closing
                    and self._state in {"available", "downloading", "ready", "failed"})

    @Property(str, notify=changed)
    def status(self):
        """One line for the settings dialog."""
        if self._state == "checking":
            return "새 버전을 확인하는 중"
        if self._state == "failed" or (self._error and self._state == "available"):
            # Also a check by hand that failed while an earlier find is still on offer.
            return self._error
        if self._state == "downloading":
            return (f"{self.version} 받는 중 · {round(self._progress * 100)}%" if self._found
                    else "새 버전을 확인하는 중")
        if self._state == "ready":
            return f"{self.version} 준비 완료"
        if self._found:
            return f"새 버전이 나왔어요 · {self.version}"
        if self._state == "current":
            return "최신 버전이에요"
        checked = self._checked_text() if self._checked_at else ""
        return "최신 버전이에요 · " + checked if checked else "아직 확인하지 않았어요"

    def _checked_text(self):
        try:
            when = datetime.fromisoformat(self._checked_at).astimezone()
        except (ValueError, OSError, OverflowError):
            return ""
        return f"{when.month}월 {when.day}일 확인"

    def worker_stopped(self):
        """A cancelled network read may outlive the window, but never a file swap."""
        return self._worker is None or not self._worker.is_alive()

    def _start_worker(self):
        if self.worker_stopped():
            self._worker = Thread(target=self._work, name="LuvBox update", daemon=True)
            self._worker.start()

    def _queue(self, kind, **details):
        if self._closing:
            return False
        try:
            self._start_worker()
        except RuntimeError:
            return False
        self._jobs.put((kind, details))
        return True

    @Slot()
    def startAutomaticCheck(self):
        """At application start: show what an earlier check found, look again right away,
        and keep looking now and then while the program runs."""
        if self._closing:
            return
        if not self._swept:
            # Once per run, off the UI thread, and without any request.
            self._swept = self._queue("sweep")
        if self._found and self._state == "idle":
            self._state = "available"
            self.changed.emit()
        if self._auto:
            self._quiet_check()
        self._recheck_timer.start()

    @Slot()
    def _recheck_if_due(self):
        if updater.check_due(self._auto, self._checked_at):
            self._quiet_check()

    def _quiet_check(self):
        if self._closing or self.busy or self._check_pending or self._state == "ready":
            return
        if self._queue("check"):
            self._check_pending = True
            self._manual = False
            if self._state == "idle":
                self._state = "checking"
            self.changed.emit()

    @Slot()
    def checkNow(self):
        if self._closing or self.busy or self._state == "ready":
            return
        if self._check_pending or self._queue("check"):
            # Report the result of the quiet check if one is already in flight.
            self._check_pending = True
            self._manual = True
            self._error = ""
            self._state = "checking"
            self.changed.emit()

    @Slot()
    def install(self):
        """The click: read the latest release again, fetch its program, verify it and put it in the
        launcher's place."""
        if self._closing or self._state not in {"available", "failed"}:
            return
        if not (self.retryLatest or self.canInstall):
            return
        with self._lock:
            known = self._launcher_known
            launcher = self._cached_launcher
        if not known:
            launcher, _ = self._probe_launcher()
        if launcher is None:
            return
        self._cancel.clear()
        self._error = ""
        self._progress = 0.0
        self._dismissed = False
        size = self._found["size"] if self._found else 0
        if self._queue("install", version=self.version, size=size, launcher=launcher):
            self._state = "downloading"
            self.changed.emit()

    @Slot()
    def cancel(self):
        if self._state == "downloading":
            self._cancel.set()

    @Slot()
    def dismiss(self):
        """Keep the current operation and its status in settings when the dialog is hidden."""
        if not self._dismissed:
            self._dismissed = True
            self.changed.emit()

    @Slot()
    def showUpdateNotice(self):
        if self._state in {"downloading", "ready"} and self._dismissed and not self._closing:
            self._dismissed = False
            self.changed.emit()

    def set_auto_check(self, enabled):
        if enabled == self._auto or self._closing:
            return
        self._auto = enabled
        self.changed.emit()

    @Slot()
    def openReleasePage(self):
        QDesktopServices.openUrl(QUrl(updater.RELEASES_PAGE))

    def confirm_restart(self):
        """The application is closing in order to start the launcher again."""
        self._restart = True

    @property
    def restart_pending(self):
        return self._restart and self._state == "ready"

    def _folder_path(self):
        if self._folder is not None:
            return self._folder
        from .settings import app_directory
        return app_directory() / "updates"

    def _remember(self, changes):
        if self._settings is None:
            return
        try:
            self._settings.update(changes)
        except Exception:
            pass  # the notice still works; the next start simply checks again

    def _work(self):
        while True:
            kind, details = self._jobs.get()
            if kind == "quit":
                return
            if kind == "sweep":
                try:
                    _path, changed = self._probe_launcher()
                    if changed:
                        self._delivered.emit(("launcher",))
                except Exception:
                    pass
                try:
                    updater.clear_downloads(self._folder_path(), older_than=_LEFTOVER_AGE)
                except Exception:
                    pass  # tidying is never worth a failure; the next install clears the folder anyway
                continue
            try:
                if kind == "check":
                    with self._jobs.mutex:
                        install_queued = any(item[0] == "install" for item in self._jobs.queue)
                    if install_queued:
                        self._delivered.emit(("check_skipped",))
                        continue
                    self._probe_launcher()
                    result = ("checked", *self._check())
                else:
                    result = self._install(**details)
            except updater.UpdateError as error:
                result = ("failed", kind, error.kind, str(error))
            except Exception:
                result = ("failed", kind, "unexpected", updater.MESSAGES["unexpected"])
            self._delivered.emit(result)

    def _check(self):
        """Read the latest release and remember what it says for the next start: (found, stamp)."""
        found = updater.check(self._current, self._source)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        remembered = ({"version": found["version"], "notes": found["notes"],
                       "installable": found["installable"], "size": found["size"]}
                      if found["newer"] else {})
        self._remember({"update_checked_at": stamp, "update_found": remembered})
        return found, stamp

    def _install(self, version, size, launcher):
        # The release on offer may come from a check hours ago, and since then been
        # replaced by a newer one and deleted. Read the latest again (one small
        # request) and fetch what it names. When it cannot be read just now, the
        # one on offer is fetched; its download tells whether it is still there.
        try:
            found, stamp = self._check()
        except updater.UpdateError:
            if not version:
                if self._cancel.is_set():
                    raise updater.UpdateError("cancelled") from None
                raise
            found = None
        if self._cancel.is_set():
            raise updater.UpdateError("cancelled")
        if found is not None:
            if not (found["newer"] and found["installable"]):
                # Nothing here to fetch: a release for the release page, or the one
                # on offer was taken down and the running version is the latest.
                return ("renewed", found, stamp, False, "" if found["newer"] else version)
            self._delivered.emit(("renewed", found, stamp, True, ""))
            version, size = found["version"], found["size"]
        if self._cancel.is_set():
            raise updater.UpdateError("cancelled")   # 받기 취소, or closing, while it was read
        folder = self._folder_path()
        updater.clear_downloads(folder)
        last = [0.0, -1.0]

        def progress(received, total):
            fraction = received / total if total else 0.0
            now = time.monotonic()
            if fraction - last[1] >= 0.01 and now - last[0] >= 0.05:
                last[0], last[1] = now, fraction
                self._delivered.emit(("progress", fraction))

        try:
            path, digest = updater.download(version, folder, self._source, size=size, progress=progress,
                                            cancelled=self._cancel.is_set)
        except updater.UpdateError as error:
            if self._cancel.is_set():
                raise updater.UpdateError("cancelled") from None
            if error.kind != "gone":
                raise
            # No longer published: never offer it again, and look for what replaced
            # it. When that look fails, its own reason is what the person sees.
            self._remember({"update_found": {}})
            try:
                found, stamp = self._check()
            except updater.UpdateError as check_error:
                return ("retry_latest", str(check_error))
            if found["version"] == version:
                self._remember({"update_found": {}})   # still named the latest, but not there
            return ("renewed", found, stamp, False, version)

        def begin_swap():
            with self._lock:
                if self._closing or self._cancel.is_set():
                    raise updater.UpdateError("cancelled")
                self._swapping = True

        try:
            updater.install(path, launcher, digest, cancelled=self._cancel.is_set, before_replace=begin_swap)
        finally:
            with self._lock:
                self._swapping = False
            updater.clear_downloads(folder)
        return ("installed", version)

    @Slot(object)
    def _accept(self, result):
        if self._closing:
            return
        kind = result[0]
        if kind == "launcher":
            self.changed.emit()
            return
        if kind == "check_skipped":
            self._check_pending = False
            return
        if kind == "progress":
            if self._state == "downloading":
                self._progress = max(self._progress, min(1.0, result[1]))
                self.changed.emit()
            return
        if kind == "checked":
            self._check_pending = False
            found, self._checked_at = result[1], result[2]
            if self._state in {"downloading", "ready"}:
                return
            self._withdrawn = False
            self._retry_latest = False
            if found["newer"]:
                # A different release, or the person asking (지금 확인) after "나중에".
                if self._manual or not self._found or self._found["version"] != found["version"]:
                    self._dismissed = False
                self._found = {name: found[name] for name in ("version", "notes", "installable", "size")}
                self._state = "available"
            else:
                self._found = None
                self._state = "current"
            self._error = ""
        elif kind == "renewed":
            # The click read the latest release again: (found, stamp, fetching it now,
            # the version that turned out to be taken down or "").
            found, self._checked_at, fetching, gone = result[1], result[2], result[3], result[4]
            if self._state != "downloading":
                return
            self._retry_latest = False
            self._withdrawn = False
            if found["newer"] and found["version"] != gone:
                self._found = {name: found[name] for name in ("version", "notes", "installable", "size")}
            else:
                self._found = None
            if not fetching:
                self._progress = 0.0
                self._error = updater.MESSAGES["gone"] if gone else ""
                self._withdrawn = bool(gone and not self._found)
                self._state = "failed" if self._withdrawn else "available" if self._found else "current"
                self._dismissed = False
        elif kind == "retry_latest":
            self._found = None
            self._state = "failed"
            self._progress = 0.0
            self._error = result[1]
            self._withdrawn = True
            self._retry_latest = True
            self._dismissed = False
        elif kind == "installed":
            self._progress = 1.0
            self._state = "ready"
            self._dismissed = False
            self._error = ""
        elif kind == "failed":
            stage, reason, message = result[1], result[2], result[3]
            if stage == "check":
                self._check_pending = False
                if self._state in {"downloading", "ready"}:
                    return
                if self._manual:
                    self._error = message
                    self._state = "failed" if not self._found else "available"
                elif not self._withdrawn:
                    # A check nobody asked for fails quietly; what was known stays.
                    self._state = "available" if self._found else "idle"
            elif reason == "cancelled":
                self._state = "failed" if self._retry_latest else "available"
                self._progress = 0.0
                if self._retry_latest:
                    self._error = message
            else:
                self._error = message
                self._state = "failed"
                self._dismissed = False
        self.changed.emit()

    @Slot(result=bool)
    def shutdown(self):
        if self._closing:
            return self._shutdown_complete
        self._closing = True
        self._recheck_timer.stop()
        self._cancel.set()
        self._jobs.put(("quit", {}))
        self.changed.emit()
        self._shutdown_timer.start()
        self._poll_shutdown()
        return self._shutdown_complete

    @Slot()
    def _poll_shutdown(self):
        if self._shutdown_complete:
            return
        with self._lock:
            swapping = self._swapping
        # Only the two renames of an install must not be cut off. A download
        # or a slow network read is simply left; its partial file is removed
        # before the next download.
        if swapping:
            return
        self._shutdown_timer.stop()
        self._shutdown_complete = True
        self.shutdownFinished.emit()
