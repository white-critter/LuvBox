"""A save takes in the other kind of device's records before it reads the likes (records sharing 7.7)."""

import dataclasses
import sqlite3
import unittest
import zipfile
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from tests import test_core
from tests.share_fixtures import phone_package
from luvbox import record_share, scheduled
from luvbox.core import JobOptions, run_worker
from luvbox.storage import resolve_storage
from luvbox.user_errors import UserValueError

T1 = "2026-12-15T01:00:00+00:00"
MERGED = "휴대폰 기록을 합쳤습니다. 새로 알게 된 미디어 4개."
LIKES = [(tweet, 1, "photo", "bob") for tweet in ("1301", "1302", "1303", "1304", "1305")]


def phone_history(phone):
    phone.save("1301", author="oldbob", name="oldbob/1301_1.jpg")   # under the author's old handle
    phone.save("1302", name="bob/1302_1.jpg")
    phone.delete("1302", keep=True)                                  # deleted, not to be fetched again
    phone.save("1303", name="bob/1303_1.jpg")
    phone.vanish("1303")                                             # the file went away outside the app
    phone.decline("1304")                                            # ‘저장 안 함’ in the save check


class SaveStartTests(unittest.TestCase):
    tearDown = test_core.CoreTests.tearDown
    set_session = test_core.CoreTests.set_session

    def setUp(self):
        test_core.CoreTests.setUp(self)
        # One level deeper, so the phone the fixture builds stays inside this test's folder.
        self.output = self.base / "Google Drive" / "photos"
        self.output.mkdir(parents=True)
        self.record_dir = resolve_storage(self.output, "myaccount").record_dir
        self.options = dataclasses.replace(self.options, output_dir=str(self.output), record_device="PC")

    def package(self):
        return phone_package(self.output, "myaccount", phone_history, made_at=T1, folder_mode="author")

    def save(self, options=None):
        events = []
        test_core.FakeHttpDownloader.downloaded = []
        with patch("gallery_dl.extractor.find", side_effect=lambda url: test_core.FakeLikesExtractor(url, LIKES)), \
                patch("gallery_dl.downloader.find", return_value=test_core.FakeHttpDownloader):
            code = run_worker(options or self.options, events.append)
        self.assertEqual(code, 0)
        self.assertEqual(events[-1]["type"], "finished")
        self.assertEqual(events[-1]["status"], "finished")
        return events

    @staticmethod
    def fetched():
        return [url.rsplit("/", 1)[1].split("_")[0] for url in test_core.FakeHttpDownloader.downloaded]

    @staticmethod
    def about_records(events, level=None):
        return [event["message"] for event in events if event["type"] == "log" and "기록" in event["message"]
                and "휴대폰" in event["message"] and level in (None, event["level"])]

    def test_a_save_skips_what_the_phone_has_or_threw_away(self):
        self.package()
        events = self.save()
        self.assertEqual(self.fetched(), ["1305"])
        merged = [event for event in events if "기록을 합쳤습니다" in event.get("message", "")]
        self.assertEqual(merged, [{"type": "log", "level": "info", "message": MERGED}])
        first_saved = next(index for index, event in enumerate(events) if event["type"] == "saved")
        self.assertLess(events.index(merged[0]), first_saved)

    def test_the_same_file_is_not_merged_twice(self):
        self.package()
        self.save()
        self.assertEqual(self.about_records(self.save()), [])

    def test_broken_file_leaves_a_warning_and_the_save_finishes(self):
        package = self.package()
        whole = package.read_bytes()
        package.write_bytes(whole[: len(whole) // 2])   # half a file, as a sync app leaves it while copying
        events = self.save()
        self.assertEqual(self.about_records(events), [record_share.SAVE_DAMAGED.format(device="휴대폰")])
        self.assertEqual(self.about_records(events, "warning"), [record_share.SAVE_DAMAGED.format(device="휴대폰")])
        self.assertIn("1305", self.fetched())

    def test_the_same_broken_file_warns_once(self):
        package = self.package()
        whole = package.read_bytes()
        package.write_bytes(whole[: len(whole) // 2])
        self.save()
        self.assertEqual(self.about_records(self.save()), [])
        package.write_bytes(whole[: len(whole) // 2 + 10])   # the sync app wrote a little more of it
        self.assertEqual(self.about_records(self.save()), [record_share.SAVE_DAMAGED.format(device="휴대폰")])

    def test_a_file_that_cannot_be_merged_never_stops_the_save(self):
        phone_package(self.output, "myaccount", phone_history, made_at=T1, folder_mode="author",
                      edit=lambda db: db.execute("ALTER TABLE media RENAME COLUMN folder_mode TO layout"))
        events = self.save()
        self.assertEqual(self.about_records(events, "warning"), [record_share.SAVE_DAMAGED.format(device="휴대폰")])
        self.assertIn("1301", self.fetched())
        self.assertEqual(self.about_records(self.save()), [])   # not tried again until it changes

    def test_a_file_that_cannot_be_opened_now_is_tried_at_the_next_save(self):
        self.package()
        real = zipfile.ZipFile

        def in_use(path, *args, **kwargs):
            if str(path).endswith(".luvrec"):
                raise PermissionError(13, "in use by the sync app")
            return real(path, *args, **kwargs)

        with patch("luvbox.record_share.zipfile.ZipFile", side_effect=in_use):
            events = self.save()
        self.assertEqual(self.about_records(events), [record_share.SAVE_UNREADABLE.format(device="휴대폰")])
        later = self.save()
        self.assertEqual(self.about_records(later, "warning"), [])
        self.assertEqual(len(self.about_records(later, "info")), 1)   # merged this time

    def test_a_newer_file_says_to_update(self):
        phone_package(self.output, "myaccount", phone_history, made_at=T1, folder_mode="author",
                      manifest_changes={"format": 2})
        self.assertEqual(self.about_records(self.save(), "warning"),
                         [record_share.SAVE_NEWER.format(device="휴대폰")])

    def test_an_unexpected_failure_leaves_a_warning_and_the_save_goes_on(self):
        self.package()
        with patch("luvbox.record_share.merge_shared_records", side_effect=sqlite3.OperationalError("disk I/O error")):
            events = self.save()
        self.assertEqual(self.about_records(events, "warning"), [record_share.SAVE_DAMAGED.format(device="휴대폰")])
        self.assertIn("1301", self.fetched())

    def test_no_device_means_no_import(self):
        self.package()
        events = self.save(dataclasses.replace(self.options, record_device=""))
        self.assertEqual(self.about_records(events), [])
        self.assertIn("1301", self.fetched())

    def test_unknown_device_is_refused(self):
        for device in ("tablet", "pc", None, 1):
            with self.subTest(device=device), self.assertRaises(UserValueError) as caught:
                JobOptions("alice", str(self.output), record_device=device).validate()
            self.assertEqual(str(caught.exception), "기기 종류를 확인하지 못했습니다.")
        for device in ("", "PC", "휴대폰"):
            self.assertEqual(JobOptions("alice", str(self.output), record_device=device).validate().record_device,
                             device)

    def test_saves_this_pc_starts_take_in_the_phone_records(self):
        settings = {"account": "myaccount", "output_dir": str(self.output)}
        for full in (False, True):
            self.assertEqual(scheduled._options_from_settings(settings, full).record_device, "PC")
        from luvbox.qt_app import ApplicationController
        snapshot = {"account": "myaccount", "output_dir": str(self.output), "folder_mode": "flat",
                    "scan_mode": "quick", "include_videos": False, "include_gifs": False, "max_video_mb": 200,
                    "separate_accounts": False, "gif_format": "gif", "gif_size": "original", "confirm_each": False}
        self.assertEqual(ApplicationController._prepare_save(snapshot, set())["options"].record_device, "PC")


if __name__ == "__main__":
    unittest.main()
