"""Records this device hands another device through the synced save folder.

‘기록 내보내기’ writes one visible file at the top of the save folder,
``LuvBox 기록 (<device>, @<account>).luvrec``: a zip whose first member,
``manifest.json``, describes the sender, followed by copies of the account's
record databases. A sync app carries it to the other device, whose
‘기록 가져오기’ (or its next save) merges it, so neither device downloads again
what the other saved or threw away.

Media files are only ever looked at here: never moved, removed or changed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
import zipfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .history import _ARCHIVES, _MODES, HistoryStore
from .protection import AccountGuard
from .record_share_rules import (FINISHED_DELETIONS, STYLES, THIS_DEVICE_ONLY, apply_incoming_deletions,
                                 entry_identity, local_style, prepare_incoming_history, settle_decisions)
from .storage import (MigrationError, OutputGuard, StoragePaths, _backup_database, _linked, _merge_database,
                      _valid_roots, missing_media_help, prepare_storage, publish_snapshot, records_root,
                      resolve_storage, saved_media_missing)
from .user_errors import UserRuntimeError, UserValueError

FORMAT = 1
SUFFIX = ".luvrec"
DEVICES = ("PC", "휴대폰")
MANIFEST = "manifest.json"
HISTORY = ".luvbox-history.sqlite3"

EXPORTED = {
    "PC": "저장 폴더에 휴대폰으로 보낼 기록을 만들었습니다. "
          "휴대폰에 이 파일이 오면 휴대폰에서 ‘기록 가져오기’를 눌러 주세요.",
    "휴대폰": "PC로 보낼 기록을 저장 폴더에 만들었습니다. "
            "PC에 이 파일이 오면 PC에서 ‘기록 가져오기’를 눌러 주세요.",
}
NO_RECORDS = "이 저장 폴더에는 아직 저장 기록이 없습니다. 먼저 저장을 한 번 해 주세요."
LOCKED = "다른 프로그램이 기록 파일을 쓰고 있어 바꾸지 못했습니다. 잠시 뒤 다시 눌러 주세요."
NONE_FOUND = ("저장 폴더에 다른 기기에서 내보낸 기록이 없습니다. "
              "다른 기기에서 ‘기록 내보내기’를 누르고, 그 파일이 이 기기에 온 뒤 다시 눌러 주세요.")
NEWER = "새 버전의 LuvBox가 만든 기록입니다. 이 앱을 업데이트해 주세요."
DAMAGED = "기록 파일을 아직 다 받지 못했거나 손상되었습니다. 동기화가 끝난 뒤 다시 눌러 주세요."
LAYOUT = ("보낸 기기의 ‘폴더 구성’이 이 기기와 달라, 그 기기가 받은 것을 이 기기가 다시 받을 수 있습니다. "
          "두 기기의 ‘폴더 구성’을 같게 맞춰 주세요.")
MERGED = "{device} 기록을 합쳤습니다. 새로 알게 된 미디어 {count:,}개."
ALREADY = "{device} 기록이 이미 모두 들어와 있습니다."
UNREADABLE = "기록 파일을 지금 읽지 못했습니다. 잠시 뒤 다시 눌러 주세요."
REFUSALS = {"newer": NEWER, "damaged": DAMAGED, "unreadable": UNREADABLE}
# What a save says when it starts and cannot take in a record file; the
# save goes on without it.
SAVE_DAMAGED = ("{device}에서 온 기록 파일을 아직 다 받지 못했거나 손상되어 이번 저장에는 합치지 않았습니다. "
                "동기화가 끝난 뒤 ‘기록 가져오기’를 눌러 주세요.")
SAVE_NEWER = "{device}에서 온 기록은 새 버전의 LuvBox가 만들어 이번 저장에는 합치지 않았습니다. 이 앱을 업데이트해 주세요."
SAVE_UNREADABLE = ("{device}에서 온 기록 파일을 지금 읽지 못해 이번 저장에는 합치지 않았습니다. "
                   "다음 저장 때 다시 시도합니다.")
SAVE_REFUSALS = {"newer": SAVE_NEWER, "damaged": SAVE_DAMAGED, "unreadable": SAVE_UNREADABLE}
_UNKNOWN_CHOICE = "기록을 주고받지 못했습니다. 설정을 확인해 주세요."

_DEVICE_ID = "device-id"
_DEVICE_ID_SHAPE = re.compile(r"[0-9a-f]{32}")
_MEMORY_KEY = "record_share"
_REPLACE_TRIES = 4
_REPLACE_WAIT = 0.2
_MANIFEST_LIMIT = 64 * 1024
_CONTENT_LIMIT = 4 * 1024 ** 3
_RECORD_STATE = ("path", "last_path", "status")


@dataclass(frozen=True)
class ShareResult:
    """What one look at the save folder took in.

    ``refused`` holds (sending device, ``"damaged"`` or ``"newer"``) for each
    file left out; the caller picks the words.
    """
    imported: int = 0
    new_media: int = 0
    lines: tuple[str, ...] = ()
    refused: tuple[tuple[str, str], ...] = ()


class _Refused(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def record_file_name(device: str, account: str) -> str:
    """The record file a device writes for one account (``account`` as ``resolve_storage`` gives it)."""
    return f"LuvBox 기록 ({device}, @{account}){SUFFIX}"


def device_id() -> str:
    """This device's mark in the records it sends: made once, kept with its records."""
    path = records_root() / _DEVICE_ID
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        value = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        value = None
    except (OSError, UnicodeError):
        value = ""
    if value is not None and _DEVICE_ID_SHAPE.fullmatch(value):
        return value
    fresh = uuid.uuid4().hex
    if value is None:
        # First use: publish the whole value at once, and keep one written
        # meanwhile by another LuvBox process (a scheduled save).
        staged = path.with_name(f".{_DEVICE_ID}.{fresh[:8]}")
        staged.write_text(fresh, encoding="ascii")
        try:
            os.link(staged, path)
        except FileExistsError:
            return device_id()
        except OSError:
            try:
                with open(path, "x", encoding="ascii") as file:
                    file.write(fresh)
            except FileExistsError:
                return device_id()
        finally:
            staged.unlink(missing_ok=True)
        return fresh
    staged = path.with_name(f".{_DEVICE_ID}.{fresh[:8]}")
    staged.write_text(fresh, encoding="ascii")
    os.replace(staged, path)
    return fresh


