"""Rules for records that travel between this PC and a phone.

A record made on another device names its files in that device's notation:
drive paths on the PC, POSIX paths on a phone.  These helpers compare and
translate such names as plain strings and never through ``os.path``, so the
shared engine behaves the same on both devices.  ``os.path`` stays for this
device's own files.
"""

from __future__ import annotations

import os
import sqlite3
import string
from contextlib import closing
from pathlib import Path

STYLES = ("windows", "posix")
# What only describes one device's own copies of the files: duplicate groups,
# AI readings and files it could not read. Each device works these out from
# its own files, so they neither leave nor enter a device.
THIS_DEVICE_ONLY = ("image_hashes", "ai_embeddings", "ai_unreadable")
# Deletions that finished. One still pending, failed or cancelled would be
# settled on the other device as if it had happened there.
FINISHED_DELETIONS = ("recycled", "interrupted")
# Characters a Windows file name cannot hold; a phone name with one of them
# would split into new parts (or name a drive) once written here.
_WINDOWS_FORBIDDEN = set('\\/:*?"<>|') | {chr(code) for code in range(32)}


def local_style() -> str:
    """The notation this device writes its own file locations in."""
    return "windows" if os.name == "nt" else "posix"


def _check_style(style: str) -> None:
    if style not in STYLES:
        raise ValueError(f"unknown path style: {style!r}")


def _split(raw: str, style: str, *, folder: bool = False) -> tuple[str, list[str]] | None:
    """Split an absolute location into its root and parts.

    Gives None for anything this rule will not follow: a relative or empty
    location, a network share, an empty part, and any ``.`` or ``..`` part.
    A folder may end with one separator (``D:\\`` is a drive's top).
    """
    _check_style(style)
    if not isinstance(raw, str) or not raw:
        return None
    if style == "windows":
        text = raw.replace("/", "\\")
        if text.startswith("\\\\") or len(text) < 3:
            return None
        if text[0] not in string.ascii_letters or text[1] != ":" or text[2] != "\\":
            return None
        root, rest = text[:2], text[3:]
        separator = "\\"
    else:
        if not raw.startswith("/"):
            return None
        root, rest = "", raw[1:]
        separator = "/"
    if folder:
        rest = rest.rstrip(separator) if rest.strip(separator) else ""
    parts = rest.split(separator) if rest else []
    if any(part in ("", ".", "..") for part in parts):
        return None
    return root, parts


def _same_part(first: str, second: str, style: str) -> bool:
    if style == "windows":
        return first.casefold() == second.casefold()
    return first == second


def _holds(part: str, style: str) -> bool:
    """Whether a file system in this style can hold the part as one name."""
    if style == "windows":
        return bool(part.strip(". ")) and not (_WINDOWS_FORBIDDEN & set(part))
    return part not in ("", ".", "..") and "/" not in part and "\x00" not in part


def same_path(first: str, second: str, style: str) -> bool:
    """Whether two locations in one notation name the same file."""
    one, two = _split(first, style), _split(second, style)
    if one is None or two is None or len(one[1]) != len(two[1]):
        return False
    return (_same_part(one[0], two[0], style)
            and all(_same_part(a, b, style) for a, b in zip(one[1], two[1])))


def repoint_path(raw: str, *, source_output: str, source_style: str,
                 local_output: str, local_style: str) -> str:
    """Move a location under another device's save folder to this one's.

    The part below ``source_output`` is kept, case and all, and joined under
    ``local_output`` in ``local_style``.  Anything outside the save folder,
    the save folder itself, and names this device cannot hold give ``''``.
    """
    _check_style(local_style)
    source = _split(source_output, source_style, folder=True)
    location = _split(raw, source_style)
    target = _split(local_output, local_style, folder=True)
    if source is None or location is None or target is None:
        return ""
    (source_root, source_parts), (root, parts) = source, location
    if len(parts) <= len(source_parts) or not _same_part(root, source_root, source_style):
        return ""
    if not all(_same_part(a, b, source_style) for a, b in zip(parts, source_parts)):
        return ""
    below = parts[len(source_parts):]
    if not all(_holds(part, local_style) for part in below):
        return ""
    target_root, target_parts = target
    if local_style == "windows":
        return target_root + "\\" + "\\".join(target_parts + below)
    return "/" + "/".join(target_parts + below)


