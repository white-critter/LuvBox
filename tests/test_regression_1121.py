"""Regression checks for the 1.12.1 full inspection fixes."""

from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    from tests import app_data_isolation  # noqa: E402,F401  (never this PC's real app data)
except ModuleNotFoundError:
    import app_data_isolation  # noqa: E402,F401

from PIL import Image  # noqa: E402

from luvbox import settings  # noqa: E402
from luvbox.local_store import LocalFolderStore  # noqa: E402
from luvbox.qt_local_folder import _FolderRequest  # noqa: E402


class LocalFolderAndSettingsRegressionTests(unittest.TestCase):
    def test_local_store_save_hashes_6tuple_and_duplicate_filter(self):
        with tempfile.TemporaryDirectory(prefix="luvbox-local-1121-") as tmp:
            root = (Path(tmp) / "photos").resolve()
            (root / "sub").mkdir(parents=True)
            img = root / "a.png"
            Image.new("RGB", (24, 24), (10, 100, 200)).save(img)
            with closing(LocalFolderStore(root)) as store:
                store.sync_folder(include_subfolders=True)
                store.save_hashes([("a.png", "aa" * 32, "bb" * 8, "cc" * 8, 555, 777)])
                tracked = store._read("SELECT filesize, mtime_ns FROM local_files WHERE rel_path='a.png'")[0]
                self.assertEqual((tracked["filesize"], tracked["mtime_ns"]), (555, 777))
                store._folder_cache = {}
                self.assertEqual(store.path_of("sub/b.png"), root / "sub" / "b.png")
                self.assertIn(root / "sub", store._folder_cache)

            req = _FolderRequest(
                generation=1, root=str(root), media_type="gif", duplicate_only=True,
            )
            self.assertEqual(req.filters()["media_type"], "all")

    def test_load_settings_with_status_reports_damaged_without_second_read(self):
        with tempfile.TemporaryDirectory(prefix="luvbox-settings-1121-") as tmp, \
             patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
            bad = settings.settings_path()
            bad.parent.mkdir(parents=True, exist_ok=True)
            bad.write_text("{corrupted-json", encoding="utf-8")
            loaded, damaged = settings.load_settings_with_status()
            self.assertTrue(damaged)
            self.assertEqual(loaded, {})


class DocumentationAndQmlComponentRegressionTests(unittest.TestCase):
    def test_browser_login_doc_is_plain_user_facing_and_tile_components_exist(self):
        doc = (ROOT / "docs" / "browser-login.md").read_text(encoding="utf-8")
        for forbidden in (
            "BrowserBridge",
            "BrowserSession",
            "save_authenticated_session",
            "SO_EXCLUSIVEADDRUSE",
            "AES-256-GCM",
            "HMAC-SHA-256",
            "gallery_dl.aes",
            "%LOCALAPPDATA%",
            "127.0.0.1",
            "InstalledBrowserExtensionTests",
            "토큰 보관",
        ):
            self.assertNotIn(forbidden, doc)
        self.assertIn("토큰 저장", doc)

        for name in ("TileSelectionCheck.qml", "TileMissingPlaceholder.qml"):
            self.assertTrue((ROOT / "assets" / "qt" / name).is_file(), name)
        for view in ("MainWindow.qml", "LocalFolderView.qml"):
            content = (ROOT / "assets" / "qt" / view).read_text(encoding="utf-8")
            self.assertIn("TileSelectionCheck", content)
            self.assertIn("TileMissingPlaceholder", content)


if __name__ == "__main__":
    unittest.main()