def export_records(account: str, output_dir: str | Path, *, separate_accounts: bool = False,
                   folder_mode: str = "flat", device: str = "PC") -> dict:
    """Write this device's records for the other device into the save folder.

    Holds the locks a save holds, so no save writes these records meanwhile.
    """
    if device not in DEVICES or folder_mode not in _MODES:
        raise UserValueError(_UNKNOWN_CHOICE)
    paths = resolve_storage(output_dir, account, separate_accounts)
    account_guard = AccountGuard(paths.account, sleep=lambda *_: None)
    account_guard.acquire(respect_cooldown=False)
    try:
        output_guard = OutputGuard(paths.output_dir)
        output_guard.acquire()
        try:
            destination = _export(paths, folder_mode, device)
        finally:
            output_guard.close()
    finally:
        account_guard.close()
    return {"message": EXPORTED[device], "path": str(destination)}


def _export(paths: StoragePaths, folder_mode: str, device: str) -> Path:
    if saved_media_missing(paths) or not paths.output_dir.is_dir():
        raise UserValueError(missing_media_help(paths))
    prepare_storage(paths, protected=True, create_media=False)
    if not (paths.record_dir / HISTORY).is_file():
        raise UserValueError(NO_RECORDS)
    records_root().mkdir(parents=True, exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix=".share-", dir=records_root()))
    try:
        copies = {}
        for name in (HISTORY, *_ARCHIVES.values()):
            source = paths.record_dir / name
            if source.is_file():
                copies[name] = workspace / name
                _backup_database(source, copies[name])
        _keep_what_travels(copies[HISTORY])
        manifest = {
            "format": FORMAT, "device": device, "device_id": device_id(), "account": paths.account,
            "folder_mode": folder_mode, "separate_accounts": paths.separate_accounts,
            "output_dir": str(paths.output_dir), "media_dir": str(paths.media_dir),
            "path_style": local_style(), "made_at": datetime.now(timezone.utc).isoformat(),
            "app_version": __version__,
        }
        destination = paths.output_dir / record_file_name(device, paths.account)
        _write_package(destination, manifest, copies)
        return destination
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def _keep_what_travels(history: Path) -> None:
    """Leave out what only this device can use, from a private copy."""
    with closing(sqlite3.connect(history, timeout=1)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        with db:
            for name in THIS_DEVICE_ONLY:
                if name in tables:
                    db.execute(f"DELETE FROM {name}")
            if "deletion_items" in tables:
                db.execute("DELETE FROM deletion_items WHERE status NOT IN (?,?)", FINISHED_DELETIONS)
            if "catalog_meta" in tables:
                db.execute("DELETE FROM catalog_meta WHERE key=?", (_MEMORY_KEY,))
        db.execute("VACUUM")


def _write_package(destination: Path, manifest: dict, copies: dict[str, Path]) -> None:
    """Write the record file beside its final name, then put it in place at once.

    A sync app can hold the old file open for a moment; a few short retries
    cover that. The old file stays whole when the swap never succeeds.
    """
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex[:8]}.partial")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as package:
            package.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
            for name, path in copies.items():
                package.write(path, name)
        for attempt in range(_REPLACE_TRIES):
            try:
                os.replace(temporary, destination)
                return
            except PermissionError as error:
                if attempt == _REPLACE_TRIES - 1:
                    raise UserRuntimeError(LOCKED) from error
                time.sleep(_REPLACE_WAIT)
    finally:
        temporary.unlink(missing_ok=True)


