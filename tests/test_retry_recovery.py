"""Retry visibility errors and completed-file choices across interrupted runs."""

import json
import re
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from gallery_dl import exception

from tests import test_core, test_missing_files
from tests.test_core import FakeHttpDownloader, SECRET
from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox import save_results, unsaved
from luvbox.core import run_worker
from luvbox.history import HistoryStore
from luvbox.recycling import file_signature


class RetryRecoveryTests(unittest.TestCase):
    setUp = test_missing_files.RetryWorkerTests.setUp
    tearDown = test_missing_files.RetryWorkerTests.tearDown
    set_session = test_missing_files.RetryWorkerTests.set_session
    worker = test_missing_files.RetryWorkerTests.worker
    flat = test_missing_files.RetryWorkerTests.flat
    entries = test_missing_files.RetryWorkerTests.entries
    saved_then_deleted = test_missing_files.RetryWorkerTests.saved_then_deleted
    retry = test_missing_files.RetryWorkerTests.retry

    def retry_errors(self, targets, tweets, errors):
        test_missing_files.FakeTweetExtractor.requested = []
        events = []

        def extractor(url):
            tweet_id = re.fullmatch(r"https://x\.com/i/web/status/([0-9]+)", url)[1]
            return test_missing_files.FakeTweetExtractor(url, tweets, error=errors.get(tweet_id))

        with patch("gallery_dl.extractor.find", side_effect=extractor), \
                patch("gallery_dl.downloader.find", return_value=FakeHttpDownloader):
            code = run_worker(self.flat(targets=tuple(targets)), events.append)
        self.assertNotIn(SECRET, json.dumps(events))
        self.assertEqual(events[-1]["type"], "finished")
        return code, events

    def check_unavailable_tweet(self, reason):
        self.saved_then_deleted()
        code, events = self.retry_errors(
            ["100_1", "200_1"], {"200": [(1, "photo")]},
            {"100": exception.AuthRequired(message=reason)})
        self.assertEqual(test_missing_files.FakeTweetExtractor.requested, ["100", "200"])
        self.assertEqual((code, events[-1]["status"], events[-1]["saved"], events[-1]["unavailable_tweets"]),
                         (0, "finished", 1, 1))
        self.assertTrue((self.output / "alice_200_1.jpg").is_file())
        self.assertFalse((self.output / "alice_100_1.jpg").exists())
        self.assertIn("twitter100_1", self.entries())
        self.assertFalse([event for event in events if event.get("level") in {"warning", "error"}])
        notices = [event["message"] for event in events if event["type"] == "log"]
        self.assertTrue(any("볼 수 없어" in text and "status/100" in text for text in notices))

    def test_protected_tweet_is_skipped_and_next_selected_tweet_downloads(self):
        self.check_unavailable_tweet("Protected Tweet")

    def test_age_restricted_tweet_is_skipped_and_next_selected_tweet_downloads(self):
        self.check_unavailable_tweet("NSFW Tweet")

    def test_visibility_exemption_does_not_hide_real_authentication_errors(self):
        self.saved_then_deleted()
        for reason in (None, "authenticated cookies", "Protected Tweet (401)", "NSFW Tweet: 403"):
            with self.subTest(reason=reason):
                code, events = self.retry_errors(
                    ["100_1", "200_1"], {"200": [(1, "photo")]},
                    {"100": exception.AuthRequired(message=reason)})
                self.assertEqual((code, events[-1]["status"]), (1, "error"))
                self.assertEqual(test_missing_files.FakeTweetExtractor.requested, ["100"])
                self.assertFalse((self.output / "alice_200_1.jpg").exists())

    def test_visibility_exemption_only_applies_to_individual_tweet_retries(self):
        for reason in ("Protected Tweet", "NSFW Tweet"):
            with self.subTest(reason=reason):
                code, events = self.worker(options=self.flat(), error=exception.AuthRequired(message=reason))
                self.assertNotEqual(code, 0)
                self.assertEqual(events[-1]["status"], "error")

    def test_retry_reconciles_but_does_not_download_a_pending_recycle(self):
        self.saved_then_deleted()
        path = self.output / "alice_100_1.jpg"
        path.write_bytes(b"synthetic file before interrupted recycle")
        location = test_core.resolve_storage(self.output, "myaccount")
        with closing(HistoryStore.for_storage(location)) as store:
            row = store.media_record("flat", {"tweet_id": "100", "num": 1, "type": "photo"})
            store.begin_deletion("pending-test", row, True, file_signature(path))
        staged = self.base / "recycled-fixture.jpg"
        path.rename(staged)
        before_archive = self.entries()
        code, events = self.retry(["100_1"], {"100": [(1, "photo")]})
        self.assertEqual((code, events[-1]["status"]), (1, "error"))
        self.assertIn("휴지통 이동이 중단", events[-1]["message"])
        self.assertEqual(test_missing_files.FakeTweetExtractor.requested, [])
        self.assertEqual(staged.read_bytes(), b"synthetic file before interrupted recycle")
        self.assertFalse(path.exists())
        self.assertEqual(self.entries(), before_archive)
        with closing(HistoryStore.for_storage(location)) as store:
            self.assertEqual(store.ignored_media(), {("100", 1, "photo")})
            self.assertEqual(store.deletion_page()["rows"][0]["status"], "interrupted")

    def hide_deleted_files(self):
        self.saved_then_deleted()
        location = test_core.resolve_storage(self.output, "myaccount")
        with closing(HistoryStore.for_storage(location)) as store:
            store.set_missing_ignored([("100", 1, "photo"), ("200", 1, "photo")], True)

    def check_partial_recovery(self, code, events, status):
        self.assertEqual((code, events[-1]["status"], events[-1]["recovered"]),
                         (0 if status == "stopped" else 1, status, 1))
        self.assertTrue((self.output / "alice_100_1.jpg").is_file())
        self.assertFalse((self.output / "alice_200_1.jpg").exists())
        self.assertTrue({"twitter100_1", "twitter200_1"} <= self.entries())
        location = test_core.resolve_storage(self.output, "myaccount")
        with closing(HistoryStore.for_storage(location)) as store:
            self.assertEqual(store.ignored_media(), {("200", 1, "photo")})
        # The folder snapshot carries the completed choice to another PC too.
        with closing(sqlite3.connect(location.snapshot_dir / ".luvbox-history.sqlite3")) as db:
            self.assertEqual(set(db.execute("SELECT tweet_id,num,media_type FROM missing_choices WHERE ignored=1")),
                             {("200", 1, "photo")})

    def test_final_worker_check_does_not_turn_empty_retry_into_a_likes_scan(self):
        self.saved_then_deleted()
        self.retry(["100_1"], {}, unavailable={"100"})
        scope = save_results.scope("myaccount", self.output, False)
        receipt = save_results.read(scope)[1]
        mark = unsaved.page("myaccount", self.output)["rows"][0]["last_seen"]
        locations = test_core.resolve_storage(self.output, "myaccount")
        with closing(HistoryStore.for_storage(locations)) as store:
            version = store._missing_version(store._lost_locations(("100", 1, "photo")))
            store.set_missing_ignored([("100", 1, "photo")], True)
        for view, version in (("unsaved", mark), ("missing", version), ("result", str(receipt["id"]))):
            events = []
            with patch("gallery_dl.extractor.find") as find:
                code = run_worker(self.flat(targets=("100_1",), retry_view=view, retry_marks=[version]), events.append)
                find.assert_not_called()
            self.assertNotEqual(code, 0)
            self.assertIn("새로", events[-1]["message"])
        with closing(HistoryStore.for_storage(locations)) as store:
            self.assertIn(("100", 1, "photo"), store.ignored_media())
        self.assertEqual(save_results.read(scope)[1]["id"], receipt["id"])

    def test_fresh_missing_and_excluded_versions_round_trip_through_worker_options(self):
        self.saved_then_deleted()
        locations = test_core.resolve_storage(self.output, "myaccount")
        with closing(HistoryStore.for_storage(locations)) as store:
            missing = store._missing_version(store._lost_locations(("100", 1, "photo")))
            store.set_missing_ignored([("200", 1, "photo")], True)
            excluded = store._excluded_scope()[("200", 1, "photo")]
        for key, view, mark in (("100_1", "missing", missing), ("200_1", "excluded", excluded)):
            options = self.flat(targets=[key], retry_view=view, retry_marks=[mark])
            events = []
            with patch("gallery_dl.extractor.find", side_effect=lambda url: test_missing_files.FakeTweetExtractor(
                    url, {"100": [(1, "photo")], "200": [(1, "photo")]})), patch(
                    "gallery_dl.downloader.find", return_value=FakeHttpDownloader):
                self.assertEqual(run_worker(options, events.append), 0, events[-1])
            self.assertEqual(events[-1]["recovered"], 1)
        with closing(HistoryStore.for_storage(locations)) as store:
            self.assertFalse(store.ignored_media())
            self.assertEqual(store._lost_identities(), {("300", 1, "photo")})

    def test_only_the_still_valid_targets_reach_the_downloader(self):
        self.saved_then_deleted()
        self.retry(["100_1", "200_1"], {}, unavailable={"100", "200"})
        scope = save_results.scope("myaccount", self.output, False)
        receipt = save_results.read(scope)[1]
        mark = str(receipt["id"])
        self.retry(["100_1"], {"100": [(1, "photo")]})
        options = self.flat(targets=("100_1", "200_1"), retry_view="result", retry_marks=(mark, mark))
        events = []
        test_missing_files.FakeTweetExtractor.requested = []
        with patch("gallery_dl.extractor.find", side_effect=lambda url: test_missing_files.FakeTweetExtractor(
                url, {"100": [(1, "photo")], "200": [(1, "photo")]})), patch(
                "gallery_dl.downloader.find", return_value=FakeHttpDownloader):
            self.assertEqual(run_worker(options, events.append), 0)
        self.assertEqual(test_missing_files.FakeTweetExtractor.requested, ["200"])
        latest = save_results.read(scope)[1]
        self.assertEqual(save_results.saved_items(scope, latest["id"]), {("flat", "200", 1, "photo")})
        self.assertFalse(save_results.remaining(scope))

    def test_rate_limit_identifies_the_reached_post_separately_from_the_tail(self):
        self.saved_then_deleted()
        self.retry_errors(["100_1", "200_1", "300_1"], {"100": [(1, "photo")]},
                          {"200": exception.AbortExtraction("429 rate limit")})
        scope = save_results.scope("myaccount", self.output, False)
        _, run, pending = save_results.read(scope)
        self.assertEqual((run["waiting"], run["incomplete"], run["saved"]), (1, 1, 1))
        self.assertEqual([(r["tweet"], r["reason"]) for r in pending], [("200", "rate"), ("300", "waiting")])

    def test_stop_during_a_post_keeps_later_posts_distinct(self):
        self.saved_then_deleted()
        extractor = test_missing_files.FakeTweetExtractor
        normal = extractor.items
        flag = self.base / "stop.flag"

        def stop_in_post(job):
            if job.tweet_id == "200":
                flag.touch()
            yield from normal(job)

        with patch.object(extractor, "items", stop_in_post):
            code, events = self.retry(["100_1", "200_1", "300_1"],
                                      {"100": [(1, "photo")], "200": [(1, "photo")]})
        self.assertEqual((code, events[-1]["status"]), (0, "stopped"))
        scope = save_results.scope("myaccount", self.output, False)
        _, run, pending = save_results.read(scope)
        self.assertEqual((run["waiting"], run["incomplete"], run["saved"]), (1, 1, 1))
        self.assertEqual([(r["tweet"], r["reason"]) for r in pending], [("200", "incomplete"), ("300", "waiting")])

    def test_receipt_keeps_only_the_unattempted_target_on_stop(self):
        self.saved_then_deleted()
        code, events = self.retry(["100_1", "200_1"], {"100": [(1, "photo")]}, stop_after=1)
        self.assertEqual((code, events[-1]["status"]), (0, "stopped"))
        scope = save_results.scope("myaccount", self.output, False)
        _, run, pending = save_results.read(scope)
        self.assertEqual((run["waiting"], run["failed"]), (1, 0))
        self.assertEqual([(r["tweet"], r["reason"]) for r in pending], [("200", "waiting")])
        self.retry(["200_1"], {"200": [(1, "photo")]})
        self.assertFalse(save_results.read(scope, run["id"])[2])

    def test_successful_hidden_retry_is_restored_before_user_stop(self):
        self.hide_deleted_files()
        code, events = self.retry(["100_1", "200_1"], {"100": [(1, "photo")]}, stop_after=1)
        self.check_partial_recovery(code, events, "stopped")

    def test_successful_hidden_retry_is_restored_before_authentication_failure(self):
        self.hide_deleted_files()
        code, events = self.retry_errors(
            ["100_1", "200_1", "300_1"], {"100": [(1, "photo")], "300": [(1, "photo")]},
            {"200": exception.AuthRequired("authenticated cookies")})
        self.check_partial_recovery(code, events, "error")
        self.assertEqual(test_missing_files.FakeTweetExtractor.requested, ["100", "200"])

    def test_successful_hidden_retry_is_restored_before_rate_limit(self):
        self.hide_deleted_files()
        code, events = self.retry_errors(
            ["100_1", "200_1", "300_1"], {"100": [(1, "photo")], "300": [(1, "photo")]},
            {"200": exception.AbortExtraction("429 rate limit")})
        self.check_partial_recovery(code, events, "error")
        self.assertEqual(test_missing_files.FakeTweetExtractor.requested, ["100", "200"])
        self.assertIn("요청 한도", events[-1]["message"])


if __name__ == "__main__":
    unittest.main()
