"""Save, save again, scheduled save and lost connections, with the real program against `tests/fake_x.py`.

    python tests/check_save_cycle.py --work NEW_FOLDER [--program LuvBox.exe] [--only NAME ...]

Without `--program` the source in this folder is checked. The program runs as
a person's would: its own worker process, TLS, request pacing, files and
records. Only the addresses it reaches are ours. App data, media and the X
login are made in `--work`, which must not exist yet; the real app data, X and
any scheduled task are never touched. Takes about ten minutes because X's request
pacing is not shortened. Prints one line per check and writes `report.json`.

`--task` adds one real Windows scheduled task, made by the app's own code for a
few minutes ahead while the app is closed. The task has one fixed name per PC
and starts with the signed-in user's own environment, so this changes both: it
only runs on a throwaway PC (`CI` is set) that has no such task.
"""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Check:
    def __init__(self, work: Path, program: Path | None, task: bool):
        self.work, self.program = work, program
        self.results = []
        self.task = task
        # Task Scheduler starts a program with the user's own LOCALAPPDATA.
        self.data = Path(os.environ["LOCALAPPDATA"]) if task else work / "앱 데이터"
        assert not task or not (self.data / "LuvBox").exists(), "this PC already has LuvBox data"
        self.output = work / "저장 폴더 확인"
        for folder in (work, self.data, self.output, work / "certificates", work / "generated"):
            folder.mkdir(exist_ok=folder == self.data)
        # Before anything from luvbox is used: every path below comes from here.
        os.environ.update(LOCALAPPDATA=str(self.data), QML_DISK_CACHE_PATH=str(work / "qml"))
        _stand_in_host()
        from tests.fake_x import ACCOUNT, FakeX, photo, video
        from luvbox.media import ffmpeg_path
        from luvbox.settings import app_directory
        assert app_directory().is_relative_to(self.data)
        self.account, self.photo = ACCOUNT, photo
        self.fake = FakeX(work / "certificates")
        self.fake.go_online()
        os.environ.update(self.fake.environment())
        for name in ("https_proxy", "http_proxy", "no_proxy", "all_proxy", "ALL_PROXY", "CURL_CA_BUNDLE", "SSL_CERT_FILE"):
            if os.name != "nt" or name.upper() not in self.fake.environment():
                os.environ.pop(name, None)
        self.small = video(ffmpeg_path(), work / "generated", "small", seconds=2)
        self.large = video(ffmpeg_path(), work / "generated", "large", seconds=20, size="1280x720", bitrate="6M")
        self.worker = [sys.executable, str(ROOT / "tests" / "check_save_cycle.py"), "--as-app"]
        self.scheduled = self.worker
        self.environment = os.environ.copy()
        self.next_id = 1_900_000_000_000_000_001

    # The program under test

    def prepare(self):
        from luvbox import login
        from tests.fake_x import ACCOUNT_ID, CSRF, TOKEN
        cookies = [{"name": name, "value": value, "domain": ".x.com", "path": "/", "expires": -1, "secure": True,
                    "httpOnly": name == "auth_token"} for name, value in (("auth_token", TOKEN), ("ct0", CSRF))]
        login.save_authenticated_session(TOKEN, {"user_id": ACCOUNT_ID, "handle": self.account, "display_name": "점검"},
                                         cookies=cookies)
        if self.program is not None:
            # Unpacks the version, like the first start of a downloaded file.
            report = self.work / "start.json"
            # This one blocks the network by itself, which includes looking up our address.
            plain = {name: value for name, value in self.environment.items() if name not in self.fake.environment()}
            subprocess.run([str(self.program), "--download-smoke", str(report)], env=plain, timeout=300)
            assert json.loads(report.read_text(encoding="utf-8"))["ok"], report.read_text(encoding="utf-8")
            [unpacked] = (self.data / "LuvBox" / "app").glob("[0-9]*/LuvBox.exe")
            self.worker, self.scheduled = [str(unpacked)], [str(self.program)]

    def options(self, **changes):
        from luvbox.core import JobOptions
        return JobOptions(self.account, str(self.output), **{"scan_mode": "quick", **changes})

    def save(self, *, during=None, timeout=420, **changes):
        """One save through the app's own worker owner: (finished event, all events, exit event)."""
        from luvbox import download_service
        command = self.worker
        download_service.worker_command = lambda request, events, stop: [*command, "--worker", str(request), str(events), str(stop)]
        service = download_service.DownloadService()
        assert service.start(self.options(**changes))
        events, until = [], time.monotonic() + timeout
        while time.monotonic() < until:
            fresh = service.drain()
            events += fresh
            for event in fresh:
                if during is not None:
                    during(event, service)
            if any(event["type"] == "process_exit" for event in fresh):
                break
            time.sleep(.05)
        else:
            service.close()
            raise AssertionError("the save did not end")
        service.close()
        finished = [event for event in events if event["type"] == "finished"]
        return (finished[-1] if finished else {}), events, events[-1]

    def run_scheduled(self, timeout=420):
        """What Task Scheduler starts. A failure opens a notice that waits: note it and end the program."""
        from luvbox.scheduled import last_run, last_run_path
        last_run_path().unlink(missing_ok=True)
        process = subprocess.Popen([*self.scheduled, "--run-saved"], env=self.environment)
        until = time.monotonic() + timeout
        while time.monotonic() < until and process.poll() is None:
            outcome = last_run()
            if outcome is not None and outcome.get("failed"):
                time.sleep(3)
                # Elsewhere than on Windows there may be no screen for the notice.
                noticed = process.poll() is None or os.name != "nt"
                if os.name == "nt":
                    self.picture(f"notice-{len(self.results)}")
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
                else:
                    process.kill()
                process.wait()
                return outcome, None, noticed
            time.sleep(.2)
        if process.poll() is None:
            process.kill()
            raise AssertionError("the scheduled save did not end")
        return last_run(), process.returncode, False

    def picture(self, name):
        try:
            from PIL import ImageGrab
            ImageGrab.grab().save(self.work / f"{name}.png")
        except OSError:
            pass   # no desktop to look at

    def set_user_environment(self, values):
        """What a task started by Windows sees; None removes the value."""
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            for name, value in values.items():
                if value is None:
                    winreg.DeleteValue(key, name)
                else:
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def run_task(self):
        """Register today's save a few minutes ahead with the app's code, then only wait for Windows to run it."""
        from datetime import datetime, timedelta
        from luvbox import scheduled
        assert self.program is not None and not scheduled.task_status()["registered"]
        scheduled.launch_parts = lambda: (str(self.program), "--run-saved")
        scheduled.last_run_path().unlink(missing_ok=True)
        environment = self.fake.environment()
        self.set_user_environment(environment)
        try:
            at = datetime.now() + timedelta(minutes=2)
            scheduled.register_task(at.strftime("%H:%M"))
            registered = scheduled.task_status()
            assert registered["registered"] and registered["enabled"] and registered["current"], registered
            until = time.monotonic() + 420
            while scheduled.last_run() is None and time.monotonic() < until:
                time.sleep(1)
            outcome = scheduled.last_run()
            assert outcome is not None, scheduled.task_status()
            self.picture("task")
            time.sleep(5)
            return registered, outcome, scheduled.task_status()
        finally:
            scheduled.unregister_task()
            self.set_user_environment(dict.fromkeys(environment))

    # What is on the disk and in the records

    def files(self):
        return {path.relative_to(self.output).as_posix(): path for path in self.output.rglob("*")
                if path.is_file() and ".luvbox" not in path.relative_to(self.output).parts}

    def records(self):
        from luvbox.history import HistoryStore
        from luvbox.storage import resolve_storage
        store = HistoryStore.for_storage(resolve_storage(self.output, self.account))
        try:
            return store.records(limit=500)
        finally:
            store.close()

    def add(self, author, items, text=""):
        ident = self.next_id
        self.next_id += 1000
        self.fake.like(ident, author, items, text)
        return ident

    def expect_library(self, expected):
        """Each liked media is one readable file with one record, and nothing else is left behind."""
        from luvbox.preview import thumbnail
        files = self.files()
        assert sorted(files) == sorted(expected), {"extra": sorted(set(files) - set(expected)),
                                                   "missing": sorted(set(expected) - set(files))}
        recorded = Counter(Path(row["path"]).name for row in self.records())
        assert recorded == Counter(expected), {"records": dict(recorded)}
        for name, path in files.items():
            assert thumbnail(path).image is not None, f"unreadable: {name}"
        digests = Counter(hashlib.sha256(path.read_bytes()).hexdigest() for path in files.values())
        assert max(digests.values()) == 1, "two files with the same content"

    def check(self, name, action):
        started = time.monotonic()
        try:
            detail, ok = action() or {}, True
        except Exception as error:
            detail, ok = {"error": f"{type(error).__name__}: {error}"}, False
            self.fake.go_online()
            self.fake.cuts.clear()
        self.results.append({"name": name, "ok": ok, "seconds": round(time.monotonic() - started), **detail})
        print(("통과 " if ok else "실패 ") + json.dumps(self.results[-1], ensure_ascii=False), flush=True)


