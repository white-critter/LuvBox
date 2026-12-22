"""Storage upgrades and literal searches of original posts in 2.0."""

from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tests import app_data_isolation  # noqa: F401
from luvbox.history import HistoryStore
from luvbox.local_store import LocalFolderStore
from luvbox.storage import _merge_history


class OriginalSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="luvbox-original-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = HistoryStore(self.root)
        self.addCleanup(self.store.close)
        for tweet, author in (("101", "alice"), ("102", "bob"), ("103", "carol")):
            file = self.root / (author + "_" + tweet + "_1.jpg")
            file.write_bytes(b"same file")
            self.store.record_media("flat", {"tweet_id": tweet, "num": 1, "type": "photo",
                                              "author": {"name": author}}, file)
        self.store.record_tweets([
            ("101", "첫 글(#사진_1) #한글테스트 #Cat 50% \\기호 '문자'"),
            ("102", "사진_1 500 #사진A1"),
            ("103", "글" * 24000 + "#長文 #cat"),
        ])

    def ids(self, query, **options):
        page = self.store.record_page(0, 20, query=query, **options)
        self.assertEqual(page["total"], len(page["rows"]))
        self.assertTrue(all("hashtags" not in row for row in page["rows"]))
        return sorted(row["tweet_id"] for row in page["rows"])

    def test_punctuation_unicode_partial_words_and_wildcards_are_literal(self):
        for query, expected in [
                ("#사진_1", ["101"]), ("사진_1", ["101", "102"]), ("50%", ["101"]),
                ("#한글", ["101"]), ("#長文", ["103"]), ("#CAT", ["101", "103"]),
                ("\\기호", ["101"]), ("'문자'", ["101"]), ("#없는말", []),
                ("#%", []), ("#_", []), ("' OR 1=1 --", []), ("alice", ["101"])]:
            with self.subTest(query=query):
                self.assertEqual(self.ids(query), expected)
        self.assertEqual(self.ids("#cat", author="ALICE"), ["101"])
        self.store.toggle_favorite("flat", "103", 1, "photo")
        self.assertEqual(self.ids("#cat", favorite_only=True), ["103"])
        self.store.record_tweets([("101", ""), ("101", None), ("101", "   ")])
        self.assertEqual(self.ids("#cat"), ["101", "103"])

    def test_new_posts_retain_paragraphs_and_spacing_while_stripping_controls(self):
        self.store.record_tweets([("102", "첫  줄\r\n#사진  두 번째\r\n\r\n🌊\t마지막\x00\ud800")])
        rows = self.store.record_page(0, 10, query="#사진  두 번째", author="bob")["rows"]
        self.assertEqual([row["content"] for row in rows], ["첫  줄\n#사진  두 번째\n\n🌊\t마지막"])
        self.assertEqual(self.ids("#사진  두 번째", author="alice"), [])
        self.assertEqual(self.ids("첫  줄 #사진"), ["102"])
        self.assertEqual(self.ids("  #사진  두 번째  🌊 마지막  "), ["102"])
        self.assertEqual(self.ids("🌊 마지막"), ["102"])

    def test_new_databases_have_no_separate_index_or_model_data(self):
        self.assertNotIn("hashtags", [r[1] for r in self.store._db.execute("PRAGMA table_info(tweets)")])
        names = {r[0] for r in self.store._db.execute("SELECT name FROM sqlite_master")}
        self.assertFalse(any(name.startswith(("media_tags", "ai_", "tweets_hashtag")) for name in names))
        root = self.root / "folder"
        root.mkdir()
        with closing(LocalFolderStore(root)) as local:
            names = [r["name"] for r in local._read("SELECT name FROM sqlite_master")]
            self.assertFalse(any(name.startswith(("local_tags", "local_ai_", "local_unreadable")) for name in names))

    def test_the_upgrade_keeps_originals_stars_and_unrelated_records(self):
        self.store.toggle_favorite("flat", "101", 1, "photo")
        with self.store._db as db:
            db.execute("ALTER TABLE tweets ADD COLUMN hashtags TEXT NOT NULL DEFAULT ''")
            db.execute("CREATE INDEX tweets_hashtags_nonempty ON tweets(tweet_id) WHERE hashtags!=''")
            db.execute("UPDATE tweets SET hashtags='#obsolete'")
            db.execute("CREATE TABLE media_tags (tag TEXT)")
            db.execute("INSERT INTO media_tags VALUES ('previous choice')")
        self.store.close()
        for _ in range(2):
            with closing(HistoryStore(self.root)) as store:
                self.assertNotIn("hashtags", [r[1] for r in store._db.execute("PRAGMA table_info(tweets)")])
                self.assertEqual(store.record_page(query="#obsolete")["total"], 0)
                self.assertEqual(store.record_page(query="#사진_1", favorite_only=True)["total"], 1)
                self.assertEqual(store._db.execute("SELECT tag FROM media_tags").fetchone()[0], "previous choice")
                self.assertEqual(store._db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_an_older_shared_snapshot_cannot_recreate_the_index_or_erase_a_post(self):
        with closing(sqlite3.connect(":memory:")) as source:
            source.execute("CREATE TABLE tweets(tweet_id TEXT PRIMARY KEY,content TEXT,hashtags TEXT,updated_at TEXT)")
            source.executemany("INSERT INTO tweets VALUES (?,?,?,?)", [
                ("101", "", "#ignored", "2099"), ("102", "갱신 #원문", "#ignored", "2099")])
            with self.store._db as target:
                _merge_history(target, source)
            self.assertEqual(source.execute("SELECT hashtags FROM tweets LIMIT 1").fetchone()[0], "#ignored")
        self.assertEqual(self.ids("#사진_1"), ["101"])
        self.assertEqual(self.ids("#원문"), ["102"])
        self.assertEqual(self.ids("#ignored"), [])
        self.assertNotIn("hashtags", [r[1] for r in self.store._db.execute("PRAGMA table_info(tweets)")])
