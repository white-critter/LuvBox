"""Find an existing local photo for a missing record. Never move or delete files."""

from dataclasses import dataclass
from pathlib import Path
import re

from .duplicates import compute_file_hash

from .history import HistoryError, _FILENAME, _now
from .preview import thumbnail
from .recycling import file_signature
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


def _claimed(store, path):
    return store._db.execute(
        "SELECT 1 FROM media WHERE path=? COLLATE NOCASE OR last_path=? COLLATE NOCASE LIMIT 1",
        (str(path), str(path))).fetchone() is not None


def _allowed(store, path):
    return (path.is_absolute() and path.is_relative_to(store.media_dir) and ".." not in path.parts
            and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} and store.is_download_path(path)
            and not cloud_only(path) and not _claimed(store, path))


def candidates(store, identity, cancelled=lambda: False):
    original = _source(store, identity)
    if not original:
        return []
    names = {r[3].lower() for r in original if r[3]}
    sizes = {r[4] for r in original if r[4]}
    # Some photos have already been checked for duplicates. A known mismatch
    # rules out a same-name or same-size file even when there is no thumbnail.
    known = set()
    if store._has_table("image_hashes"):
        for row in original:
            found = store._db.execute(
                "SELECT file_hash FROM image_hashes WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?",
                (row[0], *identity)).fetchone()
            if found and re.fullmatch("[a-f0-9]{64}", found[0] or ""):
                known.add(found[0])
    matches, possible = [], []
    root = store.media_dir
    for path, _, _ in store._scan_files(root, root == store.output_dir, photo_search=cancelled):
        match = _FILENAME.fullmatch(path.name)
        if match and (match[1] != identity[0] or int(match[3]) != identity[1] or match[2]):
            continue
        try:
            named = path.name.lower() in names
            if not named and not match and (len(possible) >= 20 or path.lstat().st_size not in sizes):
                continue
            if not _allowed(store, path):
                continue
            signature = file_signature(path)
            if not named and not match and signature[2] not in sizes:
                continue
        except OSError:
            continue
        digest = compute_file_hash(path) if known else ""
        if known and digest not in known:
            continue
        reason = ("파일 내용 일치" if digest else "파일 이름 일치" if named else "게시물과 사진 번호 일치" if match
                  else "파일 크기 일치 · 사진을 확인하세요")
        target = matches if named or match else possible
        target.append(Candidate(identity, original, path, signature, reason, digest))
        if len(matches) == 20:
            break
    found = []
    for item in (matches + possible)[:20]:
        if cancelled():
            return []
        try:
            if file_signature(item.path) != item.signature:
                continue
            picture = thumbnail(item.path, (300, 240)).image
            if picture is not None and file_signature(item.path) == item.signature:
                found.append((item, picture))
        except OSError:
            continue
    return found


def connect(store, item):
    """Run only under the account and output guards, after explicit comparison."""
    path, identity = item.path, item.identity
    record = (item.original[0][0], *identity)
    where = " WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?"
    with store._db:
        store._db.execute("BEGIN IMMEDIATE")
        if (_source(store, identity) != item.original or not _allowed(store, path)
                or file_signature(path) != item.signature
                or (item.digest and compute_file_hash(path) != item.digest)
                or any(not store._confirmed_missing(row[1] or row[2]) for row in item.original)):
            raise HistoryError(_CHANGED)
        store._db.execute(
            "UPDATE media SET path=?,filename=?,filesize=?,last_path='',missing_since='',updated_at=?" + where,
            (str(path), path.name, item.signature[2], _now(), *record))
        store._leave_moved_records(dict(folder_mode=record[0], tweet_id=identity[0], num=identity[1],
                                        media_type=identity[2], path=str(path)))
        for mode, *_ in item.original:
            for table in ("image_hashes", "ai_unreadable"):
                store._db.execute("DELETE FROM " + table + where, (mode, *identity))
        if file_signature(path) != item.signature:
            raise HistoryError(_CHANGED)
