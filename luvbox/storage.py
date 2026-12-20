"""Media destinations and account-specific local records.

Media may share an output folder; authentication-independent records never do.
Legacy databases are copied with SQLite's backup API, never opened for writing.

The live record databases are on this PC (records_root), never in the media
folder: cloud-sync tools upload and download SQLite files and their WAL
sidecars at different moments, which corrupted a catalog. After changes, a
verified snapshot of each database is placed in the media folder's
.luvbox/<account> as a complete file (no WAL), so records still travel
with the folder; a PC without local records starts from that snapshot.
"""

from __future__ import annotations

import os
import re
import sqlite3
import string
import tempfile
import hashlib
import json
import shutil
import time
import uuid
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .file_mutex import replace_file
from .file_safety import is_reparse_or_link
from .user_errors import UserFacingError, UserValueError


_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}
# The sync ledger belonged to the removed "new likes only" snapshot mode. It is
# still recognized and carried along unchanged so no user file is discarded,
# but it is never created, copied from legacy folders, or merged any more.
_LEGACY_SYNC = ".luvbox-sync.sqlite3"
_DATABASES = (".luvbox-history.sqlite3", ".luvbox-archive.sqlite3",
              ".luvbox-archive.date.sqlite3", ".luvbox-archive.flat.sqlite3",
              _LEGACY_SYNC)
# Compatibility inputs stay untouched; every new database uses the LuvBox name.
_OLD_DATABASES = {name: name.replace(".luvbox-", ".xlikesaver-", 1) for name in _DATABASES}
_RECORD_FOLDERS = (".luvbox", ".xlikesaver")
# Sizes and times of the snapshot files this PC last wrote or read; a
# snapshot that differs was written elsewhere and is merged in.
_SNAPSHOT_STATE = "snapshot.json"
_PENDING_SNAPSHOT = "저장 폴더에 있던 이전 기록을 아직 합치지 못해 그대로 두었습니다. 다음 저장 때 다시 시도합니다."


@dataclass(frozen=True)
class StoragePaths:
    output_dir: Path
    media_dir: Path
    record_dir: Path
    legacy_dir: Path
    account: str
    separate_accounts: bool
    snapshot_dir: Path


class MigrationError(UserFacingError, ValueError):
    """A local relocation failed; existing records remain authoritative."""


class _DamagedDatabase(MigrationError):
    """An integrity check positively identified a damaged database."""


@dataclass(frozen=True)
class MigrationResult:
    source_dir: Path
    destination_dir: Path
    databases: int
    media_records: int
    changed: bool


def _linked(path: Path) -> bool:
    return is_reparse_or_link(path)


def _legacy_source(path: Path, output_dir: Path) -> bool:
    """Reject links at every level before inspecting a legacy database."""
    try:
        # Most candidate names do not exist. Nothing there is neither a
        # database nor a link to one, so the link walk below has nothing to
        # reject. Opening a catalog asks about dozens of such names.
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        pass
    current = path
    while current != output_dir:
        if not current.is_relative_to(output_dir) or _linked(current):
            return False
        current = current.parent
    return path.resolve().is_relative_to(output_dir) and path.is_file()


def _database_aliases(directory: Path, name: str) -> tuple[Path, ...]:
    return directory / name, directory / _OLD_DATABASES[name]


def _snapshot_source(paths: StoragePaths, name: str) -> Path | None:
    for folder in _RECORD_FOLDERS:
        directory = paths.output_dir / folder / paths.record_dir.name
        for source in _database_aliases(directory, name):
            if _legacy_source(source, paths.output_dir):
                return source
    return None


def _database_sources(paths: StoragePaths, name: str) -> tuple[Path, ...]:
    directories = [paths.record_dir]
    directories.extend(paths.output_dir / folder / paths.record_dir.name for folder in _RECORD_FOLDERS)
    directories.append(paths.legacy_dir)
    directories.extend(paths.legacy_dir / folder / paths.record_dir.name for folder in _RECORD_FOLDERS)
    return tuple(source for directory in directories for source in _database_aliases(directory, name))


def _copy_database_once(source: Path, destination: Path, *, shared_history: bool = False) -> bool:
    """Publish a SQLite backup without overwriting another process's database."""
    descriptor, filename = tempfile.mkstemp(prefix=".migrate-", suffix=".sqlite3", dir=destination.parent)
    os.close(descriptor)
    staged = Path(filename)
    try:
        _backup_database(source, staged)
        if shared_history:
            _sanitize_shared_history(staged)
        try:
            if os.name == "nt":
                staged.rename(destination)
            else:
                os.link(staged, destination)
            return True
        except FileExistsError:
            return False
    finally:
        staged.unlink(missing_ok=True)


def migrate_legacy_databases(directory: Path) -> None:
    """Read old local filenames before an empty replacement can be created."""
    directory = Path(directory)
    for name in _DATABASES:
        if name == _LEGACY_SYNC:
            continue  # Obsolete sync state is retained, never used by LuvBox.
        destination, source = _database_aliases(directory, name)
        if destination.exists():
            continue
        if _linked(source):
            raise MigrationError("이전 기록 파일이 다른 위치에 연결되어 있어 가져오지 못했습니다.")
        if source.exists():
            if not _legacy_source(source, directory):
                raise MigrationError(_MIGRATION_HELP)
            try:
                _copy_database_once(source, destination)
            except _DamagedDatabase as exc:
                # The records window offers repair only for the catalog itself.
                exc.database = name
                raise
            except sqlite3.DatabaseError as exc:
                corrupt = (getattr(exc, "sqlite_errorcode", 0) or 0) & 0xFF in {11, 26}
                if name == ".luvbox-history.sqlite3" or not corrupt:
                    raise
                # Repair rebuilds only the catalog; it cannot fix this file.
                raise _DamagedDatabase("기록 파일이 손상되어 옮기지 못했습니다. 이전 파일은 보존했습니다.") from exc


def records_root() -> Path:
    """Where live record databases are kept: this PC's application data."""
    from .protection import state_directory
    return state_directory().parent / "records"


def _output_key(output: Path) -> str:
    """A readable, unique folder name for one media folder's records."""
    name = re.sub(r"[^\w.-]+", "_", output.name).strip("._")[:40] or "root"
    if name.lower() in _RESERVED:
        name = "_" + name
    digest = hashlib.sha256(os.path.normcase(str(output)).encode("utf-8")).hexdigest()[:12]
    return f"{name}-{digest}"


def resolve_storage(output_dir: str | Path, account: str, separate_accounts: bool = False) -> StoragePaths:
    """Resolve paths without creating folders or changing existing records."""
    account = account.strip().lstrip("@").lower()
    if not re.fullmatch(r"[a-z0-9_]{1,15}", account) or type(separate_accounts) is not bool:
        raise UserValueError("X 아이디와 계정별 폴더 설정을 확인해 주세요.")
    output = Path(output_dir).expanduser().resolve()
    folder = ("_" if account in _RESERVED else "") + account
    legacy = output / folder
    snapshot = output / ".luvbox" / folder
    for record_folder in _RECORD_FOLDERS:
        for path in (output / record_folder, output / record_folder / folder):
            if _linked(path) or not path.resolve().is_relative_to(output):
                raise UserValueError("기록 폴더가 다른 위치에 연결되어 있습니다. 다른 저장 경로를 선택해 주세요.")
    if separate_accounts and (_linked(legacy) or not legacy.resolve().is_relative_to(output)):
        raise UserValueError("계정 폴더가 다른 위치에 연결되어 있습니다. 다른 저장 경로를 선택해 주세요.")
    root = records_root()
    if output.is_relative_to(root.resolve()) or root.resolve().is_relative_to(output / ".luvbox"):
        raise UserValueError("앱의 기록 폴더 안에는 저장 경로를 지정할 수 없습니다. 다른 저장 경로를 선택해 주세요.")
    record = root / _output_key(output) / folder
    for path in (root, record.parent, record):
        if _linked(path):
            raise UserValueError("이 PC의 기록 폴더가 다른 위치에 연결되어 있습니다. LuvBox 기록 폴더를 확인해 주세요.")
    return StoragePaths(output, legacy if separate_accounts else output, record, legacy,
                        account, separate_accounts, snapshot)


def prepare_storage(paths: StoragePaths, *, protected: bool = False, create_media: bool = True) -> None:
    """Create storage and copy old account records once, preserving originals.

    Browsing passes ``create_media=False``: a moved or disconnected media
    folder must not be replaced by an empty one just because records opened.
    """
    # Resolve again immediately before filesystem writes to reject junctions
    # introduced after a settings preview was rendered.
    checked = resolve_storage(paths.output_dir, paths.account, paths.separate_accounts)
    _recover_relocation(checked, protected=protected)
    if create_media:
        checked.media_dir.mkdir(parents=True, exist_ok=True)
    checked.record_dir.mkdir(parents=True, exist_ok=True)
    migrate_legacy_databases(checked.record_dir)
    for name in _DATABASES:
        destination = checked.record_dir / name
        if _linked(destination) or not destination.resolve().is_relative_to(checked.record_dir):
            raise UserValueError("기록 파일이 다른 위치에 연결되어 있습니다. 다른 저장 경로를 선택해 주세요.")
    legacy = not _linked(checked.legacy_dir) and checked.legacy_dir.resolve().is_relative_to(checked.output_dir)
    imported = {}
    for name in _DATABASES:
        if name == _LEGACY_SYNC:
            continue
        destination = checked.record_dir / name
        if destination.exists():
            continue
        # The media folder's snapshot first (records from earlier versions,
        # which kept them there live, or from another PC). Also recognize an
        # account folder previously selected as the output root; its
        # isolated ledgers can be one account level deeper.
        sources = _database_sources(checked, name)
        source = next((path for path in sources
                       if (path.parent == checked.record_dir and _legacy_source(path, checked.record_dir))
                       or (legacy or not path.is_relative_to(checked.legacy_dir))
                       and _legacy_source(path, checked.output_dir)), None)
        if source is None:
            continue
        copied = _copy_database_once(source, destination,
                                     shared_history=name == _HISTORY_DB and source.parent != checked.record_dir)
        if copied and source == _snapshot_source(checked, name):
            imported[name] = _file_state(source)
    if imported:
        state = _snapshot_state(checked)
        state.update(imported)
        _write_snapshot_state(checked, state)
    if protected:
        _merge_changed_snapshot(checked)


