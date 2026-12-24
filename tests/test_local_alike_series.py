"""The 폴더 정리 tab compares several '비슷함' photos one after another, on real files.

The rounds themselves are tested with stand-ins in test_alike_series. Here the
folder tab's own controller, its list, its checks and its move run: after each
move the list is read again under new keys, and the next photo is found under
the key it has then. Only the Recycle Bin is a folder the files are moved to.
"""

from contextlib import closing
from pathlib import Path
import shutil
from unittest.mock import patch

from PIL import Image

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from tests.test_local_folder_controller import FolderControllerCase, picture
from luvbox.local_store import LocalFolderStore
from luvbox.qt_local_folder import LocalManagementController
from luvbox.recycling import RecyclingError, file_signature


class RoundCase(FolderControllerCase):
    COLORS = {"a": (200, 30, 50), "b": (20, 160, 60), "c": (40, 60, 210)}

    def setUp(self):
        super().setUp()
        # Photos, each with the same picture saved at another size beside it.
        for name, color in self.COLORS.items():
            original = picture(self.folder / f"{name}.jpg", color, size=(64, 48))
            with Image.open(original) as image:
                image.resize((256, 192)).save(self.folder / f"{name}-again.png")
        self.bin = self.base / "bin"
        self.bin.mkdir()

        def recycle(path, expected=None):
            if expected is not None and file_signature(path) != tuple(expected):
                raise RecyclingError("changed")
            shutil.move(str(path), self.bin / Path(path).name)
            return str(self.bin / Path(path).name)

        stand_in = patch("luvbox.local_deletion.recycle_file", side_effect=recycle)
        stand_in.start()
        self.addCleanup(stand_in.stop)

    def begin(self, copy_of=""):
        """``copy_of`` names a photo that also has a copy with the same bytes in its group."""
        if copy_of:
            shutil.copyfile(self.folder / f"{copy_of}.jpg", self.folder / f"{copy_of}-copy.jpg")
        self.open()
        with closing(LocalFolderStore(self.folder)) as store:
            store.save_hashes([(f"{name}{suffix}", f"h-{name}{suffix}", "0" * 16, "")
                               for name in self.COLORS for suffix in (".jpg", "-again.png")])
            if copy_of:
                store.save_hashes([(f"{copy_of}-copy.jpg", f"h-{copy_of}.jpg", "0" * 16, "")])
            store.save_clusters([[f"{name}.jpg", f"{name}-again.png"] + ([f"{name}-copy.jpg"] if name == copy_of else [])
                                 for name in self.COLORS], "near")
            for name in self.COLORS:
                # The starred photo is the one its group keeps.
                store.toggle_favorite(store.row_by_rel(f"{name}.jpg")["rowid"])
        self.controller.setDuplicateOnly(True)
        self.settle()
        self.management = LocalManagementController(self.controller)
        self.addCleanup(lambda: (self.management.shutdown(),
                                 self.wait(lambda: not self.management._worker.is_alive())))

        def list_changed():
            # What the application does when files of this tab went to the Recycle Bin.
            keys = self.management.takeRecycledKeys()
            if keys is None or (keys and not self.controller.removeDeleted(keys)):
                self.controller.refresh()
        app_data_isolation.connect_for_test(self, self.management.libraryChanged, list_changed)

    def shown(self):
        pair = self.management.deleteAlike
        return (pair.get("keeper") or {}).get("name", ""), (pair.get("alike") or {}).get("name", "")

    def until_shown(self, name):
        self.wait(lambda: self.management.deleteConfirmationPending
                  and self.shown() == (f"{name}.jpg", f"{name}-again.png"), "pair of " + name)

    def until_over(self):
        self.wait(lambda: not self.management.mutating and not self.management.deleteConfirmationPending
                  and not self.controller.model.busy and not self.controller.duplicatesSettling, "round over")

    def names(self, folder):
        return sorted(path.name for path in folder.iterdir())


