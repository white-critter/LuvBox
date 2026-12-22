"""Find an existing local photo for a missing record. Never move or delete files."""

from dataclasses import dataclass
from pathlib import Path
import re

from .duplicates import compute_file_hash

from .history import HistoryError, _FILENAME, _now
from .preview import thumbnail
from .recycling import file_signature
from .storage import _RECORD_FOLDERS
from .thumbcache import cloud_only

_CHANGED = "사진이나 기록이 바뀌었습니다. 새로고침한 뒤 다시 찾아 주세요."


@dataclass(frozen=True)
class Candidate:
    identity: tuple
    original: tuple
    path: Path
    signature: tuple
    reason: str
    digest: str


def _source(store, identity):
    if identity[2] != "photo" or not store._lost_targets([identity]):
        return None
    return tuple(tuple(r) for r in store._db.execute(
        "SELECT folder_mode,path,last_path,filename,filesize,updated_at FROM media "
        "WHERE tweet_id=? AND num=? AND media_type=? ORDER BY path='' ASC,saved_at IS NULL,saved_at,folder_mode",
        identity))


@dataclass(frozen=True)
class Undo:
    candidate: Candidate
    before: dict
    after: dict


_LIMIT = 20
_UNSAFE = "이 사진을 연결할 수 없습니다. 현재 저장 폴더 안에서 다른 기록이 쓰지 않는 사진을 골라 주세요."
_IDENTITY = " WHERE tweet_id=? AND num=? AND media_type=?"
_RELATED = ("favorites", "media_tags", "ai_embeddings", "ai_feedback", "ai_tag_feedback",
            "ai_unreadable", "image_hashes")
_MEDIA_FIELDS = "path,filename,filesize,last_path,missing_since,updated_at"


def _claimed_paths(store, owner=None, cancelled=lambda: False):
    # The database's NOCASE comparison only folds ASCII. A second spelling
    # of a Windows path must not make another record's photo available.
    query = "SELECT path,last_path FROM media"
    if owner is not None:
        query += " WHERE NOT (folder_mode=? AND tweet_id=? AND num=? AND media_type=?)"
    for index, row in enumerate(store._db.execute(query, owner or ())):
        if index % 256 == 0 and cancelled():
            return
        for value in row:
            if value:
                yield store._file_key(value)


def _allowed(store, path, owner=None, *, claims=None):
    if (not path.is_absolute() or not path.is_relative_to(store.media_dir) or ".." in path.parts
            or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}):
        return False
    relative = path.relative_to(store.media_dir).parts
    forbidden = {*_RECORD_FOLDERS, "$recycle.bin", "system volume information"}
    if any(part.casefold() in forbidden or ":" in part or part.endswith((" ", ".")) for part in relative):
        return False
    if not store.is_download_path(path) or path.resolve(strict=True) != path:
        return False
    # The flat layout can share its root with other accounts. The manual
    # picker must respect the same boundaries as the automatic search.
    if len(relative) > 1 and store.media_dir == store.output_dir:
        if store.legacy_dir and relative[0].casefold() == store.legacy_dir.name.casefold():
            return False
        for name in _RECORD_FOLDERS:
            root = store.output_dir / name
            if root.exists() and (not store._real_folders(root) or (root / relative[0]).is_dir()):
                return False
    if path.lstat().st_nlink != 1 or cloud_only(path):
        return False
    if claims is None:
        claims = _claimed_paths(store, owner)
    return store._file_key(str(path)) not in claims


