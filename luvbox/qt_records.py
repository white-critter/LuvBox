"""Off-thread lists of past runs and of media a save could not store.

Failed and size-limited media come from a small ledger in the app data folder.
Media the user chose not to save again is read from that account's catalog, which
keeps the choice when the ledger row is deleted, trimmed, or left behind a folder
move. Forgetting a failure row does not clear a catalog skip. Releasing a skip
clears only that choice and leaves saved files and catalog rows in place. A third
view lists media whose saved file is gone (the gallery's "파일 없음" tiles): they
can be downloaded again or excluded, which takes them out of the gallery. A retry
is handed to the application, which starts the same guarded save the downloader
already uses for chosen media.
"""

from collections import deque
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from threading import Condition, Lock, Thread
import uuid

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Property, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtQuick import QQuickImageProvider

from . import thumbcache, unsaved
from .core import RETRY_LIMIT
from .history import HistoryError, HistoryStore, archive_key
from .protection import AccountGuard, ProtectionError
from .qt_library import _ReadOnlyHistory
from .recovery import backup_catalog
from .run_history import run_page
from .storage import MigrationError, OutputGuard, publish_snapshot, resolve_storage
from .user_errors import safe_ui_error


_STATUS = {"finished": ("완료", "ok"), "stopped": ("중단", "muted"), "error": ("실패", "error"),
           "interrupted": ("결과 확인 필요", "warn"), "partial": ("일부 완료", "warn"),
           "limited": ("이전 버전 수량 제한", "muted"), "cancelled": ("취소", "muted"),
           "running": ("실행 중", "muted"), "busy": ("다른 작업 중이라 건너뜀", "muted")}
_ORIGIN = {"manual": "수동", "scheduled": "자동", "legacy": "이전 기록"}
_MEDIA = {"photo": "사진", "video": "영상", "animated_gif": "GIF"}
# A file that was saved and is no longer in the folder. It is not a ledger reason: the catalog knows it.
MISSING = "missing"
_REASON = {unsaved.FAILED: "저장 실패", unsaved.SIZE: "용량 제한", unsaved.EXCLUDED: "직접 제외",
           MISSING: "파일 없음"}
# The three views: media the app could not store, media the person excluded, and saved files that are gone.
_KINDS = {"unsaved": (unsaved.FAILED, unsaved.SIZE), "excluded": (unsaved.EXCLUDED,), "missing": (MISSING,)}
_UNSAVED_PAGE = 100
_MISSING_DETAIL = "저장한 파일이 폴더에 없습니다. 앱 밖에서 지웠거나 옮긴 것으로 보입니다."
_CATALOG_ERROR = "기록을 읽지 못했습니다. 저장 폴더와 기록 폴더를 확인해 주세요."
# A finished run's message repeats a standard summary; strip only that prefix so
# any appended warning (cooldown, unsaved count, review note) remains visible.
_ROUTINE_MESSAGE = (
    "X가 보여 주는 좋아요 목록을 모두 확인했습니다. 삭제된 게시물이나 X가 더는 보여 주지 않는 오래된 좋아요는 빠질 수 있습니다.",
    "X가 보여 주는 좋아요 목록을 모두 확인했습니다. 삭제된 게시물은 빠질 수 있습니다.",
    "X가 보여 주는 좋아요 목록을 모두 확인했습니다.",
    "새 좋아요 확인을 마쳤습니다.",
    "새 Like 확인을 마쳤습니다.",
)


def display_time(value):
    if not value:
        return ""
    text = str(value).strip().replace("T", " ")
    if len(text) >= 16 and text[4:5] == "-" and text[7:8] == "-" and text[10:11] == " ":
        return text[:16]
    return text


def size_text(size):
    if not size:
        return ""
    mebibytes = size / 1048576
    return f"{mebibytes / 1024:.1f}GB" if mebibytes >= 1024 else f"{mebibytes:.0f}MB" if mebibytes >= 10 else f"{mebibytes:.1f}MB"


def duration_text(seconds):
    if not seconds:
        return ""
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}분 {rest}초" if minutes else f"{rest}초"


class UnsavedModel(QAbstractListModel):
    """The open unsaved-media list for the tile view; rows are appended as it scrolls.

    A plain list given to QML rebuilds the whole grid, and loses its place, on every
    change. Here a new page only adds rows, and picking a tile changes that tile.
    """

    FIELDS = ("token", "author", "reason", "reasonLabel", "mediaType", "info", "posted", "detail", "seen",
              "canRetry", "hint", "preview")
    _FIRST = Qt.ItemDataRole.UserRole + 1
    PickedRole = _FIRST + len(FIELDS)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._picked = set()

    def roleNames(self):
        names = {self._FIRST + index: name.encode() for index, name in enumerate(self.FIELDS)}
        names[self.PickedRole] = b"picked"
        return names

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        row = self._rows[index.row()]
        if role == self.PickedRole:
            return row["token"] in self._picked
        field = role - self._FIRST
        return row[self.FIELDS[field]] if 0 <= field < len(self.FIELDS) else None

    def replace(self, rows):
        self.beginResetModel()
        self._rows = list(rows)
        self._picked &= {row["token"] for row in self._rows}
        self.endResetModel()

    def append(self, rows):
        rows = list(rows)
        if rows:
            self.beginInsertRows(QModelIndex(), len(self._rows), len(self._rows) + len(rows) - 1)
            self._rows.extend(rows)
            self.endInsertRows()

    def pick(self, tokens):
        """Which tiles are picked now; only the tiles that changed are told."""
        tokens = set(tokens)
        changed = tokens ^ self._picked
        self._picked = tokens
        if changed:
            for number, row in enumerate(self._rows):
                if row["token"] in changed:
                    index = self.index(number, 0)
                    self.dataChanged.emit(index, index, [self.PickedRole])


# As many tiles as one retry can carry (core.RETRY_LIMIT).
MAX_PICKED = RETRY_LIMIT
# The name the page's tiles ask their pictures under: image://unsavedpreview/<tile>.
PREVIEW_PROVIDER = "unsavedpreview"


def _preview_key(row):
    try:
        return thumbcache.identity(row.get("tweet_id"), row.get("num"), row.get("media_type"))
    except (TypeError, ValueError):
        return None


