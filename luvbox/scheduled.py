"""Unattended save with the app's saved settings, for Windows Task Scheduler.

`LuvBox.exe --run-saved` checks only new likes (quick scan) and falls back
to a complete scan by itself when the previous run did not finish. It uses the
encrypted managed connection. Output
goes to a log file because a windowed executable has no console.

The app registers the daily task itself (Windows' ScheduledTasks module), so
it can also run on battery and catch up after the PC was off at that time.

The task runs the launcher (the LuvBox.exe the person keeps), not the copy the
launcher unpacked for one version: an update replaces the launcher in place,
so the same task keeps working and runs the new version. The launcher passes
`--run-saved` through and returns this program's exit code.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from threading import Event
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .file_mutex import replace_file
from .launcher import program_path, spawn_detached
from .settings import AppDataError, app_directory, load_settings
from .user_errors import UserFacingError, UserValueError, safe_ui_error


TASK_NAME = "LuvBox 자동 저장"
# Builds before the LuvBox name registered the same task under this name.
_LEGACY_TASKS = ("XlikeSaver 자동 저장",)
_KEEP_LOGS = 30
_KOREA = timezone(timedelta(hours=9))
_TIME = re.compile(r"([01]?[0-9]|2[0-3]):([0-5][0-9])\Z")
_SCHEDULE_HELP = "Windows 자동 실행 예약을 설정하지 못했습니다. 잠시 뒤 다시 시도해 주세요. (회사·학교 PC에서는 관리자 제한으로 막혀 있을 수 있습니다.)"


class ScheduleError(UserFacingError, RuntimeError):
    """A fixed message about Task Scheduler; PowerShell output is never shown."""


def log_directory() -> Path:
    return app_directory() / "logs"


def last_run_path() -> Path:
    return app_directory() / "last-scheduled.json"


def launch_parts() -> tuple[str, str]:
    """The program and arguments Task Scheduler runs for this installation."""
    if getattr(sys, "frozen", False):
        # The launcher's path stays the same across updates; this program's does not.
        return program_path(), "--run-saved"
    executable = Path(sys.executable)
    windowless = executable.with_name("pythonw.exe")
    entry = Path(__file__).resolve().parents[1] / "entry.py"
    return str(windowless if windowless.is_file() else executable), f'"{entry}" --run-saved'


def app_command() -> list[str]:
    """Open the normal app window."""
    if getattr(sys, "frozen", False):
        return [program_path()]
    program, _ = launch_parts()
    return [program, str(Path(__file__).resolve().parents[1] / "entry.py")]


def normal_time(value: str) -> str:
    match = _TIME.fullmatch(str(value).strip())
    if not match:
        raise UserValueError("실행 시각은 09:00처럼 24시간 형식으로 입력해 주세요.")
    return f"{int(match[1]):02d}:{match[2]}"


def _powershell(script: str, cancel: Event | None = None, **values: str) -> str:
    """Run a fixed script; user values only travel as environment variables."""
    executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    environment = os.environ.copy()
    environment.update({"XLS_" + key.upper(): value for key, value in values.items()})
    script = ("$ErrorActionPreference = 'Stop'\n"
              "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n" + script)
    command = [str(executable), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if cancel is None:
        try:
            result = subprocess.run(
                command, env=environment, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                creationflags=flags)
        except (OSError, subprocess.SubprocessError):
            raise ScheduleError(_SCHEDULE_HELP) from None
        if result.returncode:
            raise ScheduleError(_SCHEDULE_HELP)
        return result.stdout.decode("utf-8", errors="replace").strip()
    try:
        process = subprocess.Popen(
            command, env=environment, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    except OSError:
        raise ScheduleError(_SCHEDULE_HELP) from None
    deadline = time.monotonic() + 60
    with process:
        try:
            while True:
                if cancel.is_set():
                    raise ScheduleError(_SCHEDULE_HELP)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ScheduleError(_SCHEDULE_HELP)
                try:
                    stdout, _ = process.communicate(timeout=min(0.05, remaining))
                    break
                except subprocess.TimeoutExpired:
                    pass
        except ScheduleError:
            try:
                process.kill()
                process.communicate(timeout=1)
            except (OSError, subprocess.SubprocessError):
                pass
            raise
    if process.returncode:
        raise ScheduleError(_SCHEDULE_HELP)
    return stdout.decode("utf-8", errors="replace").strip()


_TASK_LOOKUP_SCRIPT = r"""
function Get-LuvBoxTask([string]$candidate) {
    try {
        # LuvBox registers in the root; names can be reused in other folders.
        Get-ScheduledTask -TaskName $candidate -TaskPath '\' -ErrorAction Stop
    } catch {
        # A missing task is normal. A scheduler/permission failure is not:
        # treating it as absent could overwrite an existing task on retry.
        if ($_.CategoryInfo.Category -eq [System.Management.Automation.ErrorCategory]::ObjectNotFound -and
                $_.FullyQualifiedErrorId -match '^CmdletizationQuery_NotFound(?:_TaskName)?,') {
            return $null
        }
        throw
    }
}
"""

_STATUS_SCRIPT = _TASK_LOOKUP_SCRIPT + r"""
$name = $env:XLS_TASK
$task = Get-LuvBoxTask $name
if (-not $task) {
    foreach ($candidate in ($env:XLS_LEGACY -split '\|')) {
        if ($candidate) { $task = Get-LuvBoxTask $candidate }
        if ($task) { $name = $candidate; break }
    }
}
if (-not $task) { '{"registered": false}'; exit 0 }
$info = Get-ScheduledTaskInfo -TaskName $name -TaskPath '\'
$action = $task.Actions | Select-Object -First 1
$trigger = $task.Triggers | Select-Object -First 1
function Stamp($value) { if ($value -and $value.Year -gt 2000) { $value.ToString('s') } else { '' } }
[pscustomobject]@{
    registered = $true
    name = $name
    program = [string]$action.Execute
    arguments = [string]$action.Arguments
    start = [string]$trigger.StartBoundary
    enabled = [bool]$trigger.Enabled -and ($task.State -ne 'Disabled')
    running = $task.State -eq 'Running'
    catch_up = [bool]$task.Settings.StartWhenAvailable
    on_battery = -not [bool]$task.Settings.DisallowStartIfOnBatteries
    last_run = Stamp $info.LastRunTime
    next_run = Stamp $info.NextRunTime
} | ConvertTo-Json -Compress
"""

_REGISTER_SCRIPT = _TASK_LOOKUP_SCRIPT + r"""
$legacyTasks = @()
foreach ($old in ($env:XLS_LEGACY -split '\|')) {
    if ($old -and (Get-LuvBoxTask $old)) { $legacyTasks += $old }
}
$action = New-ScheduledTaskAction -Execute $env:XLS_PROGRAM -Argument $env:XLS_ARGUMENTS
# Start tomorrow if today's time has passed: with StartWhenAvailable, a start
# in the past would otherwise count as missed and run at once.
$at = [datetime]::ParseExact($env:XLS_TIME, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)
if ($at -le (Get-Date)) { $at = $at.AddDays(1) }
$trigger = New-ScheduledTaskTrigger -Daily -At $at
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 12)
Register-ScheduledTask -TaskName $env:XLS_TASK -TaskPath '\' -Action $action -Trigger $trigger -Settings $settings `
    -Description $env:XLS_DESCRIPTION -Force | Out-Null