def saved_media_missing(paths: StoragePaths) -> bool:
    """Records were saved for this media folder, but the folder is gone.

    A folder moved or renamed in Explorer, or a drive that is not connected,
    looks exactly like every file having been deleted. Callers warn instead.
    """
    if paths.media_dir.is_dir():
        return False
    history, previous = _database_aliases(paths.record_dir, ".luvbox-history.sqlite3")
    if not history.exists() and not _linked(history):
        # This guard runs before storage preparation on the first LuvBox
        # launch. Inspect the old name without creating or migrating records.
        history = previous
    if _linked(history) or not history.is_file():
        return False
    try:
        with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            # Merged or relocated records can all belong to another account's
            # subfolder or a former output. They do not prove this media_dir
            # ever existed. If the whole output disappeared, include every
            # known location below it, including merged account subfolders.
            root = paths.media_dir if paths.output_dir.is_dir() else paths.output_dir
            columns = _columns(db, "media")
            locations = [name for name in ("path", "last_path") if name in columns]
            if not locations:
                return False
            for row in db.execute("SELECT " + ",".join(locations) + " FROM media"):
                for value in row:
                    if (isinstance(value, str) and value and Path(value).is_absolute()
                            and Path(os.path.abspath(value)).is_relative_to(root)):
                        return True
            return False
    except (OSError, sqlite3.Error, ValueError):
        return False


def missing_media_help(paths: StoragePaths) -> str:
    """Name the likely cause: a disconnected drive or a moved folder."""
    anchor = Path(paths.media_dir.anchor) if paths.media_dir.anchor else None
    if anchor is not None and not anchor.exists():
        return (f"저장 폴더가 있는 드라이브({paths.media_dir.drive or anchor})가 연결되어 있지 않습니다. "
                "외장·네트워크 드라이브를 연결한 뒤 다시 시도해 주세요.")
    return (f"저장 폴더를 찾을 수 없습니다: {paths.media_dir}\n"
            "폴더를 옮기거나 이름을 바꿨다면 저장 화면 ‘저장 위치’의 ‘폴더 선택’으로 새 위치를 골라 주세요.")


def _file_state(path: Path) -> list[int]:
    status = path.stat()
    return [status.st_size, status.st_mtime_ns]


