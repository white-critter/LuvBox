"""Read-only Qt library browsing with off-thread catalog and file access."""

from collections import deque
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
import os
from pathlib import Path
import re
import subprocess
from threading import Condition, Event, Thread
import webbrowser

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Property, Qt, QTimer, QUrl, Signal, Slot

from .app_settings import current_search
from .history import HistoryStore, ReadOnlyHistory, page_cursor
from .preview import Thumbnail, thumbnail
from .qt_gallery import GalleryModel, SafeThumbnailProvider
from .recycling import file_signature
from .storage import records_root, resolve_storage, saved_media_missing
from .thumbcache import cloud_only
from .user_errors import UserFacingError, UserRuntimeError, safe_ui_error


def _safe_ui_error(exc, fallback="작업 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요."):
    return safe_ui_error(exc, fallback)


_KEY = re.compile(r"g([0-9]+)_(author|date|flat)_([0-9]{1,20})_([0-9]{1,5})_(photo|video|animated_gif)\Z")
_ORDERS = {"saved", "posted", "posted_oldest", "liked"}
_KINDS = {"all", "photo", "video", "animated_gif"}
_MEDIA_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4"}
_DRIVE_MISSING = "파일을 열 수 없습니다. 저장 드라이브를 연결해 주세요."
_FILE_MISSING = "파일이 없습니다. 저장 위치를 확인해 주세요."
_CLOUD_ONLY = "이 파일은 클라우드에만 있습니다. 탐색기에서 받은 뒤 다시 열 수 있습니다."
_POSTED = re.compile(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d)")
MAX_SELECTION = 2000
_EXCLUSIVE_KIND = {"scan_duplicates": "duplicates", "sync_folder": "folder"}
_EXCLUSIVE_ACTIONS = frozenset(_EXCLUSIVE_KIND)
_EXCLUSIVE_BUSY = {
    "duplicates": "중복 검사가 끝난 뒤 다시 실행할 수 있습니다.",
    "folder": "폴더를 다 읽은 뒤 다시 실행할 수 있습니다.",
}
_HOLD_REASON = {
    "duplicates": "중복 검사가 끝난 뒤 사본 선택과 휴지통 이동을 할 수 있습니다.",
    "folder": "폴더를 다 읽은 뒤 휴지통 이동을 할 수 있습니다.",
}
_CATALOG_MOVED = "저장 폴더가 바뀌어 작업을 멈췄습니다. 이미 처리한 내용은 유지됩니다."
_FAVORITE_ERROR = "즐겨찾기를 저장하지 못했습니다. 잠시 뒤 다시 시도해 주세요."
_DISTINCT_ERROR = "중복 아님 표시를 저장하지 못했습니다. 목록을 새로고침한 뒤 다시 시도해 주세요."
_STATISTICS_ERROR = "통계를 불러오지 못했습니다. 저장 폴더를 확인해 주세요."


class ManifestError(UserFacingError, ValueError):
    """Safe user-facing rejection from building a deletion or alike manifest."""


