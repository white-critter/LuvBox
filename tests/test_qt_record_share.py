"""The window's ‘기록 내보내기’ and ‘기록 가져오기’ (records sharing 7.9)."""

from contextlib import closing
from importlib.util import find_spec
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from tests.share_fixtures import phone_package
from luvbox.history import _ARCHIVES, HistoryStore
from luvbox.record_share import EXPORTED, NONE_FOUND
from luvbox.storage import resolve_storage

_QT_AVAILABLE = find_spec("PySide6") is not None
if _QT_AVAILABLE:
    from PySide6.QtCore import QCoreApplication
    from luvbox.app_settings import default_settings
    from luvbox.qt_app import ApplicationController

T1 = "2026-12-15T01:00:00+00:00"


@unittest.skipUnless(_QT_AVAILABLE, "PySide6 is not installed")
class WindowShareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="luvbox-qt-share-")
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        environment = patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder / "pc")})
        environment.start()
        self.addCleanup(environment.stop)
        self.output = self.folder / "Google Drive" / "media"
        self.output.mkdir(parents=True)
        for target, kwargs in (
                ("luvbox.qt_accounts.AccountController._read_state", {"new": staticmethod(lambda: {
                    "accounts": [], "identity": {}, "connected": True})}),
                ("luvbox.qt_schedule.task_status", {"return_value": {"registered": False}})):
            patcher = patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open_window(self, account="myaccount"):
        settings = Mock()
        settings.load.return_value = {**default_settings(), "account": account, "output_dir": str(self.output)}
        with patch("luvbox.qt_app.SettingsRepository", return_value=settings):
            self.controller = ApplicationController()
        self.addCleanup(self.close_controller)
        self.wait_for(lambda: not self.controller.busy)

    def saved_here(self, tweet):
        paths = resolve_storage(self.output, "myaccount")
        path = self.output / f"bob_{tweet}_1.jpg"
        path.write_bytes(b"photo " + tweet.encode())
        with closing(HistoryStore.for_storage(paths)) as store:
            store.record_media("flat", {"tweet_id": tweet, "num": 1, "type": "photo", "author": {"name": "bob"}}, path)
        with closing(sqlite3.connect(paths.record_dir / _ARCHIVES["flat"])) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS archive(entry TEXT PRIMARY KEY) WITHOUT ROWID")
            db.execute("INSERT OR IGNORE INTO archive(entry) VALUES (?)", (f"twitter{tweet}_1",))

    def wait_for(self, condition, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.application.processEvents()
            if condition():
                return
            time.sleep(.005)
        self.fail("Qt sharing did not settle")

    def close_controller(self):
        self.controller.requestClose()
        self.wait_for(lambda: self.controller.shutdownReady)

    def test_export_makes_the_file_and_says_where_it_went(self):
        self.saved_here("100")
        self.open_window()
        self.controller.exportRecords()
        self.assertTrue(self.controller.busy)
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.error, "")
        self.assertEqual(self.controller.status, EXPORTED["PC"])
        self.assertTrue((self.output / "LuvBox 기록 (PC, @myaccount).luvrec").is_file())

    def test_import_without_a_phone_file_explains_what_to_do(self):
        self.saved_here("100")
        self.open_window()
        self.controller.importRecords()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.error, NONE_FOUND)

    def test_import_merges_the_phone_records(self):
        self.saved_here("100")
        phone_package(self.output, "myaccount", lambda phone: phone.save("200"), made_at=T1)
        self.open_window()
        self.controller.library.refresh = Mock()
        self.controller.records.refresh = Mock()
        self.controller.importRecords()
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.error, "")
        self.assertTrue(self.controller.status.startswith("휴대폰 기록을 합쳤습니다"), self.controller.status)
        self.controller.library.refresh.assert_called_once_with()
        self.controller.records.refresh.assert_called_once_with()

    def test_busy_while_working_and_a_second_press_does_nothing(self):
        self.saved_here("100")
        self.open_window()
        self.controller.exportRecords()
        self.assertTrue(self.controller.busy)
        self.assertEqual(self.controller.status, "기록을 내보내는 중입니다")
        with patch.object(self.controller._commands, "put") as put:   # never passed on
            self.controller.importRecords()
            self.controller.exportRecords()
        put.assert_not_called()
        self.assertEqual(self.controller.status, "기록을 내보내는 중입니다")
        self.wait_for(lambda: not self.controller.busy)
        self.assertEqual(self.controller.status, EXPORTED["PC"])

    def test_nothing_happens_without_an_account_or_a_save_folder(self):
        # An empty save folder setting falls back to the usual one, so the folder is emptied here directly.
        self.open_window(account="")
        for emptied in ("account", "folder"):
            if emptied == "folder":
                self.controller._account, self.controller._output = "myaccount", ""
            with self.subTest(emptied=emptied), patch.object(self.controller._commands, "put") as put:
                self.controller.exportRecords()
                self.controller.importRecords()
                put.assert_not_called()
                self.assertFalse(self.controller.busy)


if __name__ == "__main__":
    unittest.main()
