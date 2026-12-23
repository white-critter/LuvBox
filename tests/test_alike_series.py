"""Several '비슷함' photos are compared one after another.

A '비슷함' photo (the same picture at another size or quality) goes to the
Recycle Bin only alone, after a person looked at it beside the photo its group
keeps. Several of them picked together were turned away with "one at a time",
so every photo had to be picked, sent and confirmed in its own round. Now the
comparison opens for the first, and after the person's answer (send it, keep
it, or stop) for the next: each photo is still shown beside the photo kept,
still moves alone, and never without its own confirmation.

After a move the list is read again and every key changes, so the next photo
is looked up again and asked for only once the list has settled. A photo that
cannot be compared, or that stayed at the move, is counted and the round goes
on; work that locks the files, another folder, a failed move or "stop" ends it.

The library and the move are stand-ins that record what was asked of them; the
rounds are ManagementController's.
"""

import threading
import time
import unittest

from PySide6.QtCore import QCoreApplication

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox.qt_library import ManifestError
from luvbox.qt_management import ManagementController
from luvbox.recycling import RecyclingError


def _name(key):
    """The part of a key that stays when the list is read again."""
    return key.split("_", 1)[1]


class _Library:
    holdReason = ""

    def __init__(self, alike):
        self._generation = 1
        self.alike = list(alike)
        self.asked = []
        self.settled = True
        self.filesLocked = False
        self.refused = {}
        self.gone = set()
        self.hold = None

    def key(self, name):
        return f"g{self._generation}_{name}"

    def alikeKeys(self, keys):
        return [key for key in keys if _name(key) in self.alike]

    def loadedAlikeKeys(self):
        return [self.key(name) for name in self.alike]

    def presentKey(self, key):
        return "" if _name(key) in self.gone else self.key(_name(key))

    def listSettled(self):
        return self.settled

    def deletionManifest(self, keys):
        self.asked.append(("copies", [_name(key) for key in keys]))
        return {"location": None, "generation": self._generation, "kept": 0,
                "rows": [{"path": "C:/x/" + _name(key), "_key": key} for key in keys]}

    def alikeManifest(self, key):
        name = _name(key)
        self.asked.append(("compare", name))
        if self.hold is not None:
            self.hold.wait(5)
        if key != self.key(name):
            raise ManifestError("목록이 바뀌었습니다. 사진을 다시 골라 주세요.")
        if name in self.refused:
            raise ManifestError(self.refused[name])
        return {"location": None, "generation": self._generation, "kept": 0,
                "rows": [{"path": "C:/x/" + name, "_key": key, "_alike_keeper": "C:/x/kept-" + name}],
                "alike": {"alike": {"name": name}, "keeper": {"name": "kept-" + name}}}

    def read_again(self):
        """What the application does after a move: the list is read from its start, under new keys."""
        self._generation += 1


class _Management(ManagementController):
    """The real rounds; only the move itself is recorded instead of done."""

    def __init__(self, library):
        self.moves = []
        self.outcomes = {}
        self.hold = None
        super().__init__(library)

    def _recycle(self, manifest, keep_deleted, generation):
        names = [_name(row["_key"]) for row in manifest["rows"]]
        self.moves.append((names, keep_deleted, [row.get("_alike_keeper") for row in manifest["rows"]]))
        if self.hold is not None:
            self.hold.wait(5)
        outcome = self.outcomes.get(names[0])
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is not None:
            return outcome
        return dict(total=1, recycled=1, failed=0, cancelled=0, protected=0, message="휴지통 이동 1개",
                    paths=[row["path"] for row in manifest["rows"]])


class SeriesCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def start(self, alike=("a", "b", "c")):
        self.library = _Library(alike)
        self.management = _Management(self.library)
        self.requested = []
        self.management.deleteConfirmationRequested.connect(lambda: self.requested.append(self.shown()))
        self.management.libraryChanged.connect(self.library.read_again)

        def close():
            self.management.shutdown()
            self.wait(lambda: not self.management._worker.is_alive())
        self.addCleanup(close)

    def wait(self, predicate, timeout=5):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.005)
        self.fail("management did not settle")

    def idle(self, seconds=0.15):
        """Let everything that could happen without a person happen."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.005)

    def shown(self):
        return (self.management.deleteAlike.get("alike") or {}).get("name", "")

    def pick(self, *names):
        self.management.prepareDelete([self.library.key(name) for name in names])

    def until_shown(self, name):
        self.wait(lambda: self.management.deleteConfirmationPending and self.shown() == name)

    def until_over(self):
        self.wait(lambda: not self.management.mutating and not self.management.deleteConfirmationPending)

    def compared(self):
        return [name for kind, name in self.library.asked if kind == "compare"]

    def moved(self):
        return [names for names, _keep, _keepers in self.management.moves]


class SeriesTests(SeriesCase):
    def test_several_similar_photos_are_compared_one_after_another(self):
        self.start()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (1, 3))
        self.assertEqual(self.management.error, "")
        self.management.confirmDelete(True)
        self.until_shown("b")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (2, 3))
        self.management.confirmDelete(True)
        self.until_shown("c")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (3, 3))
        self.management.confirmDelete(True)
        self.until_over()
        self.assertEqual(self.requested, ["a", "b", "c"])
        self.assertEqual(self.moved(), [["a"], ["b"], ["c"]])
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (0, 0))
        self.assertEqual(self.management.error, "")
        self.assertEqual(self.management.status, "‘비슷함’ 3장 중 휴지통 이동 3장")

    def test_each_photo_moves_alone_and_only_after_its_own_confirmation(self):
        self.start()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.idle()
        # Shown is not sent: nothing moves, and the next photo is not even looked at.
        self.assertEqual(self.management.moves, [])
        self.assertEqual(self.compared(), ["a"])
        self.management.confirmDelete(False)
        self.until_shown("b")
        self.idle()
        # One file, with the photo it was compared with, and the person's own choice about later saves.
        self.assertEqual(self.management.moves, [(["a"], False, ["C:/x/kept-a"])])
        self.assertEqual(self.compared(), ["a", "b"])
        self.management.confirmDelete(True)
        self.until_shown("c")
        self.assertEqual(self.management.moves[1:], [(["b"], True, ["C:/x/kept-b"])])

    def test_a_photo_kept_is_left_and_the_next_one_is_shown(self):
        self.start()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.management.keepAlike()
        self.until_shown("b")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (2, 3))
        self.management.confirmDelete(True)
        self.until_shown("c")
        self.management.keepAlike()
        self.until_over()
        self.assertEqual(self.moved(), [["b"]])
        self.assertEqual(self.management.error, "")
        self.assertEqual(self.management.status, "‘비슷함’ 3장 중 휴지통 이동 1장 · 그대로 둔 사진 2장")

    def test_stopping_leaves_the_rest_untouched(self):
        self.start()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.until_shown("b")
        self.management.cancelDelete()
        self.until_over()
        self.idle()
        self.assertEqual(self.moved(), [["a"]])
        self.assertEqual(self.compared(), ["a", "b"])
        self.assertEqual(self.management.compareTotal, 0)
        self.assertEqual(self.management.status, "‘비슷함’ 3장 중 휴지통 이동 1장 · 비교하지 않은 사진 2장")

    def test_stop_while_a_photo_is_moving_counts_that_move_and_shows_no_other_photo(self):
        self.start()
        self.management.hold = threading.Event()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.wait(lambda: self.management.moves)
        self.management.cancelDelete()
        self.idle()
        # The move under way is let finish; until then the round is not over.
        self.assertTrue(self.management.mutating)
        self.assertEqual(self.management.status, "휴지통 이동을 중단하는 중입니다")
        self.management.hold.set()
        self.until_over()
        self.idle()
        self.assertEqual(self.moved(), [["a"]])
        self.assertEqual(self.compared(), ["a"])
        self.assertEqual(self.management.status, "‘비슷함’ 3장 중 휴지통 이동 1장 · 비교하지 않은 사진 2장")

    def test_stop_while_a_photo_is_being_made_ready_shows_no_photo(self):
        self.start()
        self.library.hold = threading.Event()
        self.pick("a", "b")
        self.wait(lambda: self.compared() == ["a"])
        self.management.cancelDelete()
        self.library.hold.set()
        self.until_over()
        self.idle()
        self.assertEqual(self.requested, [])
        self.assertEqual(self.management.moves, [])
        self.assertEqual(self.compared(), ["a"])
        self.assertEqual((self.management.error, self.management.status), ("", "파일을 유지했습니다"))

    def test_stop_ends_it_like_cancel(self):
        self.start()
        self.pick("a", "b")
        self.until_shown("a")
        self.management.stop()
        self.until_over()
        self.idle()
        self.assertEqual(self.management.moves, [])
        self.assertEqual(self.compared(), ["a"])
        # Nothing was sent or kept: the same word as for one comparison cancelled.
        self.assertEqual((self.management.error, self.management.status), ("", "파일을 유지했습니다"))

    def test_one_photo_alone_is_no_series(self):
        self.start()
        self.pick("a")
        self.until_shown("a")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (0, 0))
        self.management.cancelDelete()
        self.assertEqual(self.management.status, "파일을 유지했습니다")
        self.pick("a")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.until_over()
        self.assertEqual(self.management.status, "휴지통 이동 1개")
        self.assertEqual(self.compared(), ["a", "a"])

    def test_keeping_the_one_photo_of_a_single_comparison_keeps_it(self):
        self.start()
        self.pick("a")
        self.until_shown("a")
        self.management.keepAlike()
        self.until_over()
        self.assertEqual(self.management.moves, [])
        self.assertEqual(self.management.status, "파일을 유지했습니다")

    def test_mixed_with_copies_goes_the_copies_way_and_starts_no_series(self):
        self.start(alike=("a", "b"))
        self.pick("a", "b", "copy")
        self.wait(lambda: self.management.deleteConfirmationPending)
        self.assertEqual(self.library.asked, [("copies", ["a", "b", "copy"])])
        self.assertEqual(self.management.compareTotal, 0)
        self.assertEqual(self.management.deleteAlike, {})

    def test_the_copies_confirmation_names_the_button_for_the_similar_photos_it_leaves(self):
        self.start(alike=("a", "b"))
        marked = self.library.deletionManifest

        def as_the_duplicate_view_marks_them(keys):
            manifest = marked(keys)
            for row in manifest["rows"]:
                row.update(_copy_keepers=["C:/x/kept"], _copy_near=_name(row["_key"]) in self.library.alike)
            return manifest
        self.library.deletionManifest = as_the_duplicate_view_marks_them
        self.pick("a", "b", "copy")
        self.wait(lambda: self.management.deleteConfirmationPending)
        self.assertIn("‘비슷함’ 2장은 그대로 둡니다. ‘비슷한 사진 비교’로 한 장씩 보낼 수 있습니다.",
                      self.management.deleteSummary)
        self.assertEqual(self.management.deleteCount, 1)
        self.assertEqual(self.management.deleteSummary.splitlines()[3:], ["copy"])
        self.management.confirmDelete(True)
        self.wait(lambda: not self.management.mutating)
        self.assertEqual(self.moved(), [["copy"]])


class ListReadAgainTests(SeriesCase):
    def test_the_next_photo_waits_for_the_list_to_be_read_again(self):
        self.start()
        self.management.libraryChanged.connect(lambda: setattr(self.library, "settled", False))
        self.pick("a", "b")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.wait(lambda: self.moved() == [["a"]])
        self.idle()
        # The list is still being read: the next photo is not asked for under a key that may be gone.
        self.assertEqual(self.compared(), ["a"])
        self.assertTrue(self.management.mutating)
        self.assertFalse(self.management.deleteConfirmationPending)
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (1, 2))
        self.library.settled = True
        self.until_shown("b")

    def test_the_next_photo_is_asked_for_under_the_key_it_has_now(self):
        self.start()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.until_shown("b")
        # The stand-in refuses a key of the list as it was before; "b" was shown, so its new key was used.
        self.assertEqual(self.library._generation, 2)
        self.assertEqual(self.management._delete["rows"][0]["_key"], "g2_b")
        self.management.keepAlike()
        self.until_shown("c")
        self.assertEqual(self.management._delete["rows"][0]["_key"], "g2_c")

    def test_a_photo_that_left_the_list_is_counted_and_the_round_goes_on(self):
        self.start()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.library.gone.add("b")
        self.management.confirmDelete(True)
        self.until_shown("c")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (3, 3))
        self.assertEqual(self.compared(), ["a", "c"])
        self.management.confirmDelete(True)
        self.until_over()
        self.assertEqual(self.moved(), [["a"], ["c"]])
        self.assertTrue(self.management.error.startswith("‘비슷함’ 3장 중 휴지통 이동 2장 · 보내지 못한 사진 1장\n"),
                        self.management.error)
        self.assertIn("목록에서 찾지 못했습니다", self.management.error)
        self.assertEqual(self.management.status, "")

    def test_a_list_that_never_settles_ends_the_round(self):
        self.start()
        self.management.libraryChanged.connect(lambda: setattr(self.library, "settled", False))
        self.management._settle_limit = 0.2
        self.pick("a", "b")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.until_over()
        self.assertEqual(self.compared(), ["a"])
        self.assertIn("‘비슷함’ 2장 중 휴지통 이동 1장 · 비교하지 않은 사진 1장", self.management.error)
        self.assertIn("목록을 다시 읽는 데 시간이 걸려", self.management.error)

    def test_stop_while_the_list_is_read_again_ends_the_round(self):
        self.start()
        self.management.libraryChanged.connect(lambda: setattr(self.library, "settled", False))
        self.pick("a", "b")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.wait(lambda: self.moved() == [["a"]] and self.library._generation == 2)
        self.management.cancelDelete()
        self.until_over()
        self.library.settled = True
        self.idle()
        self.assertEqual(self.compared(), ["a"])
        self.assertEqual(self.management.status, "‘비슷함’ 2장 중 휴지통 이동 1장 · 비교하지 않은 사진 1장")


class TroubleTests(SeriesCase):
    def test_a_refused_comparison_is_counted_and_the_next_one_is_shown(self):
        self.start()
        self.library.refused["b"] = "남길 사진 파일이 없어 이 사진을 보낼 수 없습니다."
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.management.keepAlike()
        self.until_shown("c")
        self.assertEqual(self.compared(), ["a", "b", "c"])
        self.assertEqual(self.requested, ["a", "c"])
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (3, 3))
        self.management.confirmDelete(True)
        self.until_over()
        self.assertEqual(self.management.error,
                         "‘비슷함’ 3장 중 휴지통 이동 1장 · 그대로 둔 사진 1장 · 보내지 못한 사진 1장\n"
                         "남길 사진 파일이 없어 이 사진을 보낼 수 없습니다.")
        self.assertEqual(self.management.status, "")

    def test_a_first_photo_that_cannot_be_compared_does_not_end_the_round(self):
        self.start()
        self.library.refused["a"] = "남길 사진 파일이 없어 이 사진을 보낼 수 없습니다."
        self.pick("a", "b")
        self.until_shown("b")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (2, 2))
        self.management.confirmDelete(True)
        self.until_over()
        self.assertEqual(self.moved(), [["b"]])
        self.assertIn("휴지통 이동 1장 · 보내지 못한 사진 1장", self.management.error)

    def test_when_none_can_be_compared_no_window_opens_and_the_reason_is_told(self):
        self.start(alike=("a", "b"))
        self.library.refused.update(a="남길 사진 파일이 없어 이 사진을 보낼 수 없습니다.",
                                    b="남길 사진 파일이 없어 이 사진을 보낼 수 없습니다.")
        self.pick("a", "b")
        self.until_over()
        self.assertEqual(self.requested, [])
        self.assertEqual(self.management.error,
                         "‘비슷함’ 2장 중 휴지통 이동 0장 · 보내지 못한 사진 2장\n"
                         "남길 사진 파일이 없어 이 사진을 보낼 수 없습니다.")

    def test_a_photo_that_stayed_at_the_move_is_counted_and_the_next_one_is_shown(self):
        self.start()
        self.pick("a", "b")
        self.until_shown("a")
        self.management.outcomes["a"] = dict(
            total=1, recycled=0, failed=0, cancelled=0, protected=1, paths=[],
            message="휴지통 이동 0개 · 그대로 둔 파일 1개\n남길 사진이 그대로 있고 같은 사진인지 다시 확인하지 못해 그대로 두었습니다.")
        self.management.confirmDelete(True)
        self.until_shown("b")
        self.management.confirmDelete(True)
        self.until_over()
        self.assertEqual(self.management.error,
                         "‘비슷함’ 2장 중 휴지통 이동 1장 · 보내지 못한 사진 1장\n"
                         "남길 사진이 그대로 있고 같은 사진인지 다시 확인하지 못해 그대로 두었습니다.")

    def test_a_move_that_fails_altogether_ends_the_round(self):
        self.start()
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.until_shown("b")
        self.management.outcomes["b"] = RecyclingError("휴지통을 쓸 수 없습니다.")
        self.management.confirmDelete(True)
        self.until_over()
        self.idle()
        self.assertEqual(self.compared(), ["a", "b"])
        self.assertEqual(self.management.error,
                         "‘비슷함’ 3장 중 휴지통 이동 1장 · 보내지 못한 사진 1장 · 비교하지 않은 사진 1장\n"
                         "휴지통을 쓸 수 없습니다.")

    def test_work_that_locks_the_files_ends_the_round(self):
        self.start()
        self.library.holdReason = "중복 검사가 끝난 뒤 다시 시도해 주세요."
        self.pick("a", "b", "c")
        self.until_shown("a")
        self.library.filesLocked = True
        self.management.keepAlike()
        self.until_over()
        self.idle()
        self.assertEqual(self.compared(), ["a"])
        self.assertEqual(self.management.error,
                         "‘비슷함’ 3장 중 휴지통 이동 0장 · 그대로 둔 사진 1장 · 비교하지 않은 사진 2장\n"
                         "중복 검사가 끝난 뒤 다시 시도해 주세요.")

    def test_a_save_that_starts_ends_the_round(self):
        self.start()
        self.pick("a", "b")
        self.until_shown("a")
        self.management.setLocked(True)
        self.management.keepAlike()
        self.wait(lambda: not self.management.mutating)
        self.idle()
        self.assertEqual(self.compared(), ["a"])
        self.assertEqual(self.management.compareTotal, 0)
        self.assertIn("비교하지 않은 사진 1장", self.management.error)

    def test_another_folder_or_account_ends_the_round_without_a_word(self):
        self.start()
        self.management.setLibrary("offline", "C:/x", False)
        self.pick("a", "b")
        self.until_shown("a")
        self.management.setLibrary("other", "C:/y", False)
        self.idle()
        self.assertFalse(self.management.mutating)
        self.assertFalse(self.management.deleteConfirmationPending)
        self.assertEqual(self.management.compareTotal, 0)
        self.assertEqual(self.compared(), ["a"])
        self.assertEqual((self.management.error, self.management.status), ("", ""))

    def test_closing_the_program_ends_the_round(self):
        self.start()
        self.management.libraryChanged.connect(lambda: setattr(self.library, "settled", False))
        self.pick("a", "b")
        self.until_shown("a")
        self.management.confirmDelete(True)
        self.wait(lambda: self.moved() == [["a"]] and self.library._generation == 2)
        self.management.shutdown()
        self.wait(lambda: not self.management._worker.is_alive())
        self.library.settled = True
        self.idle()
        self.assertEqual(self.compared(), ["a"])


class ButtonTests(SeriesCase):
    def test_the_button_compares_every_similar_photo_loaded(self):
        self.start()
        self.management.compareAlike()
        self.until_shown("a")
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (1, 3))
        self.management.keepAlike()
        self.until_shown("b")
        self.management.keepAlike()
        self.until_shown("c")
        self.management.keepAlike()
        self.until_over()
        self.assertEqual(self.management.moves, [])
        self.assertEqual(self.management.status, "‘비슷함’ 3장 중 휴지통 이동 0장 · 그대로 둔 사진 3장")

    def test_with_one_similar_photo_the_button_opens_the_single_comparison(self):
        self.start(alike=("a",))
        self.management.compareAlike()
        self.until_shown("a")
        self.assertEqual(self.management.compareTotal, 0)

    def test_without_similar_photos_the_button_says_so(self):
        self.start(alike=())
        self.management.compareAlike()
        self.idle(0.05)
        self.assertFalse(self.management.mutating)
        self.assertEqual(self.library.asked, [])
        self.assertEqual(self.management.status, "비교할 ‘비슷함’ 사진이 없습니다.")

    def test_the_button_waits_while_something_else_is_moving(self):
        self.start()
        self.pick("a", "b")
        self.until_shown("a")
        self.management.compareAlike()
        self.idle(0.05)
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (1, 2))
        self.assertEqual(self.compared(), ["a"])

    def test_the_button_is_refused_with_the_reason_while_files_are_locked(self):
        self.start()
        self.library.filesLocked = True
        self.library.holdReason = "중복 검사가 끝난 뒤 다시 시도해 주세요."
        self.management.compareAlike()
        self.idle(0.05)
        self.assertEqual(self.library.asked, [])
        self.assertEqual(self.management.error, "중복 검사가 끝난 뒤 다시 시도해 주세요.")


if __name__ == "__main__":
    unittest.main()