def _snapshot_state(paths: StoragePaths) -> dict:
    location = paths.record_dir / _SNAPSHOT_STATE
    try:
        if _linked(location) or location.stat().st_size > 65536:
            return {}
        value = json.loads(location.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = value.get("files") if isinstance(value, dict) else None
    return {name: state for name, state in files.items() if name in _DATABASES and isinstance(state, list)} \
        if isinstance(files, dict) else {}


def _write_snapshot_state(paths: StoragePaths, files: dict) -> None:
    location = paths.record_dir / _SNAPSHOT_STATE
    temporary = paths.record_dir / (".snapshot-" + uuid.uuid4().hex + ".json")
    try:
        temporary.write_text(json.dumps({"version": 1, "output": str(paths.output_dir), "files": files},
                                        ensure_ascii=False), encoding="utf-8")
        replace_file(temporary, location)
    finally:
        temporary.unlink(missing_ok=True)


def _merge_changed_snapshot(paths: StoragePaths) -> set[str]:
    """Merge a snapshot that another PC wrote since this PC last saw it.

    Download records are combined; file records keep the better version.
    A damaged snapshot is skipped, never blocking a save. An unreadable or
    temporarily locked snapshot remains pending so publication cannot replace
    records that have not yet been copied into this PC's database.
    """
    state = _snapshot_state(paths)
    changed = False
    pending = set()
    elsewhere = None
    for name in _DATABASES:
        if name == _LEGACY_SYNC:
            continue
        shared, local = _snapshot_source(paths, name), paths.record_dir / name
        if not local.is_file() or shared is None:
            continue
        try:
            current = _file_state(shared)
        except OSError:
            pending.add(name)
            continue
        if state.get(name) == current:
            continue
        if elsewhere is None:
            elsewhere = _from_other_kind_of_device(paths)
        if elsewhere:
            # Seen, so the next save does not look again; that device's
            # records are not taken in.
            state[name] = current
            changed = True
            continue
        incoming = paths.record_dir.parent / (".incoming-" + uuid.uuid4().hex + ".sqlite3")
        try:
            try:
                _backup_database(shared, incoming)
            except (MigrationError, OSError, sqlite3.Error, ValueError) as error:
                damaged = isinstance(error, _DamagedDatabase) or (
                    isinstance(error, sqlite3.DatabaseError) and
                    (getattr(error, "sqlite_errorcode", 0) or 0) & 0xFF in {11, 26})
                if not damaged:
                    pending.add(name)
                    continue
                # Only a confirmed corrupt source may be replaced without a
                # merge. An access error says nothing about the source's data.
            else:
                try:
                    allowed_roots = None
                    if name == _HISTORY_DB:
                        with closing(sqlite3.connect(local.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                            db.execute("PRAGMA trusted_schema=OFF")
                            allowed_roots = [paths.output_dir, *_valid_roots(db, paths.output_dir)]
                    _merge_database(name, local, incoming, allowed_roots=allowed_roots)
                except (MigrationError, OSError, sqlite3.Error, ValueError):
                    pending.add(name)
                    continue
            state[name] = current
            changed = True
        finally:
            incoming.unlink(missing_ok=True)
    if changed:
        _write_snapshot_state(paths, state)
    return pending


def _from_other_kind_of_device(paths: StoragePaths) -> bool:
    """Whether the shared copy names its files the way the other kind of device does.

    A phone's records, merged as they are, would leave this PC records of
    files under places it cannot open. Only places of present files count:
    a removed record keeps the notation of the device that removed it, also
    in a PC's own copy that took in a phone's records (versions 1.14.0 to
    1.14.3 did). A copy that cannot be read is left to the merge, which
    knows what to do with it.
    """
    shared = _snapshot_source(paths, _HISTORY_DB)
    if shared is None:
        return False
    try:
        with closing(sqlite3.connect(shared.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            places = [path for (path,) in db.execute("SELECT path FROM media WHERE path!='' LIMIT 200")]
    except (OSError, sqlite3.Error, ValueError):
        return False
    return any(_in_other_notation(path) for path in places)


def _in_other_notation(raw) -> bool:
    """An absolute place written the way the other kind of device writes it.

    Plain string checks, never ``os.path``: the place is another system's.
    """
    if not isinstance(raw, str):
        return False
    if os.name == "nt":
        return raw.startswith("/")
    return raw.startswith("\\\\") or (len(raw) >= 3 and raw[0] in string.ascii_letters
                                      and raw[1] == ":" and raw[2] in "\\/")


def _replace_snapshot(source: Path, paths: StoragePaths, name: str, expected: list[int] | None) -> None:
    """Replace the merged shared version, retrying if a sync tool briefly holds it."""
    target = paths.snapshot_dir / name
    for attempt in range(10):
        if _linked(target):
            raise MigrationError(_MIGRATION_HELP)
        # A sync client may deliver another copy while we build the local
        # snapshot or wait for the file to unlock. Leave it for the next merge.
        shared = _snapshot_source(paths, name)
        if shared is not None and _file_state(shared) != expected:
            raise MigrationError(_PENDING_SNAPSHOT)
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.2)


def publish_snapshot(paths: StoragePaths) -> int:
    """Place verified copies of this PC's records in the media folder.

    Each database is copied with SQLite's backup API, checked, switched to a
    single-file journal and swapped in whole, so a sync tool only ever sees
    complete files. Returns how many databases were written.
    """
    checked = resolve_storage(paths.output_dir, paths.account, paths.separate_accounts)
    # A snapshot can arrive during a download, or a previous import can have
    # failed because another connection held a write lock. Merge it first; a
    # still-unreadable valid copy must not be silently overwritten.
    if _merge_changed_snapshot(checked):
        raise MigrationError(_PENDING_SNAPSHOT)
    snapshot = checked.snapshot_dir
    snapshot.mkdir(parents=True, exist_ok=True)
    if _linked(snapshot) or not snapshot.resolve().is_relative_to(checked.output_dir):
        raise MigrationError(_MIGRATION_HELP)
    state = _snapshot_state(checked)
    written = 0
    try:
        for name in _DATABASES:
            source = checked.record_dir / name
            if name == _LEGACY_SYNC or not source.is_file():
                continue
            target = snapshot / name
            if _linked(target):
                raise MigrationError(_MIGRATION_HELP)
            temporary = snapshot / (".snapshot-" + uuid.uuid4().hex + ".sqlite3")
            try:
                _backup_database(source, temporary)
                published = _file_state(temporary)
                _replace_snapshot(temporary, checked, name, state.get(name))
            finally:
                temporary.unlink(missing_ok=True)
            # Earlier versions used these as live WAL databases.
            for suffix in ("-wal", "-shm", "-journal"):
                leftover = snapshot / (name + suffix)
                if leftover.is_file() and not _linked(leftover):
                    leftover.unlink(missing_ok=True)
            state[name] = published
            written += 1
    finally:
        if written:
            _write_snapshot_state(checked, state)
    return written


OUTPUT_BUSY_HELP = "이 저장 폴더에서 다른 작업이 진행 중입니다. 예약한 자동 저장일 수 있으니 끝난 뒤 다시 시도해 주세요."
_MIGRATION_HELP = "기록을 옮기지 못했습니다. 이전 기록은 보존했습니다. 폴더 권한과 다른 실행 중인 작업을 확인해 주세요."
_HISTORY_DB = ".luvbox-history.sqlite3"


def _record_files(directory: Path) -> None:
    """Only application-owned regular database files may enter a directory swap."""
    if _linked(directory):
        raise MigrationError(_MIGRATION_HELP)
    if not directory.exists():
        return
    names = {name + suffix for name in (*_DATABASES, *_OLD_DATABASES.values())
             for suffix in ("", "-wal", "-shm", "-journal")} | {_SNAPSHOT_STATE}
    for child in directory.iterdir():
        if child.name not in names or _linked(child) or not child.is_file():
            raise MigrationError("기록 폴더에 다른 파일이 있어 자동으로 옮기지 못했습니다. 이전 기록은 보존했습니다.")


def _journal_path(paths: StoragePaths) -> Path:
    return paths.record_dir.parent / ("." + paths.record_dir.name + ".relocation.json")


def _owned_directory(parent: Path, name: str, prefix: str) -> Path:
    if not re.fullmatch(re.escape(prefix) + r"[a-f0-9]{32}", name):
        raise MigrationError(_MIGRATION_HELP)
    candidate = parent / name
    if _linked(candidate) or not candidate.resolve().is_relative_to(parent.resolve()):
        raise MigrationError(_MIGRATION_HELP)
    return candidate


def _remove_owned(directory: Path) -> None:
    if not directory.exists():
        return
    _record_files(directory)
    # The caller resolved this unique staging name inside the selected ledger
    # parent. Validation above excludes links and nested directories entirely.
    shutil.rmtree(directory)


def _recover_relocation(paths: StoragePaths, *, protected: bool = False) -> None:
    """Recover a crash between the two directory renames before opening SQLite."""
    journal = _journal_path(paths)
    if not journal.exists():
        return
    if not protected:
        # A history window in another process must not roll back a relocation
        # that is still running. This guard is released on process crashes.
        guard = OutputGuard(paths.output_dir)
        guard.acquire()
        try:
            _recover_relocation(paths, protected=True)
        finally:
            guard.close()
        return
    if _linked(journal) or journal.stat().st_size > 8192:
        raise MigrationError(_MIGRATION_HELP)
    try:
        value = json.loads(journal.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or value.get("version") != 1:
            raise ValueError("invalid relocation journal")
        parent = paths.record_dir.parent
        stage = _owned_directory(parent, value["stage"], ".relocate-" + paths.record_dir.name + "-")
        backup = _owned_directory(parent, value["backup"], ".previous-" + paths.record_dir.name + "-")
        _record_files(paths.record_dir)
        _record_files(backup)
        _record_files(stage)
        if not paths.record_dir.exists() and backup.exists():
            backup.rename(paths.record_dir)
        # Destination present means either the old directory never moved, or
        # publication completed. Destination absent without a backup means no
        # previous directory existed and publication had not happened yet.
        _remove_owned(stage)
        _remove_owned(backup)
        journal.unlink()
    except (OSError, ValueError, KeyError, TypeError):
        raise MigrationError(_MIGRATION_HELP) from None


def _available_databases(paths: StoragePaths) -> dict[str, Path]:
    result = {}
    _record_files(paths.record_dir)
    for name in _DATABASES:
        current = paths.record_dir / name
        if current.is_file():
            result[name] = current
            continue
        candidates = _database_sources(paths, name)
        legacy = next((item for item in candidates
                       if _legacy_source(item, paths.record_dir if item.parent == paths.record_dir else paths.output_dir)), None)
        if legacy is not None:
            result[name] = legacy
    return result


def _merge_snapshot_copies(files: dict[str, Path], paths: StoragePaths, parent: Path):
    """Include records received from another PC without changing live ledgers.

    A folder change may happen before the next protected save imports a newly
    synced snapshot. Merge those records into private copies before publishing
    the destination, so an unreadable valid snapshot cannot be skipped after
    the active catalog has already changed.
    """
    state = _snapshot_state(paths)
    temporary = None
    merged = dict(files)
    try:
        for name, original in files.items():
            shared = _snapshot_source(paths, name)
            if name == _HISTORY_DB and original.parent != paths.record_dir:
                # A shared/legacy catalog carries file records, not approval
                # to manage arbitrary former roots on this PC. Work only on
                # a private copy; local catalogs retain their approved roots.
                if temporary is None:
                    temporary = tempfile.TemporaryDirectory(prefix=".snapshot-union-", dir=parent)
                copied = Path(temporary.name) / name
                _backup_database(original, copied)
                _sanitize_shared_history(copied)
                merged[name] = copied
            if (name == _LEGACY_SYNC or original == shared
                    or shared is None
                    or state.get(name) == _file_state(shared)):
                continue
            if temporary is None:
                temporary = tempfile.TemporaryDirectory(prefix=".snapshot-union-", dir=parent)
            folder = Path(temporary.name)
            incoming = folder / (name + ".incoming")
            try:
                try:
                    _backup_database(shared, incoming)
                except (MigrationError, sqlite3.Error) as error:
                    damaged = isinstance(error, _DamagedDatabase) or (
                        isinstance(error, sqlite3.DatabaseError) and
                        (getattr(error, "sqlite_errorcode", 0) or 0) & 0xFF in {11, 26})
                    if not damaged:
                        raise
                    continue  # only a confirmed corrupt shared copy may be skipped
                copied = folder / name
                if merged[name] != copied:
                    _backup_database(merged[name], copied)
                allowed_roots = None
                if name == _HISTORY_DB:
                    with closing(sqlite3.connect(copied.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                        db.execute("PRAGMA trusted_schema=OFF")
                        allowed_roots = [paths.output_dir, *_valid_roots(db, paths.output_dir)]
                # _merge_history deliberately keeps the destination's local
                # root approvals and ignores the incoming root declaration.
                _merge_database(name, copied, incoming, allowed_roots=allowed_roots)
                merged[name] = copied
            finally:
                incoming.unlink(missing_ok=True)
        return temporary, merged
    except BaseException:
        if temporary is not None:
            temporary.cleanup()
        raise


def _integrity(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise _DamagedDatabase("기록 파일이 손상되어 옮기지 못했습니다. 이전 파일은 보존했습니다.")


def _backup_database(source: Path, destination: Path) -> None:
    start = time.monotonic()
    stall_deadline = start + 5
    hard_deadline = start + 120
    last_remaining = None

    def progress(status, remaining, total):
        nonlocal stall_deadline, last_remaining
        now = time.monotonic()
        progressed = (last_remaining is None and remaining < total) or (
            last_remaining is not None and remaining < last_remaining)
        last_remaining = remaining if last_remaining is None else min(last_remaining, remaining)
        if progressed:
            stall_deadline = now + 5
        if now > stall_deadline or now > hard_deadline:
            raise MigrationError("기록 파일이 사용 중이어서 옮기지 못했습니다. 다른 작업을 종료한 뒤 다시 시도해 주세요.")

    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=1)) as old:
        old.execute("PRAGMA trusted_schema=OFF")
        with closing(sqlite3.connect(destination, timeout=1)) as copied:
            copied.execute("PRAGMA trusted_schema=OFF")
            old.backup(copied, pages=256, progress=progress, sleep=0.05)
            copied.execute("PRAGMA journal_mode=DELETE")
            _integrity(copied)


def _sanitize_shared_history(path: Path) -> None:
    """Remove shared root approvals and triggers from a private history copy.

    Only this PC's existing local catalog and an explicit folder relocation
    can approve former roots. Triggers are not part of LuvBox's schema; remove
    them before deleting the declaration so a supplied trigger cannot restore
    it during this import or a later catalog update. The source stays intact.
    """
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        metadata = db.execute("SELECT type FROM sqlite_master WHERE name='catalog_meta' COLLATE NOCASE").fetchone()
        if metadata is not None and metadata[0] != "table":
            raise MigrationError(_MIGRATION_HELP)
        triggers = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")]
        for name in triggers:
            db.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
        if metadata is not None:
            db.execute("DELETE FROM catalog_meta WHERE key IN "
                       "('allowed_media_roots','ai_feedback_migrated_v2',"
                       "'ai_scored_rules_version','ai_scored_model_id')")
            if db.execute("SELECT 1 FROM catalog_meta WHERE key='allowed_media_roots' LIMIT 1").fetchone():
                raise MigrationError(_MIGRATION_HELP)


def _archive_only_catalog(files: dict[str, Path], paths: StoragePaths, parent: Path):
    """Recover file locations for installations that predate the media catalog."""
    if _HISTORY_DB in files or not any("archive" in name for name in files):
        return None, files
    from .history import HistoryStore

    temporary = tempfile.TemporaryDirectory(prefix=".catalog-", dir=parent)
    try:
        snapshot = Path(temporary.name)
        for name, original in files.items():
            if "archive" in name:
                _backup_database(original, snapshot / name)
        catalog = HistoryStore(snapshot, media_dir=paths.media_dir, output_dir=paths.output_dir,
                               legacy_dir=paths.legacy_dir)
        try:
            catalog.import_legacy()
        finally:
            catalog.close()
        result = dict(files)
        result[_HISTORY_DB] = snapshot / _HISTORY_DB
        return temporary, result
    except BaseException:
        temporary.cleanup()
        raise


def _tables(db: sqlite3.Connection) -> set[str]:
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(db: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in db.execute('PRAGMA table_info("' + table + '")')]


_HISTORY_MERGE_TABLES = frozenset({
    "media", "runs", "likes", "tweets", "favorites", "media_tags", "image_hashes",
    "ai_embeddings", "ai_feedback", "ai_unreadable", "missing_choices",
    "deletion_items", "catalog_meta",
})
_COLUMN_TYPES = frozenset({"", "TEXT", "INTEGER", "REAL", "BLOB", "NUMERIC"})
_DEFAULT_LITERAL = re.compile(r"^(?:-?\d+(?:\.\d+)?|'(?:[^']|'')*')$")


def _validated_column(name: str, kind: str, default) -> tuple[str, str, str | None]:
    if not isinstance(name, str) or not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise MigrationError(_MIGRATION_HELP)
    norm_kind = (kind or "").strip().upper() if isinstance(kind, str) else ""
    if norm_kind not in _COLUMN_TYPES:
        raise MigrationError(_MIGRATION_HELP)
    if default is None:
        return name, norm_kind, None
    raw_default = str(default).strip()
    if raw_default.upper() == "NULL":
        return name, norm_kind, "NULL"
    if not _DEFAULT_LITERAL.fullmatch(raw_default):
        raise MigrationError(_MIGRATION_HELP)
    return name, norm_kind, raw_default


def _prepare_table(target: sqlite3.Connection, source: sqlite3.Connection, table: str) -> None:
    if table not in _HISTORY_MERGE_TABLES:
        raise MigrationError(_MIGRATION_HELP)
    source_rows = list(source.execute('PRAGMA table_info("' + table + '")'))
    if not source_rows:
        raise MigrationError(_MIGRATION_HELP)
    if table not in _tables(target):
        definitions = []
        primary = []
        for _cid, col_name, kind, notnull, default, pk in source_rows:
            col_name, norm_kind, raw_default = _validated_column(col_name, kind, default)
            parts = ['"' + col_name + '"']
            if norm_kind:
                parts.append(norm_kind)
            if notnull:
                parts.append("NOT NULL")
            if raw_default is not None:
                parts.append("DEFAULT " + raw_default)
            definitions.append(" ".join(parts))
            if pk:
                primary.append((pk, col_name))
        if primary:
            primary.sort(key=lambda item: item[0])
            definitions.append("PRIMARY KEY(" + ",".join('"' + col + '"' for _, col in primary) + ")")
        target.execute('CREATE TABLE "' + table + '" (' + ", ".join(definitions) + ")")
    target_columns = set(_columns(target, table))
    for _cid, name, kind, _notnull, default, _pk in source_rows:
        if name not in target_columns:
            col_name, norm_kind, raw_default = _validated_column(name, kind, default)
            clause = 'ALTER TABLE "' + table + '" ADD COLUMN "' + col_name + '"'
            if norm_kind:
                clause += " " + norm_kind
            if raw_default is not None:
                clause += " DEFAULT " + raw_default
            target.execute(clause)


def _rows(db: sqlite3.Connection, table: str) -> Iterator[dict]:
    """Stream incoming rows instead of retaining a second complete catalog."""
    columns = _columns(db, table)
    with closing(db.execute('SELECT * FROM "' + table + '"')) as rows:
        for row in rows:
            yield dict(zip(columns, row))


def _insert(db: sqlite3.Connection, table: str, row: dict) -> int | None:
    columns = tuple(row)
    cursor = db.execute('INSERT INTO "' + table + '" (' + ','.join('"' + name + '"' for name in columns) +
                        ') VALUES (' + ','.join('?' for _ in columns) + ')', tuple(row.values()))
    return cursor.lastrowid


def _valid_roots(db: sqlite3.Connection | None, output: Path) -> list[str]:
    roots = [str(output)]
    if db is not None and "catalog_meta" in _tables(db):
        stored = db.execute("SELECT value FROM catalog_meta WHERE key='allowed_media_roots'").fetchone()
        if stored:
            value = json.loads(stored[0])
            if not isinstance(value, list) or len(value) > 1000:
                raise MigrationError(_MIGRATION_HELP)
            for item in value:
                if not isinstance(item, str) or not Path(item).is_absolute():
                    raise MigrationError(_MIGRATION_HELP)
                root = Path(item)
                if (_linked(root) or any(_linked(parent) for parent in root.parents if parent.anchor != str(parent))
                        or os.path.normcase(str(root.resolve())) != os.path.normcase(str(root))):
                    raise MigrationError(_MIGRATION_HELP)
                roots.append(str(root))
    return roots


def _normalize_roots(allowed_roots) -> list[str] | None:
    if allowed_roots is None:
        return None
    normalized = []
    for item in allowed_roots:
        if not item:
            continue
        text = os.path.normcase(os.path.normpath(str(item)))
        normalized.append(text.rstrip("\\/") or text)
    return normalized


def _path_in_roots(raw_path, norm_roots: list[str] | None) -> bool:
    if not raw_path or not isinstance(raw_path, str) or not Path(raw_path).is_absolute():
        return False
    if raw_path.startswith("\\\\"):
        return False
    if norm_roots is None:
        return True
    candidate = os.path.normcase(os.path.normpath(raw_path))
    return any(candidate == root or candidate.startswith(root + os.sep) for root in norm_roots)


def _media_score(row: dict, *, allow_probe: bool = True) -> tuple:
    path = Path(row["path"]) if allow_probe and row.get("path") else None
    return (bool(path and path.is_file() and not _linked(path)), row.get("record_source") == "saved",
            row.get("posted_source") == "metadata", row.get("metadata_status") == "embedded",
            row.get("author_metadata_status") == "embedded",
            row.get("updated_at") or "")


def _merge_media(previous: dict, incoming: dict, *, allowed_roots=None) -> dict:
    norm_roots = _normalize_roots(allowed_roots)
    left_score = _media_score(previous, allow_probe=_path_in_roots(previous.get("path"), None))
    right_score = _media_score(incoming, allow_probe=_path_in_roots(incoming.get("path"), norm_roots))
    first, second = (incoming, previous) if right_score > left_score else (previous, incoming)
    # Older catalogs timestamp changes to the second. On a tie, an explicit
    # removal must win over a stale path, regardless of merge direction. The
    # present-file check below still preserves a real restored/alternate copy.
    latest = max((previous, incoming), key=lambda row: (
        row.get("updated_at") or "", bool(row.get("last_path") and not row.get("path"))))
    if (latest.get("last_path") and not latest.get("path")
            and not left_score[0] and not right_score[0]):
        # An intentionally removed file has no present path. A stale snapshot
        # must not refill that path and inflate the cached file statistics.
        first, second = latest, previous if latest is incoming else incoming
    result = dict(first)
    if "author_metadata_status" in first or "author_metadata_status" in second:
        # The verified status belongs to the chosen file, not another copy.
        result.setdefault("author_metadata_status", "pending")
    for key, value in second.items():
        if key in {"path", "filesize"} and first.get("last_path") and not first.get("path"):
            continue
        if key == "missing_since" and first.get("path"):
            continue
        if key not in result or result[key] in (None, ""):
            result[key] = value
    if result.get("path"):
        result["missing_since"] = ""
    if second.get("posted_source") == "metadata" and first.get("posted_source") != "metadata":
        result["posted_at"], result["posted_source"] = second.get("posted_at"), "metadata"
    if any(row.get("status") == "saved" for row in (first, second)):
        result["status"], result["record_source"] = "saved", "saved"
    identity = lambda row: (row.get("author") or "", row.get("author_id") or "")
    if result.get("author_metadata_status") == "embedded":
        if identity(result) != identity(first):
            # Enriching catalog information does not embed it into this file.
            result["author_metadata_status"] = "pending"
    if first.get("path") == second.get("path"):
        if second.get("metadata_status") == "embedded":
            result["metadata_status"] = "embedded"
        if (second.get("author_metadata_status") == "embedded" and
                identity(second) == identity(result)):
            result["author_metadata_status"] = "embedded"
    return result


_TAG_FEEDBACK_SQL = (
    "CREATE TABLE IF NOT EXISTS ai_tag_feedback (folder_mode TEXT NOT NULL, tweet_id TEXT NOT NULL, "
    "num INTEGER NOT NULL, media_type TEXT NOT NULL, tag TEXT NOT NULL, label INTEGER NOT NULL, "
    "updated_at TEXT NOT NULL, PRIMARY KEY(folder_mode, tweet_id, num, media_type, tag))",
    "CREATE INDEX IF NOT EXISTS ai_tag_feedback_tag ON ai_tag_feedback(tag, label)",
)
_UPSERT_TAG_FEEDBACK = (
    "INSERT INTO ai_tag_feedback(folder_mode,tweet_id,num,media_type,tag,label,updated_at) VALUES (?,?,?,?,?,?,?) "
    "ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) DO UPDATE SET label=excluded.label,"
    "updated_at=excluded.updated_at WHERE excluded.updated_at>ai_tag_feedback.updated_at")


def _feedback_tag(tag) -> str:
    """A stored tag as the catalog keeps it, or "" when it cannot be one."""
    if not isinstance(tag, str) or not tag or len(tag) > 50 or tag != tag.strip() or tag.startswith("#"):
        return ""
    return "" if any(ord(char) < 32 or ord(char) == 127 for char in tag) else tag


def _feedback_to_tag_feedback(db: sqlite3.Connection, rows) -> int:
    """Turn single-label answers (``ai_feedback``) into answers per AI tag.

    A category becomes "+1 for that tag". "None of these" (an empty category)
    becomes "not this" for each of the five default tags, which were the only
    choices then. A later answer about the same photo and tag wins. ``rows``
    are (folder_mode, tweet_id, num, media_type, category, updated_at).
    """
    from .clip_model import DEFAULT_CATEGORIES

    for statement in _TAG_FEEDBACK_SQL:
        db.execute(statement)
    typed_known = "media_tags" in _tables(db) and "source" in _columns(db, "media_tags")

    def typed(identity, tag):
        # A tag the person typed on the photo outweighs an earlier "not this" (HistoryStore.add_tag
        # clears it): an old answer merged or rebuilt later must not bring that refusal back.
        return typed_known and db.execute(
            "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? AND tag=? "
            "AND source='user' LIMIT 1", (*identity, tag)).fetchone() is not None

    written = 0
    for row in rows:
        folder_mode, tweet_id, num, media_type, category, updated_at = tuple(row)[:6]
        if not isinstance(tweet_id, str) or not isinstance(updated_at, str):
            continue
        if category:
            tag = _feedback_tag(category)
            answers = [(tag, 1)] if tag else []
        else:
            answers = [(name, -1) for name in DEFAULT_CATEGORIES]
        for tag, label in answers:
            if label < 0 and typed((folder_mode, tweet_id, num, media_type), tag):
                continue
            written += db.execute(_UPSERT_TAG_FEEDBACK,
                                  (folder_mode, tweet_id, num, media_type, tag, label, updated_at)).rowcount
    return written


def _reconcile_tag_feedback(db: sqlite3.Connection) -> None:
    """Keep media_tags and ai_tag_feedback consistent after merging or applying moved-folder edits."""
    tables = _tables(db)
    if "media_tags" not in tables:
        return
    if "source" not in _columns(db, "media_tags"):
        db.execute("ALTER TABLE media_tags ADD COLUMN source TEXT NOT NULL DEFAULT 'user'")
    if "ai_tag_feedback" in tables:
        db.execute(
            "DELETE FROM ai_tag_feedback WHERE label=-1 AND EXISTS ("
            "SELECT 1 FROM media_tags mt WHERE mt.folder_mode=ai_tag_feedback.folder_mode "
            "AND mt.tweet_id=ai_tag_feedback.tweet_id AND mt.num=ai_tag_feedback.num "
            "AND mt.media_type=ai_tag_feedback.media_type AND mt.tag=ai_tag_feedback.tag "
            "AND mt.source='user')"
        )
        # Several AI tags per photo. An answer about one tag decides only that tag:
        # "yes" shows it as confirmed (a typed tag stays the person's), "not this" removes it.
        for row in _rows(db, "ai_tag_feedback"):
            identity = (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"])
            if row["label"] == 1:
                db.execute(
                    "INSERT INTO media_tags(folder_mode,tweet_id,num,media_type,tag,source,created_at) "
                    "VALUES (?,?,?,?,?,'confirmed',?) ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) "
                    "DO UPDATE SET source=CASE WHEN media_tags.source='user' THEN 'user' ELSE 'confirmed' END",
                    (*identity, row["tag"], row.get("updated_at") or ""),
                )
            else:
                db.execute(
                    "DELETE FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND tag=? AND source IN ('ai','confirmed')",
                    (*identity, row["tag"]),
                )
                has_ai = db.execute(
                    "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND source='ai' LIMIT 1",
                    identity,
                ).fetchone()
                if has_ai is None:
                    db.execute(
                        "INSERT INTO media_tags(folder_mode,tweet_id,num,media_type,tag,source,created_at) "
                        "VALUES (?,?,?,?,'','ai',?) ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) DO NOTHING",
                        (*identity, row.get("updated_at") or ""),
                    )
    # The empty AI row only says "looked at, no AI tag" (1.11.9 stored "none of these" as a
    # confirmed one): it is an AI row, and it goes where a real AI tag is.
    db.execute("UPDATE media_tags SET source='ai' WHERE tag='' AND source='confirmed'")
    db.execute(
        "DELETE FROM media_tags WHERE source='ai' AND tag='' AND EXISTS (SELECT 1 FROM media_tags AS other "
        "WHERE other.folder_mode=media_tags.folder_mode AND other.tweet_id=media_tags.tweet_id "
        "AND other.num=media_tags.num AND other.media_type=media_tags.media_type "
        "AND other.source='ai' AND other.tag!='')"
    )


def _parse_distinct_members(items) -> frozenset[tuple[str, str, int, str]]:
    found = set()
    for item in items if isinstance(items, list) else ():
        if (isinstance(item, list) and len(item) == 4 and type(item[2]) is int
                and all(isinstance(item[index], str) for index in (0, 1, 3))):
            found.add((item[0], item[1], item[2], item[3]))
    return frozenset(found)


def _merge_distinct_groups(existing_raw: str | None, incoming_raw: str | None) -> str | None:
    merged: list[frozenset[tuple[str, str, int, str]]] = []
    seen: set[frozenset] = set()
    for raw in (existing_raw, incoming_raw):
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            continue
        for group in parsed if isinstance(parsed, list) else ():
            members = _parse_distinct_members(group)
            if len(members) >= 2 and members not in seen:
                seen.add(members)
                merged.append(members)
    if not merged:
        return None
    return json.dumps([sorted(list(member) for member in group) for group in merged], ensure_ascii=False)


def _merge_distinct_photo_marks(existing_raw: str | None, incoming_raw: str | None) -> str | None:
    merged: list[tuple[frozenset, frozenset]] = []
    seen: set[tuple[frozenset, frozenset]] = set()
    for raw in (existing_raw, incoming_raw):
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            continue
        for entry in parsed if isinstance(parsed, list) else ():
            if not isinstance(entry, dict):
                continue
            group = _parse_distinct_members(entry.get("group"))
            photos = _parse_distinct_members(entry.get("photos")) & group
            pair = (photos, group)
            if photos and len(photos) < len(group) and pair not in seen:
                seen.add(pair)
                merged.append(pair)
    if not merged:
        return None
    return json.dumps(
        [{"photos": sorted(list(member) for member in photos),
          "group": sorted(list(member) for member in group)}
         for photos, group in merged],
        ensure_ascii=False,
    )


def _merge_history(target: sqlite3.Connection, source: sqlite3.Connection, *, allowed_roots=None) -> None:
    def quick_boundary(db):
        tables = _tables(db)
        stored = db.execute("SELECT value FROM catalog_meta WHERE key='quick_scan_merge_run'").fetchone() \
            if "catalog_meta" in tables else None
        try:
            watermark = int(stored[0]) if stored else -1
        except (ValueError, TypeError, OverflowError):
            watermark = -1
        if watermark < 0:
            return None, False
        latest = {}
        runs = _rows(db, "runs") if "runs" in tables else []
        for row in sorted(runs, key=lambda row: (row["started_at"], row["id"]), reverse=True):
            if row["status"] != "running" and row.get("scan_mode") != "retry":
                latest.setdefault(row["folder_mode"], row)
        pending = not latest or any(row["status"] != "finished" or row["id"] <= watermark
                                    for row in latest.values())
        return watermark, pending

    _, target_pending = quick_boundary(target)
    _, source_pending = quick_boundary(source)
    source_tables = _tables(source)
    if "media" in source_tables:
        _prepare_table(target, source, "media")
        primary = [row[1] for row in sorted(target.execute("PRAGMA table_info(media)"), key=lambda row: row[5]) if row[5]]
        if primary == ["folder_mode", "tweet_id", "num"]:
            target.execute("ALTER TABLE media RENAME TO media_old")
            target.execute("CREATE TABLE media AS SELECT * FROM media_old WHERE 0")
            target.execute("CREATE UNIQUE INDEX media_identity ON media(folder_mode,tweet_id,num,media_type)")
            target.execute("INSERT INTO media SELECT * FROM media_old")
            target.execute("DROP TABLE media_old")
        keys = ("folder_mode", "tweet_id", "num", "media_type")
        existing = {tuple(row[key] for key in keys): row for row in _rows(target, "media")}
        for incoming in _rows(source, "media"):
            identity = tuple(incoming[key] for key in keys)
            if identity in existing:
                current = existing[identity]
                if incoming == current:
                    continue
                merged = _merge_media(current, incoming, allowed_roots=allowed_roots)
                if merged != current:
                    target.execute("DELETE FROM media WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=?", identity)
                    _insert(target, "media", merged)
                    existing[identity] = merged
            else:
                _insert(target, "media", incoming)
                existing[identity] = incoming
    if "runs" in source_tables:
        _prepare_table(target, source, "runs")
        previous = {(row["folder_mode"], row["started_at"]): row for row in _rows(target, "runs")}
        for incoming in _rows(source, "runs"):
            identity = (incoming["folder_mode"], incoming["started_at"])
            old = previous.get(identity)
            if old is None:
                incoming.pop("id", None)
                incoming["id"] = _insert(target, "runs", incoming)
                previous[identity] = incoming
                continue
            rank = lambda row: (bool(row.get("finished_at")), row.get("finished_at") or "",
                                sum(row.get(key, 0) for key in ("saved", "skipped", "size_skipped", "visited")))
            merged = dict(incoming if rank(incoming) > rank(old) else old)
            merged["id"] = old["id"]
            for key in ("saved", "skipped", "size_skipped", "visited"):
                merged[key] = max(old.get(key, 0), incoming.get(key, 0))
            target.execute("DELETE FROM runs WHERE id=?", (old["id"],))
            _insert(target, "runs", merged)
            previous[identity] = merged
    if "likes" in source_tables:
        # Like order keys are only comparable within one catalog; an existing
        # record at the destination keeps its own.
        _prepare_table(target, source, "likes")
        for row in _rows(source, "likes"):
            target.execute("INSERT OR IGNORE INTO likes(tweet_id,like_key,liked_after,liked_before) VALUES (?,?,?,?)",
                           (row["tweet_id"], row["like_key"], row["liked_after"], row["liked_before"]))
    if "tweets" in source_tables:
        _prepare_table(target, source, "tweets")
        if "hashtags" not in _columns(target, "tweets"):
            target.execute("ALTER TABLE tweets ADD COLUMN hashtags TEXT NOT NULL DEFAULT ''")
        for row in _rows(source, "tweets"):
            # The same post can be refreshed on either PC. Preserve newer
            # text and hashtags together; a stale snapshot must not undo it.
            hashtags = row.get("hashtags") or ""
            target.execute("INSERT INTO tweets(tweet_id,content,hashtags,updated_at) VALUES (?,?,?,?) "
                           "ON CONFLICT(tweet_id) DO UPDATE SET content=excluded.content,"
                           "hashtags=CASE WHEN excluded.hashtags!='' THEN excluded.hashtags ELSE tweets.hashtags END,"
                           "updated_at=excluded.updated_at WHERE excluded.updated_at>tweets.updated_at",
                           (row["tweet_id"], row["content"], hashtags, row["updated_at"]))
    if "favorites" in source_tables:
        _prepare_table(target, source, "favorites")
        for row in _rows(source, "favorites"):
            target.execute(
                "INSERT OR IGNORE INTO favorites(folder_mode,tweet_id,num,media_type,created_at) VALUES (?,?,?,?,?)",
                (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"], row.get("created_at") or ""))
    if "media_tags" in source_tables:
        _prepare_table(target, source, "media_tags")
        if "source" not in _columns(target, "media_tags"):
            target.execute("ALTER TABLE media_tags ADD COLUMN source TEXT NOT NULL DEFAULT 'user'")
        for row in _rows(source, "media_tags"):
            target.execute(
                "INSERT INTO media_tags(folder_mode,tweet_id,num,media_type,tag,source,created_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode,tweet_id,num,media_type,tag) DO UPDATE SET "
                "source=CASE WHEN excluded.source='user' THEN 'user' ELSE media_tags.source END",
                (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"], row["tag"],
                 row.get("source") or "user", row.get("created_at") or ""))
    if "image_hashes" in source_tables:
        _prepare_table(target, source, "image_hashes")
        incoming_hashes = _rows(source, "image_hashes")
        try:
            first_hash = next(incoming_hashes, None)
            if first_hash is not None:
                has_cluster = "cluster_id" in _columns(target, "image_hashes")
                # Cluster numbers belong to one complete scan of one catalog. Reusing
                # them across catalogs can combine unrelated pictures into one group.
                # When the incoming snapshot carries no hash rows, keep local groups and cache.
                if has_cluster:
                    target.execute("UPDATE image_hashes SET cluster_id=0 WHERE cluster_id!=0")
                if "file_signature" in _columns(target, "image_hashes"):
                    target.execute("UPDATE image_hashes SET file_signature='' WHERE file_signature!=''")
                def _hashes():
                    yield first_hash
                    yield from incoming_hashes
                for row in _hashes():
                    if has_cluster:
                        target.execute(
                            "INSERT INTO image_hashes(folder_mode,tweet_id,num,media_type,filesize,file_hash,dhash,cluster_id,updated_at) "
                            "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(folder_mode,tweet_id,num,media_type) DO UPDATE SET "
                            "filesize=excluded.filesize,file_hash=excluded.file_hash,dhash=excluded.dhash,"
                            "cluster_id=excluded.cluster_id,updated_at=excluded.updated_at WHERE excluded.updated_at>image_hashes.updated_at",
                            (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"],
                             row.get("filesize") or 0, row.get("file_hash") or "", row.get("dhash") or "",
                             0, row.get("updated_at") or ""))
                    else:
                        target.execute(
                            "INSERT INTO image_hashes(folder_mode,tweet_id,num,media_type,filesize,file_hash,dhash,updated_at) "
                            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(folder_mode,tweet_id,num,media_type) DO UPDATE SET "
                            "filesize=excluded.filesize,file_hash=excluded.file_hash,dhash=excluded.dhash,"
                            "updated_at=excluded.updated_at WHERE excluded.updated_at>image_hashes.updated_at",
                            (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"],
                             row.get("filesize") or 0, row.get("file_hash") or "", row.get("dhash") or "",
                             row.get("updated_at") or ""))
        finally:
            incoming_hashes.close()
    if "ai_embeddings" in source_tables:
        from .clip_model import ACTIVE_MODEL_ID, LEGACY_MODEL_ID, embedding_bytes

        _prepare_table(target, source, "ai_embeddings")
        if "model_id" not in _columns(target, "ai_embeddings"):
            target.execute("ALTER TABLE ai_embeddings ADD COLUMN model_id TEXT NOT NULL DEFAULT "
                           f"'{LEGACY_MODEL_ID}'")
        for row in _rows(source, "ai_embeddings"):
            blob = row.get("embedding")
            if isinstance(blob, memoryview):
                blob = blob.tobytes()
            # A snapshot from before the SigLIP 2 switch has no model column: its features are CLIP's.
            model_id = row.get("model_id") or LEGACY_MODEL_ID
            size = embedding_bytes(model_id)
            if not size or not isinstance(blob, (bytes, bytearray)) or len(blob) != size:
                continue
            # A feature of the current model is never replaced by an old model's, however recent;
            # within one model the newer one wins.
            target.execute(
                "INSERT INTO ai_embeddings(folder_mode,tweet_id,num,media_type,embedding,confidence,updated_at,model_id) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(folder_mode,tweet_id,num,media_type) DO UPDATE SET "
                "embedding=excluded.embedding,confidence=excluded.confidence,updated_at=excluded.updated_at,"
                "model_id=excluded.model_id "
                "WHERE (excluded.model_id=ai_embeddings.model_id AND excluded.updated_at>ai_embeddings.updated_at) "
                "OR (excluded.model_id=? AND ai_embeddings.model_id!=?)",
                (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"], bytes(blob),
                 row.get("confidence"), row.get("updated_at") or "", model_id, ACTIVE_MODEL_ID, ACTIVE_MODEL_ID),
            )
    if "ai_feedback" in source_tables:
        _prepare_table(target, source, "ai_feedback")
        incoming_feedback = []
        for row in _rows(source, "ai_feedback"):
            target.execute(
                "INSERT INTO ai_feedback(folder_mode,tweet_id,num,media_type,category,updated_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(folder_mode,tweet_id,num,media_type) DO UPDATE SET "
                "category=excluded.category,updated_at=excluded.updated_at "
                "WHERE excluded.updated_at>ai_feedback.updated_at",
                (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"],
                 row.get("category") or "", row.get("updated_at") or ""),
            )
            incoming_feedback.append((row["folder_mode"], row["tweet_id"], row["num"], row["media_type"],
                                      row.get("category") or "", row.get("updated_at") or ""))
        # A PC still on single-label teaching writes only ai_feedback: its answers count per tag here.
        _feedback_to_tag_feedback(target, incoming_feedback)
    if "ai_tag_feedback" in source_tables:
        for statement in _TAG_FEEDBACK_SQL:
            target.execute(statement)
        target_tables = _tables(target)
        typed_check = "media_tags" in target_tables and "source" in _columns(target, "media_tags")
        for row in _rows(source, "ai_tag_feedback"):
            tag = _feedback_tag(row.get("tag"))
            if not tag or row.get("label") not in (1, -1) or not isinstance(row.get("updated_at"), str):
                continue
            if int(row["label"]) < 0 and typed_check and target.execute(
                    "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                    "AND tag=? AND source='user' LIMIT 1",
                    (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"], tag)).fetchone() is not None:
                continue
            target.execute(_UPSERT_TAG_FEEDBACK, (row["folder_mode"], row["tweet_id"], row["num"],
                                                  row["media_type"], tag, row["label"], row["updated_at"]))
    target_tables = _tables(target)
    if (("media_tags" in source_tables or "ai_feedback" in source_tables or "ai_tag_feedback" in source_tables)
            and "media_tags" in target_tables):
        _reconcile_tag_feedback(target)
    if "ai_unreadable" in source_tables:
        _prepare_table(target, source, "ai_unreadable")
        for row in _rows(source, "ai_unreadable"):
            target.execute(
                "INSERT INTO ai_unreadable(folder_mode,tweet_id,num,media_type,filesize,mtime_ns,updated_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(folder_mode,tweet_id,num,media_type) DO UPDATE SET "
                "filesize=excluded.filesize,mtime_ns=excluded.mtime_ns,updated_at=excluded.updated_at "
                "WHERE excluded.updated_at>ai_unreadable.updated_at",
                (row["folder_mode"], row["tweet_id"], row["num"], row["media_type"],
                 row.get("filesize") or 0, row.get("mtime_ns") or 0, row.get("updated_at") or ""),
            )
    if "missing_choices" in source_tables:
        # Keep or download again: the later choice wins across PCs.
        _prepare_table(target, source, "missing_choices")
        for row in _rows(source, "missing_choices"):
            target.execute(
                "INSERT INTO missing_choices(tweet_id,num,media_type,ignored,updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(tweet_id,num,media_type) DO UPDATE SET ignored=excluded.ignored,updated_at=excluded.updated_at "
                "WHERE excluded.updated_at>missing_choices.updated_at",
                (row["tweet_id"], row["num"], row["media_type"], row["ignored"], row["updated_at"]))
    if "deletion_items" in source_tables:
        _prepare_table(target, source, "deletion_items")
        previous = {row["id"]: row for row in _rows(target, "deletion_items")}
        rank = lambda row: (bool(row.get("finished_at")), row.get("finished_at") or row.get("created_at") or "")
        for row in _rows(source, "deletion_items"):
            old = previous.get(row["id"])
            if old is not None and rank(old) >= rank(row):
                continue
            if old is not None:
                target.execute("DELETE FROM deletion_items WHERE id=?", (row["id"],))
            _insert(target, "deletion_items", row)
            previous[row["id"]] = row
    if "catalog_meta" in source_tables:
        _prepare_table(target, source, "catalog_meta")
        for key, value in source.execute(
                "SELECT key,value FROM catalog_meta WHERE key NOT IN "
                "('allowed_media_roots','quick_scan_merge_run','ai_feedback_migrated_v2',"
                "'ai_scored_rules_version','ai_scored_model_id','record_share')"):
            if key == "review_pending":
                from .history import _review_pending_items
                # Same-account copies may have skipped different files. Keep
                # both sets reachable rather than letting one PC's quick scan
                # hide the other PC's choices behind a saved-file streak.
                previous = target.execute("SELECT value FROM catalog_meta WHERE key='review_pending'").fetchone()
                incoming = _review_pending_items(value)
                local = _review_pending_items(previous[0]) if previous else set()
                # Damaged memory cannot be interpreted as an empty set; let
                # the worker complete one full scan before repairing it.
                merged = None if incoming is None or local is None else sorted(incoming | local)
                target.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('review_pending',?)",
                               (json.dumps(merged, separators=(",", ":")),))
                continue
            if key in {"duplicate_distinct", "duplicate_distinct_photos"}:
                previous = target.execute("SELECT value FROM catalog_meta WHERE key=?", (key,)).fetchone()
                prev_raw = previous[0] if previous else None
                merged_json = (_merge_distinct_groups(prev_raw, value) if key == "duplicate_distinct"
                               else _merge_distinct_photo_marks(prev_raw, value))
                if merged_json is not None:
                    target.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES (?,?)", (key, merged_json))
                continue
            target.execute("INSERT OR IGNORE INTO catalog_meta(key,value) VALUES (?,?)", (key, value))
    if target_pending or source_pending:
        _prepare_table(target, source, "catalog_meta")
        maximum = target.execute("SELECT COALESCE(MAX(id),0) FROM runs").fetchone()[0] \
            if "runs" in _tables(target) else 0
        # Appending an old finished run from another PC does not complete a
        # full scan that either catalog still required. Cleared source markers
        # have no pending work and must not be imported as foreign run IDs.
        target.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('quick_scan_merge_run',?)",
                       (str(maximum),))


def _merge_database(name: str, target_path: Path, source_path: Path, *, allowed_roots=None) -> None:
    with closing(sqlite3.connect(target_path, timeout=1)) as target:
        target.execute("PRAGMA trusted_schema=OFF")
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True, timeout=1)) as source:
            source.execute("PRAGMA trusted_schema=OFF")
            _integrity(source)
            with target:
                if "archive" in name:
                    if _columns(target, "archive") != ["entry"] or _columns(source, "archive") != ["entry"]:
                        raise MigrationError(_MIGRATION_HELP)
                    target.executemany("INSERT OR IGNORE INTO archive(entry) VALUES (?)", source.execute("SELECT entry FROM archive"))
                elif name == _HISTORY_DB:
                    _merge_history(target, source, allowed_roots=allowed_roots)
                else:
                    raise MigrationError(_MIGRATION_HELP)
            _integrity(target)


def _publish_records(paths: StoragePaths, stage: Path) -> None:
    parent = paths.record_dir.parent
    backup = parent / (".previous-" + paths.record_dir.name + "-" + uuid.uuid4().hex)
    journal = _journal_path(paths)
    if journal.exists() or _linked(journal):
        raise MigrationError(_MIGRATION_HELP)
    with journal.open("x", encoding="utf-8") as file:
        json.dump({"version": 1, "stage": stage.name, "backup": backup.name}, file)
        file.flush()
        os.fsync(file.fileno())
    try:
        if paths.record_dir.exists():
            paths.record_dir.rename(backup)
        stage.rename(paths.record_dir)
    except OSError:
        _recover_relocation(paths, protected=True)
        raise
    # Publication has succeeded. A cleanup failure must not tell the UI to
    # retain old settings; the journal will finish cleanup on the next open.
    try:
        _recover_relocation(paths, protected=True)
    except MigrationError:
        pass


def initialize_storage(paths: StoragePaths) -> None:
    """Prepare a chosen destination while excluding concurrent writers."""
    from .history import HistoryStore
    from .protection import AccountGuard

    account_guard = AccountGuard(paths.account, sleep=time.sleep)
    output_guard = OutputGuard(paths.output_dir)
    try:
        account_guard.acquire(respect_cooldown=False)
        output_guard.acquire()
        store = HistoryStore.for_storage(paths, protected=True)
        store.close()
    finally:
        output_guard.close()
        account_guard.close()


_MEDIA_MARK_ID = ("folder_mode", "tweet_id", "num", "media_type")
_MOVED_MARK_KEYS = {
    "favorites": _MEDIA_MARK_ID,
    "media_tags": (*_MEDIA_MARK_ID, "tag"),
    "ai_tag_feedback": (*_MEDIA_MARK_ID, "tag"),
}
_MOVED_MARK_COLUMNS = {
    "favorites": (*_MOVED_MARK_KEYS["favorites"], "created_at"),
    "media_tags": (*_MOVED_MARK_KEYS["media_tags"], "source", "created_at"),
    "ai_tag_feedback": (*_MOVED_MARK_KEYS["ai_tag_feedback"], "label", "updated_at"),
}


def _rekey_ai_profile_scope(source: StoragePaths, destination: StoragePaths) -> None:
    try:
        from .ai_profile import AiProfileError, AiProfileStore, output_key, profile_path

        if not profile_path().is_file():
            return
        old_key = output_key(source.output_dir)
        new_key = output_key(destination.output_dir)
        if old_key == new_key:
            return
        account = destination.account
        with closing(AiProfileStore()) as profile:
            profile.rekey_scope(
                "x",
                f"{old_key}/{account}",
                f"{new_key}/{account}",
                f"x:{old_key}:{account}:",
                f"x:{new_key}:{account}:",
            )
    except (AiProfileError, OSError, sqlite3.Error):
        pass


def _moved_snapshot_edits(database: Path, snapshot: Path | None) -> dict | None:
    """Return destination mark changes, or None for independently edited records."""
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        tables = _tables(db) - {"sqlite_sequence"}
        if snapshot is not None:
            db.execute("ATTACH DATABASE ? AS baseline", (snapshot.as_uri() + "?mode=ro",))
            baseline_tables = {name for name, in db.execute("SELECT name FROM baseline.sqlite_schema WHERE type='table'")}
            if baseline_tables - {"sqlite_sequence"} - tables:
                return None
        else:
            baseline_tables = set()
        edits = {}
        for table in tables:
            # Catalog and archive schema names use plain identifiers.
            if not re.fullmatch(r"[a-z][a-z0-9_]*", table):
                return None
            current = f'SELECT * FROM main."{table}"'
            columns = _columns(db, table)
            if table not in baseline_tables:
                if table == "ai_tag_feedback":
                    if tuple(columns) != _MOVED_MARK_COLUMNS[table]:
                        return None
                    inserts = db.execute(current).fetchall()
                    if inserts:
                        edits[table] = ([], inserts)
                    continue
                if db.execute(current + " LIMIT 1").fetchone() is not None:
                    return None
                continue
            baseline_columns = [row[1] for row in db.execute(f'PRAGMA baseline.table_info("{table}")')]
            if columns != baseline_columns:
                if table == "ai_embeddings" and columns == [*baseline_columns, "model_id"]:
                    from .clip_model import LEGACY_MODEL_ID
                    mismatch = db.execute(
                        'SELECT 1 FROM main."ai_embeddings" WHERE model_id != ? LIMIT 1',
                        (LEGACY_MODEL_ID,),
                    ).fetchone()
                    if mismatch is not None:
                        return None
                    cols_sql = ",".join(f'"{col}"' for col in baseline_columns)
                    before = f'SELECT {cols_sql} FROM baseline."{table}"'
                    current_shared = f'SELECT {cols_sql} FROM main."{table}"'
                    removed, added = before + " EXCEPT " + current_shared, current_shared + " EXCEPT " + before
                    if any(db.execute(d + " LIMIT 1").fetchone() is not None for d in (removed, added)):
                        return None
                    continue
                return None
            before = f'SELECT * FROM baseline."{table}"'
            if table == "catalog_meta":
                # Opening a traveling copy strips former-root approvals; PC-local AI state stays per PC.
                meta_filter = (" WHERE key NOT IN ('allowed_media_roots','ai_feedback_migrated_v2',"
                               "'ai_scored_rules_version','ai_scored_model_id')")
                before += meta_filter
                current += meta_filter
            elif table == "media_tags":
                tag_filter = " WHERE source != 'ai'"
                before += tag_filter
                current += tag_filter
            removed, added = before + " EXCEPT " + current, current + " EXCEPT " + before
            if table in _MOVED_MARK_COLUMNS:
                if tuple(columns) != _MOVED_MARK_COLUMNS[table]:
                    return None
                key_count = len(_MOVED_MARK_KEYS[table])
                inserts = db.execute(added).fetchall()
                inserted_keys = {tuple(row[:key_count]) for row in inserts}
                if table == "media_tags":
                    source_index = columns.index("source")
                    deletes = [
                        (*row[:key_count], row[source_index])
                        for row in db.execute(removed)
                        if tuple(row[:key_count]) not in inserted_keys
                    ]
                else:
                    deletes = [
                        tuple(row[:key_count])
                        for row in db.execute(removed)
                        if tuple(row[:key_count]) not in inserted_keys
                    ]
                if deletes or inserts:
                    edits[table] = (deletes, inserts)
            elif table == "ai_feedback":
                if db.execute(added + " LIMIT 1").fetchone() is not None:
                    return None
                if tuple(columns[:5]) != (*_MEDIA_MARK_ID, "category"):
                    return None
                deletes = [tuple(row[:5]) for row in db.execute(removed)]
                if deletes:
                    edits[table] = (deletes, [])
            elif any(db.execute(difference + " LIMIT 1").fetchone() is not None for difference in (removed, added)):
                return None
        return edits


def _moved_destination_edits(source: StoragePaths, destination: StoragePaths) -> dict | None:
    """Identify a locally opened copy of the old folder that can be replaced."""
    _record_files(destination.record_dir)
    if not destination.record_dir.is_dir():
        return {}
    if any((destination.record_dir / name).exists() for name in (*_OLD_DATABASES.values(), _LEGACY_SYNC)):
        return None
    written = _snapshot_state(source)
    imported = _snapshot_state(destination)
    changes = {}
    for name in _DATABASES:
        local = destination.record_dir / name
        if not local.is_file():
            continue
        snapshot = _snapshot_source(destination, name)
        if snapshot is not None and (imported.get(name) != written.get(name) or imported.get(name) != _file_state(snapshot)):
            return None
        try:
            edits = _moved_snapshot_edits(local, snapshot)
        except (OSError, sqlite3.Error, ValueError, TypeError):
            return None
        if edits is None:
            return None
        changes.update(edits)
    return changes


def _apply_moved_mark_edits(database: Path, edits: dict) -> None:
    """Apply destination choices while carrying forward the original catalog's edits."""
    with closing(sqlite3.connect(database, timeout=1)) as db, db:
        if "ai_tag_feedback" in edits:
            for statement in _TAG_FEEDBACK_SQL:
                db.execute(statement)
        tables = _tables(db)
        for table, (deletes, inserts) in edits.items():
            if table == "ai_feedback":
                if deletes and "ai_feedback" in tables:
                    db.executemany(
                        "DELETE FROM ai_feedback WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                        "AND category=?",
                        deletes,
                    )
                continue
            if deletes:
                predicate = " AND ".join(key + "=?" for key in _MOVED_MARK_KEYS[table])
                if table == "media_tags":
                    key_count = len(_MOVED_MARK_KEYS[table])
                    typed_deletes = [row for row in deletes if len(row) > key_count]
                    plain_deletes = [row for row in deletes if len(row) == key_count]
                    if typed_deletes:
                        db.executemany(f"DELETE FROM {table} WHERE {predicate} AND source=?", typed_deletes)
                    if plain_deletes:
                        db.executemany(f"DELETE FROM {table} WHERE {predicate} AND source != 'ai'", plain_deletes)
                else:
                    db.executemany(f"DELETE FROM {table} WHERE {predicate}", deletes)
            if inserts:
                columns = _MOVED_MARK_COLUMNS[table]
                names = ",".join(columns)
                parameters = ",".join("?" for _ in columns)
                if table == "ai_tag_feedback":
                    db.executemany(
                        f"INSERT INTO {table} ({names}) VALUES ({parameters}) "
                        "ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO UPDATE SET "
                        "label=excluded.label, updated_at=excluded.updated_at "
                        "WHERE excluded.updated_at >= ai_tag_feedback.updated_at",
                        inserts,
                    )
                elif table == "media_tags":
                    db.executemany(
                        f"INSERT INTO {table} ({names}) VALUES ({parameters}) "
                        "ON CONFLICT(folder_mode, tweet_id, num, media_type, tag) DO UPDATE SET "
                        "source=CASE WHEN media_tags.source='user' OR excluded.source='user' "
                        "THEN 'user' ELSE excluded.source END, "
                        "created_at=CASE WHEN media_tags.source='user' AND excluded.source!='user' "
                        "THEN media_tags.created_at ELSE excluded.created_at END",
                        inserts,
                    )
                else:
                    db.executemany(f"INSERT OR REPLACE INTO {table} ({names}) VALUES ({parameters})", inserts)
        if "media_tags" in edits or "ai_tag_feedback" in edits:
            _reconcile_tag_feedback(db)
            refusals = [row for row in edits.get("ai_tag_feedback", ([], []))[1] if len(row) >= 7 and row[5] < 0]
            if refusals:
                seen_idents = set()
                for row in refusals:
                    ident = tuple(row[:4])
                    if ident in seen_idents:
                        continue
                    seen_idents.add(ident)
                    if db.execute(
                        "SELECT 1 FROM media_tags WHERE folder_mode=? AND tweet_id=? AND num=? AND media_type=? "
                        "AND source='ai' LIMIT 1",
                        ident,
                    ).fetchone() is None:
                        db.execute(
                            "INSERT OR IGNORE INTO media_tags(folder_mode,tweet_id,num,media_type,tag,source,created_at) "
                            "VALUES (?,?,?,?,'','ai',?)",
                            (*ident, row[6] or ""),
                        )


def adopt_moved_folder(source: StoragePaths, destination: StoragePaths) -> int:
    """The media folder was moved or renamed outside the application and chosen again at its new place.

    The old place is gone, so ``migrate_records`` cannot run. Until 1.10.7 the
    new place simply started from the records copy inside the folder. Its file
    records still named the old place, so every photo showed as "파일 없음"
    and no save reconnected them, and favourites, tags and "not duplicates"
    marks made after the last save stayed behind in this PC's records of the
    old place.

    An empty destination or a copy of the original folder's snapshot starts
    with the original local records and keeps favorite and tag edits made at
    the new location. Independent records at the new location stay there.
    The copy inside the folder that this PC wrote itself is remembered as seen,
    so that older copy is not merged back over them (another PC's copy is
    merged as usual). Then every file record under the old folder whose file
    is at the same relative place in the new folder is pointed there. The
    records of the old place stay where they are. Returns how many file
    records were pointed at the new folder.
    """
    from .history import HistoryStore
    from .protection import AccountGuard, ProtectionError

    source = resolve_storage(source.output_dir, source.account, source.separate_accounts)
    destination = resolve_storage(destination.output_dir, destination.account, destination.separate_accounts)
    if source.account != destination.account:
        raise MigrationError("다른 계정의 기록은 합칠 수 없습니다.")
    account_guard = AccountGuard(destination.account, sleep=time.sleep)
    output_guard = OutputGuard(destination.output_dir)
    stage = None
    try:
        account_guard.acquire(respect_cooldown=False)
        output_guard.acquire()
        _recover_relocation(destination, protected=True)
        previous = source.record_dir / _HISTORY_DB
        edits = None
        if (source.record_dir != destination.record_dir and previous.is_file()
                and not _linked(source.record_dir) and not _linked(previous)):
            edits = _moved_destination_edits(source, destination)
        if edits is not None:
            _record_files(source.record_dir)
            destination.record_dir.parent.mkdir(parents=True, exist_ok=True)
            stage = destination.record_dir.parent / (".relocate-" + destination.record_dir.name + "-" + uuid.uuid4().hex)
            stage.mkdir()
            for name in _DATABASES:
                current = source.record_dir / name
                if current.is_file():
                    _backup_database(current, stage / name)    # a checked copy; the original stays
            if edits:
                _apply_moved_mark_edits(stage / _HISTORY_DB, edits)
            written = _snapshot_state(source)
            seen = {}
            for name, state in written.items():
                shared = _snapshot_source(destination, name)
                if shared is not None and _file_state(shared) == state:
                    seen[name] = state
            _publish_records(destination, stage)
            stage = None
            if seen:
                _write_snapshot_state(destination, seen)
        with closing(HistoryStore.for_storage(destination, protected=True)) as store:
            moved = store.adopt_moved_root(source.output_dir)
        _rekey_ai_profile_scope(source, destination)
        try:
            publish_snapshot(destination)
        except (MigrationError, OSError, sqlite3.Error, ValueError):
            pass   # the next save writes the snapshot
        return moved
    except (MigrationError, ProtectionError):
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
        raise MigrationError(_MIGRATION_HELP) from None
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        output_guard.close()
        account_guard.close()


def migrate_records(source: StoragePaths, destination: StoragePaths) -> MigrationResult:
    """Copy/merge one account's records when its selected output changes.

    Media and original databases are never moved. Independent account/output
    locks exclude writers; read-only SQLite backups include committed WAL data.
    A staged directory swap publishes all ledgers together and recovers a crash
    before the swap finishes. No authentication or request state is copied.
    """
    from .protection import AccountGuard, ProtectionError

    source = resolve_storage(source.output_dir, source.account, source.separate_accounts)
    destination = resolve_storage(destination.output_dir, destination.account, destination.separate_accounts)
    if source.account != destination.account:
        raise MigrationError("다른 계정의 기록은 합칠 수 없습니다.")
    if source.record_dir == destination.record_dir:
        return MigrationResult(source.record_dir, destination.record_dir, 0, 0, False)
    if any(destination.output_dir.is_relative_to(source.output_dir / folder) or
           source.output_dir.is_relative_to(destination.output_dir / folder) for folder in _RECORD_FOLDERS):
        raise MigrationError("기록 폴더 안에는 저장 경로를 지정할 수 없습니다.")
    guards = []
    stage = None
    old_catalog = None
    target_catalog = None
    snapshot_copies = []
    try:
        account_guard = AccountGuard(source.account, sleep=time.sleep)
        account_guard.acquire(respect_cooldown=False)
        guards.append(account_guard)
        output_group = None
        for output in sorted({source.output_dir, destination.output_dir}, key=lambda item: os.path.normcase(str(item))):
            guard = OutputGuard(output, group=output_group)
            guard.acquire()
            guards.append(guard)
            output_group = guard if output_group is None else output_group
        if not source.output_dir.is_dir():
            raise MigrationError("이전 저장 폴더에 접근할 수 없어 기록을 옮기지 못했습니다. 연결과 폴더 위치를 확인해 주세요.")
        _recover_relocation(source, protected=True)
        _recover_relocation(destination, protected=True)
        old_files, target_files = _available_databases(source), _available_databases(destination)
        destination.record_dir.parent.mkdir(parents=True, exist_ok=True)
        old_snapshot, old_files = _merge_snapshot_copies(old_files, source, destination.record_dir.parent)
        if old_snapshot is not None:
            snapshot_copies.append(old_snapshot)
        target_snapshot, target_files = _merge_snapshot_copies(target_files, destination, destination.record_dir.parent)
        if target_snapshot is not None:
            snapshot_copies.append(target_snapshot)
        old_catalog, old_files = _archive_only_catalog(old_files, source, destination.record_dir.parent)
        target_catalog, target_files = _archive_only_catalog(target_files, destination, destination.record_dir.parent)
        stage = destination.record_dir.parent / (".relocate-" + destination.record_dir.name + "-" + uuid.uuid4().hex)
        stage.mkdir()
        roots = [str(source.output_dir), str(destination.output_dir)]
        for files, output in ((old_files, source.output_dir), (target_files, destination.output_dir)):
            history = files.get(_HISTORY_DB)
            if history is not None:
                with closing(sqlite3.connect(history.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                    roots.extend(_valid_roots(db, output))
        for name in _DATABASES:
            old, target = old_files.get(name), target_files.get(name)
            if target is not None:
                _backup_database(target, stage / name)
            elif old is not None:
                _backup_database(old, stage / name)
            if old is not None and target is not None and name != _LEGACY_SYNC:
                incoming = stage / (name + ".incoming")
                try:
                    _backup_database(old, incoming)
                    _merge_database(name, stage / name, incoming, allowed_roots=roots)
                finally:
                    incoming.unlink(missing_ok=True)
        history_path = stage / _HISTORY_DB
        if not history_path.is_file():
            from .history import HistoryStore
            with closing(HistoryStore(stage, media_dir=destination.output_dir,
                                      output_dir=destination.output_dir,
                                      legacy_dir=destination.legacy_dir)):
                pass
        with closing(sqlite3.connect(history_path, timeout=1)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS catalog_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
                db.execute("INSERT OR REPLACE INTO catalog_meta(key,value) VALUES ('allowed_media_roots',?)",
                           (json.dumps(sorted(set(roots)), ensure_ascii=False),))
                # New current-root media must be considered even when a prior
                # root's importer had already marked its own scan complete.
                db.execute("DELETE FROM catalog_meta WHERE key='legacy_imported'")
            count = db.execute("SELECT COUNT(*) FROM media").fetchone()[0] if "media" in _tables(db) else 0
            _integrity(db)
        databases = sum((stage / name).is_file() for name in _DATABASES)
        _publish_records(destination, stage)
        stage = None
        _rekey_ai_profile_scope(source, destination)
        try:
            publish_snapshot(destination)
        except (MigrationError, OSError, sqlite3.Error, ValueError):
            pass   # the next save writes the snapshot
        return MigrationResult(source.record_dir, destination.record_dir, databases, count, True)
    except (MigrationError, ProtectionError):
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
        raise MigrationError(_MIGRATION_HELP) from None
    finally:
        try:
            for catalog in (old_catalog, target_catalog, *snapshot_copies):
                if catalog is not None:
                    try:
                        catalog.cleanup()
                    except OSError:
                        pass
            if stage is not None and stage.exists() and not _journal_path(destination).exists():
                try:
                    # In-flight SQLite snapshots can leave sidecars on a failed
                    # backup; remove only this validated, private stage directory.
                    for child in stage.iterdir():
                        if _linked(child) or not child.is_file():
                            raise MigrationError(_MIGRATION_HELP)
                    shutil.rmtree(stage)
                except OSError:
                    pass
        finally:
            for guard in reversed(guards):
                guard.close()


class OutputGuard:
    """Exclude overlapping roots while allowing independent sibling folders.

    The registry mutex is held only during acquisition. OS lifetime locks,
    rather than process IDs or stale metadata, identify active operations.
    Explicitly grouped guards belong to one job managing several old roots.
    """

    def __init__(self, output_dir: Path | str, *, group: OutputGuard | None = None):
        from .protection import state_directory
        self.output_dir = Path(output_dir).resolve()
        key = hashlib.sha256(os.path.normcase(str(self.output_dir)).encode("utf-8")).hexdigest()
        self.path = state_directory() / ("output-" + key + ".lock")
        self._registry = self.path.parent / "output-registry.lock"
        self._group = group._group if group is not None else uuid.uuid4().hex
        self._file = None

    @staticmethod
    def _open(path):
        # Append mode cannot update the metadata after locked byte zero.
        file = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+b")
        try:
            if file.seek(0, os.SEEK_END) == 0:
                file.write(b"\0")
                file.flush()
            file.seek(0)
        except BaseException:
            file.close()
            raise
        return file

    @staticmethod
    def _lock(file):
        file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _check_active_roots(self):
        from .protection import ProtectionError
        for path in self.path.parent.glob("output-*.lock"):
            if path == self.path or not re.fullmatch(r"output-[a-f0-9]{64}\.lock", path.name):
                continue
            with path.open("r+b") as other:
                try:
                    self._lock(other)
                except OSError as error:
                    if error.errno not in {11, 13, 35}:
                        raise
                else:
                    continue  # Inactive metadata cannot block future work.
                # Windows locks byte zero against reads too; metadata starts
                # after that byte so another process can inspect its owner.
                other.seek(1)
                try:
                    data = json.loads(other.read(131073).decode("utf-8"))
                    root = Path(data["output"])
                    group = data["group"]
                    if (data.get("version") != 1 or not root.is_absolute()
                            or not isinstance(group, str) or not re.fullmatch(r"[a-f0-9]{32}", group)):
                        raise ValueError
                except (ValueError, TypeError, KeyError, UnicodeError):
                    raise ProtectionError(OUTPUT_BUSY_HELP) from None
                if group != self._group and (root.is_relative_to(self.output_dir)
                                               or self.output_dir.is_relative_to(root)):
                    raise ProtectionError(OUTPUT_BUSY_HELP)

    def acquire(self) -> None:
        from .protection import ProtectionError
        file, registry = None, None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            registry = self._open(self._registry)
            deadline = time.monotonic() + 0.75
            while True:
                try:
                    self._lock(registry)
                    break
                except OSError as error:
                    if error.errno not in {11, 13, 35} or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            self._check_active_roots()
            file = self._open(self.path)
            self._lock(file)
            file.seek(1)
            file.write(json.dumps({"version": 1, "output": str(self.output_dir), "group": self._group}).encode("utf-8"))
            file.truncate()
            file.flush()
        except OSError as error:
            if file is not None:
                file.close()
            if error.errno in {11, 13, 35}:
                raise ProtectionError(OUTPUT_BUSY_HELP) from None
            raise ProtectionError("저장 작업을 시작할 준비를 하지 못했습니다. Windows 사용자 폴더 권한을 확인해 주세요.") from None
        finally:
            if registry is not None:
                registry.close()
        self._file = file

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None
