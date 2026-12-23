"""Release 1.17.0. Carry pending work, honour the chosen scope, keep exact successes."""
from contextlib import closing
import os
import shutil
import sqlite3
import unittest
from unittest.mock import Mock, patch

from tests import app_data_isolation  # noqa: F401
from tests import test_update_1160 as previous
from luvbox import relink
from luvbox.duplicates import compute_file_hash
from luvbox import save_results as results
from luvbox.history import HistoryError, HistoryStore

PHOTO = ("100", 1, "photo")
FAILURE = ("failed", "writer", 0, 0)


class MovedPhotoTests(unittest.TestCase):
    setUp = previous.LibraryTests.setUp
    moved = previous.LibraryTests.moved

    def test_bad_previews_do_not_take_slots_and_more_is_exact(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            files = [self.moved_path.with_name(f"사진 {i}.png") for i in range(21)]
            for path in files:
                path.write_bytes(b"x" * len(self.original))
            paths = [(p, store.media_dir, False) for p in [*files, self.moved_path]]
            with patch.object(store, "_scan_files", return_value=paths):
                found, more = relink.search(store, self.key)
                self.assertEqual([c.path for c, _ in found], [self.moved_path])
                self.assertFalse(more)
                for path in files:
                    path.write_bytes(self.original)
                found, more = relink.search(store, self.key)
                self.assertTrue(more)
                self.assertEqual(len(found), 20)
                selected, _ = relink.compare(store, self.key, self.moved_path)
                self.assertEqual(selected.path, self.moved_path)

    def test_direct_pick_and_undo_restore_exact_paths_favorites_and_cached_hashes(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            altered = self.moved_path.rename(self.moved_path.with_name("2026_1.png"))
            self.assertEqual(relink.candidates(store, self.key), [])
            store.save_image_hashes([("flat", *self.key, len(self.original), compute_file_hash(altered), "")])
            before = relink._state(store, self.key)
            candidate, _ = relink.compare(store, self.key, altered)
            self.assertEqual(candidate.reason, "파일 내용 일치")
            undo = relink.connect(store, candidate)
            self.assertFalse(store._lost_targets([self.key]))
        with closing(HistoryStore.for_storage(self.paths)) as store:
            relink.undo(store, undo)
            self.assertEqual(relink._state(store, self.key), before)
            self.assertEqual(store._lost_targets([self.key]), [self.key])
            self.assertEqual(altered.read_bytes(), self.original)
            self.assertFalse(self.source.exists())
            with self.assertRaises(HistoryError):
                relink.undo(store, undo)

    def test_never_preview_outside_cloud_special_or_claimed_paths(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            claimed = self.moved_path.with_name("등록.png")
            claimed.write_bytes(self.original)
            store.record_media("flat", dict(tweet_id="11", num=1, type="photo"), claimed)
            outside, private = self.base / "밖.png", store.media_dir / ".luvbox" / "안.png"
            private.parent.mkdir(exist_ok=True)
            for path in (outside, private):
                path.write_bytes(self.original)
            hardlink = store.media_dir / "하드 링크.png"
            hardlink.hardlink_to(outside)
            blocked = [outside, private, claimed, hardlink, store.media_dir / ".." / "밖.png"]
            if os.name == "nt":
                import _winapi
                other = self.base / "다른 폴더"
                other.mkdir()
                (other / "사본.png").write_bytes(self.original)
                junction = store.media_dir / "연결 경로"
                _winapi.CreateJunction(str(other), str(junction))
                blocked.append(junction / "사본.png")
            with patch.object(relink, "thumbnail") as decode:
                for path in blocked:
                    with self.assertRaises(HistoryError):
                        relink.compare(store, self.key, path)
                with patch.object(relink, "cloud_only", return_value=True), self.assertRaises(HistoryError):
                    relink.compare(store, self.key, self.moved_path)
                decode.assert_not_called()
            item, _ = relink.compare(store, self.key, self.moved_path)
            (self.base / "다른 이름.png").hardlink_to(self.moved_path)
            with self.assertRaises(HistoryError):
                relink.connect(store, item)
            self.assertEqual(store._lost_targets([self.key]), [self.key])
            self.assertEqual(self.moved_path.read_bytes(), self.original)

    def test_another_records_photo_keeps_its_owner_across_case_changes(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            claimed = self.moved_path.with_name("ÉtÉ.png")
            claimed.write_bytes(self.original)
            store.record_media("flat", dict(tweet_id="11", num=1, type="photo"), claimed)
            alias = claimed.with_name("été.png")
            with patch.object(relink, "thumbnail") as decode:
                with self.assertRaises(HistoryError):
                    relink.compare(store, self.key, alias)
                with patch.object(store, "_scan_files", return_value=[(alias, store.media_dir, False)]):
                    self.assertEqual(relink.search(store, self.key), ([], False))
                decode.assert_not_called()

    def test_undo_restores_multiple_layouts_and_favorites(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            self.source.write_bytes(self.original)
            second = self.moved_path.with_name("다른 위치.png")
            second.write_bytes(self.original)
            store.record_media("author", dict(tweet_id="10", num=1, type="photo"), second)
            self.source.unlink()
            second.unlink()
            before = relink._state(store, self.key)
            item, _ = relink.compare(store, self.key, self.moved_path)
            change = relink.connect(store, item)
            self.assertEqual(sum(bool(row["path"]) for row in change.after["media"]), 1)
            current = next(row["folder_mode"] for row in change.after["media"] if row["path"])
            self.assertTrue(any(r["folder_mode"] == current for r in change.after["favorites"]))
            self.assertFalse(store._lost_targets([self.key]))
            relink.undo(store, change)
            self.assertEqual(relink._state(store, self.key), before)
            self.assertEqual(self.moved_path.read_bytes(), self.original)
            self.assertFalse(self.source.exists() or second.exists())

    def test_undo_refuses_a_returned_original_or_an_edit_after_connecting(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.moved(store)
            candidate, _ = relink.compare(store, self.key, self.moved_path)
            change = relink.connect(store, candidate)
            self.source.write_bytes(self.original)
            with self.assertRaises(HistoryError):
                relink.undo(store, change)
            self.source.unlink()
            self.assertFalse(store.toggle_favorite("flat", *self.key))
            with self.assertRaises(HistoryError):
                relink.undo(store, change)
            self.assertFalse(store._lost_targets([self.key]))


class SavedPhotoLocationTests(unittest.TestCase):
    setUp = previous.LibraryTests.setUp

    def receipt(self, mode, tweet, path):
        metadata = dict(tweet_id=tweet, num=1, type="photo")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"original")
        with closing(HistoryStore.for_storage(self.paths)) as store:
            store.record_media(mode, metadata, path)
            store.toggle_favorite(mode, tweet, 1, "photo")
        receipt, _ = results.begin(self.scope, 1, ())
        results.finish(self.scope, receipt, "finished", 1, 0, {}, set(), photos={(mode, tweet, 1, "photo")})
        return receipt, metadata

    def keys(self, receipt, **filters):
        from luvbox.qt_library import LibraryRepository, _Request
        repository = LibraryRepository()
        repository.provider = Mock()
        self.addCleanup(repository.configure, None)
        repository.configure(_Request(1, "writer", str(self.paths.output_dir), False, receipt=receipt, **filters))
        total, rows = repository.read("1", 0, 10)
        self.assertEqual(total, len(rows))
        return [row["key"] for row in rows]

    def test_receipt_follows_a_renamed_file_both_ways_but_not_another_attachment(self):
        for tweet, before, after in (("100", "flat", "author"), ("101", "author", "flat")):
            with self.subTest(before=before):
                flat = self.paths.media_dir / f"writer_{tweet}_1.jpg"
                author = flat.parent / "writer" / flat.name
                source, target = (flat, author) if before == "flat" else (author, flat)
                receipt, metadata = self.receipt(before, tweet, source)
                self.assertEqual(self.keys(receipt), [f"g1_{before}_{tweet}_1_photo"])
                target.parent.mkdir(exist_ok=True)
                source.rename(target)
                with closing(HistoryStore.for_storage(self.paths)) as store:
                    store.record_media(after, metadata, target, status="existing")
                    extra = target.with_name(f"writer_{tweet}_2.jpg")
                    extra.write_bytes(b"original")
                    store.record_media(after, dict(metadata, num=2), extra)
                expected = [f"g1_{after}_{tweet}_1_photo"]
                self.assertEqual(self.keys(receipt), expected)
                self.assertEqual(self.keys(receipt, favorite_only=True), expected)
                self.assertEqual(results.saved_items(self.scope, receipt), {(before, tweet, 1, "photo")})
                self.assertEqual(results.read(self.scope, receipt)[1]["photos"], 1)

    def test_receipt_ignores_new_downloads_and_separate_copies_even_with_the_same_time_and_size(self):
        for tweet, status in (("100", "existing"), ("101", "saved")):
            with self.subTest(status=status):
                source = self.paths.media_dir / f"writer_{tweet}_1.jpg"
                receipt, metadata = self.receipt("flat", tweet, source)
                copy = self.paths.media_dir / "writer" / source.name
                copy.parent.mkdir(exist_ok=True)
                shutil.copy2(source, copy)
                with closing(HistoryStore.for_storage(self.paths)) as store:
                    store.record_media("author", metadata, copy, status=status)
                    self.assertEqual(self.keys(receipt), [f"g1_flat_{tweet}_1_photo"])
                    source.unlink()
                    store.record_media("author", metadata, copy, status="existing")
                self.assertEqual(self.keys(receipt), [])

    def test_receipt_follows_the_file_after_tagging_and_a_folder_scan(self):
        source = self.paths.media_dir / "writer_100_1.jpg"
        receipt, metadata = self.receipt("flat", "100", source)
        target = self.paths.media_dir / "writer" / source.name
        target.parent.mkdir()
        with closing(HistoryStore.for_storage(self.paths)) as store:
            original = store.media_record("flat", metadata)
            source.write_bytes(b"original with tags")
            store.mark_metadata(original, "embedded")
            source.rename(target)
            store.record_media("author", metadata, target, status="existing")
            store.import_legacy(refresh=True)
        self.assertEqual(self.keys(receipt), ["g1_author_100_1_photo"])

    def test_a_receipt_cannot_guess_a_move_from_an_older_catalog_or_change_it_while_reading(self):
        source = self.paths.media_dir / "writer_100_1.jpg"
        receipt, metadata = self.receipt("flat", "100", source)
        target = self.paths.media_dir / "writer" / source.name
        target.parent.mkdir()
        with closing(HistoryStore.for_storage(self.paths)) as store:
            with store._db:
                store._db.execute("ALTER TABLE media DROP COLUMN photo_stamp")
            self.assertEqual(self.keys(receipt), ["g1_flat_100_1_photo"])
            self.assertNotIn("photo_stamp", {c[1] for c in store._db.execute("PRAGMA table_info(media)")})
        source.rename(target)
        with closing(HistoryStore.for_storage(self.paths)) as store:
            store.record_media("author", metadata, target, status="existing")
        self.assertEqual(self.keys(receipt), [])


class QueueTests(unittest.TestCase):
    setUp = previous.LibraryTests.setUp

    def put(self, rows, run=1):
        receipt, _ = results.begin(self.scope, run, ())
        results.finish(self.scope, receipt, "finished", 0, 0, rows, set())
        return receipt

    def test_one_folder_check_is_shared_only_for_the_display_and_changes_invalidate_it(self):
        with closing(HistoryStore.for_storage(self.paths)) as store:
            directory = store.media_dir / "보관"
            directory.mkdir()
            keys = [(str(n), 1, "photo") for n in range(100, 104)]
            for tweet, num, media_type in keys:
                path = directory / f"{tweet}_1.jpg"
                path.write_bytes(b"photo")
                store.record_media("flat", dict(tweet_id=tweet, num=num, type=media_type), path)
                path.unlink()
            self.put(dict.fromkeys(keys, FAILURE))
            rows = results.remaining(self.scope)
            with patch.object(store, "_path_in_root", wraps=store._path_in_root) as checked:
                self.assertEqual(len(results.available(rows, store, 0)), 4)
                self.assertEqual(checked.call_count, 1)
                self.assertIsNone(store._folder_cache)
                results.available(rows, store, 0, display=False)
                self.assertEqual(checked.call_count, 5)
                results.available(rows, store, 0, actions={keys[2]})
                self.assertEqual(checked.call_count, 7)  # one display folder, one full check
            stable = store._stable_missing_folders
            def replaced(parents):
                directory.rename(directory.with_name("이전"))
                directory.mkdir()
                return stable(parents)
            with patch.object(store, "_stable_missing_folders", side_effect=replaced):
                self.assertFalse(results.available(rows, store, 0))
            (directory / "100_1.jpg").write_bytes(b"restored")
            self.assertEqual(len(results.available(rows, store, 0)), 3)
            with patch.object(store, "_real_folders", return_value=False):
                self.assertFalse(results.available(rows, store, 0))
            self.assertIsNone(store._folder_cache)

    def test_twentieth_result_survives_partial_retries_and_other_saves(self):
        entries = {(str(i), 1, "photo"): FAILURE for i in range(100, 3100)}
        first = self.put(entries)
        for index in range(2, 21):
            self.put({}, index)
        batch = list(entries)[:2000]
        next_id, known = results.begin(self.scope, 21, batch)
        self.assertEqual(known, set(entries))
        self.assertIsNone(results.read(self.scope, first)[1])
        results.finish(self.scope, next_id, "error", 1998, 0,
                       {batch[0]: FAILURE, batch[1]: ("waiting", "", 0, 0)}, set(batch[2:]))
        self.put({}, 22)
        remaining = results.remaining(self.scope)
        self.assertEqual(len(remaining), 1002)
        self.assertEqual(remaining[0]["reason"], "waiting")
        self.assertEqual(remaining[-1]["tweet"], "100")
        self.assertEqual({r["tweet"] for r in remaining}, {"100", "101"} | {str(i) for i in range(2100, 3100)})
        self.assertFalse(results.remaining((*self.scope[:2], 1)))
        with closing(HistoryStore.for_storage(self.paths)) as store:
            self.assertEqual(results.recheck(self.scope, store, "result",
                                             {PHOTO: str(first), ("2100", 1, "photo"): str(first)}, 200),
                             {("2100", 1, "photo")})
        receipt, _ = results.begin(self.scope, 23, ())
        results.finish(self.scope, receipt, "finished", 1002, 0, {}, set(entries))
        self.assertFalse(results.remaining(self.scope))

    def test_stale_dismiss_cannot_remove_replacement_or_another_library(self):
        first = self.put({PHOTO: FAILURE, ("101", 1, "photo"): FAILURE})
        second = self.put({PHOTO: ("size", "writer", 123, 10)}, 2)
        self.assertEqual(results.dismiss((*self.scope[:2], 1), {PHOTO: str(second)}), 0)
        selection = {PHOTO: str(first), ("101", 1, "photo"): str(first)}
        self.assertEqual(results.dismiss(self.scope, selection), 1)
        self.assertEqual(results.dismiss(self.scope, selection), 0)
        rows = results.remaining(self.scope)
        self.assertEqual([(r["tweet"], r["id"]) for r in rows], [("100", second)])
        self.assertEqual(results.read(self.scope, first)[1]["failed"], 2)

    def test_recovery_of_an_old_retry_cannot_reveal_the_earlier_failure_again(self):
        other = ("101", 1, "photo")
        first = self.put({PHOTO: FAILURE, other: FAILURE})
        with closing(HistoryStore.for_storage(self.paths)) as store:
            run = store.start_run("flat")
            # 1.16 wrote new waiting items without superseding old failures until finish().
            with patch.object(results, "_take_over"):
                active, _ = results.begin(self.scope, run, [PHOTO])
            self.assertEqual(len(results.read(self.scope, first)[2]), 2)
            store.recover_interrupted_runs()
            results.recover(self.scope, store)
            results.recover(self.scope, store)
            self.assertEqual(len(results.remaining(self.scope)), 2)
            self.assertEqual(results.dismiss(self.scope, {PHOTO: str(active)}), 1)
            self.assertEqual([r["tweet"] for r in results.remaining(self.scope)], [other[0]])
            _, picked, rows = results.read(self.scope, first)
            self.assertEqual(picked["failed"], 2)
            self.assertEqual([r["tweet"] for r in rows], [other[0]])

    def test_not_finished_is_not_unattempted_and_running_cannot_be_forgotten(self):
        self.put({PHOTO: FAILURE})
        with closing(HistoryStore.for_storage(self.paths)) as store:
            run = store.start_run("flat")
            active, _ = results.begin(self.scope, run, [PHOTO])
            results.forget(self.scope, active)
            self.assertEqual(results.read(self.scope, active)[1]["status"], "running")
            self.assertFalse(results.remaining(self.scope))
            store.recover_interrupted_runs()
            results.recover(self.scope, store)
            _, run, rows = results.read(self.scope, active)
            self.assertEqual(run["status"], "interrupted")
            self.assertEqual(run["incomplete"], 1)
            self.assertEqual(rows[0]["reason"], "incomplete")
            self.assertEqual(len(results.remaining(self.scope)), 1)

    def test_photo_gallery_uses_exact_membership_for_paging_and_duplicate_selection(self):
        from luvbox.qt_library import LibraryRepository, _Request
        photos = {("flat", t, 1, "photo") for t in ("101", "103", "105")}
        with closing(HistoryStore.for_storage(self.paths)) as store:
            all_items = []
            for tweet in range(100, 107):
                file = store.media_dir / f"writer_{tweet}_1.jpg"
                file.write_bytes(b"same")
                store.record_media("flat", dict(tweet_id=str(tweet), num=1, type="photo"), file)
                all_items.append(("flat", str(tweet), 1, "photo"))
            store.toggle_favorite("flat", "100", 1, "photo")
            store.save_image_hashes([(*key, 4, "aa", "0000000000000001") for key in all_items])
            store.save_clusters([all_items])
        receipt, _ = results.begin(self.scope, 1, ())
        results.finish(self.scope, receipt, "finished", 3, 4, {}, set(), photos=photos)
        repository = LibraryRepository()
        repository.provider = Mock()
        self.addCleanup(repository.configure, None)
        def configure(**kwargs):
            repository.configure(_Request(1, "writer", str(self.paths.output_dir), False, receipt=receipt, **kwargs))
        expected = {f"g1_flat_{t}_1_photo" for _, t, _, _ in photos}
        for order in ("posted", "saved", "posted_oldest", "liked"):
            configure(order=order)
            total, first = repository.read("1", 0, 2)
            _, second = repository.read("1", 2, 2)
            self.assertEqual(total, 3)
            self.assertEqual({r["key"] for r in first + second}, expected)
        configure(favorite_only=True)
        self.assertEqual(repository.read("1", 0, 10)[0], 0)
        configure(duplicate_only=True)
        self.assertEqual({r["key"] for r in repository.read("1", 0, 10)[1]}, expected)
        self.assertEqual(set(repository.duplicate_copy_keys(1)), expected)
        results.forget(self.scope, receipt)
        self.assertEqual(repository.read("1", 0, 10)[0], 0)
        self.assertFalse(repository.duplicate_copy_keys(1))

    def test_gallery_restriction_on_missing_or_older_receipts_is_read_only_and_empty(self):
        from luvbox.qt_library import _ReadOnlyHistory, _Request
        with closing(HistoryStore.for_storage(self.paths)) as store:
            photo = store.media_dir / "writer_100_1.jpg"
            photo.write_bytes(b"photo")
            store.record_media("flat", dict(tweet_id="100", num=1, type="photo"), photo)
        request = _Request(1, "writer", str(self.paths.output_dir), False, receipt=1)

        def read():
            with closing(_ReadOnlyHistory(self.paths)) as store:
                store.restrict_photos(request)
                return store.record_page()["total"]

        self.assertEqual(read(), 0)
        path = results._path()
        self.assertFalse(path.exists())
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE results(id INTEGER PRIMARY KEY)")
        self.assertEqual(read(), 0)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall(),
                             [("results",)])

    def test_result_filter_accepts_only_read_only_connections_and_the_same_library(self):
        from luvbox.qt_library import _ReadOnlyHistory, _Request
        with closing(HistoryStore.for_storage(self.paths)) as store:
            photo = store.media_dir / "writer_100_1.jpg"
            photo.write_bytes(b"photo")
            store.record_media("flat", dict(tweet_id="100", num=1, type="photo"), photo)
            receipt, _ = results.begin(self.scope, 1, ())
            results.finish(self.scope, receipt, "finished", 1, 0, {}, set(), photos={("flat", *PHOTO)})
            with self.assertRaises(OSError):
                results.photo_filter(store._db, self.scope, receipt)
        for account, separate, total in (("writer", False, 1), ("writer", True, 0), ("else", False, 0)):
            request = _Request(1, account, str(self.paths.output_dir), separate, receipt=receipt)
            with closing(_ReadOnlyHistory(self.paths)) as store:
                store.restrict_photos(request)
                self.assertEqual(store.record_page()["total"], total)
                with self.assertRaises(sqlite3.OperationalError):
                    store._db.execute("INSERT INTO receipts.details VALUES(99999,0,0)")

    def test_exact_run_membership_expires_independently_of_unfinished_work(self):
        old = self.put({})
        self.assertFalse(results.saved_items(self.scope, old))
        current, _ = results.begin(self.scope, 2, ())
        results.finish(self.scope, current, "finished", 1, 3, {}, set(), photos={("flat", *PHOTO)})
        self.assertEqual(results.saved_items(self.scope, current), {("flat", *PHOTO)})
        self.assertFalse(results.saved_items((*self.scope[:2], 1), current))
        results.forget(self.scope, current)
        self.assertFalse(results.saved_items(self.scope, current))