def _messages(events):
    return [event["message"] for event in events if event["type"] == "log"]


def _stand_in_host():
    """What Windows provides, for a run elsewhere: login encryption and the bundled converter."""
    if os.name == "nt":
        return
    import imageio_ffmpeg
    from luvbox import host
    host.register(protect_secret=lambda data, *, protect, entropy: data, converter=imageio_ffmpeg.get_ffmpeg_exe)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def run(check, only):
    expected = []
    fake = check.fake

    def want(ident, author, *parts):
        expected.extend(f"{author}_{ident}_{part}" for part in parts)

    def first_save():
        for index in range(5):
            ident = check.add("star_sky", [("photo", check.photo(index * 10 + part)) for part in range(1 + index % 3)],
                              f"별 사진 {index}")
            want(ident, "star_sky", *(f"{part + 1}.jpg" for part in range(1 + index % 3)))
        want(check.add("sea_wave", [("video", check.small)], "바다"), "sea_wave", "video_1.mp4")
        want(check.add("cat_cat", [("animated_gif", check.small)], "고양이"), "cat_cat", "gif_1.gif")
        finished, events, ended = check.save(scan_mode="full")
        assert finished.get("status") == "finished" and ended["code"] == 0, finished
        assert finished["saved"] == len(expected), finished
        check.expect_library(expected)
        return {"saved": finished["saved"], "message": finished["message"]}

    def save_again():
        before = {name: (path.stat().st_mtime_ns, path.stat().st_size) for name, path in check.files().items()}
        result = {}
        for mode in ("quick", "full"):
            since = time.monotonic()
            finished, _events, ended = check.save(scan_mode=mode)
            assert finished.get("status") == "finished" and ended["code"] == 0, finished
            assert finished["saved"] == 0 and finished["skipped"] == len(expected), finished
            assert not fake.media_requests(since), "asked for media that is already saved"
            result[mode] = finished["skipped"]
        assert before == {name: (path.stat().st_mtime_ns, path.stat().st_size) for name, path in check.files().items()}
        check.expect_library(expected)
        return {"already_saved": result}

    def scheduled_save():
        from luvbox.app_settings import SettingsRepository
        from luvbox.settings import load_settings
        SettingsRepository().update({"account": check.account, "output_dir": str(check.output)})
        assert load_settings(strict=True)["account"] == check.account
        want(check.add("new_like", [("photo", check.photo(301)), ("photo", check.photo(302))], "새 좋아요"),
             "new_like", "1.jpg", "2.jpg")
        since = time.monotonic()
        outcome, code, _ = check.run_scheduled()
        assert code == 0 and outcome["status"] == "finished" and outcome["saved"] == 2 and not outcome["failed"], outcome
        assert len(fake.media_requests(since)) == 2
        check.expect_library(expected)
        again, code, _ = check.run_scheduled()
        assert code == 0 and again["saved"] == 0 and not again["failed"], again
        check.expect_library(expected)
        return {"saved": outcome["saved"], "message": outcome["message"], "again": again["saved"]}

    def short_outage():
        ident = check.add("long_film", [("video", check.large)], "긴 영상")
        want(ident, "long_film", "video_1.mp4")
        want(check.add("after_film", [("photo", check.photo(401))]), "after_film", "1.jpg")
        path = fake.media_path(ident, 1)
        fake.cuts[path] = len(check.large) // 2
        fake.on_cut = lambda _path: fake.outage(12)
        finished, events, ended = check.save()
        assert finished.get("status") == "finished" and ended["code"] == 0 and finished["saved"] == 2, finished
        asked = [row[3] for row in fake.requests if row[2] == path]
        assert len(asked) >= 2 and asked[0] == "" and asked[-1].startswith("bytes="), asked
        states = [event["online"] for event in events if event["type"] == "connection"]
        assert states == [False, True], states
        check.expect_library(expected)
        return {"ranges": asked, "messages": _messages(events)}

    def long_outage(scheduled):
        ident = check.add("lost_film", [("video", check.large + bytes([scheduled]) * 64)], "끊긴 영상")
        path = fake.media_path(ident, 1)
        fake.cuts[path] = len(check.large) // 3
        fake.on_cut = lambda _path: fake.go_offline()
        part = check.output / f"lost_film_{ident}_video_1.mp4.part"
        if scheduled:
            outcome, _code, noticed = check.run_scheduled()
            assert outcome["failed"] and noticed, outcome
        else:
            outcome, events, ended = check.save()
            assert outcome.get("status") == "error" and ended["code"] != 0, outcome
        assert part.is_file() and 0 < part.stat().st_size < len(check.large), "the received part was not kept"
        kept = part.stat().st_size
        fake.go_online()
        want(ident, "lost_film", "video_1.mp4")
        finished, _events, ended = check.save()
        assert finished.get("status") == "finished" and ended["code"] == 0 and finished["saved"] == 1, finished
        asked = [row[3] for row in fake.requests if row[2] == path]
        assert asked[-1] == f"bytes={kept}-", (kept, asked)
        check.expect_library(expected)
        return {"message": outcome["message"], "kept": kept, "ranges": asked}

    def outage_in_list():
        original, seen = fake._answer, []

        def answer(connection, host, path, headers):
            original(connection, host, path, headers)
            if "/Likes" in path and not seen:
                seen.append(path)
                threading.Timer(4, fake.outage, (15,)).start()

        fake._answer = answer
        try:
            finished, events, ended = check.save(scan_mode="full")
        finally:
            fake._answer = original
        assert finished.get("status") == "finished" and ended["code"] == 0 and finished["saved"] == 0, finished
        assert finished["skipped"] == len(expected), finished
        check.expect_library(expected)
        return {"messages": _messages(events)}

    def killed():
        ident = check.add("power_cut", [("video", check.large + b"power")], "전원")
        path = fake.media_path(ident, 1)
        fake.cuts[path] = len(check.large) // 2
        # The program itself ends here, as when the PC loses power.
        gone = threading.Event()
        fake.on_cut = lambda _path: gone.set()

        def during(_event, service):
            if gone.is_set() and service._process is not None and service._process.poll() is None:
                service._process.kill()

        _finished, _events, ended = check.save(during=during)
        assert ended["code"] != 0
        want(ident, "power_cut", "video_1.mp4")
        finished, _events, ended = check.save()
        assert finished.get("status") == "finished" and ended["code"] == 0 and finished["saved"] == 1, finished
        check.expect_library(expected)
        return {"ranges": [row[3] for row in fake.requests if row[2] == path]}

    def scheduled_before_network():
        """The internet is away for a moment just when the daily save starts."""
        want(check.add("morning", [("photo", check.photo(501))]), "morning", "1.jpg")
        fake.outage(15)
        outcome, code, _noticed = check.run_scheduled()
        if outcome["failed"]:
            time.sleep(15)
            fake.go_online()
            check.save()   # what the following checks expect to be there
        assert code == 0 and outcome["saved"] == 1, outcome
        check.expect_library(expected)
        return {"saved": outcome["saved"]}

    def windows_task():
        if not check.task:
            return {"skipped": "--task"}
        want(check.add("task_like", [("photo", check.photo(601))], "예약"), "task_like", "1.jpg")
        registered, outcome, after = check.run_task()
        assert outcome["status"] == "finished" and outcome["saved"] == 1 and not outcome["failed"], outcome
        assert outcome["started_at"][11:16] and after["last_run"] and not after["running"], after
        check.expect_library(expected)
        return {"time": registered["time"], "started": outcome["started_at"], "next": after["next_run"],
                "saved": outcome["saved"]}

    def scheduled_while_saving():
        ident = check.add("busy_film", [("video", check.large + b"busy")], "동시")
        want(ident, "busy_film", "video_1.mp4")
        path, seen = fake.media_path(ident, 1), {}
        fake.cuts[path] = len(check.large) // 2

        def on_cut(_path):
            seen["outcome"], seen["code"], _ = check.run_scheduled()

        fake.on_cut = on_cut
        finished, _events, _ended = check.save()
        assert seen["outcome"]["busy"] and not seen["outcome"]["failed"], seen
        assert finished.get("status") == "finished" and finished["saved"] == 1, finished
        check.expect_library(expected)
        return {"scheduled": seen["outcome"]["message"]}

    def signed_out():
        fake.authorized = False
        try:
            finished, _events, ended = check.save()
            outcome, _code, noticed = check.run_scheduled()
        finally:
            fake.authorized = True
        assert finished.get("status") == "error" and ended["code"] != 0, finished
        assert outcome["failed"] and noticed, outcome
        check.expect_library(expected)
        return {"message": finished["message"], "scheduled": outcome["message"]}

    steps = {"first_save": first_save, "save_again": save_again, "scheduled_save": scheduled_save,
             "short_outage": short_outage, "long_outage": lambda: long_outage(False),
             "scheduled_outage": lambda: long_outage(True), "outage_in_list": outage_in_list, "killed": killed,
             "scheduled_before_network": scheduled_before_network, "scheduled_while_saving": scheduled_while_saving,
             "signed_out": signed_out, "windows_task": windows_task}
    for name, step in steps.items():
        # The first ones fill the library and the settings the others start from.
        if not only or name in only or name in ("first_save", "scheduled_save"):
            check.check(name, step)

    def nothing_else_asked():
        assert not fake.unexpected, fake.unexpected
        return {"requests": len(fake.requests)}

    check.check("nothing_else_asked", nothing_else_asked)


def main():
    if sys.argv[1:2] == ["--as-app"]:
        del sys.argv[1]
        _stand_in_host()
        import entry
        return entry.main()
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--program", type=Path)
    parser.add_argument("--only", nargs="*", default=())
    parser.add_argument("--task", action="store_true")
    arguments = parser.parse_args()
    if arguments.task and (os.name != "nt" or not os.environ.get("CI")):
        parser.error("--task changes this PC's scheduled task and user settings; it only runs on a throwaway Windows PC")
    check = Check(arguments.work.resolve(), arguments.program.resolve() if arguments.program else None,
                  arguments.task)
    check.prepare()
    run(check, set(arguments.only))
    (check.work / "report.json").write_text(json.dumps(check.results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if all(row["ok"] for row in check.results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
