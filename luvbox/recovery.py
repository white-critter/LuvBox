"""Salvage rows from a damaged records database without changing it.

SQLite can refuse to read a table whose b-tree pages are out of order (for
example after a cloud-sync tool replaced the file under an open WAL). The rows
themselves are usually intact, so this walks each table's pages from its root
and decodes every cell directly, following the documented file format:
https://www.sqlite.org/fileformat2.html
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import struct
import tempfile
import time
from contextlib import closing
from datetime import datetime
from itertools import groupby
from pathlib import Path
import uuid

from .file_mutex import replace_file
from .file_safety import is_reparse_or_link
from .user_errors import UserFacingError


HISTORY_NAME = ".luvbox-history.sqlite3"
_KEEP_BACKUPS = 7


class RecoveryError(UserFacingError, RuntimeError):
    pass


def _linked(path: Path) -> bool:
    return is_reparse_or_link(path)


def _varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    for index in range(8):
        byte = data[offset + index]
        value = (value << 7) | (byte & 0x7F)
        if byte < 0x80:
            return value, offset + index + 1
    return (value << 8) | data[offset + 8], offset + 9


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value >= 1 << (bits - 1) else value


def _record(payload: bytes) -> list:
    header_size, offset = _varint(payload, 0)
    if not offset <= header_size <= len(payload):
        raise ValueError("invalid record header")
    types = []
    while offset < header_size:
        serial, offset = _varint(payload, offset)
        if offset > header_size:
            raise ValueError("truncated serial type")
        types.append(serial)
    values, position = [], header_size
    for serial in types:
        if serial in (0, 8, 9):
            values.append(None if serial == 0 else serial - 8)
        elif 1 <= serial <= 6:
            size = (1, 2, 3, 4, 6, 8)[serial - 1]
            if position + size > len(payload):
                raise ValueError("truncated integer")
            values.append(_signed(int.from_bytes(payload[position:position + size], "big"), size * 8))
            position += size
        elif serial == 7:
            if position + 8 > len(payload):
                raise ValueError("truncated float")
            values.append(struct.unpack(">d", payload[position:position + 8])[0])
            position += 8
        elif serial >= 12:
            size = (serial - 12) // 2 if serial % 2 == 0 else (serial - 13) // 2
            raw = payload[position:position + size]
            if len(raw) != size:
                raise ValueError("truncated record")
            values.append(raw if serial % 2 == 0 else raw.decode("utf-8"))
            position += size
        else:
            raise ValueError("reserved serial type")
    return values


class _Pages:
    """Read one database page at a time so a large damaged file is not copied into memory."""

    def __init__(self, path: Path):
        self._file = None
        try:
            self._file = open(path, "rb")
            header = self._file.read(100)
            if len(header) < 100 or not header.startswith(b"SQLite format 3\x00"):
                raise RecoveryError("기록 파일 형식이 올바르지 않아 읽을 수 없습니다.")
            size = int.from_bytes(header[16:18], "big")
            self.size = 65536 if size == 1 else size
            if self.size < 512 or (self.size & (self.size - 1)) != 0:
                raise RecoveryError("기록 파일 형식이 올바르지 않아 읽을 수 없습니다.")
            self.usable = self.size - header[20]
            if self.usable < 480:
                raise RecoveryError("기록 파일 형식이 올바르지 않아 읽을 수 없습니다.")
            if int.from_bytes(header[56:60], "big") not in (0, 1):
                raise RecoveryError("지원하지 않는 문자 형식의 기록 파일입니다.")
            self._file.seek(0, os.SEEK_END)
            self.count = self._file.tell() // self.size
        except RecoveryError:
            self.close()
            raise
        except OSError as error:
            self.close()
            raise RecoveryError("기록 파일을 읽지 못했습니다.") from error
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        handle, self._file = self._file, None
        if handle is not None:
            handle.close()

    def page(self, number: int) -> bytes:
        if self._file is None or not 1 <= number <= self.count:
            raise ValueError("page out of range")
        self._file.seek((number - 1) * self.size)
        data = self._file.read(self.size)
        if len(data) != self.size:
            raise ValueError("page out of range")
        return data

    def payload(self, page: bytes, offset: int, size: int) -> bytes:
        """A table-leaf cell's payload, following overflow pages."""
        usable = self.usable
        if size < 0 or offset < 0 or offset >= usable:
            raise ValueError("invalid cell payload")
        local_max = usable - 35
        if size <= local_max:
            if offset + size > usable:
                raise ValueError("invalid cell payload")
            return page[offset:offset + size]
        minimum = (usable - 12) * 32 // 255 - 23
        local = minimum + (size - minimum) % (usable - 4)
        if local > local_max:
            local = minimum
        if offset + local + 4 > usable:
            raise ValueError("invalid cell payload")
        parts = [page[offset:offset + local]]
        remaining = size - local
        following = int.from_bytes(page[offset + local:offset + local + 4], "big")
        seen = set()
        while remaining > 0 and following and following not in seen:
            seen.add(following)
            overflow = self.page(following)
            chunk = overflow[4:4 + min(remaining, usable - 4)]
            parts.append(chunk)
            remaining -= len(chunk)
            following = int.from_bytes(overflow[:4], "big")
        if remaining > 0:
            raise ValueError("overflow chain is incomplete")
        return b"".join(parts)

    def rows(self, root: int):
        """(rowid, values) of every readable cell under a table b-tree root."""
        pending, seen = [root], set()
        while pending:
            number = pending.pop()
            if number in seen:
                continue
            seen.add(number)
            try:
                page = self.page(number)
            except ValueError:
                continue
            start = 100 if number == 1 else 0
            kind = page[start]
            cells = int.from_bytes(page[start + 3:start + 5], "big")
            header = start + (12 if kind == 0x05 else 8)
            if kind == 0x05:
                pending.append(int.from_bytes(page[start + 8:start + 12], "big"))
            elif kind != 0x0D:
                continue
            for index in range(cells):
                try:
                    ptr_end = header + 2 * index + 2
                    if ptr_end > self.usable:
                        break
                    offset = int.from_bytes(page[header + 2 * index:ptr_end], "big")
                    if offset < header + 2 * cells or offset >= self.usable:
                        continue
                    if kind == 0x05:
                        if offset + 4 > self.usable:
                            continue
                        pending.append(int.from_bytes(page[offset:offset + 4], "big"))
                        continue
                    size, offset = _varint(page, offset)
                    rowid, offset = _varint(page, offset)
                    yield rowid, _record(self.payload(page, offset, size))
                except (ValueError, IndexError, UnicodeDecodeError):
                    continue


