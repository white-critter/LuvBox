"""Local media catalog and run history, independent of download archives.

No cookies, media request URLs, or arbitrary tweet metadata are stored. Old archive rows are
read-only inputs. Legacy file modification times are never called save times.
"""

from __future__ import annotations

import bisect
import functools
import json
import math
import os
import re
import sqlite3
import stat
import uuid
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .clip_model import ACTIVE_MODEL_ID, CATEGORY_NAMES, LEGACY_MODEL_ID, embedding_bytes
from .file_safety import is_reparse_or_link, normalize_tag as _normalize_tag, regular_file_stat
from .storage import (_RECORD_FOLDERS, StoragePaths, _DamagedDatabase, _feedback_to_tag_feedback,
                      migrate_legacy_databases, prepare_storage, records_root)
from .user_errors import UserFacingError


_KOREA = timezone(timedelta(hours=9))
_MODES = {"author", "date", "flat"}
_TYPES = {"photo", "video", "animated_gif"}
_HISTORY_HELP = "저장 내역을 읽거나 기록하지 못했습니다. 저장 폴더의 권한과 다른 실행 중인 작업을 확인해 주세요."
_INTERRUPTED_MESSAGE = "이전 작업이 비정상 종료되어 중단으로 정리했습니다. 받은 파일과 진행 수치는 그대로입니다."
_ENTRY = re.compile(r"(?:twitter)?([0-9]{1,20})_(?:(video|animated_gif|gif)_)?([0-9]{1,5})\Z")
_FILENAME = re.compile(r"(?:[A-Za-z0-9_]{1,15}_)?([0-9]{1,20})_(?:(video|gif|animated_gif)_)?([0-9]{1,5})\.(jpg|jpeg|png|webp|gif|mp4)\Z", re.I | re.ASCII)
_ARCHIVES = {"author": ".luvbox-archive.sqlite3",
             "date": ".luvbox-archive.date.sqlite3",
             "flat": ".luvbox-archive.flat.sqlite3"}
# Rows per write transaction while importing; small enough that a concurrent
# download's single-row write never waits near SQLite's busy timeout.
_WRITE_BATCH = 200
# Legacy catalogs can have an empty source link on every row. Fill them in
# short commits so opening the catalog does not hold the write lock for one
# table-wide update.
_SOURCE_URL_BATCH = 500
_RUN_FIELDS = {"saved", "skipped", "size_skipped", "visited", "last_tweet_id",
               "last_posted_at", "message"}
_COUNTERS = {"saved", "skipped", "size_skipped", "visited"}
_TWEET_TEXT_LIMIT = 5000
# Catalog rows joined with what is known per tweet (Like order and text).
_JOINED = ("media LEFT JOIN likes ON likes.tweet_id=media.tweet_id "
           "LEFT JOIN tweets ON tweets.tweet_id=media.tweet_id")
# Sort orders for the records list. Like order exists only for tweets a run
# has walked since 1.8.0; the rest follow in tweet order.
_ORDERS = {
    "saved": "COALESCE(media.saved_at,media.posted_at,'') DESC,media.tweet_id DESC",
    "liked": "likes.like_key IS NULL,likes.like_key DESC,media.tweet_id DESC",
    "posted": "COALESCE(media.posted_at,'') DESC,media.tweet_id DESC",
    "posted_oldest": "media.posted_at IS NULL,media.posted_at,media.tweet_id",
}
# Follow the default page sort, including its identity tie-breakers. Keep
# optional date sorts unindexed to bound catalog size and bulk-write cost.
_MEDIA_READ_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS media_saved_order ON media("
    "COALESCE(saved_at,posted_at,'') DESC,tweet_id DESC,num,folder_mode,media_type,(path=''))",
    "CREATE INDEX IF NOT EXISTS media_author ON media(author COLLATE NOCASE)",
    # Usually empty: every catalog open probes this migration condition.
    "CREATE INDEX IF NOT EXISTS media_source_url_missing ON media(source_url) WHERE source_url=''",
    *(("CREATE INDEX IF NOT EXISTS media_path_nocase ON media(path COLLATE NOCASE)",)
      if os.name == "nt" else ()),
)
_PERIOD_FIELDS = {"posted": "media.posted_at", "saved": "media.saved_at"}
# The five default AI tags. Any tag can be an AI tag now (see ai_profile); these
# names still decide what an old single-label "none of these" answer meant.
_AI_CATEGORIES = frozenset(CATEGORY_NAMES)
_TAG_LIMIT = 50
# Photos a scoring pass writes in one transaction.
_LABEL_CHUNK = 200
# The empty AI row: a classification looked at the photo and gave it no AI tag. Up to
# 1.11.9 "none of these" stored it as source='confirmed'; it is the same mark.
_LOOKED_AT = ("INSERT INTO media_tags(folder_mode, tweet_id, num, media_type, tag, source, created_at) "
              "VALUES (?,?,?,?,'','ai',?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) "
              "DO UPDATE SET source='ai'")
# 'retry' runs download chosen missing files by tweet, not the Like list.
_SCAN_MODES = {"full", "quick", "retry"}
_DELETION_STATUSES = {"pending", "recycled", "failed", "cancelled", "interrupted"}


class HistoryError(UserFacingError, RuntimeError):
    """A fixed application error; source exceptions may include user paths."""


class CatalogDamaged(HistoryError):
    """The records database file itself is damaged; it can be rebuilt."""


_DAMAGED_HELP = ("저장 기록이 손상되어 복구가 필요합니다. 저장 화면의 ‘기록 복구’로 고칠 수 있습니다. "
                 "사진·영상과 중복 방지 기록은 그대로 있습니다.")
# SQLITE_CORRUPT and SQLITE_NOTADB, including their extended codes.
_DAMAGED_CODES = {11, 26}


def _identity_chunks(identities, size=200):
    """Yield ``(VALUES clause, params)`` for ``(folder, tweet, num, type)`` rows."""
    items = list(identities)
    for start in range(0, len(items), size):
        chunk = items[start:start + size]
        params = tuple(part for ident in chunk for part in tuple(ident)[:4])
        if len(params) != len(chunk) * 4:
            raise HistoryError(_HISTORY_HELP)
        yield ",".join("(?,?,?,?)" for _ in chunk), params


def _catalog_damage(error: sqlite3.DatabaseError, database=None) -> bool:
    if (getattr(error, "sqlite_errorcode", 0) or 0) & 0xFF in _DAMAGED_CODES:
        return True
    # SQLite can report damaged cells as a constraint violation or Python's
    # UTF-8 decoding error without SQLITE_CORRUPT. Verify only those error
    # paths; locks, ordinary SQL failures and healthy reads need no scan.
    ambiguous = isinstance(error, sqlite3.IntegrityError) or (
        isinstance(error, sqlite3.OperationalError) and str(error).startswith("Could not decode to UTF-8"))
    if database is None or not ambiguous:
        return False
    try:
        checked = database.execute("PRAGMA quick_check").fetchall()
    except sqlite3.DatabaseError as verification:
        return (getattr(verification, "sqlite_errorcode", 0) or 0) & 0xFF in _DAMAGED_CODES
    return len(checked) != 1 or checked[0][0] != "ok"


def _safe(method):
    @functools.wraps(method)
    def call(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except HistoryError:
            raise
        except sqlite3.DatabaseError as exc:
            owner = args[0] if args else None
            database = getattr(owner, "_db", None)
            if database is None:
                database = getattr(getattr(owner, "_store", None), "_db", None)
            if _catalog_damage(exc, database):
                raise CatalogDamaged(_DAMAGED_HELP) from None
            raise HistoryError(_HISTORY_HELP) from None
        except _DamagedDatabase as exc:
            # A catalog damaged under its pre-rename name fails the copy's
            # integrity check before it can be opened; repair reads that file.
            if getattr(exc, "database", None) == ".luvbox-history.sqlite3":
                raise CatalogDamaged(_DAMAGED_HELP) from None
            raise HistoryError(_HISTORY_HELP) from None
        except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
            raise HistoryError(_HISTORY_HELP) from None
    return call


def _within(path: Path, folder: Path) -> bool:
    """``path.is_relative_to(folder)`` for absolute paths, by string prefix.

    Python 3.12 builds and compares every parent folder; with several checks
    per file that dominated refreshing a large library. The comparison stays
    lexical and case-insensitive on Windows, exactly like pathlib's.
    """
    child, parent = str(path), str(folder)
    if not (os.path.isabs(child) and os.path.isabs(parent)):
        return path.is_relative_to(folder)
    if os.name == "nt":
        child, parent = child.lower(), parent.lower()
    return child == parent or child.startswith(parent if parent.endswith(os.sep) else parent + os.sep)


_IDENTITY_COLUMNS = ("media.num", "media.folder_mode", "media.media_type")


def _ordered_after(columns, descending, values):
    """Rows strictly later than ``values`` in this mixed-direction order."""
    parts, params = [], []
    for index, value in enumerate(values):
        op = "<" if descending[index] else ">"
        terms = [f"{columns[earlier]} = ?" for earlier in range(index)]
        terms.append(f"{columns[index]} {op} ?")
        parts.append("(" + " AND ".join(terms) + ")")
        params.extend(values[:index])
        params.append(value)
    return "(" + " OR ".join(parts) + ")", tuple(params)


def _text_key(*values) -> str:
    """First non-NULL text, matching SQLite COALESCE. Empty text is kept."""
    for value in values:
        if value is None:
            continue
        if not isinstance(value, str) or len(value) > 64:
            raise HistoryError(_HISTORY_HELP)
        return value
    return ""


def _cursor_identity(number, mode, media_type):
    if (isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= 10000
            or mode not in _MODES or media_type not in _TYPES):
        raise HistoryError(_HISTORY_HELP)
    return number, mode, media_type


def page_cursor(row, order: str):
    """Sort position of one catalog row. The next gallery page starts after it.

    Offset pages move when a save inserts newer rows at the front. The gallery
    keeps this cursor so scrolling continues the list the person is already seeing.
    """
    if order not in _ORDERS or not hasattr(row, "keys"):
        raise HistoryError(_HISTORY_HELP)
    tweet_id = str(row["tweet_id"] if "tweet_id" in row.keys() else "")
    if not re.fullmatch(r"[0-9]{1,20}", tweet_id):
        raise HistoryError(_HISTORY_HELP)
    identity = _cursor_identity(row["num"], row["folder_mode"], row["media_type"])
    if order == "saved":
        return (order, _text_key(row["saved_at"], row["posted_at"]), tweet_id, *identity)
    if order == "posted":
        return (order, _text_key(row["posted_at"]), tweet_id, *identity)
    if order == "posted_oldest":
        posted = row["posted_at"]
        return (order, int(posted is None), _text_key(posted), tweet_id, *identity)
    like = row["like_key"] if "like_key" in row.keys() else None
    if like is None:
        return (order, 1, tweet_id, *identity)
    if isinstance(like, bool) or not isinstance(like, (int, float)) or not math.isfinite(float(like)):
        raise HistoryError(_HISTORY_HELP)
    return (order, 0, float(like), tweet_id, *identity)


def _after_clause(order, cursor):
    if cursor is None:
        return "", ()
    if not isinstance(cursor, tuple) or not cursor or cursor[0] != order:
        raise HistoryError(_HISTORY_HELP)
    if order in {"saved", "posted"}:
        if len(cursor) != 6 or not isinstance(cursor[1], str):
            raise HistoryError(_HISTORY_HELP)
        if not re.fullmatch(r"[0-9]{1,20}", cursor[2]):
            raise HistoryError(_HISTORY_HELP)
        _text_key(cursor[1])
        identity = _cursor_identity(*cursor[3:])
        column = ("COALESCE(media.saved_at,media.posted_at,'')" if order == "saved"
                  else "COALESCE(media.posted_at,'')")
        clause, params = _ordered_after((column, "media.tweet_id", *_IDENTITY_COLUMNS),
                                        (True, True, False, False, False),
                                        (cursor[1], cursor[2], *identity))
        # Leading bound lets SQLite seek on media_saved_order instead of scanning from row 0.
        return f"({column} <= ? AND {clause})", (cursor[1], *params)
    if order == "posted_oldest":
        if len(cursor) != 7 or cursor[1] not in (0, 1) or not isinstance(cursor[2], str):
            raise HistoryError(_HISTORY_HELP)
        if not re.fullmatch(r"[0-9]{1,20}", cursor[3]):
            raise HistoryError(_HISTORY_HELP)
        _text_key(cursor[2])
        identity = _cursor_identity(*cursor[4:])
        clause, params = _ordered_after(("(media.posted_at IS NULL)", "COALESCE(media.posted_at,'')",
                                         "media.tweet_id", *_IDENTITY_COLUMNS),
                                        (False, False, False, False, False, False),
                                        (cursor[1], cursor[2], cursor[3], *identity))
        return f"((media.posted_at IS NULL) >= ? AND {clause})", (cursor[1], *params)
    if order != "liked":
        raise HistoryError(_HISTORY_HELP)
    if cursor[1] == 1:
        if len(cursor) != 6 or not re.fullmatch(r"[0-9]{1,20}", str(cursor[2])):
            raise HistoryError(_HISTORY_HELP)
        identity = _cursor_identity(*cursor[3:])
        clause, params = _ordered_after(("(likes.like_key IS NULL)", "media.tweet_id", *_IDENTITY_COLUMNS),
                                        (False, True, False, False, False),
                                        (1, cursor[2], *identity))
        return f"((likes.like_key IS NULL) >= ? AND {clause})", (1, *params)
    if (cursor[1] != 0 or len(cursor) != 7 or isinstance(cursor[2], bool)
            or not isinstance(cursor[2], (int, float)) or not math.isfinite(float(cursor[2]))
            or not re.fullmatch(r"[0-9]{1,20}", str(cursor[3]))):
        raise HistoryError(_HISTORY_HELP)
    identity = _cursor_identity(*cursor[4:])
    clause, params = _ordered_after(("(likes.like_key IS NULL)", "likes.like_key", "media.tweet_id", *_IDENTITY_COLUMNS),
                                    (False, True, True, False, False, False),
                                    (0, float(cursor[2]), cursor[3], *identity))
    return f"((likes.like_key IS NULL) >= ? AND {clause})", (0, *params)


def _now() -> str:
    return datetime.now(_KOREA).isoformat(timespec="microseconds")


def _posted(value) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise ValueError("invalid date")
    if value.tzinfo is None:
        # gallery-dl's legacy tweet dates are naive UTC datetimes.
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_KOREA).isoformat(timespec="seconds")


def _estimated_posted(tweet_id: str) -> str | None:
    value = int(tweet_id)
    if not 2**22 <= value <= 2**63 - 1:
        return None
    milliseconds = (value >> 22) + 1_288_834_974_657
    posted = datetime.fromtimestamp(milliseconds / 1000, timezone.utc)
    if posted > datetime.now(timezone.utc) + timedelta(days=1):
        return None
    return _posted(posted)


def _clean_text(value, limit=2000) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(char for char in value[:limit] if ord(char) >= 32 and ord(char) != 127)


# One file can have a record per folder layout: a photo saved by author folder,
# moved into one folder and met again by a flat save has two records with the
# same path. Everything a person looks at counts files, so one record stands
# for the file and the others are left out (see _precedes and _shadowed).
_MODE_LIST = "('author','date','flat')"
# Windows names files without regard to case.
_SAME_TEXT = " COLLATE NOCASE" if os.name == "nt" else ""


def _precedes(first: str, second: str) -> str:
    """SQL: record ``first`` stands for their shared file or media before ``second``.

    The record with a save time comes first, then the earlier save, then a
    fixed order of layout and attachment. The order is total within a tweet,
    so exactly one record of a file is first, and it stays first when a later
    save in another layout adds a record without a save time.
    """
    return (
        f"(({first}.saved_at IS NOT NULL AND {second}.saved_at IS NULL) OR "
        f"(({first}.saved_at IS NULL)=({second}.saved_at IS NULL) AND "
        f"(COALESCE({first}.saved_at,''),{first}.folder_mode,{first}.num,{first}.media_type) < "
        f"(COALESCE({second}.saved_at,''),{second}.folder_mode,{second}.num,{second}.media_type)))"
    )


def _shadowed(alias: str, twin: str = "twin") -> str:
    """SQL: another record already stands for the file this record points at.

    File names begin with their tweet ID, so only that tweet's records can
    hold the same path; the layout list lets SQLite use the primary key. A
    record never precedes itself, so it needs no exclusion here.
    """
    return (
        f"({alias}.path!='' AND EXISTS (SELECT 1 FROM media AS {twin} "
        f"WHERE {twin}.folder_mode IN {_MODE_LIST} AND {twin}.tweet_id={alias}.tweet_id "
        f"AND +{twin}.path={alias}.path{_SAME_TEXT} AND {_precedes(twin, alias)}))"
    )


def _listed(alias: str) -> str:
    """SQL: a record that has a file and stands for it."""
    return f"({alias}.path!='' AND NOT {_shadowed(alias)})"


_LISTED_DUPLICATE_MEMBERS = (
    "FROM image_hashes h JOIN media m ON m.folder_mode=h.folder_mode AND m.tweet_id=h.tweet_id "
    "AND m.num=h.num AND m.media_type=h.media_type WHERE h.cluster_id>0 AND " + _listed("m")
)


def _fileless_elsewhere(alias: str) -> str:
    """SQL: a record without a file that the gallery leaves out.

    Its media has a file under another layout, an earlier file-less record
    stands for the media, or the person removed it through another layout's
    record (declined, or sent to the Recycle Bin). The record itself can match
    only through the last two, which hide it on their own already.
    """
    receipt = (
        "other.last_path!='' AND EXISTS (SELECT 1 FROM deletion_items WHERE deletion_items.tweet_id=other.tweet_id "
        "AND deletion_items.num=other.num AND deletion_items.media_type=other.media_type "
        f"AND deletion_items.path=other.last_path{_SAME_TEXT} "
        "AND deletion_items.status IN ('recycled','interrupted') "
        f"AND ({alias}.missing_since='' OR COALESCE(deletion_items.finished_at,'')='' OR {alias}.missing_since<=deletion_items.finished_at) "
        "AND (other.missing_since='' OR COALESCE(deletion_items.finished_at,'')='' OR other.missing_since<=deletion_items.finished_at))"
    )
    return (
        f"(({alias}.path='')=1 AND EXISTS (SELECT 1 FROM media AS other WHERE other.folder_mode IN {_MODE_LIST} "
        f"AND other.tweet_id={alias}.tweet_id AND other.num={alias}.num AND other.media_type={alias}.media_type "
        f"AND (other.path!='' OR {_precedes('other', alias)} "
        f"OR other.record_source='declined' OR ({receipt}))))"
    )


def _on_file(mark: str, media: str = "media") -> str:
    """SQL: a row of a mark table (aliased ``mark``) set on any record of the file ``media`` points at.

    A favorite, a tag or a taught category belongs to the file, whichever of
    its records was shown when the person set it.
    """
    return (
        f"{mark}.folder_mode IN {_MODE_LIST} AND {mark}.tweet_id={media}.tweet_id AND ("
        f"({mark}.folder_mode={media}.folder_mode AND {mark}.num={media}.num AND {mark}.media_type={media}.media_type) "
        f"OR ({media}.path!='' AND EXISTS (SELECT 1 FROM media AS marked WHERE marked.folder_mode={mark}.folder_mode "
        f"AND marked.tweet_id={mark}.tweet_id AND marked.num={mark}.num AND marked.media_type={mark}.media_type "
        f"AND marked.path={media}.path{_SAME_TEXT})))"
    )


def _on_file_rowids(table: str, alias: str, extra: str = "") -> str:
    """SQL subquery yielding ``media.rowid`` values matching mark rows in ``table``."""
    return (
        f"SELECT m.rowid FROM {table} AS {alias} CROSS JOIN media AS m "
        f"ON m.folder_mode={alias}.folder_mode AND m.tweet_id={alias}.tweet_id "
        f"AND m.num={alias}.num AND m.media_type={alias}.media_type "
        f"WHERE +{alias}.folder_mode IN {_MODE_LIST}{extra} "
        "UNION "
        f"SELECT m.rowid FROM {table} AS {alias} CROSS JOIN media AS marked "
        f"ON marked.folder_mode={alias}.folder_mode AND marked.tweet_id={alias}.tweet_id "
        f"AND marked.num={alias}.num AND marked.media_type={alias}.media_type "
        f"CROSS JOIN media AS m ON m.folder_mode IN {_MODE_LIST} "
        f"AND m.tweet_id={alias}.tweet_id AND m.path=marked.path{_SAME_TEXT} "
        f"WHERE +{alias}.folder_mode IN {_MODE_LIST}{extra} AND marked.path!=''"
    )


def _ai_tag_predicate(media: str) -> str:
    """SQL with two ``?`` (the tag twice): the record carries this AI tag.

    An AI label (estimated or confirmed) belongs to the record it was given to;
    a tag the person typed belongs to the file, whichever record was shown.
    """
    return (
        f"(EXISTS (SELECT 1 FROM media_tags AS label WHERE label.folder_mode={media}.folder_mode "
        f"AND label.tweet_id={media}.tweet_id AND label.num={media}.num AND label.media_type={media}.media_type "
        "AND label.tag=? AND label.source IN ('ai','confirmed')) "
        f"OR EXISTS (SELECT 1 FROM media_tags AS mark WHERE {_on_file('mark', media)} "
        "AND +mark.source='user' AND +mark.tag=?))"
    )


def _other_file(alias: str, media: str) -> str:
    """SQL fragment after the join of ``h2``/``m2``: a listed record of a different file than ``media``."""
    return (
        f"{_listed('m2')} AND m2.path!={media}.path{_SAME_TEXT} "
        f"AND NOT (h2.folder_mode={alias}.folder_mode AND h2.tweet_id={alias}.tweet_id "
        f"AND h2.num={alias}.num AND h2.media_type={alias}.media_type)"
    )


def _exact_duplicate_exists(alias: str, media: str) -> str:
    """Correlated exact-hash twin check. ``alias`` is the hash row, ``media`` its record.

    Only the file hash counts. An equal perceptual hash used to count as well,
    which listed different pictures that merely look alike once reduced. The
    twin has to be another file: a second record of the same path is not one.
    """
    return (
        "EXISTS (SELECT 1 FROM image_hashes h2 "
        "JOIN media m2 ON m2.folder_mode=h2.folder_mode AND m2.tweet_id=h2.tweet_id "
        "AND m2.num=h2.num AND m2.media_type=h2.media_type "
        f"WHERE {alias}.file_hash!='' AND h2.file_hash={alias}.file_hash "
        f"AND h2.filesize={alias}.filesize AND {_other_file(alias, media)})"
    )


def _cluster_duplicate_exists(alias: str, media: str) -> str:
    """Correlated check that another file's listed record shares the same saved cluster_id."""
    return (
        f"{alias}.cluster_id > 0 AND EXISTS (SELECT 1 FROM image_hashes h2 "
        "JOIN media m2 ON m2.folder_mode=h2.folder_mode AND m2.tweet_id=h2.tweet_id "
        "AND m2.num=h2.num AND m2.media_type=h2.media_type "
        f"WHERE h2.cluster_id={alias}.cluster_id AND {_other_file(alias, media)})"
    )


def _duplicate_predicate(alias: str, media: str, *, has_cluster: bool) -> str:
    """True when a hash row shares a saved cluster or an exact twin with another file.

    SQLite evaluates CASE branches in order, so a stored cluster id uses the
    cluster index and does not run the unclustered exact-hash lookup.
    """
    exact = _exact_duplicate_exists(alias, media)
    if not has_cluster:
        return exact
    cluster = _cluster_duplicate_exists(alias, media)
    return f"(CASE WHEN {cluster} THEN 1 WHEN {alias}.cluster_id = 0 AND {exact} THEN 1 ELSE 0 END)=1"


def _author_fields(value) -> tuple[str, str]:
    """Only gallery-dl's tweet author is authoritative, never its `user`."""
    if not isinstance(value, dict):
        return "", ""
    name = value.get("name", "")
    name = name.lstrip("@") if isinstance(name, str) else ""
    ident = str(value.get("id") or "")
    return (name if re.fullmatch(r"[A-Za-z0-9_]{1,15}", name) else "",
            ident if re.fullmatch(r"[0-9]{1,20}", ident) else "")


def _date_folder(name: str) -> bool:
    try:
        return datetime.strptime(name, "%Y-%m-%d").strftime("%Y-%m-%d") == name
    except ValueError:
        return False


def _identity(row: dict) -> tuple[str, int, str]:
    return row["tweet_id"], row["num"], row["media_type"]


def _review_pending_items(value: str) -> set | None:
    """Validate skip memory for both the live catalog and snapshot merges."""
    items = set()
    try:
        values = json.loads(value)
        if not isinstance(values, list):
            return None
        for tweet_id, number, media_type in values:
            if (not isinstance(tweet_id, str) or not re.fullmatch(r"[0-9]{1,20}", tweet_id) or
                    type(number) is not int or not 1 <= number <= 10000 or media_type not in _TYPES):
                return None
            items.add((tweet_id, number, media_type))
    except (TypeError, ValueError):
        return None
    return items


def archive_key(tweet_id: str, number: int, media_type: str) -> str:
    """The worker's download-archive key for one media (without the prefix)."""
    return f"{tweet_id}_{number}" if media_type == "photo" else f"{tweet_id}_{media_type}_{number}"


_HASHTAG_TOKEN = re.compile(r"(?:^|(?<=\s))#(\w+)", re.UNICODE)


def _extract_hashtags(content: str) -> str:
    """Extract space-separated #tag tokens from tweet text for legacy backfill."""
    if not isinstance(content, str) or "#" not in content:
        return ""
    seen = []
    for match in _HASHTAG_TOKEN.finditer(content):
        tag = "#" + _clean_text(match.group(1), 140)
        if len(tag) > 1 and tag not in seen:
            seen.append(tag)
    return " ".join(seen)[:2000]


