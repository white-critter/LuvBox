"""Preference updates must preserve an existing file they cannot read."""

from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401
from luvbox.app_settings import SettingsRepository


class SettingsIntegrityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="luvbox-settings-integrity-")
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "settings.json"
        for name in ("luvbox.settings.settings_path", "luvbox.app_settings.settings_path"):
            replacement = patch(name, return_value=self.path)
            replacement.start()
            self.addCleanup(replacement.stop)
        self.repository = SettingsRepository()

    def test_old_saved_searches_are_translated_without_a_startup_write_or_lost_restriction(self):
        old = dict(hashtag="산책", tag="", ai="", query="", author="sky")
        mixed = dict(old, query="바다")
        legacy = {"auto_classify": True, "local_folder_share_learning": True,
                  "saved_searches": {"first": {"여행": old, "혼합": mixed},
                                     "second": {"검색": dict(old, hashtag="", query="별")}}}
        source = json.dumps(legacy)
        self.path.write_text(source, encoding="utf-8")
        values = self.repository.load()
        self.assertEqual(self.path.read_text(encoding="utf-8"), source)
        self.assertNotIn("auto_classify", values)
        self.assertNotIn("local_folder_share_learning", values)
        expected = {"first": {"여행": {"query": "#산책", "author": "sky"}, "혼합": mixed},
                    "second": {"검색": {"query": "별", "author": "sky"}}}
        self.assertEqual(values["saved_searches"], expected)
        for dark in (True, False):
            self.repository.update({"dark_mode": dark})
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.assertEqual(saved["saved_searches"], expected)
            self.assertNotIn("auto_classify", saved)
            self.assertNotIn("local_folder_share_learning", saved)

    def test_corrupt_existing_preferences_are_kept_under_another_name(self):
        # 1.11.7: refusing every later change left the app stuck with an error nobody could act on.
        for original in (b'{"account":"saved-account",', b"[]", b"\xff\xfe"):
            with self.subTest(original=original):
                for path in self.path.parent.iterdir():
                    path.unlink()
                self.path.write_bytes(original)
                self.repository.update({"confirm_each": True})
                kept = [path for path in self.path.parent.iterdir() if path != self.path]
                self.assertEqual([path.read_bytes() for path in kept], [original])
                self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"confirm_each": True})

    def test_read_permission_failure_cannot_erase_preferences(self):
        original = b'{"account":"saved-account","custom":42}'
        self.path.write_bytes(original)
        with patch.object(Path, "read_text", side_effect=PermissionError("private details")):
            with self.assertRaises(OSError) as raised:
                self.repository.update({"confirm_each": True})
        self.assertNotIn("private details", str(raised.exception))
        self.assertEqual(self.path.read_bytes(), original)

    def test_first_save_and_updates_preserve_unknown_and_unicode_values(self):
        self.repository.update({"account": "fixture", "custom": {"한글": 42}})
        self.repository.update({"confirm_each": True})
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(stored, {"account": "fixture", "custom": {"한글": 42}, "confirm_each": True})

    def test_failed_atomic_replace_preserves_original_and_removes_temporary_file(self):
        original = b'{"account":"saved-account","custom":42}'
        self.path.write_bytes(original)
        with patch("luvbox.app_settings.os.replace", side_effect=PermissionError):
            with self.assertRaises(OSError):
                self.repository.update({"confirm_each": True})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == "__main__":
    unittest.main()