# One daily task: remove the one registered under the app's former name.
foreach ($old in $legacyTasks) {
    Unregister-ScheduledTask -TaskName $old -TaskPath '\' -Confirm:$false
}
"""

_UNREGISTER_SCRIPT = _TASK_LOOKUP_SCRIPT + r"""
$found = @()
foreach ($name in @($env:XLS_TASK) + ($env:XLS_LEGACY -split '\|')) {
    if ($name -and (Get-LuvBoxTask $name)) { $found += $name }
}
foreach ($name in $found) {
    Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false
}
"""


def task_status(cancel: Event | None = None) -> dict:
    """What is registered: program, daily time, and whether it is this app."""
    try:
        data = json.loads(_powershell(_STATUS_SCRIPT, cancel=cancel, task=TASK_NAME, legacy="|".join(_LEGACY_TASKS)))
    except ValueError:
        raise ScheduleError(_SCHEDULE_HELP) from None
    # Only an explicit false from the scheduler means that no task exists.
    # Incomplete output must not authorize replacement of an unknown task.
    if not isinstance(data, dict) or type(data.get("registered")) is not bool:
        raise ScheduleError(_SCHEDULE_HELP)
    if not data["registered"]:
        return {"registered": False}
    if (any(type(data.get(key)) is not bool for key in ("enabled", "running", "catch_up", "on_battery"))
            or any(not isinstance(data.get(key), str) for key in
                   ("name", "program", "arguments", "start", "last_run", "next_run"))):
        raise ScheduleError(_SCHEDULE_HELP)
    program, arguments = launch_parts()
    start = str(data.get("start") or "")
    found = re.search(r"T(\d\d):(\d\d)", start)
    registered = str(data.get("program") or "")
    return {"registered": True, "program": registered,
            "name": str(data.get("name") or TASK_NAME), "arguments": str(data.get("arguments") or ""),
            "current": os.path.normcase(registered) == os.path.normcase(program) and
                       str(data.get("arguments") or "") == arguments and
                       str(data.get("name") or TASK_NAME) == TASK_NAME,
            "time": f"{found[1]}:{found[2]}" if found else "",
            "enabled": bool(data.get("enabled")), "running": bool(data.get("running")),
            "catch_up": bool(data.get("catch_up")),
            "on_battery": bool(data.get("on_battery")),
            "last_run": str(data.get("last_run") or ""), "next_run": str(data.get("next_run") or "")}


def register_task(time_of_day: str) -> None:
    """Register or replace the daily task for this executable."""
    program, arguments = launch_parts()
    _powershell(_REGISTER_SCRIPT, task=TASK_NAME, program=program, arguments=arguments,
                time=normal_time(time_of_day), description="러브박스(LuvBox): 새 좋아요를 매일 저장합니다.",
                legacy="|".join(_LEGACY_TASKS))


def unregister_task() -> None:
    _powershell(_UNREGISTER_SCRIPT, task=TASK_NAME, legacy="|".join(_LEGACY_TASKS))


def last_run() -> dict | None:
    """The last scheduled run's outcome as recorded by run_saved."""
    try:
        data = json.loads(last_run_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not data.get("seen"):
        try:
            acknowledged = json.loads(_last_run_seen_path(data).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            acknowledged = None
        if isinstance(acknowledged, dict) and acknowledged.get("outcome") == _outcome_identity(data):
            data["seen"] = True
    return data


def _last_run_seen_path(outcome: dict) -> Path:
    # Distinct runs get distinct markers: a delayed older window cannot
    # replace the acknowledgment already written by a newer window.
    directory = last_run_path().parent / "last-scheduled-seen"
    return directory / (_outcome_identity(outcome) + ".json")


def _outcome_identity(data: dict) -> str:
    # The legacy seen field describes an acknowledgment, not the run itself.
    outcome = {key: value for key, value in data.items() if key != "seen"}
    encoded = json.dumps(outcome, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _prune_seen_markers(directory: Path, *, keep: int = _KEEP_LOGS) -> None:
    try:
        entries = [path for path in directory.iterdir() if path.suffix == ".json" and path.is_file()]
        entries.sort(key=lambda path: path.stat().st_mtime_ns)
        for old in entries[:-keep]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def mark_last_run_seen(outcome: dict | None = None) -> None:
    """Acknowledge the displayed run without rewriting a newer run's result."""
    data = last_run() if outcome is None else outcome
    if data is not None and not data.get("seen"):
        target = _last_run_seen_path(data)
        _write_last_run_json(target, {"outcome": _outcome_identity(data)})
        _prune_seen_markers(target.parent)


def _write_last_run(data: dict) -> None:
    _write_last_run_json(last_run_path(), data)
    _prune_seen_markers(last_run_path().parent / "last-scheduled-seen")


def _write_last_run_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=path.stem + "-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
        replace_file(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _options_from_settings(settings: dict, full: bool):
    from .core import JobOptions, _normal_account

    account, output = settings.get("account"), settings.get("output_dir")
    if not isinstance(account, str) or not account.strip() or not isinstance(output, str) or not output.strip():
        raise UserValueError("저장된 설정이 없습니다. 앱에서 한 번 저장을 실행한 뒤 예약 실행을 사용해 주세요.")
    locations = settings.get("record_locations")
    if isinstance(locations, dict):
        recorded = locations.get(_normal_account(account))
        if (isinstance(recorded, str) and recorded.strip() and
                Path(recorded).expanduser().resolve() != Path(output).expanduser().resolve()):
            # The window moves an account's records when its folder changes.
            # Never start in a folder whose records have not been moved yet.
            raise UserValueError("저장 폴더 변경이 끝나지 않았습니다. 앱에서 저장 폴더를 확인한 뒤 다시 시도해 주세요.")
    from .storage import missing_media_help, resolve_storage, saved_media_missing
    try:
        paths = resolve_storage(output, account, settings.get("separate_accounts", False) is True)
    except ValueError:
        paths = None   # JobOptions.validate below names the invalid setting
    if paths is not None and saved_media_missing(paths):
        # Never start a second, empty library in place of a moved folder.
        raise UserValueError("자동 저장을 건너뛰었습니다. " + missing_media_help(paths))
    size = settings.get("max_video_mb", 200)
    folder_mode = settings.get("folder_mode", "flat")
    return JobOptions(
        account=account, output_dir=output,
        folder_mode=folder_mode if isinstance(folder_mode, str) else "",
        scan_mode="full" if full else "quick",
        include_videos=settings.get("include_videos", True) is not False,
        include_gifs=settings.get("include_gifs", True) is not False,
        max_video_mb=size if isinstance(size, int) and not isinstance(size, bool) else -1,
        separate_accounts=settings.get("separate_accounts", False) is True,
        gif_format=settings.get("gif_format", "gif"),
        gif_size=settings.get("gif_size", "original"),
        # This worker is unattended; GUI confirmation preferences never apply.
        confirm_each=False,
        unsaved_previews=True,
        record_device="PC",
    ).validate()


def _prune_logs(directory: Path) -> None:
    logs = sorted(directory.glob("scheduled-*.log"))
    for old in logs[:-_KEEP_LOGS]:
        try:
            old.unlink()
        except OSError:
            pass


def _busy(message: str) -> bool:
    """Another save of the same account or folder was already running."""
    from .protection import _BUSY_HELP
    from .storage import OUTPUT_BUSY_HELP
    return message in {_BUSY_HELP, OUTPUT_BUSY_HELP}


def _failure_text(outcome: dict) -> str:
    when = str(outcome.get("finished_at", ""))[:16].replace("T", " ")
    if outcome.get("status") == "finished":
        # The run finished, but every new media it tried failed for the first time.
        heading = f"{when} 자동 저장에서 새 미디어를 하나도 받지 못했습니다."
    else:
        heading = f"{when} 자동 저장을 마치지 못했습니다."
    return f"{heading}\n\n{outcome.get('message', '')}"


def _notify_failure(outcome: dict) -> None:
    """Tell the signed-in user right away; a scheduled run has no window."""
    try:
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QApplication, QMessageBox

        application = QApplication.instance() or QApplication([])
        if not isinstance(application, QApplication):
            return
        dialog = QMessageBox()
        dialog.setWindowTitle("LuvBox 자동 저장 실패")
        dialog.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1] / "assets/icons/luvbox.ico")))
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(_failure_text(outcome))
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        open_button = dialog.addButton("앱 열기", QMessageBox.ButtonRole.AcceptRole)
        close_button = dialog.addButton("닫기", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(close_button)
        auto_close = QTimer(dialog)
        auto_close.setSingleShot(True)
        auto_close.timeout.connect(dialog.accept)
        auto_close.start(5 * 60 * 1000)
        dialog.exec()
        if dialog.clickedButton() is open_button:
            spawn_detached(app_command())
    except Exception:
        pass


def _remember_outcome(outcome: dict) -> None:
    """Keep a paged history as well as the compatible last-run notification."""
    from .activity import ActivityError, record_outcome

    try:
        record_outcome(outcome, origin="scheduled", account=outcome.get("account", ""),
                       output_dir=outcome.get("output_dir", ""), started_at=outcome.get("started_at", ""))
    except ActivityError:
        # A successful save remains successful, but the last-result view can
        # still tell the person the independent history could not be written.
        outcome["history_error"] = "실행 기록을 보관하지 못했습니다. LuvBox 기록 폴더의 권한과 디스크 여유 공간을 확인해 주세요."
    try:
        _write_last_run(outcome)
    except (OSError, ValueError):
        pass


# An unattended run classifies what it saved, but does not stay busy with a large backlog:
# the app continues with the rest when it is opened.
_CLASSIFY_SECONDS = 600


def _classify_saved(options, write) -> None:
    """Give the photos this run saved their AI tags, when the model is already on this PC.

    The AI tags and what they learned come from the shared AI profile, the same
    the window uses. Never part of the run's outcome: the files are saved, and
    anything left is classified when the app is opened. Nothing is downloaded for this.
    """
    try:
        from .clip_model import model_file_present

        if not model_file_present():
            return
        import threading

        from .duplicates import ScanCancelled
        from .qt_library import LibraryRepository, _Request

        repository = LibraryRepository()
        repository.configure(_Request(1, options.account, options.output_dir, bool(options.separate_accounts)))
        limit = threading.Timer(_CLASSIFY_SECONDS, repository._ai_cancel.set)
        limit.daemon = True
        limit.start()
        try:
            count = repository.scan_ai_tags(1, download=False)
            write(f"AI 분류 · 새 사진 {count}장에 분류를 붙였습니다")
        except ScanCancelled:
            write("AI 분류 · 오래 걸려 멈췄습니다. 남은 사진은 앱을 열면 이어서 분류합니다.")
        finally:
            limit.cancel()
            repository.configure(None)
    except Exception:
        write("AI 분류를 마치지 못했습니다. 저장한 파일에는 영향이 없습니다.")


def run_saved(*, full: bool = False) -> int:
    """Run once and return the worker's exit code; 1 when nothing could start."""
    outcome = {"run_id": uuid.uuid4().hex, "started_at": datetime.now(_KOREA).isoformat(timespec="seconds"),
               "status": "error", "saved": 0, "skipped": 0, "size_skipped": 0, "visited": 0,
               "message": "", "account": "", "output_dir": "", "log": "", "seen": False}

    def cannot_start(message):
        outcome.update(finished_at=datetime.now(_KOREA).isoformat(timespec="seconds"), message=message,
                       code=1, failed=True, busy=False)
        _remember_outcome(outcome)
        _notify_failure(outcome)
        return 1

    try:
        directory = log_directory()
    except AppDataError as exc:
        # Nothing can be logged without the data folder; say why right away
        # instead of ending in an unhandled error.
        return cannot_start(f"{exc}\n\n앱을 열어 LuvBox 기록 폴더를 정리해 주세요.")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(_KOREA).strftime("%Y%m%d-%H%M%S-%f")
        # Two processes can reach here before the worker claims its save lock.
        path = directory / f"scheduled-{stamp}-{outcome['run_id']}.log"
        stream = path.open("x", encoding="utf-8")
    except OSError:
        return cannot_start("자동 저장 기록을 만들지 못했습니다. LuvBox 기록 폴더의 저장 권한과 디스크 여유 공간을 확인해 주세요.")
    outcome["log"] = str(path)
    log_failed = False
    code = 1
    # Failed media the unsaved list did not hold before this run.
    failed_new = 0
    try:
        def write(text: str) -> None:
            nonlocal log_failed
            if log_failed:
                return
            try:
                stream.write(datetime.now(_KOREA).strftime("%H:%M:%S") + "  " + text + "\n")
                stream.flush()
            except (OSError, UnicodeError):
                log_failed = True

        def emit(event: dict) -> None:
            # Events are already secret-free; progress and per-file skips are
            # omitted so a large library does not produce a huge log.
            nonlocal failed_new
            kind = event.get("type")
            if kind == "log":
                write(str(event.get("message", "")))
            elif kind == "saved":
                write("저장 · " + str(event.get("path", "")))
            elif kind == "size-skipped":
                write("용량 초과로 건너뜀 · " + str(event.get("filename", "")))
            elif kind == "failed":
                write("저장하지 못함 · " + str(event.get("filename", "")))
            elif kind == "finished":
                outcome.update(status=str(event.get("status") or "error"), saved=int(event.get("saved") or 0),
                               skipped=int(event.get("skipped") or 0), size_skipped=int(event.get("size_skipped") or 0),
                               failed_media=int(event.get("failed_media") or 0), visited=int(event.get("visited") or 0), message=str(event.get("message", "")),
                               retry_at=str(event.get("retry_at") or ""), history_run_id=event.get("history_run_id"))
                failed_new = int(event.get("failed_new_media") or 0)
                status_text = {"finished": "완료", "stopped": "중단", "error": "실패",
                               "interrupted": "중단"}.get(str(event.get("status") or ""), str(event.get("status") or ""))
                write(f"종료 · {status_text} · 저장 {event.get('saved', 0)}개 · 기존 {event.get('skipped', 0)}개 · "
                      f"용량 초과 {event.get('size_skipped', 0)}개 · 저장 실패 {event.get('failed_media', 0)}개")
                write(str(event.get("message", "")))
                if event.get("retry_at"):
                    retry_text = str(event["retry_at"])
                    try:
                        retry_text = datetime.fromisoformat(retry_text).strftime("%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        pass
                    write("요청을 다시 시도할 수 있는 시각 (한국 시간) · " + retry_text)

        write("예약 실행 시작 · " + ("전체 목록 다시 확인" if full else "새 좋아요만 빠르게 확인"))
        try:
            if log_failed:
                raise OSError("log write failed")
            settings = load_settings(strict=True)
            outcome.update(account=settings.get("account", "") if isinstance(settings.get("account"), str) else "",
                           output_dir=settings.get("output_dir", "") if isinstance(settings.get("output_dir"), str) else "")
            options = _options_from_settings(settings, full)
        except ValueError as exc:
            # Only explicit UserFacingError messages reach this handler.
            msg = safe_ui_error(exc, "설정을 확인하지 못했습니다. 저장 위치와 옵션을 다시 확인해 주세요.")
            write(msg)
            outcome["message"] = msg
            code = 1
        except AppDataError:
            outcome["message"] = "저장 설정을 읽지 못했습니다. 앱을 열어 설정과 LuvBox 기록 폴더의 권한을 확인해 주세요."
            write(outcome["message"])
            code = 1
        except OSError:
            outcome["message"] = ("자동 저장 기록을 만들지 못했습니다. LuvBox 기록 폴더의 저장 권한과 디스크 여유 공간을 확인해 주세요."
                                  if log_failed else "저장된 설정의 폴더 경로를 확인하지 못했습니다. 앱에서 저장 폴더를 확인해 주세요.")
            write(outcome["message"])
            code = 1
        else:
            from .core import run_worker

            outcome.update(account=options.account, output_dir=options.output_dir)
            try:
                code = run_worker(options, emit)
            except Exception:
                code = 1
                outcome.update(status="error", message="자동 저장을 마치지 못했습니다. 앱에서 연결 상태와 저장 폴더를 확인해 주세요.")
            else:
                if code == 0 and outcome["saved"] and settings.get("auto_classify") is not False:
                    _classify_saved(options, write)
    finally:
        try:
            stream.close()
        except (OSError, UnicodeError):
            log_failed = True
    try:
        _prune_logs(directory)
    except OSError:
        pass
    busy = _busy(outcome["message"])
    if log_failed:
        if code == 0 and outcome["status"] == "finished":
            outcome["status"] = "partial"
        if "자동 저장 기록을 만들지 못했습니다" not in outcome["message"]:
            outcome["message"] = (outcome["message"] + " 자동 저장 상세 기록을 끝까지 남기지 못했습니다. "
                                  "LuvBox 기록 폴더의 권한과 디스크 여유 공간을 확인해 주세요.").strip()
    failed = ((code != 0 or outcome["status"] == "error") and not busy) or log_failed
    # Media that failed on their own are listed and do not fail the run. Every
    # new media failing with nothing saved is still worth the dialog, once:
    # the same listed failures on later days are not.
    failed = failed or (code == 0 and outcome["status"] == "finished" and not outcome["saved"] and failed_new > 0)
    outcome.update(finished_at=datetime.now(_KOREA).isoformat(timespec="seconds"), code=code,
                   failed=failed, busy=busy, log=str(path), seen=False)
    _remember_outcome(outcome)
    if failed:
        _notify_failure(outcome)
    return code