class PreviewShelf:
    """Which kept preview belongs to which tile. The list writes it; Qt's image thread reads it."""

    def __init__(self):
        self._lock = Lock()
        self._account, self._known = "", {}

    def replace(self, account, entries):
        with self._lock:
            self._account, self._known = account, dict(entries)

    def add(self, entries):
        with self._lock:
            self._known.update(entries)

    def lookup(self, token):
        with self._lock:
            key = self._known.get(token)
            return (self._account, key) if key is not None else None

    def __len__(self):
        with self._lock:
            return len(self._known)


class UnsavedPreviewProvider(QQuickImageProvider):
    """Pictures for the tiles of the unsaved-media page, read when a tile is shown.

    The rows of the list carry no picture, so a list of any length costs the same.
    Only the preview cache on this PC is read, for tiles the list itself named; the
    picture is decoded here and handed to Qt as pixels. The QML engine it is given
    to owns it.
    """

    def __init__(self, shelf):
        super().__init__(QQuickImageProvider.ImageType.Image,
                         QQuickImageProvider.Flag.ForceAsynchronousImageLoading)
        self._shelf = shelf

    def requestImage(self, identifier, size, requestedSize):
        image = QImage()
        try:
            found = self._shelf.lookup(identifier.partition("?")[0])
            picture = thumbcache.recall(*found) if found else None
            if picture is not None:
                pixels = picture.tobytes("raw", "RGBA")
                image = QImage(pixels, picture.width, picture.height, picture.width * 4,
                               QImage.Format.Format_RGBA8888).copy()
        except Exception:
            image = QImage()
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