def _known_hashes(store, original, identity):
    known = set()
    if store._has_table("image_hashes"):
        for row in original:
            found = store._db.execute(
                "SELECT file_hash FROM image_hashes WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                (row[0], *identity)).fetchone()
            if found and re.fullmatch("[a-f0-9]{64}", found[0] or ""):
                known.add(found[0])
    return known


def _preview(store, identity, original, path, known, named, numbered, cancelled, *, claims=None):
    if not _allowed(store, path, claims=claims) or cancelled():
        return None
    signature = file_signature(path)
    if not named and not numbered and signature[2] not in {r[4] for r in original if r[4]} and not known:
        return None
    digest = compute_file_hash(path)
    if not digest or (known and digest not in known) or cancelled():
        return None
    picture = thumbnail(path, (300, 240)).image
    if picture is None or cancelled() or file_signature(path) != signature:
        return None
    reason = ("파일 내용 일치" if known else "파일 이름 일치" if named else "게시물과 사진 번호 일치" if numbered
              else "파일 크기 일치 · 사진을 확인하세요")
    return Candidate(identity, original, path, signature, reason, digest), picture


def compare(store, identity, path, cancelled=lambda: False):
    """Compare a manually chosen local file. Never open outside the current library."""
    path = Path(path)
    original = _source(store, identity)
    if not original:
        raise HistoryError(_CHANGED)
    known = _known_hashes(store, original, identity)
    match = _FILENAME.fullmatch(path.name)
    numbered = bool(match and match[1] == identity[0] and int(match[3]) == identity[1] and not match[2])
    if match and not numbered and not known:
        raise HistoryError("다른 게시물의 번호가 붙은 사진입니다. 같은 사진인지 확인할 수 없습니다.")
    named = path.name.casefold() in {r[3].casefold() for r in original if r[3]}
    try:
        result = _preview(store, identity, original, path, known, named, numbered, cancelled)
    except (OSError, ValueError, RuntimeError):
        result = None
    if not result:
        raise HistoryError(_UNSAFE)
    return result


def search(store, identity, cancelled=lambda: False):
    original = _source(store, identity)
    if not original:
        return [], False
    names = {r[3].casefold() for r in original if r[3]}
    sizes = {r[4] for r in original if r[4]}
    known = _known_hashes(store, original, identity)
    matches, possible = [], []
    claims = None
    root = store.media_dir
    for path, _, _ in store._scan_files(root, root == store.output_dir, photo_search=cancelled):
        if cancelled():
            return [], False
        match = _FILENAME.fullmatch(path.name)
        if match and (match[1] != identity[0] or int(match[3]) != identity[1] or match[2]):
            continue
        try:
            named = path.name.casefold() in names
            if not named and not match and (len(possible) > _LIMIT or path.lstat().st_size not in sizes):
                continue
            if claims is None:
                claims = set(_claimed_paths(store, cancelled=cancelled))
                if cancelled():
                    return [], False
            found = _preview(store, identity, original, path, known, named, match, cancelled, claims=claims)
        except (OSError, ValueError, RuntimeError):
            continue
        if not found:
            continue
        # Only usable previews count. Keep looking for a better name match
        # even after a full page of size-only matches has been found.
        (matches if named or match else possible).append(found)
        if len(matches) > _LIMIT:
            break
    if cancelled():
        return [], False
    ordered = matches + possible
    return ordered[:_LIMIT], len(ordered) > _LIMIT


def candidates(store, identity, cancelled=lambda: False):
    return search(store, identity, cancelled)[0]


def _state(store, identity):
    # Only this media identity, across all layouts. Refuse to undo if any
    # dependent annotation or the file record has been edited in the meantime.
    snapshot = {}
    for table in ("media", *_RELATED, "missing_choices", "deletion_items"):
        rows = store._db.execute("SELECT * FROM " + table + _IDENTITY + " ORDER BY rowid", identity)
        snapshot[table] = tuple(dict(row) for row in rows)
    return snapshot


def _unchanged(store, item, owner=None):
    try:
        return (_allowed(store, item.path, owner) and file_signature(item.path) == item.signature
                and item.digest and compute_file_hash(item.path) == item.digest
                and all(store._confirmed_missing(row[1] or row[2]) for row in item.original))
    except (OSError, ValueError, RuntimeError):
        return False


def connect(store, item):
    """Run only under the account and output guards, after explicit comparison."""
    path, identity = item.path, item.identity
    record = (item.original[0][0], *identity)
    where = " WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?"
    with store._db:
        store._db.execute("BEGIN IMMEDIATE")
        known = _known_hashes(store, item.original, identity)
        if (_source(store, identity) != item.original or not _unchanged(store, item)
                or (known and item.digest not in known)):
            raise HistoryError(_CHANGED)
        before = _state(store, identity)
        store._db.execute(
            "UPDATE media SET path=?,filename=?,filesize=?,last_path='',missing_since='',updated_at=?" + where,
            (str(path), path.name, item.signature[2], _now(), *record))
        store._leave_moved_records(dict(folder_mode=record[0], tweet_id=identity[0], num=identity[1],
                                        media_type=identity[2], path=str(path)))
        for mode, *_ in item.original:
            for table in ("image_hashes", "ai_unreadable"):
                store._db.execute("DELETE FROM " + table + where, (mode, *identity))
        after = _state(store, identity)
        if file_signature(path) != item.signature:
            raise HistoryError(_CHANGED)
        return Undo(item, before, after)


def undo(store, change):
    """Restore only the exact connection just made, never the files on disk."""
    item = change.candidate
    identity = item.identity
    owner = (item.original[0][0], *identity)
    with store._db:
        store._db.execute("BEGIN IMMEDIATE")
        if _state(store, identity) != change.after or not _unchanged(store, item, owner):
            raise HistoryError(_CHANGED)
        for row in change.before["media"]:
            fields = _MEDIA_FIELDS.split(",")
            store._db.execute("UPDATE media SET " + ",".join(name + "=?" for name in fields)
                              + _IDENTITY + " AND folder_mode=?",
                              (*(row[name] for name in fields), *identity, row["folder_mode"]))
        for table in _RELATED:
            if change.before[table] == change.after[table]:
                continue
            store._db.execute("DELETE FROM " + table + _IDENTITY, identity)
            for row in change.before[table]:
                store._db.execute("INSERT INTO " + table + " VALUES(" + ",".join("?" for _ in row) + ")",
                                  tuple(row.values()))
        if file_signature(item.path) != item.signature or not store._lost_targets([identity]):
            raise HistoryError(_CHANGED)