# ‘기록 가져오기’ and the save's own look at the save folder.


def import_records(account: str, output_dir: str | Path, *, separate_accounts: bool = False,
                   folder_mode: str = "flat", device: str = "PC") -> dict:
    """Merge every record file the other kind of device left in the save folder.

    Holds the locks a save holds. Records are made first when this folder has
    none yet, so a device can take the other's records before its first save.
    """
    if device not in DEVICES or folder_mode not in _MODES:
        raise UserValueError(_UNKNOWN_CHOICE)
    paths = resolve_storage(output_dir, account, separate_accounts)
    account_guard = AccountGuard(paths.account, sleep=lambda *_: None)
    account_guard.acquire(respect_cooldown=False)
    try:
        output_guard = OutputGuard(paths.output_dir)
        output_guard.acquire()
        try:
            if saved_media_missing(paths) or not paths.output_dir.is_dir():
                raise UserValueError(missing_media_help(paths))
            HistoryStore.for_storage(paths, protected=True, create_media=False).close()
            result = merge_shared_records(paths, device=device, folder_mode=folder_mode, only_changed=False)
            if result.imported:
                try:
                    publish_snapshot(paths)
                except (MigrationError, OSError, sqlite3.Error, ValueError):
                    pass  # the next save writes it again
        finally:
            output_guard.close()
    finally:
        account_guard.close()
    refusals = refusal_lines(result.refused)
    if not result.imported:
        raise UserValueError(" ".join(refusals) if refusals else NONE_FOUND)
    return {"message": " ".join([*refusals, *result.lines]), "imported": result.imported,
            "new_media": result.new_media}


def refusal_lines(refused, words=None) -> list[str]:
    """One line for each kind of refusal, in the order first met."""
    words = words or REFUSALS
    lines = []
    for sender, kind in refused:
        line = words[kind].format(device=sender)
        if line not in lines:
            lines.append(line)
    return lines