def salvage(path: Path | str, *, immutable_fallback: bool = False) -> dict:
    """Read every table of a (possibly damaged) database.

    Returns {table: {"columns": [...], "rows": [(rowid, {column: value})]}}.
    Tables SQLite can still read are read normally; damaged ones by pages.
    """
    path = Path(path)

    def _open_readonly(immutable: bool):
        uri = path.as_uri() + ("?mode=ro&immutable=1" if immutable else "?mode=ro")
        conn = sqlite3.connect(uri, uri=True)
        try:
            conn.execute("PRAGMA trusted_schema=OFF")
        except BaseException:
            conn.close()
            raise
        return conn

    connection = None
    pages = None
    try:
        try:
            connection = _open_readonly(False)
            schema = connection.execute(
                "SELECT name,rootpage FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        except sqlite3.OperationalError:
            if not immutable_fallback:
                raise
            if connection is not None:
                connection.close()
                connection = None
            connection = _open_readonly(True)
            schema = connection.execute(
                "SELECT name,rootpage FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        result = {}
        pages = None
        for name, root in schema:
            quoted = name.replace('"', '""')
            table_info = connection.execute(f'PRAGMA table_info("{quoted}")').fetchall()
            columns = [row[1] for row in table_info]
            pk_cols = [row for row in table_info if row[5] > 0]
            primary = ([row[1] for row in pk_cols if str(row[2]).upper() == "INTEGER"]
                       if len(pk_cols) == 1 else [])
            try:
                rows = [(row[0], dict(zip(columns, row[1:])))
                        for row in connection.execute(f'SELECT rowid,* FROM "{quoted}"')]
                method = "sql"
            except sqlite3.DatabaseError:
                if pages is None:
                    pages = _Pages(path)
                rows = []
                for rowid, values in pages.rows(root):
                    if len(values) > len(columns):
                        continue
                    record = dict(zip(columns, values))
                    # An INTEGER PRIMARY KEY is stored as NULL; it is the rowid.
                    for key in primary:
                        if record.get(key) is None:
                            record[key] = rowid
                    rows.append((rowid, record))
                method = "pages"
            result[name] = {"columns": columns, "rows": rows, "method": method}
        return result
    finally:
        if pages is not None:
            pages.close()
        if connection is not None:
            connection.close()


def _integrity(path: Path) -> str:
    connection = sqlite3.connect(path)
    try:
        return connection.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        connection.close()


def rebuild_history(damaged: Path | str, destination: Path | str, *, fallback: Path | str | None = None,
                    skip_unreadable: bool = False, immutable_fallback: bool = False) -> dict:
    """Write a new, verified records database at ``destination``.

    Rows come from ``damaged`` (by pages where needed); rows only found in an
    earlier backup (``fallback``) are added. Each file record keeps its most
    recent version (highest rowid). ``destination`` must not exist yet.
    ``skip_unreadable`` rebuilds from the backup alone when nothing at all can
    be read from ``damaged``. Without that option, a completely unreadable
    damaged catalog can still recover from a verified fallback catalog;
    an unavailable or incomplete fallback never permits an empty rebuild.
    """
    from .history import HistoryStore

    damaged, destination = Path(damaged), Path(destination)
    if _linked(destination) or _linked(destination.parent):
        raise RecoveryError("복구 파일을 만들 위치가 안전한 일반 폴더가 아니어서 복구할 수 없습니다.")
    if destination.exists():
        raise RecoveryError("복구 파일을 만들 위치에 이미 파일이 있습니다.")
    fallback_media_count = None
    warnings = []
    try:
        sources = [salvage(damaged, immutable_fallback=True) if immutable_fallback else salvage(damaged)]
    except (RecoveryError, sqlite3.Error, OSError) as error:
        if skip_unreadable:
            sources = [{}]
        else:
            # A current-name catalog can lose its header/schema too. Do not
            # ignore a usable scoped backup merely because page salvage cannot
            # start, but never turn a lock/access error into a rollback.
            code = (getattr(error, "sqlite_errorcode", 0) or 0) & 0xFF
            msg = str(error).lower()
            damaged_source = isinstance(error, RecoveryError) or (
                isinstance(error, sqlite3.DatabaseError) and (
                    code in {10, 11, 26}
                    or (isinstance(error, sqlite3.OperationalError) and immutable_fallback
                        and "locked" not in msg and "busy" not in msg)
                )
            )
            if not damaged_source:
                raise
            try:
                backup_ok = (fallback is not None and Path(fallback).is_file()
                             and _integrity(Path(fallback)) == "ok")
                recovered = salvage(Path(fallback)) if backup_ok else None
            except (RecoveryError, sqlite3.Error, OSError) as backup_err:
                if isinstance(error, RecoveryError):
                    raise error
                raise RecoveryError("기록 파일을 읽을 수 없고 백업 파일 확인에도 실패했습니다. 원본 기록은 보존했습니다.") from backup_err
            required = {"folder_mode", "tweet_id", "num", "media_type", "path",
                        "status", "record_source", "updated_at"}
            if recovered is None or not required.issubset(recovered.get("media", {}).get("columns", ())):
                if isinstance(error, RecoveryError):
                    raise error
                raise RecoveryError("기록 파일을 읽을 수 없고 사용할 수 있는 백업도 찾지 못했습니다. 원본 기록은 보존했습니다.") from error
            sources = [recovered]
            fallback_media_count = len(recovered["media"]["rows"])
            fallback = None
    if fallback is not None and Path(fallback).is_file():
        try:
            sources.append(salvage(Path(fallback)))
        except (RecoveryError, sqlite3.Error, OSError):
            # Keep rows already read from the damaged catalog. Say that the
            # backup was left out so a successful repair does not hide that.
            warnings.append("이전 백업 기록은 읽지 못해 복구 결과에 포함하지 않았습니다. "
                            "손상된 원본은 그대로 보관했습니다.")
    workspace = Path(tempfile.mkdtemp(prefix=".build-", dir=destination.parent))
    try:
        HistoryStore(workspace).close()
        built = workspace / ".luvbox-history.sqlite3"
        counts = {}
        connection = sqlite3.connect(built)
        try:
            with connection:
                for table in ("media", "runs", "catalog_meta", "likes", "tweets", "missing_choices",
                              "deletion_items", "favorites", "media_tags", "image_hashes",
                              "ai_embeddings", "ai_feedback", "ai_tag_feedback", "ai_unreadable"):
                    target = [row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')]
                    rows = []
                    for source in sources:
                        found = source.get(table)
                        if not found:
                            continue
                        records = found["rows"]
                        if table == "media":
                            latest = {}
                            for rowid, row in records:
                                identity = (row.get("folder_mode"), row.get("tweet_id"), row.get("num"), row.get("media_type"))
                                if identity not in latest or rowid > latest[identity][0]:
                                    latest[identity] = (rowid, row)
                            records = sorted(latest.values(), key=lambda item: item[0])
                        rows.extend(row for _, row in records)
                    if table == "deletion_items":
                        # UUIDs remain stable across folder snapshots. Prefer
                        # a finished/newer receipt to an older pending intent.
                        latest = {}
                        for row in rows:
                            ident = row.get("id")
                            if not isinstance(ident, str) or not ident:
                                continue
                            rank = lambda item: (bool(item.get("finished_at")),
                                                 item.get("finished_at") or item.get("created_at") or "")
                            if ident not in latest or rank(row) > rank(latest[ident]):
                                latest[ident] = row
                        rows = list(latest.values())
                    if not rows:
                        counts[table] = 0
                        continue
                    before = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                    # Old backups (and page-salvaged rows predating ALTER
                    # TABLE) omit newer columns. Let SQLite apply defaults;
                    # an explicit corrupt NULL must still fail constraints.
                    # Batch consecutive equal shapes to retain source order:
                    # current rows win over duplicate fallback rows.
                    for columns, batch in groupby(rows, lambda row: tuple(name for name in target if name in row)):
                        if not columns:
                            continue
                        statement = (f'INSERT OR IGNORE INTO "{table}" (' + ",".join(f'"{name}"' for name in columns) +
                                     ") VALUES (" + ",".join("?" for _ in columns) + ")")
                        connection.executemany(statement, ([row[name] for name in columns] for row in batch))
                    counts[table] = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] - before
                # A catalog from before multi-label teaching holds only single answers. The fresh
                # catalog above was marked as converted while it was still empty, so convert here.
                from .storage import _feedback_to_tag_feedback, _reconcile_tag_feedback
                _feedback_to_tag_feedback(connection, connection.execute(
                    "SELECT folder_mode, tweet_id, num, media_type, category, updated_at FROM ai_feedback").fetchall())
                _reconcile_tag_feedback(connection)
                connection.execute(
                    "DELETE FROM catalog_meta WHERE key IN ('ai_scored_rules_version','ai_scored_model_id')")
                counts["ai_tag_feedback"] = connection.execute('SELECT COUNT(*) FROM "ai_tag_feedback"').fetchone()[0]
                if fallback_media_count is not None and counts["media"] != fallback_media_count:
                    # The fallback is the only readable source. Its rows must
                    # all survive the real schema's constraints; IGNORE must
                    # not turn a malformed backup into an apparently healthy
                    # empty/partial replacement for the preserved catalog.
                    raise RecoveryError("백업의 저장 기록을 온전히 복원하지 못했습니다. 원본 기록은 보존했습니다.")
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            connection.execute("PRAGMA journal_mode=DELETE")
        finally:
            connection.close()
        if _integrity(built) != "ok":
            raise RecoveryError("복구한 기록 파일을 확인하지 못했습니다. 원본 기록은 보존했습니다.")
        replace_file(built, destination)
        result = {"counts": counts, "methods": {name: table["method"] for name, table in sources[0].items()}}
        if warnings:
            result["warnings"] = warnings
        return result
    except RecoveryError:
        raise
    except sqlite3.Error as exc:
        raise RecoveryError("복구 파일을 만드는 중 오류가 발생했습니다. 원본 기록은 보존했습니다.") from exc
    finally:
        for leftover in sorted(workspace.glob("*"), reverse=True):
            leftover.unlink(missing_ok=True)
        workspace.rmdir()


def backup_directory() -> Path:
    """Backups live on this PC, outside any synced media folder."""
    from .protection import state_directory
    return state_directory().parent / "backups"


def _catalog_backups(account: str, record_dir: Path | str | None = None) -> Path:
    folder = backup_directory() / "catalog" / account
    if record_dir is None:
        return folder  # Retain access to old, unscoped backups.
    identity = os.path.normcase(str(Path(record_dir).expanduser().resolve()))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return folder / ("catalog-" + digest)


def latest_backup(account: str, record_dir: Path | str | None = None) -> Path | None:
    folders = [_catalog_backups(account, record_dir)]
    if record_dir is not None:
        # Renaming the app-data root preserves backup folders, but their scope
        # hash was computed from the original absolute record directory.
        app = backup_directory().parent
        current = Path(record_dir).expanduser().resolve()
        if app.name.lower() == "luvbox" and current.is_relative_to(app / "records"):
            previous = app.with_name("XlikeSaver") / current.relative_to(app)
            identity = os.path.normcase(str(previous))
            digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
            folders.append(backup_directory() / "catalog" / account / ("catalog-" + digest))
    found = [path for folder in folders for path in folder.glob("history-*.sqlite3")]
    return max(found, key=lambda path: (path.name, path.stat().st_mtime_ns)) if found else None


def backup_catalog(record_dir: Path | str, account: str) -> Path | None:
    """Keep one verified copy of the records per day (the last seven days).

    A damaged database is never copied over a good backup.
    """
    live = Path(record_dir) / HISTORY_NAME
    if _linked(live) or not live.is_file():
        return None
    folder = _catalog_backups(account, record_dir)
    folder.mkdir(parents=True, exist_ok=True)
    day = datetime.now().strftime("%Y%m%d")
    target = folder / f"history-{day}.sqlite3"
    if _linked(folder) or _linked(target):
        return None
    temporary = folder / f".history-{day}-{uuid.uuid4().hex[:8]}.partial"
    temporary.unlink(missing_ok=True)
    start = time.monotonic()
    stall_deadline = start + 5
    hard_deadline = start + 120
    last_remaining = None

    def progress(status, remaining, total):
        nonlocal stall_deadline, last_remaining
        # Connection.timeout does not bound backup's own SQLITE_BUSY retries;
        # keep copying while pages advance, abort after 5s stalled or 120s total.
        now = time.monotonic()
        progressed = (last_remaining is None and remaining < total) or (
            last_remaining is not None and remaining < last_remaining)
        last_remaining = remaining if last_remaining is None else min(last_remaining, remaining)
        if progressed:
            stall_deadline = now + 5
        if now > stall_deadline or now > hard_deadline:
            raise sqlite3.OperationalError("기록 백업 제한 시간을 초과했습니다. 다음 저장 때 다시 시도합니다.")

    try:
        with (closing(sqlite3.connect(live.as_uri() + "?mode=ro", uri=True, timeout=5)) as source,
              closing(sqlite3.connect(temporary)) as copy):
            source.backup(copy, pages=256, progress=progress, sleep=0.05)
            copy.execute("PRAGMA journal_mode=DELETE")
            healthy = copy.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        if not healthy:
            return None
        replace_file(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    for old in sorted(folder.glob("history-*.sqlite3"))[:-_KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    return target


def _install_rebuilt_history(rebuilt: Path, target: Path) -> None:
    # The old sidecars can contain committed rows absent from the database file.
    # Keep them on the same volume until the replacement succeeds.
    held = []
    try:
        for suffix in ("-wal", "-shm"):
            sidecar = target.with_name(target.name + suffix)
            holding = target.with_name(rebuilt.name + ".previous" + suffix)
            try:
                sidecar.rename(holding)
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise RecoveryError(
                    "다른 작업이 기록 파일을 사용 중이라 복구할 수 없습니다. "
                    "LuvBox 창과 다른 작업을 닫은 뒤 다시 시도해 주세요."
                ) from exc
            held.append((sidecar, holding))
        replace_file(rebuilt, target)
    except BaseException:
        restore_error = None
        for sidecar, holding in reversed(held):
            try:
                holding.rename(sidecar)
            except OSError as exc:
                restore_error = exc
        if restore_error is not None:
            raise RecoveryError("기록을 원래 위치로 되돌리지 못했습니다. 복구 전 기록은 보관했습니다.") from restore_error
        raise
    for _, holding in held:
        try:
            holding.unlink(missing_ok=True)
        except OSError:
            pass


def repair_history(record_dir: Path | str, account: str) -> dict:
    """Replace a damaged records database with a rebuilt, verified one.

    The damaged files are kept first; media files and download archives are
    never touched. Returns row counts and where the damaged copy was kept.
    """
    from .storage import _OLD_DATABASES

    record_dir = Path(record_dir)
    if _linked(record_dir):
        raise RecoveryError("기록 폴더가 안전한 일반 폴더가 아니어서 복구할 수 없습니다.")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = HISTORY_NAME
    legacy = record_dir / _OLD_DATABASES[HISTORY_NAME]
    if not (record_dir / HISTORY_NAME).is_file() and legacy.is_file() and not _linked(legacy):
        # A catalog already damaged before the rename was never copied to its
        # new name. Salvage it from the old name; that file stays where it is.
        name = legacy.name
    for candidate_name in {HISTORY_NAME, name}:
        for suffix in ("", "-wal", "-shm"):
            if _linked(record_dir / (candidate_name + suffix)):
                raise RecoveryError("기록 파일 경로에 연결 항목이 있어 복구할 수 없습니다.")
    kept_base = backup_directory() / f"{account}-{stamp}-damaged"
    kept = kept_base
    suffix_num = 1
    while kept.exists():
        kept = kept_base.with_name(f"{kept_base.name}-{suffix_num}")
        suffix_num += 1
    kept.mkdir(parents=True)
    for suffix in ("", "-wal", "-shm"):
        source = record_dir / (name + suffix)
        if source.is_file():
            shutil.copy2(source, kept / source.name)
    work = kept / "work"
    work.mkdir()
    rebuilt = record_dir.parent / f".luvbox-history.repaired-{stamp}-{os.getpid()}-{uuid.uuid4().hex}.sqlite3"
    try:
        for suffix in ("", "-wal", "-shm"):
            source = kept / (name + suffix)
            if source.is_file():
                # SQLite finds a WAL only beside the database name it belongs to.
                shutil.copy2(source, work / (HISTORY_NAME + suffix))
        # Bring committed changes still in the WAL into the copy's pages.
        try:
            with closing(sqlite3.connect(work / HISTORY_NAME)) as connection:
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            # Read-only salvage may still see the committed changes in the copied WAL.
            pass
        # Old account-only backups cannot identify their output folder. Keep
        # them intact, but never mix an unrelated catalog into this repair.
        # An old-name file stays in place, so a copy SQLite cannot read at all
        # must not block the backup-only rebuild that worked before.
        result = rebuild_history(work / HISTORY_NAME, rebuilt, fallback=latest_backup(account, record_dir),
                                 skip_unreadable=name != HISTORY_NAME, immutable_fallback=True)
        _install_rebuilt_history(rebuilt, record_dir / HISTORY_NAME)
    finally:
        rebuilt.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)
    result["kept"] = str(kept)
    return result


def repair_records(account: str, output_dir: Path | str, separate_accounts: bool = False) -> dict:
    """Repair the records of one account and save folder, as ``repair_history`` does.

    It holds the locks a save holds, so no worker writes these records meanwhile.
    """
    from .protection import AccountGuard
    from .storage import MigrationError, OutputGuard, publish_snapshot, resolve_storage

    paths = resolve_storage(output_dir, account, separate_accounts)
    account_guard = AccountGuard(paths.account, sleep=lambda *_: None)
    account_guard.acquire(respect_cooldown=False)
    try:
        output_guard = OutputGuard(paths.output_dir)
        output_guard.acquire()
        try:
            result = repair_history(paths.record_dir, paths.account)
            # A moved folder is not recreated just for the records copy.
            if paths.output_dir.is_dir():
                try:
                    publish_snapshot(paths)
                except (MigrationError, OSError, sqlite3.Error, ValueError):
                    pass  # the next save writes it again
        finally:
            output_guard.close()
    finally:
        account_guard.close()
    return result
