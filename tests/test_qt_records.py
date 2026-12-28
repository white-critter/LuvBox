"""The records controller lists runs and unsaved media off the UI thread and gates retries."""
from pathlib import Path
import tempfile
import time
from threading import Event, get_ident
import unittest
from unittest.mock import patch

from tests import app_data_isolation  # Never open the user's app data.
from PySide6.QtCore import QCoreApplication
from luvbox import activity, save_results, unsaved
from luvbox.protection import AccountGuard
from luvbox.history import HistoryStore
from luvbox.qt_records import RecordsController
from luvbox.storage import resolve_storage

MIB = 1048576


class RecordsControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='luvbox-records-qt-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / '사진 보관'
        self.output.mkdir()
        for name, value in (('luvbox.unsaved.unsaved_path', self.root / 'unsaved.sqlite3'),
                            ('luvbox.activity.activity_path', self.root / 'activity.sqlite3'),
                            ('luvbox.storage.records_root', self.root / 'records'),
                            ('luvbox.qt_library.records_root', self.root / 'records')):
            patcher = patch(name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        legacy = patch('luvbox.activity._legacy_row', return_value=None)
        legacy.start()
        self.addCleanup(legacy.stop)
        # These tests put a little over fifty items in a list to get a second page;
        # the tile view shows a hundred per page.
        paging = patch('luvbox.qt_records._UNSAVED_PAGE', 50)
        paging.start()
        self.addCleanup(paging.stop)
        self.records = RecordsController()
        self.addCleanup(self.close)
        self.retries = []
        self.records.retryRequested.connect(self.retries.append)

    def close(self):
        self.records.shutdown()
        self.wait(lambda: not self.records._worker.is_alive())

    def wait(self, predicate, seconds=8):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('Records operation did not settle')

    def add(self, items, account='alice'):
        unsaved.record(items, account=account, output_dir=str(self.output))

    @staticmethod
    def item(tweet, reason=unsaved.FAILED, num=1, media_type='photo', **fields):
        return {'tweet_id': tweet, 'num': num, 'media_type': media_type, 'reason': reason, 'author': 'carol',
                'posted_at': '2026-10-02T09:30:00+09:00', 'detail': '이유', **fields}

    def exclude(self, tweet='300', num=1, media_type='animated_gif'):
        """The catalog choice the excluded screen reads, independent of the ledger."""
        paths = resolve_storage(self.output, 'alice')
        store = HistoryStore.for_storage(paths)
        try:
            store.record_declined('flat', {'tweet_id': str(tweet), 'num': num, 'type': media_type,
                                           'author': {'name': 'dave'}},
                                  paths.media_dir / f'{tweet}_{num}.gif')
        finally:
            store.close()

    def open_unsaved(self, view='unsaved'):
        self.records.setLibrary('alice', str(self.output), False)
        self.records.setActive('unsaved', True)
        self.records.setUnsavedView(view)
        self.wait(lambda: not self.records.unsavedBusy)

    def test_a_reused_catalog_run_id_never_opens_another_saves_photos(self):
        paths = resolve_storage(self.output, "alice")
        store = HistoryStore.for_storage(paths)
        self.addCleanup(store.close)
        scope = save_results.scope("alice", self.output, False)
        receipts = []
        for day, tweet in ((1, "100"), (2, "200")):
            stamp = f"2026-12-0{day}T10:00:"
            with patch.object(save_results, "_now", return_value=stamp + "12.100000+09:00"):
                receipt, _ = save_results.begin(scope, 1, ())
            receipts.append(receipt)
            save_results.finish(scope, receipt, "finished", 1, 0, {}, set(), media={("flat", tweet, 1, "photo")})
            activity.record_outcome({"run_id": tweet, "status": "finished", "saved": 1, "history_run_id": 1,
                                     "finished_at": stamp + "12+09:00"}, origin="scheduled", account="alice",
                                    output_dir=str(self.output), started_at=stamp + "10+09:00")
        r = self.records
        r.setLibrary("alice", str(self.output), False)
        r.loadRuns(0)
        self.wait(lambda: not r.runBusy and r.runTotal == 2)
        for row, receipt in zip(r.runRows, reversed(receipts)):
            self.assertTrue(row["hasResult"])
            r.openResults(row["token"])
            self.wait(lambda: not r.resultBusy)
            self.assertEqual(r.saveResult["id"], receipt)
            r.closeResults()
        save_results.forget(scope, receipts[0])
        r.openResults(r.runRows[1]["token"])
        self.wait(lambda: not r.resultBusy)
        self.assertFalse(r.saveResult.get("id"))
        r.loadRuns(0)
        self.wait(lambda: not r.runBusy)
        self.assertEqual([row["hasResult"] for row in r.runRows], [True, False])

    def test_scheduled_result_cannot_be_discarded_or_retried_until_done(self):
        paths = resolve_storage(self.output, "alice")
        scope = save_results.scope("alice", self.output, False)
        key = ("100", 1, "photo")
        guard = AccountGuard("alice", sleep=lambda *_: None)
        guard.acquire(respect_cooldown=False)
        self.addCleanup(guard.close)
        store = HistoryStore.for_storage(paths)
        self.addCleanup(store.close)
        run = store.start_run("flat")
        receipt, _ = save_results.begin(scope, run, [key])
        r = self.records
        r.setLibrary("alice", str(self.output), False)
        r.openResults("")
        self.wait(lambda: not r.resultBusy)
        self.assertTrue(r.saveResult["running"])
        self.assertEqual(r.saveResult["eligible"], 0)
        r.eraseResult()
        r.resumeResult([])
        self.assertFalse(r.resultBusy)
        self.assertEqual(self.retries, [])
        self.assertEqual(save_results.read(scope)[1]["id"], receipt)
        store.finish_run(run, "error", saved=0, skipped=0)
        guard.close()
        r.openResults("")
        self.wait(lambda: not r.resultBusy)
        self.assertFalse(r.saveResult["running"])
        self.assertEqual(r.saveResult["totals"], [1, 0, 0, 0, 1])
        self.assertEqual(r.saveResult["eligible"], 1)
        r.showResult(receipt, "failed", 0)
        self.wait(lambda: not r.resultBusy)
        self.assertIn("이 조건에 해당하는 항목이 없습니다", r.saveResult["note"])
        self.assertFalse(r.saveResult["rows"])
        self.assertEqual(r.saveResult["eligible"], 0)
        self.assertEqual(r.saveResult["totals"][0], 1)
        r.showResult(receipt, "all", 0)
        self.wait(lambda: not r.resultBusy)
        self.assertEqual(len(r.saveResult["rows"]), 1)

    def test_shortcut_clears_on_change_of_library_or_erasure_of_that_result(self):
        r = self.records
        scope = save_results.scope("alice", self.output, False)
        receipt, _ = save_results.begin(scope, 1, ())
        shortcut = save_results.finish(scope, receipt, "finished", 1, 0, {}, set(),
                                       media={("flat", "101", 2, "video")})
        r.setLibrary('alice', str(self.output), False)
        r.remember_media(shortcut)
        self.assertTrue(r.hasNewMedia)
        r.setLibrary('bob', str(self.output), False)
        self.assertFalse(r.hasNewMedia)
        r.setLibrary('alice', str(self.output), False)
        r.remember_media(shortcut)
        r.openResults("")
        self.wait(lambda: not r.resultBusy)
        self.assertEqual(r.saveResult["mediaLabel"], "영상 1개")
        r.eraseResult()
        self.wait(lambda: not r.resultBusy)
        self.assertFalse(r.hasNewMedia)

    def test_result_cancel_stops_the_old_read_and_never_launches_a_retry(self):
        paths = resolve_storage(self.output, "alice")
        store = HistoryStore.for_storage(paths)
        self.addCleanup(store.close)
        scope = save_results.scope("alice", self.output, False)
        receipt, _ = save_results.begin(scope, 1, [])
        entries = {(str(i), 1, "photo"): ("failed", "", 0, 0) for i in range(1000, 1500)}
        save_results.finish(scope, receipt, "error", 0, 0, entries, set())
        r = self.records
        r.setLibrary("alice", str(self.output), False)
        r.openResults("")
        self.wait(lambda: not r.resultBusy)
        calls = []
        entered, release = Event(), Event()
        def check(batch):
            calls.extend(batch)
            entered.set()
            release.wait(5)
            return []

        with patch("luvbox.qt_records._ReadOnlyHistory.recorded_in", side_effect=check):
            r.resumeResult([])
            try:
                self.assertTrue(entered.wait(3))
                r.closeResults()
            finally:
                release.set()
            r.setActive("runs", True)
            self.wait(lambda: not r.runBusy)
        self.assertEqual(len(calls), 250)
        self.assertFalse(r.saveResult)
        self.assertFalse(self.retries)

    def test_clear_all_does_not_erase_new_or_updated_failures(self):
        self.add([self.item('100'), self.item('101')])
        self.open_unsaved()
        self.add([self.item('101'), self.item('102')])
        self.records.dismissAll()
        self.wait(lambda: not self.records.unsavedMutating and not self.records.unsavedBusy)
        self.assertEqual({row['tweet_id'] for row in self.records._unsaved_tokens.values()}, {'101', '102'})

    def test_a_later_exclusion_of_the_same_item_is_not_released_or_retried(self):
        self.exclude('100')
        self.exclude('200')
        self.open_unsaved('excluded')
        self.exclude('200')
        self.exclude('300')
        self.records.retryAll()
        self.wait(lambda: not self.records.unsavedMutating)
        self.assertEqual(self.retries, [('100_animated_gif_1',)])
        self.records.releaseAll()
        self.wait(lambda: not self.records.unsavedMutating and not self.records.unsavedBusy)
        self.assertEqual({row['tweet_id'] for row in self.records._unsaved_tokens.values()}, {'200', '300'})

    def check_no_stale_retry(self):
        records = self.records
        for request in (records.retrySelected, lambda: records.retry(records.unsavedRows[0]['token']),
                        records.retryAll):
            request()
            self.wait(lambda: not records.unsavedMutating)
            self.assertEqual(self.retries, [])
            self.assertIn('새로', records.unsavedStatus)

    def test_removed_failure_cannot_be_retried_from_an_old_tile(self):
        self.add([self.item('101')])
        self.open_unsaved()
        self.records.selectUnsavedPage()
        unsaved.remove('alice', self.output, [('101', 1, 'photo')])
        self.check_no_stale_retry()

    def test_replaced_failure_cannot_bypass_the_size_limit(self):
        self.add([self.item('102', media_type='video')])
        self.records.setVideoLimit(200)
        self.open_unsaved()
        self.records.selectUnsavedPage()
        self.add([self.item('102', unsaved.SIZE, media_type='video', size_bytes=340*MIB, limit_mb=200)])
        self.check_no_stale_retry()

    def test_only_the_current_explicit_exclusion_can_be_retried(self):
        self.exclude('103')
        self.open_unsaved('excluded')
        self.records.selectUnsavedPage()
        self.exclude('103')
        self.check_no_stale_retry()
        self.records.refreshUnsaved()
        self.wait(lambda: not self.records.unsavedBusy)
        self.records.retry(self.records.unsavedRows[0]['token'])
        self.wait(lambda: not self.records.unsavedMutating)
        self.assertEqual(self.retries, [('103_animated_gif_1',)])

    def test_a_new_exclusion_hides_the_failure_from_retry_pages_and_badge(self):
        self.add([self.item('104')])
        self.open_unsaved()
        self.records.selectUnsavedPage()
        self.exclude('104', media_type='photo')
        self.check_no_stale_retry()
        self.records.refresh()
        self.wait(lambda: not self.records.unsavedBusy and self.records.excludedCount == 1)
        self.assertEqual((self.records.unsavedCount, self.records.unsavedTotal, self.records.retryableCount),
                         (0, 0, 0))

    def test_a_count_refresh_does_not_replace_the_loaded_page(self):
        self.add([self.item('100')])
        self.open_unsaved()
        self.wait(lambda: self.records.unsavedCount == 1 and self.records.unsavedRows)
        page = self.records.unsavedRows
        updates = []
        self.records.unsavedRowsChanged.connect(lambda: updates.append(1))
        self.records.setActive('unsaved', False)
        self.add([self.item('101')])
        self.records.refresh()
        self.wait(lambda: self.records.unsavedCount == 2)
        self.app.processEvents()
        self.assertEqual(updates, [])
        self.assertIs(self.records.unsavedRows, page)

    def test_unsaved_rows_describe_each_media_and_count_what_needs_attention(self):
        self.add([self.item('100'),
                  self.item('200', unsaved.SIZE, 1, 'video', width=1280, height=720, duration=133,
                            size_bytes=340 * MIB, limit_mb=200),
                  self.item('300', unsaved.EXCLUDED)])
        self.exclude('300')
        self.open_unsaved()
        self.wait(lambda: self.records.unsavedCount == 2 and self.records.excludedCount == 1)
        self.assertEqual((self.records.unsavedCount, self.records.excludedCount, self.records.unsavedTotal), (2, 1, 2))
        rows = {row['reasonLabel']: row for row in self.records.unsavedRows}
        self.assertEqual(set(rows), {'저장 실패', '용량 제한'})
        self.assertEqual(rows['용량 제한']['info'], '영상 · 1280×720 · 2분 13초 · 약 340MB')
        self.assertEqual((rows['저장 실패']['author'], rows['저장 실패']['posted']), ('@carol', '2026-10-02'))
        self.records.setUnsavedView('excluded')
        self.wait(lambda: not self.records.unsavedBusy and self.records.unsavedTotal == 1)
        self.assertEqual(self.records.unsavedRows[0]['reasonLabel'], '직접 제외')

    def test_size_limited_media_retries_only_after_the_limit_was_raised(self):
        self.add([self.item('100'), self.item('200', unsaved.SIZE, 1, 'video', limit_mb=200)])
        self.records.setVideoLimit(200)
        self.open_unsaved()
        by_reason = {row['reason']: row for row in self.records.unsavedRows}
        self.assertTrue(by_reason['failed']['canRetry'])
        self.assertFalse(by_reason['size']['canRetry'])
        self.assertIn('크기 제한', by_reason['size']['hint'])
        self.assertEqual(self.records.retryableCount, 1)
        self.records.selectUnsavedPage()
        self.assertEqual((self.records.unsavedSelectedCount, self.records.selectedRetryableCount), (2, 1))
        self.records.retry(by_reason['size']['token'])
        self.assertEqual(self.retries, [])
        self.records.setVideoLimit(500)
        self.assertEqual(self.records.retryableCount, 2)
        self.assertEqual(self.records.selectedRetryableCount, 2)
        self.records.retry({row['reason']: row for row in self.records.unsavedRows}['size']['token'])
        self.wait(lambda: not self.records.unsavedMutating)
        self.assertEqual(self.retries, [('200_video_1',)])

    def test_retry_all_collects_every_page_and_skips_what_cannot_succeed(self):
        self.add([self.item(str(1000 + number)) for number in range(60)]
                 + [self.item('2000', unsaved.SIZE, 3, 'animated_gif', limit_mb=50)])
        self.records.setVideoLimit(50)
        self.open_unsaved()
        self.assertEqual((self.records.unsavedPages, len(self.records.unsavedRows)), (2, 50))
        self.records.retryAll()
        self.wait(lambda: bool(self.retries))
        keys = self.retries[0]
        self.assertEqual(len(keys), 60)
        self.assertNotIn('2000_animated_gif_3', keys)
        self.assertIn('1000_1', keys)

    def test_retry_all_stays_available_when_the_open_page_cannot_be_saved(self):
        self.add([self.item('4000')] + [
            self.item(str(3000 + number), unsaved.SIZE, 1, 'video', limit_mb=200) for number in range(50)])
        self.records.setVideoLimit(200)
        self.open_unsaved()
        self.assertEqual(self.records.unsavedPages, 2)
        self.assertTrue(self.records.unsavedRows)
        self.assertTrue(all(not row['canRetry'] for row in self.records.unsavedRows))
        self.assertEqual(self.records.retryableCount, 1)
        self.records.retryAll()
        self.wait(lambda: bool(self.retries))
        self.assertEqual(self.retries[0], ('4000_1',))

    def test_retry_count_is_read_off_the_ui_thread_and_refreshes_after_removal(self):
        self.add([self.item('4000')] + [
            self.item(str(3000 + number), unsaved.SIZE, 1, 'video', limit_mb=200) for number in range(51)])
        self.records.setVideoLimit(200)
        calls = []
        original = unsaved.retryable_count

        def read_count(*args):
            calls.append(get_ident())
            return original(*args)

        with patch.object(unsaved, 'retryable_count', side_effect=read_count):
            self.open_unsaved()
            self.assertEqual(self.records.retryableCount, 1)
            self.assertTrue(calls)
            self.assertNotIn(get_ident(), calls)
            unsaved.remove('alice', str(self.output), [('4000', 1, 'photo')])
            self.records.refresh()
            self.wait(lambda: not self.records.unsavedBusy)
            self.assertEqual(self.records.unsavedPages, 2)
            self.assertEqual(self.records.retryableCount, 0)

    def test_slow_retry_count_cannot_restore_an_old_video_limit(self):
        self.add([self.item(str(3000 + number), unsaved.SIZE, 1, 'video', limit_mb=200)
                  for number in range(51)])
        self.records.setVideoLimit(200)
        self.open_unsaved()
        entered, release = Event(), Event()
        original = unsaved.retryable_count

        def slow_count(account, output_dir, limit):
            if limit == 500:
                entered.set()
                if not release.wait(5):
                    raise RuntimeError('count was never released')
            return original(account, output_dir, limit)

        with patch.object(unsaved, 'retryable_count', side_effect=slow_count):
            try:
                self.records.setVideoLimit(500)
                self.assertTrue(entered.wait(2))
                self.records.setVideoLimit(200)
            finally:
                release.set()
            self.wait(lambda: not self.records.unsavedBusy)
            self.assertEqual(self.records.retryableCount, 0)
            self.assertTrue(all(not row['canRetry'] for row in self.records.unsavedRows))

    def test_old_failed_page_does_not_end_a_new_page_request(self):
        entered, release = Event(), Event()
        original = unsaved.page

        def slow_page(*args):
            if not entered.is_set():
                entered.set()
                release.wait(5)
                raise OSError('old page failed')
            return original(*args)

        delivered = []
        self.records._delivered.connect(delivered.append)
        with patch.object(unsaved, 'page', side_effect=slow_page):
            try:
                self.records.setLibrary('alice', str(self.output), False)
                self.records.loadUnsaved(0)
                self.assertTrue(entered.wait(2))
                old_serial = self.records._unsaved_serial
                self.records.loadUnsaved(1)
            finally:
                release.set()
            self.wait(lambda: not self.records.unsavedBusy)
        failure = next(event for event in delivered if event[0] == 'unsaved' and event[3])
        self.assertEqual(failure[2]['serial'], old_serial)
        self.assertEqual(self.records.unsavedError, '')

    def test_a_dismissal_that_fails_says_so_and_keeps_the_row(self):
        """The failure used to be wiped by the reload that followed it at once (found in 1.10.8)."""
        self.add([self.item('100'), self.item('200')])
        self.open_unsaved()
        self.wait(lambda: self.records.unsavedTotal == 2 and self.records.unsavedRows)
        with patch('luvbox.qt_records.unsaved.remove', side_effect=unsaved.UnsavedError('목록을 고치지 못했습니다.')):
            self.records.dismiss(self.records.unsavedRows[0]['token'])
            self.wait(lambda: self.records.unsavedError)
        for _ in range(20):
            self.app.processEvents()
            time.sleep(.005)
        self.assertIn('못했습니다', self.records.unsavedError)       # still shown after the events settled
        self.assertEqual((self.records.unsavedStatus, len(self.records.unsavedRows)), ('', 2))

    def test_counts_asked_again_while_one_waits_are_counted_once(self):
        """A finished save asks three times in a row, and each count looks at every saved file."""
        self.add([self.item('100')])
        self.open_unsaved()
        self.wait(lambda: self.records.unsavedCount == 1)
        started, release, counted = Event(), Event(), []
        count = self.records._missing_total

        def slow(*arguments):
            counted.append(1)
            started.set()
            release.wait(5)
            return count(*arguments)

        self.records.setActive('unsaved', False)
        with patch.object(self.records, '_missing_total', side_effect=slow):
            self.records.refresh()
            self.assertTrue(started.wait(5))
            for _ in range(3):                    # asked while the first one is still counting
                self.records.refresh()
            with self.records._condition:
                waiting = [item[0] for item in self.records._pending]
            self.assertEqual(waiting, ['counts'])
            release.set()
            self.wait(lambda: len(counted) == 2 and not self.records._pending)
        self.assertEqual(len(counted), 2)

    def test_dismissing_forgets_the_row_without_touching_other_lists(self):
        self.add([self.item('100'), self.item('200'), self.item('300', unsaved.EXCLUDED)])
        self.exclude('300')
        self.open_unsaved()
        self.wait(lambda: self.records.excludedCount == 1)
        self.records.dismiss(self.records.unsavedRows[0]['token'])
        self.wait(lambda: self.records.unsavedTotal == 1 and not self.records.unsavedBusy)
        self.assertEqual((self.records.unsavedCount, self.records.excludedCount), (1, 1))
        self.assertIn('저장된 파일에는 영향이 없습니다', self.records.unsavedStatus)
        self.records.dismissAll()
        self.wait(lambda: self.records.unsavedTotal == 0 and not self.records.unsavedBusy)
        self.assertEqual(self.records.excludedCount, 1)
        self.records.setUnsavedView('excluded')
        self.wait(lambda: self.records.unsavedTotal == 1 and not self.records.unsavedBusy)
        self.assertIn('이 사진 다시 받지 않기', self.records.unsavedRows[0]['detail'])

    def test_changing_account_or_folder_drops_the_old_list(self):
        self.add([self.item('100')])
        self.open_unsaved()
        self.assertEqual(self.records.unsavedTotal, 1)
        self.records.setLibrary('bob', str(self.output), False)
        self.assertEqual((self.records.unsavedTotal, self.records.unsavedCount, self.records.unsavedRows), (0, 0, []))
        self.wait(lambda: not self.records.unsavedBusy)
        self.assertEqual(self.records.unsavedTotal, 0)

    def test_run_rows_are_short_and_keep_unusual_results_visible(self):
        activity.record_outcome({'run_id': 'a', 'status': 'finished', 'saved': 12, 'skipped': 340, 'size_skipped': 1,
                                 'failed_media': 2, 'message': 'X가 보여 주는 좋아요 목록을 모두 확인했습니다. 삭제된 게시물은 빠질 수 있습니다.'},
                                origin='manual', account='alice', output_dir=str(self.output),
                                started_at='2026-10-30T21:05:12+09:00')
        activity.record_outcome({'run_id': 'b', 'status': 'error', 'message': 'X 연결이 만료됐습니다.',
                                 'log': str(self.root / 'logs' / 'scheduled-1.log')},
                                origin='scheduled', account='bob', output_dir=str(self.output),
                                started_at='2026-10-31T09:00:00+09:00')
        self.records.setLibrary('alice', str(self.output), False)
        self.records.setActive('runs', True)
        self.wait(lambda: not self.records.runBusy and self.records.runTotal == 2)
        newest, oldest = self.records.runRows
        self.assertEqual((newest['status'], newest['tone'], newest['account'], newest['origin'], newest['hasLog']),
                         ('실패', 'error', '@bob', '자동', True))
        self.assertEqual(newest['message'], 'X 연결이 만료됐습니다.')
        self.assertEqual((oldest['when'], oldest['summary'], oldest['message']),
                         ('2026-10-30 21:05', '저장 12개 · 이미 저장됨 340개 · 저장 못 함 3개', ''))

    def test_a_kept_local_preview_is_used_and_a_missing_one_stays_blank(self):
        from PIL import Image

        from luvbox import thumbcache

        self.add([self.item('100'), self.item('301', unsaved.EXCLUDED, media_type='photo')])
        self.exclude('301', media_type='photo')
        cache = thumbcache.Cache('alice')
        try:
            cache.put(('301', 1, 'photo'), Image.new('RGB', (32, 24), 'navy'))
        finally:
            cache.close()
        self.open_unsaved('excluded')
        self.wait(lambda: self.records.unsavedTotal == 1 and not self.records.unsavedBusy)
        # The row names where its tile asks for the picture; it does not carry the picture.
        row = self.records.unsavedRows[0]
        self.assertEqual(row['preview'], 'image://unsavedpreview/' + row['token'])
        self.assertEqual(self.records._previews.lookup(row['token']), ('alice', ('301', 1, 'photo')))
        self.records.setUnsavedView('unsaved')
        self.wait(lambda: not self.records.unsavedBusy and self.records.unsavedTotal == 1)
        self.assertEqual(self.records.unsavedRows[0]['preview'], '')

    def test_an_unreadable_ledger_is_reported_as_an_error_not_an_empty_list(self):
        (self.root / 'unsaved.sqlite3').write_bytes(b'broken' * 200)
        self.open_unsaved()
        self.assertTrue(self.records.unsavedError)
        self.assertEqual(self.records.unsavedRows, [])

    def test_clamped_append_reloads_through_without_duplicating_rows(self):
        self.add([self.item(str(1000 + i)) for i in range(110)])
        self.open_unsaved()
        self.wait(lambda: len(self.records.unsavedRows) == 50)
        # Load page 1 (rows 50..99), then shrink the list below page 2 before page 2 loads.
        self.records.loadMoreUnsaved()
        self.wait(lambda: len(self.records.unsavedRows) == 100 and not self.records.unsavedBusy)
        unsaved.remove(account='alice', output_dir=str(self.output),
                       items=[(str(1000 + i), 1, 'photo') for i in range(40)])
        self.records.loadMoreUnsaved()
        self.wait(lambda: not self.records.unsavedBusy)
        tokens = [row['token'] for row in self.records.unsavedRows]
        self.assertEqual(len(tokens), self.records.unsavedTotal)
        self.assertEqual(len(tokens), len(set(tokens)))

    def test_retry_batches_reach_the_end_even_if_earlier_items_keep_failing(self):
        paths = resolve_storage(self.output, 'alice')
        with HistoryStore.for_storage(paths) as store:
            store.set_missing_ignored([(str(n), 1, 'photo') for n in range(10000, 12003)], True)
        self.open_unsaved('excluded')
        self.wait(lambda: self.records.excludedCount == 2003)
        self.records.retryAll()
        self.wait(lambda: len(self.retries) == 1)
        self.assertEqual(len(self.retries[0]), 2000)
        self.assertEqual(self.records.retryRemaining, 3)
        self.records.setActive('unsaved', False)
        self.records.setActive('unsaved', True)
        self.wait(lambda: not self.records.unsavedBusy)
        self.records.retryAll()
        self.wait(lambda: len(self.retries) == 2)
        self.assertEqual(len(self.retries[1]), 3)
        self.assertEqual(len(set(self.retries[0] + self.retries[1])), 2003)
        self.assertEqual(self.records.retryRemaining, 0)
        self.records.retryAll()
        self.wait(lambda: len(self.retries) == 3)
        self.assertEqual(self.retries[0], self.retries[2])
        self.records.setLibrary('other', str(self.output), False)
        self.assertEqual(self.records.retryRemaining, 0)

    def test_retry_round_survives_closing_after_acceptance_and_respects_account(self):
        paths = resolve_storage(self.output, 'alice')
        with HistoryStore.for_storage(paths) as store:
            store.set_missing_ignored([(str(n), 1, 'photo') for n in range(10000, 12001)], True)
        self.open_unsaved('excluded')
        self.records.retryAll()
        self.wait(lambda: bool(self.retries))
        self.records.retry_start_result(True)
        self.close()
        self.records = RecordsController()
        self.records.retryRequested.connect(self.retries.append)
        self.open_unsaved('excluded')
        self.assertEqual(self.records.retryRemaining, 1)
        self.records.retryAll()
        self.wait(lambda: len(self.retries) == 2)
        self.assertEqual(len(set(self.retries[0] + self.retries[1])), 2001)
        self.records.retry_start_result(True)
        self.records.setLibrary('other', str(self.output), False)
        self.assertEqual(self.records.retryRemaining, 0)

    def test_missing_through_reads_lost_items_in_a_single_pass(self):
        paths = resolve_storage(self.output, 'alice')
        paths.media_dir.mkdir(parents=True, exist_ok=True)
        with HistoryStore.for_storage(paths) as store:
            for i in range(60):
                p = paths.media_dir / f'alice_{2000 + i}_1.jpg'
                p.write_bytes(b'x')
                store.record_media('flat', {'tweet_id': str(2000 + i), 'num': 1, 'type': 'photo',
                                            'author': {'name': 'alice'}}, p)
                p.unlink()
        self.open_unsaved('missing')
        self.wait(lambda: len(self.records.unsavedRows) == 50)
        self.records.loadMoreUnsaved()
        self.wait(lambda: len(self.records.unsavedRows) == 60 and not self.records.unsavedBusy)
        with patch.object(HistoryStore, '_lost_items', autospec=True, side_effect=HistoryStore._lost_items) as lost_spy, \
                patch.object(self.records, '_missing_total', wraps=self.records._missing_total) as counts:
            self.records.refresh()
            self.wait(lambda: not self.records.unsavedBusy and not self.records._pending and self.records.missingCount == 60)
        self.assertEqual(counts.call_count, 0)
        self.assertEqual(lost_spy.call_count, 1)  # single-pass missing through read without duplicate _lost_items in counts()
        self.assertEqual(len(self.records.unsavedRows), 60)


if __name__ == '__main__':
    unittest.main()