def merge_shared_records(paths: StoragePaths, *, device: str, folder_mode: str, only_changed: bool) -> ShareResult:
    """Merge the other kind of device's newest record file per device.

    The caller holds the account and folder locks and has made this folder's
    records. With ``only_changed`` (a save starting) a file already merged,
    or one refused before and unchanged since, is not opened again. A file
    whose contents fail is refused and remembered; one that cannot be read
    at the moment is refused and tried again. A merge that fails half way
    is undone.
    """
    if device not in DEVICES or folder_mode not in _MODES:
        raise UserValueError(_UNKNOWN_CHOICE)
    sender = DEVICES[1 - DEVICES.index(device)]
    history = paths.record_dir / HISTORY
    memory = _read_memory(history)
    remembered = _memory_value(memory)
    found = _candidates(paths, sender)
    present = {mark[0] for _, mark in found}
    refused_before = {mark for mark in memory["refused"] if mark[0] in present}
    refused_now = set()
    refusals = []
    chosen = {}

    def refuse(mark, error):
        """A failure of the moment is tried again at the next save; a file whose contents fail is remembered."""
        if _of_the_moment(error):
            refusals.append((sender, "unreadable"))
        else:
            refusals.append((sender, "damaged"))
            refused_now.add(mark)

    for path, mark in found:
        if only_changed and mark in refused_before:
            refused_now.add(mark)
            continue
        try:
            with zipfile.ZipFile(path) as package:
                manifest = _read_manifest(package)
        except _Refused as refusal:
            refusals.append((sender, refusal.kind))
            refused_now.add(mark)
            continue
        except Exception as error:
            refuse(mark, error)
            continue
        if not _is_target(manifest, paths.account, sender):
            continue
        made = datetime.fromisoformat(manifest["made_at"])
        current = chosen.get(manifest["device_id"])
        if current is None or made > current[0]:
            chosen[manifest["device_id"]] = (made, path, mark, manifest)
    lines, imported, new_media, backed_up = [], 0, 0, False
    for ident, (_, path, mark, manifest) in sorted(chosen.items()):
        if only_changed and memory["imported"].get(ident) == manifest["made_at"]:
            continue
        records_root().mkdir(parents=True, exist_ok=True)
        workspace = Path(tempfile.mkdtemp(prefix=".share-", dir=records_root()))
        try:
            try:
                checked = _take(path, manifest, workspace)
                prepare_incoming_history(checked[HISTORY], manifest, str(paths.output_dir), local_style())
            except _Refused as refusal:
                refusals.append((sender, refusal.kind))
                refused_now.add(mark)
                continue
            except Exception as error:
                refuse(mark, error)
                continue
            kept = {}
            try:
                kept = _keep_copies(paths, workspace)
                before = _knowledge(paths, folder_mode)
                decided, listed = _decisions(history), _all_entries(paths)
                sent, saved_there = _decisions(checked[HISTORY]), _saved_places(checked[HISTORY])
                if not backed_up:
                    from .recovery import backup_catalog
                    backup_catalog(paths.record_dir, paths.account)
                    backed_up = True
                _merge_into(paths, checked)
                still_here = _apply_rules(paths, checked[HISTORY], manifest)
                with closing(_open_store(paths)) as store:
                    settle_decisions(store, before=decided, incoming=sent,
                                     added_entries=_all_entries(paths) - listed,
                                     still_present=still_here, saved_there=saved_there)
                after = _knowledge(paths, folder_mode)
            except Exception as error:
                # Whatever a file holds, it never stops a save (design 7.7)
                # and leaves this device's records as they were.
                _put_back(kept)
                refuse(mark, error)
                continue
            count = _new_media(before, after)
            memory["imported"][ident] = manifest["made_at"]
            memory["runs"] |= after["runs"] - before["runs"]
            lines.append((MERGED if count else ALREADY).format(device=sender, count=count))
            if manifest["folder_mode"] != folder_mode:
                lines.append(LAYOUT)
            imported += 1
            new_media += count
        finally:
            shutil.rmtree(workspace, ignore_errors=True)
    memory["refused"] = refused_now
    if _memory_value(memory) != remembered:
        _write_memory(history, memory)
    return ShareResult(imported, new_media, tuple(lines), tuple(refusals))