class RecordsController(QObject):
    changed = Signal()
    # Count refreshes also emit changed. The open page, including its preview
    # images, is replaced only when that page itself changes.
    unsavedRowsChanged = Signal()
    # Which tiles of the open page are chosen; cleared when the page changes.
    unsavedSelectionChanged = Signal()
    # What the gallery lists changed (media excluded, or an exclusion released).
    catalogChanged = Signal()
    retryRequested = Signal(object)
    shutdownFinished = Signal()
    _delivered = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._context = ("", "", False)
        self._generation = 0
        self._limit_mb = 0
        self._closing = False
        self._active = set()
        self._run_rows, self._run_tokens = [], {}
        self._run_total = self._run_page = self._run_pages = 0
        self._run_busy, self._run_error, self._run_note = False, "", ""
        self._run_serial = self._unsaved_serial = self._retry_serial = 0
        self._unsaved_view, self._unsaved_page = "unsaved", 0
        self._unsaved_loading = None
        self._unsaved_rows, self._unsaved_tokens = [], {}
        self._unsaved_total = self._unsaved_pages = 0
        self._retryable_total = None
        self._retryable_limit = None
        self._unsaved_busy, self._unsaved_error, self._unsaved_status = False, "", ""
        self._unsaved_mutating = False
        self._retry_busy = False
        self._shutdown_complete = False
        self._missing_snapshot = None
        # A manual round belongs to one library and view. These keys have
        # not been handed to a save yet. Failed earlier keys cannot starve them.
        self._retry_rounds = {}
        self._counts = {reason: 0 for reason in unsaved.REASONS}
        self._missing_count = 0
        self._unsaved_selected = set()
        self._unsaved_anchor = ""        # the tile a Shift+click measures its range from
        self._unsaved_band = None        # the selection a drag started from, while it lasts
        self._unsaved_band_rect = None
        self._unsaved_model = UnsavedModel(self)
        self._previews = PreviewShelf()
        self._condition = Condition()
        self._pending = deque()
        self._delivered.connect(self._accept, Qt.ConnectionType.QueuedConnection)
        self._worker = Thread(target=self._work, name="LuvBox records", daemon=True)
        self._worker.start()
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(50)
        self._shutdown_timer.timeout.connect(self._poll_shutdown)

    @Property("QVariantList", notify=changed)
    def runRows(self): return self._run_rows
    @Property(int, notify=changed)
    def runTotal(self): return self._run_total
    @Property(int, notify=changed)
    def runPage(self): return self._run_page
    @Property(int, notify=changed)
    def runPages(self): return self._run_pages
    @Property(bool, notify=changed)
    def runBusy(self): return self._run_busy
    @Property(str, notify=changed)
    def runError(self): return self._run_error
    @Property(str, notify=changed)
    def runNote(self): return self._run_note

    @Property("QVariantList", notify=unsavedRowsChanged)
    def unsavedRows(self): return self._unsaved_rows
    @Property(QObject, constant=True)
    def unsavedModel(self):
        """The same rows for the tile view, which adds to them as it scrolls."""
        return self._unsaved_model
    @Property(bool, notify=changed)
    def unsavedMore(self):
        """There are rows beyond the ones loaded so far."""
        return self._unsaved_page + 1 < self._unsaved_pages
    @Property(int, notify=changed)
    def unsavedTotal(self): return self._unsaved_total
    @Property(int, notify=changed)
    def unsavedPage(self): return self._unsaved_page
    @Property(int, notify=changed)
    def unsavedPages(self): return self._unsaved_pages
    @Property(str, notify=changed)
    def unsavedView(self): return self._unsaved_view
    @Property(bool, notify=changed)
    def unsavedBusy(self): return self._unsaved_busy
    @Property(bool, notify=changed)
    def unsavedMutating(self): return self._unsaved_mutating or self._retry_busy
    @Property(str, notify=changed)
    def unsavedError(self): return self._unsaved_error
    @Property(str, notify=changed)
    def unsavedStatus(self): return self._unsaved_status
    @Property(int, notify=changed)
    def unsavedCount(self):
        """Media the app could not store: the number worth a person's attention."""
        return self._counts[unsaved.FAILED] + self._counts[unsaved.SIZE]
    @Property(int, notify=changed)
    def excludedCount(self): return self._counts[unsaved.EXCLUDED]
    @Property(int, notify=changed)
    def missingCount(self):
        """Saved files that are gone: the gallery's "파일 없음" tiles."""
        return self._missing_count
    @Property(int, notify=changed)
    def attentionCount(self):
        return self.unsavedCount + self.missingCount

    @Property(int, constant=True)
    def retryLimit(self):
        return RETRY_LIMIT

    @Property(int, notify=changed)
    def retryRemaining(self):
        return len(self._retry_rounds.get(self._unsaved_view, ()))

    @Slot()
    def resetRetryRound(self):
        if not self._retry_busy and self._retry_rounds.pop(self._unsaved_view, None):
            self._unsaved_status = ""
            self.changed.emit()

    @Property(int, notify=unsavedSelectionChanged)
    def unsavedSelectedCount(self): return len(self._unsaved_selected)
    @Property(int, notify=unsavedSelectionChanged)
    def selectedRetryableCount(self):
        return sum(1 for key in self._unsaved_selected
                   if key in self._unsaved_tokens and self._can_retry(self._unsaved_tokens[key]))
    @Property("QVariantList", notify=unsavedSelectionChanged)
    def unsavedSelection(self): return sorted(self._unsaved_selected)
    @Property(int, notify=changed)
    def retryableCount(self):
        if self._unsaved_view == "excluded":
            return self._counts[unsaved.EXCLUDED]
        if self._unsaved_view == "missing":
            return self._missing_count
        visible = sum(1 for row in self._unsaved_tokens.values() if self._can_retry(row))
        if (self._unsaved_pages <= 1 or self._retryable_total is None
                or self._retryable_limit != self._limit_mb):
            return visible
        return self._retryable_total

    # -- context -------------------------------------------------------------------------

    def setLibrary(self, account, output_dir, separate_accounts):
        context = (account, output_dir, bool(separate_accounts))
        if context == self._context or self._closing:
            return
        with self._condition:
            self._generation += 1
            self._context = context
        self._retry_serial += 1
        self._retry_rounds.clear()
        self._unsaved_loading = None
        self._counts = {reason: 0 for reason in unsaved.REASONS}
        self._missing_count = 0
        self._empty_unsaved()
        self._unsaved_total = self._unsaved_pages = self._unsaved_page = 0
        self._run_rows, self._run_tokens = [], {}
        self._run_total = self._run_page = self._run_pages = 0
        self._run_busy = self._unsaved_busy = self._unsaved_mutating = self._retry_busy = False
        self._unsaved_status = self._unsaved_error = self._run_error = self._run_note = ""
        self._retryable_total = None
        self._retryable_limit = None
        self.refresh()
        self.changed.emit()

    def setVideoLimit(self, megabytes):
        """The current size limit decides which size-limited media a retry could now store."""
        megabytes = megabytes if type(megabytes) is int and megabytes >= 0 else 0
        if megabytes != self._limit_mb:
            self._limit_mb = megabytes
            self._retryable_total = None
            self._retry_serial += 1
            self._retry_busy = False
            self._rebuild_unsaved()
            self.unsavedSelectionChanged.emit()
            if self._unsaved_pages > 1:
                # Everything loaded so far, not the last part alone.
                self._load_unsaved(self._unsaved_page, "through")
            self.changed.emit()

    @Slot(str, bool)
    def setActive(self, section, active):
        """A dialog is open: keep its list current after a save or a retry."""
        (self._active.add if active else self._active.discard)(section)
        if active:
            self._unsaved_status = ""
        elif section == "unsaved" and self._retry_busy:
            self._retry_serial += 1
            self._retry_busy = False
            self.changed.emit()
        if active and section == "runs":
            self.loadRuns(0)
        elif active and section == "unsaved":
            # Opened again: the list starts at its top, not where an earlier visit left it.
            target = (self._generation, self._unsaved_view, 0, "replace")
            if self._unsaved_busy and self._unsaved_loading == target:
                return
            if self._unsaved_rows:
                self._empty_unsaved()
            self.loadUnsaved(0)

    @Slot()
    def refreshRuns(self):
        if not self._closing and "runs" in self._active:
            self.loadRuns(self._run_page)

    @Slot()
    def refreshUnsaved(self):
        """A deliberate new check dismisses the outcome of the previous action."""
        if self._closing or self.unsavedMutating or self._unsaved_busy:
            return
        self._unsaved_status = ""
        self.refresh()

    @Slot()
    def refresh(self):
        if self._closing:
            return
        # One count is enough however often this is asked while one waits: counting the lost
        # files looks at every saved file, and a finished save asks three times in a row.
        # Pair exactly this refresh with its list read, not a later refresh.
        paired = "unsaved" in self._active and self._unsaved_view == "missing"
        self._enqueue("counts", self._unsaved_serial + 1 if paired else None, replace=True)
        if "runs" in self._active:
            self.loadRuns(self._run_page)
        if "unsaved" in self._active:
            self._load_unsaved(self._unsaved_page, "through")

    # -- run history ---------------------------------------------------------------------

    @Slot(int)
    def loadRuns(self, page):
        if self._closing:
            return
        self._run_serial += 1
        self._run_busy = True
        self._run_error = ""
        self._enqueue("runs", (max(0, int(page)), self._run_serial), replace=True)
        self.changed.emit()

    @Slot(str)
    def openLog(self, token):
        row = self._run_tokens.get(token)
        if not row or not row.get("log"):
            return
        from .scheduled import log_directory
        try:
            path = Path(row["log"])
            root = log_directory().resolve()
            if (path.is_symlink() or path.parent.resolve() != root or path.suffix != ".log"
                    or not path.name.startswith("scheduled-") or not path.is_file()):
                raise OSError
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise OSError
        except (OSError, ValueError):
            self._run_error = "상세 기록 파일을 열지 못했습니다."
            self.changed.emit()

    # -- unsaved media -------------------------------------------------------------------

    @Slot(int)
    def loadUnsaved(self, page):
        """Show one page in place of what is shown."""
        self._load_unsaved(page, "replace")

    @Slot()
    def loadMoreUnsaved(self):
        """The view reached the end of what is loaded: add the next page under it."""
        if not self._unsaved_busy and self._unsaved_page + 1 < self._unsaved_pages:
            self._load_unsaved(self._unsaved_page + 1, "append")

    def _load_unsaved(self, page, mode):
        # mode: "replace" shows that page alone, "append" adds it, "through" reloads every page up to it.
        if self._closing:
            return
        self._unsaved_serial += 1
        target_page = max(0, int(page))
        self._unsaved_loading = (self._generation, self._unsaved_view, target_page, mode)
        self._unsaved_busy = True
        self._unsaved_error = ""
        self._retryable_total = None
        self._enqueue("unsaved", (self._unsaved_view, target_page, self._unsaved_serial,
                                  self._limit_mb, mode, self._retry_rounds.get(self._unsaved_view)), replace=True)
        self.changed.emit()

    def preview_provider(self):
        """A picture source for the page's tiles, for a QML engine to take under PREVIEW_PROVIDER."""
        return UnsavedPreviewProvider(self._previews)

    def _empty_unsaved(self):
        """Show nothing until the next list arrives: no tile of another list stays on screen."""
        self._unsaved_rows, self._unsaved_tokens = [], {}
        self._unsaved_page = self._unsaved_pages = 0
        self._clear_selection()
        self._previews.replace("", {})
        self._unsaved_model.replace([])
        self.unsavedRowsChanged.emit()

    @Slot(str)
    def setUnsavedView(self, view):
        if view in _KINDS and view != self._unsaved_view:
            self._unsaved_view, self._unsaved_status = view, ""
            self._unsaved_total = self._unsaved_page = self._unsaved_pages = 0
            self._retry_serial += 1
            self._retry_busy = False
            self._empty_unsaved()
            self.loadUnsaved(0)

    @Slot(str)
    def openSource(self, token):
        row = self._unsaved_tokens.get(token)
        source = f"https://x.com/i/web/status/{row['tweet_id']}" if row else ""
        if re.fullmatch(r"https://x\.com/i/web/status/[0-9]{1,20}", source):
            if not QDesktopServices.openUrl(QUrl(source)):
                self._unsaved_error = "원문을 열지 못했습니다. 브라우저 설정을 확인해 주세요."
                self.changed.emit()

    def _mutate_unsaved(self, kind, payload):
        if self._closing or self.unsavedMutating:
            return
        self._unsaved_mutating = True
        self._unsaved_status = ""
        self._enqueue(kind, payload)
        self.changed.emit()

    @Slot(str)
    def dismiss(self, token):
        """Forget one failure or size-limit note. A catalog skip is not a note."""
        row = self._unsaved_tokens.get(token)
        if row and row.get("reason") in (unsaved.FAILED, unsaved.SIZE):
            self._mutate_unsaved("dismiss", ([(row["tweet_id"], row["num"], row["media_type"])], None))

    @Slot()
    def dismissAll(self):
        """Clear the failure list only. Excluded media stays recoverable."""
        if self._unsaved_view != "unsaved":
            return
        self._mutate_unsaved("dismiss", (None, _KINDS[self._unsaved_view]))

    @Slot(str)
    def release(self, token):
        """Let one excluded item be saved again. The catalog row and files stay."""
        row = self._unsaved_tokens.get(token)
        if row and row.get("reason") == unsaved.EXCLUDED:
            self._mutate_unsaved("release", [(row["tweet_id"], row["num"], row["media_type"])])

    @Slot()
    def releaseAll(self):
        if self._unsaved_view != "excluded":
            return
        self._mutate_unsaved("release", None)

    @Slot(str)
    def exclude(self, token):
        """Take one missing file out of the gallery and stop downloading it again. Its record stays."""
        row = self._unsaved_tokens.get(token)
        if row and row.get("reason") == MISSING:
            self._mutate_unsaved("exclude", [(row["tweet_id"], row["num"], row["media_type"])])

    @Slot()
    def excludeAll(self):
        if self._unsaved_view != "missing":
            return
        self._mutate_unsaved("exclude", None)

    # -- the chosen tiles of the open page ---------------------------------------------

    def _set_selection(self, tokens):
        tokens = set(tokens)
        if tokens != self._unsaved_selected:
            self._unsaved_selected = tokens
            self._unsaved_model.pick(tokens)
            self.unsavedSelectionChanged.emit()

    def _clear_selection(self):
        self._unsaved_anchor = ""
        self._unsaved_band = self._unsaved_band_rect = None
        self._set_selection(())

    def _pick_within_limit(self, tokens, base):
        """Selection = base plus these tiles in the order shown, up to what one retry can carry."""
        chosen = set(base)
        room = max(0, MAX_PICKED - len(chosen))
        new = [token for token in tokens if token not in chosen]
        chosen.update(new[:room])
        self._set_selection(chosen)
        if len(new) > room:
            self._unsaved_status = f"한 번에 최대 {MAX_PICKED:,}개를 고를 수 있습니다."
            self.changed.emit()

    def _chosen(self):
        """Rows of the chosen tiles, in the order shown."""
        return [row for token, row in self._unsaved_tokens.items() if token in self._unsaved_selected]

    @Slot(str)
    def toggleUnsavedSelected(self, token):
        if token not in self._unsaved_tokens:
            return
        if token in self._unsaved_selected:
            self._set_selection(self._unsaved_selected - {token})
        else:
            self._pick_within_limit([token], self._unsaved_selected)
        self._unsaved_anchor = token

    @Slot(str)
    def selectUnsavedRangeTo(self, token):
        """Shift+click: add every loaded tile from the last clicked one to this one."""
        order = list(self._unsaved_tokens)
        if token not in self._unsaved_tokens:
            return
        anchor = self._unsaved_anchor if self._unsaved_anchor in self._unsaved_tokens else token
        first, last = sorted((order.index(anchor), order.index(token)))
        self._pick_within_limit(order[first:last + 1], self._unsaved_selected)

    @Slot(bool)
    def beginUnsavedBand(self, additive):
        """A drag starts; with Ctrl or Shift held what was picked stays."""
        self._unsaved_band = set(self._unsaved_selected) if additive else set()
        self._unsaved_band_rect = None

    @Slot(int, int, int, int, int)
    def unsavedBandSelect(self, row_first, row_last, column_first, column_last, columns):
        """Pick the tiles a dragged rectangle touches, given as grid rows and columns."""
        if self._unsaved_band is None or columns < 1:
            return
        rect = (row_first, row_last, column_first, column_last, columns)
        if rect == self._unsaved_band_rect:
            return
        self._unsaved_band_rect = rect
        order = list(self._unsaved_tokens)
        touched = []
        for row in range(max(0, row_first), max(0, row_last) + 1):
            start = row * columns
            if start >= len(order):
                break
            for column in range(max(0, column_first), min(columns - 1, column_last) + 1):
                if start + column < len(order):
                    touched.append(order[start + column])
        self._pick_within_limit(touched, self._unsaved_band)

    @Slot()
    def endUnsavedBand(self):
        if self._unsaved_band is None:
            return
        self._unsaved_band = self._unsaved_band_rect = None
        picked = [token for token in self._unsaved_tokens if token in self._unsaved_selected]
        self._unsaved_anchor = picked[-1] if picked else ""

    @Slot()
    def selectUnsavedPage(self):
        """Every tile loaded so far (Ctrl+A)."""
        self._pick_within_limit(list(self._unsaved_tokens), ())

    @Slot()
    def invertUnsavedSelection(self):
        if self._closing or self.unsavedMutating:
            return
        if len(self._unsaved_tokens) - len(self._unsaved_selected) > MAX_PICKED:
            self._unsaved_status = f"선택을 반전하면 {MAX_PICKED:,}개가 넘습니다. 선택은 그대로 두었습니다."
            self.changed.emit()
            return
        self._unsaved_anchor = ""
        self._unsaved_band = self._unsaved_band_rect = None
        self._pick_within_limit([key for key in self._unsaved_tokens if key not in self._unsaved_selected], ())

    @Slot()
    def clearUnsavedSelection(self):
        self._clear_selection()

    @Slot()
    def retrySelected(self):
        self._retry_rows(self._chosen())

    def _retry_rows(self, rows):
        if self._closing or self.unsavedMutating:
            return
        selected = tuple((row["tweet_id"], row["num"], row["media_type"]) for row in rows if self._can_retry(row))
        if selected and self._unsaved_view == "missing":
            self._request_retry(selected)
            return
        keys = tuple(archive_key(*identity) for identity in selected)
        if keys:
            self.retryRequested.emit(keys)
        else:
            self._unsaved_status = "고른 것 가운데 다시 저장할 수 있는 미디어가 없습니다."
            self.changed.emit()

    @Slot()
    def settleSelected(self):
        """The view's own way to put the chosen away: forget the note, release the exclusion, or exclude."""
        items = [(row["tweet_id"], row["num"], row["media_type"]) for row in self._chosen()]
        if not items:
            return
        if self._unsaved_view == "excluded":
            self._mutate_unsaved("release", items)
        elif self._unsaved_view == "missing":
            self._mutate_unsaved("exclude", items)
        else:
            self._mutate_unsaved("dismiss", (items, None))

    @Slot(str)
    def retry(self, token):
        row = self._unsaved_tokens.get(token)
        if row and self._can_retry(row):
            self._retry_rows([row])

    @Slot()
    def retryAll(self):
        """One bounded group per explicit action, including rows beyond the visible page."""
        self._request_retry(None)

    def _request_retry(self, selected):
        if self._closing or self.unsavedMutating:
            return
        self._retry_serial += 1
        self._retry_busy = True
        self._unsaved_status = ""
        self._enqueue("retry_keys", (self._unsaved_view, self._limit_mb, self._retry_serial,
                                     "unsaved" in self._active, self._retry_rounds.get(self._unsaved_view),
                                     selected), replace=True)
        self.changed.emit()

    def _can_retry(self, row, limit_mb=None):
        limit = self._limit_mb if limit_mb is None else limit_mb
        # A size-limited file only fits after the limit was raised since it was skipped.
        if row["reason"] != unsaved.SIZE or limit == 0:
            return True
        size_bytes = row.get("size_bytes") or 0
        return (row["limit_mb"] > 0 and limit > row["limit_mb"]
                and (size_bytes == 0 or size_bytes <= limit * 1024 * 1024))

    def _rebuild_unsaved(self):
        self._unsaved_rows = [self._unsaved_row(token, row) for token, row in self._unsaved_tokens.items()]
        self._unsaved_model.replace(self._unsaved_rows)
        self.unsavedRowsChanged.emit()

    def _unsaved_row(self, token, row):
        media = _MEDIA.get(row["media_type"], "미디어")
        dimensions = f"{row['width']}×{row['height']}" if row["width"] and row["height"] else ""
        info = " · ".join(part for part in (media, dimensions, duration_text(row["duration"]),
                                            ("약 " + size_text(row["size_bytes"])) if row["size_bytes"] else "") if part)
        can_retry = self._can_retry(row)
        hint = ""
        if row["reason"] == MISSING:
            pass
        elif not can_retry:
            hint = "설정 › 고급에서 크기 제한을 올린 뒤 다시 저장할 수 있습니다."
        elif row["attempts"] > 1:
            hint = f"{row['attempts']}번째 시도까지 저장하지 못했습니다."
        # The tile asks for its picture when it is shown; the row only says there is one.
        preview = f"image://{PREVIEW_PROVIDER}/{token}" if row.get("preview") is True else ""
        return dict(token=token, author=("@" + row["author"]) if row["author"] else "작성자 미확인",
                    reason=row["reason"], reasonLabel=_REASON.get(row["reason"], ""), mediaType=row["media_type"],
                    info=info, posted=(row["posted_at"] or "")[:10], detail=row["detail"],
                    seen=display_time(row["last_seen"]), canRetry=can_retry, hint=hint, preview=preview)

    # -- worker --------------------------------------------------------------------------

    def _enqueue(self, kind, payload, *, replace=False):
        if self._closing:
            return
        with self._condition:
            if replace:
                self._pending = deque(item for item in self._pending if item[0] != kind)
            item = (kind, self._generation, payload)
            prioritized = kind in {"runs", "dismiss", "release", "exclude", "retry_keys"} or (
                kind == "unsaved" and payload[4] == "append")
            if prioritized:
                # Run history, user actions, and cached appends run before background full-library counts.
                front = [entry for entry in self._pending if entry[0] != "counts"]
                back = [entry for entry in self._pending if entry[0] == "counts"]
                self._pending = deque([*front, item, *back])
            else:
                self._pending.append(item)
            self._condition.notify()

    def _work(self):
        paired_serial = None
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closing or self._pending)
                if self._closing:
                    return
                kind, generation, payload = self._pending.popleft()
                context = self._context
            if generation != self._generation:
                continue
            account, output_dir, separate = context
            try:
                if kind == "runs":
                    page, serial = payload
                    paths = None
                    if account and output_dir:
                        try:
                            paths = resolve_storage(output_dir, account, separate)
                        except (OSError, ValueError):
                            paths = None
                    result = dict(run_page(paths, page), serial=serial)
                elif kind == "unsaved":
                    view, page, serial, limit_mb, mode = payload[:5]
                    round_keys = payload[5] if len(payload) > 5 else None
                    if view != "missing" or mode == "replace":
                        self._missing_snapshot = None

                    def read(number, read_mode=mode):
                        if view == "excluded":
                            return self._excluded_page(account, output_dir, separate, number)
                        if view == "missing":
                            return self._missing_page(account, output_dir, separate, number,
                                                      mode=read_mode, generation=generation)
                        return unsaved.page(account, output_dir, _KINDS[view], number, _UNSAVED_PAGE)

                    if mode == "through" and view == "missing":
                        found = self._missing_page(account, output_dir, separate, page,
                                                   through=True, mode="paired" if paired_serial == serial else "through",
                                                   generation=generation)
                    else:
                        found = read(0 if mode == "through" else page)
                        if mode == "append" and found.get("page", 0) < page:
                            # Fewer pages remain than requested; reload through the clamped page
                            # instead of appending duplicate trailing rows.
                            target_page = max(0, int(found.get("page", 0)))
                            mode = "through"
                            if target_page > 0:
                                if view == "missing":
                                    found = self._missing_page(account, output_dir, separate, target_page,
                                                               through=True, mode="through", generation=generation)
                                else:
                                    found = read(0, "through")
                                    for number in range(1, target_page + 1):
                                        following = read(number, "through")
                                        found["rows"] = list(found["rows"]) + list(following["rows"])
                                        found["page"] = following.get("page", number)
                        elif mode == "through":
                            # Everything that was on screen, read again after a change.
                            for number in range(1, min(page, found.get("pages", 0) - 1) + 1):
                                following = read(number)
                                found["rows"] = list(found["rows"]) + list(following["rows"])
                                found["page"] = following.get("page", number)
                    result = dict(found, serial=serial, view=view, mode=mode)
                    if view == "unsaved" and result.get("pages", 0) > 1:
                        result.update(retryable_total=unsaved.retryable_count(account, output_dir, limit_mb),
                                      retryable_limit=limit_mb)
                    if round_keys and mode != "append":
                        if view == "missing" and self._missing_snapshot:
                            current = (item["archive_key"] for item in self._missing_snapshot[1])
                        else:
                            current = self._retry_keys(account, output_dir, separate, view, limit_mb)
                        result["round"] = (round_keys, round_keys.intersection(current))
                    self._attach_previews(account, result)
                elif kind == "counts":
                    self._missing_snapshot = None
                    result = unsaved.counts(account, output_dir) if account else {}
                    result[unsaved.EXCLUDED] = self._excluded_total(account, output_dir, separate)
                    paired_serial = payload
                    if paired_serial is not None:
                        result[MISSING] = self._missing_page(account, output_dir, separate, 0,
                                                             generation=generation)["total"]
                    else:
                        result[MISSING] = self._missing_total(account, output_dir, separate)
                elif kind == "dismiss":
                    self._missing_snapshot = None
                    items, kinds = payload
                    unsaved.remove(account, output_dir, items, kinds)
                    result = {}
                elif kind == "release":
                    self._missing_snapshot = None
                    result = {"released": self._release_excluded(account, output_dir, separate, payload)}
                elif kind == "exclude":
                    self._missing_snapshot = None
                    result = {"excluded": self._exclude_missing(account, output_dir, separate, payload)}
                else:
                    if isinstance(payload, tuple) and len(payload) >= 4:
                        view, limit_mb, retry_serial, was_active = payload[:4]
                    else:
                        view, limit_mb = payload if isinstance(payload, tuple) else (payload, 0)
                        retry_serial, was_active = None, False
                    round_keys, selected = payload[4:6] if isinstance(payload, tuple) and len(payload) >= 6 else (None, None)
                    keys = self._retry_keys(account, output_dir, separate, view, limit_mb, selected=selected)
                    if round_keys and selected is None:
                        keys = tuple(key for key in keys if key in round_keys)
                    result = {"keys": keys[:RETRY_LIMIT], "was_active": was_active}
                    if selected is None:
                        result["remaining"] = frozenset(keys[RETRY_LIMIT:])
                    if retry_serial is not None:
                        result["serial"] = retry_serial
                error = ""
            except (ProtectionError, HistoryError) as exc:
                result, error = {}, safe_ui_error(exc, _CATALOG_ERROR)
            except Exception:
                result, error = {}, ("목록을 읽지 못했습니다. LuvBox 기록 폴더의 권한을 확인해 주세요."
                                     if kind in {"runs", "unsaved", "counts"} else
                                     "저장하지 못한 미디어 목록을 갱신하지 못했습니다.")
            # Errors belong to the request too. An older failed read must not
            # clear the busy state or replace an error for a newer page/view.
            if kind == "runs":
                result["serial"] = payload[1]
            elif kind == "unsaved":
                result["serial"] = payload[2]
            elif kind == "retry_keys" and isinstance(payload, tuple) and len(payload) >= 3:
                result["serial"] = payload[2]
            self._delivered.emit((kind, generation, result, error))

    def _storage(self, account, output_dir, separate):
        if not account or not output_dir:
            return None
        return resolve_storage(output_dir, account, separate)

    def _excluded_total(self, account, output_dir, separate):
        """How many catalog skips this account still has. A missing catalog is zero."""
        try:
            paths = self._storage(account, output_dir, separate)
        except (OSError, ValueError):
            raise HistoryError("제외 기록을 읽지 못했습니다. 저장 폴더와 기록 폴더를 확인해 주세요.") from None
        if paths is None or not (paths.record_dir / ".luvbox-history.sqlite3").is_file():
            return 0
        with closing(_ReadOnlyHistory(paths)) as store:
            return store.excluded_media(page=0, page_size=1)["total"]

    def _attach_previews(self, account, result):
        """Mark the rows that have a preview in this PC's cache. Nothing is read or downloaded here."""
        rows = result.get("rows") or []
        kept = thumbcache.kept(account, [(row.get("tweet_id"), row.get("num"), row.get("media_type"))
                                         for row in rows])
        for row in rows:
            row["preview"] = _preview_key(row) in kept

    def _excluded_page(self, account, output_dir, separate, page):
        try:
            paths = self._storage(account, output_dir, separate)
        except (OSError, ValueError):
            raise HistoryError("제외 기록을 읽지 못했습니다. 저장 폴더와 기록 폴더를 확인해 주세요.") from None
        if paths is None or not (paths.record_dir / ".luvbox-history.sqlite3").is_file():
            return {"rows": [], "total": 0, "page": 0, "pages": 0, "page_size": _UNSAVED_PAGE}
        with closing(_ReadOnlyHistory(paths)) as store:
            found = store.excluded_media(page=page, page_size=_UNSAVED_PAGE)
        rows = [dict(tweet_id=row["tweet_id"], num=row["num"], media_type=row["media_type"],
                     reason=unsaved.EXCLUDED, author=row["author"], posted_at=row["posted_at"],
                     width=0, height=0, duration=0, size_bytes=0, limit_mb=0, detail=row["detail"],
                     attempts=1, first_seen=row["updated_at"], last_seen=row["updated_at"])
                for row in found["rows"]]
        found["rows"] = rows
        return found

    def _catalog(self, account, output_dir, separate):
        """Storage of this library when it has a catalog, else None."""
        try:
            paths = self._storage(account, output_dir, separate)
        except (OSError, ValueError):
            raise HistoryError(_CATALOG_ERROR) from None
        if paths is None or not (paths.record_dir / ".luvbox-history.sqlite3").is_file():
            return None
        return paths

    def _missing_total(self, account, output_dir, separate):
        paths = self._catalog(account, output_dir, separate)
        if paths is None:
            return 0
        with closing(_ReadOnlyHistory(paths)) as store:
            return store.lost_count() if hasattr(store, "lost_count") else 0

    def _missing_page(self, account, output_dir, separate, page, *, through=False, mode="replace", generation=None):
        paths = self._catalog(account, output_dir, separate)
        if paths is None:
            return {"rows": [], "total": 0, "page": 0, "pages": 0, "page_size": _UNSAVED_PAGE}
        cache_key = (generation, account, output_dir, separate)
        cached = self._missing_snapshot if mode in {"append", "paired"} and generation is not None else None
        items = None
        if cached is not None and cached[0] == cache_key:
            items = cached[1]
        else:
            with closing(_ReadOnlyHistory(paths)) as store:
                if hasattr(store, "_lost_items") and type(store).lost_media is HistoryStore.lost_media:
                    items = store._lost_items()
                    if generation is not None:
                        self._missing_snapshot = (cache_key, items)
                else:
                    found = store.lost_media(page=page, page_size=_UNSAVED_PAGE, through=through)
        if items is not None:
            total = len(items)
            pages = (total + _UNSAVED_PAGE - 1) // _UNSAVED_PAGE if total else 0
            page = min(page, max(0, pages - 1))
            start = 0 if through else page * _UNSAVED_PAGE
            end = (page + 1) * _UNSAVED_PAGE
            found = {"rows": items[start:end], "total": total, "page": page, "pages": pages,
                     "page_size": _UNSAVED_PAGE}
        found["rows"] = [dict(tweet_id=row["tweet_id"], num=row["num"], media_type=row["media_type"],
                              reason=MISSING, author=row["author"], posted_at=row["posted_at"],
                              width=0, height=0, duration=0, size_bytes=0, limit_mb=0, detail=_MISSING_DETAIL,
                              attempts=1, first_seen=row["saved_at"] or "", last_seen=row["saved_at"] or "")
                         for row in found["rows"]]
        return found

    def _finish_catalog_edit(self, paths):
        try:
            backup_catalog(paths.record_dir, paths.account)
        except (OSError, sqlite3.Error, ValueError):
            pass
        if paths.output_dir.is_dir():
            try:
                publish_snapshot(paths)
            except (MigrationError, OSError, sqlite3.Error, ValueError):
                pass

    def _exclude_missing(self, account, output_dir, separate, items):
        paths = self._catalog(account, output_dir, separate)
        if paths is None:
            return 0
        guard = AccountGuard(paths.account, sleep=lambda *_: None)
        guard.acquire(respect_cooldown=False)
        try:
            output_guard = OutputGuard(paths.output_dir)
            output_guard.acquire()
            try:
                store = HistoryStore.for_storage(paths, protected=True, create_media=False)
                try:
                    excluded = store.exclude_lost(items)
                finally:
                    store.close()
                if excluded:
                    self._finish_catalog_edit(paths)
                return excluded
            finally:
                output_guard.close()
        finally:
            guard.close()

    def _release_excluded(self, account, output_dir, separate, items):
        paths = self._storage(account, output_dir, separate)
        if paths is None or not (paths.record_dir / ".luvbox-history.sqlite3").is_file():
            return 0
        guard = AccountGuard(paths.account, sleep=lambda *_: None)
        guard.acquire(respect_cooldown=False)
        try:
            output_guard = OutputGuard(paths.output_dir)
            output_guard.acquire()
            try:
                store = HistoryStore.for_storage(paths, protected=True, create_media=False)
                try:
                    released = store.release_excluded(items)
                finally:
                    store.close()
                if released:
                    self._finish_catalog_edit(paths)
            finally:
                output_guard.close()
        finally:
            guard.close()
        if released:
            # The ledger copy is not the choice. Dropping it cannot hide the
            # catalog row, and after a release that row is no longer a skip.
            unsaved.remove(account, output_dir, items=items, kinds=(unsaved.EXCLUDED,) if items is None else None)
        return released

    def _retry_keys(self, account, output_dir, separate, view, limit_mb=0, *, selected=None):
        if view in ("excluded", "missing"):
            paths = self._storage(account, output_dir, separate)
            if paths is None or not (paths.record_dir / ".luvbox-history.sqlite3").is_file():
                return ()
            with closing(_ReadOnlyHistory(paths)) as store:
                if view == "excluded":
                    return tuple(archive_key(*identity) for identity in store._excluded_identities())
                if selected is not None:
                    return tuple(archive_key(*identity) for identity in store._lost_targets(selected))
                return tuple(item["archive_key"] for item in store._lost_items())
        keys = []
        page = 0
        while len(keys) < RETRY_LIMIT:
            found = unsaved.page(account, output_dir, _KINDS[view], page, 200)
            for row in found["rows"]:
                if self._can_retry(row, limit_mb):
                    keys.append(archive_key(row["tweet_id"], row["num"], row["media_type"]))
            page += 1
            if page >= found["pages"]:
                break
        return tuple(keys[:RETRY_LIMIT])

    @Slot(object)
    def _accept(self, event):
        kind, generation, result, error = event
        if self._closing:
            return
        if generation != self._generation:
            return
        if kind == "runs":
            if result.get("serial", self._run_serial) != self._run_serial:
                return
            self._run_busy = False
            self._run_error = error
            if not error:
                self._run_tokens = {}
                self._run_rows = [self._run_row(row) for row in result.get("rows", [])]
                self._run_total, self._run_page, self._run_pages = (
                    result.get("total", 0), result.get("page", 0), result.get("pages", 0))
                self._run_note = ("이전 버전에서 저장한 기록은 읽지 못해 표시하지 않았습니다."
                                  if result.get("legacy_unreadable") else "")
        elif kind == "unsaved":
            if result.get("serial", self._unsaved_serial) != self._unsaved_serial:
                return
            self._unsaved_busy = False
            self._unsaved_loading = None
            self._unsaved_error = error
            if not error and result.get("view") == self._unsaved_view:
                fresh = {uuid.uuid4().hex: row for row in result.get("rows", [])}
                pictures = {token: _preview_key(row) for token, row in fresh.items()
                            if row.get("preview") is True and _preview_key(row) is not None}
                if result.get("mode") == "append":
                    # Under what is shown: the tiles above keep their place and what was picked.
                    self._previews.add(pictures)
                    self._unsaved_tokens.update(fresh)
                    added = [self._unsaved_row(token, row) for token, row in fresh.items()]
                    self._unsaved_rows = self._unsaved_rows + added
                    self._unsaved_model.append(added)
                    self.unsavedRowsChanged.emit()
                else:
                    self._previews.replace(self._context[0], pictures)
                    self._unsaved_tokens = fresh
                    self._clear_selection()
                    self._rebuild_unsaved()
                self._unsaved_total, self._unsaved_page, self._unsaved_pages = (
                    result.get("total", 0), result.get("page", 0), result.get("pages", 0))
                if self._unsaved_view == "missing":
                    self._missing_count = self._unsaved_total
                if "round" in result:
                    old, still_pending = result["round"]
                    if self._retry_rounds.get(self._unsaved_view) is old:
                        self._retry_rounds[self._unsaved_view] = still_pending
                self._retryable_total = result.get("retryable_total")
                self._retryable_limit = result.get("retryable_limit")
        elif kind == "counts":
            if error:
                self._unsaved_error = error
            elif result:
                self._counts = {reason: result.get(reason, 0) for reason in unsaved.REASONS}
                self._missing_count = result.get(MISSING, 0)
        elif kind == "dismiss":
            self._unsaved_mutating = False
            self._unsaved_error = error
            self._unsaved_status = "" if error else "목록에서 지웠습니다. 저장된 파일에는 영향이 없습니다."
            if not error:
                # Reading the list again clears the error line: after a failure nothing was
                # removed, and the person has to see why.
                self.refresh()
        elif kind == "release":
            self._unsaved_mutating = False
            self._unsaved_error = error
            if error:
                self._unsaved_status = ""
            elif result.get("released"):
                self._unsaved_status = "제외를 해제했습니다. 다음 저장에서 다시 받으며, 저장된 파일은 그대로입니다."
            else:
                self._unsaved_status = "해제할 제외 항목이 없습니다."
            if not error:
                self.refresh()
                if result.get("released"):
                    self.catalogChanged.emit()
        elif kind == "exclude":
            self._unsaved_mutating = False
            self._unsaved_error = error
            count = result.get("excluded", 0)
            if error:
                self._unsaved_status = ""
            elif count:
                self._unsaved_status = (f"{count:,}개를 갤러리에서 뺐습니다. 다시 받지 않으며, "
                                        "‘직접 제외’에서 되돌릴 수 있습니다.")
            else:
                self._unsaved_status = "뺄 항목이 없습니다. 파일이 다시 생겼을 수 있습니다."
            if not error:
                self.refresh()
                if count:
                    self.catalogChanged.emit()
        elif kind == "retry_keys":
            if result.get("serial", self._retry_serial) != self._retry_serial:
                return
            self._retry_busy = False
            self._unsaved_error = error
            if not error:
                if result.get("was_active") and "unsaved" not in self._active:
                    self.changed.emit()
                    return
                if "remaining" in result:
                    self._retry_rounds[self._unsaved_view] = result["remaining"]
                if result["keys"]:
                    self.retryRequested.emit(result["keys"])
                else:
                    self._unsaved_status = "다시 저장할 수 있는 미디어가 없습니다."
        self.changed.emit()

    def _run_row(self, row):
        token = uuid.uuid4().hex
        self._run_tokens[token] = row
        label, tone = _STATUS.get(row.get("status"), (str(row.get("status", "")), "muted"))
        counts = [f"저장 {row.get('saved', 0):,}개", f"이미 저장됨 {row.get('skipped', 0):,}개"]
        missed = row.get("size_skipped", 0) + row.get("failed_media", 0)
        if missed:
            counts.append(f"저장 못 함 {missed:,}개")
        message = str(row.get("message") or "")
        if row.get("status") == "finished":
            stripped = message.strip()
            for prefix in _ROUTINE_MESSAGE:
                if stripped == prefix or stripped.startswith(prefix + " "):
                    message = stripped[len(prefix):].lstrip()
                    break
        return dict(token=token, status=label, tone=tone, origin=_ORIGIN.get(row.get("origin"), ""),
                    when=display_time(row.get("started_at") or row.get("finished_at")),
                    account=("@" + row["account"]) if row.get("account") else "계정 미확인",
                    summary=" · ".join(counts), message=message, hasLog=bool(row.get("log")))

    # -- shutdown ------------------------------------------------------------------------

    @Slot()
    def shutdown(self):
        if self._closing:
            return
        self._closing = True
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