def _tables(db: sqlite3.Connection) -> set[str]:
    return {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def prepare_incoming_history(path: Path, manifest: dict, local_output: str, local_style: str) -> None:
    """Make another device's history copy, unpacked here, safe to merge.

    Triggers and shared root approvals go first (``_sanitize_shared_history``),
    before any change could fire a trigger. Then what only the sender can use
    is left out, and records of files the sender still has are moved under
    this device's save folder. Records of removed files keep the sender's
    notation: this device's restore rules never take such a location for one
    of its own files, while the gallery still matches it to its deletion.
    """
    from .storage import _sanitize_shared_history

    _sanitize_shared_history(path)
    where = dict(source_output=manifest["output_dir"], source_style=manifest["path_style"],
                 local_output=local_output, local_style=local_style)
    with closing(sqlite3.connect(path, timeout=1)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        tables = _tables(db)
        with db:
            for name in THIS_DEVICE_ONLY:
                if name in tables:
                    db.execute(f"DELETE FROM {name}")
            if "deletion_items" in tables:
                db.execute("DELETE FROM deletion_items WHERE status NOT IN (?,?)", FINISHED_DELETIONS)
                db.execute("UPDATE deletion_items SET recycle_path='' WHERE recycle_path!=''")
            if "media" in tables:
                last = "last_path" in _columns(db, "media")
                rows = db.execute("SELECT rowid,path" + (",last_path" if last else "")
                                  + " FROM media WHERE path!=''").fetchall()
                for row in rows:
                    moved = repoint_path(row[1], **where)
                    if last:
                        earlier = repoint_path(row[2], **where) if row[2] else ""
                        db.execute("UPDATE media SET path=?,last_path=? WHERE rowid=?", (moved, earlier, row[0]))
                    else:
                        db.execute("UPDATE media SET path=? WHERE rowid=?", (moved, row[0]))


def apply_incoming_deletions(target: sqlite3.Connection, incoming: sqlite3.Connection, manifest: dict,
                             local_output: str, local_style: str) -> set[tuple[str, int, str]]:
    """Mark this device's records of files the sender deleted, as a delete here would.

    Runs in the caller's transaction right after the merge, with ``incoming``
    the prepared copy. A deletion counts only when the sender's own records
    show it (no file, the deleted place as the last one): a delete cut short
    while the file stayed changed nothing there. A record saved here after
    the deletion stays. The last place keeps the sender's notation, so the
    rules for a file put back from the Recycle Bin never take the copy the
    sync app has not removed yet for a restored one. Returns the media whose
    file is still here.
    """
    _check_style(local_style)
    source_output, source_style = manifest["output_dir"], manifest["path_style"]
    tables = _tables(target)
    still_here = set()
    deletions = incoming.execute(
        "SELECT tweet_id,num,media_type,path,finished_at FROM deletion_items "
        "WHERE status IN (?,?) AND COALESCE(finished_at,'')!='' ORDER BY finished_at,id",
        FINISHED_DELETIONS).fetchall()
    # The sender's removed files, read once; a lookup for each deletion read
    # the whole table every time.
    removed = {}
    for tweet, number, kind, last in incoming.execute(
            "SELECT tweet_id,num,media_type,last_path FROM media WHERE path='' AND last_path!=''"):
        removed.setdefault((tweet, number, kind), []).append(last)
    # Naming the layouts present lets SQLite use the primary key for each lookup here.
    modes = [mode for (mode,) in target.execute("SELECT DISTINCT folder_mode FROM media")]
    present = ("SELECT folder_mode,path,updated_at FROM media WHERE folder_mode IN (" + ",".join("?" * len(modes))
               + ") AND tweet_id=? AND num=? AND media_type=? AND path!=''")
    for tweet, number, kind, sent, finished in deletions:
        local = repoint_path(sent, source_output=source_output, source_style=source_style,
                             local_output=local_output, local_style=local_style)
        if not local:
            continue
        if not any(same_path(last, sent, source_style) for last in removed.get((tweet, number, kind), ())):
            continue
        for mode, path, updated in target.execute(present, (*modes, tweet, number, kind)).fetchall():
            if updated > finished or not same_path(path, local, local_style):
                continue
            target.execute(
                "UPDATE media SET path='',filesize=NULL,last_path=?,missing_since=?,updated_at=? "
                "WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND path=?",
                (sent, finished, finished, mode, tweet, number, kind, path))
            for table in ("image_hashes", "ai_unreadable"):
                if table in tables:
                    target.execute(f"DELETE FROM {table} WHERE folder_mode=? AND tweet_id=? AND num=? "
                                   "AND media_type=?", (mode, tweet, number, kind))
            if os.path.isfile(local):
                still_here.add((tweet, number, kind))
    return still_here


def entry_identity(entry: str):
    """The media a downloaded-list line stands for, as (tweet, number, type) when it can tell."""
    from .history import _ENTRY
    match = _ENTRY.fullmatch(entry) if isinstance(entry, str) else None
    if match is None or not 1 <= int(match[3]) <= 10000:
        return "entry", entry
    return match[1], int(match[3]), "animated_gif" if match[2] in {"gif", "animated_gif"} else match[2] or "photo"


def settle_decisions(store, *, before: dict, incoming: dict, added_entries: set, still_present: set,
                     saved_there: dict | None = None) -> None:
    """Make the merged downloaded lists follow each media's later decision (design 7.5).

    ``before`` and ``incoming`` map (tweet, number, type) to (ignored, decided
    at): this device's decisions before the merge and the sender's. The merge
    kept the later one; at the same time, keeping the media out wins. A media
    whose decision is now to download again, changed by this merge or met again
    through a line the merge added to a downloaded list, leaves the lists when
    no file of it is here, so the union of the lists cannot undo the choice.
    ``saved_there`` maps media to the latest time the sender recorded a file of
    it: a decision older than that was acted on there, and the file comes here
    with the sync, so fetching it again would make a second copy. A decision
    made by a delete with the switch off frees the media only on the device
    that made the delete (the owner's choice), as that delete did there: the
    lines go, and only a save checking the whole list fetches it again. On
    the other device the media stays out through its downloaded lists.
    """
    db = store._db
    saved_there = saved_there or {}
    with db:
        for identity, (ignored, stamp) in incoming.items():
            mine = before.get(identity)
            if mine is not None and mine[1] == stamp and bool(mine[0]) != bool(ignored):
                db.execute("UPDATE missing_choices SET ignored=1 WHERE tweet_id=? AND num=? AND media_type=? "
                           "AND updated_at=? AND ignored=0", (*identity, stamp))
    after = {(tweet, number, kind): (ignored, stamp) for tweet, number, kind, ignored, stamp in
             db.execute("SELECT tweet_id,num,media_type,ignored,updated_at FROM missing_choices")}
    won = {identity for identity, decision in after.items() if not decision[0] and before.get(identity) != decision}
    won |= {identity for identity in map(entry_identity, added_entries)
            if identity in after and not after[identity][0]}
    free = []
    for identity in sorted(won):
        if identity in still_present or saved_there.get(identity, "") > after[identity][1]:
            continue
        places = [path for (path,) in db.execute(
            "SELECT path FROM media WHERE tweet_id=? AND num=? AND media_type=? AND path!=''", identity)]
        if not any(os.path.isfile(path) for path in places):
            free.append(identity)
    # A delete's choice carries its finish time; a release's is a moment of its own.
    deleted = {(tweet, stamp) for tweet, stamp in db.execute(
        "SELECT tweet_id,finished_at FROM deletion_items WHERE status IN (?,?) AND keep_deleted=0",
        FINISHED_DELETIONS)}
    by_delete = [identity for identity in free if (identity[0], after[identity][1]) in deleted]
    # This device's own delete is a decision it had before the merge, met
    # again through a line the merge added; one the merge brought was made
    # on the other device.
    own = [identity for identity in by_delete if before.get(identity) == after[identity]]
    store.allow_download_again([identity for identity in free if identity not in by_delete])
    store.allow_download_again(own, meet_in_quick_save=False)
    store.keep_out_of_downloads([identity for identity in by_delete if identity not in own])


def in_other_notation(raw: str, style: str) -> bool:
    """An absolute place written the way the other kind of device writes it."""
    _check_style(style)
    if not isinstance(raw, str):
        return False
    if style == "windows":
        return raw.startswith("/")
    return raw.startswith("\\\\") or (len(raw) >= 3 and raw[0] in string.ascii_letters
                                      and raw[1] == ":" and raw[2] in "\\/")