class HistoryStore:
    @_safe
    def __init__(self, account_dir: Path, *, media_dir: Path | None = None,
                 output_dir: Path | None = None, legacy_dir: Path | None = None):
        self.account_dir = Path(account_dir).expanduser().resolve()
        self.media_dir = Path(media_dir if media_dir is not None else account_dir).expanduser().resolve()
        self.output_dir = Path(output_dir if output_dir is not None else self.media_dir).expanduser().resolve()
        self.legacy_dir = Path(legacy_dir).expanduser() if legacy_dir is not None else None
        self._isolated_records = media_dir is not None
        self._folder_cache = None
        # This PC's live records and their backups are never media, even when
        # a chosen media folder happens to contain the app data folder.
        records = records_root().resolve()
        self._app_data = (records, records.parent / "backups")
        self.account_dir.mkdir(parents=True, exist_ok=True)
        migrate_legacy_databases(self.account_dir)
        self.path = self.account_dir / ".luvbox-history.sqlite3"
        self._db = sqlite3.connect(self.path, timeout=5)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.execute("PRAGMA journal_mode=WAL")
            # Flush WAL commits so progress is more durable after an OS crash.
            # Hardware/filesystem failures still cannot be fully guaranteed.
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.executescript(f"""
                CREATE TABLE IF NOT EXISTS media (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, author TEXT NOT NULL DEFAULT '',
                    filename TEXT NOT NULL DEFAULT '', posted_at TEXT, posted_source TEXT NOT NULL DEFAULT '',
                    saved_at TEXT, path TEXT NOT NULL DEFAULT '', filesize INTEGER,
                    status TEXT NOT NULL, record_source TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type)
                );
                CREATE INDEX IF NOT EXISTS media_posted ON media(posted_at);
                CREATE INDEX IF NOT EXISTS media_type ON media(media_type);
                CREATE INDEX IF NOT EXISTS media_path ON media(path);
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, folder_mode TEXT NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
                    saved INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0,
                    size_skipped INTEGER NOT NULL DEFAULT 0, visited INTEGER NOT NULL DEFAULT 0,
                    last_tweet_id TEXT NOT NULL DEFAULT '', last_posted_at TEXT,
                    message TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS catalog_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS likes (
                    tweet_id TEXT PRIMARY KEY, like_key REAL NOT NULL,
                    liked_after TEXT, liked_before TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS likes_order ON likes(like_key);
                CREATE TABLE IF NOT EXISTS tweets (
                    tweet_id TEXT PRIMARY KEY, content TEXT NOT NULL DEFAULT '',
                    hashtags TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS missing_choices (
                    tweet_id TEXT NOT NULL, num INTEGER NOT NULL, media_type TEXT NOT NULL,
                    ignored INTEGER NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(tweet_id, num, media_type)
                );
                CREATE TABLE IF NOT EXISTS deletion_items (
                    id TEXT PRIMARY KEY, batch_id TEXT NOT NULL,
                    tweet_id TEXT NOT NULL, num INTEGER NOT NULL, media_type TEXT NOT NULL,
                    folder_mode TEXT NOT NULL, path TEXT NOT NULL, filename TEXT NOT NULL,
                    filesize INTEGER, signature TEXT NOT NULL,
                    posted_at TEXT, author TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '', recycle_path TEXT NOT NULL DEFAULT '',
                    keep_deleted INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS deletion_created ON deletion_items(created_at);
                -- The library filter looks up each record's deletion receipt.
                CREATE INDEX IF NOT EXISTS deletion_identity ON deletion_items(tweet_id,num,media_type);
                CREATE TABLE IF NOT EXISTS favorites (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, created_at TEXT NOT NULL,
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type)
                );
                CREATE TABLE IF NOT EXISTS media_tags (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, tag TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'user', created_at TEXT NOT NULL,
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type, tag)
                );
                CREATE INDEX IF NOT EXISTS media_tags_lookup ON media_tags(tag);
                CREATE INDEX IF NOT EXISTS media_tags_source_tag ON media_tags(source, tag);
                CREATE TABLE IF NOT EXISTS ai_embeddings (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, embedding BLOB NOT NULL, confidence REAL,
                    updated_at TEXT NOT NULL, model_id TEXT NOT NULL DEFAULT '{LEGACY_MODEL_ID}',
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type)
                );
                CREATE TABLE IF NOT EXISTS ai_feedback (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, category TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type)
                );
                CREATE TABLE IF NOT EXISTS ai_unreadable (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, filesize INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type)
                );
                -- What the person said about one AI tag on one photo: +1 "yes", -1 "not this".
                -- A photo can carry several AI tags, so this replaces ai_feedback's single answer;
                -- ai_feedback is kept for older versions that read a merged snapshot.
                CREATE TABLE IF NOT EXISTS ai_tag_feedback (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, tag TEXT NOT NULL, label INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type, tag)
                );
                CREATE INDEX IF NOT EXISTS ai_tag_feedback_tag ON ai_tag_feedback(tag, label);
                CREATE TABLE IF NOT EXISTS image_hashes (
                    folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, num INTEGER NOT NULL,
                    media_type TEXT NOT NULL, filesize INTEGER NOT NULL,
                    file_hash TEXT NOT NULL, dhash TEXT NOT NULL, cluster_id INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(folder_mode, tweet_id, num, media_type)
                );
                CREATE INDEX IF NOT EXISTS image_hashes_dhash ON image_hashes(dhash);
                CREATE INDEX IF NOT EXISTS image_hashes_file_hash ON image_hashes(file_hash);
                CREATE INDEX IF NOT EXISTS image_hashes_cluster ON image_hashes(cluster_id);
            """)
            primary = [row["name"] for row in sorted(self._db.execute("PRAGMA table_info(media)").fetchall(),
                                                     key=lambda row: row["pk"]) if row["pk"]]
            if primary == ["folder_mode", "tweet_id", "num"]:
                # Accommodate an early catalog created during development. This
                # never changes the independent gallery-dl archive databases.
                with self._db:
                    self._db.execute("BEGIN IMMEDIATE")
                    self._db.execute("ALTER TABLE media RENAME TO media_old")
                    self._db.execute("CREATE TABLE media AS SELECT * FROM media_old WHERE 0")
                    self._db.execute("CREATE UNIQUE INDEX media_identity ON media(folder_mode,tweet_id,num,media_type)")
                    self._db.execute("INSERT INTO media SELECT * FROM media_old")
                    self._db.execute("DROP TABLE media_old")
                    self._db.execute("CREATE INDEX IF NOT EXISTS media_posted ON media(posted_at)")
                    self._db.execute("CREATE INDEX IF NOT EXISTS media_type ON media(media_type)")
                    self._db.execute("CREATE INDEX IF NOT EXISTS media_path ON media(path)")
            columns = {row["name"] for row in self._db.execute("PRAGMA table_info(media)")}
            source_url_pending = False
            with self._db:
                if "source_url" not in columns:
                    self._db.execute("ALTER TABLE media ADD COLUMN source_url TEXT NOT NULL DEFAULT ''")
                if "metadata_status" not in columns:
                    self._db.execute("ALTER TABLE media ADD COLUMN metadata_status TEXT NOT NULL DEFAULT 'pending'")
                if "author_id" not in columns:
                    self._db.execute("ALTER TABLE media ADD COLUMN author_id TEXT NOT NULL DEFAULT ''")
                if "author_metadata_status" not in columns:
                    self._db.execute("ALTER TABLE media ADD COLUMN author_metadata_status TEXT NOT NULL DEFAULT 'pending'")
                if "last_path" not in columns:
                    self._db.execute("ALTER TABLE media ADD COLUMN last_path TEXT NOT NULL DEFAULT ''")
                if "missing_since" not in columns:
                    # When this PC first found the file gone ('' if unknown).
                    self._db.execute("ALTER TABLE media ADD COLUMN missing_since TEXT NOT NULL DEFAULT ''")
                # Install after old primary-key/column migrations: their table
                # replacement would otherwise discard the new indexes.
                for statement in _MEDIA_READ_INDEX_SQL:
                    self._db.execute(statement)
                # Probe with the partial index. The fill itself runs after this
                # transaction so a large catalog is not rewritten under one lock.
                source_url_pending = self._db.execute(
                    "SELECT 1 FROM media WHERE source_url='' LIMIT 1").fetchone() is not None
            if source_url_pending:
                self._backfill_source_urls()
            run_columns = {row["name"] for row in self._db.execute("PRAGMA table_info(runs)")}
            tweet_columns = {row["name"] for row in self._db.execute("PRAGMA table_info(tweets)")}
            hash_columns = {row["name"] for row in self._db.execute("PRAGMA table_info(image_hashes)")} if self._has_table("image_hashes") else set()
            with self._db:
                # Runs from earlier versions keep 'full' with no signature, so
                # the first run after an upgrade is always a complete scan.
                if "scan_mode" not in run_columns:
                    self._db.execute("ALTER TABLE runs ADD COLUMN scan_mode TEXT NOT NULL DEFAULT 'full'")
                if "media_signature" not in run_columns:
                    self._db.execute("ALTER TABLE runs ADD COLUMN media_signature TEXT NOT NULL DEFAULT ''")
                if "hashtags" not in tweet_columns:
                    self._db.execute("ALTER TABLE tweets ADD COLUMN hashtags TEXT NOT NULL DEFAULT ''")
                    updates = []
                    for row in self._db.execute("SELECT tweet_id, content FROM tweets WHERE content LIKE '%#%'"):
                        extracted = _extract_hashtags(row["content"])
                        if extracted:
                            updates.append((extracted, row["tweet_id"]))
                    if updates:
                        self._db.executemany("UPDATE tweets SET hashtags=? WHERE tweet_id=?", updates)
                if "cluster_id" not in hash_columns and self._has_table("image_hashes"):
                    self._db.execute("ALTER TABLE image_hashes ADD COLUMN cluster_id INTEGER NOT NULL DEFAULT 0")
                    self._db.execute("CREATE INDEX IF NOT EXISTS image_hashes_cluster ON image_hashes(cluster_id)")
                if "file_signature" not in hash_columns:
                    self._db.execute("ALTER TABLE image_hashes ADD COLUMN file_signature TEXT NOT NULL DEFAULT ''")
                # Features stored before the SigLIP 2 switch are CLIP ViT-B/32's (512-d). They keep
                # that model id and are never read as SigLIP features.
                embedding_columns = {row["name"] for row in self._db.execute("PRAGMA table_info(ai_embeddings)")}
                if "model_id" not in embedding_columns:
                    self._db.execute("ALTER TABLE ai_embeddings ADD COLUMN model_id TEXT NOT NULL DEFAULT "
                                     f"'{LEGACY_MODEL_ID}'")
                self._db.execute(
                    "CREATE INDEX IF NOT EXISTS ai_embeddings_model_len "
                    "ON ai_embeddings(model_id, LENGTH(embedding), folder_mode, tweet_id, num, media_type)"
                )
                self._db.execute(
                    "CREATE INDEX IF NOT EXISTS tweets_hashtags_nonempty "
                    "ON tweets(tweet_id) WHERE hashtags != ''"
                )
                # Each answer of the single-label teaching becomes one answer per tag, once.
                migrated = self._db.execute(
                    "SELECT 1 FROM catalog_meta WHERE key='ai_feedback_migrated_v2'").fetchone()
                if migrated is None:
                    _feedback_to_tag_feedback(self._db, self._db.execute(
                        "SELECT folder_mode, tweet_id, num, media_type, category, updated_at FROM ai_feedback"
                    ).fetchall())
                    # The old "none of these" row is the empty AI row now (see _LOOKED_AT).
                    self._db.execute("UPDATE media_tags SET source='ai' WHERE tag='' AND source='confirmed'")
                    self._db.execute("INSERT OR REPLACE INTO catalog_meta(key, value) "
                                     "VALUES ('ai_feedback_migrated_v2', '1')")
            self._known_tables = None
            self._known_columns = None
            self._media_roots = self._read_media_roots()
        except sqlite3.DatabaseError as exc:
            # Check ambiguous failures before closing this constructor's
            # connection; ordinary catalog opens never run an integrity scan.
            try:
                if _catalog_damage(exc, self._db):
                    raise CatalogDamaged(_DAMAGED_HELP) from None
            finally:
                self._db.close()
            raise
        except Exception:
            self._db.close()
            raise

    @classmethod
    @_safe
    def for_storage(cls, paths: StoragePaths, *, protected: bool = False,
                    create_media: bool = True) -> "HistoryStore":
        prepare_storage(paths, protected=protected, create_media=create_media)
        return cls(paths.record_dir, media_dir=paths.media_dir, output_dir=paths.output_dir,
                   legacy_dir=paths.legacy_dir)

    def _backfill_source_urls(self) -> None:
        """Fill empty source links a few hundred rows at a time.

        Each batch commits before the next, so a gallery read or a save can
        use the catalog between batches. A crash leaves the remaining empty
        rows for the next open.
        """
        while True:
            with self._db:
                pending = self._db.execute(
                    "SELECT rowid FROM media WHERE source_url='' LIMIT ?",
                    (_SOURCE_URL_BATCH,)).fetchall()
                if not pending:
                    return
                marks = ",".join("?" for _ in pending)
                self._db.execute(
                    "UPDATE media SET source_url='https://x.com/i/web/status/' || tweet_id "
                    f"WHERE rowid IN ({marks}) AND source_url=''",
                    tuple(row[0] for row in pending))

    def _read_rows(self, statement: str, parameters=()) -> list[dict]:
        """Materialize a list while owning its cursor, including decode failures."""
        with closing(self._db.execute(statement, parameters)) as rows:
            return [dict(row) for row in rows]

    def _has_table(self, name: str) -> bool:
        known = getattr(self, "_known_tables", None)
        if known is None:
            known = {row[0] for row in self._db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self._known_tables = known
        return name in known

    def _has_column(self, table: str, column: str) -> bool:
        if not self._has_table(table):
            return False
        cols = getattr(self, "_known_columns", None)
        if cols is None:
            cols = {}
            self._known_columns = cols
        if table not in cols:
            cols[table] = {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}
        return column in cols[table]

    @contextmanager
    def _read_snapshot(self):
        """Join an existing transaction or own one consistent catalog read."""
        if self._db.in_transaction:
            yield
        else:
            with self._db:
                self._db.execute("BEGIN")
                yield

    def _read_media_roots(self) -> tuple[Path, ...]:
        roots = [self.output_dir]
        row = self._db.execute("SELECT value FROM catalog_meta WHERE key='allowed_media_roots'").fetchone()
        if row is None:
            return tuple(roots)
        try:
            values = json.loads(row[0])
        except (ValueError, TypeError):
            return tuple(roots)
        if not isinstance(values, list):
            return tuple(roots)
        for value in values:
            if not isinstance(value, str) or not Path(value).is_absolute():
                continue
            root = Path(os.path.abspath(value))
            if root not in roots:
                roots.append(root)
        return tuple(roots)

    @property
    def media_roots(self) -> tuple[Path, ...]:
        """Selected output roots whose known files may still be opened or tagged."""
        return self._media_roots

    @staticmethod
    def _linked(path: Path) -> bool:
        return is_reparse_or_link(path)

    def _real_folders(self, folder: Path) -> bool:
        """Whether a folder and every ancestor are ordinary folders.

        Include the root and its ancestors: a formerly ordinary folder can
        later be replaced with a junction to another location, so outside a
        whole-folder rescan every check looks again.
        """
        current = folder
        while True:
            if self._linked(current):
                return False
            if current == current.parent:
                return True
            current = current.parent

    def _path_in_root(self, path: Path | str, root: Path) -> Path | None:
        try:
            supplied = Path(os.path.abspath(path))
            if not _within(supplied, root) or self._linked(supplied):
                return None
            cache = self._folder_cache
            if cache is None:
                # A single check (e.g. a download target) resolves the file itself.
                if not self._real_folders(supplied.parent):
                    return None
                candidate = Path(path).resolve()
                if not _within(candidate, root):
                    return None
            else:
                # A whole-folder rescan only records paths; it checks each
                # folder once. Writes and opens later check the file again.
                key = (supplied.parent, root)
                if key not in cache:
                    folder = supplied.parent.resolve() if self._real_folders(supplied.parent) else None
                    cache[key] = folder if folder is not None and _within(folder, root) else None
                if cache[key] is None:
                    return None
                candidate = cache[key] / supplied.name
            record_roots = getattr(self, "_media_roots", (self.output_dir,))
            if self._isolated_records and any(_within(candidate, parent / folder)
                                              for parent in record_roots for folder in _RECORD_FOLDERS):
                return None
            if any(_within(candidate, folder) for folder in self._app_data):
                return None
            return candidate
        except (OSError, RuntimeError, ValueError):
            return None

    def is_download_path(self, path: Path | str) -> bool:
        """New downloads may only write within the currently selected output."""
        return self._path_in_root(path, self.output_dir) is not None

    def _media_path(self, path: Path | str) -> Path | None:
        """The resolved path when it may be read (see is_media_path)."""
        candidate = self._path_in_root(path, self.output_dir)
        if candidate is not None:
            return candidate
        for root in self.media_roots[1:]:
            candidate = self._path_in_root(path, root)
            if candidate is None:
                continue
            text = str(candidate)
            if self._db.execute("SELECT 1 FROM media WHERE path=? LIMIT 1", (text,)).fetchone():
                return candidate
            if os.name == "nt" and self._db.execute(
                    "SELECT 1 FROM media WHERE path=? COLLATE NOCASE LIMIT 1", (text,)).fetchone():
                return candidate
        return None

    def is_media_path(self, path: Path | str) -> bool:
        """Allow former roots only for exact paths already present in this catalog."""
        return self._media_path(path) is not None

    def _preserve_missing_location(self, path: str, actual: str) -> str:
        # A disconnected drive should remain visible and become usable again
        # after reconnecting, rather than losing its exact original location.
        if not actual and path and self.is_media_path(path):
            if not self.is_download_path(path) or not self._deletion_path_absent(path):
                return path
        return actual

    def _mode(self, value: str) -> str:
        if value not in _MODES:
            raise HistoryError(_HISTORY_HELP)
        return value

    def _key(self, metadata: dict) -> tuple[str, int]:
        tweet_id = str(metadata.get("tweet_id", ""))
        number = metadata.get("num")
        if (not re.fullmatch(r"[0-9]{1,20}", tweet_id) or isinstance(number, bool) or
                not isinstance(number, int) or not 1 <= number <= 10000):
            raise HistoryError(_HISTORY_HELP)
        return tweet_id, number

    def _file(self, path: Path | str) -> tuple[str, int | None, str]:
        candidate = Path(path)
        # Check both the supplied path and resolved target to avoid importing
        # symlink/junction targets outside the explicitly selected account.
        # An accepted path already passed the link check in _path_in_root;
        # repeating it for every file doubled a library refresh's disk calls.
        resolved = self._media_path(candidate)
        if resolved is None:
            if self._linked(candidate):
                return "", None, candidate.name
            raise HistoryError(_HISTORY_HELP)
        candidate = resolved
        status = regular_file_stat(candidate)
        if status is None:
            return "", None, candidate.name
        return str(candidate), status.st_size, candidate.name

    def _upsert(self, row: dict, *, replace_path=True) -> None:
        row["source_url"] = "https://x.com/i/web/status/" + row["tweet_id"]
        row.setdefault("metadata_status", "pending")
        row.setdefault("author_id", "")
        row.setdefault("author_metadata_status", "pending")
        previous = self._db.execute("SELECT * FROM media WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                                    (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])).fetchone()
        if previous is not None:
            old = dict(previous)
            row.setdefault("last_path", old["last_path"])
            if row.get("path"):
                row.setdefault("missing_since", "")
            elif replace_path and old["path"]:
                row["last_path"] = old["path"]
                row["missing_since"] = _now()
            else:
                row.setdefault("missing_since", old["missing_since"])
            if not row["author"] or (row["record_source"] in {"archive", "file_scan"} and old["author"]):
                row["author"] = old["author"]
            if not row["author_id"]:
                row["author_id"] = old["author_id"]
            if (not row["posted_at"] or (row["posted_source"] == "id_estimate" and
                                         old["posted_source"] == "metadata")):
                row["posted_at"], row["posted_source"] = old["posted_at"], old["posted_source"]
            if row["status"] != "saved":
                row["saved_at"] = old["saved_at"]
                if old["status"] == "saved":
                    row["status"] = "saved"
            if old["record_source"] == "saved" and row["record_source"] != "saved":
                row["record_source"] = "saved"
            if old["record_source"] == "declined" and row["record_source"] == "archive":
                # Its archive entry is how a declined file stays undownloaded.
                row["record_source"] = "declined"
            if not replace_path:
                row["path"], row["filesize"] = old["path"], old["filesize"]
                row["filename"] = old["filename"] or row["filename"]
            if not row["filename"]:
                row["filename"] = old["filename"]
            if row["metadata_status"] == "pending":
                row["metadata_status"] = old["metadata_status"]
            if (row["author_metadata_status"] == "pending" and
                    row["author"] == old["author"] and
                    row["author_id"] == old["author_id"]):
                row["author_metadata_status"] = old["author_metadata_status"]
            # An archive-only row describes an old photo, not the exact type of
            # a file that has since been imported with richer metadata.
            if row["record_source"] == "archive":
                row["media_type"] = old["media_type"]
        if previous is not None and all(row[key] == previous[key] for key in row if key != "updated_at"):
            # Nothing changed: skip the write (and the disk flush of its commit).
            return
        row["updated_at"] = _now()
        columns = tuple(row)
        self._db.execute("INSERT OR REPLACE INTO media (" + ",".join(columns) + ") VALUES (" +
                         ",".join("?" for _ in columns) + ")", tuple(row[key] for key in columns))

    @_safe
    def recover_interrupted_runs(self) -> int:
        """Recover abandoned runs only after the worker holds AccountGuard.

        Read-only record windows never call this method. No actual end time can
        be reconstructed after a crash, so keep finished_at unknown.
        """
        with self._db:
            result = self._db.execute(
                "UPDATE runs SET status='interrupted',message=? WHERE status='running' AND finished_at IS NULL",
                (_INTERRUPTED_MESSAGE,))
        return result.rowcount

    @_safe
    def start_run(self, folder_mode: str, *, scan_mode: str = "full", media_signature: str = "") -> int:
        if scan_mode not in _SCAN_MODES or not isinstance(media_signature, str):
            raise HistoryError(_HISTORY_HELP)
        with self._db:
            row = self._db.execute(
                "INSERT INTO runs(folder_mode,started_at,status,scan_mode,media_signature) VALUES (?,?,?,?,?)",
                (self._mode(folder_mode), _now(), "running", scan_mode, _clean_text(media_signature, 200)))
        return row.lastrowid

    @_safe
    def quick_scan_readiness(self, folder_mode: str, media_signature: str) -> str:
        """Whether a quick scan may stop at the first long run of saved files.

        That is only safe when the latest run of this layout went through to a
        normal end with the same media settings: everything older than the
        point where saved files resume was then covered by that run (or, by
        induction, by the complete runs before it). Returns 'ready',
        'settings-changed', 'records-changed' or 'incomplete'.
        """
        # Re-downloading chosen files does not walk the Like list, so it never
        # serves as a complete scan. A run that ended before it read a single
        # Like (offline, X not answering, stopped at once) changed nothing
        # either: the run before it still says how far the files are known.
        row = self._db.execute(
            "SELECT id,status,media_signature FROM runs WHERE folder_mode=? AND status!='running' "
            "AND scan_mode!='retry' AND NOT (status IN ('error','stopped','limited') AND visited=0 AND saved=0) "
            "ORDER BY started_at DESC,id DESC LIMIT 1", (self._mode(folder_mode),)).fetchone()
        if row is None or row["status"] != "finished":
            return "incomplete"
        merged = self._db.execute("SELECT value FROM catalog_meta WHERE key='quick_scan_merge_run'").fetchone()
        if merged is not None:
            try:
                watermark = int(merged[0])
            except (TypeError, ValueError, OverflowError):
                watermark = -1
            if row["id"] <= watermark:
                # Newly combined archives are known files, but they do not
                # mark where this account's previous Like traversal ended.
                return "records-changed"
        return "ready" if row["media_signature"] == media_signature else "settings-changed"

    @_safe
    def review_pending(self) -> set | None:
        """Media the next quick run must reach: skipped in a save review, or released from exclusion.

        They are neither saved nor in the archive, so a later run of saved
        files could otherwise hide them. ``None`` means the value is damaged;
        the caller then checks the whole Like list once.
        """
        row = self._db.execute("SELECT value FROM catalog_meta WHERE key='review_pending'").fetchone()
        if row is None:
            return set()
        return _review_pending_items(row[0])

    @_safe
    def set_review_pending(self, items) -> None:
        values = sorted({(str(tweet_id), int(number), str(media_type)) for tweet_id, number, media_type in items})
        with self._db:
            if values:
                self._db.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('review_pending',?)",
                                 (json.dumps(values, separators=(",", ":")),))
            else:
                self._db.execute("DELETE FROM catalog_meta WHERE key='review_pending'")

    def _run_values(self, fields: dict) -> dict:
        if not set(fields).issubset(_RUN_FIELDS):
            raise HistoryError(_HISTORY_HELP)
        values = {}
        for key, value in fields.items():
            if key in _COUNTERS:
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise HistoryError(_HISTORY_HELP)
            elif key == "last_tweet_id":
                value = str(value or "")
                if value and not re.fullmatch(r"[0-9]{1,20}", value):
                    raise HistoryError(_HISTORY_HELP)
            elif key == "last_posted_at":
                value = _posted(value)
            elif key == "message":
                value = _clean_text(value)
            values[key] = value
        return values

    def _update_run(self, run_id: int, values: dict) -> None:
        if isinstance(run_id, bool) or not isinstance(run_id, int) or run_id < 1:
            raise HistoryError(_HISTORY_HELP)
        if not values:
            return
        changed = self._db.execute("UPDATE runs SET " + ",".join(key + "=?" for key in values) + " WHERE id=?",
                                   (*values.values(), run_id))
        if not changed.rowcount:
            raise HistoryError(_HISTORY_HELP)

    @_safe
    def update_run(self, run_id: int, **fields) -> None:
        with self._db:
            self._update_run(run_id, self._run_values(fields))

    @_safe
    def finish_run(self, run_id: int, status: str, **fields) -> None:
        if status not in {"finished", "stopped", "error", "limited", "partial", "cancelled"}:
            raise HistoryError(_HISTORY_HELP)
        values = self._run_values(fields)
        values.update(status=status, finished_at=_now())
        with self._db:
            self._update_run(run_id, values)

    @_safe
    def record_media(self, folder_mode: str, metadata: dict, path: Path | str, *, status="saved") -> None:
        if not isinstance(metadata, dict) or status not in {"saved", "existing"}:
            raise HistoryError(_HISTORY_HELP)
        mode = self._mode(folder_mode)
        tweet_id, number = self._key(metadata)
        media_type = metadata.get("type", "photo")
        if media_type not in _TYPES:
            raise HistoryError(_HISTORY_HELP)
        actual_path, filesize, filename = self._file(path)
        if status == "saved" and not actual_path:
            raise HistoryError(_HISTORY_HELP)
        author_data = metadata.get("author")
        # Preserve imported display/search text just as earlier catalogs did;
        # only the metadata writer accepts this as a validated X handle.
        author = _clean_text(author_data.get("name", ""), 100) if isinstance(author_data, dict) else ""
        _, author_id = _author_fields(author_data)
        posted = _posted(metadata.get("date"))
        row = {"folder_mode": mode, "tweet_id": tweet_id, "num": number, "media_type": media_type,
               "author": author, "author_id": author_id, "filename": filename, "posted_at": posted,
               "posted_source": "metadata" if posted else "", "saved_at": _now() if status == "saved" else None,
               "path": actual_path, "filesize": filesize, "status": status, "record_source": status}
        metadata_status = metadata.get("_luvbox_metadata_status", "pending")
        if metadata_status not in {"embedded", "failed", "unsupported", "pending"}:
            raise HistoryError(_HISTORY_HELP)
        row["metadata_status"] = metadata_status
        author_status = metadata.get("_luvbox_author_metadata_status", "pending")
        if author_status not in {"embedded", "unknown", "error", "pending"}:
            raise HistoryError(_HISTORY_HELP)
        row["author_metadata_status"] = author_status
        with self._db:
            self._upsert(row)
            if actual_path:
                self._leave_moved_records(row)

    def _leave_moved_records(self, row: dict) -> None:
        """Other layouts' records of this media whose file is gone no longer stand for it.

        A photo saved in one layout and moved in Explorer into another
        layout's folder is found there by a later save. Its old record would
        otherwise be a '파일 없음' tile of its own and count the photo twice.
        The same holds when a file comes back to a record's last location
        (``_restore_known_paths``) after another layout's record followed it.
        Only a path in the current media folder that is verifiably gone is
        cleared: a former folder or a drive that is not connected keeps its
        place. The record keeps its last location, so a file that comes back
        is connected again. What the person set on the photo (a star, a tag
        they typed, a taught category) belongs to the file and is carried to
        the record that has it now; the old record keeps its copy.
        """
        others = sorted(_MODES - {row["folder_mode"]})
        identity = (row["tweet_id"], row["num"], row["media_type"])
        key = self._file_key(row["path"])
        # Usually there is none, or it is a record of this same file.
        gone = [old for old in self._db.execute(
                    "SELECT folder_mode,path FROM media WHERE folder_mode IN (" + ",".join("?" for _ in others) + ") "
                    "AND tweet_id=? AND num=? AND media_type=? AND path!=''", (*others, *identity)).fetchall()
                if self._file_key(old["path"]) != key and self.is_download_path(old["path"])
                and self._deletion_path_absent(old["path"])]
        if not gone:
            return
        target = (row["folder_mode"], *identity)
        where = "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?"
        stamp = _now()
        for old in gone:
            record = (old["folder_mode"], *identity)
            self._db.execute(
                "UPDATE media SET last_path=path,missing_since=?,path='',filesize=NULL,updated_at=? "
                + where + " AND path=?", (stamp, stamp, *record, old["path"]))
            self._db.execute(
                "INSERT INTO favorites(folder_mode,tweet_id,num,media_type,created_at) "
                "SELECT ?,tweet_id,num,media_type,created_at FROM favorites " + where + " ON CONFLICT DO NOTHING",
                (row["folder_mode"], *record))
            self._db.execute(
                "INSERT INTO media_tags(folder_mode,tweet_id,num,media_type,tag,source,created_at) "
                "SELECT ?,tweet_id,num,media_type,tag,source,created_at FROM media_tags " + where +
                " AND source='user' AND tag!='' "
                "ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) DO UPDATE SET source='user'",
                (row["folder_mode"], *record))
            # The file is the same, so are its image feature and the AI tags it was given, all of them.
            self._db.execute(
                "INSERT INTO ai_embeddings(folder_mode,tweet_id,num,media_type,embedding,confidence,updated_at,model_id) "
                "SELECT ?,tweet_id,num,media_type,embedding,confidence,updated_at,model_id FROM ai_embeddings "
                + where + " ON CONFLICT DO NOTHING", (row["folder_mode"], *record))
            if self._db.execute("SELECT 1 FROM media_tags " + where + " AND source='ai' LIMIT 1", target).fetchone() is None:
                self._db.execute(
                    "INSERT INTO media_tags(folder_mode,tweet_id,num,media_type,tag,source,created_at) "
                    "SELECT ?,tweet_id,num,media_type,tag,source,created_at FROM media_tags " + where +
                    " AND source='ai' ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) DO NOTHING",
                    (row["folder_mode"], *record))
            # Kept for older versions that read a merged snapshot.
            self._db.execute(
                "INSERT INTO ai_feedback(folder_mode,tweet_id,num,media_type,category,updated_at) "
                "SELECT ?,tweet_id,num,media_type,category,updated_at FROM ai_feedback " + where +
                " ON CONFLICT DO NOTHING", (row["folder_mode"], *record))
            # Each answer about an AI tag goes along; a later answer already here wins.
            self._db.execute(
                "INSERT INTO ai_tag_feedback(folder_mode,tweet_id,num,media_type,tag,label,updated_at) "
                "SELECT ?,tweet_id,num,media_type,tag,label,updated_at FROM ai_tag_feedback " + where +
                " ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) DO UPDATE SET "
                "label=excluded.label, updated_at=excluded.updated_at "
                "WHERE excluded.updated_at > ai_tag_feedback.updated_at", (row["folder_mode"], *record))
            self._db.execute(
                "DELETE FROM ai_tag_feedback " + where +
                " AND label<0 AND EXISTS (SELECT 1 FROM media_tags mt "
                "WHERE mt.folder_mode=ai_tag_feedback.folder_mode AND mt.tweet_id=ai_tag_feedback.tweet_id "
                "AND mt.num=ai_tag_feedback.num AND mt.media_type=ai_tag_feedback.media_type "
                "AND mt.tag=ai_tag_feedback.tag AND mt.source='user')",
                target,
            )
            # As set_tag_feedback leaves it: "yes" shows the tag as confirmed, "not this" takes it away.
            removed_ai = False
            for answer in self._db.execute(
                    "SELECT tag, label, updated_at FROM ai_tag_feedback " + where, target).fetchall():
                if answer["label"] > 0:
                    self._db.execute(
                        "INSERT INTO media_tags(folder_mode,tweet_id,num,media_type,tag,source,created_at) "
                        "VALUES (?,?,?,?,?,'confirmed',?) ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) "
                        "DO UPDATE SET source=CASE WHEN media_tags.source='user' THEN 'user' ELSE 'confirmed' END",
                        (*target, answer["tag"], answer["updated_at"]))
                else:
                    cur = self._db.execute(
                        "DELETE FROM media_tags " + where + " AND tag=? AND source IN ('ai','confirmed')",
                        (*target, answer["tag"]))
                    if cur.rowcount > 0:
                        removed_ai = True
            if removed_ai and self._db.execute(
                    "SELECT 1 FROM media_tags " + where + " AND source='ai' LIMIT 1", target).fetchone() is None:
                self._db.execute(_LOOKED_AT, (*target, stamp))

    @_safe
    def record_declined(self, folder_mode: str, metadata: dict, path: Path | str) -> None:
        """A reviewed file the user chose not to save ('저장 안 함').

        It is kept like a file deleted with 'do not download again': a
        hidden missing file with its would-be location, which the user can
        still download later from the missing files list.
        """
        if not isinstance(metadata, dict):
            raise HistoryError(_HISTORY_HELP)
        mode = self._mode(folder_mode)
        tweet_id, number = self._key(metadata)
        media_type = metadata.get("type", "photo")
        path = Path(path)
        if media_type not in _TYPES or not path.is_absolute() or not self.is_media_path(path):
            raise HistoryError(_HISTORY_HELP)
        author_data = metadata.get("author")
        author = _clean_text(author_data.get("name", ""), 100) if isinstance(author_data, dict) else ""
        _, author_id = _author_fields(author_data)
        posted = _posted(metadata.get("date"))
        stamp = _now()
        row = {"folder_mode": mode, "tweet_id": tweet_id, "num": number, "media_type": media_type,
               "author": author, "author_id": author_id, "filename": path.name, "posted_at": posted,
               "posted_source": "metadata" if posted else "", "saved_at": None, "path": "",
               "filesize": None, "status": "existing", "record_source": "declined",
               "last_path": str(path), "missing_since": stamp}
        with self._db:
            self._upsert(row)
            self._db.execute(
                "INSERT INTO missing_choices(tweet_id,num,media_type,ignored,updated_at) VALUES (?,?,?,1,?) "
                "ON CONFLICT(tweet_id,num,media_type) DO UPDATE SET ignored=1,updated_at=excluded.updated_at",
                (tweet_id, number, media_type, stamp))

    @_safe
    def has_media_record(self, identity: tuple[str, int, str]) -> bool:
        """Whether any layout holds a catalog row for ``identity``."""
        tweet_id, number, media_type = identity
        if (not isinstance(tweet_id, str) or not re.fullmatch(r"[0-9]{1,20}", tweet_id)
                or isinstance(number, bool) or not isinstance(number, int)
                or not 1 <= number <= 10000 or media_type not in _TYPES):
            raise HistoryError(_HISTORY_HELP)
        modes = sorted(_MODES)
        marks = ",".join("?" for _ in modes)
        return self._db.execute(
            "SELECT 1 FROM media WHERE folder_mode IN (" + marks + ") "
            "AND tweet_id=? AND num=? AND media_type=? LIMIT 1",
            (*modes, tweet_id, number, media_type)).fetchone() is not None

    @_safe
    def recorded_in(self, batch):
        """Look up a bounded batch of identities through the layout-first index."""
        if not batch or len(batch) > 250:
            raise HistoryError(_HISTORY_HELP)
        marks = ",".join("(?,?,?)" for _ in batch)
        return [tuple(row) for row in self._db.execute(
            f"WITH wanted(t,n,k) AS (VALUES {marks}) SELECT t,n,k FROM wanted WHERE EXISTS ("
            f"SELECT 1 FROM media WHERE folder_mode IN {_MODE_LIST} AND tweet_id=t AND num=n AND media_type=k)",
            [value for identity in batch for value in identity])]

    @_safe
    def media_record(self, folder_mode: str, metadata: dict) -> dict | None:
        """Look up a single layout/media identity without changing its record."""
        tweet_id, number = self._key(metadata)
        media_type = metadata.get("type", "photo")
        if media_type not in _TYPES:
            raise HistoryError(_HISTORY_HELP)
        row = self._db.execute("SELECT * FROM media WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                               (self._mode(folder_mode), tweet_id, number, media_type)).fetchone()
        return dict(row) if row else None

    @_safe
    def mark_metadata(self, row: dict, status: str, *, author_status: str | None = None) -> None:
        """Update a local tag operation without changing the original save time."""
        if status not in {"embedded", "failed", "unsupported", "pending"}:
            raise HistoryError(_HISTORY_HELP)
        if author_status is not None and author_status not in {"embedded", "unknown", "error", "pending"}:
            raise HistoryError(_HISTORY_HELP)
        raw_path = row.get("path") or ""
        actual, size, _ = self._file(raw_path)
        actual = self._preserve_missing_location(raw_path, actual)
        if actual and size is None and (self.is_download_path(raw_path) or self._drive_disconnected(raw_path)):
            size = row.get("filesize")
        with self._db:
            # A file removed during the job keeps its last location, so a
            # restore can reconnect it like any other missing file.
            stamp = _now()
            self._db.execute("UPDATE media SET metadata_status=?,source_url=?,"
                             "last_path=CASE WHEN ?='' AND path!='' THEN path ELSE last_path END,"
                             "missing_since=CASE WHEN ?='' AND path!='' THEN ? ELSE missing_since END,"
                             "path=?,filesize=?,updated_at=? WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                             (status, "https://x.com/i/web/status/" + row["tweet_id"], actual, actual, stamp,
                              actual, size, stamp, row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]))
            if author_status is not None:
                self._db.execute("UPDATE media SET author_metadata_status=? WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                                 (author_status, row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]))

    def _legacy_row(self, mode: str, tweet_id: str, number: int, *, path="", filesize=None,
                    filename="", media_type="photo", author="", source="archive") -> dict:
        posted = _estimated_posted(tweet_id)
        return {"folder_mode": mode, "tweet_id": tweet_id, "num": number, "media_type": media_type,
                "author": _clean_text(author, 100), "filename": filename or f"{tweet_id}_{number}",
                "posted_at": posted, "posted_source": "id_estimate" if posted else "",
                "saved_at": None, "path": path, "filesize": filesize,
                "status": "existing", "record_source": source}

    def _files(self):
        roots = [(self.media_dir, self._isolated_records and self.media_dir == self.output_dir)]
        if self.legacy_dir is not None and self.legacy_dir != self.media_dir:
            roots.append((self.legacy_dir, False))
        for root, restricted in roots:
            if not root.is_dir() or root.is_symlink() or (hasattr(root, "is_junction") and root.is_junction()):
                continue
            yield from self._scan_files(root, restricted)

    def _scan_files(self, root, restricted, *, photo_search=None):
        pending = [root]
        account_names = set()
        record_names = {name.lower() if os.name == "nt" else name for name in _RECORD_FOLDERS}
        system_names = {"$recycle.bin", "system volume information"} if os.name == "nt" else set()
        if restricted:
            for folder in _RECORD_FOLDERS:
                records = self.output_dir / folder
                try:
                    if records.is_dir() and not self._linked(records):
                        account_names.update(
                            path.name.lower() if os.name == "nt" else path.name
                            for path in records.iterdir() if path.is_dir()
                        )
                except OSError:
                    continue
        if self.legacy_dir is not None:
            account_names.add(self.legacy_dir.name.lower() if os.name == "nt" else self.legacy_dir.name)
        while pending:
            directory = pending.pop()
            if photo_search is not None:
                if photo_search():
                    return
                if not self._real_folders(directory):
                    continue
            try:
                with os.scandir(directory) as entries:
                    items = list(entries)
            except OSError:
                continue
            for entry in items:
                path = Path(entry.path)
                try:
                    # The listing already carries the reparse tag (no extra
                    # disk call per file); Path.is_junction asks again.
                    junction = entry.is_junction() if hasattr(entry, "is_junction") else (
                        hasattr(path, "is_junction") and path.is_junction())
                    if entry.is_symlink() or junction:
                        continue
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    name_key = entry.name.lower() if os.name == "nt" else entry.name
                    if (name_key in record_names or name_key in system_names
                            or (restricted and directory == root and name_key in account_names)
                            or path in self._app_data):
                        continue
                    pending.append(path)
                else:
                    try:
                        if photo_search is not None and photo_search():
                            return
                        if entry.is_file(follow_symlinks=False) and (
                                _FILENAME.fullmatch(entry.name) if photo_search is None
                                else path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}):
                            yield path, root, restricted
                    except OSError:
                        continue

    def _write_batches(self, items: list, apply) -> None:
        """Apply writes in short transactions so a download can record in between."""
        for start in range(0, len(items), _WRITE_BATCH):
            with self._db:
                for item in items[start:start + _WRITE_BATCH]:
                    apply(item)

    @_safe
    def import_legacy(self, *, refresh=False) -> dict:
        """Import once by default; an explicit refresh checks local files again.

        Files and archives are read outside any write transaction, then merged
        in short batches. A download worker sharing this catalog must never wait
        for a whole-library scan (it would exceed SQLite's busy timeout). Every
        batch is an idempotent merge and the completion marker is written last.

        After the first import every call (each save starts with one) still
        reconnects files that came back to their last location: a photo
        restored from the Recycle Bin, or a removed file put back. That reads
        only records without a file, never the whole folder.
        """
        imported = self._db.execute("SELECT value FROM catalog_meta WHERE key='legacy_imported'").fetchone()
        self._folder_cache = {}
        try:
            if imported is not None and not refresh:
                self._restore_known_paths()
                self._release_restored_choices()
                self._settle_gone_records()
                return {"imported": False, "records": 0, "warnings": []}
            return self._import_legacy(refresh)
        finally:
            self._folder_cache = None

    @_safe
    def adopt_moved_root(self, old_root: Path | str) -> int:
        """Point file records at the files that moved along with their folder.

        ``old_root`` is the media folder this account was saved to before the
        person moved or renamed it outside the application; today's folder is
        that folder at its new place. A record under the old folder is pointed
        at the same relative place in today's folder when a file is there now,
        so both records of one file go on sharing one path. A record whose file
        is not there keeps naming the old place (it may be on a drive that
        comes back). The place a removed file would return to moves as well.
        Returns how many records now name a file in today's folder.
        """
        if not Path(old_root).is_absolute():
            return 0
        old, new = os.path.abspath(old_root), self.output_dir
        if os.path.normcase(old) == os.path.normcase(str(new)):
            return 0
        old_parts = Path(old).parts
        old_folded = [os.path.normcase(part) for part in old_parts]
        changes = []
        rebased_deletions = []
        kept_cache, self._folder_cache = self._folder_cache, {}
        try:
            for row in self._db.execute(
                    "SELECT rowid,tweet_id,num,media_type,path,last_path FROM media WHERE path!='' OR last_path!=''").fetchall():
                moved = {}
                old_last = ""
                for column in ("path", "last_path"):
                    if not row[column]:
                        continue
                    value = os.path.abspath(row[column])
                    parts = Path(value).parts
                    if (len(parts) > len(old_parts)
                            and [os.path.normcase(part) for part in parts[:len(old_parts)]] == old_folded):
                        moved[column] = str(new.joinpath(*parts[len(old_parts):]))
                        if column == "last_path":
                            old_last = row["last_path"]
                if "path" in moved:
                    try:
                        found, size, _name = self._file(moved["path"])
                    except (HistoryError, OSError, ValueError):
                        found, size = "", None
                    if not found or size is None:
                        continue             # not at the new place: this record keeps the old one
                    moved["path"] = found
                elif row["path"]:
                    continue                 # its file is elsewhere; where it last was stays with it
                if moved:
                    changes.append((moved.get("path"), moved.get("last_path"), row["rowid"]))
                    if "last_path" in moved and old_last:
                        rebased_deletions.append(
                            (moved["last_path"], row["tweet_id"], row["num"], row["media_type"], old_last))
        finally:
            self._folder_cache = kept_cache

        def apply(change):
            path, last_path, rowid = change
            if path is not None:
                self._db.execute("UPDATE media SET path=? WHERE rowid=?", (path, rowid))
            if last_path is not None:
                self._db.execute("UPDATE media SET last_path=? WHERE rowid=?", (last_path, rowid))

        def apply_deletion(entry):
            new_path, tweet_id, num, media_type, old_last = entry
            self._db.execute(
                f"UPDATE deletion_items SET path=? WHERE tweet_id=? AND num=? AND media_type=? "
                f"AND status IN ('recycled','interrupted') AND path=?{_SAME_TEXT}",
                (new_path, tweet_id, num, media_type, old_last))

        self._write_batches(changes, apply)
        if rebased_deletions:
            self._write_batches(rebased_deletions, apply_deletion)
        return sum(1 for path, _last_path, _rowid in changes if path is not None)

    def _restore_known_paths(self) -> None:
        """Reconnect restored files, including exact locations in former roots.

        Former roots are never scanned wholesale. Only a catalog row's saved
        last location may be probed, after the same folder/link checks used
        for current media. The conditional update preserves concurrent saves.

        A file that is back where one layout's record had it may have been
        found elsewhere meanwhile by a save in another layout, as after a move
        in Explorer that was then undone. That record's place, if it is in
        the current media folder and verifiably gone, then no longer stands
        for the photo (see ``_leave_moved_records``), so the photo counts
        once from the start of the save, whether or not the save reaches it.
        """
        restored = []
        for row in self._db.execute(
                "SELECT folder_mode,tweet_id,num,media_type,last_path,updated_at,missing_since FROM media "
                "WHERE path='' AND last_path!=''").fetchall():
            if not Path(row["last_path"]).is_absolute():
                continue
            # Every save starts with this, and most of these files are still
            # gone. One look settles that, at the point where the full check
            # would look first: only inside a media root.
            supplied = os.path.abspath(row["last_path"])
            if not any(_within(Path(supplied), root) for root in self.media_roots):
                continue
            try:
                os.lstat(supplied)
            except (FileNotFoundError, ValueError):
                continue  # gone, or not a path the system can look at (a NUL from a damaged copy)
            except OSError:
                pass
            for root in self.media_roots:
                candidate = self._path_in_root(row["last_path"], root)
                if candidate is not None:
                    break
            else:
                continue
            try:
                info = candidate.stat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                restored.append((str(candidate), info.st_size, _now(), row["folder_mode"],
                                 row["tweet_id"], row["num"], row["media_type"],
                                 row["last_path"], row["updated_at"], row["missing_since"]))

        def reconnect(values):
            reconnected, size, stamp, mode, tweet_id, num, media_type, last_path, updated_at, missing_since = values
            if self._db.execute(
                    "UPDATE media SET path=?,filesize=?,updated_at=?,missing_since='' "
                    "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND path='' AND last_path=? AND updated_at=?",
                    (reconnected, size, stamp, mode, tweet_id, num, media_type, last_path, updated_at)).rowcount:
                self._leave_moved_records({"folder_mode": mode, "tweet_id": tweet_id, "num": num,
                                           "media_type": media_type, "path": reconnected})
                if missing_since:
                    self._db.execute(
                        "UPDATE missing_choices SET ignored=0,updated_at=? "
                        "WHERE tweet_id=? AND num=? AND media_type=? AND ignored=1 AND updated_at=?",
                        (stamp, tweet_id, num, media_type, missing_since))

        self._write_batches(restored, reconnect)

    def _import_legacy(self, refresh: bool) -> dict:
        before = self._db.execute("SELECT COUNT(*) FROM media").fetchone()[0]
        warnings = []
        # Reuse successful checks for duplicate layout rows and the scan.
        # Missing/unreadable paths stay uncached and may become available later.
        present = {}
        if refresh:
            changed = []
            for row in self._db.execute("SELECT folder_mode,tweet_id,num,media_type,path,filesize FROM media WHERE path!=''").fetchall():
                try:
                    found = present.get(row["path"]) or self._file(row["path"])
                    if found[0]:
                        present[row["path"]] = found
                    actual, size, _ = found
                    actual = self._preserve_missing_location(row["path"], actual)
                    if actual and size is None and (self.is_download_path(actual) or self._drive_disconnected(actual)):
                        size = row["filesize"]
                except HistoryError:
                    if _within(Path(row["path"]), self.output_dir):
                        # A temporarily inaccessible path inside this library
                        # is not evidence that the photo has gone.
                        continue
                    # A copied/moved catalog may contain its old absolute
                    # paths. Do not inspect those files outside this folder;
                    # match files at the new location in the scan below.
                    actual, size = "", None
                if (actual, size) != (row["path"], row["filesize"]):
                    changed.append((actual, size, row["folder_mode"], row["tweet_id"], row["num"],
                                    row["media_type"], row["path"]))
            # The final path condition leaves rows a download changed meanwhile.
            # A file found gone keeps its last location and the time noticed.
            stamp = _now()
            self._write_batches(changed, lambda values: self._db.execute(
                "UPDATE media SET last_path=CASE WHEN ?='' THEN path ELSE last_path END,"
                "missing_since=CASE WHEN ?='' THEN ? ELSE '' END,path=?,filesize=?,updated_at=? "
                "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND path=?",
                (values[0], values[0], stamp, values[0], values[1], stamp, *values[2:])))
            self._restore_known_paths()
        archived = []
        for mode, name in _ARCHIVES.items():
            archive = self.account_dir / name
            if not archive.is_file() or archive.is_symlink():
                continue
            try:
                with closing(sqlite3.connect(archive.as_uri() + "?mode=ro", uri=True, timeout=5)) as legacy:
                    for (entry,) in legacy.execute("SELECT entry FROM archive"):
                        match = _ENTRY.fullmatch(entry) if isinstance(entry, str) else None
                        if not match or not 1 <= int(match[3]) <= 10000:
                            continue
                        media_type = "animated_gif" if match[2] in {"gif", "animated_gif"} else match[2] or "photo"
                        archived.append(self._legacy_row(mode, match[1], int(match[3]), media_type=media_type))
            except sqlite3.Error:
                warnings = ["일부 기존 다운로드 기록을 읽지 못했습니다. 실제 파일에서 확인한 내역은 표시합니다."]
        # A known record with a date gains nothing from its archive entry.
        dated = {(row[0], row[1], row[2], row[3]) for row in self._db.execute(
            "SELECT folder_mode,tweet_id,num,media_type FROM media WHERE posted_at IS NOT NULL")}
        archived = [row for row in archived
                    if (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]) not in dated]
        self._write_batches(archived, lambda row: self._upsert(row, replace_path=False))
        known = {(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]): dict(row)
                 for row in self._db.execute("SELECT * FROM media")}
        known_media = {}
        for mode, tweet, number, kind in known:
            known_media.setdefault((tweet, number, kind), []).append(mode)
        known_paths = {row["path"]: row for row in known.values() if row["path"]}
        scanned = []
        for path, scan_root, restricted in self._files():
            match = _FILENAME.fullmatch(path.name)
            number = int(match[3])
            filename_author = path.name[:match.start(1) - 1] if match.start(1) else ""
            if not 1 <= number <= 10000:
                continue
            # The walk joined these names onto scan_root (relative_to would
            # rebuild every parent folder of every file).
            relative = path.parts[len(scan_root.parts):]
            parent = relative[0] if len(relative) > 1 else ""
            mode = "flat" if not parent else "date" if _date_folder(parent) else "author"
            try:
                actual, size, filename = present.pop(str(path), None) or self._file(path)
            except (HistoryError, OSError):
                continue
            if not actual or size is None:
                # The directory entry was visible but the file could not be
                # verified. Never replace a known location with an empty scan.
                continue
            extension = match[4].lower()
            tag = (match[2] or "").lower()
            media_type = "animated_gif" if tag in {"gif", "animated_gif"} or extension == "gif" else "video" if tag == "video" or extension == "mp4" else "photo"
            previous = known_paths.get(actual)
            if (previous is not None and previous["filesize"] == size and previous["filename"] == filename and
                    previous["posted_at"] and (previous["folder_mode"] != "author" or previous["author"])):
                # Already recorded exactly here; rewriting it would change nothing.
                continue
            if previous is not None:
                # An author's handle can equal the account-folder name.
                # The recorded identity resolves that directory ambiguity.
                mode, media_type = previous["folder_mode"], previous["media_type"]
                parent = previous["author"] if mode == "author" else parent
            elif self._isolated_records and (scan_root == self.legacy_dir or restricted):
                alternatives = known_media.get((match[1], number, media_type), [])
                if mode not in alternatives and len(alternatives) == 1:
                    old = known[(alternatives[0], match[1], number, media_type)]
                    # A manual move may leave only the previous layout's row.
                    # Reconnect it without losing author/save metadata. Keep
                    # present copies and disconnected former-root paths intact.
                    if scan_root == self.legacy_dir or not old["path"]:
                        mode = alternatives[0]
            if restricted and (match[1], number, media_type) not in known_media:
                # Shared output folders contain no reliable account marker.
                # Only this account's archive/catalog identities are valid.
                continue
            row = self._legacy_row(mode, match[1], number, path=actual, filesize=size,
                                   filename=filename, media_type=media_type,
                                   author=filename_author or (parent if mode == "author" else ""),
                                   source="file_scan")
            # known is the catalog as of the start of this scan. Writes wait
            # until the batches below, so this is the row a per-file query
            # would have returned, without one round trip per file.
            previous_identity = known.get((mode, match[1], number, media_type))
            old_path = previous_identity.get("path", "") if previous_identity else ""
            keep_old = (old_path and not self.is_download_path(old_path) and
                        self.is_media_path(old_path) and Path(old_path).is_file())
            scanned.append((row, not keep_old))
        self._write_batches(scanned, lambda item: self._upsert(item[0], replace_path=item[1]))
        self._release_restored_choices()
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('legacy_imported',?)", (_now(),))
        after = self._db.execute("SELECT COUNT(*) FROM media").fetchone()[0]
        return {"imported": True, "records": after - before, "warnings": warnings}

    def _release_restored_choices(self) -> None:
        """Allow downloads again once a recycled file is back at its original path.

        Restoring from the Recycle Bin means the user wants the file. Only the
        choice that deletion itself recorded (same time stamp) is released, so
        a later deletion of another copy or a later explicit choice is kept.
        """
        candidates = self._db.execute(
            "SELECT deletion_items.tweet_id,deletion_items.num,deletion_items.media_type,"
            "deletion_items.path,deletion_items.finished_at FROM deletion_items JOIN missing_choices "
            "ON missing_choices.tweet_id=deletion_items.tweet_id AND missing_choices.num=deletion_items.num "
            "AND missing_choices.media_type=deletion_items.media_type "
            "WHERE deletion_items.keep_deleted=1 AND deletion_items.status IN ('recycled','interrupted') "
            "AND missing_choices.ignored=1 AND missing_choices.updated_at=deletion_items.finished_at").fetchall()
        modes = sorted(_MODES)
        released = []
        for item in candidates:
            key = self._file_key(item["path"])
            present = [row for row in self._db.execute(
                "SELECT tweet_id,num,media_type,path FROM media WHERE folder_mode IN ("
                + ",".join("?" for _ in modes) + ") AND tweet_id=? AND path!=''", (*modes, item["tweet_id"]))
                       if self._file_key(row["path"]) == key and os.path.isfile(row["path"])]
            if present:
                identities = {(item["tweet_id"], item["num"], item["media_type"])}
                identities.update((row["tweet_id"], row["num"], row["media_type"]) for row in present)
                released.extend((*identity, item["finished_at"]) for identity in identities)
        if released:
            stamp = _now()
            with self._db:
                self._db.executemany(
                    "UPDATE missing_choices SET ignored=0,updated_at=? "
                    "WHERE tweet_id=? AND num=? AND media_type=? AND ignored=1 AND updated_at=?",
                    [(stamp, *values) for values in released])

    def _settle_gone_records(self) -> None:
        """Put away records that name a missing file when nothing can be decided about them.

        A record whose file is gone is a '파일 없음' tile, and the missing-file
        list offers it for download or exclusion unless the person excluded
        the media already or the media is present under another record. A
        record can name a missing file in both of those cases: a list merged
        from another device or PC names files that never came here. Such a
        tile stayed in the gallery with nothing to be done about it.

        The record gives up its place as a file found under another layout
        makes the old record do (``_leave_moved_records``, which takes what
        the person set on the photo to the record that has the file), or
        else as an exclusion does. It keeps its last location, so a file that
        comes back is connected again. Only a path in the current media folder that is verifiably gone
        is cleared: a former folder, a drive that is not connected and a media
        folder that is missing altogether keep every place. The person's
        choices are not changed, and a missing file that is neither excluded
        nor present elsewhere stays a tile to decide about.
        """
        try:
            if not self.media_dir.is_dir():
                return
        except OSError:
            return

        def gone(path: str) -> bool:
            if os.path.lexists(path):
                return False  # one look settles the usual case, a file that is there
            return self.is_download_path(path) and self._deletion_path_absent(path)

        # First a media with records under two layouts that name different
        # files, one here and one gone, whether or not the media is excluded.
        # Usually both are there (two real copies), and nothing is written.
        # CROSS JOIN keeps this order, each record looking its others up by
        # key: left to choose, SQLite read the whole table for every record
        # (80 seconds for 14,000 records).
        present = []
        for row in self._db.execute(
                "SELECT media.folder_mode,media.tweet_id,media.num,media.media_type,media.path,"
                "other.path AS other_path FROM media CROSS JOIN media AS other "
                f"ON other.folder_mode IN {_MODE_LIST} AND other.tweet_id=media.tweet_id AND other.num=media.num "
                "AND other.media_type=media.media_type AND other.folder_mode!=media.folder_mode "
                f"WHERE media.path!='' AND other.path!='' AND other.path!=media.path{_SAME_TEXT}").fetchall():
            if self._file_key(row["other_path"]) == self._file_key(row["path"]) or not gone(row["other_path"]):
                continue
            try:
                found, size, _name = self._file(row["path"])
            except (HistoryError, OSError, ValueError):
                continue
            if found and size is not None:
                present.append({key: row[key] for key in ("folder_mode", "tweet_id", "num", "media_type", "path")})
        self._write_batches(present, self._leave_moved_records)
        # Then the records of an excluded media that still name a missing file.
        excluded = [tuple(row) for row in self._db.execute(
            "SELECT media.folder_mode,media.tweet_id,media.num,media.media_type,media.path FROM media "
            "JOIN missing_choices ON missing_choices.tweet_id=media.tweet_id AND missing_choices.num=media.num "
            "AND missing_choices.media_type=media.media_type "
            "WHERE missing_choices.ignored=1 AND media.path!=''").fetchall() if gone(row["path"])]

        def put_away(record):
            stamp = _now()
            if self._db.execute(
                    "UPDATE media SET last_path=path,missing_since=?,path='',filesize=NULL,updated_at=? "
                    "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND path=?",
                    (stamp, stamp, *record)).rowcount:
                for table in ("image_hashes", "ai_unreadable"):
                    if self._has_table(table):
                        self._db.execute(
                            "DELETE FROM " + table + " WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                            record[:4])

        self._write_batches(excluded, put_away)

    @staticmethod
    def _file_key(path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def _unique_files(self, rows: list[dict], *, verify_files: bool) -> tuple[list[dict], int, set]:
        """A file view, leaving all layout-specific download records intact.

        The UI uses cached sizes while a background rescan checks the folder.
        Other callers verify present regular files, once per distinct path.
        Never deduplicate by tweet: two real copies are two files.
        """
        def priority(row):
            return (row["record_source"] in {"saved", "existing"}, row["updated_at"],
                    row["folder_mode"], row["tweet_id"], row["num"])

        groups = {}
        for row in rows:
            if row["path"]:
                groups.setdefault(self._file_key(row["path"]), []).append(row)
        present = {}
        previous_cache = self._folder_cache
        if verify_files:
            self._folder_cache = {}
        try:
            for key, group in groups.items():
                # Prefer download metadata to guesses made from an archive or
                # filename; newer metadata wins when an author changes names.
                if len(group) > 1:
                    group.sort(key=priority, reverse=True)
                if verify_files:
                    try:
                        path, size, _ = self._file(group[0]["path"])
                    except (HistoryError, OSError):
                        continue  # missing, inaccessible or outside authorized roots
                    if not path or size is None:
                        continue
                    key = self._file_key(path)
                else:
                    size = next((row["filesize"] for row in group if row["filesize"] is not None), None)
                    if size is None:
                        continue
                if key in present:
                    present[key][1].extend(group)
                else:
                    present[key] = (size, group)
        finally:
            self._folder_cache = previous_cache
        files = []
        matched = 0
        found = set()
        for size, group in present.values():
            matched += len(group)
            if len(group) == 1:
                # Most files have one record, which already is its own merge
                # below; skipping the general path halves a large library's load.
                item = group[0]
                found.add(_identity(item))
                row = dict(item)
                row["filesize"] = size
                row["saved_at"] = item["saved_at"] or None
                files.append(row)
                continue
            found.update(_identity(item) for item in group)
            group.sort(key=priority, reverse=True)
            row = dict(group[0])
            row["filesize"] = size
            author = next((item for item in group if item["author"]), None)
            if author:
                row["author"], row["author_id"] = author["author"], author["author_id"]
            posted = next((item for item in group if item["posted_source"] == "metadata" and item["posted_at"]),
                          next((item for item in group if item["posted_at"]), None))
            if posted:
                row["posted_at"], row["posted_source"] = posted["posted_at"], posted["posted_source"]
            saved = [item["saved_at"] for item in group if item["saved_at"]]
            row["saved_at"] = min(saved) if saved else None
            if any(item["metadata_status"] == "embedded" for item in group):
                row["metadata_status"] = "embedded"
            author_identity = (row["author"], row["author_id"])
            if any(item["author_metadata_status"] == "embedded" and
                   (item["author"], item["author_id"]) == author_identity for item in group):
                row["author_metadata_status"] = "embedded"
            elif row["author_metadata_status"] == "embedded":
                row["author_metadata_status"] = "pending"
            files.append(row)
        return files, matched, found

    def _file_snapshot(self, *, verify_files: bool) -> tuple[list[dict], list[dict], int, set]:
        # Plain tuples zipped with the column names convert a whole library
        # noticeably faster than sqlite3.Row objects.
        # A decode failure keeps this frame in its error traceback. Finalize
        # the cursor explicitly so it cannot keep the database file locked
        # after its owner closes the connection to recover the catalog.
        with closing(self._db.cursor()) as cursor:
            cursor.row_factory = None
            cursor.execute("SELECT * FROM media")
            names = [column[0] for column in cursor.description]
            rows = [dict(zip(names, values)) for values in cursor]
        files, matched, found = self._unique_files(rows, verify_files=verify_files)
        return rows, files, matched, found

    def _ignored(self) -> set:
        return {(row[0], row[1], row[2]) for row in self._db.execute(
            "SELECT tweet_id,num,media_type FROM missing_choices WHERE ignored=1 "
            "UNION SELECT tweet_id,num,media_type FROM deletion_items WHERE status='pending' AND keep_deleted=1")}

    def _summary(self, rows: list[dict], files: list[dict], matched: int, found: set) -> dict:
        # A media is missing when no layout's record points at a present file;
        # older layouts' records of a file that still exists elsewhere are not.
        missing = {_identity(row) for row in rows} - found
        ignored = self._ignored()
        dates = [row["posted_at"] for row in rows if row["posted_at"]]
        counts = {kind: sum(row["media_type"] == kind for row in files) for kind in _TYPES}
        result = {
            "files": len(files), "posts": len({row["tweet_id"] for row in rows}),
            "current_posts": len({row["tweet_id"] for row in files}), "record_count": len(rows),
            "duplicate_records": matched - len(files), "unmatched_records": len(rows) - matched,
            "missing_files": len(missing - ignored), "ignored_missing": len(missing & ignored),
            "known_files": len(files), "bytes": sum(row["filesize"] for row in files),
            "unknown_bytes": sum(row["filesize"] is None for row in rows),
            "oldest_posted_at": min(dates) if dates else None,
            "newest_posted_at": max(dates) if dates else None,
            "estimated_dates": sum(row["posted_source"] == "id_estimate" for row in rows),
            "counts": counts, **counts,
            "embedded_sources": sum(row["metadata_status"] == "embedded" for row in files),
            "embedded_authors": sum(row["author_metadata_status"] == "embedded" for row in files),
            "mp4_gifs": sum(row["media_type"] == "animated_gif" and row["path"].lower().endswith(".mp4")
                            for row in files),
        }
        result["last_run"] = next(iter(self.runs(limit=1)), None)
        result["archivepaths"] = [str(self.account_dir / name) for name in _ARCHIVES.values()
                                  if (self.account_dir / name).is_file() and not (self.account_dir / name).is_symlink()]
        return result

    @_safe
    def summary(self, *, verify_files: bool = True) -> dict:
        return self._summary(*self._file_snapshot(verify_files=verify_files))

    @_safe
    def overview(self, *, verify_files: bool = True, top: int | None = 20, include_missing: bool = True) -> dict:
        """Summary, charts and missing files share one snapshot, even during downloads."""
        with self._read_snapshot():
            rows, files, matched, found = self._file_snapshot(verify_files=verify_files)
            result = self._summary(rows, files, matched, found)
            result["stats"] = self._statistics(files, top)
            result["missing"] = self._missing(rows, found) if include_missing else []
        return result

    @_safe
    def present_files(self) -> list[dict]:
        """Recorded current files, one per physical file, newest save first."""
        _, files, *_ = self._file_snapshot(verify_files=False)
        files.sort(key=lambda row: row["saved_at"] or "", reverse=True)
        return files

    @_safe
    def missing_media(self, *, verify_files: bool = True) -> list[dict]:
        rows, _, _, found = self._file_snapshot(verify_files=verify_files)
        return self._missing(rows, found)

    @staticmethod
    def _missing_version(group):
        return "|".join(sorted(row["folder_mode"] + "/" + row["updated_at"] for row in group))

    def _missing(self, rows: list[dict], found: set, *, with_versions=False) -> list[dict]:
        """One entry per media without any present file, newest save first.

        Each carries what is known across its layouts, whether the user chose
        not to download it again, and the key that names it in an archive.
        Return the complete snapshot so filtering and paging cannot hide older
        media behind the user's choices to keep newer files deleted.
        """
        groups = {}
        for row in rows:
            identity = _identity(row)
            if identity not in found:
                groups.setdefault(identity, []).append(row)
        ignored = self._ignored()
        # A recycle marks its files missing in the same commit, so the
        # times match exactly; a later deletion in Explorer does not.
        removed = {(row[0], row[1], row[2], row[4]): row[3] for row in self._db.execute(
            "SELECT tweet_id,num,media_type,status,finished_at FROM deletion_items "
            "WHERE status IN ('recycled','interrupted') AND finished_at!=''")}
        items = []
        for identity, group in groups.items():
            group.sort(key=lambda row: (row["record_source"] == "saved", row["updated_at"]), reverse=True)
            item = {key: group[0][key] for key in ("tweet_id", "num", "media_type", "filename", "source_url")}
            item["author"] = next((row["author"] for row in group if row["author"]), "")
            item["author_id"] = next((row["author_id"] for row in group if row["author_id"]), "")
            posted = next((row for row in group if row["posted_source"] == "metadata" and row["posted_at"]),
                          next((row for row in group if row["posted_at"]), None))
            item["posted_at"] = posted["posted_at"] if posted else None
            item["posted_source"] = posted["posted_source"] if posted else ""
            saved = [row["saved_at"] for row in group if row["saved_at"]]
            item["saved_at"] = min(saved) if saved else None
            item["folder_modes"] = sorted({row["folder_mode"] for row in group})
            item["last_path"] = next((row["last_path"] for row in group if row.get("last_path")), "")
            item["missing_since"] = max((row.get("missing_since") or "" for row in group), default="")
            item["ignored"] = identity in ignored
            item["removed"] = ("declined" if group[0]["record_source"] == "declined" else
                               removed.get((*identity, item["missing_since"]), ""))
            item["archive_key"] = archive_key(*identity)
            if with_versions:
                item["version"] = self._missing_version(group)
            items.append(item)
        items.sort(key=lambda item: (item["saved_at"] or item["posted_at"] or "", item["tweet_id"], item["num"]),
                   reverse=True)
        tweets = sorted({item["tweet_id"] for item in items})
        details = {}
        if tweets and self._has_table("tweets"):
            has_hashtags = self._has_column("tweets", "hashtags")
            select_cols = "tweet_id,content,hashtags" if has_hashtags else "tweet_id,content,'' AS hashtags"
            for start in range(0, len(tweets), 500):
                chunk = tweets[start:start + 500]
                marks = ",".join("?" for _ in chunk)
                for row in self._db.execute(f"SELECT {select_cols} FROM tweets WHERE tweet_id IN (" + marks + ")",
                                            chunk):
                    details[row[0]] = (row[1], row[2])
        for item in items:
            item["content"], item["hashtags"] = details.get(item["tweet_id"], ("", ""))
        return items

    @_safe
    def set_missing_ignored(self, items, ignored: bool) -> int:
        """Remember whether chosen missing media should stay deleted.

        ``items`` holds (tweet_id, num, media_type). The newest choice wins
        when records from another PC are merged.
        """
        if type(ignored) is not bool:
            raise HistoryError(_HISTORY_HELP)
        rows = []
        for tweet_id, number, media_type in items:
            tweet_id = str(tweet_id)
            if (not re.fullmatch(r"[0-9]{1,20}", tweet_id) or isinstance(number, bool) or not isinstance(number, int)
                    or not 1 <= number <= 10000 or media_type not in _TYPES):
                raise HistoryError(_HISTORY_HELP)
            rows.append((tweet_id, number, media_type, int(ignored), _now()))
        with self._db:
            self._db.executemany(
                "INSERT INTO missing_choices(tweet_id,num,media_type,ignored,updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(tweet_id,num,media_type) DO UPDATE SET ignored=excluded.ignored,updated_at=excluded.updated_at",
                rows)
        return len(rows)

    @_safe
    def ignored_media(self) -> set:
        """Media the user chose not to download again, in any layout."""
        return self._ignored()

    def _read_skipped(self, statement, parameters=()):
        """Rows from ``missing_choices``, or None when this catalog has no such table."""
        try:
            return list(self._db.execute(statement, parameters))
        except sqlite3.OperationalError as error:
            # A catalog from before this table still opens. It has no skips.
            if "no such table" in str(error):
                return None
            raise

    def _excluded_count(self) -> int:
        found = self._read_skipped("SELECT COUNT(*) AS total FROM missing_choices WHERE ignored=1")
        return 0 if found is None else found[0]["total"]

    def _excluded_identities(self, limit=None) -> list[tuple]:
        """Skip identities, newest first. Display columns are not read."""
        statement = ("SELECT tweet_id,num,media_type FROM missing_choices WHERE ignored=1 "
                     "ORDER BY updated_at DESC,tweet_id,num")
        parameters = ()
        if limit is not None:
            statement += " LIMIT ?"
            parameters = (limit,)
        found = self._read_skipped(statement, parameters)
        if found is None:
            return []
        return [(row["tweet_id"], row["num"], row["media_type"]) for row in found]

    def _excluded_scope(self):
        rows = self._read_skipped(
            "SELECT tweet_id,num,media_type,updated_at FROM missing_choices WHERE ignored=1 "
            "ORDER BY updated_at DESC,tweet_id,num")
        return {(row["tweet_id"], row["num"], row["media_type"]): row["updated_at"] for row in rows or ()}

    def _excluded_display(self, limit, offset) -> list[dict]:
        """One page of skips, with author and post time from the catalog.

        The media primary key starts with the folder layout, so each identity
        is read once per layout. A lookup that ignores the layout scans the
        whole catalog for every skip, which made this list wait several seconds
        once a library had grown.
        """
        found = self._read_skipped(
            "SELECT tweet_id,num,media_type,updated_at FROM missing_choices WHERE ignored=1 "
            "ORDER BY updated_at DESC,tweet_id,num LIMIT ? OFFSET ?", (limit, offset))
        if not found:
            return []
        rows = []
        for choice in found:
            author, author_at = "", ""
            posted, posted_at = "", ""
            declined = False
            for mode in sorted(_MODES):
                media = self._db.execute(
                    "SELECT author,posted_at,record_source,updated_at FROM media "
                    "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                    (mode, choice["tweet_id"], choice["num"], choice["media_type"])).fetchone()
                if media is None:
                    continue
                updated = media["updated_at"] or ""
                if media["author"] and updated >= author_at:
                    author, author_at = media["author"], updated
                if media["posted_at"] and updated >= posted_at:
                    posted, posted_at = media["posted_at"], updated
                declined = declined or media["record_source"] == "declined"
            rows.append({
                "tweet_id": choice["tweet_id"], "num": choice["num"], "media_type": choice["media_type"],
                "author": author, "posted_at": posted, "updated_at": choice["updated_at"] or "",
                "detail": ("저장 확인에서 ‘이 사진 다시 받지 않기’를 골랐습니다." if declined
                           else "다시 받지 않도록 빼 두었습니다."),
            })
        return rows

    @_safe
    def excluded_media(self, *, page=0, page_size=50) -> dict:
        """One page of media the user can still choose to save again."""
        if type(page) is not int or page < 0 or type(page_size) is not int or not 1 <= page_size <= 200:
            raise ValueError("invalid excluded page")
        total = self._excluded_count()
        pages = (total + page_size - 1) // page_size if total else 0
        page = min(page, max(0, pages - 1))
        rows = self._excluded_display(page_size, page * page_size) if total else []
        return {"rows": rows, "total": total, "page": page, "pages": pages, "page_size": page_size}

    @_safe
    def excluded_archive_keys(self, limit=2000) -> tuple:
        """Archive keys of every current skip, for one retry of the whole list."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 2000:
            raise ValueError("invalid excluded key limit")
        return tuple(archive_key(*identity) for identity in self._excluded_identities(limit))

    def _stable_missing_folders(self, approved):
        # Recheck the directories whose validation a read-only pass shared.
        # Substitution, an inaccessible path or an unplugged drive invalidates it.
        if not self._available_media_folder():
            return False
        try:
            for folder, version in (approved or {}).items():
                current = folder.lstat()
                if (current.st_dev, current.st_ino) != version or not self._real_folders(folder):
                    return False
        except (OSError, ValueError):
            return False
        return True

    def _confirmed_missing(self, path: str, parents: dict | None = None, *, approved=None) -> bool:
        """A missing name is actionable only under our current, reachable root.

        Never treat a failed stat, a directory, a link or an old location as
        evidence of deletion. Most photos still exist: check them just once.
        Only a read-only sweep may share the ancestor checks between files.
        """
        if not path:
            return True  # An archive-only record has never named a local file.
        try:
            candidate = Path(path)
            if not candidate.is_absolute() or ".." in candidate.parts or not _within(candidate, self.output_dir):
                return False
            if any(_within(candidate, folder) for folder in self._app_data):
                return False
            if parents is None:
                return self.is_download_path(path) and self._deletion_path_absent(path)
            folder = candidate.parent
            if folder not in parents:
                parents[folder] = self._real_folders(folder)
            if not parents[folder]:
                return False
            try:
                candidate.lstat()
            except FileNotFoundError:
                # Each file gets its own lstat. Only for ordinary generated
                # names can the remaining root checks be shared with a sibling.
                # Actions always take the full path below.
                if approved is not None and _FILENAME.fullmatch(candidate.name):
                    if folder in approved:
                        return not self._drive_disconnected(path)
                    checked = self._path_in_root(candidate, self.output_dir)
                    if checked is None:
                        return False
                    if checked == candidate:
                        try:
                            stamp = folder.lstat()
                        except FileNotFoundError:
                            pass  # a missing subfolder is not a reusable check
                        else:
                            approved[folder] = (stamp.st_dev, stamp.st_ino)
                    return not self._drive_disconnected(path)
                return self.is_download_path(path) and not self._drive_disconnected(path)
        except (OSError, ValueError):
            return False
        return False

    def _lost_identities(self) -> set:
        # Share parent lookups only for this read. Exclusion and retry checks
        # must inspect the actual path again, even within one connection.
        previous = self._folder_cache
        self._folder_cache = {}
        try:
            return self._scan_lost_identities()
        finally:
            self._folder_cache = previous

    def _scan_lost_identities(self) -> set:
        """Count and list the same gallery items. A surviving copy protects all layouts."""
        if not self._available_media_folder():
            return set()
        where, params = self._filter_clause("all", "", include_deleted=False)
        blocked = self._ignored()
        lost = set()
        approved = {}
        parents = {}
        checked = set()
        for row in self._db.execute(
                "SELECT tweet_id,num,media_type,path,last_path FROM media" + where, params):
            identity = (row[0], row[1], row[2])
            if identity in blocked:
                continue
            if self._confirmed_missing(row[3] or row[4], parents, approved=approved):
                lost.add(identity)
                if not row[3]:
                    checked.add((identity, row[4]))
            else:
                blocked.add(identity)
                lost.discard(identity)
        # A layout hidden by the gallery may still point to a restored photo.
        # Check its last location too before offering to retry or exclude.
        if lost:
            for row in self._db.execute(
                    "SELECT tweet_id,num,media_type,last_path FROM media WHERE path='' AND last_path!=''"):
                identity = (row[0], row[1], row[2])
                if (identity in lost and (identity, row[3]) not in checked
                        and not self._confirmed_missing(row[3], parents, approved=approved)):
                    lost.discard(identity)
        return lost if self._stable_missing_folders(approved) else set()

    def _available_media_folder(self) -> bool:
        try:
            return self.media_dir.is_dir() and self._real_folders(self.media_dir)
        except OSError:
            return False

    def _lost_items(self) -> list[dict]:
        """Fetch descriptions only for absent photos, in the same catalog snapshot."""
        with self._read_snapshot():
            lost = list(self._lost_identities())
            if not lost:
                return []
            rows = []
            for start in range(0, len(lost), 250):
                batch = lost[start:start + 250]
                marks = ",".join("(?,?,?)" for _ in batch)
                rows.extend(dict(row) for row in self._db.execute(
                    f"WITH wanted(t,n,k) AS (VALUES {marks}) SELECT media.* FROM wanted CROSS JOIN media "
                    f"ON media.folder_mode IN {_MODE_LIST} AND media.tweet_id=t AND media.num=n "
                    "AND media.media_type=k", [v for identity in batch for v in identity]))
            return self._missing(rows, set(), with_versions=True)

    @_safe
    def lost_count(self) -> int:
        """Count without fetching post text, tags or metadata for the whole library."""
        with self._read_snapshot():
            return len(self._lost_identities())

    @_safe
    def lost_media(self, *, page=0, page_size=50, through=False) -> dict:
        """One page of media whose saved file is gone and that the person has not excluded."""
        if (type(page) is not int or page < 0 or type(page_size) is not int
                or not 1 <= page_size <= 200 or type(through) is not bool):
            raise ValueError("invalid lost page")
        items = self._lost_items()
        total = len(items)
        pages = (total + page_size - 1) // page_size if total else 0
        page = min(page, max(0, pages - 1))
        start = 0 if through else page * page_size
        rows = [{"tweet_id": item["tweet_id"], "num": item["num"], "media_type": item["media_type"],
                 "author": item["author"], "posted_at": item["posted_at"] or "",
                 "saved_at": item["saved_at"] or "", "missing_since": item["missing_since"] or ""}
                for item in items[start:(page + 1) * page_size]]
        return {"rows": rows, "total": total, "page": page, "pages": pages, "page_size": page_size}

    @_safe
    def lost_archive_keys(self, limit=2000) -> tuple:
        """Archive keys of the lost media, for one download of the whole list."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 2000:
            raise ValueError("invalid lost key limit")
        return tuple(item["archive_key"] for item in self._lost_items()[:limit])

    def _lost_targets(self, chosen: list[tuple], *, cancelled=None, versions=None) -> list[tuple]:
        """Subset of ``chosen`` that currently match ``_lost_items`` without scanning every file."""
        if not chosen or not self._available_media_folder():
            return []
        ignored = self._ignored()
        where, params = self._filter_clause("all", "", include_deleted=False)
        listed_sql = ("SELECT 1 FROM media" + where + (" AND " if where else " WHERE ")
                      + f"media.folder_mode IN {_MODE_LIST} AND media.tweet_id=? AND media.num=? "
                      "AND media.media_type=? LIMIT 1")
        targets = []
        parents = {}
        approved = {} if self._folder_cache is not None else None
        for index, identity in enumerate(chosen):
            if cancelled and index % 64 == 0 and cancelled():
                return []
            if identity in ignored or self._db.execute(listed_sql, (*params, *identity)).fetchone() is None:
                continue
            locations = self._lost_locations(identity)
            if versions is not None and versions.get(identity) != self._missing_version(locations):
                continue
            if locations and all(self._confirmed_missing(row["path"] or row["last_path"], parents, approved=approved)
                                 for row in locations):
                targets.append(identity)
        return targets if self._stable_missing_folders(approved) else []

    def _lost_locations(self, identity):
        return self._db.execute(
            f"SELECT folder_mode,path,last_path,updated_at FROM media WHERE folder_mode IN {_MODE_LIST} "
            "AND tweet_id=? AND num=? AND media_type=?", identity).fetchall()

    @_safe
    def exclude_lost(self, items=None, *, versions=None) -> int:
        """Take lost media out of the gallery and stop downloading them again. Records stay.

        ``items`` is ``(tweet_id, num, media_type)``, or ``None`` for every lost
        media. Only media that are lost at this moment are touched: a record
        that points at a file which exists is never changed. Each record keeps
        its last location, so a file that returns there is reconnected, and
        ``release_excluded`` takes the choice back. Returns how many were excluded.
        """
        if items is None:
            lost = {(item["tweet_id"], item["num"], item["media_type"]) for item in self._lost_items()}
            targets = sorted(lost)
        else:
            chosen = []
            for tweet_id, number, media_type in items:
                tweet_id = str(tweet_id)
                if (not re.fullmatch(r"[0-9]{1,20}", tweet_id) or isinstance(number, bool)
                        or not isinstance(number, int) or not 1 <= number <= 10000
                        or media_type not in _TYPES):
                    raise HistoryError(_HISTORY_HELP)
                chosen.append((tweet_id, number, media_type))
            targets = self._lost_targets(list(dict.fromkeys(chosen)), versions=versions)
        if not targets:
            return 0
        stamp = _now()
        excluded = 0
        with self._db:
            for identity in targets:
                rows = self._lost_locations(identity)
                # Recheck at the point of the change, even for the whole-list action.
                if (not rows or not self._available_media_folder()
                        or (versions is not None and versions.get(identity) != self._missing_version(rows))
                        or not all(self._confirmed_missing(row["path"] or row["last_path"]) for row in rows)):
                    continue
                for row in rows:
                    if not row["path"]:
                        continue
                    record = (row["folder_mode"], *identity)
                    self._db.execute(
                        "UPDATE media SET last_path=path,missing_since=?,path='',filesize=NULL,updated_at=? "
                        "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND path=?",
                        (stamp, stamp, *record, row["path"]))
                    for table in ("image_hashes", "ai_unreadable"):
                        if self._has_table(table):
                            self._db.execute(
                                "DELETE FROM " + table + " WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                                record)
                self._db.execute(
                    "INSERT INTO missing_choices(tweet_id,num,media_type,ignored,updated_at) VALUES (?,?,?,1,?) "
                    "ON CONFLICT(tweet_id,num,media_type) DO UPDATE SET ignored=1,updated_at=excluded.updated_at",
                    (*identity, stamp))
                excluded += 1
        return excluded

    @_safe
    def release_excluded(self, items=None) -> int:
        """Allow a later save to download these again. Catalog rows stay.

        Clearing the skip flag is not the same as deleting the list entry that
        merely described a failure. Archive entries are removed only when no
        saved path remains, so a file that is still on disk is not fetched again
        over itself. ``items`` is ``(tweet_id, num, media_type)`` or ``None``
        for every current skip. Media released without a file are remembered
        like files skipped in a save review, so the next quick save goes on
        until it has met them instead of stopping at a run of saved files.
        """
        targets = []
        if items is None:
            targets = self._excluded_identities()
        else:
            for tweet_id, number, media_type in items:
                tweet_id = str(tweet_id)
                if (not re.fullmatch(r"[0-9]{1,20}", tweet_id) or isinstance(number, bool)
                        or not isinstance(number, int) or not 1 <= number <= 10000
                        or media_type not in _TYPES):
                    raise HistoryError(_HISTORY_HELP)
                targets.append((tweet_id, number, media_type))
        if not targets:
            return 0
        stamp = _now()
        released = []
        # The layout list lets SQLite use the primary key for each lookup.
        modes = sorted(_MODES)
        with self._db:
            for tweet_id, number, media_type in targets:
                row = self._db.execute(
                    "SELECT ignored FROM missing_choices WHERE tweet_id=? AND num=? AND media_type=?",
                    (tweet_id, number, media_type)).fetchone()
                if row is None or not row["ignored"]:
                    continue
                present = self._db.execute(
                    "SELECT 1 FROM media WHERE folder_mode IN (" + ",".join("?" for _ in modes) + ") "
                    "AND tweet_id=? AND num=? AND media_type=? AND path!='' LIMIT 1",
                    (*modes, tweet_id, number, media_type)).fetchone()
                self._db.execute(
                    "UPDATE missing_choices SET ignored=0,updated_at=? "
                    "WHERE tweet_id=? AND num=? AND media_type=? AND ignored=1",
                    (stamp, tweet_id, number, media_type))
                released.append((tweet_id, number, media_type, present is None))
            # The two halves of allow_download_again, the first in this commit.
            self._remember_for_review({tuple(identity) for *identity, drop in released if drop})
        self._drop_archive_skips([identity for *identity, drop in released if drop])
        return len(released)

    @_safe
    def allow_download_again(self, identities, *, meet_in_quick_save: bool = True) -> None:
        """Let later saves download these media again.

        Their lines leave the downloaded lists, and the next quick save goes
        on until it has met them instead of stopping at a run of saved files.
        Without ``meet_in_quick_save`` only the lines go, as after a delete
        with the switch off: a save checking the whole list fetches them.
        Only for media without a file here; the caller has checked. ``identities``
        holds (tweet_id, num, media_type).
        """
        wanted = self._media_identities(identities)
        if not wanted:
            return
        if meet_in_quick_save:
            with self._db:
                self._remember_for_review(wanted)
        self._drop_archive_skips(sorted(wanted))

    def keep_out_of_downloads(self, identities) -> None:
        """Keep these media out of later saves, as a delete with the switch on does.

        Each downloaded list here gets the media's line where it has none.
        ``identities`` holds (tweet_id, num, media_type).
        """
        wanted = self._media_identities(identities)
        if not wanted:
            return
        entries = []
        for tweet_id, number, media_type in sorted(wanted):
            key = archive_key(tweet_id, number, media_type)
            entries.append((f"twitter{key}", f"twitter{key}", key))
        for name in _ARCHIVES.values():
            path = self.account_dir / name
            if not path.is_file() or self._linked(path):
                continue
            try:
                with closing(sqlite3.connect(path, timeout=5)) as database:
                    database.execute("PRAGMA busy_timeout=5000")
                    if database.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive'").fetchone() is None:
                        continue
                    database.executemany("INSERT INTO archive(entry) SELECT ? WHERE NOT EXISTS "
                                         "(SELECT 1 FROM archive WHERE entry=? OR entry=?)", entries)
                    database.commit()
            except sqlite3.Error:
                raise HistoryError(_HISTORY_HELP) from None

    @staticmethod
    def _media_identities(identities) -> set:
        """(tweet_id, num, media_type) triples, checked as they come from outside the store."""
        wanted = set()
        for tweet_id, number, media_type in identities:
            if (not isinstance(tweet_id, str) or not re.fullmatch(r"[0-9]{1,20}", tweet_id)
                    or type(number) is not int or not 1 <= number <= 10000 or media_type not in _TYPES):
                raise HistoryError(_HISTORY_HELP)
            wanted.add((tweet_id, number, media_type))
        return wanted

    def _remember_for_review(self, wanted: set) -> None:
        """In the caller's transaction: media the next quick save has to meet."""
        remembered = self._db.execute("SELECT value FROM catalog_meta WHERE key='review_pending'").fetchone()
        pending = set() if remembered is None else _review_pending_items(remembered[0])
        # A damaged value already makes the next save check the whole list.
        if pending is not None and wanted - pending:
            self._db.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('review_pending',?)",
                             (json.dumps(sorted(pending | wanted), separators=(",", ":")),))

    def _drop_archive_skips(self, identities) -> None:
        """Forget download-archive hits for media that was never kept as a file."""
        if not identities:
            return
        entries = []
        for tweet_id, number, media_type in identities:
            key = archive_key(tweet_id, number, media_type)
            entries.append((f"twitter{key}", key))
        for name in _ARCHIVES.values():
            path = self.account_dir / name
            if not path.is_file() or self._linked(path):
                continue
            try:
                with closing(sqlite3.connect(path, timeout=5)) as database:
                    database.execute("PRAGMA busy_timeout=5000")
                    if database.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive'").fetchone() is None:
                        continue
                    database.executemany("DELETE FROM archive WHERE entry=? OR entry=?", entries)
                    database.commit()
            except sqlite3.Error:
                raise HistoryError(_HISTORY_HELP) from None

    @_safe
    def begin_deletion(self, batch_id: str, row: dict, keep_deleted: bool, signature) -> str:
        """Commit intent before the worker moves one approved file to the Recycle Bin.

        The journal preserves the original record even after a successful move
        clears its present-file path. File operations belong to the protected
        worker; recording intent never removes a file or its media history.
        """
        if (not isinstance(batch_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", batch_id)
                or type(keep_deleted) is not bool or not isinstance(row, dict)
                or not isinstance(signature, (list, tuple)) or len(signature) != 4
                or any(type(value) is not int or value < 0 for value in signature)):
            raise HistoryError(_HISTORY_HELP)
        tweet_id, number, media_type = row.get("tweet_id"), row.get("num"), row.get("media_type")
        mode, path = row.get("folder_mode"), row.get("path")
        if (not isinstance(tweet_id, str) or not re.fullmatch(r"[0-9]{1,20}", tweet_id)
                or type(number) is not int or not 1 <= number <= 10000
                or media_type not in _TYPES or mode not in _MODES
                or not isinstance(path, str) or not path or not Path(path).is_absolute()
                or not self.is_media_path(path)):
            raise HistoryError(_HISTORY_HELP)
        stored = self._db.execute(
            "SELECT * FROM media WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
            (mode, tweet_id, number, media_type)).fetchone()
        if stored is None or not stored["path"] or self._file_key(stored["path"]) != self._file_key(path):
            raise HistoryError(_HISTORY_HELP)
        ident = uuid.uuid4().hex
        with self._db:
            self._db.execute(
                "INSERT INTO deletion_items(id,batch_id,tweet_id,num,media_type,folder_mode,path,filename,"
                "filesize,signature,posted_at,author,created_at,status,keep_deleted) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?)",
                (ident, batch_id, tweet_id, number, media_type, mode, str(Path(os.path.abspath(path))),
                 stored["filename"] or Path(path).name, signature[2], json.dumps(list(signature)),
                 stored["posted_at"], stored["author"], _now(), int(keep_deleted)))
        return ident

    @staticmethod
    def _drive_disconnected(path: str, cache: dict[str, bool] | None = None) -> bool:
        anchor = Path(path).anchor if path else ""
        if not anchor:
            return False
        if cache is not None and anchor in cache:
            return cache[anchor]
        try:
            disconnected = not Path(anchor).exists()
        except OSError:
            disconnected = True
        if cache is not None:
            cache[anchor] = disconnected
        return disconnected

    @staticmethod
    def _deletion_path_absent(path: str) -> bool:
        candidate = Path(path)
        # A disconnected drive is also FileNotFoundError (WinError 3). That is
        # not evidence the file was removed; the catalog path has to remain so
        # a later save does not fetch it again.
        if HistoryStore._drive_disconnected(path):
            return False
        try:
            candidate.lstat()
        except FileNotFoundError:
            return True
        except OSError:
            pass  # An inaccessible file is not evidence that it was removed.
        return False

    def _apply_deleted_path(self, item: dict, stamp: str) -> list:
        """Update only records of this physical path, within the journal commit."""
        path = item["path"]
        identities = {(item["tweet_id"], item["num"], item["media_type"])}
        # A file recreated at the original path is a present file. Never clear
        # its catalog path merely because an earlier copy was recycled.
        if self._deletion_path_absent(path) and self.is_media_path(path):
            # File names begin with their tweet ID, so only that tweet's
            # records can share this path. The mode list lets SQLite use the
            # primary key instead of reading the whole library for each file.
            modes = sorted(_MODES)
            matching = [row for row in self._db.execute(
                "SELECT folder_mode,tweet_id,num,media_type,path,last_path FROM media "
                "WHERE folder_mode IN (" + ",".join("?" for _ in modes) + ") AND tweet_id=? "
                "AND (path!='' OR last_path!='')", (*modes, item["tweet_id"]))
                        if self._file_key(row["path"] or row["last_path"]) == self._file_key(path)]
            for row in matching:
                identities.add((row["tweet_id"], row["num"], row["media_type"]))
                self._db.execute(
                    "UPDATE media SET last_path=CASE WHEN path='' THEN last_path ELSE path END,"
                    "missing_since=CASE WHEN path='' THEN missing_since ELSE ? END,"
                    "path='',filesize=NULL,updated_at=? "
                    "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND path=?",
                    (stamp, stamp, row["folder_mode"], row["tweet_id"], row["num"], row["media_type"], row["path"]))
                if self._has_table("image_hashes"):
                    self._db.execute(
                        "DELETE FROM image_hashes WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                        (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]))
                if self._has_table("ai_unreadable"):
                    self._db.execute(
                        "DELETE FROM ai_unreadable WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                        (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]))
        for identity in identities:
            self._db.execute(
                "INSERT INTO missing_choices(tweet_id,num,media_type,ignored,updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(tweet_id,num,media_type) DO UPDATE SET ignored=excluded.ignored,updated_at=excluded.updated_at",
                (*identity, item["keep_deleted"], stamp))
        return list(identities)

    @_safe
    def finish_deletion(self, ident: str, status: str, message: str = "", recycle_path: str = "") -> None:
        """Persist a verified outcome; repeated completion is harmless.

        ``recycled`` is supplied only after the native worker verifies a
        Recycle Bin receipt. Missing paths alone are never called successful.
        """
        if (not isinstance(ident, str) or status not in _DELETION_STATUSES - {"pending"}
                or not isinstance(message, str) or not isinstance(recycle_path, str)):
            raise HistoryError(_HISTORY_HELP)
        stored = self._db.execute("SELECT * FROM deletion_items WHERE id=?", (ident,)).fetchone()
        if stored is None:
            raise HistoryError(_HISTORY_HELP)
        item = dict(stored)
        if item["status"] != "pending":
            return
        stamp = _now()
        with self._db:
            drop_archive = []
            if status == "recycled" or (status == "interrupted" and self._deletion_path_absent(item["path"])):
                identities = self._apply_deleted_path(item, stamp)
                # The switch starts on; when the person turns it off, the next save should
                # fetch the file again. gallery-dl returns on an archive hit
                # before it notices the file is gone. Drop the key only when
                # no copy remains; a file still on disk keeps its key.
                if not item["keep_deleted"]:
                    for identity in identities:
                        # Naming the layouts lets SQLite use the primary key; without them
                        # it read every record of the media type for each file sent.
                        present = self._db.execute(
                            f"SELECT 1 FROM media WHERE folder_mode IN {_MODE_LIST} AND tweet_id=? AND num=? "
                            "AND media_type=? AND path!='' LIMIT 1", identity).fetchone()
                        if present is None:
                            drop_archive.append(identity)
            self._db.execute(
                "UPDATE deletion_items SET status=?,message=?,recycle_path=?,finished_at=? WHERE id=? AND status='pending'",
                (status, _clean_text(message, 2000), recycle_path, stamp, ident))
        if drop_archive:
            self._drop_archive_skips(drop_archive)

    @_safe
    def pending_deletions(self) -> list[dict]:
        return self._read_rows("SELECT * FROM deletion_items WHERE status='pending' ORDER BY created_at,id")

    @_safe
    def reconcile_deletions(self) -> dict:
        """Settle interrupted intents while the caller holds the output locks.

        A surviving file remains untouched. A vanished file is marked as an
        uncertain interruption, retaining the chosen download policy and its
        original path in the journal. This never retries a deletion.
        """
        result = {"interrupted": 0, "missing": 0}
        for item in self.pending_deletions():
            absent = self._deletion_path_absent(item["path"])
            self.finish_deletion(item["id"], "interrupted",
                                 "작업이 중단되어 휴지통 이동 결과를 확인하지 못했습니다. 파일과 Windows 휴지통을 확인해 주세요."
                                 if absent else "이전 삭제 작업이 중단되었습니다. 파일은 그대로 두었습니다.")
            result["interrupted"] += 1
            result["missing"] += int(absent)
        return result

    @_safe
    def deletion_page(self, page=0, page_size=100) -> dict:
        def reader(limit, offset):
            return self._read_rows(
                "SELECT * FROM deletion_items ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?", (limit, offset))
        return self._page("deletion_items", (), page, page_size, reader)

    @staticmethod
    def _record_filter(media_type, query, period=None, author="", include_deleted=True, hashtag="",
                       favorite_only=False, user_tag="", duplicate_only=False,
                       ai_category="", ai_origin="", *,
                       has_hashtags=True, has_favorites=True, has_media_tags=True, has_image_hashes=True,
                       has_cluster_id=True, selective_filters=()):
        """WHERE clause on media; ``period`` is (field, first day, last day).

        Days are inclusive YYYY-MM-DD dates in Korean time, either may be empty.
        Stored times are Korean-time ISO strings, so they compare as text.
        """
        if media_type not in _TYPES | {"all"} or not isinstance(query, str) or type(include_deleted) is not bool:
            raise HistoryError(_HISTORY_HELP)
        clauses, params = [], []
        if not include_deleted:
            # A review refusal has never been saved. It belongs to the
            # hidden missing list until a real copy is downloaded/restored.
            # The explicit boolean comparison reads the indexed path flag
            # while paging. Present files then skip the other deletion checks
            # without looking up every skipped row's full path in the table.
            clauses.append("NOT ((media.path='')=1 AND media.record_source='declined')")
            # Likewise a missing file the person hid ('다시 받지 않기').
            clauses.append("NOT ((media.path='')=1 AND EXISTS (SELECT 1 FROM missing_choices WHERE "
                           "missing_choices.tweet_id=media.tweet_id AND missing_choices.num=media.num AND "
                           "missing_choices.media_type=media.media_type AND missing_choices.ignored=1))")
            clauses.append("NOT ((media.path='')=1 AND media.last_path!='' AND EXISTS ("
                           "SELECT 1 FROM deletion_items WHERE deletion_items.tweet_id=media.tweet_id "
                           "AND deletion_items.num=media.num AND deletion_items.media_type=media.media_type "
                           "AND deletion_items.path=media.last_path "
                           + ("COLLATE NOCASE " if os.name == "nt" else "") +
                           "AND deletion_items.status IN ('recycled','interrupted') "
                           "AND (media.missing_since='' OR COALESCE(deletion_items.finished_at,'')='' "
                           "OR media.missing_since<=deletion_items.finished_at)))")
            # One entry per file, and one per media that has no file anywhere:
            # a second record of the same path, or an old layout's record of a
            # photo that is here, is not another photo.
            clauses.append("NOT " + _shadowed("media"))
            clauses.append("NOT " + _fileless_elsewhere("media"))
        if media_type != "all":
            clauses.append("media.media_type=?")
            params.append(media_type)
        if query:
            escaped_q = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            if has_hashtags:
                clauses.append("(media.author LIKE ? ESCAPE '\\' OR media.tweet_id LIKE ? ESCAPE '\\' OR media.filename LIKE ? ESCAPE '\\'"
                               " OR tweets.content LIKE ? ESCAPE '\\' OR tweets.hashtags LIKE ? ESCAPE '\\')")
                params.extend(["%" + escaped_q + "%"] * 5)
            else:
                clauses.append("(media.author LIKE ? ESCAPE '\\' OR media.tweet_id LIKE ? ESCAPE '\\' OR media.filename LIKE ? ESCAPE '\\'"
                               " OR tweets.content LIKE ? ESCAPE '\\')")
                params.extend(["%" + escaped_q + "%"] * 4)
        if hashtag:
            if not isinstance(hashtag, str):
                raise HistoryError(_HISTORY_HELP)
            tag = hashtag.strip()
            if tag and not tag.startswith("#"):
                tag = "#" + tag
            if tag and tag != "#":
                if not has_hashtags:
                    clauses.append("0")
                else:
                    escaped = tag.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    clauses.append("(' ' || tweets.hashtags || ' ') LIKE ? ESCAPE '\\'")
                    params.append("% " + escaped + " %")
        if favorite_only:
            if not has_favorites:
                clauses.append("0")
            elif "favorite_only" in selective_filters:
                clauses.append("media.rowid IN (" + _on_file_rowids("favorites", "mark") + ")")
            else:
                clauses.append("EXISTS (SELECT 1 FROM favorites AS mark WHERE " + _on_file("mark") + ")")
        if user_tag:
            tag = _normalize_tag(user_tag)
            if tag:
                if not has_media_tags:
                    clauses.append("0")
                elif "user_tag" in selective_filters:
                    clauses.append("media.rowid IN (" + _on_file_rowids(
                        "media_tags", "mark", " AND mark.source='user' AND mark.tag=?") + ")")
                    params.extend((tag, tag))
                else:
                    # Keep the correlated primary-key lookup on media_tags instead of
                    # scanning every row with this (source, tag) pair in the library.
                    clauses.append("EXISTS (SELECT 1 FROM media_tags AS mark WHERE " + _on_file("mark") +
                                   " AND +mark.source='user' AND +mark.tag=?)")
                    params.append(tag)
        if ai_category:
            tag = _normalize_tag(ai_category) if isinstance(ai_category, str) else ""
            if not tag or len(tag) > _TAG_LIMIT or not has_media_tags:
                clauses.append("0")
            else:
                origin = ai_origin if ai_origin in {"ai", "confirmed"} else ""
                if origin:
                    if "ai_category" in selective_filters:
                        clauses.append(
                            "media.rowid IN (SELECT m.rowid FROM media_tags AS label CROSS JOIN media AS m "
                            "ON m.folder_mode=label.folder_mode AND m.tweet_id=label.tweet_id "
                            "AND m.num=label.num AND m.media_type=label.media_type "
                            "WHERE label.source=? AND label.tag=?)"
                        )
                        params.extend((origin, tag))
                    else:
                        clauses.append("EXISTS (SELECT 1 FROM media_tags WHERE media_tags.folder_mode=media.folder_mode "
                                       "AND media_tags.tweet_id=media.tweet_id AND media_tags.num=media.num "
                                       "AND media_tags.media_type=media.media_type AND media_tags.tag=? "
                                       "AND media_tags.source=?)")
                        params.extend((tag, origin))
                elif "ai_category" in selective_filters:
                    clauses.append(
                        "media.rowid IN ("
                        "SELECT m.rowid FROM media_tags AS label CROSS JOIN media AS m "
                        "ON m.folder_mode=label.folder_mode AND m.tweet_id=label.tweet_id "
                        "AND m.num=label.num AND m.media_type=label.media_type "
                        "WHERE label.source IN ('ai','confirmed') AND label.tag=? UNION "
                        + _on_file_rowids("media_tags", "mark", " AND mark.source='user' AND mark.tag=?") + ")"
                    )
                    params.extend((tag, tag, tag))
                else:
                    # One list per AI tag: what the AI gave the photo, what the person confirmed,
                    # and the photos the person tagged that way themselves.
                    clauses.append(_ai_tag_predicate("media"))
                    params.extend((tag, tag))
        if duplicate_only:
            if not has_image_hashes:
                clauses.append("0")
            elif "duplicate_only" in selective_filters:
                if has_cluster_id:
                    clauses.append(
                        _listed("media") + " AND media.rowid IN ("
                        "SELECT m.rowid FROM image_hashes h1 CROSS JOIN media m "
                        "ON m.folder_mode=h1.folder_mode AND m.tweet_id=h1.tweet_id "
                        "AND m.num=h1.num AND m.media_type=h1.media_type "
                        "WHERE h1.cluster_id>0 AND EXISTS (SELECT 1 FROM image_hashes h2 CROSS JOIN media m2 "
                        "ON m2.folder_mode=h2.folder_mode AND m2.tweet_id=h2.tweet_id "
                        "AND m2.num=h2.num AND m2.media_type=h2.media_type "
                        "WHERE h2.cluster_id=h1.cluster_id AND " + _other_file("h1", "m") + ") "
                        "UNION "
                        "SELECT m.rowid FROM image_hashes h1 CROSS JOIN media m "
                        "ON m.folder_mode=h1.folder_mode AND m.tweet_id=h1.tweet_id "
                        "AND m.num=h1.num AND m.media_type=h1.media_type "
                        "WHERE h1.cluster_id=0 AND " + _exact_duplicate_exists("h1", "m") + ")"
                    )
                else:
                    clauses.append(
                        _listed("media") + " AND media.rowid IN ("
                        "SELECT m.rowid FROM image_hashes h1 CROSS JOIN media m "
                        "ON m.folder_mode=h1.folder_mode AND m.tweet_id=h1.tweet_id "
                        "AND m.num=h1.num AND m.media_type=h1.media_type "
                        "WHERE h1.file_hash!='' AND " + _exact_duplicate_exists("h1", "m") + ")"
                    )
            else:
                clauses.append(_listed("media") + " AND EXISTS (SELECT 1 FROM image_hashes h1 "
                               "WHERE h1.folder_mode=media.folder_mode AND h1.tweet_id=media.tweet_id "
                               "AND h1.num=media.num AND h1.media_type=media.media_type AND "
                               + _duplicate_predicate("h1", "media", has_cluster=has_cluster_id) + ")")
        if author:
            if not isinstance(author, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,15}", author):
                raise HistoryError(_HISTORY_HELP)
            clauses.append("media.author=? COLLATE NOCASE")
            params.append(author)
        if period is not None:
            field, first, last = period
            if field not in _PERIOD_FIELDS:
                raise HistoryError(_HISTORY_HELP)
            column = _PERIOD_FIELDS[field]
            if first:
                clauses.append(column + ">=?")
                params.append(datetime.strptime(first, "%Y-%m-%d").date().isoformat())
            if last:
                following = datetime.strptime(last, "%Y-%m-%d").date() + timedelta(days=1)
                clauses.append(column + "<?")
                params.append(following.isoformat())
        return " WHERE " + " AND ".join(clauses) if clauses else "", params

    def _filter_clause(self, media_type, query, period=None, author="", include_deleted=True, hashtag="",
                       favorite_only=False, user_tag="", duplicate_only=False, ai_category="", ai_origin=""):
        has_favorites = self._has_table("favorites")
        has_media_tags = self._has_table("media_tags")
        has_image_hashes = self._has_table("image_hashes")
        has_cluster_id = self._has_column("image_hashes", "cluster_id")
        selective = set()
        if favorite_only and has_favorites:
            if self._db.execute("SELECT COUNT(*) FROM (SELECT 1 FROM favorites LIMIT 1001)").fetchone()[0] <= 1000:
                selective.add("favorite_only")
        if user_tag and has_media_tags:
            tag = _normalize_tag(user_tag)
            if tag and self._db.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM media_tags WHERE source='user' AND tag=? LIMIT 1001)",
                (tag,),
            ).fetchone()[0] <= 1000:
                selective.add("user_tag")
        if ai_category and has_media_tags and isinstance(ai_category, str):
            tag = _normalize_tag(ai_category)
            if tag and len(tag) <= _TAG_LIMIT:
                origin = ai_origin if ai_origin in {"ai", "confirmed"} else ""
                if origin:
                    if self._db.execute(
                        "SELECT COUNT(*) FROM (SELECT 1 FROM media_tags WHERE source=? AND tag=? LIMIT 1001)",
                        (origin, tag),
                    ).fetchone()[0] <= 1000:
                        selective.add("ai_category")
                else:
                    if self._db.execute(
                        "SELECT COUNT(*) FROM (SELECT 1 FROM media_tags WHERE source IN ('ai','confirmed','user') AND tag=? LIMIT 1001)",
                        (tag,),
                    ).fetchone()[0] <= 1000:
                        selective.add("ai_category")
        if duplicate_only and has_image_hashes:
            if has_cluster_id:
                clustered = self._db.execute(
                    "SELECT COUNT(*) FROM (SELECT 1 FROM image_hashes WHERE cluster_id>0 LIMIT 1001)"
                ).fetchone()[0]
                unclustered = self._db.execute(
                    "SELECT COUNT(*) FROM (SELECT 1 FROM image_hashes WHERE cluster_id=0 AND file_hash!='' LIMIT 1001)"
                ).fetchone()[0]
                if clustered + unclustered <= 1000:
                    selective.add("duplicate_only")
            else:
                if self._db.execute(
                    "SELECT COUNT(*) FROM (SELECT 1 FROM image_hashes WHERE file_hash!='' LIMIT 1001)"
                ).fetchone()[0] <= 1000:
                    selective.add("duplicate_only")
        return self._record_filter(
            media_type, query, period, author, include_deleted,
            hashtag=hashtag, favorite_only=favorite_only, user_tag=user_tag, duplicate_only=duplicate_only,
            ai_category=ai_category, ai_origin=ai_origin,
            has_hashtags=self._has_column("tweets", "hashtags"),
            has_favorites=has_favorites,
            has_media_tags=has_media_tags,
            has_image_hashes=has_image_hashes,
            has_cluster_id=has_cluster_id,
            selective_filters=frozenset(selective),
        )

    @staticmethod
    def _needs_joined_where(where: str, order: str) -> bool:
        return order == "liked" or "tweets." in where or "likes." in where

    def _records_filtered(self, limit, offset, where, params, *, order="saved", after=None) -> list[dict]:
        extra, extra_params = _after_clause(order, after)
        if extra:
            # A cursor replaces OFFSET. Inserts at the front of a newest-first
            # list would otherwise repeat keys the gallery already showed.
            where = (where + " AND " if where else " WHERE ") + extra
            params = (*params, *extra_params)
            offset = 0
        # The keys include the whole primary key, so both sorts agree exactly.
        order_by = " ORDER BY " + _ORDERS[order] + ",media.num,media.folder_mode,media.media_type"
        # Choose the page by row id first and attach Like order and tweet text
        # to those rows only. Sorting every joined row with its text took most
        # of each page's time in a large library. Only Like order and a text
        # search need the other tables while choosing.
        source = _JOINED if self._needs_joined_where(where, order) else "media"
        hashtags_col = "tweets.hashtags" if self._has_column("tweets", "hashtags") else "'' AS hashtags"
        return self._read_rows("SELECT media.*,likes.like_key,likes.liked_after,likes.liked_before,"
                                "tweets.content," + hashtags_col + " FROM (SELECT media.rowid AS chosen FROM " +
                                source + where + order_by + " LIMIT ? OFFSET ?) AS page "
                                "JOIN media ON media.rowid=page.chosen "
                                "LEFT JOIN likes ON likes.tweet_id=media.tweet_id "
                                "LEFT JOIN tweets ON tweets.tweet_id=media.tweet_id" + order_by,
                                (*params, limit, offset))

    @_safe
    def records(self, limit=100, offset=0, media_type="all", query="", *, order="saved", period=None,
                author="", include_deleted=True, after=None, hashtag="", favorite_only=False, user_tag="",
                duplicate_only=False, ai_category="", ai_origin="") -> list[dict]:
        if (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000 or
                isinstance(offset, bool) or not isinstance(offset, int) or offset < 0 or
                media_type not in _TYPES | {"all"} or not isinstance(query, str) or order not in _ORDERS or
                not isinstance(hashtag, str) or type(favorite_only) is not bool or not isinstance(user_tag, str) or
                type(duplicate_only) is not bool or not isinstance(ai_category, str) or not isinstance(ai_origin, str)):
            raise HistoryError(_HISTORY_HELP)
        where, params = self._filter_clause(media_type, query, period, author, include_deleted, hashtag=hashtag,
                                            favorite_only=favorite_only, user_tag=user_tag, duplicate_only=duplicate_only,
                                            ai_category=ai_category, ai_origin=ai_origin)
        return self._records_filtered(limit, offset, where, params, order=order, after=after)

    @_safe
    def runs(self, limit=20, offset=0) -> list[dict]:
        if (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000 or
                isinstance(offset, bool) or not isinstance(offset, int) or offset < 0):
            raise HistoryError(_HISTORY_HELP)
        return self._read_rows("SELECT * FROM runs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))

    @_safe
    def recent_saved(self, limit=60) -> list[dict]:
        """Files this app saved itself, newest first; one row per file."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise HistoryError(_HISTORY_HELP)
        return self._read_rows(
            "SELECT path,media_type,author,MAX(saved_at) AS saved_at FROM media "
            "WHERE saved_at IS NOT NULL AND path!='' GROUP BY path ORDER BY saved_at DESC,path LIMIT ?", (limit,))

    @_safe
    def record_page(self, page=0, page_size=100, media_type="all", query="", *, order="saved", period=None,
                    author="", include_deleted=True, after=None, hashtag="", favorite_only=False, user_tag="",
                    duplicate_only=False, ai_category="", ai_origin="", count_total: bool = True) -> dict:
        if after is not None and page != 0:
            raise HistoryError(_HISTORY_HELP)
        if type(count_total) is not bool:
            raise HistoryError(_HISTORY_HELP)
        if (media_type not in _TYPES | {"all"} or not isinstance(query, str) or order not in _ORDERS or
                not isinstance(hashtag, str) or type(favorite_only) is not bool or not isinstance(user_tag, str) or
                type(duplicate_only) is not bool or not isinstance(ai_category, str) or not isinstance(ai_origin, str)):
            raise HistoryError(_HISTORY_HELP)
        if not count_total:
            return self._page("media", (), page, page_size,
                              lambda limit, offset: self.records(limit, offset, media_type, query,
                                                                 order=order, period=period, author=author,
                                                                 include_deleted=include_deleted, after=after,
                                                                 hashtag=hashtag, favorite_only=favorite_only,
                                                                 user_tag=user_tag, duplicate_only=duplicate_only,
                                                                 ai_category=ai_category, ai_origin=ai_origin),
                              count_total=False)
        where, params = self._filter_clause(media_type, query, period, author, include_deleted, hashtag=hashtag,
                                            favorite_only=favorite_only, user_tag=user_tag, duplicate_only=duplicate_only,
                                            ai_category=ai_category, ai_origin=ai_origin)
        records_patched = "records" in self.__dict__ or type(self).records is not HistoryStore.records
        reader = (
            (lambda limit, offset: self.records(limit, offset, media_type, query,
                                                order=order, period=period, author=author,
                                                include_deleted=include_deleted, after=after,
                                                hashtag=hashtag, favorite_only=favorite_only,
                                                user_tag=user_tag, duplicate_only=duplicate_only,
                                                ai_category=ai_category, ai_origin=ai_origin))
            if records_patched else
            (lambda limit, offset: self._records_filtered(limit, offset, where, params, order=order, after=after))
        )
        # Only a text search reads tweets; the joins never change the count.
        return self._page((_JOINED if query or hashtag else "media") + where, params, page, page_size,
                          reader, count_total=True)

    @_safe
    def authors(self, *, include_deleted=False) -> list[dict]:
        where, params = self._filter_clause("all", "", include_deleted=include_deleted)
        clause = (where + " AND " if where else " WHERE ") + "media.author!=''"
        rows = self._read_rows(
            "SELECT MAX(media.author) AS author, COUNT(*) AS count "
            "FROM media" + clause +
            " GROUP BY media.author COLLATE NOCASE "
            "ORDER BY count DESC, media.author COLLATE NOCASE ASC",
            params,
        )
        return [{"author": row["author"], "count": row["count"]}
                for row in rows if re.fullmatch(r"[A-Za-z0-9_]{1,15}", row["author"] or "")]

    @_safe
    def hashtags(self, *, include_deleted=False, limit=200) -> list[dict]:
        if not self._has_column("tweets", "hashtags"):
            return []
        where, params = self._filter_clause("all", "", include_deleted=include_deleted)
        clause = (where + " AND " if where else " WHERE ") + "tweets.hashtags!=''"
        counts = Counter()
        display = {}
        with closing(self._db.cursor()) as cursor:
            cursor.row_factory = None
            cursor.execute(
                "SELECT tweets.hashtags "
                "FROM tweets JOIN media ON media.tweet_id=tweets.tweet_id" + clause,
                params,
            )
            for (raw_hashtags,) in cursor:
                if not raw_hashtags:
                    continue
                seen = set()
                for tag in raw_hashtags.split():
                    clean = tag.strip()
                    if clean.startswith("#") and len(clean) > 1:
                        lower = clean.lower()
                        if lower not in seen:
                            seen.add(lower)
                            counts[lower] += 1
                            display.setdefault(lower, clean)
        return [{"tag": display[key], "count": count} for key, count in counts.most_common(limit)]

    @_safe
    def toggle_favorite(self, folder_mode: str, tweet_id: str, num: int, media_type: str) -> bool:
        if not (isinstance(folder_mode, str) and isinstance(tweet_id, str) and isinstance(num, int)
                and isinstance(media_type, str)):
            raise HistoryError(_HISTORY_HELP)
        with self._db:
            # The star belongs to the file: any of its records may carry it.
            records = self._file_records(folder_mode, tweet_id, num, media_type)
            starred = [record for record in records if self._db.execute(
                "SELECT 1 FROM favorites WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                record).fetchone()]
            if starred:
                self._db.executemany(
                    "DELETE FROM favorites WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?", starred)
                return False
            self._db.execute(
                "INSERT INTO favorites(folder_mode, tweet_id, num, media_type, created_at) VALUES (?,?,?,?,?)",
                (folder_mode, tweet_id, num, media_type, _now())
            )
            return True

    def _file_records(self, folder_mode: str, tweet_id: str, num: int, media_type: str) -> list[tuple]:
        """Every record of the file this record points at, itself first.

        One file can be recorded once per folder layout. What a person sets
        on a photo (a star, a tag, a taught category) belongs to the file.
        """
        own = (folder_mode, tweet_id, num, media_type)
        stored = self._db.execute(
            "SELECT path FROM media WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?", own).fetchone()
        if stored is None or not stored["path"]:
            return [own]
        key = self._file_key(stored["path"])
        modes = sorted(_MODES)
        records = [own]
        for row in self._db.execute(
                "SELECT folder_mode,tweet_id,num,media_type,path FROM media WHERE folder_mode IN ("
                + ",".join("?" for _ in modes) + ") AND tweet_id=? AND path!=''", (*modes, tweet_id)).fetchall():
            record = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
            if record != own and self._file_key(row["path"]) == key:
                records.append(record)
        return records

    @_safe
    def is_favorite(self, folder_mode: str, tweet_id: str, num: int, media_type: str) -> bool:
        if not self._has_table("favorites"):
            return False
        return any(self._db.execute(
            "SELECT 1 FROM favorites WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
            record).fetchone() for record in self._file_records(folder_mode, tweet_id, num, media_type))

    @_safe
    def favorite_identities(self) -> set[tuple]:
        """Every record whose file carries a star, whichever of its records was starred."""
        if not self._has_table("favorites"):
            return set()
        rows = self._read_rows(
            "SELECT m.folder_mode, m.tweet_id, m.num, m.media_type FROM favorites AS mark "
            "CROSS JOIN media AS m ON m.folder_mode=mark.folder_mode AND m.tweet_id=mark.tweet_id "
            "AND m.num=mark.num AND m.media_type=mark.media_type "
            "UNION "
            "SELECT m.folder_mode, m.tweet_id, m.num, m.media_type FROM favorites AS mark "
            "CROSS JOIN media AS marked ON marked.folder_mode=mark.folder_mode AND marked.tweet_id=mark.tweet_id "
            "AND marked.num=mark.num AND marked.media_type=mark.media_type "
            f"CROSS JOIN media AS m ON m.folder_mode IN {_MODE_LIST} AND m.tweet_id=mark.tweet_id "
            f"AND m.path=marked.path{_SAME_TEXT} WHERE marked.path!='' "
            "UNION "
            "SELECT folder_mode, tweet_id, num, media_type FROM favorites"
        )
        return {(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]) for row in rows}

    @_safe
    def favorite_identities_among(self, identities) -> set[tuple]:
        """Favorites among one page, instead of every starred item in the catalog."""
        if not identities or not self._has_table("favorites"):
            return set()
        found = set()
        for clause, params in _identity_chunks(identities):
            # A star set on the record itself, or on another record of the same file.
            rows = self._read_rows(
                "SELECT folder_mode, tweet_id, num, media_type FROM favorites "
                f"WHERE (folder_mode, tweet_id, num, media_type) IN (VALUES {clause}) "
                "UNION SELECT media.folder_mode, media.tweet_id, media.num, media.media_type FROM media "
                f"WHERE (media.folder_mode, media.tweet_id, media.num, media.media_type) IN (VALUES {clause}) "
                "AND EXISTS (SELECT 1 FROM favorites AS mark WHERE " + _on_file("mark") + ")",
                (*params, *params),
            )
            found.update((row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]) for row in rows)
        return found

    def _clear_legacy_feedback(self, records, tag: str, *, refusals_only: bool) -> None:
        if not records or not self._has_table("ai_feedback"):
            return
        from .clip_model import DEFAULT_CATEGORIES

        in_defaults = tag in DEFAULT_CATEGORIES
        if refusals_only:
            if in_defaults:
                self._db.executemany(
                    "DELETE FROM ai_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND category=''", records)
            return
        if in_defaults:
            self._db.executemany(
                "DELETE FROM ai_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                "AND category IN (?,'')", [(*record, tag) for record in records])
        else:
            self._db.executemany(
                "DELETE FROM ai_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                "AND category=?", [(*record, tag) for record in records])

    def _forget_refusals(self, identities, tag: str) -> None:
        """A tag the person puts on a photo outweighs an earlier "not this" for the same tag."""
        has_feedback = self._has_table("ai_tag_feedback")
        has_legacy = self._has_table("ai_feedback")
        if not has_feedback and not has_legacy:
            return
        records = []
        for ident in identities:
            records.extend(self._file_records(*tuple(ident)[:4]))
        if not records:
            return
        if has_feedback:
            self._db.executemany(
                "DELETE FROM ai_tag_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                "AND tag=? AND label<0", [(*record, tag) for record in records])
        if has_legacy:
            self._clear_legacy_feedback(records, tag, refusals_only=True)

    @_safe
    def add_tag(self, folder_mode: str, tweet_id: str, num: int, media_type: str, tag: str, source: str = "user") -> bool:
        tag = _normalize_tag(tag)
        if not tag or len(tag) > _TAG_LIMIT:
            return False
        with self._db:
            if source == "user":
                self._keep_looked_at([(folder_mode, tweet_id, num, media_type)], tag)
            self._db.execute(
                "INSERT INTO media_tags(folder_mode, tweet_id, num, media_type, tag, source, created_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO UPDATE SET "
                "source=CASE WHEN excluded.source='user' THEN 'user' ELSE media_tags.source END",
                (folder_mode, tweet_id, num, media_type, tag, source, _now())
            )
            if source == "user":
                self._forget_refusals([(folder_mode, tweet_id, num, media_type)], tag)
            return True

    def _keep_looked_at(self, identities, tag: str) -> None:
        """Typing the tag the AI gave keeps the photo counted as looked at (inside a transaction).

        The typed tag takes the AI row's place; without the empty AI row the photo
        would count as never classified, and once the person took the tag away
        again the next run would put the AI's guess straight back.
        """
        stamp = _now()
        for ident in identities:
            record = tuple(ident[:4])
            if self._db.execute(
                    "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND tag=? AND source='ai'", (*record, tag)).fetchone() is None:
                continue
            if self._db.execute(
                    "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND source='ai' AND tag NOT IN ('', ?) LIMIT 1", (*record, tag)).fetchone() is None:
                self._db.execute(_LOOKED_AT, (*record, stamp))

    @_safe
    def add_tags_batch(self, identities: list[tuple], tag: str, source: str = "user") -> int:
        tag = _normalize_tag(tag)
        if not identities or not tag or len(tag) > _TAG_LIMIT or not self._has_table("media_tags"):
            return 0
        now = _now()
        rows = [(ident[0], ident[1], ident[2], ident[3], tag, source, now) for ident in identities]
        with self._db:
            if source == "user":
                self._keep_looked_at(identities, tag)
            self._db.executemany(
                "INSERT INTO media_tags(folder_mode, tweet_id, num, media_type, tag, source, created_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO UPDATE SET "
                "source=CASE WHEN excluded.source='user' THEN 'user' ELSE media_tags.source END",
                rows
            )
            if source == "user":
                self._forget_refusals(identities, tag)
        return len(rows)

    @_safe
    def remove_tag_detailed(self, folder_mode: str, tweet_id: str, num: int, media_type: str, tag: str) -> tuple[bool, bool]:
        """Remove a tag and return ``(removed, confirmed_restored)`` without re-reading the photo."""
        tag = _normalize_tag(tag)
        if not tag:
            return False, False
        with self._db:
            own = (folder_mode, tweet_id, num, media_type)
            records = self._file_records(*own)
            row = self._db.execute(
                "SELECT source FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND tag=?",
                (*own, tag),
            ).fetchone()
            # The chip shows the tag as typed when any record of the file has it typed (item_tags);
            # the × means what the chip showed.
            typed = any(self._db.execute(
                "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND tag=? "
                "AND source='user'", (*record, tag)).fetchone() is not None for record in records)
            if not typed and row is not None and row["source"] in ("ai", "confirmed"):
                # Taking an AI tag away says "not this" about the photo: remembered per tag, so
                # neither the next classification nor a merged snapshot puts it back, and the
                # AI learns from it.
                self._apply_tag_feedback(records, tag, -1, _now())
                return True, False
            if row is not None and row["source"] == "ai":
                # The AI's own row of this tag goes with the typed one; the photo stays looked at.
                self._keep_looked_at([own], tag)
            removed = False
            confirmed_restored = False
            for record in records:
                # A tag the person typed belongs to the file and goes from every record;
                # another record's own AI label is that record's.
                cur = self._db.execute(
                    "DELETE FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND tag=? "
                    "AND (source='user' OR (folder_mode=? AND tweet_id=? AND num=? AND media_type=?))",
                    (*record, tag, *own))
                if cur.rowcount <= 0:
                    continue
                removed = True
                # A "yes" taught for this tag still holds; the label stays as confirmed.
                taught = self._db.execute(
                    "SELECT label FROM ai_tag_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND tag=?", (*record, tag)).fetchone() if self._has_table("ai_tag_feedback") else None
                if taught is not None and taught["label"] > 0:
                    self._db.execute(
                        "INSERT INTO media_tags(folder_mode, tweet_id, num, media_type, tag, source, created_at) "
                        "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO NOTHING",
                        (*record, tag, "confirmed", _now()))
                    if record == own:
                        confirmed_restored = True
        return removed, confirmed_restored

    @_safe
    def remove_tag(self, folder_mode: str, tweet_id: str, num: int, media_type: str, tag: str) -> bool:
        return self.remove_tag_detailed(folder_mode, tweet_id, num, media_type, tag)[0]

    def _apply_tag_feedback(self, records, tag: str, label: int, stamp: str) -> None:
        """Record one answer about ``tag`` on these records and show it (inside a transaction).

        "Yes" shows the tag as confirmed, unless the person typed it themselves.
        "Not this" removes the AI and confirmed label of that tag; a record left
        with no AI tag keeps the empty AI row, so it counts as looked at.
        """
        self._clear_legacy_feedback(records, tag, refusals_only=False)
        for record in records:
            self._db.execute(
                "INSERT INTO ai_tag_feedback(folder_mode, tweet_id, num, media_type, tag, label, updated_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO UPDATE SET "
                "label=excluded.label, updated_at=excluded.updated_at", (*record, tag, label, stamp))
            if label > 0:
                self._db.execute(
                    "INSERT INTO media_tags(folder_mode, tweet_id, num, media_type, tag, source, created_at) "
                    "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO UPDATE SET "
                    "source=CASE WHEN media_tags.source='user' THEN 'user' ELSE 'confirmed' END",
                    (*record, tag, "confirmed", stamp))
                continue
            self._db.execute(
                "DELETE FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND tag=? "
                "AND source IN ('ai','confirmed')", (*record, tag))
            if self._db.execute(
                    "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND source='ai' AND tag!='' LIMIT 1", record).fetchone() is None:
                self._db.execute(_LOOKED_AT, (*record, stamp))

    @_safe
    def item_tags(self, folder_mode: str, tweet_id: str, num: int, media_type: str) -> list[dict]:
        if not self._has_table("media_tags"):
            return []
        own = (folder_mode, tweet_id, num, media_type)
        rows = self._read_rows(
            "SELECT tag, source, created_at FROM media_tags "
            "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND tag != '' ORDER BY created_at ASC",
            own
        )
        tags = [{"tag": row["tag"], "source": row["source"]} for row in rows]
        known = {item["tag"] for item in tags}
        # Tags the person typed while another record of this file was shown.
        for record in self._file_records(*own)[1:]:
            for row in self._read_rows(
                    "SELECT tag, source FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND tag != '' AND source='user' ORDER BY created_at ASC", record):
                if row["tag"] in known:
                    for item in tags:
                        if item["tag"] == row["tag"]:
                            item["source"] = "user"
                else:
                    known.add(row["tag"])
                    tags.append({"tag": row["tag"], "source": "user"})
        return tags

    @_safe
    def user_tags(self, limit: int = 200) -> list[dict]:
        if not self._has_table("media_tags"):
            return []
        # Count files: drive from user-tag index into media primary keys.
        rows = self._read_rows(
            "SELECT tag, COUNT(*) AS count FROM (SELECT DISTINCT mark.tag AS tag, media.rowid AS file "
            "FROM media_tags AS mark "
            f"CROSS JOIN media ON media.folder_mode IN {_MODE_LIST} AND media.tweet_id=mark.tweet_id "
            "AND " + _on_file("mark") + " "
            "WHERE mark.tag != '' AND mark.source='user' AND " + _listed("media") + ") "
            "GROUP BY tag ORDER BY count DESC, tag ASC LIMIT ?",
            (limit,)
        )
        return [{"tag": row["tag"], "count": row["count"]} for row in rows]

    @_safe
    def unclassified_photo_records(self, limit: int | None = None) -> list[dict]:
        """Return active photo records that have not yet been evaluated by AI (source='ai')."""
        if not self._has_table("media_tags"):
            return []
        query = (
            "SELECT folder_mode, tweet_id, num, media_type, path, filename "
            "FROM media WHERE media_type='photo' AND " + _listed("media") + " "
            "AND NOT EXISTS (SELECT 1 FROM media_tags WHERE media_tags.folder_mode=media.folder_mode "
            "AND media_tags.tweet_id=media.tweet_id AND media_tags.num=media.num "
            "AND media_tags.media_type=media.media_type AND media_tags.source IN ('ai','confirmed')) "
            "AND NOT EXISTS (SELECT 1 FROM ai_feedback WHERE ai_feedback.folder_mode=media.folder_mode "
            "AND ai_feedback.tweet_id=media.tweet_id AND ai_feedback.num=media.num "
            "AND ai_feedback.media_type=media.media_type) "
            "ORDER BY rowid ASC"
        )
        if limit is not None and limit > 0:
            query += f" LIMIT {int(limit)}"
        return self._read_rows(query)

    @_safe
    def save_ai_tags(self, tags: list[tuple]) -> int:
        """Save AI classification tags and mark evaluated items.

        tags is a list of (folder_mode, tweet_id, num, media_type, tag).
        When tag is empty or None, a sentinel row (tag='', source='ai') is saved
        so incremental scans do not repeatedly re-evaluate low-confidence images.
        Returns the count of non-empty tags applied.
        """
        if not tags or not self._has_table("media_tags"):
            return 0
        now = _now()
        rows = []
        applied = 0
        for t in tags:
            clean_tag = _normalize_tag(t[4] or "")
            if len(clean_tag) > 50:
                continue
            if clean_tag:
                applied += 1
            rows.append((t[0], t[1], t[2], t[3], clean_tag, "ai", now))
        if not rows:
            return 0
        with self._db:
            self._db.executemany(
                "INSERT INTO media_tags(folder_mode, tweet_id, num, media_type, tag, source, created_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO NOTHING",
                rows
            )
        return applied

    def _model_match(self, alias: str) -> str:
        """SQL: the feature of ``alias`` is one of the model given by ``_model_params``.

        A catalog not yet opened for writing since the SigLIP 2 switch has no
        model column; all its features are then the old model's.
        """
        if self._has_column("ai_embeddings", "model_id"):
            return f"{alias}.model_id=? AND LENGTH({alias}.embedding)=?"
        return f"?=? AND LENGTH({alias}.embedding)=?"

    def _model_params(self, model_id: str) -> tuple:
        prefix = () if self._has_column("ai_embeddings", "model_id") else (LEGACY_MODEL_ID,)
        return (*prefix, model_id, embedding_bytes(model_id))

    @_safe
    def photos_without_embeddings(self, model_id: str = ACTIVE_MODEL_ID) -> list[dict]:
        """Active photos without a stored feature of ``model_id``.

        A photo that has only an older model's feature is among them: it is encoded once more.
        """
        if not self._has_table("ai_embeddings"):
            return self.photo_records_for_scan()
        match = self._model_match("e")
        return self._read_rows(
            "SELECT folder_mode, tweet_id, num, media_type, path, filename "
            "FROM media WHERE media_type='photo' AND " + _listed("media") + " "
            "AND NOT EXISTS (SELECT 1 FROM ai_embeddings e WHERE e.folder_mode=media.folder_mode "
            "AND e.tweet_id=media.tweet_id AND e.num=media.num AND e.media_type=media.media_type "
            "AND " + match + ") ORDER BY rowid ASC",
            self._model_params(model_id),
        )

    def _embedding_sql(self, unlabeled: bool, *, rowid_order: bool = False) -> str:
        """Listed photos with a feature of the model given as the first parameters.

        ``unlabeled`` keeps only photos no classification has looked at yet:
        clearing AI tags removes that evaluation, while every scored photo keeps
        at least one ``source='ai'`` row (the empty one when no AI tag applied).
        """
        match = self._model_match("e")
        tags = ""
        if unlabeled and self._has_table("media_tags"):
            tags = (
                "AND NOT EXISTS (SELECT 1 FROM media_tags t WHERE t.folder_mode=e.folder_mode "
                "AND t.tweet_id=e.tweet_id AND t.num=e.num AND t.media_type=e.media_type "
                "AND t.source='ai') "
            )
        if rowid_order:
            return (
                "FROM media m CROSS JOIN ai_embeddings e "
                "ON e.folder_mode=m.folder_mode AND e.tweet_id=m.tweet_id "
                "AND e.num=m.num AND e.media_type=m.media_type "
                "WHERE m.media_type='photo' AND " + _listed("m") + " AND " + match + " " + tags
            )
        return (
            "FROM ai_embeddings e "
            "JOIN media m ON m.folder_mode=e.folder_mode AND m.tweet_id=e.tweet_id "
            "AND m.num=e.num AND m.media_type=e.media_type "
            "WHERE " + match + " AND m.media_type='photo' AND " + _listed("m") + " " + tags
        )

    @_safe
    def has_embeddings(self, model_id: str = ACTIVE_MODEL_ID, *, unlabeled: bool = False) -> bool:
        if not self._has_table("ai_embeddings"):
            return False
        return self._db.execute(
            "SELECT 1 " + self._embedding_sql(unlabeled) + " LIMIT 1",
            self._model_params(model_id),
        ).fetchone() is not None

    @_safe
    def count_embeddings(self, model_id: str = ACTIVE_MODEL_ID, *, unlabeled: bool = False) -> int:
        if not self._has_table("ai_embeddings"):
            return 0
        row = self._db.execute("SELECT COUNT(*) " + self._embedding_sql(unlabeled),
                               self._model_params(model_id)).fetchone()
        return int(row[0] or 0) if row else 0

    @_safe
    def count_embeddings_without_labels(self, model_id: str = ACTIVE_MODEL_ID) -> int:
        return self.count_embeddings(model_id, unlabeled=True)

    def iter_embeddings(self, model_id: str = ACTIVE_MODEL_ID, batch: int = 512, *, unlabeled: bool = False):
        """Yield listed photos' features of one model in rowid order, a batch at a time.

        Callers that already hold the catalog lock iterate this directly. It is
        not wrapped, so a failed read surfaces to that caller.
        """
        if not self._has_table("ai_embeddings"):
            return
        batch = max(1, min(int(batch), 1000))
        last = 0
        columns = (
            "SELECT e.folder_mode AS folder_mode, e.tweet_id AS tweet_id, e.num AS num, "
            "e.media_type AS media_type, e.embedding AS embedding, e.confidence AS confidence, "
            "m.rowid AS rowid "
        )
        params = self._model_params(model_id)
        sql = columns + self._embedding_sql(unlabeled, rowid_order=True) + " AND m.rowid>? ORDER BY m.rowid ASC LIMIT ?"
        while True:
            rows = self._read_rows(sql, (*params, last, batch))
            if not rows:
                return
            last = int(rows[-1]["rowid"])
            yield rows

    def iter_embeddings_without_labels(self, batch: int = 256, model_id: str = ACTIVE_MODEL_ID):
        """Unscored photos only; see ``iter_embeddings``."""
        yield from self.iter_embeddings(model_id, batch, unlabeled=True)

    @_safe
    def embeddings_without_labels(self, model_id: str = ACTIVE_MODEL_ID) -> list[dict]:
        """Active photos that have a feature of ``model_id`` but no AI evaluation."""
        rows = []
        for batch in self.iter_embeddings_without_labels(model_id=model_id):
            for row in batch:
                row.pop("rowid", None)
                rows.append(row)
        return rows

    @_safe
    def photo_rows_for_identities(self, identities) -> dict[tuple, dict]:
        """Active photo rows for the requested identities, without reading the whole library."""
        found = {}
        if not identities:
            return found
        for clause, params in _identity_chunks(identities):
            rows = self._read_rows(
                "SELECT folder_mode, tweet_id, num, media_type, path, filename FROM media "
                "WHERE media_type='photo' AND path != '' "
                f"AND (folder_mode, tweet_id, num, media_type) IN (VALUES {clause})",
                params,
            )
            for row in rows:
                found[(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])] = row
        return found

    @_safe
    def embeddings_for(self, identities, model_id: str = ACTIVE_MODEL_ID) -> dict:
        """Stored features of ``model_id`` for the requested identities only."""
        found = {}
        if not identities or not self._has_table("ai_embeddings"):
            return found
        size = embedding_bytes(model_id)
        match = self._model_match("ai_embeddings")
        for clause, params in _identity_chunks(identities):
            rows = self._read_rows(
                "SELECT folder_mode, tweet_id, num, media_type, embedding, confidence FROM ai_embeddings "
                f"WHERE (folder_mode, tweet_id, num, media_type) IN (VALUES {clause}) AND " + match,
                (*params, *self._model_params(model_id)),
            )
            for row in rows:
                blob = row["embedding"]
                if isinstance(blob, memoryview):
                    blob = blob.tobytes()
                if isinstance(blob, (bytes, bytearray)) and len(blob) == size:
                    found[(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])] = (
                        bytes(blob), row["confidence"],
                    )
        return found

    @_safe
    def feedback_count(self) -> int:
        """Answers about AI tags (one per photo and tag)."""
        if not self._has_table("ai_tag_feedback"):
            return 0
        row = self._db.execute("SELECT COUNT(*) FROM ai_tag_feedback").fetchone()
        return int(row[0] or 0) if row else 0

    @_safe
    def unreadable_signatures(self) -> dict[tuple, tuple[int, int]]:
        """``(size, mtime_ns)`` of photos that could not be encoded until the file changes."""
        if not self._has_table("ai_unreadable"):
            return {}
        rows = self._read_rows(
            "SELECT folder_mode, tweet_id, num, media_type, filesize, mtime_ns FROM ai_unreadable"
        )
        return {
            (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]): (
                int(row["filesize"]), int(row["mtime_ns"]),
            )
            for row in rows
        }

    @_safe
    def remember_unreadable(self, rows: list[tuple]) -> int:
        """rows are (folder_mode, tweet_id, num, media_type, filesize, mtime_ns)."""
        if not rows or not self._has_table("ai_unreadable"):
            return 0
        now = _now()
        stored = []
        for row in rows:
            try:
                size = int(row[4])
                mtime_ns = int(row[5])
            except (TypeError, ValueError, OverflowError):
                continue
            if size < 0 or mtime_ns < 0:
                continue
            stored.append((row[0], row[1], row[2], row[3], size, mtime_ns, now))
        if not stored:
            return 0
        with self._db:
            self._db.executemany(
                "INSERT INTO ai_unreadable(folder_mode, tweet_id, num, media_type, filesize, mtime_ns, updated_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type) DO UPDATE SET "
                "filesize=excluded.filesize, mtime_ns=excluded.mtime_ns, updated_at=excluded.updated_at",
                stored,
            )
        return len(stored)

    @_safe
    def forget_unreadable(self, identities) -> int:
        if not identities or not self._has_table("ai_unreadable"):
            return 0
        removed = 0
        with self._db:
            for clause, params in _identity_chunks(identities):
                cursor = self._db.execute(
                    "DELETE FROM ai_unreadable WHERE (folder_mode, tweet_id, num, media_type) "
                    f"IN (VALUES {clause})",
                    params,
                )
                removed += int(cursor.rowcount or 0)
        return removed

    @_safe
    def save_embeddings(self, rows: list[tuple], model_id: str = ACTIVE_MODEL_ID) -> int:
        """rows are (folder_mode, tweet_id, num, media_type, embedding_bytes, confidence)."""
        if not rows or not self._has_table("ai_embeddings"):
            return 0
        size = embedding_bytes(model_id)
        if not size:
            return 0
        now = _now()
        stored = []
        for row in rows:
            blob = row[4]
            if not isinstance(blob, (bytes, bytearray)) or len(blob) != size:
                continue
            confidence = row[5]
            if confidence is not None and not isinstance(confidence, (int, float)):
                confidence = None
            stored.append((row[0], row[1], row[2], row[3], bytes(blob), confidence, now, model_id))
        if not stored:
            return 0
        with self._db:
            self._db.executemany(
                "INSERT INTO ai_embeddings(folder_mode, tweet_id, num, media_type, embedding, confidence, updated_at, "
                "model_id) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type) DO UPDATE SET "
                "embedding=excluded.embedding, confidence=excluded.confidence, updated_at=excluded.updated_at, "
                "model_id=excluded.model_id",
                stored,
            )
        return len(stored)

    def _feedback_rows(self, identities=None) -> list[dict]:
        if not self._has_table("ai_tag_feedback"):
            return []
        if identities is None:
            return self._read_rows("SELECT folder_mode, tweet_id, num, media_type, tag, label FROM ai_tag_feedback")
        rows = []
        for clause, params in _identity_chunks(identities):
            rows.extend(self._read_rows(
                "SELECT folder_mode, tweet_id, num, media_type, tag, label FROM ai_tag_feedback "
                f"WHERE (folder_mode, tweet_id, num, media_type) IN (VALUES {clause})", params))
        return rows

    @_safe
    def tag_feedback(self, identities=None) -> dict[tuple, dict[str, int]]:
        """``{identity: {tag: +1 or -1}}`` of what the person answered about AI tags."""
        found: dict[tuple, dict[str, int]] = {}
        for row in self._feedback_rows(identities):
            found.setdefault((row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]), {})[row["tag"]] = (
                1 if row["label"] > 0 else -1)
        return found

    @_safe
    def learning_state(self, *, include_embeddings: bool = True,
                       model_id: str = ACTIVE_MODEL_ID) -> tuple[dict, dict, dict]:
        """Return ``(embeddings, feedback, estimated)``.

        ``embeddings`` maps an identity to ``(bytes, confidence)`` of ``model_id``'s
        feature; ``feedback`` maps it to ``{tag: +1 or -1}``; ``estimated`` maps it
        to the set of its AI-estimated tags (empty for a photo looked at that got none).
        """
        embeddings, estimated = {}, {}
        if include_embeddings:
            for batch in self.iter_embeddings(model_id, 1000):
                for row in batch:
                    embeddings[(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])] = (
                        bytes(row["embedding"]), row["confidence"])
        feedback = self.tag_feedback()
        if self._has_table("media_tags"):
            for row in self._read_rows(
                "SELECT folder_mode, tweet_id, num, media_type, tag FROM media_tags WHERE source='ai'"
            ):
                ident = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                tags = estimated.setdefault(ident, set())
                if row["tag"]:
                    tags.add(row["tag"])
        return embeddings, feedback, estimated

    @_safe
    def ai_tags_of(self, folder_mode: str, tweet_id: str, num: int, media_type: str) -> list[dict]:
        """The AI tags shown on one photo: ``[{tag, source, confirmed}]``, confirmed ones first."""
        if not self._has_table("media_tags"):
            return []
        rows = self._read_rows(
            "SELECT tag, source FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
            "AND source IN ('ai','confirmed') AND tag!='' ORDER BY source='ai', created_at ASC, tag ASC",
            (folder_mode, tweet_id, num, media_type))
        return [{"tag": row["tag"], "source": row["source"], "confirmed": row["source"] == "confirmed"}
                for row in rows]

    @_safe
    def classification_of(self, folder_mode: str, tweet_id: str, num: int, media_type: str) -> dict:
        """The first AI tag shown for one photo, whether the person confirmed it, and the photo's score.

        A photo can carry several AI tags (``ai_tags_of``); this is the one older
        callers show. ``confirmed`` is also true for a photo whose AI tags the
        person all turned down.
        """
        category, confirmed, confidence = "", False, None
        tags = self.ai_tags_of(folder_mode, tweet_id, num, media_type)
        if tags:
            category, confirmed = tags[0]["tag"], tags[0]["confirmed"]
        elif self._has_table("ai_tag_feedback"):
            for record in self._file_records(folder_mode, tweet_id, num, media_type):
                if self._db.execute(
                        "SELECT 1 FROM ai_tag_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                        "LIMIT 1", record).fetchone() is not None:
                    confirmed = True
                    break
        elif self._has_table("ai_feedback"):
            for record in self._file_records(folder_mode, tweet_id, num, media_type):
                row = self._db.execute(
                    "SELECT category FROM ai_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "ORDER BY updated_at DESC LIMIT 1", record).fetchone()
                if row is not None:
                    category = row["category"] or ""
                    confirmed = True
                    break
        if self._has_table("ai_embeddings"):
            with closing(self._db.execute(
                f"SELECT confidence FROM ai_embeddings WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                f"AND {self._model_match('ai_embeddings')}",
                (folder_mode, tweet_id, num, media_type, *self._model_params(ACTIVE_MODEL_ID)),
            )) as cursor:
                row = cursor.fetchone()
            if row is not None:
                confidence = row["confidence"]
        return {"category": category, "confirmed": confirmed, "confidence": confidence}

    def _file_set(self, identities) -> list[tuple]:
        records, seen = [], set()
        for ident in identities:
            # Every record of the file learns the same answer, so it holds
            # whichever record later stands for the file.
            for record in self._file_records(*tuple(ident)[:4]):
                if record not in seen:
                    seen.add(record)
                    records.append(record)
        return records

    @_safe
    def set_tag_feedback(self, identities: list[tuple], tag: str, positive: bool) -> int:
        """Remember "yes, this" (or "not this") about one AI tag on each photo and show it.

        Other AI tags of the photos are left as they are. Returns how many photos
        were given the answer.
        """
        tag = _normalize_tag(tag)
        if not identities or not tag or len(tag) > _TAG_LIMIT or not self._has_table("ai_tag_feedback"):
            return 0
        stamp = _now()
        with self._db:
            self._apply_tag_feedback(self._file_set(identities), tag, 1 if positive else -1, stamp)
            self._db.execute("DELETE FROM catalog_meta WHERE key='ai_cleared'")
        return len(identities)

    @_safe
    def refuse_ai_tags(self, identities: list[tuple], active_tags=None) -> int:
        """"None of these": "not this" for every AI tag the photos show now. Returns the answers stored."""
        if not identities or not self._has_table("ai_tag_feedback"):
            return 0
        active = ({tag for tag in (_normalize_tag(item) for item in active_tags) if tag}
                  if active_tags is not None else None)
        stamp = _now()
        answers = 0
        applied: set[tuple[tuple, str]] = set()
        looked_at: list[tuple] = []
        looked_set: set[tuple] = set()
        with self._db:
            for ident in identities:
                file_records = self._file_records(*tuple(ident)[:4])
                if not file_records:
                    continue
                shown = set()
                for record in file_records:
                    for row in self._db.execute(
                            "SELECT tag FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                            "AND source IN ('ai','confirmed') AND tag!=''", record).fetchall():
                        if active is None or row["tag"] in active:
                            shown.add(row["tag"])
                if not shown:
                    for record in file_records:
                        if record not in looked_set:
                            looked_set.add(record)
                            looked_at.append(record)
                    continue
                for tag in sorted(shown):
                    pending = [record for record in file_records if (record, tag) not in applied]
                    if not pending:
                        continue
                    self._apply_tag_feedback(pending, tag, -1, stamp)
                    for record in pending:
                        applied.add((record, tag))
                    answers += len(pending)
            for record in looked_at:
                if self._db.execute(
                        "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                        "AND source='ai' AND tag!='' LIMIT 1", record).fetchone() is None:
                    self._db.execute(_LOOKED_AT, (*record, stamp))
            self._db.execute("DELETE FROM catalog_meta WHERE key='ai_cleared'")
        return answers

    @_safe
    def set_taught_categories(self, identities: list[tuple], category: str) -> int:
        """The single-label teaching of earlier versions: "yes" for one tag, or "" for none of the shown ones."""
        if not identities:
            return 0
        if category:
            return self.set_tag_feedback(identities, category, True)
        self.refuse_ai_tags(identities)
        return len(identities)

    # What ai_pipeline asks of a store: a photo is named by its record (a 4-tuple) here.
    @staticmethod
    def row_identity(row) -> tuple:
        return (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])

    @staticmethod
    def feature_row(ident, blob) -> dict:
        return {"folder_mode": ident[0], "tweet_id": ident[1], "num": ident[2], "media_type": ident[3],
                "embedding": blob}

    def save_features(self, triples) -> int:
        """``(ident, feature bytes, confidence)`` of the current model."""
        return self.save_embeddings([(*ident, blob, confidence) for ident, blob, confidence in triples],
                                    ACTIVE_MODEL_ID)

    def remember_unreadable_idents(self, triples) -> int:
        """``(ident, filesize, mtime_ns)`` of photos the model could not read."""
        return self.remember_unreadable([(*ident, size, mtime) for ident, size, mtime in triples])

    def store_ai_tags(self, pairs) -> tuple[int, int]:
        """``(ident, tags)``: see replace_ai_tags."""
        return self.replace_ai_tags([(*ident, tags) for ident, tags in pairs])

    @_safe
    def replace_ai_tags(self, rows) -> tuple[int, int]:
        """Store what a classification estimated: rows are (folder_mode, tweet_id, num, media_type, tags).

        Each photo's AI-estimated tags become exactly ``tags``, except a tag the
        person answered about or typed on that photo: the person's decision is
        never overridden. A photo left with none keeps the empty AI row, which
        marks it as looked at. Returns ``(photos changed, photos that now show
        an AI tag among them)``.
        """
        if not rows or not self._has_table("media_tags"):
            return 0, 0
        wanted: dict[tuple, list[str]] = {}
        for row in rows:
            ident = tuple(row[:4])
            tags = []
            for tag in row[4] or ():
                clean = _normalize_tag(tag)
                if clean and len(clean) <= _TAG_LIMIT and clean not in tags:
                    tags.append(clean)
            wanted[ident] = tags
        changed = tagged = 0
        idents = list(wanted)
        for start in range(0, len(idents), _LABEL_CHUNK):
            chunk = idents[start:start + _LABEL_CHUNK]
            stamp = _now()
            # Pre-check outside the write lock so unchanged chunks do not acquire BEGIN IMMEDIATE.
            with self._read_snapshot():
                _, _, pre_updates = self._ai_tag_chunk_updates(chunk, wanted)
            if not pre_updates:
                continue
            with self._db:
                if not self._db.in_transaction:
                    self._db.execute("BEGIN IMMEDIATE")
                _, _, updates = self._ai_tag_chunk_updates(chunk, wanted)
                for ident, final in updates:
                    self._db.execute("DELETE FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? "
                                     "AND media_type=? AND source='ai'", ident)
                    if final == {""}:
                        self._db.execute(_LOOKED_AT, (*ident, stamp))
                    else:
                        self._db.executemany(
                            "INSERT INTO media_tags(folder_mode, tweet_id, num, media_type, tag, source, created_at) "
                            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO NOTHING",
                            [(*ident, tag, "ai", stamp) for tag in sorted(final)])
                    changed += 1
                    if final != {""}:
                        tagged += 1
                if any(final != {""} for _ident, final in updates):
                    self._db.execute("DELETE FROM catalog_meta WHERE key='ai_cleared'")
        return changed, tagged

    def _ai_tag_chunk_updates(self, chunk: list[tuple], wanted: dict[tuple, list[str]]) -> tuple[dict, dict, list]:
        record_to_idents: dict[tuple, list[tuple]] = {}
        all_records: list[tuple] = []
        seen_records: set[tuple] = set()
        chunk_paths: dict[tuple, str] = {}
        for clause, params in _identity_chunks(chunk):
            for row in self._read_rows(
                    "SELECT folder_mode, tweet_id, num, media_type, path FROM media "
                    f"WHERE (folder_mode, tweet_id, num, media_type) IN (VALUES {clause})", params):
                rec = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                chunk_paths[rec] = row["path"] or ""
        by_file: dict[tuple, list[tuple]] = {}
        tweet_ids = sorted({ident[1] for ident in chunk if chunk_paths.get(ident)})
        if tweet_ids:
            modes = sorted(_MODES)
            mode_marks = ",".join("?" for _ in modes)
            for start_t in range(0, len(tweet_ids), 400):
                batch_tids = tweet_ids[start_t:start_t + 400]
                tid_marks = ",".join("?" for _ in batch_tids)
                for row in self._read_rows(
                        f"SELECT folder_mode, tweet_id, num, media_type, path FROM media "
                        f"WHERE folder_mode IN ({mode_marks}) AND tweet_id IN ({tid_marks}) AND path!=''",
                        (*modes, *batch_tids)):
                    rec = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                    by_file.setdefault((row["tweet_id"], self._file_key(row["path"])), []).append(rec)
        for ident in chunk:
            path = chunk_paths.get(ident, "")
            if not path:
                file_records = [ident]
            else:
                siblings = by_file.get((ident[1], self._file_key(path)), ())
                file_records = [ident] + [rec for rec in siblings if rec != ident]
            for rec in file_records:
                record_to_idents.setdefault(rec, []).append(ident)
                if rec not in seen_records:
                    seen_records.add(rec)
                    all_records.append(rec)
        decided: dict[tuple, set] = {}
        current: dict[tuple, set] = {}
        for rec, answers in self.tag_feedback(all_records).items():
            for target_ident in record_to_idents.get(rec, ()):
                decided.setdefault(target_ident, set()).update(answers)
        for clause, params in _identity_chunks(all_records):
            for row in self._read_rows(
                    "SELECT folder_mode, tweet_id, num, media_type, tag, source FROM media_tags "
                    f"WHERE (folder_mode, tweet_id, num, media_type) IN (VALUES {clause})", params):
                rec = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                if row["source"] == "ai":
                    if rec in wanted:
                        current.setdefault(rec, set()).add(row["tag"])
                elif row["tag"]:
                    for target_ident in record_to_idents.get(rec, ()):
                        decided.setdefault(target_ident, set()).add(row["tag"])
        updates = []
        for ident in chunk:
            final = {tag for tag in wanted[ident] if tag not in decided.get(ident, set())} or {""}
            if current.get(ident) != final:
                updates.append((ident, final))
        return decided, current, updates

    @_safe
    def replace_estimated_labels(self, labels: list[tuple]) -> int:
        """labels are (folder_mode, tweet_id, num, media_type, tag); one estimated tag ("" for none) per photo.

        The last label given for a photo counts. Returns how many labels were given.
        """
        if not labels:
            return 0
        final: dict[tuple, list[str]] = {}
        for folder_mode, tweet_id, num, media_type, tag in labels:
            final[(folder_mode, tweet_id, num, media_type)] = [tag] if tag else []
        self.replace_ai_tags([(*ident, tags) for ident, tags in final.items()])
        return len(labels)

    @_safe
    def clear_ai_tags(self) -> int:
        """Remove only AI-generated tags (source='ai'), preserving user tags."""
        if not self._has_table("media_tags"):
            return 0
        with self._db:
            visible_count = self._db.execute(
                "SELECT COUNT(*) FROM media_tags WHERE source = 'ai' AND tag != ''"
            ).fetchone()[0]
            self._db.execute("DELETE FROM media_tags WHERE source = 'ai'")
            self._db.execute("DELETE FROM catalog_meta WHERE key IN ('ai_scored_rules_version','ai_scored_model_id')")
            self._db.execute("INSERT OR REPLACE INTO catalog_meta(key, value) VALUES ('ai_cleared', '1')")
            return int(visible_count)

    @_safe
    def ai_cleared(self) -> bool:
        """Whether AI tags were explicitly cleared and no new AI classification has run yet."""
        if not self._has_table("catalog_meta"):
            return False
        row = self._db.execute("SELECT value FROM catalog_meta WHERE key='ai_cleared'").fetchone()
        return row is not None and row[0] == "1"

    @_safe
    def ai_tag_stats(self) -> dict[str, int]:
        """Return count of active items per AI/confirmed tag."""
        if not self._has_table("media_tags"):
            return {}
        rows = self._read_rows(
            "SELECT media_tags.tag AS tag, COUNT(*) AS count FROM media_tags "
            "JOIN media ON media.folder_mode=media_tags.folder_mode AND media.tweet_id=media_tags.tweet_id "
            "AND media.num=media_tags.num AND media.media_type=media_tags.media_type "
            "WHERE media_tags.source IN ('ai', 'confirmed') AND media_tags.tag != '' AND " + _listed("media") + " "
            "GROUP BY media_tags.tag ORDER BY count DESC, media_tags.tag ASC"
        )
        return {r["tag"]: r["count"] for r in rows}

    @_safe
    def ai_tag_counts(self, tags) -> dict[str, int]:
        """Files under each AI tag's list: AI-estimated or confirmed, or typed by the person (see the filter)."""
        names = [tag for tag in dict.fromkeys(_normalize_tag(tag) for tag in tags) if tag and len(tag) <= _TAG_LIMIT]
        if not names or not self._has_table("media_tags"):
            return {}
        marks = ",".join("?" for _ in names)
        rows = self._read_rows(
            "SELECT tag, COUNT(*) AS count FROM (SELECT DISTINCT mark.tag AS tag, media.rowid AS file "
            "FROM media_tags AS mark "
            f"CROSS JOIN media ON media.folder_mode IN {_MODE_LIST} AND media.tweet_id=mark.tweet_id "
            "AND ((mark.source IN ('ai','confirmed') AND mark.folder_mode=media.folder_mode AND mark.num=media.num "
            "AND mark.media_type=media.media_type) OR (mark.source='user' AND " + _on_file("mark") + ")) "
            f"WHERE mark.tag IN ({marks}) AND " + _listed("media") + ") GROUP BY tag", names)
        return {row["tag"]: int(row["count"]) for row in rows}

    @_safe
    def ai_scored_state(self) -> tuple[str, str]:
        """``(rules version, model id)`` this catalog's AI tags were last fully scored with."""
        found = {row["key"]: row["value"] for row in self._read_rows(
            "SELECT key, value FROM catalog_meta WHERE key IN ('ai_scored_rules_version','ai_scored_model_id')")}
        return found.get("ai_scored_rules_version", ""), found.get("ai_scored_model_id", "")

    @_safe
    def set_ai_scored_state(self, rules_version: int, model_id: str) -> None:
        with self._db:
            self._db.executemany("INSERT OR REPLACE INTO catalog_meta(key, value) VALUES (?,?)",
                                 (("ai_scored_rules_version", str(int(rules_version))),
                                  ("ai_scored_model_id", str(model_id))))
            self._db.execute("DELETE FROM catalog_meta WHERE key='ai_cleared'")

    @_safe
    def ai_examples(self, tags, model_id: str = ACTIVE_MODEL_ID) -> list[tuple]:
        """What this catalog teaches the shared AI profile, for these tags.

        Rows are (identity, tag, label, feature bytes) of listed photos that have
        a feature of ``model_id``: every answer about an AI tag, and every photo
        the person tagged with one of ``tags`` themselves (a "yes"). A typed tag
        outweighs an answer about the same tag.
        """
        names = [tag for tag in dict.fromkeys(_normalize_tag(tag) for tag in tags) if tag and len(tag) <= _TAG_LIMIT]
        if not names or not self._has_table("ai_embeddings"):
            return []
        marks = ",".join("?" for _ in names)
        match = self._model_match("e")
        params = self._model_params(model_id)
        found: dict[tuple, tuple] = {}
        join = ("CROSS JOIN media ON media.folder_mode IN " + _MODE_LIST + " AND media.tweet_id=mark.tweet_id "
                "AND " + _on_file("mark") + " "
                "JOIN ai_embeddings e ON e.folder_mode=media.folder_mode AND e.tweet_id=media.tweet_id "
                "AND e.num=media.num AND e.media_type=media.media_type AND " + match + " ")
        if self._has_table("ai_tag_feedback"):
            for row in self._read_rows(
                    "SELECT media.folder_mode AS folder_mode, media.tweet_id AS tweet_id, media.num AS num, "
                    "media.media_type AS media_type, mark.tag AS tag, mark.label AS label, e.embedding AS embedding "
                    "FROM ai_tag_feedback AS mark " + join +
                    f"WHERE mark.tag IN ({marks}) AND " + _listed("media") + " ORDER BY mark.updated_at ASC",
                    (*params, *names)):
                ident = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                found[(ident, row["tag"])] = (ident, row["tag"], 1 if row["label"] > 0 else -1, bytes(row["embedding"]))
        if self._has_table("media_tags"):
            for row in self._read_rows(
                    "SELECT media.folder_mode AS folder_mode, media.tweet_id AS tweet_id, media.num AS num, "
                    "media.media_type AS media_type, mark.tag AS tag, e.embedding AS embedding "
                    "FROM media_tags AS mark " + join +
                    f"WHERE mark.source='user' AND mark.tag IN ({marks}) AND " + _listed("media"),
                    (*params, *names)):
                ident = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                found[(ident, row["tag"])] = (ident, row["tag"], 1, bytes(row["embedding"]))
        return list(found.values())

    @_safe
    def taught_identities(self, tags) -> set[tuple]:
        """Listed photos the person answered about, or tagged with one of ``tags`` themselves."""
        names = [tag for tag in dict.fromkeys(_normalize_tag(tag) for tag in tags) if tag and len(tag) <= _TAG_LIMIT]
        found = set()
        join = (f"CROSS JOIN media ON media.folder_mode IN {_MODE_LIST} AND media.tweet_id=mark.tweet_id "
                "AND " + _on_file("mark") + " ")
        select = "SELECT DISTINCT media.folder_mode, media.tweet_id, media.num, media.media_type "
        if self._has_table("ai_tag_feedback"):
            with closing(self._db.execute(select + "FROM ai_tag_feedback AS mark " + join + "WHERE " + _listed("media"))) as cur:
                for row in cur:
                    found.add(tuple(row))
        if names and self._has_table("media_tags"):
            marks = ",".join("?" for _ in names)
            with closing(self._db.execute(
                    select + "FROM media_tags AS mark " + join +
                    f"WHERE mark.source='user' AND mark.tag IN ({marks}) AND " + _listed("media"),
                    names)) as cur:
                for row in cur:
                    found.add(tuple(row))
        return found

    @_safe
    def background_embeddings(self, tag: str, limit: int, model_id: str = ACTIVE_MODEL_ID) -> list[bytes]:
        """Features of up to ``limit`` listed photos that do not carry ``tag`` in any way, spread over the library."""
        clean = _normalize_tag(tag)
        wanted = int(limit)
        if not clean or wanted <= 0 or not self._has_table("ai_embeddings"):
            return []
        total = self.count_embeddings(model_id)
        if not total:
            return []
        fb_clause = ""
        fb_params: tuple = ()
        if self._has_table("ai_tag_feedback"):
            fb_clause = ("AND NOT EXISTS (SELECT 1 FROM ai_tag_feedback AS fb "
                         f"WHERE {_on_file('fb', 'm')} AND fb.tag=?) ")
            fb_params = (clean,)
        base = ("SELECT e.embedding AS embedding " + self._embedding_sql(False, rowid_order=True) +
                "AND NOT " + _ai_tag_predicate("m") + " " + fb_clause)
        base_params = (*self._model_params(model_id), clean, clean, *fb_params)
        step = max(1, total // max(1, wanted))
        rows = self._read_rows(base + "AND (m.rowid % ?)=0 ORDER BY m.rowid LIMIT ?", (*base_params, step, wanted))
        if step > 1 and len(rows) < wanted:
            rows.extend(self._read_rows(
                base + "AND (m.rowid % ?)!=0 ORDER BY m.rowid LIMIT ?",
                (*base_params, step, wanted - len(rows)),
            ))
        return [bytes(row["embedding"]) for row in rows]

    @_safe
    def save_image_hashes(self, hashes: list[tuple]) -> int:
        """Save identity, size, hashes and an optional local file signature.

        Legacy callers omit the signature; their rows are rechecked next scan.
        """
        from .duplicates import DEFERRED_DHASH_SUFFIX

        now = _now()
        rows = [(*h[:7], now, h[7] if len(h) > 7 else "", DEFERRED_DHASH_SUFFIX) for h in hashes]
        with self._db:
            self._db.executemany(
                "INSERT INTO image_hashes(folder_mode, tweet_id, num, media_type, filesize, file_hash, dhash, updated_at, file_signature) "
                "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(folder_mode, tweet_id, num, media_type) DO UPDATE SET "
                "filesize=excluded.filesize, file_hash=excluded.file_hash, dhash=excluded.dhash, "
                # Completing the perceptual hash of an unchanged file must not clear a published group.
                "cluster_id=CASE WHEN image_hashes.file_signature!='' "
                "AND image_hashes.file_signature IN (excluded.file_signature, excluded.file_signature || ?) "
                "AND image_hashes.file_hash=excluded.file_hash "
                "AND image_hashes.filesize=excluded.filesize THEN image_hashes.cluster_id ELSE 0 END, "
                "updated_at=excluded.updated_at, file_signature=excluded.file_signature",
                rows
            )
        return len(rows)

    @_safe
    def delete_image_hashes(self, identities: list[tuple]) -> int:
        """Remove stale hash rows for (folder_mode, tweet_id, num, media_type) identities."""
        if not identities or not self._has_table("image_hashes"):
            return 0
        with self._db:
            self._db.executemany(
                "DELETE FROM image_hashes WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                [(i[0], i[1], i[2], i[3]) for i in identities]
            )
        return len(identities)

    @_safe
    def get_image_hashes(self, *, include_signatures=False) -> dict:
        if not self._has_table("image_hashes"):
            return {}
        signature_sql = ("h.file_signature" if self._has_column("image_hashes", "file_signature") else "''")
        rows = self._read_rows(
            "SELECT h.folder_mode, h.tweet_id, h.num, h.media_type, h.filesize, h.file_hash, h.dhash, "
            + signature_sql + " AS file_signature "
            "FROM image_hashes h "
            "JOIN media m ON m.folder_mode=h.folder_mode AND m.tweet_id=h.tweet_id "
            "AND m.num=h.num AND m.media_type=h.media_type "
            "WHERE " + _listed("m")
        )
        return {(r["folder_mode"], r["tweet_id"], r["num"], r["media_type"]):
                (r["filesize"], r["file_hash"], r["dhash"]) + ((r["file_signature"],) if include_signatures else ())
                for r in rows}

    @_safe
    def photo_records_for_scan(self) -> list[dict]:
        """Lightweight scan list of every photo file, one record each, without joins or limit caps."""
        return self._read_rows(
            "SELECT folder_mode, tweet_id, num, media_type, path, filename, filesize "
            "FROM media WHERE media_type='photo' AND " + _listed("media") + " ORDER BY rowid ASC"
        )

    @_safe
    def forget_unlisted_hashes(self) -> int:
        """Drop stored hashes of records that no longer stand for a file.

        Earlier versions hashed every record, so a file with two records was
        stored twice and grouped with itself.
        """
        if not self._has_table("image_hashes"):
            return 0
        with self._db:
            cursor = self._db.execute(
                "DELETE FROM image_hashes WHERE NOT EXISTS (SELECT 1 FROM media WHERE "
                "media.folder_mode=image_hashes.folder_mode AND media.tweet_id=image_hashes.tweet_id "
                "AND media.num=image_hashes.num AND media.media_type=image_hashes.media_type AND "
                + _listed("media") + ")")
        return int(cursor.rowcount or 0)

    @_safe
    def save_clusters(self, clusters: list[list[tuple]]) -> int:
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return 0
        from .duplicates import split_distinct

        # Publish one coherent snapshot inside BEGIN IMMEDIATE so distinct marks
        # cannot change between reading them and writing cluster_id values.
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            distinct = self._distinct_with(self._distinct_sets(), self._photo_marks())
            marked = {member for group in distinct for member in group}
            updates = []
            grouped = 0
            cluster_id = 1
            for group in clusters:
                if len(group) < 2:
                    continue
                members = [(ident[0], ident[1], ident[2], ident[3]) for ident in group]
                parts = split_distinct(members, distinct) if marked.intersection(members) else [members]
                base = cluster_id
                placed = set()
                for part in parts:
                    for ident in part:
                        updates.append((cluster_id, *ident))
                        placed.add(ident)
                    grouped += len(part)
                    cluster_id += 1
                if not parts:
                    cluster_id += 1               # the number stays with the files set aside
                updates.extend((-base, *ident) for ident in members if ident not in placed)
            self._db.execute("UPDATE image_hashes SET cluster_id=0 WHERE cluster_id!=0")
            if updates:
                self._db.executemany(
                    "UPDATE image_hashes SET cluster_id=? "
                    "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                    updates
                )
        return grouped

    def _distinct_sets(self) -> list[frozenset]:
        """Sets of files the owner called "not duplicates of each other".

        Kept as JSON in ``catalog_meta`` so the catalog's tables stay as they
        are; an earlier version ignores the entry. A damaged entry reads as none.
        """
        if not self._has_table("catalog_meta"):
            return []
        row = self._db.execute("SELECT value FROM catalog_meta WHERE key='duplicate_distinct'").fetchone()
        if not row:
            return []
        try:
            stored = json.loads(row[0])
        except (TypeError, ValueError):
            return []
        sets = []
        for group in stored if isinstance(stored, list) else ():
            members = set()
            for item in group if isinstance(group, list) else ():
                if (isinstance(item, list) and len(item) == 4 and type(item[2]) is int
                        and all(isinstance(item[index], str) for index in (0, 1, 3))):
                    members.add((item[0], item[1], item[2], item[3]))
            if len(members) >= 2 and frozenset(members) not in sets:
                sets.append(frozenset(members))
        return sets

    def _store_distinct_sets(self, sets) -> None:
        """Write the sets; the caller holds the transaction."""
        if sets:
            value = json.dumps([sorted(list(member) for member in group) for group in sets], ensure_ascii=False)
            self._db.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('duplicate_distinct',?)", (value,))
        else:
            self._db.execute("DELETE FROM catalog_meta WHERE key='duplicate_distinct'")

    def _photo_marks(self) -> list[tuple[frozenset, frozenset]]:
        """Photos the owner took out of a group: (those photos, everyone in the group then).

        Each such photo is no duplicate of any other file of that group; the
        others stay together. Kept beside the group marks under its own key, so
        a version that knows only group marks leaves it alone. A damaged entry
        reads as none.
        """
        if not self._has_table("catalog_meta"):
            return []
        row = self._db.execute("SELECT value FROM catalog_meta WHERE key='duplicate_distinct_photos'").fetchone()
        if not row:
            return []
        try:
            stored = json.loads(row[0])
        except (TypeError, ValueError):
            return []

        def members(items):
            found = set()
            for item in items if isinstance(items, list) else ():
                if (isinstance(item, list) and len(item) == 4 and type(item[2]) is int
                        and all(isinstance(item[index], str) for index in (0, 1, 3))):
                    found.add((item[0], item[1], item[2], item[3]))
            return frozenset(found)

        marks = []
        for entry in stored if isinstance(stored, list) else ():
            if not isinstance(entry, dict):
                continue
            group = members(entry.get("group"))
            photos = members(entry.get("photos")) & group
            if photos and len(photos) < len(group) and (photos, group) not in marks:
                marks.append((photos, group))
        return marks

    def _store_photo_marks(self, marks) -> None:
        """Write the photo marks; the caller holds the transaction."""
        if marks:
            value = json.dumps([{"photos": sorted(list(member) for member in photos),
                                 "group": sorted(list(member) for member in group)}
                                for photos, group in marks], ensure_ascii=False)
            self._db.execute(
                "INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('duplicate_distinct_photos',?)", (value,))
        else:
            self._db.execute("DELETE FROM catalog_meta WHERE key='duplicate_distinct_photos'")

    @staticmethod
    def _distinct_with(sets, marks) -> list:
        """Everything that separates files: the group marks, and for each photo mark one pair
        of the photo with every other file of its group."""
        from .duplicates import distinct_pairs
        return distinct_pairs(sets, marks)

    def _group_members(self, number: int) -> list[tuple]:
        """The listed files of stored group ``number``."""
        return [(item["folder_mode"], item["tweet_id"], item["num"], item["media_type"]) for item in self._read_rows(
            "SELECT h.folder_mode, h.tweet_id, h.num, h.media_type "
            "FROM image_hashes h JOIN media m ON m.folder_mode=h.folder_mode AND m.tweet_id=h.tweet_id "
            "AND m.num=h.num AND m.media_type=h.media_type WHERE h.cluster_id=? AND " + _listed("m"), (number,))]

    def _numbers_of(self, members) -> set[int]:
        items = [tuple(member)[:4] for member in members]
        if not items:
            return set()
        numbers = set()
        for clause, params in _identity_chunks(items):
            for row in self._db.execute(
                f"SELECT cluster_id FROM image_hashes WHERE (folder_mode, tweet_id, num, media_type) IN (VALUES {clause})",
                params,
            ):
                if row[0]:
                    numbers.add(abs(int(row[0])))
        return numbers

    def _prune_singleton_clusters(self) -> None:
        self._db.execute(
            "UPDATE image_hashes SET cluster_id=0 WHERE cluster_id>0 "
            "AND cluster_id IN (SELECT cluster_id FROM image_hashes WHERE cluster_id>0 "
            "GROUP BY cluster_id HAVING COUNT(*)<2) "
            "AND NOT EXISTS (SELECT 1 FROM image_hashes AS neg WHERE neg.cluster_id=-image_hashes.cluster_id)"
        )

    def _regroup_numbers(self, numbers, sets) -> None:
        """Split the combined pool of ``numbers`` again by ``sets``; caller holds transaction."""
        from .duplicates import plan_regroup_members

        nums = sorted({abs(int(n)) for n in numbers if n})
        if not nums:
            return
        pool = nums + [-n for n in nums]
        marks = ",".join("?" for _ in pool)
        rows = self._read_rows(
            "SELECT h.folder_mode, h.tweet_id, h.num, h.media_type, h.cluster_id "
            "FROM image_hashes h JOIN media m ON m.folder_mode=h.folder_mode AND m.tweet_id=h.tweet_id "
            "AND m.num=h.num AND m.media_type=h.media_type "
            f"WHERE h.cluster_id IN ({marks}) AND " + _listed("m") + " "
            "ORDER BY h.filesize DESC, h.tweet_id DESC, h.num DESC, h.folder_mode ASC, h.media_type ASC",
            pool,
        )
        members = [(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]) for row in rows]
        if not members:
            return
        current = {member: row["cluster_id"] for member, row in zip(members, rows)}
        # Separate aggregates seek the ends of the cluster index even in a large catalog.
        bounds = self._db.execute(
            "SELECT (SELECT MAX(cluster_id) FROM image_hashes), (SELECT MIN(cluster_id) FROM image_hashes)"
        ).fetchone()
        max_id = max(abs(int(bounds[0])), abs(int(bounds[1])))
        updates = plan_regroup_members(members, sets, current, nums[0], max_id)
        if updates:
            self._db.executemany(
                "UPDATE image_hashes SET cluster_id=? WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                [(target, *member) for target, member in updates],
            )

    def _regroup(self, number: int, sets) -> None:
        self._regroup_numbers([number], sets)

    @_safe
    def distinct_duplicate_count(self) -> int:
        """How many "not duplicates" marks there are: whole groups and photos taken out of one."""
        return len(self._distinct_sets()) + len(self._photo_marks())

    @_safe
    def set_duplicate_group_distinct(self, folder_mode: str, tweet_id: str, num: int, media_type: str) -> list | None:
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return None
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT cluster_id FROM image_hashes WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                (folder_mode, tweet_id, num, media_type)).fetchone()
            if not row or row[0] <= 0:
                return None
            number = row[0]
            members = self._group_members(number)
            if len(members) < 2:
                return None
            sets = self._distinct_sets()
            if frozenset(members) not in sets:
                sets.append(frozenset(members))
            self._store_distinct_sets(sets)
            self._regroup_numbers([number], self._distinct_with(sets, self._photo_marks()))
        return sorted(list(member) for member in members)

    @_safe
    def set_duplicate_photos_distinct(self, identities) -> dict | None:
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return None
        try:
            chosen = {(item[0], item[1], int(item[2]), item[3]) for item in identities}
        except (TypeError, ValueError, IndexError, KeyError):
            return None
        if not chosen:
            return None
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            numbers = set()
            for member in chosen:
                row = self._db.execute(
                    "SELECT cluster_id FROM image_hashes WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                    member).fetchone()
                if not row or row[0] <= 0:
                    return None
                numbers.add(row[0])
            if len(numbers) != 1:
                return None
            number = numbers.pop()
            members = self._group_members(number)
            photos = [member for member in members if member in chosen]
            if len(photos) != len(chosen) or len(photos) >= len(members):
                return None
            marks = self._photo_marks()
            mark = (frozenset(photos), frozenset(members))
            if mark not in marks:
                marks.append(mark)
            self._store_photo_marks(marks)
            self._regroup_numbers([number], self._distinct_with(self._distinct_sets(), marks))
        return {"photos": sorted(list(member) for member in photos),
                "group": sorted(list(member) for member in members)}

    @_safe
    def undo_duplicate_photos_distinct(self, mark) -> bool:
        """Forget one photo mark; the photos return to their group."""
        try:
            target = (frozenset((item[0], item[1], int(item[2]), item[3]) for item in mark["photos"]),
                      frozenset((item[0], item[1], int(item[2]), item[3]) for item in mark["group"]))
        except (TypeError, ValueError, IndexError, KeyError):
            return False
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            marks = self._photo_marks()
            if target not in marks:
                return False
            marks.remove(target)
            self._store_photo_marks(marks)
            numbers = self._numbers_of(target[1])
            effective = self._distinct_with(self._distinct_sets(), marks)
            if numbers:
                self._regroup_numbers(numbers, effective)
        return True

    @_safe
    def undo_duplicates_distinct(self, members) -> bool:
        """Forget one "not duplicates" mark; its files return to their group."""
        try:
            target = frozenset((item[0], item[1], item[2], item[3]) for item in members)
        except (TypeError, IndexError, KeyError):
            return False
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            sets = self._distinct_sets()
            if target not in sets:
                return False
            sets.remove(target)
            self._store_distinct_sets(sets)
            numbers = self._numbers_of(target)
            effective = self._distinct_with(sets, self._photo_marks())
            if numbers:
                self._regroup_numbers(numbers, effective)
        return True

    @_safe
    def clear_duplicates_distinct(self) -> int:
        """Forget every "not duplicates" mark; returns how many there were."""
        from .duplicates import merge_group_components

        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            sets = self._distinct_sets()
            marks = self._photo_marks()
            stored = self._db.execute(
                "SELECT 1 FROM catalog_meta WHERE key IN ('duplicate_distinct','duplicate_distinct_photos')").fetchone()
            if not sets and not marks and not stored:
                return 0
            count = len(sets) + len(marks)
            if self._has_table("image_hashes") and self._has_column("image_hashes", "cluster_id"):
                groups = list(sets) + [group for _photos, group in marks]
                components = merge_group_components(self._numbers_of(group) for group in groups)
                for comp in components:
                    self._regroup_numbers(comp, ())
            self._store_distinct_sets([])
            self._store_photo_marks([])
            if self._has_table("image_hashes") and self._has_column("image_hashes", "cluster_id"):
                self._db.execute("UPDATE image_hashes SET cluster_id=-cluster_id WHERE cluster_id<0")
                self._prune_singleton_clusters()
        return count

    @_safe
    def duplicate_rule(self) -> str:
        """How the stored groups were made: 'exact', 'near', or '' for groups from 1.6.x.

        1.6.x grouped photos whose perceptual hashes were merely close. Those
        groups are rebuilt from the stored file hashes the first time a newer
        version reads them; no photo is opened for that.
        """
        row = self._db.execute("SELECT value FROM catalog_meta WHERE key='duplicate_rule'").fetchone()
        return row[0] if row and row[0] in {"exact", "near"} else ""

    @_safe
    def set_duplicate_rule(self, rule: str) -> None:
        if rule not in {"exact", "near"}:
            raise HistoryError(_HISTORY_HELP)
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('duplicate_rule',?)", (rule,))

    @_safe
    def has_duplicate_groups(self) -> bool:
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return False
        return self._db.execute(
            "SELECT 1 FROM image_hashes WHERE cluster_id>0 GROUP BY cluster_id HAVING COUNT(*)>=2 LIMIT 1"
        ).fetchone() is not None

    @_safe
    def regroup_exact_duplicates(self) -> int:
        """Rebuild the groups from stored file hashes: same SHA-256 and size only."""
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return 0
        rows = self._read_rows(
            "SELECT h.folder_mode, h.tweet_id, h.num, h.media_type, h.filesize, h.file_hash "
            "FROM image_hashes h JOIN media m ON m.folder_mode=h.folder_mode AND m.tweet_id=h.tweet_id "
            "AND m.num=h.num AND m.media_type=h.media_type "
            "WHERE " + _listed("m") + " AND h.file_hash!='' ORDER BY h.file_hash, h.filesize")
        groups: dict[tuple, list[tuple]] = {}
        for row in rows:
            groups.setdefault((row["file_hash"], row["filesize"]), []).append(
                (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]))
        self.save_clusters([group for group in groups.values() if len(group) >= 2])
        self.set_duplicate_rule("exact")
        return self.duplicate_counts()

    def _ranked_duplicates(self, extra_base_where: str = "") -> str:
        """``WITH ranked AS (...)``: every present file of a stored group, as the duplicate view orders it.

        ``cluster_rank`` 1 is the photo to keep: a favorite, then the larger
        file. ``cluster_copy`` is 1 for a copy, a file whose bytes (SHA-256) a
        file ranked before it in its group also has. A photo grouped as the
        same picture at another size or quality has bytes of its own, so it is
        no copy: the check before the Recycle Bin would keep it anyway
        (``deletion.kept_copy``). In a group of identical files every photo
        but the first is a copy.
        """
        favorite = ("EXISTS (SELECT 1 FROM favorites AS mark WHERE " + _on_file("mark", "m") + ")"
                    if self._has_table("favorites") else "0")
        order = ("base.is_fav DESC, base.filesize DESC, base.tweet_id DESC, base.num DESC, "
                 "base.folder_mode ASC, base.media_type ASC")
        return (
            "WITH base AS (SELECT h.folder_mode, h.tweet_id, h.num, h.media_type, h.cluster_id, "
            f"h.filesize, h.file_hash, {favorite} AS is_fav " + _LISTED_DUPLICATE_MEMBERS + extra_base_where + "), "
            "ranked AS (SELECT base.folder_mode, base.tweet_id, base.num, base.media_type, base.cluster_id, "
            f"ROW_NUMBER() OVER (PARTITION BY base.cluster_id ORDER BY {order}) AS cluster_rank, "
            f"(base.file_hash!='' AND ROW_NUMBER() OVER (PARTITION BY base.cluster_id, base.file_hash ORDER BY {order})>1) "
            "AS cluster_copy, "
            "COUNT(*) OVER (PARTITION BY base.cluster_id) AS cluster_size FROM base) "
        )

    @_safe
    def duplicate_page(self, page=0, page_size=100, media_type="all", query="", *, period=None, author="",
                       hashtag="", favorite_only=False, user_tag="", ai_category="", ai_origin="",
                       after=None, count_total: bool = True) -> dict:
        """Duplicates in group order: each group together, the photo to keep first.

        Every row carries ``cluster_id``, ``cluster_rank`` (1 is the photo to
        keep: a favorite, then the larger file), ``cluster_copy`` (1 when a
        photo before it in the group has the same bytes, see
        ``_ranked_duplicates``) and ``cluster_size``. The ranking counts every
        present member, so a filter that hides part of a group does not
        promote a copy to "keep".
        """
        if (isinstance(page, bool) or not isinstance(page, int) or page < 0 or
                isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 1000 or
                type(count_total) is not bool):
            raise HistoryError(_HISTORY_HELP)
        if after is not None and (
                page != 0 or not isinstance(after, tuple) or len(after) != 2 or
                isinstance(after[0], bool) or not isinstance(after[0], int) or
                isinstance(after[1], bool) or not isinstance(after[1], int)):
            raise HistoryError(_HISTORY_HELP)
        empty = {"rows": [], "total": 0, "page": 0, "pages": 0, "page_size": page_size}
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return empty
        where, params = self._filter_clause(media_type, query, period, author, False, hashtag=hashtag,
                                            favorite_only=favorite_only, user_tag=user_tag,
                                            ai_category=ai_category, ai_origin=ai_origin)
        ranked = self._ranked_duplicates()
        source = ("FROM ranked JOIN media ON media.folder_mode=ranked.folder_mode AND media.tweet_id=ranked.tweet_id "
                  "AND media.num=ranked.num AND media.media_type=ranked.media_type "
                  "LEFT JOIN likes ON likes.tweet_id=media.tweet_id "
                  "LEFT JOIN tweets ON tweets.tweet_id=media.tweet_id")
        count_source = (source if query or hashtag else
                        "FROM ranked JOIN media ON media.folder_mode=ranked.folder_mode "
                        "AND media.tweet_id=ranked.tweet_id AND media.num=ranked.num "
                        "AND media.media_type=ranked.media_type")
        condition = (where + " AND " if where else " WHERE ") + "ranked.cluster_size>=2"
        row_condition = condition
        row_ranked = ranked
        row_params = list(params)
        if after is not None:
            # Bound base CTE to clusters at or after the cursor while keeping
            # the full cluster members intact for accurate rank/size.
            row_ranked = self._ranked_duplicates(" AND h.cluster_id>=?")
            row_condition += " AND (ranked.cluster_id>? OR (ranked.cluster_id=? AND ranked.cluster_rank>?))"
            row_params = [after[0], *params, after[0], after[0], after[1]]
        hashtags_col = "tweets.hashtags" if self._has_column("tweets", "hashtags") else "'' AS hashtags"
        if not count_total:
            if page != 0:
                raise HistoryError(_HISTORY_HELP)
            rows = self._read_rows(
                row_ranked + "SELECT media.*,likes.like_key,likes.liked_after,likes.liked_before,tweets.content,"
                + hashtags_col + ",ranked.cluster_id AS cluster_id,ranked.cluster_rank AS cluster_rank,"
                "ranked.cluster_copy AS cluster_copy,ranked.cluster_size AS cluster_size " + source + row_condition +
                " ORDER BY ranked.cluster_id, ranked.cluster_rank LIMIT ?",
                (*row_params, page_size + 1))
            has_more = len(rows) > page_size
            return {"rows": rows[:page_size], "total": None, "has_more": has_more,
                    "page": 0, "pages": 0, "page_size": page_size}
        with self._read_snapshot():
            total = self._db.execute(ranked + "SELECT COUNT(*) " + count_source + condition, params).fetchone()[0]
            pages = (total + page_size - 1) // page_size
            page = 0 if after is not None else min(page, max(0, pages - 1))
            rows = self._read_rows(
                row_ranked + "SELECT media.*,likes.like_key,likes.liked_after,likes.liked_before,tweets.content,"
                + hashtags_col + ",ranked.cluster_id AS cluster_id,ranked.cluster_rank AS cluster_rank,"
                "ranked.cluster_copy AS cluster_copy,ranked.cluster_size AS cluster_size " + source + row_condition +
                " ORDER BY ranked.cluster_id, ranked.cluster_rank LIMIT ? OFFSET ?",
                (*row_params, page_size, 0 if after is not None else page * page_size))
        return {"rows": rows, "total": total, "page": page, "pages": pages, "page_size": page_size}

    @_safe
    def duplicate_counts(self) -> int:
        """How many photos the duplicate view lists: the members of stored groups of two or more.

        Hashes are saved while a scan runs and groups only at its end, so after
        a scan that was stopped (or records merged from another copy) files can
        share a hash without a group. Counting those made the chip say
        "중복 사진 200" over a view that listed none.
        """
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return 0
        return self._db.execute(
            "SELECT COALESCE(SUM(members),0) FROM (SELECT COUNT(*) AS members " + _LISTED_DUPLICATE_MEMBERS +
            " GROUP BY h.cluster_id HAVING COUNT(*)>=2)").fetchone()[0]

    @_safe
    def duplicate_copy_identities(self, media_type="all", query="", *, period=None, author="",
                                  hashtag="", favorite_only=False, user_tag="",
                                  ai_category="", ai_origin="") -> list[tuple] | None:
        """Copies from the last scan: what the duplicate view calls '사본', group by group.

        The favorite or largest file of each group stays, and so does every
        photo whose bytes no photo before it in the group has (one grouped as
        the same picture at another size or quality); see ``_ranked_duplicates``.
        Returns an empty list when the last scan stored no clusters. Returns None
        only when this catalog has no cluster column, so the caller can fall back.
        """
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return None
        if (media_type == "all" and not query and period is None and not author and not hashtag
                and not favorite_only and not user_tag and not ai_category and not ai_origin):
            rows = self._read_rows(
                self._ranked_duplicates() + "SELECT folder_mode, tweet_id, num, media_type FROM ranked "
                "WHERE cluster_copy ORDER BY cluster_id, cluster_rank")
        else:
            where, params = self._filter_clause(media_type, query, period, author, False, hashtag=hashtag,
                                                favorite_only=favorite_only, user_tag=user_tag,
                                                ai_category=ai_category, ai_origin=ai_origin)
            source = ("FROM ranked JOIN media ON media.folder_mode=ranked.folder_mode AND media.tweet_id=ranked.tweet_id "
                      "AND media.num=ranked.num AND media.media_type=ranked.media_type "
                      "LEFT JOIN likes ON likes.tweet_id=media.tweet_id "
                      "LEFT JOIN tweets ON tweets.tweet_id=media.tweet_id")
            condition = (where + " AND " if where else " WHERE ") + "ranked.cluster_size>=2 AND ranked.cluster_copy"
            rows = self._read_rows(
                self._ranked_duplicates() + "SELECT ranked.folder_mode, ranked.tweet_id, ranked.num, ranked.media_type "
                + source + condition + " ORDER BY ranked.cluster_id, ranked.cluster_rank", params)
        return [(row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]) for row in rows]

    @_safe
    def duplicate_members(self) -> dict[int, list[dict]]:
        """The files of each stored group, the photo to keep first.

        ``{group: [{"identity": (layout, tweet, num, type), "path": ...}]}`` in
        the order the duplicate view shows them. Groups with fewer than two
        files are left out: one file is never its own copy.
        """
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return {}
        favorite = ("EXISTS (SELECT 1 FROM favorites AS mark WHERE " + _on_file("mark", "m") + ")"
                    if self._has_table("favorites") else "0")
        groups: dict[int, list[dict]] = {}
        for row in self._read_rows(
                "SELECT h.cluster_id AS cluster_id, m.folder_mode AS folder_mode, m.tweet_id AS tweet_id, "
                "m.num AS num, m.media_type AS media_type, m.path AS path " + _LISTED_DUPLICATE_MEMBERS +
                f" ORDER BY h.cluster_id, {favorite} DESC, h.filesize DESC, h.tweet_id DESC, h.num DESC, "
                "h.folder_mode ASC, h.media_type ASC"):
            groups.setdefault(row["cluster_id"], []).append({
                "identity": (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"]),
                "path": row["path"]})
        return {number: members for number, members in groups.items() if len(members) >= 2}

    @_safe
    def ranked_duplicate_groups(self, identities) -> tuple[dict[int, list[dict]], set[tuple]]:
        """Members and copy identities only for clusters containing ``identities``."""
        if not self._has_table("image_hashes") or not self._has_column("image_hashes", "cluster_id"):
            return {}, set()
        items = [tuple(item)[:4] for item in identities]
        if not items:
            return {}, set()
        cluster_ids: set[int] = set()
        for clause, params in _identity_chunks(items):
            for row in self._db.execute(
                    "SELECT DISTINCT cluster_id FROM image_hashes "
                    f"WHERE (folder_mode, tweet_id, num, media_type) IN (VALUES {clause}) AND cluster_id>0",
                    params):
                cluster_ids.add(int(row[0]))
        if not cluster_ids:
            return {}, set()
        sorted_ids = sorted(cluster_ids)
        groups: dict[int, list[dict]] = {}
        copies: set[tuple] = set()
        for start in range(0, len(sorted_ids), 400):
            chunk = sorted_ids[start:start + 400]
            marks = ",".join("?" for _ in chunk)
            ranked = self._ranked_duplicates(f" AND h.cluster_id IN ({marks})")
            for row in self._read_rows(
                    ranked + "SELECT ranked.cluster_id AS cluster_id, ranked.folder_mode AS folder_mode, "
                    "ranked.tweet_id AS tweet_id, ranked.num AS num, ranked.media_type AS media_type, "
                    "ranked.cluster_copy AS cluster_copy, media.path AS path "
                    "FROM ranked JOIN media ON media.folder_mode=ranked.folder_mode "
                    "AND media.tweet_id=ranked.tweet_id AND media.num=ranked.num "
                    "AND media.media_type=ranked.media_type "
                    "WHERE ranked.cluster_size>=2 ORDER BY ranked.cluster_id, ranked.cluster_rank",
                    chunk):
                identity = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
                groups.setdefault(row["cluster_id"], []).append({"identity": identity, "path": row["path"]})
                if row["cluster_copy"]:
                    copies.add(identity)
        return groups, copies

    @_safe
    def run_page(self, page=0, page_size=100) -> dict:
        return self._page("runs", (), page, page_size, self.runs)

    def _page(self, table, params, page, page_size, reader, *, count_total: bool = True):
        if (isinstance(page, bool) or not isinstance(page, int) or page < 0 or
                isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 1000):
            raise HistoryError(_HISTORY_HELP)
        if not count_total:
            if page != 0:
                raise HistoryError(_HISTORY_HELP)
            rows = reader(page_size + 1, 0)
            has_more = len(rows) > page_size
            return {"rows": rows[:page_size], "total": None, "has_more": has_more,
                    "page": 0, "pages": 0, "page_size": page_size}
        # A short read snapshot keeps totals and rows consistent while the
        # downloader writes new records through a separate WAL connection.
        with self._read_snapshot():
            total = self._db.execute("SELECT COUNT(*) FROM " + table, params).fetchone()[0]
            pages = (total + page_size - 1) // page_size
            page = min(page, max(0, pages - 1))
            rows = reader(page_size, page * page_size)
        return {"rows": rows, "total": total, "page": page, "pages": pages, "page_size": page_size}


    @_safe
    def like_order(self, run_id: int) -> "LikeOrder":
        return LikeOrder(self, run_id)

    @_safe
    def record_tweets(self, tweets) -> None:
        """Keep each tweet's text and hashtags; ``tweets`` holds (id, text[, tags])."""
        rows = []
        for entry in tweets:
            if len(entry) == 2:
                tweet_id, content = entry
                hashtags = ()
            else:
                tweet_id, content, hashtags = entry
            tweet_id = str(tweet_id)
            if not re.fullmatch(r"[0-9]{1,20}", tweet_id):
                continue
            text = " ".join(_clean_text(" ".join(content.split()) if isinstance(content, str) else "",
                                        _TWEET_TEXT_LIMIT).split())
            tag_list = []
            seen = set()
            for tag in hashtags or ():
                if not isinstance(tag, str):
                    continue
                cleaned = _clean_text(tag.strip().lstrip("#"), 140)
                if cleaned and cleaned.lower() not in seen:
                    seen.add(cleaned.lower())
                    tag_list.append("#" + cleaned)
            tags = " ".join(tag_list) if tag_list else _extract_hashtags(text)
            rows.append((tweet_id, text, tags[:2000], _now()))
        if not rows:
            return
        with self._db:
            self._db.executemany(
                "INSERT INTO tweets(tweet_id,content,hashtags,updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(tweet_id) DO UPDATE SET content=excluded.content,"
                "hashtags=CASE WHEN excluded.hashtags!='' THEN excluded.hashtags ELSE tweets.hashtags END,"
                "updated_at=excluded.updated_at", rows)

    @_safe
    def statistics(self, top: int | None = 20, *, verify_files: bool = True) -> dict:
        """Current files by author/month, plus independent historical Likes.

        Months are Korean-time YYYY-MM. 'liked' counts only Likes whose period
        is known (first seen after an earlier complete run), by month seen.
        """
        _, files, *_ = self._file_snapshot(verify_files=verify_files)
        return self._statistics(files, top)

    def _statistics(self, files: list[dict], top: int | None) -> dict:
        """``top`` limits the author ranking; None lists every author."""
        if top is not None and (isinstance(top, bool) or not isinstance(top, int) or top < 0):
            raise HistoryError(_HISTORY_HELP)
        grouped = {}
        for row in files:
            if row["author"]:
                grouped.setdefault(row["author"].lower(), []).append(row)
        authors = [{"author": max(row["author"] for row in group), "files": len(group),
                    "posts": len({row["tweet_id"] for row in group}),
                    "latest": max((row["posted_at"] for row in group if row["posted_at"]), default=None)}
                   for group in grouped.values()]
        authors.sort(key=lambda row: (-row["files"], -row["posts"], row["author"].lower()))
        months = {}
        for name, field in (("posted", "posted_at"), ("saved", "saved_at")):
            counts = Counter(row[field][:7] for row in files if isinstance(row[field], str))
            # Check each distinct month once instead of every file.
            months[name] = sorted((month, count) for month, count in counts.items()
                                  if re.fullmatch(r"\d{4}-\d\d", month))
        months["liked"] = sorted((month, count) for month, count in self._db.execute(
            "SELECT substr(liked_before,1,7),COUNT(*) FROM likes WHERE liked_after IS NOT NULL GROUP BY 1")
            if isinstance(month, str) and re.fullmatch(r"\d{4}-\d\d", month))
        return {"authors": authors if top is None else authors[:top], "months": months}

    @_safe
    def close(self) -> None:
        db = self._db
        if db is not None:
            self._db = None
            db.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class LikeOrder:
    """Remember the order of Likes and when each was first seen.

    X lists Likes newest first but does not say when a tweet was liked. While a
    run walks that list, each newly seen tweet gets a sort key between the
    already known tweets around it, so sorting by key restores Like order. The
    tweet was liked before this run started (``liked_before``). Tweets newer
    than every known one were also liked after the previous complete run
    started (``liked_after``); older ones have no known lower bound.
    """

    STEP = 1024.0

    def __init__(self, store: HistoryStore, run_id: int):
        self._store = store
        self._keys = {row[0]: row[1] for row in store._db.execute("SELECT tweet_id,like_key FROM likes")}
        self._sorted = sorted(self._keys.values())
        started = store._db.execute("SELECT started_at FROM runs WHERE id=?", (run_id,)).fetchone()
        if started is None:
            raise HistoryError(_HISTORY_HELP)
        self._seen_by = started[0]
        with store._db:
            store._db.execute("INSERT OR IGNORE INTO catalog_meta(key,value) VALUES ('likes_tracked_since',?)",
                              (self._seen_by,))
        since = store._db.execute("SELECT value FROM catalog_meta WHERE key='likes_tracked_since'").fetchone()[0]
        # Only a normally finished run that also tracked Likes saw every Like
        # made before it started; a newer Like above it is from after then.
        previous = store._db.execute(
            "SELECT started_at FROM runs WHERE status='finished' AND id<? AND started_at>=? "
            "AND scan_mode!='retry' ORDER BY started_at DESC,id DESC LIMIT 1", (run_id, since)).fetchone()
        self._after = previous[0] if previous else None
        self._upper = None      # last known tweet; its key can be rebalanced
        self._pending = []      # new tweets since then, newest first
        self._visited = set()

    @_safe
    def visit(self, tweet_id: str) -> None:
        tweet_id = str(tweet_id)
        if tweet_id in self._visited or not re.fullmatch(r"[0-9]{1,20}", tweet_id):
            return
        self._visited.add(tweet_id)
        if tweet_id not in self._keys:
            self._pending.append(tweet_id)
            return
        self._place(tweet_id)
        self._upper = tweet_id

    @_safe
    def flush(self) -> None:
        """Place tweets seen after the last known one (call when a run ends)."""
        self._place(None)

    def _above(self, key):
        index = bisect.bisect_right(self._sorted, key)
        return self._sorted[index] if index < len(self._sorted) else None

    def _below(self, key):
        index = bisect.bisect_left(self._sorted, key)
        return self._sorted[index - 1] if index else None

    @staticmethod
    def _between(low, high, count):
        """``count`` keys strictly between low and high, largest first."""
        if high is None:
            low = 0.0 if low is None else low
            return [low + LikeOrder.STEP * (count - index) for index in range(count)]
        if low is None:
            return [high - LikeOrder.STEP * (index + 1) for index in range(count)]
        return [low + (high - low) * (count - index) / (count + 1) for index in range(count)]

    def _bounds(self, lower):
        if self._upper is None:
            return self._sorted[-1] if self._sorted else None, None
        upper = self._keys[self._upper]
        if lower is not None:
            lower = self._keys[lower]
            return lower, upper if upper > lower else self._above(lower)
        return self._below(upper), upper

    def _rebalance(self):
        # Repeated inserts into one gap eventually round to an existing REAL
        # key. Restore spacing without changing first-seen dates or order.
        tweets = sorted(self._keys, key=lambda tweet: (self._keys[tweet], tweet))
        keys = {tweet: self.STEP * (index + 1) for index, tweet in enumerate(tweets)}
        with self._store._db:
            self._store._db.executemany("UPDATE likes SET like_key=? WHERE tweet_id=?",
                                       [(key, tweet) for tweet, key in keys.items()])
        self._keys = keys
        self._sorted = list(keys.values())

    def _place(self, lower):
        pending, self._pending = self._pending, []
        if not pending:
            return
        top = self._upper is None
        low, high = self._bounds(lower)
        keys = self._between(low, high, len(pending))
        bounded = ([high] if high is not None else []) + keys + ([low] if low is not None else [])
        if (not all(math.isfinite(key) for key in bounded) or
                any(first <= second for first, second in zip(bounded, bounded[1:]))):
            self._rebalance()
            low, high = self._bounds(lower)
            keys = self._between(low, high, len(pending))
        after = self._after if top else None
        rows = [(tweet_id, key, after, self._seen_by) for tweet_id, key in zip(pending, keys)]
        with self._store._db:
            self._store._db.executemany(
                "INSERT OR IGNORE INTO likes(tweet_id,like_key,liked_after,liked_before) VALUES (?,?,?,?)", rows)
        for tweet_id, key, *_ in rows:
            self._keys[tweet_id] = key
        # Each new batch is already ordered. A single merge/sort avoids
        # shifting the existing list once per Like on a large first scan.
        self._sorted.extend(keys)
        self._sorted.sort()


class ReadOnlyHistory(HistoryStore):
    """A catalog opened only for reading; it creates and changes nothing."""

    @staticmethod
    def _records_root() -> Path:
        from .storage import records_root
        return records_root()

    def __init__(self, paths):
        self.account_dir = paths.record_dir
        self.media_dir = paths.media_dir
        self.output_dir = paths.output_dir
        self.legacy_dir = paths.legacy_dir
        self._isolated_records = True
        self._folder_cache = None
        records = self._records_root().resolve()
        self._app_data = (records, records.parent / "backups")
        self.path = self.account_dir / ".luvbox-history.sqlite3"
        if self._linked(self.path) or not self._real_folders(self.account_dir):
            raise ValueError("unsafe catalog")
        if not self.path.is_file():
            raise FileNotFoundError("catalog missing")
        self._db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=2)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA query_only=ON")
            self._db.execute("PRAGMA busy_timeout=2000")
            self._media_roots = self._read_media_roots()
        except Exception:
            self._db.close()
            raise