# SQLite's codes for a file busy, locked, read-only or out of reach, or for
# memory or disk space running out: the moment, not what a file holds.
_PASSING_CODES = frozenset({5, 6, 7, 8, 9, 10, 13, 14, 15})


def _of_the_moment(error: Exception) -> bool:
    """A failure that says nothing about the file: it is in use, or the disk is full."""
    if isinstance(error, OSError):
        return True
    if isinstance(error, sqlite3.OperationalError):
        code = getattr(error, "sqlite_errorcode", None)   # none on LuvBox's own time limits
        return code is None or code & 0xFF in _PASSING_CODES
    return False


def _keep_copies(paths: StoragePaths, folder: Path) -> dict[Path, Path | None]:
    """This device's record files as they are, to put back if a merge fails half way.

    The merge commits in several steps and may make a downloaded list, so
    only whole copies taken before it can undo it. Each is one consistent
    copy; the caller holds the locks that keep other writers away.
    """
    kept = {}
    for name in (HISTORY, *_ARCHIVES.values()):
        live = paths.record_dir / name
        copy = folder / ("kept" + name) if live.is_file() else None
        if copy is not None:
            with closing(sqlite3.connect(live.as_uri() + "?mode=ro", uri=True, timeout=5)) as source, \
                    closing(sqlite3.connect(copy)) as target:
                source.backup(target)
        kept[live] = copy
    return kept


def _put_back(kept: dict[Path, Path | None]) -> None:
    """Every record file as it was before the merge, each in one step; a list it made goes."""
    for live, copy in kept.items():
        if copy is None:
            live.unlink(missing_ok=True)
            continue
        with closing(sqlite3.connect(copy)) as source, closing(sqlite3.connect(live, timeout=5)) as target:
            source.backup(target)


def foreign_runs(paths: StoragePaths) -> set[tuple[str, str]]:
    """Saves (folder layout, start) that came from another kind of device."""
    history = paths.record_dir / HISTORY
    if _linked(history) or not history.is_file():
        return set()
    return set(_read_memory(history)["runs"])


def _candidates(paths: StoragePaths, sender: str) -> list[tuple[Path, tuple[str, int, int]]]:
    """Record files the sender kind of device wrote for this account, by name only."""
    prefix = f"LuvBox 기록 ({sender}, @{paths.account})".casefold()
    found = []
    try:
        entries = list(os.scandir(paths.output_dir))
    except OSError:
        return []
    for entry in entries:
        name = entry.name.casefold()
        if not name.startswith(prefix) or not name.endswith(SUFFIX):
            continue
        path = Path(entry.path)
        try:
            if _linked(path) or not entry.is_file(follow_symlinks=False):
                continue
            status = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        found.append((path, (entry.name, status.st_size, status.st_mtime_ns)))
    return sorted(found)


def _read_manifest(package: zipfile.ZipFile) -> dict:
    names = [info.filename for info in package.infolist()]
    if names.count(MANIFEST) != 1:
        raise _Refused("damaged")
    with package.open(MANIFEST) as source:
        raw = source.read(_MANIFEST_LIMIT + 1)
    if len(raw) > _MANIFEST_LIMIT:
        raise _Refused("damaged")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        raise _Refused("damaged") from None
    if not isinstance(manifest, dict):
        raise _Refused("damaged")
    version = manifest.get("format")
    if type(version) is int and version > FORMAT:
        raise _Refused("newer")
    if not _valid_manifest(manifest):
        raise _Refused("damaged")
    return manifest


def _valid_manifest(manifest: dict) -> bool:
    try:
        made = datetime.fromisoformat(manifest["made_at"])
    except (KeyError, TypeError, ValueError):
        return False
    text = lambda key: isinstance(manifest.get(key), str) and bool(manifest[key])
    return (type(manifest.get("format")) is int and manifest["format"] >= 1
            and manifest.get("device") in DEVICES
            and text("device_id") and bool(_DEVICE_ID_SHAPE.fullmatch(manifest["device_id"]))
            and text("account") and manifest.get("folder_mode") in _MODES
            and type(manifest.get("separate_accounts")) is bool
            and text("output_dir") and manifest.get("path_style") in STYLES
            and made.utcoffset() is not None)


