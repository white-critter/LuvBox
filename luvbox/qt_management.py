"""Off-thread, explicitly confirmed moves of gallery files to the Windows Recycle Bin."""

from collections import deque
import os
from pathlib import Path, PureWindowsPath
from threading import Condition, Event, Thread
import time

from PySide6.QtCore import QObject, Property, Qt, QTimer, Signal, Slot

from .qt_library import ManifestError
from .recycling import RecyclingError


# Seconds without a new job before the records copy and backup of a deletion are written.
_SETTLE_AFTER = 20.0
# Seconds the next comparison of a round waits for the list to be read again after a move.
_SETTLE_LIMIT = 30.0
_FILES_HELD = "진행 중인 작업이 끝난 뒤 휴지통으로 이동할 수 있습니다."
_NOT_LISTED = "목록에서 찾지 못했습니다. 목록을 새로고침한 뒤 다시 골라 주세요."
_LIST_SLOW = "목록을 다시 읽는 데 시간이 걸려 비교를 멈췄습니다. 남은 사진은 다시 골라 주세요."


def _moving_rows(rows):
    """Use the same file list for the count, confirmation and actual move."""
    return [row for row in rows if not row.get("_copy_near")]


def _confirmation_name(row):
    """Distinguish local files of the same name without exposing the absolute root."""
    name = PureWindowsPath(row.get("filename") or row["path"]).name
    relative = PureWindowsPath(row.get("rel_path") or "")
    if (not relative.anchor and ".." not in relative.parts and len(relative.parts) > 1
            and relative.name == name and all(part.isprintable() and ":" not in part for part in relative.parts)):
        return "  ›  ".join(relative.parts)
    return name


def _recycled_keys(rows, paths):
    """Displayed keys whose file is now in the Recycle Bin, by the path that moved."""
    if not isinstance(paths, (list, tuple)):
        return None
    moved = {os.path.normcase(os.path.abspath(path)) for path in paths if isinstance(path, str) and path}
    keys = []
    for row in rows:
        key, path = row.get("_key"), row.get("path")
        if not isinstance(key, str) or not isinstance(path, str) or not path:
            return None
        if os.path.normcase(os.path.abspath(path)) in moved:
            keys.append(key)
    return keys