def _thumbnail_workers():
    """Thumbnail decoders for the gallery: two, or up to four on a PC with cores to spare.

    Decoding releases the interpreter lock, so a screen of tiles fills almost
    in proportion. Half the logical cores are left for the UI, playback and a
    running save.
    """
    return max(2, min(4, (os.cpu_count() or 2) // 2))


def _posted(value, *, time=False):
    """'2026-10-01' (or with its Korean-time hour) from a stored post time."""
    match = _POSTED.match(value) if isinstance(value, str) else None
    if match is None:
        return ""
    return f"{match[1]} {match[2]}" if time else match[1]


def _format_size(size_bytes: int | None) -> str:
    if size_bytes is None or size_bytes <= 0:
        return ""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _mark_copies(rows, identity_of, groups, copies, path_of, rule):
    """Share the two possible keeper lists within a group, never a file check.

    For a whole group the first member always stays. Other chosen originals
    can back an exact copy too: the worker checks which files actually remain
    and re-reads the bytes just before each individual move.
    """
    chosen = {identity_of(row) for row in rows}
    plan = {}
    spared = set()
    for members in groups.values():
        if not members:
            continue
        first = members[0]
        if all(member in chosen for member in members):
            spared.add(first)
        staying, for_copies = [], []
        for member in members:
            stays = member not in chosen or member in spared
            if stays or member not in copies:
                path = path_of(member)
                if path:
                    for_copies.append(str(path))
                    if stays:
                        staying.append(str(path))
        for member in members:
            if member in chosen and member not in spared:
                is_copy = member in copies
                plan[member] = (for_copies if is_copy else staying, member != first and not is_copy, member == first)

    marked = []
    for row in rows:
        member = identity_of(row)
        if member in spared:
            continue
        keepers, near, first = plan.get(member, ([], False, False))
        marked.append(dict(row, _copy_keepers=keepers, _copy_rule=rule or "exact",
                           _copy_near=near, _copy_first=first))
    return marked, len(spared)


class _ReadOnlyHistory(ReadOnlyHistory):
    _photo_selection = None

    def restrict_photos(self, request):
        """A private, read-only gallery connection for exactly one receipt."""
        from . import save_results
        library = save_results.scope(request.account, request.output_dir, request.separate_accounts)
        self._photo_selection = save_results.photo_filter(self._db, library, request.receipt)

    def _filter_clause(self, *args, **kwargs):
        where, params = super()._filter_clause(*args, **kwargs)
        if self._photo_selection is not None:
            clause, extra = self._photo_selection
            where += (" AND " if where else " WHERE ") + clause
            params = (*params, *extra)
        return where, params

    @staticmethod
    def _records_root():
        return records_root()


@dataclass(frozen=True)
class _Request:
    generation: int
    account: str
    output_dir: str
    separate_accounts: bool
    query: str = ""
    media_type: str = "all"
    order: str = "saved"
    author: str = ""
    date_field: str = "posted"
    date_from: str = ""
    date_to: str = ""
    favorite_only: bool = False
    duplicate_only: bool = False
    receipt: int = 0

    def location(self):
        return resolve_storage(self.output_dir, self.account, self.separate_accounts)


class LibraryRepository:
    def __init__(self):
        self._condition = Condition()
        self._request = None
        self._epoch = 0
        self._served = {}
        self._cursor = None
        self._cursor_offset = 0
        self._known_total = 0
        self._scan_note = ""
        self._dup_synced_changes = False
        self._duplicate_cancel = Event()
        self.provider = None

    def configure(self, request):
        with self._condition:
            if self._catalog_moved(self._request, request):
                self._epoch += 1
            self._request = request
            self._served.clear()
            self._cursor = None
            self._cursor_offset = 0
            self._known_total = 0

    @staticmethod
    def _catalog_moved(previous, request):
        if previous is None or request is None:
            return True
        return (previous.account != request.account or previous.output_dir != request.output_dir
                or previous.separate_accounts != request.separate_accounts)

    def catalog_epoch(self):
        with self._condition:
            return self._epoch

    def same_catalog(self, epoch):
        with self._condition:
            return self._request is not None and self._epoch == epoch

    def current(self, generation=None):
        with self._condition:
            request = self._request
            return request if request is not None and (generation is None or request.generation == generation) else None

    def _catalog_request(self, generation, epoch=None):
        """The open catalog. An epoch keeps a folder-wide job across filter reloads."""
        if epoch is None:
            return self.current(generation)
        with self._condition:
            return self._request if self._epoch == epoch else None

    def cancel_duplicate_scan(self):
        self._duplicate_cancel.set()

    def read(self, token, offset, limit):
        request = self.current()
        if request is None or token != str(request.generation):
            return 0, []
        try:
            with closing(_ReadOnlyHistory(request.location())) as store:
                # Check each folder's links once per page, as a library rescan
                # does. The thumbnail provider checks each file again (link
                # and resolved path) before and after decoding it.
                store._folder_cache = {}
                if getattr(request, "receipt", 0):
                    store.restrict_photos(request)
                period = ((request.date_field, request.date_from, request.date_to)
                          if request.date_from or request.date_to else None)
                # Continue from the last row this view already accepted. An
                # OFFSET would slide when a save inserts newer rows, and the
                # next page would repeat keys until the gallery stopped.
                grouped = request.duplicate_only and hasattr(store, "duplicate_page")
                media_type = "all" if request.duplicate_only else request.media_type
                after = self._cursor if offset and offset == self._cursor_offset else None
                if grouped:
                    # Each group together, the photo to keep first. The chosen sort order and media type do not apply.
                    dup_kwargs = ({"count_total": False}
                                  if (after is not None and type(store).duplicate_page is HistoryStore.duplicate_page)
                                  else {})
                    page = store.duplicate_page(0 if after is not None else offset // limit, limit,
                                                media_type, request.query,
                                                period=period, author=request.author, after=after,
                                                favorite_only=request.favorite_only,
                                                **dup_kwargs)
                else:
                    page_kwargs = {"count_total": False} if (after is not None and type(store).record_page is HistoryStore.record_page) else {}
                    page = store.record_page(0 if after is not None else offset // limit, limit,
                                             media_type, request.query,
                                             order=request.order, author=request.author, include_deleted=False,
                                             period=period, after=after,
                                             favorite_only=request.favorite_only,
                                             duplicate_only=request.duplicate_only,
                                             **page_kwargs)
                idents = [
                    (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                    for row in page["rows"]
                ]
                favs = store.favorite_identities_among(idents) if idents else set()
                rows = []
                served = {}
                last = None
                for row in page["rows"]:
                    key = f"g{request.generation}_{row['folder_mode']}_{row['tweet_id']}_{row['num']}_{row['media_type']}"
                    if not _KEY.fullmatch(key):
                        raise ValueError("invalid media identity")
                    path, kind = self._locate(store, row)
                    stamp = None
                    if kind == "ready":
                        try:
                            info = path.stat()
                            stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
                        except OSError:
                            path, kind = None, "missing"
                    served[key] = (str(path) if kind == "ready" else "", stamp)
                    with self._condition:
                        if self._request is not request:
                            return 0, []
                        if kind == "ready":
                            self.provider.register(key, path)
                    author = row.get("author") or ""
                    # New file names already start with the author; the post
                    # date tells tiles apart, the name stays searchable.
                    detail = _posted(row.get("posted_at")) or row.get("filename") or row["tweet_id"]
                    caption = ("@" + author + " · " if author else "") + detail
                    if kind == "cloud":
                        caption += " · 클라우드에만 있음"
                    elif kind != "ready":
                        caption += " · 파일 없음"
                    is_fav = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]) in favs
                    entry = {"key": key, "caption": caption, "missing": kind != "ready", "favorite": is_fav}
                    if grouped:
                        size = stamp[2] if stamp is not None else row.get("filesize")
                        # copy: a photo before it in the group has its bytes. Others that are not
                        # kept are only alike (another size or quality) and are not offered as copies.
                        entry.update(group=int(row.get("cluster_id") or 0), keeper=row.get("cluster_rank") == 1,
                                     copy=bool(row.get("cluster_copy")),
                                     group_size=int(row.get("cluster_size") or 0), byte_count=size or 0, detail=_format_size(size))
                    rows.append(entry)
                    last = row
                if after is None and page["page"] * limit != offset:
                    return page["total"], []
                if after is not None and not rows:
                    # Nothing is left after the last shown row. Newer saves sit
                    # in front of this cursor; "새 사진 보기" loads them.
                    return offset, []
                with self._condition:
                    if self._request is not request:
                        return 0, []
                    for key, item in served.items():
                        self._served.setdefault(key, item)
                    if last is not None:
                        self._cursor = ((int(last["cluster_id"]), int(last["cluster_rank"]))
                                        if grouped else page_cursor(last, request.order))
                        self._cursor_offset = offset + len(rows)
                    if after is None:
                        self._known_total = int(page.get("total") or 0)
                    known_total = self._known_total
                if page.get("total") is not None:
                    total = int(page["total"])
                elif not page.get("has_more"):
                    total = offset + len(rows)
                else:
                    total = max(known_total, offset + len(rows) + 1)
                return total, rows
        except FileNotFoundError:
            return 0, []

    def authors(self, generation=None):
        request = self.current(generation)
        if request is None:
            return []
        try:
            with closing(_ReadOnlyHistory(request.location())) as store:
                return store.authors(include_deleted=False)
        except Exception:
            return []

    def favorite_count(self, generation):
        request = self.current(generation)
        if request is None:
            return 0
        with closing(_ReadOnlyHistory(request.location())) as store:
            return store.favorite_count()

    def duplicate_counts(self, generation=None):
        request = self.current(generation)
        if request is None:
            return 0
        try:
            with closing(_ReadOnlyHistory(request.location())) as store:
                stale = (hasattr(store, "duplicate_rule") and store.duplicate_rule() == ""
                         and store.has_duplicate_groups())
                if not stale:
                    return store.duplicate_counts() if hasattr(store, "duplicate_counts") else 0
            # 1.6.x grouped photos that only looked alike. Keep the identical files and drop the rest.
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                return store.regroup_exact_duplicates()
        except Exception:
            return 0

    def overview(self, generation=None):
        """Numbers for the statistics window.

        A library with no records yet is empty, not an error. Any other
        failure is raised so the window can say so instead of waiting forever.
        """
        request = self.current(generation)
        if request is None:
            return None
        try:
            with closing(_ReadOnlyHistory(request.location())) as store:
                ov = store.overview(verify_files=False, top=10, include_missing=False)
                st = ov.get("stats", {})
                dup_count = store.duplicate_counts() if hasattr(store, "duplicate_counts") else 0
                return {
                    "files": int(ov.get("files", 0)),
                    # Tweets that still have a file here, like the other cards.
                    "posts": int(ov.get("current_posts", ov.get("posts", 0))),
                    "bytes": int(ov.get("bytes", 0)),
                    "formatted_bytes": _format_size(ov.get("bytes", 0)) or "0 B",
                    "photo": int(ov.get("photo", 0)),
                    "video": int(ov.get("video", 0)),
                    "animated_gif": int(ov.get("animated_gif", 0)),
                    "duplicates": int(dup_count),
                    "authors": [{"author": str(row.get("author") or ""), "files": int(row.get("files") or 0)}
                                for row in st.get("authors", [])],
                    "monthly": [{"month": m[0], "count": m[1]} for m in st.get("months", {}).get("posted", [])],
                }
        except FileNotFoundError:
            return {"files": 0, "posts": 0, "bytes": 0, "formatted_bytes": "0 B", "photo": 0, "video": 0,
                    "animated_gif": 0, "duplicates": 0, "authors": [], "monthly": []}

    @staticmethod
    def _locate(store, row):
        """``(path, kind)`` where kind is ready, cloud, or missing.

        A cloud-only file is still in the folder. Reading it would download it,
        so the gallery refuses the bytes and says so instead of calling it deleted.
        """
        value = row.get("path")
        if not isinstance(value, str) or not value or not Path(value).is_absolute():
            return None, "missing"
        try:
            path = store._media_path(value)
            if path is None or not path.is_file():
                return None, "missing"
            if cloud_only(path):
                return path, "cloud"
        except (OSError, RuntimeError, ValueError):
            return None, "missing"
        return path, "ready"

    def _path(self, store, row):
        path, kind = self._locate(store, row)
        return path if kind == "ready" else None

    def _row(self, store, key, request):
        match = _KEY.fullmatch(key) if isinstance(key, str) else None
        if match is None or int(match[1]) != request.generation or not 1 <= int(match[4]) <= 10000:
            return None
        return store.media_record(match[2], {"tweet_id": match[3], "num": int(match[4]), "type": match[5]})

    def selected(self, key, generation):
        request = self.current(generation)
        if request is None:
            return None
        with closing(_ReadOnlyHistory(request.location())) as store:
            row = self._row(store, key, request)
            if row is None:
                return None
            content_row = None
            if store._has_table("tweets"):
                select_sql = "SELECT content FROM tweets WHERE tweet_id=?"
                content_row = store._db.execute(select_sql, (row["tweet_id"],)).fetchone()
            body_text = content_row[0] if content_row and isinstance(content_row[0], str) else ""
            path, kind = self._locate(store, row)
            if kind != "ready":
                path = None
            width = height = raw_width = raw_height = 0
            if path is not None and (row["media_type"] == "photo" or (
                    row["media_type"] == "animated_gif" and path.suffix.lower() == ".gif")):
                from .preview import gif_screen_size, photo_info

                try:
                    signature = file_signature(path)
                    if row["media_type"] == "photo":
                        dimensions = photo_info(path)
                        width, height = dimensions.get("pixel_width", 0), dimensions.get("pixel_height", 0)
                        raw_width, raw_height = dimensions.get("source_width", 0), dimensions.get("source_height", 0)
                    else:
                        width, height = gif_screen_size(path)
                        raw_width, raw_height = width, height
                    if file_signature(path) != signature or self._path(store, row) != path:
                        path = None
                        width = height = raw_width = raw_height = 0
                except OSError:
                    path = None
                    width = height = raw_width = raw_height = 0
            source = f"https://x.com/i/web/status/{row['tweet_id']}"
            meta_parts = []
            if row.get("filename"):
                meta_parts.append(row["filename"])
            posted_str = _posted(row.get("posted_at"), time=True)
            if posted_str:
                meta_parts.append(posted_str)
            if width and height:
                dim_str = f"{width}×{height}"
                if raw_width and raw_height and (raw_width, raw_height) != (width, height):
                    dim_str += f" (원본 {raw_width}×{raw_height})"
                meta_parts.append(dim_str)
            sz = None
            if path is not None:
                try:
                    sz = path.stat().st_size
                except OSError:
                    sz = row.get("filesize")
            else:
                sz = row.get("filesize")
            if sz is not None and sz > 0:
                meta_parts.append(_format_size(sz))
            info = " · ".join(meta_parts)
            if kind == "cloud":
                note = _CLOUD_ONLY
            elif path is None:
                note = absence_note(store.output_dir)
            else:
                note = ""
            is_fav = store.is_favorite(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
            return {"key": key, "author": row.get("author") or "",
                    "body": body_text,
                    "source": source, "path": str(path) if path is not None else "", "missing": path is None,
                    "missing_note": note,
                    "preview": QUrl.fromLocalFile(str(path)).toString() if path is not None else "",
                    "media_type": row["media_type"], "public_info": info,
                    "pixel_width": width, "pixel_height": height,
                    "source_width": raw_width, "source_height": raw_height,
                    "favorite": is_fav}

    def toggle_favorite(self, key, generation):
        """Return the committed state, or None when no change could be saved."""
        request = self.current(generation)
        if request is None:
            return None
        match = _KEY.fullmatch(key) if isinstance(key, str) else None
        if match is None or int(match[1]) != request.generation:
            return None
        try:
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                return store.toggle_favorite(match[2], match[3], int(match[4]), match[5])
        except Exception:
            return None

    def decode(self, path, size):
        # Only paths that read() checked against this request's catalog are
        # registered, and the provider rejects a link or a changed resolved
        # path before decoding. Reopening the catalog for every thumbnail
        # cost more than the decode itself.
        if self.current() is None:
            return Thumbnail(None, "")
        return thumbnail(path, size)

    def scan_duplicates(self, generation, progress_callback=None, epoch=None, near=False, compare_callback=None):
        """Find duplicate photos and store the groups.

        Identical files always count. With ``near`` a photo saved again at
        another size or quality counts too, after its pixels are compared.
        ``compare_callback(done, total)`` reports those comparisons.
        """
        request = self._catalog_request(generation, epoch)
        if request is None:
            return 0
        from .duplicates import DEFERRED_DHASH_SUFFIX, ScanCancelled, cluster_images, compute_image_hashes, image_signature

        def check_cancel():
            if self._duplicate_cancel.is_set():
                raise ScanCancelled("중복 검사를 중단했습니다.")
            if self._catalog_request(generation, epoch) is None:
                raise ScanCancelled(_CATALOG_MOVED)

        try:
            if saved_media_missing(request.location()):
                # Every photo would look deleted, and what earlier scans found be thrown away.
                raise FileNotFoundError("save folder")
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                store._folder_cache = {}
                cached = store.get_image_hashes(include_signatures=True)
                records = (store.photo_records_for_scan()
                           if hasattr(store, "photo_records_for_scan")
                           else store.records(limit=10000, media_type="photo", include_deleted=False))
                total_records = len(records)
                # Inspect the actual files first. An exact match requires equal byte lengths,
                # so a photo with a unique size can stay unopened until a copy appears.
                sizes = {}
                pending = []
                new_hashes = []
                stale_hashes = []
                active_hashes = {}
                active_paths = {}
                seen_files = set()
                # Versions up to 1.9.3 hashed every record, so a file with a
                # record per folder layout was stored twice and paired with itself.
                if hasattr(store, "forget_unlisted_hashes"):
                    store.forget_unlisted_hashes()
                if progress_callback:
                    progress_callback(0, total_records)
                for idx, rec in enumerate(records):
                    check_cancel()
                    if progress_callback and idx % 25 == 0:
                        progress_callback(idx // 2, total_records)
                    ident = (rec["folder_mode"], rec["tweet_id"], rec["num"], rec["media_type"])
                    path = self._path(store, rec)
                    if path is None or not path.is_file():
                        if ident in cached:
                            stale_hashes.append(ident)
                        continue
                    try:
                        signature = image_signature(path)
                        sz = int(signature.split(":")[2])
                    except OSError:
                        if ident in cached:
                            stale_hashes.append(ident)
                        continue
                    # The same file reached by another name (another spelling of
                    # its path, a hard link) is not a copy of itself. A file
                    # system that reports no file number cannot say.
                    volume, number = signature.split(":")[:2]
                    if number != "0":
                        if (volume, number) in seen_files:
                            if ident in cached:
                                stale_hashes.append(ident)
                            continue
                        seen_files.add((volume, number))
                    active_paths[ident] = path
                    sizes[sz] = sizes.get(sz, 0) + 1
                    cache_signature = signature if near else signature + DEFERRED_DHASH_SUFFIX
                    existing = cached.get(ident)
                    if existing and existing[3] in (signature, cache_signature) and (existing[1] or existing[2]):
                        active_hashes[ident] = existing
                        continue
                    pending.append((ident, sz, signature, cache_signature))

                for idx, (ident, sz, signature, cache_signature) in enumerate(pending):
                    check_cancel()
                    if progress_callback and idx % 25 == 0:
                        progress_callback(total_records - (len(pending) - idx + 1) // 2, total_records)
                    if not near and sizes[sz] == 1 and ident not in cached:
                        continue
                    path = active_paths[ident]
                    fhash, dh = compute_image_hashes(path, perceptual=near)
                    check_cancel()
                    try:
                        unchanged = image_signature(path) == signature
                    except OSError:
                        unchanged = False
                    if not unchanged or not (fhash or dh):
                        stale_hashes.append(ident)
                        continue
                    active_hashes[ident] = (sz, fhash, dh)
                    new_hashes.append((*ident, sz, fhash, dh, cache_signature))
                    if len(new_hashes) >= 100:
                        store.save_image_hashes(new_hashes)
                        new_hashes.clear()
                check_cancel()
                if stale_hashes:
                    store.delete_image_hashes(stale_hashes)
                if new_hashes:
                    store.save_image_hashes(new_hashes)
                favs = store.favorite_identities()
                items = [
                    {"key": f"g{generation}_{k[0]}_{k[1]}_{k[2]}_{k[3]}",
                     "ident": k, "filesize": v[0], "file_hash": v[1], "dhash": v[2],
                     "favorite": k in favs, "path": active_paths.get(k)}
                    for k, v in active_hashes.items()
                ]
                if progress_callback:
                    progress_callback(total_records, total_records)
                clusters = cluster_images(items, near=bool(near), check_cancel=check_cancel,
                                          progress=compare_callback)
                cluster_idents = [[x["ident"] for x in group] for group in clusters]
                check_cancel()
                store.save_clusters(cluster_idents, rule="near" if near else "exact", check_cancel=check_cancel)
                return store.duplicate_counts()
        except ScanCancelled:
            raise
        except Exception as exc:
            raise UserRuntimeError(
                "중복 검사를 끝내지 못했습니다. 저장 폴더를 확인한 뒤 다시 시도해 주세요."
            ) from exc

    def duplicate_copy_keys(self, generation):
        request = self.current(generation)
        if request is None:
            return []
        period = ((request.date_field, request.date_from, request.date_to)
                  if request.date_from or request.date_to else None)
        media_type = "all" if request.duplicate_only else request.media_type
        if getattr(request, "receipt", 0):
            media_type = "photo"  # avoid the unfiltered, whole-gallery fast path
        filtered = (media_type != "all" or bool(request.query) or period is not None
                    or bool(request.author) or request.favorite_only)
        try:
            with closing(_ReadOnlyHistory(request.location())) as store:
                if getattr(request, "receipt", 0):
                    store.restrict_photos(request)
                if hasattr(store, "duplicate_copy_identities"):
                    stored = (store.duplicate_copy_identities(
                                  media_type, request.query, period=period, author=request.author,
                                  favorite_only=request.favorite_only)
                              if filtered else store.duplicate_copy_identities())
                else:
                    stored = None
                if stored is not None:
                    return [f"g{generation}_{item[0]}_{item[1]}_{item[2]}_{item[3]}" for item in stored]
                from .duplicates import cluster_images
                hashes = store.get_image_hashes()
                favs = store.favorite_identities()
                allowed = None
                if filtered:
                    allowed = {
                        (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                        for row in store.records(
                            limit=10000, media_type=media_type, query=request.query,
                            order="saved", period=period, author=request.author, include_deleted=False,
                            favorite_only=request.favorite_only)
                    }
                items = [
                    {"key": f"g{generation}_{k[0]}_{k[1]}_{k[2]}_{k[3]}",
                     "ident": k, "filesize": v[0], "file_hash": v[1], "dhash": v[2],
                     "favorite": k in favs}
                    for k, v in hashes.items()
                ]
                clusters = cluster_images(items)
                copy_keys = []
                for group in clusters:
                    # As the stored groups offer them: only a file whose bytes a photo before it has.
                    seen = set()
                    for member in group:
                        digest = member["file_hash"]
                        if (digest and digest in seen and not member["favorite"]
                            and (allowed is None or member["ident"] in allowed)):
                            copy_keys.append(member["key"])
                        seen.add(digest)
                return copy_keys
        except FileNotFoundError:
            return []
        except Exception:
            return []

    def mark_group_distinct(self, key, generation):
        """The owner says the photos grouped with this one are not duplicates.

        Returns the files of that group (what ``undo_group_distinct`` takes), or
        None when nothing was changed.
        """
        request = self.current(generation)
        if request is None:
            return None
        match = _KEY.fullmatch(key) if isinstance(key, str) else None
        if match is None or int(match[1]) != request.generation:
            return None
        try:
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                return store.set_duplicate_group_distinct(match[2], match[3], int(match[4]), match[5])
        except Exception:
            return None

    def mark_photos_distinct(self, keys, generation):
        """The owner says these photos are no duplicates of the rest of their group.

        Returns the mark (what ``undo_photos_distinct`` takes), or None when
        nothing was changed: the photos are not of one group, or are all of it.
        """
        request = self.current(generation)
        if request is None or not keys:
            return None
        identities = []
        for key in keys:
            match = _KEY.fullmatch(key) if isinstance(key, str) else None
            if match is None or int(match[1]) != request.generation:
                return None
            identities.append((match[2], match[3], int(match[4]), match[5]))
        try:
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                return store.set_duplicate_photos_distinct(identities)
        except Exception:
            return None

    def undo_photos_distinct(self, mark, generation):
        request = self.current(generation)
        if request is None or not mark:
            return False
        try:
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                return bool(store.undo_duplicate_photos_distinct(mark))
        except Exception:
            return False

    def undo_group_distinct(self, members, generation):
        request = self.current(generation)
        if request is None or not members:
            return False
        try:
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                return bool(store.undo_duplicates_distinct(members))
        except Exception:
            return False

    def clear_distinct(self, generation):
        """Forget every "not duplicates" mark; how many there were, or None when it could not be saved."""
        request = self.current(generation)
        if request is None:
            return None
        try:
            with closing(HistoryStore.for_storage(request.location(), create_media=False)) as store:
                return int(store.clear_duplicates_distinct())
        except Exception:
            return None

    def distinct_counts(self, generation=None):
        request = self.current(generation)
        if request is None:
            return 0
        try:
            with closing(_ReadOnlyHistory(request.location())) as store:
                return int(store.distinct_duplicate_count()) if hasattr(store, "distinct_duplicate_count") else 0
        except Exception:
            return 0

    def deletion_manifest(self, keys):
        """Capture displayed catalog identities without accepting paths from QML."""
        if (not isinstance(keys, (list, tuple)) or not 1 <= len(keys) <= MAX_SELECTION
                or any(not isinstance(key, str) for key in keys)):
            raise ManifestError("휴지통으로 보낼 사진을 1~2,000개 선택해 주세요.")
        keys = list(dict.fromkeys(keys))
        with self._condition:
            request = self._request
            if request is None or any(key not in self._served for key in keys):
                raise ManifestError("목록이 바뀌었습니다. 사진을 다시 선택해 주세요.")
            displayed = {key: self._served[key] for key in keys}
        rows = []
        kept = 0
        with closing(_ReadOnlyHistory(request.location())) as store:
            store._folder_cache = {}
            for key in keys:
                row = self._row(store, key, request)
                path = self._path(store, row) if row is not None else None
                previous_path, previous_signature = displayed[key]
                if path is None or str(path) != previous_path or previous_signature is None:
                    raise ManifestError("선택한 파일을 확인하지 못했습니다. 목록을 새로고침해 주세요.")
                signature = file_signature(path)
                if signature != previous_signature:
                    raise ManifestError("선택한 뒤 파일이 바뀌었습니다. 목록을 새로고침해 주세요.")
                rows.append(dict(row, _delete_signature=signature, _key=key))
            if request.duplicate_only:
                rows, kept = self._copies_only(store, rows)
        with self._condition:
            if self._request is not request:
                raise ManifestError("목록이 바뀌었습니다. 사진을 다시 선택해 주세요.")
        return {"location": request.location(), "rows": rows, "generation": request.generation, "kept": kept}

    @staticmethod
    def _copies_only(store, rows):
        """Mark what the duplicate view sends to the Recycle Bin as copies.

        Each row gets the other photos of its group that stay (``_copy_keepers``):
        the deletion worker moves a copy only while one of those is, at that
        moment, a different file with the same content. A group chosen whole
        keeps its first photo, so the view can never remove the last one.
        A photo the view shows as only alike ('비슷함': neither kept nor a copy)
        is marked ``_copy_near``; only the separate comparison can move it.
        Returns the rows to move and how many chosen photos were kept back.
        """
        rule = store.duplicate_rule() if hasattr(store, "duplicate_rule") else "exact"

        def identity_of(row):
            return row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]

        if hasattr(store, "ranked_duplicate_groups"):
            groups, copies = store.ranked_duplicate_groups({identity_of(row) for row in rows})
        else:
            groups = store.duplicate_members() if hasattr(store, "duplicate_members") else {}
            copies = set(store.duplicate_copy_identities() or ()) if groups else set()
        paths = {member["identity"]: member["path"] for members in groups.values() for member in members}
        ordered = {number: [member["identity"] for member in members] for number, members in groups.items()}
        return _mark_copies(rows, identity_of, ordered, copies, paths.get, rule)

    def alike_manifest(self, key):
        """One photo the duplicate view shows only as alike, beside the photo its group keeps.

        For a person to compare the two and send this one alone to the Recycle
        Bin: '비슷함' photos have bytes of their own, so no copy check lets
        them go (``_copies_only``). The row carries the photo kept
        (``_alike_keeper``) and its file signature as shown, and the deletion
        worker checks both again right before the move
        (``deletion.kept_alike``). Refused, with the reason, for a photo kept
        or offered as a copy, one outside a group, a file changed or missing,
        a photo kept that is gone or is this very file, or a pair the near
        rule no longer finds to be one picture.
        """
        from .duplicates import nearly_identical, pixel_vector, same_in_detail

        if not isinstance(key, str) or not key:
            raise ManifestError("비교할 사진을 다시 골라 주세요.")
        with self._condition:
            request = self._request
            if request is None or not request.duplicate_only or key not in self._served:
                raise ManifestError("목록이 바뀌었습니다. 사진을 다시 골라 주세요.")
            previous_path, previous_signature = self._served[key]
        with closing(_ReadOnlyHistory(request.location())) as store:
            store._folder_cache = {}
            row = self._row(store, key, request)
            path = self._path(store, row) if row is not None else None
            if path is None or str(path) != previous_path or previous_signature is None:
                raise ManifestError("선택한 파일을 확인하지 못했습니다. 목록을 새로고침해 주세요.")
            signature = file_signature(path)
            if signature != previous_signature:
                raise ManifestError("선택한 뒤 파일이 바뀌었습니다. 목록을 새로고침해 주세요.")
            identity = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
            groups = store.duplicate_members() if hasattr(store, "duplicate_members") else {}
            members = next((members for members in groups.values()
                            if any(member["identity"] == identity for member in members)), None)
            copies = set(store.duplicate_copy_identities() or ()) if members else set()
            if not members or members[0]["identity"] == identity or identity in copies:
                raise ManifestError("‘비슷함’으로 표시된 사진만 남길 사진과 비교해 휴지통으로 보낼 수 있습니다.")
            mode, tweet, number, kind = members[0]["identity"]
            keeper_row = store.media_record(mode, {"tweet_id": tweet, "num": number, "type": kind})
            keeper = self._path(store, keeper_row) if keeper_row is not None else None
            if keeper is None:
                raise ManifestError("남길 사진 파일이 없어 이 사진을 보낼 수 없습니다.")
            keeper_signature = file_signature(keeper)
            if (os.path.normcase(os.path.realpath(keeper)) == os.path.normcase(os.path.realpath(path))
                    or (keeper_signature[1] and keeper_signature[:2] == signature[:2])):
                raise ManifestError("남길 사진이 이 사진과 같은 파일이라 보낼 수 없습니다.")
            if not (nearly_identical(pixel_vector(path), pixel_vector(keeper)) and same_in_detail(path, keeper)):
                # In a group joined through a third photo, this one can be the same picture as that
                # photo and still not pass beside the photo kept: say what can be done either way.
                raise ManifestError("남길 사진과 같은 사진으로 다시 확인되지 않아 보낼 수 없습니다. "
                                 "‘중복 아님’으로 표시하거나 갤러리에서 휴지통으로 보내세요.")
            if file_signature(path) != signature or file_signature(keeper) != keeper_signature:
                raise ManifestError("비교하는 동안 파일이 바뀌었습니다. 목록을 새로고침해 주세요.")
            favorites = store.favorite_identities_among([identity, members[0]["identity"]])
            shown = {"alike": self._compared(path, row, signature, identity in favorites),
                     "keeper": self._compared(keeper, keeper_row, keeper_signature,
                                              members[0]["identity"] in favorites)}
        with self._condition:
            if self._request is not request:
                raise ManifestError("목록이 바뀌었습니다. 사진을 다시 골라 주세요.")
        marked = dict(row, _delete_signature=signature, _key=key,
                      _alike_keeper=str(keeper), _alike_keeper_signature=keeper_signature)
        return {"location": request.location(), "rows": [marked], "generation": request.generation,
                "kept": 0, "alike": shown}

    @staticmethod
    def _compared(path, row, signature, favorite):
        """What the comparison shows of one photo: the picture, its size in pixels and bytes, who and when."""
        from .preview import photo_info

        try:
            size = photo_info(path) if row.get("media_type") == "photo" else {}
        except OSError:
            size = {}
        width, height = size.get("pixel_width", 0), size.get("pixel_height", 0)
        author = row.get("author") or ""
        posted = _posted(row.get("posted_at"), time=True)
        return {"url": QUrl.fromLocalFile(str(path)).toString(), "name": path.name,
                "pixels": f"{width}×{height}" if width and height else "",
                "bytes": _format_size(signature[2]),
                "caption": " · ".join(part for part in (("@" + author) if author else "", posted) if part),
                "favorite": bool(favorite)}

    def forget(self, keys, generation):
        """Rows the gallery dropped after their files went to the Recycle Bin.

        The next page continues after the last shown row, which is still the
        same row; only the count of rows in front of it shrank.
        """
        with self._condition:
            request = self._request
            if request is None or request.generation != generation:
                return False
            dropped = sum(1 for key in keys if self._served.pop(key, None) is not None)
            self._cursor_offset = max(0, self._cursor_offset - dropped)
            self._known_total = max(0, self._known_total - dropped)
            return True

    def selectable_keys(self, keys):
        """Use the displayed file snapshot to exclude missing items from selection.

        Deletion still rechecks the file and its original signature before
        confirmation. This lookup performs no disk access on the UI thread.
        """
        with self._condition:
            selectable = []
            unavailable = 0
            overflow = False
            for key in keys:
                item = self._served.get(key)
                if item is None or not item[0] or item[1] is None:
                    unavailable += 1
                elif len(selectable) < MAX_SELECTION:
                    selectable.append(key)
                else:
                    overflow = True
            return selectable, unavailable, overflow

    def action(self, key, generation, action):
        selection = self.selected(key, generation)
        if selection is None or self.current(generation) is None:
            return "사진을 다시 선택해 주세요."
        if action == "source":
            return "" if webbrowser.open(selection["source"]) else "브라우저를 열지 못했습니다."
        if not selection["path"]:
            return "파일을 찾지 못했습니다. 저장 위치를 확인해 주세요."
        if action == "open":
            if Path(selection["path"]).suffix.lower() not in _MEDIA_SUFFIXES:
                return "지원하는 사진·영상 파일만 열 수 있습니다. 폴더에서 파일을 확인해 주세요."
            os.startfile(selection["path"])
        elif action == "reveal":
            # The comma is explorer's own separator. A folder such as
            # "My, Photos" has to stay inside one quoted /select argument.
            from .qt_browser_setup import explorer_select_command
            command = explorer_select_command(selection["path"])
            if command is None:
                return "폴더를 열지 못했습니다."
            subprocess.Popen(command, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return ""


def absence_note(output_dir):
    """Say whether the save drive itself is gone, or only this file is."""
    try:
        root = Path(output_dir)
        if root.anchor and not Path(root.anchor).exists():
            return _DRIVE_MISSING
    except (OSError, RuntimeError, ValueError):
        pass
    return _FILE_MISSING


class DuplicateGroupModel(QAbstractListModel):
    """The duplicate groups for the card list.

    A plain list given to QML rebuilds every card, and the list returns to its
    top, whenever one group changes. Here a group that left is removed, a group
    that changed is redrawn, and the rest stays where the person was looking.
    """

    FIELDS = ("group", "number", "size", "items")
    _FIRST = Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._groups = []

    def roleNames(self):
        return {self._FIRST + index: name.encode() for index, name in enumerate(self.FIELDS)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._groups)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._groups):
            return None
        field = role - self._FIRST
        return self._groups[index.row()][self.FIELDS[field]] if 0 <= field < len(self.FIELDS) else None

    def adopt(self, groups):
        """Show these groups, touching only what differs from what is shown.

        Groups are known by their number in the catalog. When the ones that stay
        keep their order (something was put away, a mark was taken back, more
        was read), rows are removed, added and redrawn in place. Any other
        change is another list and starts from its top.
        """
        groups = list(groups)
        old = [group["group"] for group in self._groups]
        new = [group["group"] for group in groups]
        before, after = set(old), set(new)
        kept = [number for number in old if number in after]
        if (not kept or len(after) != len(new) or len(before) != len(old)
                or [number for number in new if number in before] != kept):
            if groups or self._groups:
                self.beginResetModel()
                self._groups = groups
                self.endResetModel()
            return
        for row in range(len(self._groups) - 1, -1, -1):
            if self._groups[row]["group"] not in after:
                self.beginRemoveRows(QModelIndex(), row, row)
                del self._groups[row]
                self.endRemoveRows()
        row = 0
        while row < len(groups):
            if row < len(self._groups) and self._groups[row]["group"] == new[row]:
                row += 1
                continue
            end = row                       # a run of groups that were not shown: they go in here
            while end < len(groups) and new[end] not in before:
                end += 1
            self.beginInsertRows(QModelIndex(), row, end - 1)
            self._groups[row:row] = groups[row:end]
            self.endInsertRows()
            row = end
        for row, group in enumerate(groups):
            shown = self._groups[row]
            roles = [self._FIRST + index for index, name in enumerate(self.FIELDS) if shown[name] != group[name]]
            if roles:
                self._groups[row] = group
                index = self.index(row, 0)
                self.dataChanged.emit(index, index, roles)


class _LibraryThumbnailProvider(SafeThumbnailProvider):
    def _record(self, name, elapsed):
        return None


class LibraryController(QObject):
    changed = Signal()
    selectionChanged = Signal()
    # Page loads also emit changed. The author list and the chosen author are
    # not part of a page, so the combo must not rebuild while the grid scrolls.
    filtersRestored = Signal(str, str, str)
    reset_on_switch = True
    authorsChanged = Signal()
    authorFilterChanged = Signal()
    favoriteFilterChanged = Signal()
    duplicateFilterChanged = Signal()
    duplicateCountChanged = Signal()
    duplicateGroupsChanged = Signal()
    duplicateDistinctChanged = Signal()
    # The duplicate cards are being read again after something was put away.
    duplicateSettlingChanged = Signal()
    duplicateScanProgress = Signal(int, int)
    # A map, not `object`: QML cannot read the fields of a Python object passed
    # as `object`, which left the statistics window on "…" for good.
    statisticsLoaded = Signal("QVariantMap")
    shutdownFinished = Signal()
    _delivered = Signal(object)
    # The QML image provider this list's thumbnails come from.
    image_provider = "thumbs"
    # Start the worker threads with the first library rather than when made (a tab that may
    # never be shown costs no thread until then).
    lazy_workers = False

    # -- what a subclass over another kind of library replaces (qt_local_folder) -------------
    def _make_repository(self):
        return LibraryRepository()

    def _make_request(self):
        """The request of the list as filtered now, or None when no library is open."""
        if not (self._account and self._output_dir):
            return None
        return _Request(self._generation, self._account, self._output_dir, self._separate_accounts,
                        self._query, self._media_type, self._order, self._author,
                        self._date_field, self._date_from, self._date_to,
                        self._favorite_only, self._duplicate_only, self._receipt)

    def _job_finished(self, action, selection, message):
        """A subclass's own job ended (see _accept); True when it was handled."""
        return False

    def __init__(self, parent=None):
        super().__init__(parent)
        self._repository = self._make_repository()
        self.provider = _LibraryThumbnailProvider(decoder=self._repository.decode,
                                                  workers=_thumbnail_workers())
        self._repository.provider = self.provider
        self.model = GalleryModel(self._repository.read, provider=self.provider, image_provider=self.image_provider,
                                  lazy=self.lazy_workers, parent=self)
        self._generation = 0
        self._library_set = False
        self._account = ""
        self._output_dir = ""
        self._separate_accounts = False
        self._query = ""
        self._receipt = 0
        self._receipt_label = ""
        self._media_type = "all"
        self._order = "saved"
        self._author = ""
        self._authors = []
        self._authors_loaded = False
        self._favorite_only = False
        self._duplicate_only = False
        self._favorite_count = 0
        self._duplicate_count = 0
        # Raised when a duplicate scan sets the count: a count read queued before that answers
        # later with what it read then, and is dropped (see _accept).
        self._duplicate_count_stamp = 0
        self._favorite_count_stamp = 0
        self._favorite_count_loaded = False
        self._dup_current = 0
        self._dup_total = 0
        self._preserve_status_serial = 0
        # The counts beside the filters (duplicates, "not duplicates") of this
        # library have arrived. Track each separately so an interrupted reload only re-asks
        # what did not finish.
        self._duplicate_counts_loaded = False
        self._distinct_counts_loaded = False
        self._duplicate_near = False
        self._duplicate_groups = []
        self._duplicate_model = DuplicateGroupModel(self)
        self._duplicate_hold = None      # rows to read again before the cards are redrawn in place
        self._duplicate_return = None    # (opened, picked) to find again once the cards are read; keys without "g<n>_"
        self._distinct_count = 0         # "not duplicates" marks: whole groups and photos taken out of one
        self._distinct_undo = None       # the last such mark as (kind, what the catalog takes back)
        self._statistics_wanted = False
        self._recent_days = 0
        self._date_field = "posted"
        self._date_from = self._date_to = ""
        self._selection_mode = False
        self._selection_explicit = False     # the person switched selecting on, rather than just picking a tile
        self._selection_keys = set()
        self._copy_picks = set()      # selected by either copy button, not by clicking the photo
        self._selected_keys_order = []
        self._selection_revision = 0
        self._selection_anchor = ""
        self._band_base = None
        self._band_rect = None
        self._selected = {}
        self._selection_key = ""
        self._selection_serial = 0
        self._navigation = None
        self._busy = False
        self._exclusive = ""
        self._status = ""
        self._condition = Condition()
        self._pending = deque()
        self._interactive = deque()
        self._closed = False
        self._closing = False
        self._shutdown_complete = False
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(50)
        self._shutdown_timer.timeout.connect(self._poll_shutdown)
        self._delivered.connect(self._accept, Qt.ConnectionType.QueuedConnection)
        self._worker = Thread(target=self._work, name="qt-library-actions", daemon=True)
        self._interactive_worker = Thread(target=self._work_interactive, name="qt-library-browse", daemon=True)
        self._workers_started = False
        if not self.lazy_workers:
            self._start_workers()
        self.model.changed.connect(self._model_changed)

    @Property(str, notify=changed)
    def selectedKey(self):
        return self._selected.get("key", "")

    @Property(bool, notify=selectionChanged)
    def selectionMode(self):
        return self._selection_mode

    @Property("QVariantList", notify=selectionChanged)
    def selectedKeys(self):
        return self._selected_keys_order.copy()

    @Property(int, notify=selectionChanged)
    def selectionRevision(self):
        return self._selection_revision

    @Slot(str, result=bool)
    def isSelected(self, key):
        return isinstance(key, str) and key in self._selection_keys

    @Property(int, notify=selectionChanged)
    def selectedCount(self):
        return len(self._selection_keys)

    @Property(str, notify=authorFilterChanged)
    def filterAuthor(self):
        return self._author

    @Property("QVariantList", notify=authorsChanged)
    def authors(self):
        return self._authors.copy()

    @Property(bool, notify=favoriteFilterChanged)
    def filterFavoriteOnly(self):
        return self._favorite_only

    @Property(bool, notify=duplicateFilterChanged)
    def filterDuplicateOnly(self):
        return self._duplicate_only

    @Property(int, notify=changed)
    def favoriteCount(self):
        return self._favorite_count

    @Property(int, notify=duplicateCountChanged)
    def duplicateCount(self):
        return self._duplicate_count

    @Property("QVariantList", notify=duplicateGroupsChanged)
    def duplicateGroups(self):
        """Loaded duplicates as groups: [{group, size, items: [{key, caption, detail, thumbUrl, keeper, copy, ...}]}]."""
        return self._duplicate_groups

    @Property(str, notify=duplicateGroupsChanged)
    def duplicateSummary(self):
        """Report only available, loaded copies. Bytes moved to the bin are not freed yet."""
        count = size = protected = 0
        for group in self._duplicate_groups:
            for item in group["items"]:
                if item["missing"] or not item["copy"]:
                    continue
                if item["favorite"]:
                    protected += 1
                    continue
                count += 1
                size += item["byte_count"]
        parts = []
        if count:
            parts.append(f"불러온 사본 {count:,}장")
            if size:
                parts.append(_format_size(size))
        if protected:
            parts.append(f"즐겨찾기 {protected:,}장 제외")
        comparisons = self.alikeCount
        if comparisons:
            parts.append(f"비교 {comparisons:,}장")
        return " · ".join(parts)

    @Property(QObject, constant=True)
    def duplicateGroupModel(self):
        """The same groups for the card list, changed in place so the list keeps where it is."""
        return self._duplicate_model

    @Property(bool, notify=duplicateSettlingChanged)
    def duplicatesSettling(self):
        """The cards on screen are from before the last change; the list is being read again."""
        return self._duplicate_hold is not None

    @Property(int, notify=duplicateDistinctChanged)
    def distinctDuplicateCount(self):
        """Marks "not duplicates" (groups, and photos taken out of a group); a scan honours them until cleared."""
        return self._distinct_count

    @Property(bool, notify=duplicateDistinctChanged)
    def canUndoDistinct(self):
        return bool(self._distinct_undo)

    def _hold_duplicates(self, rows):
        held = self._duplicate_hold is not None
        self._duplicate_hold = rows
        if held != (rows is not None):
            self.duplicateSettlingChanged.emit()

    def _rebuild_duplicate_groups(self):
        if self._duplicate_hold is not None:
            # Something was put away and the list is read again from its start. The cards stay
            # as they are until it has been read as far as before; then only what differs is
            # redrawn, and the view stays where the person was looking.
            if self._duplicate_only and not self.model.error:
                if self.model.busy:
                    return
                if self.model.count < self._duplicate_hold and self.model.canFetchMore():
                    self.model.loadMore()
                    return
            self._hold_duplicates(None)
        groups = []
        if self._duplicate_only:
            current = None
            for row in self.model._rows:
                group = row.get("group", 0)
                if not group:
                    continue
                if current is None or current["group"] != group:
                    current = {"group": group, "size": row.get("group_size", 0), "items": []}
                    groups.append(current)
                current["items"].append({
                    "key": row["key"], "caption": row["caption"], "detail": row.get("detail", ""),
                    "thumbUrl": self.model.thumb_url(row["key"]), "keeper": bool(row.get("keeper", False)),
                    "copy": bool(row.get("copy", False)), "byte_count": row.get("byte_count", 0),
                    "favorite": bool(row.get("favorite", False)), "missing": bool(row.get("missing", False))})
            for index, group in enumerate(groups):
                group["number"] = index + 1
        if groups != self._duplicate_groups:
            self._duplicate_groups = groups
            self._duplicate_model.adopt(groups)
            self.duplicateGroupsChanged.emit()
        if self._duplicate_return is not None:
            self._return_to_duplicates()

    def _return_to_duplicates(self):
        """The cards were read again with the same photos: open and pick them again under their new keys."""
        (opened, picked), self._duplicate_return = self._duplicate_return, None
        prefix = f"g{self._generation}_"
        # A favorite edit may turn a copy into the keeper or a '비슷함'
        # photo. Only explicit per-photo picks survive that change of role.
        automatic = {prefix + key for key, auto in picked if auto}
        released = (automatic & self.model._keys) - self._eligible_copies() if automatic else set()
        found = [prefix + key for key, _ in picked if prefix + key in self.model._keys and prefix + key not in released]
        if found:
            self._extend_selection(found, self._selection_keys, copy_keys=automatic)
        if released:
            self._status = f"사본이 아닌 사진 {len(released):,}장의 선택을 해제했습니다."
            self.changed.emit()
        if opened and prefix + opened in self.model._keys:
            self.selectItem(prefix + opened)
        elif opened:
            # The photo left the list (a favorites filter): its preview closes instead of waiting.
            self._selection_serial += 1
            self._selected = {}
            self._selection_key = ""
            self._busy = False
            self.changed.emit()

    @Slot()
    def forgetOpened(self):
        """Esc took the highlight off the grid: no photo is the opened one any more.

        The grid's highlight is the grid's own. Left alone, the library went on
        naming the photo, so the next page that loaded put the highlight and the
        scroll position back on it, and F still starred a photo nothing marked.
        Photos picked for a batch are another matter and stay picked.
        """
        if self._closed or not (self._selection_key or self._selected or self._navigation is not None):
            return
        self._navigation = None
        self._selection_serial += 1
        self._selection_key = ""
        self._selected = {}
        self._busy = False
        with self._condition:
            self._interactive = deque(item for item in self._interactive if item[0] != "select")
        self.changed.emit()

    def _eligible_copies(self):
        return {item["key"] for group in self._duplicate_groups for item in group["items"]
                if item["copy"] and not item["favorite"] and not item["missing"]}

    @Slot("QVariantList", result=int)
    def addToSelection(self, keys):
        """Select the given loaded tiles as well, for one duplicate group at a time."""
        if self._closed:
            return 0
        wanted = [key for key in keys if isinstance(key, str) and key in self.model._keys]
        if self._duplicate_only:
            if self.copiesLocked or self.duplicatesSettling:
                return 0
            eligible = self._eligible_copies()
            wanted = [key for key in wanted if key in eligible]
        added, _unavailable, _overflow = self._extend_selection(
            wanted, self._selection_keys, copy_keys=wanted if self._duplicate_only else ())
        return added

    @Slot("QVariantList")
    def removeFromSelection(self, keys):
        if self._closed:
            return
        gone = {key for key in keys if isinstance(key, str)} & self._selection_keys
        if gone:
            self._selection_keys -= gone
            self._batch_selection_changed()

    @Property(int, notify=duplicateScanProgress)
    def duplicateProgressCurrent(self):
        return self._dup_current

    @Property(int, notify=duplicateScanProgress)
    def duplicateProgressTotal(self):
        return self._dup_total

    @Property(bool, notify=changed)
    def selectedIsFavorite(self):
        return bool(self._selected.get("favorite", False))

    @Property(str, notify=changed)
    def dateField(self):
        return self._date_field

    @Property(str, notify=changed)
    def dateFrom(self):
        return self._date_from

    @Property(str, notify=changed)
    def dateTo(self):
        return self._date_to

    @Property(bool, notify=changed)
    def showingResult(self):
        return bool(self._receipt)

    @Property(str, notify=changed)
    def searchText(self):
        return self._query

    @Property(str, notify=changed)
    def filterSummary(self):
        parts = []
        if self._receipt:
            parts.append("이번에 저장한 사진 · " + self._receipt_label)
        if self._query:
            parts.append("검색: " + self._query)
        if self._author:
            parts.append("작성자 @" + self._author)
        if self._favorite_only:
            parts.append("★ 즐겨찾기")
        if self._duplicate_only:
            parts.append("중복 사진")
        if self._date_from or self._date_to:
            parts.append(("게시일 " if self._date_field == "posted" else "저장일 ")
                         + (self._date_from or "처음") + " ~ " + (self._date_to or "끝"))
        return " · ".join(parts)

    @Property(int, notify=changed)
    def selectedIndex(self):
        return self.model._positions.get(self._selection_key or self.selectedKey, -1)

    @Property(bool, notify=changed)
    def canPrevious(self):
        return not (self._closed or self._busy) and self.selectedIndex > 0

    @Property(bool, notify=changed)
    def canNext(self):
        index = self.selectedIndex
        return (not (self._closed or self._busy) and index >= 0
                and (index + 1 < self.model.count
                     or (not self.model._exhausted and self.model.count < self.model.total)))

    @Property(str, notify=changed)
    def selectedAuthor(self):
        return self._selected.get("author", "")

    @Property(str, notify=changed)
    def selectedBody(self):
        return self._selected.get("body", "")

    @Property(str, notify=changed)
    def selectedSource(self):
        return self._selected.get("source", "")

    @Property(str, notify=changed)
    def selectedPreviewUrl(self):
        return self._selected.get("preview", "")

    @Property(str, notify=changed)
    def selectedMediaType(self):
        return self._selected.get("media_type", "")

    @Property(str, notify=changed)
    def selectedPublicInfo(self):
        return self._selected.get("public_info", "")

    @Property(int, notify=changed)
    def selectedPixelWidth(self):
        return self._selected.get("pixel_width", 0)

    @Property(int, notify=changed)
    def selectedPixelHeight(self):
        return self._selected.get("pixel_height", 0)

    @Property(int, notify=changed)
    def selectedRawWidth(self):
        return self._selected.get("source_width", 0)

    @Property(int, notify=changed)
    def selectedRawHeight(self):
        return self._selected.get("source_height", 0)

    @Property(bool, notify=changed)
    def selectedMissing(self):
        return self._selected.get("missing", True)

    @Property(str, notify=changed)
    def selectedMissingNote(self):
        return self._selected.get("missing_note", "")

    @Property(bool, notify=changed)
    def busy(self):
        return bool(self._exclusive or self._busy)

    @Property(bool, notify=changed)
    def selectionBusy(self):
        """Only the opened item is loading. A folder-wide scan does not count."""
        return self._busy

    @Property(bool, notify=changed)
    def filesLocked(self):
        return bool(self._exclusive)

    @Property(bool, notify=changed)
    def copiesLocked(self):
        return self._exclusive == "duplicates"

    @Property(str, notify=changed)
    def holdReason(self):
        return _HOLD_REASON.get(self._exclusive, "")

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(bool, notify=changed)
    def closing(self):
        return self._closing

    @Property(bool, notify=shutdownFinished)
    def shutdownComplete(self):
        return self._shutdown_complete

    def _start_workers(self):
        if not self._workers_started and not self._closed:
            self._workers_started = True
            self._worker.start()
            self._interactive_worker.start()

    @Slot(str, str, bool)
    def setLibrary(self, account, output_dir, separate_accounts):
        self._start_workers()
        normalized = account.strip().lstrip("@").lower()
        library = (normalized, output_dir, bool(separate_accounts))
        if self._library_set and library == (self._account, self._output_dir, bool(self._separate_accounts)):
            return
        reset = self._library_set and self.reset_on_switch
        self._library_set = True
        self._account, self._output_dir, self._separate_accounts = library
        if reset:
            self._clear_filters()
        self._counts_loaded = False
        self._authors = []
        self._authors_loaded = False
        self.authorsChanged.emit()
        self._favorite_count = 0
        self._duplicate_count = 0
        self.duplicateCountChanged.emit()
        self._distinct_count = 0
        self._distinct_undo = None
        self.duplicateDistinctChanged.emit()
        self._refresh(reload_authors=True)

    @property
    def _counts_loaded(self):
        return self._duplicate_counts_loaded and self._distinct_counts_loaded and self._favorite_count_loaded

    @_counts_loaded.setter
    def _counts_loaded(self, value):
        flag = bool(value)
        self._duplicate_counts_loaded = flag
        self._distinct_counts_loaded = flag
        self._favorite_count_loaded = flag

    def _request_favorite_count(self):
        """Queue behind visible work. A star or a deletion invalidates an in-flight count."""
        if not getattr(self._repository, "_has_tweet_facets", True):
            self._favorite_count_loaded = True
            return
        self._favorite_count_loaded = False
        self._favorite_count_stamp += 1
        with self._condition:
            self._interactive = deque(item for item in self._interactive if item[0] != "favorite_count")
            self._interactive.append(("favorite_count", self._generation, self._selection_serial,
                                      str(self._favorite_count_stamp)))
            self._condition.notify_all()

    @Slot()
    def refresh(self):
        # The same listing read again (files were recycled, a save ended): duplicate cards keep their place.
        self._authors_loaded = False
        self._counts_loaded = False
        self._refresh(reload_authors=True, keep_place=True)

    def _refresh(self, *, reload_authors=True, status="", keep_place=False, keep_opened=False):
        if self._closed:
            return
        # keep_place: the listing is the same one, minus what was just put away (or, after a favorite,
        # with another photo first in its group). In the duplicate view the cards then wait for the
        # rows that were loaded before (see _rebuild_duplicate_groups).
        holding = bool(keep_place and self._duplicate_only and self._duplicate_groups)
        self._hold_duplicates(max(self.model.count, self._duplicate_hold or 0) if holding else None)
        # keep_opened: the same photos come back (a favorite changed only which one a group keeps).
        # Once the cards have been read again, the opened photo opens again and the picked photos
        # are picked again (see _return_to_duplicates); until then the preview waits for its photo.
        # A return still waiting carries over to the next reading of the same cards.
        return_state = self._duplicate_return if holding else None
        if holding and keep_opened and return_state is None:
            prefix = f"g{self._generation}_"
            opened = self._selection_key or self.selectedKey
            picked = [(key[len(prefix):], key in self._copy_picks)
                      for key in self._selected_keys_order if key.startswith(prefix)]
            return_state = (opened[len(prefix):] if opened.startswith(prefix) else "", picked)
        self._generation += 1
        self._selection_serial += 1
        self._selected = {}
        self._selection_key = ""
        self._navigation = None
        self._selection_anchor = ""
        self._band_base = None
        self._preserve_status_serial = 0
        self.clearSelection()
        self._duplicate_return = return_state
        self._busy = bool(self._duplicate_return and self._duplicate_return[0])
        # A folder-wide scan keeps running while the grid reloads. Clearing the
        # flag here let a second scan start and left the first one's button stuck.
        if self._exclusive:
            if status:
                self._status = status
        else:
            self._status = status
        with self._condition:
            self._pending = deque(item for item in self._pending if item[0] in _EXCLUSIVE_ACTIONS)
            self._interactive.clear()
            self._condition.notify_all()
        request = self._make_request()
        if request is None:
            self._authors = []
            self._authors_loaded = False
            self.authorsChanged.emit()
        self._repository.configure(request)
        if request is not None and (reload_authors or not self._favorite_count_loaded):
            self._request_favorite_count()
        if request is not None and (reload_authors or not self._authors_loaded or not self._counts_loaded):
            with self._condition:
                if reload_authors or not self._authors_loaded:
                    if getattr(self._repository, "_has_tweet_facets", True):
                        self._authors_loaded = False
                        self._interactive.append(("authors", self._generation, self._selection_serial, ""))
                    else:
                        self._authors_loaded = True
                if reload_authors or not self._duplicate_counts_loaded:
                    self._duplicate_counts_loaded = False
                    self._interactive.append(("duplicate_counts", self._generation, self._selection_serial,
                                              str(self._duplicate_count_stamp)))
                if reload_authors or not self._distinct_counts_loaded:
                    self._distinct_counts_loaded = False
                    self._interactive.append(("distinct_counts", self._generation, self._selection_serial, ""))
                self._condition.notify_all()
        if request is not None and self._statistics_wanted:
            # The reload above emptied the queue; an open statistics window still waits.
            with self._condition:
                self._interactive.append(("statistics", self._generation, self._selection_serial, ""))
                self._condition.notify_all()
        self.provider.clear_registry()
        self.model.search(str(self._generation))
        self.changed.emit()

    @Slot(str)
    def search(self, query):
        query = query[:500]
        if query != self._query:
            self._query = query
            self._refresh(reload_authors=False)

    @Slot(str, str, str)
    def setFilters(self, media_type, order, author):
        author = author.strip().lstrip("@").lower() if isinstance(author, str) else None
        if (media_type not in _KINDS or order not in _ORDERS or author is None
                or (author and not re.fullmatch(r"[A-Za-z0-9_]{1,15}", author))):
            self._status = "필터를 확인해 주세요."
            self.changed.emit()
            return
        if (media_type, order, author) == (self._media_type, self._order, self._author):
            return
        author_changed = author != self._author
        self._media_type, self._order, self._author = media_type, order, author
        if author_changed:
            self.authorFilterChanged.emit()
        self._refresh(reload_authors=False)

    @Slot(str, str, str, str, result=bool)
    def setAdvancedFilters(self, author, date_field, first, last):
        if self._closed:
            return False
        author = author.strip().lstrip("@").lower()
        first, last = first.strip(), last.strip()
        try:
            if date_field not in {"posted", "saved"} or (author and not re.fullmatch(r"[A-Za-z0-9_]{1,15}", author)):
                raise ValueError
            for value in (first, last):
                if value and (not re.fullmatch(r"\d{4}-\d\d-\d\d", value) or date.fromisoformat(value).isoformat() != value):
                    raise ValueError
            if first and last and first > last:
                raise ValueError
            if last:
                date.fromisoformat(last) + timedelta(days=1)
        except (ValueError, OverflowError):
            self._status = "작성자와 날짜(예: 2026-01-01), 시작·종료 순서를 확인해 주세요."
            self.changed.emit()
            return False
        # The basis only matters while a date is set; picking it first must not reload the grid.
        results_change = (author != self._author or first != self._date_from or last != self._date_to
                          or (bool(first or last) and date_field != self._date_field))
        if (first, last) != (self._date_from, self._date_to):
            self._recent_days = 0
        author_changed = author != self._author
        self._author, self._date_field, self._date_from, self._date_to = author, date_field, first, last
        if author_changed:
            self.authorFilterChanged.emit()
        if results_change:
            self._refresh(reload_authors=False)
        else:
            self.changed.emit()
        return True

    @Slot(int)
    def recentDays(self, days):
        if days not in (7, 30):
            return
        today = date.today()
        if self.setAdvancedFilters(self._author, self._date_field, (today - timedelta(days=days-1)).isoformat(),
                                   today.isoformat()):
            self._recent_days = days

    def search_settings(self):
        return dict(query=self._query, author=self._author,
                    favorites=self._favorite_only, duplicates=self._duplicate_only,
                    basis=self._date_field, first=self._date_from, last=self._date_to, days=self._recent_days,
                    kind=self._media_type, order=self._order)

    def _search_dates(self, saved):
        """Validate without changing the gallery, including relative dates."""
        if self._closed or not isinstance(saved, dict):
            return False
        for name, default in self.search_settings().items():
            value = saved.get(name)
            if type(value) is not type(default) or (isinstance(value, str) and len(value) > 500):
                return False
        first, last, days = saved["first"], saved["last"], saved["days"]
        if (saved["kind"] not in _KINDS or saved["order"] not in _ORDERS or days not in (0, 7, 30)
                or saved["basis"] not in ("posted", "saved") or not re.fullmatch(r"[A-Za-z0-9_]{0,15}", saved["author"])):
            return False
        if days:
            today = date.today()
            first, last = (today - timedelta(days=days-1)).isoformat(), today.isoformat()
        try:
            for value in (first, last):
                if value and date.fromisoformat(value).isoformat() != value:
                    return False
            if last and (last < first or last == "9999-12-31"):
                return False
        except ValueError:
            return False
        return first, last

    def can_replace_search(self, saved, current):
        """Compare the actual filters, not the day a relative search was saved."""
        saved = current_search(saved)
        if self._receipt or not self._search_dates(current):
            return False
        if not self._search_dates(saved):
            return True

        def effective(settings):
            values = dict(settings)
            if values["days"]:
                values["first"] = values["last"] = ""
            elif not (values["first"] or values["last"]):
                values["basis"] = ""
            if values["duplicates"]:
                values["kind"] = values["order"] = ""
            return values

        return effective(saved) != effective(current)

    def describe_search(self, saved):
        saved = current_search(saved)
        if not self._search_dates(saved):
            return "저장한 조건을 확인할 수 없습니다."
        kind = {"all": "전체", "photo": "사진", "video": "영상", "animated_gif": "GIF"}
        order = {"saved": "최근 저장", "posted": "최신 게시물", "posted_oldest": "오래된 게시물", "liked": "좋아요순"}
        parts = (["중복 사진"] if saved["duplicates"] else [kind[saved["kind"]], order[saved["order"]]])
        for field, prefix in (("query", "검색어 "), ("author", "작성자 @")):
            if saved[field]:
                parts.append(prefix + saved[field])
        if saved["favorites"]:
            parts.append("즐겨찾기")
        basis = "게시일 " if saved["basis"] == "posted" else "저장일 "
        if saved["days"]:
            parts.append(f"{basis}최근 {saved['days']}일")
        elif saved["first"] or saved["last"]:
            parts.append(basis + (saved["first"] or "처음") + " ~ " + (saved["last"] or "끝"))
        return " · ".join(parts)

    def restore_search(self, saved):
        saved = current_search(saved)
        dates = self._search_dates(saved)
        if not dates:
            return False
        first, last = dates
        days = saved["days"]
        self._receipt, self._receipt_label = 0, ""
        self._query, self._author = saved["query"], saved["author"]
        self._favorite_only, self._duplicate_only = saved["favorites"], saved["duplicates"]
        self._date_field, self._date_from, self._date_to, self._recent_days = saved["basis"], first, last, days
        self._media_type, self._order = saved["kind"], saved["order"]
        self.authorFilterChanged.emit()
        self.favoriteFilterChanged.emit()
        self.duplicateFilterChanged.emit()
        self.filtersRestored.emit(self._query, self._media_type, self._order)
        self._refresh(reload_authors=False)
        return True

    def show_result(self, receipt, label):
        if self._closed or not self._account or not self._output_dir or receipt <= 0:
            return False
        self._clear_filters()
        self._receipt, self._receipt_label = receipt, label
        self._refresh(reload_authors=False)
        return True

    @Slot()
    def resetFilters(self):
        self._clear_filters()
        self._refresh(reload_authors=False)

    def _clear_filters(self):
        self._receipt, self._receipt_label = 0, ""
        self._recent_days = 0
        author_changed = self._author != ""
        fav_changed = self._favorite_only
        dup_changed = self._duplicate_only
        self._query = self._author = self._date_from = self._date_to = ""
        self._favorite_only = False
        self._duplicate_only = False
        if author_changed:
            self.authorFilterChanged.emit()
        if fav_changed:
            self.favoriteFilterChanged.emit()
        if dup_changed:
            self.duplicateFilterChanged.emit()
        self._date_field = "posted"
        self._media_type, self._order = "all", "saved"
        self.filtersRestored.emit("", "all", "saved")

    def _begin_exclusive(self, kind, action, status):
        if self._closed:
            return False
        if self._exclusive:
            self._status = _EXCLUSIVE_BUSY[self._exclusive]
            self.changed.emit()
            return False
        self._exclusive = kind
        if status is not None:
            self._status = status
        epoch = self._repository.catalog_epoch() if hasattr(self._repository, "catalog_epoch") else None
        with self._condition:
            self._pending.append((action, self._generation, self._selection_serial, "", epoch))
            self._condition.notify_all()
        self.changed.emit()
        return True

    @Slot()
    def requestStatistics(self):
        if self._closed:
            return
        if not (self._account and self._output_dir):
            self.statisticsLoaded.emit({"error": "저장할 계정과 폴더를 먼저 정해 주세요."})
            return
        self._statistics_wanted = True
        with self._condition:
            self._interactive.append(("statistics", self._generation, self._selection_serial, ""))
            self._condition.notify_all()

    @Slot(bool, bool)
    def setCollections(self, favorites, duplicates):
        favorites, duplicates = bool(favorites), bool(duplicates)
        changed_fav = favorites != self._favorite_only
        changed_dup = duplicates != self._duplicate_only
        if self._closed or not (changed_fav or changed_dup):
            return
        self._favorite_only, self._duplicate_only = favorites, duplicates
        if changed_fav:
            self.favoriteFilterChanged.emit()
        if changed_dup:
            self.duplicateFilterChanged.emit()
        self._refresh(reload_authors=False)

    @Slot(bool)
    def setFavoriteOnly(self, enabled):
        self.setCollections(enabled, self._duplicate_only)

    @Slot(bool)
    def setDuplicateOnly(self, enabled):
        self.setCollections(self._favorite_only, enabled)

    @Slot(result=bool)
    @Slot(bool, result=bool)
    def scanDuplicates(self, near=False):
        """Look for identical files; with ``near`` also the same photo at another size or quality."""
        if not self._exclusive and hasattr(self._repository, "_duplicate_cancel"):
            self._repository._duplicate_cancel.clear()
        if not self._exclusive:
            self._duplicate_near = bool(near)
        return self._begin_exclusive("duplicates", "scan_duplicates", "같은 사진을 찾는 중…")

    @Slot()
    def cancelDuplicateScan(self):
        if self._exclusive == "duplicates" and hasattr(self._repository, "_duplicate_cancel"):
            self._repository._duplicate_cancel.set()
            self._status = "중복 검사 중단 중…"
            self.changed.emit()

    def _duplicate_marks_changed(self, status):
        """Reload the duplicate list and its counts after a "not duplicates" mark changed."""
        self.duplicateDistinctChanged.emit()
        self._duplicate_counts_loaded = False
        self._distinct_counts_loaded = False
        # keep_opened: photos picked in other groups stay picked, as they do after a favorite.
        self._refresh(reload_authors=False, status=status, keep_place=True, keep_opened=True)

    @Slot(str, result=bool)
    def markGroupDistinct(self, key):
        """The photos grouped with this one are not duplicates: stop listing and grouping them."""
        if self._closed or not isinstance(key, str) or not key:
            return False
        if self._exclusive == "duplicates":
            self._status = _HOLD_REASON["duplicates"]
            self.changed.emit()
            return False
        members = self._repository.mark_group_distinct(key, self._generation)
        if not members:
            self._status = _DISTINCT_ERROR
            self.changed.emit()
            return False
        self._distinct_undo = ("group", members)
        self._distinct_count += 1
        self._duplicate_marks_changed(
            f"사진 {len(members):,}장을 중복 아님으로 표시했습니다.")
        return True

    @Slot("QVariantList", result=bool)
    def markPhotosDistinct(self, keys):
        """These photos are no duplicates of the rest of their group: take only them out of it."""
        if self._closed or not isinstance(keys, (list, tuple)) or not keys:
            return False
        if self._exclusive == "duplicates":
            self._status = _HOLD_REASON["duplicates"]
            self.changed.emit()
            return False
        mark = self._repository.mark_photos_distinct(list(keys), self._generation)
        if not mark:
            self._status = _DISTINCT_ERROR
            self.changed.emit()
            return False
        self._distinct_undo = ("photos", mark)
        self._distinct_count += 1
        self._duplicate_marks_changed(
            f"사진 {len(mark['photos']):,}장을 묶음에서 뺐습니다.")
        return True

    @Slot(result=bool)
    def undoDistinct(self):
        """Take back the last "not duplicates" mark."""
        if self._closed or not self._distinct_undo:
            return False
        if self._exclusive == "duplicates":
            self._status = _HOLD_REASON["duplicates"]
            self.changed.emit()
            return False
        (kind, mark), self._distinct_undo = self._distinct_undo, None
        undo = self._repository.undo_photos_distinct if kind == "photos" else self._repository.undo_group_distinct
        if not undo(mark, self._generation):
            self._status = _DISTINCT_ERROR
            self.duplicateDistinctChanged.emit()
            self.changed.emit()
            return False
        self._distinct_count = max(0, self._distinct_count - 1)
        self._duplicate_marks_changed("중복 아님 표시를 되돌렸습니다. 묶음이 다시 보입니다.")
        return True

    @Slot(result=int)
    def clearDistinct(self):
        """Forget every "not duplicates" mark; the groups are listed again."""
        if self._closed:
            return 0
        if self._exclusive == "duplicates":
            self._status = _HOLD_REASON["duplicates"]
            self.changed.emit()
            return 0
        count = self._repository.clear_distinct(self._generation)
        if count is None:
            self._status = _DISTINCT_ERROR
            self.changed.emit()
            return 0
        self._distinct_undo = None
        self._distinct_count = 0
        self._duplicate_marks_changed(
            f"중복 아님 표시 {count:,}개를 초기화했습니다. 묶음이 다시 보입니다." if count
            else "초기화할 중복 아님 표시가 없습니다.")
        return count

    @Slot(result=int)
    def selectDuplicateCopies(self):
        # Only in the duplicate view: there a file is checked again before it moves. The button
        # is hidden elsewhere, but a key press could still reach it while it kept the focus.
        if self._closed or not self._duplicate_only:
            return 0
        if self._exclusive == "duplicates" or self.duplicatesSettling:
            self._status = (_HOLD_REASON["duplicates"] if self.copiesLocked else "중복 사진 목록을 새로 읽고 있습니다.")
            self.changed.emit()
            return 0
        copy_keys = self._repository.duplicate_copy_keys(self._generation)
        # Photos of a group that are only alike (another size or quality) are never copies.
        similar = sum(1 for row in self.model._rows
                      if row.get("group") and not row.get("keeper") and not row.get("copy"))
        left = f" ‘비슷함’ {similar:,}장은 고르지 않았습니다." if similar else ""
        protected = {row["key"] for row in self.model._rows if row.get("favorite") and row.get("copy")}
        if protected:
            copy_keys = [key for key in copy_keys if key not in protected]
            left += f" 즐겨찾기에 있는 사본 {len(protected):,}장은 제외했습니다."
        if not copy_keys:
            self._status = "선택할 중복 사본이 없습니다." + left
            self.changed.emit()
            return 0
        # The list is read 200 rows at a time; copies further down are not on screen yet.
        waiting = sum(1 for k in copy_keys if k not in self.model._keys)
        if waiting:
            left += f" 아직 불러오지 않은 사본 {waiting:,}장은 아래로 내린 뒤 한 번 더 누르면 고릅니다."
        loaded_copies = [k for k in copy_keys if k in self.model._keys and k not in self._selection_keys]
        selectable, _, overflow = self._repository.selectable_keys(loaded_copies)
        capacity = max(0, MAX_SELECTION - len(self._selection_keys))
        copy_keys = selectable[:capacity]
        if not copy_keys:
            self._status = ("한 번에 최대 2,000개를 선택할 수 있습니다." if not capacity else
                            "현재 목록에 새로 선택할 중복 사본이 없습니다." + left)
            self.changed.emit()
            return 0
        self._selection_mode = True
        self._selection_keys.update(copy_keys)
        self._copy_picks.update(copy_keys)
        self._batch_selection_changed()
        self._status = f"중복 사본 {len(copy_keys):,}개를 선택했습니다."
        if overflow or len(selectable) > capacity:
            self._status += " 한 번에 최대 2,000개를 선택할 수 있습니다."
        self._status += left
        self.changed.emit()
        return len(copy_keys)

    @Slot(result=bool)
    def toggleSelectedFavorite(self):
        if self._closed or not self.selectedKey:
            return False
        return self.toggleFavorite(self.selectedKey)

    @Slot(str, result=bool)
    def toggleFavorite(self, key):
        if self._closed or not isinstance(key, str) or not key:
            return False
        new_state = self._repository.toggle_favorite(key, self._generation)
        if type(new_state) is not bool:
            self._status = _FAVORITE_ERROR
            self.changed.emit()
            return False
        if self._status == _FAVORITE_ERROR:
            self._status = ""
            self.changed.emit()
        if key == self.selectedKey:
            self._selected["favorite"] = new_state
            self.changed.emit()
        self.model.setFavorite(key, new_state)
        self._request_favorite_count()
        if self._duplicate_only:
            if new_state and key in self._selection_keys:
                self.removeFromSelection([key])
            # A favorite is the photo its group keeps. The groups stay: their cards are redrawn in
            # place, and the photo opened and the photos picked are found again under the new keys.
            self._refresh(reload_authors=False, keep_place=True, keep_opened=True)
        elif self._favorite_only and not new_state:
            # The saved query no longer contains this photo. Leaving it in the
            # model also makes its loaded-row count stop paging one photo early.
            # Its tile is taken out where it is: reading the list again (1.10.5) sent a
            # person tidying deep in the list back to its top and closed the preview.
            if not self.removeDeleted([key]):
                self._refresh(reload_authors=False)
        return new_state

    @Slot(str, result=str)
    def favoriteNotice(self, key):
        """Toggle a favorite and say what happened; a failed save is not a removal."""
        if self._closed or not isinstance(key, str) or not key:
            return ""
        added = self.toggleFavorite(key)
        # A successful toggle clears the error, so it is still set only after a failure.
        if not added and self._status == _FAVORITE_ERROR:
            return _FAVORITE_ERROR
        return "즐겨찾기에 추가했습니다." if added else "즐겨찾기에서 제외했습니다."

    @Slot(bool)
    def setSelectionMode(self, enabled):
        if self._closed or self._selection_mode == enabled:
            return
        self._selection_mode = self._selection_explicit = enabled
        if not enabled:
            if self._duplicate_return is not None and self._duplicate_return[1]:
                self._duplicate_return = (self._duplicate_return[0], [])
            self._selection_keys.clear()
            if self._status:
                self._status = ""
                self.changed.emit()
        self._batch_selection_changed()

    @Slot(str)
    def toggleSelection(self, key):
        if self._closed or key not in self.model._keys:
            return
        if key in self._selection_keys:
            self._selection_keys.remove(key)
        elif not self.canSelect(key):
            self._status = "파일이 없거나 확인할 수 없는 항목은 휴지통으로 이동할 수 없습니다."
            self.changed.emit()
            return
        elif len(self._selection_keys) < MAX_SELECTION:
            self._selection_keys.add(key)
        else:
            self._status = "한 번에 최대 2,000개를 선택할 수 있습니다."
            self.changed.emit()
            return
        if self._status:
            self._status = ""
            self.changed.emit()
        self._selection_anchor = key
        self._selection_mode = True
        self._batch_selection_changed()

    @Slot(str)
    def setSelectionAnchor(self, key):
        """The tile a Shift+click measures its range from."""
        if not self._closed and key in self.model._keys:
            self._selection_anchor = key

    def _extend_selection(self, keys, base, *, copy_keys=()):
        """Selection = base plus the present files among keys, within the limit."""
        chosen = set(base)
        selectable, unavailable, _overflow = self._repository.selectable_keys(
            [key for key in keys if key not in chosen])
        room = max(0, MAX_SELECTION - len(chosen))
        chosen.update(selectable[:room])
        if copy_keys:
            self._copy_picks.update(set(selectable[:room]).intersection(copy_keys))
        changed = chosen != self._selection_keys
        self._selection_keys = chosen
        if changed or not self._selection_mode:
            self._selection_mode = True
            self._batch_selection_changed()
        return len(selectable[:room]), unavailable, len(selectable) > room

    @Slot(str, result=int)
    def selectRangeTo(self, key):
        """Shift+click: add every loaded tile from the last clicked one to this one."""
        if self._closed or key not in self.model._keys:
            return 0
        positions = self.model._positions
        # A highlighted tile (arrow keys) has no click anchor yet. The highlight
        # is the start of the range; the click that follows must not have moved
        # it already.
        if self._selection_anchor not in positions:
            seed = self._selection_key if self._selection_key in positions else (
                self.selectedKey if self.selectedKey in positions else key)
            self._selection_anchor = seed
        anchor = self._selection_anchor
        first, last = sorted((positions[anchor], positions[key]))
        keys = [self.model._rows[index]["key"] for index in range(first, last + 1)]
        added, unavailable, overflow = self._extend_selection(keys, self._selection_keys)
        notes = []
        if unavailable:
            notes.append(f"파일 없음·확인 불가 {unavailable:,}개는 제외했습니다.")
        if overflow:
            notes.append("한 번에 최대 2,000개를 선택할 수 있습니다.")
        if notes or self._status:
            self._status = " ".join(notes)
            self.changed.emit()
        return added

    @Slot(bool)
    def beginBandSelection(self, additive):
        """Start a drag selection; with Ctrl held the earlier selection stays.

        It also stays while the person has switched "여러 개 선택" on: tiles cover the
        whole grid there, so a click that moved a few pixels counted as a drag and
        threw away everything picked so far.
        """
        if self._closed:
            return
        additive = bool(additive) or self._selection_explicit
        self._band_base = set(self._selection_keys) if additive else set()
        self._band_rect = None

    @Slot(int, int, int, int, int)
    def bandSelect(self, row_first, row_last, column_first, column_last, columns):
        """Select the tiles a dragged rectangle touches, given as grid rows and columns."""
        if self._closed or self._band_base is None or columns < 1:
            return
        rect = (row_first, row_last, column_first, column_last, columns)
        if rect == self._band_rect:
            return
        self._band_rect = rect
        count = len(self.model._rows)
        keys = []
        for row in range(max(0, row_first), max(0, row_last) + 1):
            start = row * columns
            if start >= count:
                break
            for column in range(max(0, column_first), min(columns - 1, column_last) + 1):
                index = start + column
                if index < count:
                    keys.append(self.model._rows[index]["key"])
        self._extend_selection(keys, self._band_base)

    @Slot()
    def endBandSelection(self):
        if self._band_base is None:
            return
        self._band_base = None
        self._band_rect = None
        if self._selection_keys:
            self._selection_anchor = self._selected_keys_order[-1] if self._selected_keys_order else ""

    @Slot()
    def selectLoaded(self):
        self._select_loaded(invert=False)

    @Slot()
    def invertSelection(self):
        self._select_loaded(invert=True)

    def _select_loaded(self, *, invert):
        if self._closed:
            return
        # The duplicate review also has a direct, deliberate per-photo pick.
        # Keep stars out of broad shortcuts just like the group copy buttons.
        protected = 0

        def candidates():
            nonlocal protected
            for row in self.model._rows:
                if invert and row["key"] in self._selection_keys:
                    continue
                if self._duplicate_only and row.get("favorite"):
                    protected += 1
                    continue
                yield row["key"]

        selectable, unavailable, overflow = self._repository.selectable_keys(candidates())
        if invert and overflow:
            self._status = "선택을 반전하면 2,000개가 넘습니다. 필터로 사진을 줄여 주세요."
            self.changed.emit()
            return
        self._band_base = self._band_rect = None
        self._selection_anchor = selectable[-1] if selectable else ""
        self._copy_picks.clear()
        self._selection_keys = set(selectable)
        self._selection_mode = True
        self._batch_selection_changed()
        if overflow or unavailable or protected:
            self._status = (f"확인된 파일 {len(self._selection_keys):,}개를 선택했습니다. " +
                            (f"즐겨찾기 {protected:,}개는 제외했습니다. " if protected else "") +
                            (f"파일 없음·확인 불가 {unavailable:,}개는 제외했습니다. " if unavailable else "") +
                            ("한 번에 최대 2,000개를 선택할 수 있습니다." if overflow else "")).strip()
        else:
            self._status = ""
        self.changed.emit()

    @Slot(str, result=bool)
    def canSelect(self, key):
        if self._closed or key not in self.model._keys:
            return False
        selectable, _, _ = self._repository.selectable_keys((key,))
        return bool(selectable)

    @Slot()
    def clearSelection(self):
        if self._duplicate_return is not None and self._duplicate_return[1]:
            self._duplicate_return = (self._duplicate_return[0], [])
        if self._selection_keys:
            self._selection_keys.clear()
            self._batch_selection_changed()
            if self._status:
                self._status = ""
                self.changed.emit()

    def _batch_selection_changed(self):
        self._copy_picks.intersection_update(self._selection_keys)
        # In the duplicate view a photo is picked by clicking it, without switching selecting on
        # first. Once nothing is picked (it was put away, or let go) the bar that came with the
        # pick goes too; it stays only for someone who switched selecting on with its button.
        if self._duplicate_only and self._selection_mode and not self._selection_explicit and not self._selection_keys:
            self._selection_mode = False
        self._selection_revision += 1
        self._selected_keys_order = sorted(self._selection_keys, key=lambda key: self.model._positions.get(key, -1))
        self.selectionChanged.emit()

    def deletionManifest(self, keys):
        # Called on the management worker; filesystem checks never run in QML.
        return self._repository.deletion_manifest(keys)

    def alikeManifest(self, key):
        # Called on the management worker: it reads both photos to compare them.
        return self._repository.alike_manifest(key)

    def _alike(self, key):
        """The duplicate view shows this photo only as alike ('비슷함'): in a group, neither kept nor a copy."""
        if not self._duplicate_only or not isinstance(key, str) or not key:
            return False
        position = self.model._positions.get(key)
        if position is None or not 0 <= position < len(self.model._rows):
            return False
        row = self.model._rows[position]
        return (row.get("key") == key and bool(row.get("group")) and not row.get("keeper")
                and not row.get("copy") and not row.get("missing"))

    @Property(bool, notify=changed)
    def selectedAlike(self):
        """The photo open in the preview is one the duplicate view shows as '비슷함'."""
        return self._alike(self.selectedKey)

    def alikeKeys(self, keys):
        """Which of these keys the duplicate view shows as '비슷함' (ManagementController routes them)."""
        return [key for key in keys if self._alike(key)]

    def loadedAlikeKeys(self):
        """Every '비슷함' photo the duplicate view has loaded, in the order shown."""
        if not self._duplicate_only:
            return []
        return [row["key"] for row in self.model._rows if self._alike(row.get("key"))]

    @Property(int, notify=duplicateGroupsChanged)
    def alikeCount(self):
        """How many '비슷함' photos the cards on screen hold."""
        return sum(1 for group in self._duplicate_groups for item in group["items"]
                   if not item["keeper"] and not item["copy"] and not item["missing"])

    def listSettled(self):
        """The list is not being read: what it shows is what is there."""
        return not self.model.busy and self._duplicate_hold is None

    def presentKey(self, key):
        """The key a photo of this list has now, after the list was read again; "" when it is not listed.

        A key starts with the number of the reading it came from ("g<n>_"), so
        every key changes when files were put away. The rest names the photo.
        """
        match = re.fullmatch(r"g[0-9]+_(.+)", key) if isinstance(key, str) else None
        if match is None:
            return ""
        present = f"g{self._generation}_{match[1]}"
        return present if present in self.model._keys else ""

    def removeDeleted(self, keys):
        """Take recycled files out of the shown list without reloading it.

        Returns False when the list has to be reloaded instead: the view
        changed since the files were chosen, a page is still loading, or the
        filter itself depends on which copies remain.
        """
        forget = getattr(self._repository, "forget", None)
        if (self._closed or not callable(forget) or self._duplicate_only or self._navigation is not None
                or not isinstance(keys, (list, tuple)) or not keys):
            return False
        prefix = f"g{self._generation}_"
        if any(not isinstance(key, str) or not key.startswith(prefix) for key in keys):
            return False
        present = [key for key in dict.fromkeys(keys) if key in self.model._keys]
        gone = set(present)
        # Where the opened item sits now, counted in rows that will remain.
        opened = self._selection_key or self.selectedKey
        successor = None
        if opened in gone:
            position = self.model._positions.get(opened, 0)
            successor = position - sum(1 for key in gone if self.model._positions[key] < position)
        if not present or not self.model.removeKeys(present):
            return False
        forget(present, self._generation)
        if self._selection_keys & gone:
            self._selection_keys -= gone
            self._batch_selection_changed()
        if successor is not None:
            # Open the photo that took the place at once. Waiting for the grid to
            # move its highlight left a moment with nothing selected, and a count
            # arriving in that moment closed a preview that had just come back.
            self._selection_serial += 1
            self._selected = {}
            self._selection_key = ""
            self._busy = False
            if self.model._rows:
                self.selectItem(self.model._rows[min(successor, len(self.model._rows) - 1)]["key"])
        # Counts beside the filters include the files that just left.
        self._request_favorite_count()
        facets = getattr(self._repository, "_has_tweet_facets", True)
        self._authors_loaded = not facets
        self._duplicate_counts_loaded = False
        actions = ("authors", "duplicate_counts") if facets else ("duplicate_counts",)
        with self._condition:
            for action in actions:
                stamp = str(self._duplicate_count_stamp) if action == "duplicate_counts" else ""
                self._interactive.append((action, self._generation, self._selection_serial, stamp))
            self._condition.notify_all()
        self.changed.emit()
        return True

    @Slot(str)
    def selectItem(self, key):
        if key not in self.model._keys or self._closed:
            return
        cancelled_navigation = self._navigation is not None
        if cancelled_navigation:
            self._navigation = None
            self._busy = False
        # Synchronizing the grid highlight with an open preview must not queue
        # the same selection again or clear its media while it is loading.
        if key == self._selection_key and (self._busy or self.selectedKey == key):
            if cancelled_navigation:
                self._status = ""
                self.changed.emit()
            return
        self._selection_serial += 1
        self._selection_key = key
        self._preserve_status_serial = 0
        # Drop the open file before the catalog read. Keeping it made the video
        # player stay in PlayingState after the next item was a photo or GIF.
        self._selected = {}
        self._busy = True
        if not self._exclusive:
            self._status = ""
        with self._condition:
            self._interactive = deque(item for item in self._interactive if item[0] != "select")
            self._interactive.append(("select", self._generation, self._selection_serial, key))
            self._condition.notify_all()
        self.changed.emit()

    @Slot(result=bool)
    def previousItem(self):
        return self._navigate(-1)

    @Slot(result=bool)
    def nextItem(self):
        return self._navigate(1)

    def _navigate(self, direction):
        if self._closed or self._busy:
            return False
        current = self.selectedIndex
        target = current + direction
        if current < 0 or target < 0:
            return False
        if target < self.model.count:
            self.selectItem(self.model._rows[target]["key"])
            return True
        if (direction < 0 or self.model._exhausted or target >= self.model.total):
            return False
        # The next page belongs to the existing filtered/sorted model. Keep
        # this photo visible while its asynchronous reader fetches the page.
        self._navigation = (self._generation, self._selection_serial, self.selectedKey, target)
        self._busy = True
        self._status = "다음 사진을 불러오는 중…"
        if not self.model.busy:
            self.model.loadMore()
        self.changed.emit()
        return True

    @Slot()
    def _model_changed(self):
        if self._closed:
            return
        self._rebuild_duplicate_groups()
        pending = self._navigation
        if pending is not None and not self.model.busy:
            self._navigation = None
            generation, serial, key, target = pending
            if generation == self._generation and serial == self._selection_serial and key == self.selectedKey:
                self._busy = False
                if target < self.model.count:
                    self.selectItem(self.model._rows[target]["key"])
                    return
                self._status = self.model.error or "마지막 사진입니다."
        self.changed.emit()

    def _action(self, action):
        if self._closed or self._busy or not self.selectedKey:
            return
        self._busy = True
        with self._condition:
            self._interactive.append((action, self._generation, self._selection_serial, self.selectedKey))
            self._condition.notify_all()
        self.changed.emit()

    @Slot()
    def openSelected(self):
        self._action("open")

    @Slot()
    def openSource(self):
        self._action("source")

    @Slot()
    def revealSelected(self):
        self._action("reveal")

    def _same_catalog(self, epoch):
        check = getattr(self._repository, "same_catalog", None)
        if epoch is None or not callable(check):
            return self._repository.current() is not None
        return bool(check(epoch))

    def _emit(self, generation, serial, action, selection, message, epoch):
        self._delivered.emit((generation, serial, action, selection, message, epoch))

    def _perform(self, action, generation, serial, key, epoch):
        if action in _EXCLUSIVE_ACTIONS and not self._same_catalog(epoch):
            self._emit(generation, serial, action, None, _CATALOG_MOVED, epoch)
            return
        if action not in _EXCLUSIVE_ACTIONS and self._repository.current(generation) is None:
            return
        selection, message = None, ""
        try:
            if action == "authors":
                reader = getattr(self._repository, "authors", None)
                selection = reader(generation) if callable(reader) else []
            elif action in ("duplicate_counts", "favorite_count"):
                reader = getattr(self._repository, action, None)
                selection = (key, reader(generation) if callable(reader) else 0)
            elif action == "distinct_counts":
                reader = getattr(self._repository, "distinct_counts", None)
                selection = reader(generation) if callable(reader) else 0
            elif action == "statistics":
                reader = getattr(self._repository, "overview", None)
                selection = reader(generation) if callable(reader) else None
            elif action == "scan_duplicates":
                def on_progress(cur, tot):
                    message = ("사진 비교·중복 묶음 정리 중…" if cur == tot else
                               f"사진 확인 중… ({cur:,} / {tot:,})")
                    self._emit(generation, serial, "scan_progress", (cur, tot), message, epoch)
                def on_compare(cur, tot):
                    self._emit(generation, serial, "scan_progress", (cur, tot + 1),
                               f"화질만 다른 같은 사진인지 확인 중… ({cur:,} / {tot:,})", epoch)
                near = bool(getattr(self, "_duplicate_near", False))
                try:
                    if near:
                        count = self._repository.scan_duplicates(generation, progress_callback=on_progress,
                                                                 epoch=epoch, near=True, compare_callback=on_compare)
                    else:
                        count = self._repository.scan_duplicates(generation, progress_callback=on_progress, epoch=epoch)
                except RuntimeError as exc:
                    selection, message = None, _safe_ui_error(exc, "중복 검사를 끝내지 못했습니다. 폴더를 확인한 뒤 다시 시도해 주세요.")
                else:
                    if not self._same_catalog(epoch):
                        selection, message = None, _CATALOG_MOVED
                    else:
                        selection = count
                        kind = "중복 후보" if near else "완전히 같은 사진"
                        message = f"{kind} {count:,}장을 찾았습니다." if count else (
                            "중복 후보가 없습니다." if near else "완전히 같은 사진이 없습니다.")
            elif action == "sync_folder":
                # The 폴더 정리 tab reads its folder again (qt_local_folder).
                try:
                    selection = self._repository.sync_folder(generation, epoch=epoch)
                except RuntimeError as exc:      # fixed texts: a stop, or a folder that cannot be read
                    selection, message = None, _safe_ui_error(exc, "폴더를 읽지 못했습니다.")
                except Exception:
                    selection, message = None, "폴더를 읽지 못했습니다. 폴더를 확인한 뒤 다시 시도해 주세요."
            elif action == "select":
                selection = self._repository.selected(key, generation)
                if selection is None:
                    message = "사진을 다시 선택해 주세요."
            elif action == "reselect":
                selection = self._repository.selected(key, generation)
            else:
                message = self._repository.action(key, generation, action)
        except Exception:
            if action == "authors":
                selection = []
            elif action in ("duplicate_counts", "favorite_count"):
                selection = (key, 0)
            elif action == "distinct_counts":
                selection = 0
            elif action == "statistics":
                selection = {"error": _STATISTICS_ERROR}
            elif action == "reselect":
                selection = None
            else:
                message = "사진 정보를 읽지 못했습니다." if action == "select" else "열지 못했습니다. 파일과 기본 앱을 확인해 주세요."
        self._emit(generation, serial, action, selection, message, epoch)

    def _work(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closed or self._pending)
                if self._closed:
                    return
                action, generation, serial, key, epoch = self._unpack(self._pending.popleft())
            self._perform(action, generation, serial, key, epoch)

    def _work_interactive(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closed or self._interactive)
                if self._closed:
                    return
                action, generation, serial, key, epoch = self._unpack(self._interactive.popleft())
            self._perform(action, generation, serial, key, epoch)

    @staticmethod
    def _unpack(item):
        action, generation, serial, key = item[:4]
        epoch = item[4] if len(item) > 4 else None
        return action, generation, serial, key, epoch

    def _reselect(self):
        """Read the opened item again; a finished job may have changed its file."""
        key = self.selectedKey
        if self._closed or not key:
            return
        with self._condition:
            self._interactive.append(("reselect", self._generation, self._selection_serial, key))
            self._condition.notify_all()

    def _settle(self, message, *, reload):
        """Show a finished job's result.

        The list is reloaded only when its filter depends on what the job
        changed. Otherwise the scroll position and an open preview stay.
        """
        if reload:
            self._refresh(reload_authors=False, status=message, keep_place=self._duplicate_only)
            return
        self._status = message
        self._reselect()
        self.changed.emit()

    @Slot()
    def _release_exclusive(self):
        self._exclusive = ""
        self._dup_current = 0
        self._dup_total = 0
        self.duplicateScanProgress.emit(0, 0)

    @Slot(object)
    def _accept(self, result):
        generation, serial, action, selection, message = result[:5]
        epoch = result[5] if len(result) > 5 else None
        if self._closed:
            return
        catalog_job = action in _EXCLUSIVE_ACTIONS or action == "scan_progress"
        if catalog_job:
            if not self._same_catalog(epoch):
                if action in _EXCLUSIVE_ACTIONS:
                    self._release_exclusive()
                    self._status = message or _CATALOG_MOVED
                    self.changed.emit()
                return
        elif action != "forget_folder" and generation != self._generation:
            return
        if self._job_finished(action, selection, message):
            return
        if action == "scan_progress":
            curr, tot = selection
            self._dup_current = curr
            self._dup_total = tot
            cancel = getattr(self._repository, "_duplicate_cancel", None)
            if not (cancel is not None and cancel.is_set()):
                self._status = message
            self.duplicateScanProgress.emit(curr, tot)
            self.changed.emit()
            return
        if action == "authors":
            self._authors = list(selection) if isinstance(selection, (list, tuple)) else []
            self._authors_loaded = True
            self.authorsChanged.emit()
            self.changed.emit()
            return
        if action == "favorite_count":
            stamp, count = selection
            if stamp != str(self._favorite_count_stamp):
                return
            self._favorite_count_loaded = True
            count = count if type(count) is int and count >= 0 else 0
            if count != self._favorite_count:
                self._favorite_count = count
                self.changed.emit()
            return
        if action == "duplicate_counts":
            stamp, count = selection if isinstance(selection, tuple) and len(selection) == 2 else ("", selection)
            if stamp != str(self._duplicate_count_stamp):
                return                  # read before a duplicate scan that ended since: its count stands
            self._duplicate_counts_loaded = True
            count = int(count) if isinstance(count, int) else 0
            if count != self._duplicate_count:
                self._duplicate_count = count
                self.duplicateCountChanged.emit()
                self.changed.emit()
            return
        if action == "distinct_counts":
            self._distinct_counts_loaded = True
            count = int(selection) if isinstance(selection, int) else 0
            if count != self._distinct_count:
                self._distinct_count = count
                self.duplicateDistinctChanged.emit()
            return
        if action == "statistics":
            self._statistics_wanted = False
            self.statisticsLoaded.emit(selection if isinstance(selection, dict) else {"error": _STATISTICS_ERROR})
            return
        if action == "scan_duplicates":
            dup_synced = bool(getattr(self._repository, "_dup_synced_changes", False))
            if hasattr(self._repository, "_dup_synced_changes"):
                self._repository._dup_synced_changes = False
            self._release_exclusive()
            if dup_synced:
                self._counts_loaded = False
            if not isinstance(selection, int):
                if dup_synced:
                    self._settle(message, reload=True)
                else:
                    self._status = message
                    self.changed.emit()
                return
            self._duplicate_count = selection
            self._duplicate_count_stamp += 1
            self._duplicate_counts_loaded = True
            self.duplicateCountChanged.emit()
            self._settle(message, reload=self._duplicate_only or dup_synced)
            return
        if action == "reselect":
            if (serial == self._selection_serial and isinstance(selection, dict)
                    and selection.get("key") == self.selectedKey):
                self._selected = selection
                self.changed.emit()
            return
        if serial != self._selection_serial:
            return
        if action == "select":
            self._selected = selection or {}
        self._busy = False
        # Browsing while a scan runs must not replace the scan's progress line.
        if action == "select":
            preserve = (serial == self._preserve_status_serial)
            self._preserve_status_serial = 0
        else:
            preserve = False
        if not (action in {"select", "open", "reveal", "source"} and not message and (self._exclusive or preserve)):
            self._status = message
        self.changed.emit()

    @Slot(result=bool)
    def shutdown(self):
        if self._closing:
            return self._shutdown_complete
        self._closing = True
        with self._condition:
            self._closed = True
            self._pending.clear()
            self._interactive.clear()
            self._navigation = None
            self._condition.notify_all()
        if hasattr(self._repository, "cancel_duplicate_scan"):
            self._repository.cancel_duplicate_scan()
        self._repository.configure(None)
        self.provider.close()
        self.model.shutdown(timeout=0)
        self.changed.emit()
        self._shutdown_timer.start()
        self._poll_shutdown()
        return self._shutdown_complete

    @Slot()
    def _poll_shutdown(self):
        if not self._closing or self._shutdown_complete:
            return
        if (self._worker.is_alive() or self._interactive_worker.is_alive() or self.model._worker.is_alive() or
                not self.provider.wait_for_idle(timeout=0) or not self.provider.join_workers(timeout=0)):
            return
        self._shutdown_timer.stop()
        self._shutdown_complete = True
        self.shutdownFinished.emit()