class LocalAlikeRoundTests(RoundCase):
    def test_the_cards_say_how_many_similar_photos_there_are(self):
        # A copy with the same bytes is no '비슷함' photo: it goes with the other copies, uncompared.
        self.begin(copy_of="b")
        self.assertEqual([row["caption"] for row in self.controller.model._rows if row.get("copy")], ["b-copy.jpg"])
        self.assertEqual(self.controller.alikeCount, 3)
        shown = [row["caption"] for row in self.controller.model._rows]
        alike = [row["caption"] for row in self.controller.model._rows
                 if row["key"] in self.controller.loadedAlikeKeys()]
        self.assertEqual(alike, [name for name in shown if name.endswith("-again.png")])
        self.assertEqual(len(alike), 3)

    def test_a_round_sends_and_keeps_photos_as_answered_and_finds_each_after_the_list_was_read_again(self):
        self.begin()
        order = [self.controller.model._rows[self.controller.model._positions[key]]["caption"][0]
                 for key in self.controller.loadedAlikeKeys()]
        self.assertEqual(sorted(order), ["a", "b", "c"])
        first_keys = set(self.controller.loadedAlikeKeys())

        self.management.compareAlike()
        self.until_shown(order[0])
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (1, 3))
        self.management.confirmDelete(False)
        # The move makes the list read itself again: the second photo is found under its new key.
        self.until_shown(order[1])
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (2, 3))
        self.assertNotIn(self.management._delete["rows"][0]["_key"], first_keys)
        self.assertEqual(self.names(self.bin), [f"{order[0]}-again.png"])
        self.management.keepAlike()
        self.until_shown(order[2])
        self.management.confirmDelete(False)
        self.until_over()

        self.assertEqual(self.management.error, "")
        self.assertEqual(self.management.status, "‘비슷함’ 3장 중 휴지통 이동 2장 · 그대로 둔 사진 1장")
        self.assertEqual(self.names(self.bin), sorted(f"{name}-again.png" for name in (order[0], order[2])))
        self.assertEqual(self.names(self.folder),
                         sorted(["a.jpg", "b.jpg", "c.jpg", f"{order[1]}-again.png"]))
        self.assertEqual(self.controller.alikeCount, 1)

    def test_a_photo_whose_photo_kept_is_gone_is_passed_over_and_the_others_go_on(self):
        self.begin()
        keys = self.controller.loadedAlikeKeys()
        order = [self.controller.model._rows[self.controller.model._positions[key]]["caption"][0] for key in keys]
        (self.folder / f"{order[0]}.jpg").unlink()

        self.management.prepareDelete(keys)
        self.until_shown(order[1])
        self.assertEqual((self.management.comparePosition, self.management.compareTotal), (2, 3))
        self.management.confirmDelete(False)
        self.until_shown(order[2])
        self.management.cancelDelete()
        self.until_over()

        self.assertEqual(self.names(self.bin), [f"{order[1]}-again.png"])
        self.assertTrue((self.folder / f"{order[0]}-again.png").exists())
        self.assertTrue((self.folder / f"{order[2]}-again.png").exists())
        self.assertEqual(self.management.error,
                         "‘비슷함’ 3장 중 휴지통 이동 1장 · 보내지 못한 사진 1장 · 비교하지 않은 사진 1장\n"
                         "남길 사진 파일이 없어 이 사진을 보낼 수 없습니다.")


class FarDownTheListTests(RoundCase):
    """More groups than the list reads at once (200 photos): the photos of a round can be far down."""

    COLORS = {f"p{index:03d}": (index * 2, 255 - index * 2, index * 37 % 256) for index in range(105)}

    def test_photos_far_down_the_list_are_found_after_each_reading(self):
        self.begin()
        model = self.controller.model
        self.assertEqual(model.count, 210)
        keys = self.controller.loadedAlikeKeys()
        self.assertEqual(len(keys), 105)
        last = keys[-3:]
        # None of the three is among the first 200 photos, the part a reading starts with.
        self.assertTrue(all(model._positions[key] >= 200 for key in last))
        names = [model._rows[model._positions[key]]["caption"] for key in last]

        self.management.prepareDelete(last)
        for index, name in enumerate(names):
            self.wait(lambda: self.management.deleteConfirmationPending and self.shown()[1] == name,
                      "pair of " + name)
            self.assertEqual((self.management.comparePosition, self.management.compareTotal), (index + 1, 3))
            self.management.confirmDelete(False)
        self.until_over()

        # After each move the list was read again as far as before, so each next photo was found.
        self.assertEqual((self.management.error, self.management.status), ("", "‘비슷함’ 3장 중 휴지통 이동 3장"))
        self.assertEqual(self.names(self.bin), sorted(names))
        self.assertEqual(self.controller.alikeCount, 102)


if __name__ == "__main__":
    import unittest

    unittest.main()