def _is_target(manifest: dict, account: str, sender: str) -> bool:
    """For this account, from the other kind of device, with locations in the other notation."""
    return (manifest["account"].casefold() == account.casefold() and manifest["device"] == sender
            and manifest["path_style"] != local_style())


def _take(path: Path, manifest: dict, workspace: Path) -> dict[str, Path]:
    """Unpack the records, by fixed names only, and check each copy whole."""
    wanted = {HISTORY, *_ARCHIVES.values()}
    with zipfile.ZipFile(path) as package:
        if _read_manifest(package) != manifest:
            raise _Refused("damaged")  # replaced meanwhile by the sync app
        infos = [info for info in package.infolist() if info.filename in wanted]
        names = [info.filename for info in infos]
        if len(names) != len(set(names)) or HISTORY not in names:
            raise _Refused("damaged")
        total, unpacked = 0, {}
        for number, info in enumerate(infos):
            if info.is_dir():
                raise _Refused("damaged")
            destination = workspace / f"incoming-{number}.sqlite3"
            with package.open(info) as source, open(destination, "xb") as copy:
                while chunk := source.read(1 << 20):
                    total += len(chunk)
                    if total > _CONTENT_LIMIT:
                        raise _Refused("damaged")
                    copy.write(chunk)
            unpacked[info.filename] = destination
    checked = {}
    for name, raw in unpacked.items():
        destination = workspace / f"checked-{raw.name}"
        _backup_database(raw, destination)
        if name != HISTORY:
            with closing(sqlite3.connect(destination.as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                if [row[1] for row in db.execute("PRAGMA table_info(archive)")] != ["entry"]:
                    raise _Refused("damaged")
        checked[name] = destination
    return checked


def _merge_into(paths: StoragePaths, checked: dict[str, Path]) -> None:
    history = paths.record_dir / HISTORY
    with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        allowed = [paths.output_dir, *_valid_roots(db, paths.output_dir)]
    _merge_database(HISTORY, history, checked[HISTORY], allowed_roots=allowed)
    for name in _ARCHIVES.values():
        if name not in checked:
            continue
        local = paths.record_dir / name
        if not local.is_file():
            # A fresh list of this device's own making, never the sender's file.
            with closing(sqlite3.connect(local)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS archive (entry TEXT PRIMARY KEY) WITHOUT ROWID")
        _merge_database(name, local, checked[name])


def _apply_rules(paths: StoragePaths, incoming_history: Path, manifest: dict) -> set:
    """What the merge alone cannot settle, in one transaction on this device's records."""
    history = paths.record_dir / HISTORY
    with closing(sqlite3.connect(history, timeout=5)) as target, \
            closing(sqlite3.connect(incoming_history.as_uri() + "?mode=ro", uri=True)) as incoming:
        target.execute("PRAGMA trusted_schema=OFF")
        incoming.execute("PRAGMA trusted_schema=OFF")
        with target:
            return apply_incoming_deletions(target, incoming, manifest, str(paths.output_dir), local_style())


def _open_store(paths: StoragePaths) -> HistoryStore:
    return HistoryStore(paths.record_dir, media_dir=paths.media_dir, output_dir=paths.output_dir,
                        legacy_dir=paths.legacy_dir)


def _decisions(history: Path) -> dict:
    """(tweet, number, type) to (ignored, decided at), in one device's records."""
    with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='missing_choices'").fetchone():
            return {}
        return {(tweet, number, kind): (ignored, stamp) for tweet, number, kind, ignored, stamp in
                db.execute("SELECT tweet_id,num,media_type,ignored,updated_at FROM missing_choices")}


def _saved_places(history: Path) -> dict:
    """(tweet, number, type) to the latest time the sender recorded a file of it in the save folder."""
    with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        return {(tweet, number, kind): stamp for tweet, number, kind, stamp in db.execute(
            "SELECT tweet_id,num,media_type,MAX(updated_at) FROM media WHERE path!='' "
            "GROUP BY tweet_id,num,media_type")}


def _all_entries(paths: StoragePaths) -> set[str]:
    return set().union(*(_archive_entries(paths.record_dir / name) for name in _ARCHIVES.values()))


def _knowledge(paths: StoragePaths, folder_mode: str) -> dict:
    """What this device knows in its current layout, compared before and after one merge.

    A record is compared by where its file is, its removal mark and its
    status only: the same media saved on two devices always differs in times
    and sizes, and that is nothing new to the person.
    """
    history = paths.record_dir / HISTORY
    media, choices, runs = {}, {}, set()
    with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "media" in tables:
            columns = {row[1] for row in db.execute("PRAGMA table_info(media)")}
            state = ",".join(column for column in _RECORD_STATE if column in columns)
            for row in db.execute(f"SELECT tweet_id,num,media_type,{state} FROM media WHERE folder_mode=?",
                                  (folder_mode,)):
                media[row[:3]] = row[3:]
        if "missing_choices" in tables:
            choices = {(tweet, number, kind): ignored for tweet, number, kind, ignored in
                       db.execute("SELECT tweet_id,num,media_type,ignored FROM missing_choices")}
        if "runs" in tables:
            runs = set(db.execute("SELECT folder_mode,started_at FROM runs"))
    entries = _archive_entries(paths.record_dir / _ARCHIVES[folder_mode])
    return {"media": media, "choices": choices, "runs": runs, "entries": entries}


def _archive_entries(path: Path) -> set[str]:
    if _linked(path) or not path.is_file():
        return set()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive'").fetchone():
            return set()
        return {entry for (entry,) in db.execute("SELECT entry FROM archive")}


def _new_media(before: dict, after: dict) -> int:
    """Media this device learned of in its current layout: a new downloaded-list
    line, a record that is new or changed, or a decision that changed."""
    learned = {entry_identity(entry) for entry in after["entries"] - before["entries"]}
    learned |= {key for key, state in after["media"].items() if before["media"].get(key) != state}
    learned |= {key for key, ignored in after["choices"].items() if before["choices"].get(key) != ignored}
    return len(learned)


def _read_memory(history: Path) -> dict:
    """What this device remembers of other devices' files; empty when unreadable."""
    memory = {"imported": {}, "runs": set(), "refused": set()}
    try:
        with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            row = db.execute("SELECT value FROM catalog_meta WHERE key=?", (_MEMORY_KEY,)).fetchone()
        stored = json.loads(row[0]) if row else {}
    except (OSError, sqlite3.Error, ValueError, TypeError):
        stored = {}
    if not isinstance(stored, dict) or stored.get("version") != 1:
        return memory
    if isinstance(stored.get("imported"), dict):
        memory["imported"] = {key: value for key, value in stored["imported"].items()
                              if isinstance(key, str) and isinstance(value, str)}
    if isinstance(stored.get("runs"), list):
        memory["runs"] = {tuple(item) for item in stored["runs"]
                          if isinstance(item, list) and len(item) == 2 and all(isinstance(x, str) for x in item)}
    if isinstance(stored.get("refused"), list):
        memory["refused"] = {tuple(item) for item in stored["refused"]
                             if isinstance(item, list) and len(item) == 3 and isinstance(item[0], str)
                             and all(type(x) is int for x in item[1:])}
    return memory


def _memory_value(memory: dict) -> str:
    return json.dumps({"version": 1, "imported": memory["imported"],
                       "runs": sorted(list(item) for item in memory["runs"]),
                       "refused": sorted(list(item) for item in memory["refused"])},
                      ensure_ascii=False, sort_keys=True)


def _write_memory(history: Path, memory: dict) -> None:
    with closing(sqlite3.connect(history, timeout=5)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("INSERT INTO catalog_meta(key,value) VALUES (?,?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (_MEMORY_KEY, _memory_value(memory)))
