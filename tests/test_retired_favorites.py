"""2.0 upgrades remove only the retired feature, even across dormant libraries."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401
from luvbox.app_settings import SettingsRepository, current_search
from luvbox.history import HistoryStore
from luvbox.local_store import LocalFolderStore, store_path
from luvbox.recovery import rebuild_history
from luvbox.retired_favorites import upgrade_private_records
from luvbox.settings import settings_path
from luvbox.storage import _merge_history, _snapshot_history, resolve_storage


class RetiredFavoriteTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "private")}))
        self.media = self.root / "계정 사진"
        self.media.mkdir()
        self.picture = self.media / "m_501_1.jpg"
        self.picture.write_bytes(b"image-sample")
        self.identity = ("flat", "501", 1, "photo")

    def old_history(self, name="offline"):
        paths = resolve_storage(self.media, name)
        with closing(HistoryStore.for_storage(paths)) as store:
            store.record_media("flat", {"tweet_id": "501", "num": 1, "type": "photo"}, self.picture)
            store.save_image_hashes([(*self.identity, 12, "fhash501", "0123456789abcdef")])
            with store._db as db:
                db.execute("CREATE TABLE favorites(folder_mode, tweet_id, num, media_type, created_at)")
                db.execute("INSERT INTO favorites VALUES(?,?,?,?,?)", (*self.identity, "yesterday"))
            return store.path

    def old_local(self):
        with LocalFolderStore(self.media) as store:
            store.sync_folder(True)
            store.save_hashes([(self.picture.name, "h1", "0" * 16, "")])
            before = store.row_by_rel(self.picture.name)
            with store._write() as db:
                db.execute("ALTER TABLE local_files ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0")
                db.execute("UPDATE local_files SET favorite=1")
                db.execute("CREATE INDEX local_files_present_fav ON local_files(rel_path) "
                           "WHERE present=1 AND favorite=1")
                db.execute("PRAGMA user_version=2")
        return before

    def has_marks(self, path):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='favorites'").fetchone())

    def test_active_and_dormant_catalogs_are_upgraded_without_touching_the_files(self):
        paths = [self.old_history(name) for name in ("offline", "second")]
        before = self.old_local()
        with closing(HistoryStore(paths[0].parent, media_dir=self.media, output_dir=self.media)) as store:
            self.assertFalse(hasattr(store, "toggle_favorite"))
        self.assertFalse(self.has_marks(paths[0]))
        self.assertTrue(self.has_marks(paths[1]))
        for _ in range(2):
            list(upgrade_private_records())
            for path in paths:
                self.assertFalse(self.has_marks(path))
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("SELECT path FROM media").fetchone()[0], str(self.picture))
                    self.assertEqual(db.execute("SELECT file_hash FROM image_hashes").fetchone()[0], "fhash501")
            with closing(sqlite3.connect(store_path(self.media))) as db:
                self.assertNotIn("favorite", [r[1] for r in db.execute("PRAGMA table_info(local_files)")])
        with LocalFolderStore(self.media) as store:
            self.assertEqual(store.row_by_rel(self.picture.name), before)
        self.assertEqual(self.picture.read_bytes(), b"image-sample")

    def test_direct_folder_upgrade_preserves_rowids_and_other_columns(self):
        before = self.old_local()
        with LocalFolderStore(self.media) as store:
            self.assertEqual(store.row_by_rel(self.picture.name), before)
            self.assertEqual(store._db.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_locked_catalog_is_retried_and_hard_links_are_left_alone(self):
        first, second = self.old_history(), self.old_history("another")
        link = self.root / "linked"
        os.link(first, link)
        with closing(sqlite3.connect(second)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            list(upgrade_private_records())
            self.assertTrue(self.has_marks(first))
            self.assertTrue(self.has_marks(second))
        link.unlink()
        list(upgrade_private_records())
        self.assertFalse(self.has_marks(first))
        self.assertFalse(self.has_marks(second))

    def test_private_upgrade_skips_unrelated_catalogs_and_linked_sidecars(self):
        path = self.old_history()
        unsafe = Path(str(path) + "-journal")
        os.link(self.picture, unsafe)
        other = path.parent.parent / "unrelated"
        other.mkdir()
        with closing(sqlite3.connect(other / path.name)) as db:
            db.execute("CREATE TABLE favorites(name)")
        list(upgrade_private_records())
        self.assertEqual(unsafe.read_bytes(), b"image-sample")
        unsafe.unlink()
        self.assertTrue(self.has_marks(path))
        self.assertTrue(self.has_marks(other / path.name))

    def test_retired_search_cannot_expand_and_ordinary_searches_survive(self):
        old = {"saved_searches": {"a": {"all": {"query": "고양이", "favorites": False},
                                        "narrow": {"query": "고양이", "favorites": True}},
                                  "b": {"only": {"favorites": True}}},
               "unrelated": {"theme": 1}}
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(old), encoding="utf-8")
        self.assertIsNone(current_search(old["saved_searches"]["a"]["narrow"]))
        expected = {"a": {"all": {"query": "고양이"}}}
        self.assertEqual(SettingsRepository().load()["saved_searches"], expected)
        list(upgrade_private_records())
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         {"saved_searches": expected, "unrelated": old["unrelated"]})
        path.write_bytes(b"damaged")
        list(upgrade_private_records())
        self.assertEqual(path.read_bytes(), b"damaged")

    def test_merge_recovery_and_portable_copies_keep_hashes_but_cannot_restore_marks(self):
        source = self.old_history()
        target = self.root / "merged"
        target.mkdir()
        HistoryStore(target).close()
        merged = target / source.name
        with closing(sqlite3.connect(merged)) as dst, closing(sqlite3.connect(source)) as src, dst:
            _merge_history(dst, src)
        rebuilt = self.root / "rebuilt.sqlite3"
        rebuild_history(source, rebuilt)
        snapshot = self.root / "snapshot.sqlite3"
        _snapshot_history(source, snapshot)
        for path in (merged, rebuilt, snapshot):
            self.assertFalse(self.has_marks(path))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM media").fetchone()[0], 1)
                if path != snapshot:
                    self.assertEqual(db.execute("SELECT file_hash FROM image_hashes").fetchone()[0], "fhash501")
        self.assertTrue(self.has_marks(source))