class ManagementController(QObject):
    changed = Signal()
    shutdownFinished = Signal()
    deleteConfirmationRequested = Signal()
    libraryChanged = Signal()
    _delivered = Signal(object)

    def __init__(self, library, parent=None):
        super().__init__(parent)
        self._library = library
        self._context = ("", "", False)
        self._generation = 0
        self._mutating = self._locked = self._closing = self._shutdown_complete = False
        self._error = self._status = ""
        self._delete = None
        self._recycled_keys = None
        # Several '비슷함' photos compared one after another (see _begin_series), or None.
        self._series = None
        self._settle_limit = _SETTLE_LIMIT
        self._stop = Event()
        self._condition = Condition()
        self._pending = deque()
        self._delivered.connect(self._accept, Qt.ConnectionType.QueuedConnection)
        self._worker = Thread(target=self._work, name="LuvBox management", daemon=True)
        self._worker.start()
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(50)
        self._shutdown_timer.timeout.connect(self._poll_shutdown)
        # Looks whether the list has been read again, while the next photo of a round waits for it.
        self._series_timer = QTimer(self)
        self._series_timer.setInterval(30)
        self._series_timer.timeout.connect(self._next_alike)

    @Property(bool, notify=changed)
    def mutating(self): return self._mutating
    @Property(bool, notify=changed)
    def locked(self): return self._locked or self._closing
    @Property(str, notify=changed)
    def error(self): return self._error
    @Property(str, notify=changed)
    def status(self): return self._status
    @Property(bool, notify=changed)
    def deleteConfirmationPending(self): return self._delete is not None
    @Property(int, notify=changed)
    def deleteCount(self): return len(_moving_rows(self._delete["rows"])) if self._delete else 0
    @Property("QVariantMap", notify=changed)
    def deleteAlike(self):
        """The two photos a '비슷함' move is compared on ({alike, keeper}: url, pixels, bytes, ...), or empty."""
        return dict(self._delete.get("alike") or {}) if self._delete else {}
    @Property(int, notify=changed)
    def compareTotal(self):
        """How many '비슷함' photos the round under way compares one after another; 0 without a round."""
        return self._series["total"] if self._series else 0
    @Property(int, notify=changed)
    def comparePosition(self):
        """Which of them is shown, or was shown last while the next one is made ready (from 1)."""
        return self._series["position"] if self._series else 0
    @Property(str, notify=changed)
    def deleteSummary(self):
        if not self._delete: return ""
        if self._delete.get("alike"):
            # One '비슷함' photo compared with the photo its group keeps: never more than this one.
            return "오른쪽 ‘비슷함’ 사진 한 장만 Windows 휴지통으로 이동합니다."
        rows = _moving_rows(self._delete["rows"])
        names = [_confirmation_name(row) for row in rows[:5]]
        summary = f"선택한 파일 {len(rows):,}개를 Windows 휴지통으로 이동합니다.\n"
        if any("_copy_keepers" in row for row in self._delete["rows"]):
            # From the duplicate view: say what protects the last file of a group.
            summary += "같은 파일이 남는 경우에만 이동합니다.\n"
            similar = len(self._delete["rows"]) - len(rows)
            if similar:
                summary += f"‘비슷함’ {similar:,}장은 그대로 둡니다. ‘비슷한 사진 비교’로 한 장씩 보낼 수 있습니다.\n"
            first = sum(1 for row in rows if row.get("_copy_first"))
            if first:
                summary += f"‘남김’으로 표시된 사진 {first:,}장도 이동 대상입니다.\n"
        kept = self._delete.get("kept") or 0
        if kept:
            # A whole group was chosen in the duplicate view: its first photo stays.
            summary += f"묶음마다 한 장씩 남깁니다 · 총 {kept:,}장\n"
        if len(rows) > len(names):
            # Only the first names are listed; say that the count above is not this list.
            names.append(f"외 {len(rows) - len(names):,}개")
        return summary + "\n".join(names)

    def takeRecycledKeys(self):
        """Gallery keys of the files the last move sent to the Recycle Bin.

        None means the outcome is not known file by file, so the gallery
        reloads its list instead of removing single tiles.
        """
        keys, self._recycled_keys = self._recycled_keys, None
        return keys

    @Slot(bool)
    def setLocked(self, locked):
        if self._locked != bool(locked):
            self._locked = bool(locked)
            self.changed.emit()

    def setLibrary(self, account, output_dir, separate_accounts):
        """A different account or folder invalidates every pending selection."""
        context = (account, output_dir, bool(separate_accounts))
        if context == self._context:
            return
        self._context = context
        self._generation += 1
        confirming = self._delete is not None
        self._delete = None
        # A round of comparisons belongs to the list it was started on: it ends without a word.
        series, self._series = self._series, None
        self._series_timer.stop()
        if confirming or (series is not None and not series["working"]):
            self._mutating = False
        elif self._mutating:
            self._stop.set()
        self._error = self._status = ""
        self.changed.emit()

    @Slot("QVariantList")
    def prepareDelete(self, keys):
        if self.locked or self._mutating or self._closing or not keys: return
        if getattr(self._library, "filesLocked", False):
            self._error = self._library.holdReason or _FILES_HELD
            self._status = ""
            self.changed.emit()
            return
        # A '비슷함' photo goes only alone, compared with the photo its group keeps. Picked with its
        # check box and sent like a copy, it always stayed and nothing moved: one picked alone opens
        # the comparison, several picked alone are compared one after another (_begin_series). Mixed
        # with copies, the copies go and the confirmation says the '비슷함' ones stay.
        keys = list(keys)
        alike = getattr(self._library, "alikeKeys", None)
        alike = alike(keys) if callable(alike) else []
        if alike and len(alike) == len(keys):
            if len(keys) == 1:
                self.prepareAlikeDelete(keys[0])
            else:
                self._begin_series(keys)
            return
        self._mutating = True
        self._stop.clear()
        self._error = ""
        self._status = "휴지통으로 이동할 파일을 확인합니다"
        self._enqueue("prepare_delete", tuple(keys))

    @Slot(str)
    def prepareAlikeDelete(self, key):
        """One '비슷함' photo of the duplicate view, to be compared with the photo its group keeps."""
        if self.locked or self._mutating or self._closing or not key: return
        if getattr(self._library, "filesLocked", False):
            self._error = self._library.holdReason or _FILES_HELD
            self._status = ""
            self.changed.emit()
            return
        self._mutating = True
        self._stop.clear()
        self._error = ""
        self._status = "남길 사진과 비교할 준비를 합니다"
        self._enqueue("prepare_alike", str(key))

    @Slot()
    def compareAlike(self):
        """Every '비슷함' photo the duplicate view has loaded, compared one after another."""
        if self.locked or self._mutating or self._closing: return
        if getattr(self._library, "filesLocked", False):
            self._error = self._library.holdReason or _FILES_HELD
            self._status = ""
            self.changed.emit()
            return
        loaded = getattr(self._library, "loadedAlikeKeys", None)
        keys = list(loaded()) if callable(loaded) else []
        if keys:
            self.prepareDelete(keys)
            return
        self._error = ""
        self._status = "비교할 ‘비슷함’ 사진이 없습니다."
        self.changed.emit()

    def _begin_series(self, keys):
        """Compare several '비슷함' photos one after another.

        Each one is still shown beside the photo its group keeps and still moves
        alone, after its own confirmation (confirmDelete); keepAlike leaves it
        and cancelDelete ends the round. A move makes the list read itself
        again under new keys, so the next photo is looked up again once the
        list has settled (_next_alike). A photo that cannot be compared or that
        stayed at the move is counted and the round goes on.
        """
        self._series = {"waiting": deque(keys), "total": len(keys), "position": 0, "moved": 0, "kept": 0,
                        "refused": 0, "reason": "", "working": False, "stopping": False, "since": None}
        self._mutating = True
        self._stop.clear()
        self._error = ""
        self._next_alike()

    def _next_alike(self):
        """Make the next photo of the round ready, once the list has been read again."""
        series = self._series
        if series is None or self._closing:
            self._series_timer.stop()
            return
        settled = getattr(self._library, "listSettled", None)
        if callable(settled) and not settled():
            if series["since"] is None:
                series["since"] = time.monotonic()
                self._series_timer.start()
                self.changed.emit()
            elif time.monotonic() - series["since"] > self._settle_limit:
                self._end_series(_LIST_SLOW)
            return
        self._series_timer.stop()
        series["since"] = None
        present = getattr(self._library, "presentKey", None)
        while series["waiting"]:
            if self.locked or getattr(self._library, "filesLocked", False):
                self._end_series(getattr(self._library, "holdReason", "") or _FILES_HELD)
                return
            key = series["waiting"].popleft()
            series["position"] += 1
            key = present(key) if callable(present) else key
            if not key:
                series["refused"] += 1
                series["reason"] = _NOT_LISTED
                continue
            self._status = f"남길 사진과 비교할 준비를 합니다 · {series['position']:,}/{series['total']:,}"
            series["working"] = True
            self._enqueue("prepare_alike", str(key))
            return
        self._end_series()

    def _end_series(self, reason=""):
        """The round is over: say what became of its photos, with the reason one of them stayed."""
        series, self._series = self._series, None
        self._series_timer.stop()
        self._delete = None
        self._mutating = False
        text = f"‘비슷함’ {series['total']:,}장 중 휴지통 이동 {series['moved']:,}장"
        if series["kept"]:
            text += f" · 그대로 둔 사진 {series['kept']:,}장"
        if series["refused"]:
            text += f" · 보내지 못한 사진 {series['refused']:,}장"
        left = series["total"] - series["moved"] - series["kept"] - series["refused"]
        if left:
            text += f" · 비교하지 않은 사진 {left:,}장"
        reason = reason or series["reason"]
        if left == series["total"] and not reason:
            # Stopped at the first photo: nothing happened, as when one comparison is cancelled.
            text = "파일을 유지했습니다"
        self._error, self._status = (text + "\n" + reason, "") if reason else ("", text)
        self.changed.emit()

    @Slot()
    def keepAlike(self):
        """The compared photo stays where it is; in a round, on to the next one."""
        if self._delete is None: return
        if self._series is None:
            self.cancelDelete()
            return
        self._delete = None
        self._series["kept"] += 1
        self._next_alike()

    @Slot()
    def cancelDelete(self):
        if self._series is not None:
            # "Stop" in a round: what is left stays as it is. A check or a move already under way
            # is let finish first, so its result is counted.
            if self._delete is not None or not self._series["working"]:
                self._end_series()
            else:
                self._series["stopping"] = True
                self._stop.set()
                self._status = "휴지통 이동을 중단하는 중입니다"
                self.changed.emit()
            return
        if self._delete is not None:
            self._delete = None
            self._mutating = False
            self._status = "파일을 유지했습니다"
            self.changed.emit()

    @Slot(bool)
    def confirmDelete(self, keep_deleted):
        manifest, self._delete = self._delete, None
        if manifest is None: return
        if self.locked or manifest["generation"] != self._library._generation:
            if self._series is not None:
                self._end_series("계정이나 목록이 바뀌었습니다. 파일을 다시 선택해 주세요.")
                return
            self._mutating = False
            self._error = "계정이나 목록이 바뀌었습니다. 파일을 다시 선택해 주세요."
            self.changed.emit()
            return
        self._stop.clear()
        self._status = "Windows 휴지통으로 이동합니다"
        if self._series is not None:
            self._series["working"] = True
        self._enqueue("delete", (manifest, bool(keep_deleted)))

    @Slot()
    def stop(self):
        if self._delete is not None or self._series is not None:
            self.cancelDelete()
            return
        self._stop.set()
        self._status = "휴지통 이동을 중단하는 중입니다"
        self.changed.emit()

    def _enqueue(self, kind, payload):
        with self._condition:
            self._pending.append((kind, self._generation, payload))
            self._condition.notify()
        self.changed.emit()

    def _work(self):
        # Libraries whose records copy (in the media folder) and catalog backup wait to be written.
        # A deletion used to write both itself: two copies of the whole catalog for every photo
        # put away, and in a synced folder an upload of it each time. They are written once,
        # after the last deletion has been quiet for a while, and before the application ends.
        unsettled = {}
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closing or self._pending,
                                         timeout=_SETTLE_AFTER if unsettled else None)
                closing = self._closing
                job = None if closing or not self._pending else self._pending.popleft()
            if job is None:
                if unsettled:
                    from .deletion import settle_records
                    for location in unsettled.values():
                        settle_records(location)
                    unsettled.clear()
                if closing: return
                continue
            kind, generation, payload = job
            try:
                if generation != self._generation:
                    self._delivered.emit((kind, generation, {}, "계정이나 목록이 바뀌었습니다."))
                    continue
                if kind == "prepare_delete":
                    result = self._library.deletionManifest(payload)
                    if self._stop.is_set(): result = {"rows": [], "cancelled": True}
                elif kind == "prepare_alike":
                    result = self._library.alikeManifest(payload)
                    if self._stop.is_set(): result = {"rows": [], "cancelled": True}
                else:
                    manifest, keep = payload
                    rows = _moving_rows(manifest["rows"])
                    left = len(manifest["rows"]) - len(rows)
                    if left:
                        manifest = dict(manifest, rows=rows)
                    result = self._recycle(manifest, keep, generation)
                    if left:
                        result["message"] += f"\n‘비슷한 사진도 검사’로 묶인 ‘비슷함’ 사진 {left:,}장은 그대로 두었습니다."
                    if result.get("unsettled"):
                        location = manifest["location"]
                        unsettled[str(getattr(location, "record_dir", location))] = location
                    result = dict(result, keys=_recycled_keys(manifest["rows"], result.get("paths")),
                                  alike=bool(manifest.get("alike")))
                self._delivered.emit((kind, generation, result, ""))
            except (ManifestError, RecyclingError) as exc:
                fallback = ("사진을 비교하지 못했습니다." if kind == "prepare_alike"
                            else "작업을 마치지 못했습니다. 계정·폴더·파일 상태를 확인해 주세요.")
                self._delivered.emit((kind, generation, {}, str(exc) or fallback))
            except Exception:
                self._delivered.emit((kind, generation, {}, "작업을 마치지 못했습니다. 계정·폴더·파일 상태를 확인해 주세요."))

    def _recycle(self, manifest, keep_deleted, generation):
        """Move the confirmed files (on the worker). The 폴더 정리 tab replaces this with its own checks."""
        from .deletion import run_deletion

        return run_deletion(manifest["location"], manifest["rows"], keep_deleted, self._stop,
                            lambda event: self._delivered.emit(("progress", generation, event, "")),
                            settle=False)

    @Slot(object)
    def _accept(self, event):
        kind, generation, value, error = event
        if self._closing: return
        if generation != self._generation:
            if kind != "progress":
                self._delete = None
                self._mutating = False
                self._error = "계정이나 목록이 바뀌었습니다. 작업 결과를 다시 확인해 주세요."
                self.changed.emit()
            return
        series = self._series
        if kind == "progress":
            self._status = str(value.get("message", ""))
        elif series is not None:
            self._accept_in_series(series, kind, value, error)
            return
        elif kind in ("prepare_delete", "prepare_alike"):
            self._error = error
            if self._stop.is_set() or value.get("cancelled"):
                self._mutating = False
                self._status = "파일 이동을 취소했습니다"
            elif error or not _moving_rows(value.get("rows") or ()):
                self._mutating = False
                # A refused comparison says why in the error; "nothing to move" would read as a result.
                self._status = "" if kind == "prepare_alike" and error else "이동할 파일이 없습니다"
            else:
                self._delete = value
                self._status = ("남길 사진과 비교해 주세요" if kind == "prepare_alike"
                                else "휴지통으로 이동할지 확인해 주세요")
                self.deleteConfirmationRequested.emit()
        else:
            self._mutating = False
            self._error = error
            self._status = str(value.get("message") or ("작업을 마쳤습니다" if not error else ""))
            if not error and value.get("alike") and value.get("protected"):
                # The one compared photo stayed: what the person asked for did not happen, and why
                # reads as an error, not as a result.
                self._error, self._status = self._status, ""
            # A failed or unprocessed file may have changed on disk, so only a
            # clean result removes single tiles; anything else reloads the list.
            keys = value.get("keys")
            clean = (not error and not value.get("failed") and not value.get("cancelled")
                     and not value.get("protected"))
            self._recycled_keys = list(keys) if clean and isinstance(keys, (list, tuple)) else None
            self.libraryChanged.emit()
        self.changed.emit()

    def _accept_in_series(self, series, kind, value, error):
        """A check or a move of the round came back (see _begin_series)."""
        series["working"] = False
        stopped = self._stop.is_set() or series["stopping"]
        if kind == "prepare_alike":
            if stopped or value.get("cancelled"):
                self._end_series()
            elif error or not value.get("rows"):
                # This photo cannot be compared (the photo kept is gone, the file changed): the
                # reason is told when the round ends, and the next photo is shown now.
                series["refused"] += 1
                series["reason"] = error or "사진을 비교하지 못했습니다."
                self._next_alike()
            else:
                self._delete = value
                self._error = ""
                self._status = f"남길 사진과 비교해 주세요 · {series['position']:,}/{series['total']:,}"
                self.deleteConfirmationRequested.emit()
                self.changed.emit()
            return
        message = str(value.get("message") or "")
        if not error and value.get("recycled"):
            series["moved"] += 1
        elif error or value.get("protected") or value.get("failed"):
            # The photo stayed: the lines after the counts say why.
            series["refused"] += 1
            series["reason"] = error or message.partition("\n")[2] or message
        keys = value.get("keys")
        clean = (not error and not value.get("failed") and not value.get("cancelled")
                 and not value.get("protected"))
        self._recycled_keys = list(keys) if clean and isinstance(keys, (list, tuple)) else None
        # The application reads the list again here; the next photo waits for that (_next_alike).
        self.libraryChanged.emit()
        if self._series is not series:
            return
        if error or stopped or value.get("cancelled"):
            # A move that failed altogether would fail for the next photo as well.
            self._end_series()
            return
        self._status = "다음 사진을 준비합니다"
        self._next_alike()

    @Slot()
    def shutdown(self):
        if self._closing:
            return
        self._closing = True
        self._series = None
        self._series_timer.stop()
        self._stop.set()
        with self._condition:
            self._pending.clear()
            self._condition.notify_all()
        self._shutdown_timer.start()

    def _poll_shutdown(self):
        if not self._closing or self._shutdown_complete:
            return
        if not self._worker.is_alive():
            self._shutdown_timer.stop()
            self._shutdown_complete = True
            self._worker.join(timeout=0)
            self.shutdownFinished.emit()
