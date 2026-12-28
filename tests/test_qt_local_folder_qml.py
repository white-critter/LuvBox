"""The "폴더 정리" tab in the real product window.

The third tab opens a folder of this PC (the folder dialog itself is the
system's, so the scene opens the folder through the same slot it calls), lists
its photos with their own thumbnails, previews one, finds duplicate copies and
moves one to the Recycle Bin (a stand-in folder here) with the gallery's
confirmation, without the X "다시 받지 않기" switch. The empty tab has one main
button and the opened tab none, the gallery tab is not shown as chosen while
this one is, and none of it loads optional processing modules.
"""

from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
try:
    from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
except ModuleNotFoundError:      # run as a script: the tests folder is the path
    import app_data_isolation  # noqa: F401


ROOT = Path(__file__).resolve().parents[1]
HEAVY = ("luvbox.clip_classifier", "luvbox.tag_learner", "onnxruntime", "numpy")


def scene():
    import faulthandler

    faulthandler.dump_traceback_later(80, exit=True)
    from contextlib import ExitStack
    import shutil
    import threading
    from unittest.mock import patch

    from PIL import Image
    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPoint, QPointF, Qt, qInstallMessageHandler
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression, qmlContext
    from PySide6.QtQuickControls2 import QQuickStyle
    from shiboken6 import delete

    sys.path.insert(0, str(ROOT))
    from luvbox.local_store import check_root
    from luvbox.qt_app import ApplicationController
    from luvbox.qt_wheel import WheelInputFilter

    QQuickStyle.setStyle("Basic")
    application = QApplication([])
    for filename in ("Pretendard-Regular.ttf", "Pretendard-Bold.ttf"):
        QFontDatabase.addApplicationFont(str(ROOT / "assets/fonts/Pretendard" / filename))
    font = QFont("Pretendard")
    font.setPixelSize(14)
    application.setFont(font)
    messages = []
    previous = qInstallMessageHandler(lambda _level, _context, message: messages.append(message))
    controller = engine = window = None
    resources = ExitStack()

    def settle(milliseconds=0):
        until = time.monotonic() + milliseconds / 1000
        while True:
            application.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if time.monotonic() >= until:
                return
            time.sleep(.003)

    def wait(predicate, label, timeout=10):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            settle()
            if predicate():
                return
            time.sleep(.003)
        raise AssertionError(label + ": timeout")

    def items(name):
        found, stack = [], [window.contentItem()]
        # Popups draw in the window's overlay, outside contentItem: their content is looked at too
        # (only theirs: a list's contentItem is already below contentItem).
        for popup in window.findChildren(QObject):
            content = popup.property("contentItem") if popup.inherits("QQuickPopup") else None
            if isinstance(content, QQuickItem):
                stack.append(content)
        while stack:
            node = stack.pop()
            if node.objectName() == name:
                found.append(node)
            stack.extend(node.childItems())
        return found

    def find(name):
        result = window.findChild(QObject, name)
        if result is not None:
            return result
        found = items(name)
        if not found:
            raise AssertionError("Missing product control: " + name)
        return found[0]

    def shown(name):
        return [item for item in items(name) if item.isVisible()]

    def point_of(item):
        return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()

    def click(item, label="", double=False):
        settle(60)
        if isinstance(item, str):
            label, item = item, find(item)
        assert item.property("visible") and item.property("enabled"), label
        if double:
            QTest.mouseDClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point_of(item))
        else:
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point_of(item))
        settle(30)

    def emphasised():
        return sorted(item.objectName() or str(item.property("text"))
                      for item in window.findChildren(QQuickItem)
                      if item.property("tone") == "primary" and item.isVisible())

    def loaded():
        return [name for name in HEAVY if name in sys.modules]

    try:
        base = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix="luvbox-folder-tab-qml-")))
        resources.enter_context(patch.object(Path, "home", return_value=base))
        resources.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": str(base)}))
        resources.enter_context(patch("luvbox.qt_schedule.task_status", return_value={"registered": False}))
        photos = base / "정리할 사진"
        photos.mkdir()
        for index in range(4):
            Image.new("RGB", (64, 48), (40 + index * 50, 90, 120)).save(photos / f"photo{index}.png")
        shutil.copyfile(photos / "photo0.png", photos / "photo0 - 복사본.png")
        shutil.copyfile(photos / "photo1.png", photos / "photo1 - 복사본.png")
        bin_folder = base / "bin"
        bin_folder.mkdir()

        def recycle(path, expected=None):
            target = bin_folder / Path(path).name
            Path(path).rename(target)
            return str(target)

        resources.enter_context(patch("luvbox.local_deletion.recycle_file", side_effect=recycle))
        (base / "LuvBox").mkdir(exist_ok=True)
        (base / "LuvBox/settings.json").write_text(
            json.dumps({"output_dir": str(base / "X 저장"), "auto_classify": False}), encoding="utf-8")

        controller = ApplicationController()
        wheel_filter = WheelInputFilter()
        engine = QQmlApplicationEngine()
        engine.addImageProvider("thumbs", controller.library.provider)
        engine.addImageProvider("localthumbs", controller.localFolder.provider)
        engine.setInitialProperties({"appController": controller, "galleryModel": controller.library.model,
                                     "wheelInputFilter": wheel_filter})
        engine.load(ROOT / "assets/qt/MainWindow.qml")
        assert engine.rootObjects(), messages
        window = engine.rootObjects()[0]
        window.resize(1280, 860)
        local = controller.localFolder

        # --- The third tab: chosen alone, its empty state has one main button.
        click("navLocalFolder")
        wait(lambda: window.property("currentScreen") == 3, "folder tab shown")
        assert find("navLocalFolder").property("checked") and not find("navGallery").property("checked")
        wait(lambda: shown("localFolderEmpty"), "empty state")
        assert emphasised() == ["localFolderChoose"], emphasised()

        # --- A folder opens (the folder dialog calls this slot) and lists its photos.
        assert local.openFolder(str(photos))
        wait(lambda: local.hasFolder and not local.filesLocked and local.model.count == 6, "folder listed")
        wait(lambda: len(shown("localFolderTile")) == 6, "tiles shown")
        assert emphasised() == [], emphasised()
        # The keys work at once: the list has the focus, not the hidden "폴더 선택".
        wait(lambda: find("localFolderGrid").property("activeFocus"), "the list has the keys")
        find("localFolderSelectionToggle").forceActiveFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(window, Qt.Key.Key_Tab)
        assert find("localFolderGrid").property("activeFocus"), "Tab skipped the folder grid"
        # Resizing the gallery's tiles also updates the folder tab's shared density.
        # Its thumbnails should only be requested after the folder tab is shown again.
        original_thumb_size = local.model._thumb_size
        click("navGallery")
        window.setProperty("densityRequest", 0)
        settle(120)
        assert local.model._thumb_size == original_thumb_size, "hidden folder requested thumbnails"
        click("navLocalFolder")
        wait(lambda: local.model._thumb_size != original_thumb_size, "visible folder updates its thumbnails")
        window.setProperty("densityRequest", 1)
        wait(lambda: local.model._thumb_size == original_thumb_size, "folder returns to the usual size")
        # Inside the X save folder the notice says what really happens to a photo sent away here.
        local.checkXOverlap(str(base))
        wait(lambda: shown("localFolderOverlap"), "overlap notice")
        notice = next(item for item in shown("localFolderOverlap")[0].childItems() if item.property("text"))
        assert "다시 받을 수 있습니다" in notice.property("text"), notice.property("text")
        local.checkXOverlap(str(base / "X 저장"))
        wait(lambda: not local.checkingXOverlap and not shown("localFolderOverlap"), "notice gone")
        displayed = "내 폴더 › " + photos.name
        assert local.folderPath == str(photos) and find("localFolderPath").property("text") == displayed
        assert find("localFolderMediaType").property("visible") and find("localFolderDensity").property("visible")
        search = find("localFolderSearch")
        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        for key in (Qt.Key.Key_P, Qt.Key.Key_H, Qt.Key.Key_O, Qt.Key.Key_T, Qt.Key.Key_O, Qt.Key.Key_0):
            QTest.keyClick(window, key)
        wait(lambda: local.model.count == 2 and not local.model.busy, "file name filter applied")
        click("localFolderSubfolders")
        wait(lambda: not local.includeSubfolders and not local.busy and not local.model.busy, "subfolders excluded")
        assert search.property("text") == "photo0" and local.model.count == 2
        finish_folder_check = threading.Event()

        def check_unavailable_folder(path):
            finish_folder_check.wait(5)
            return check_root(path)

        with patch("luvbox.qt_local_folder.check_root", side_effect=check_unavailable_folder):
            try:
                assert local.openFolder(str(base / "없는 폴더"))
                wait(lambda: "폴더를 확인하는 중" in find("localFolderStatus").property("text"), "opening progress")
                assert search.property("text") == "photo0" and local.model.count == 2
            finally:
                finish_folder_check.set()
            wait(lambda: local.folderError, "missing folder reported")
        assert search.property("text") == "photo0" and local.model.count == 2
        search.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: search.property("text") == "" and local.model.count == 6, "file name filter cleared")
        wait(lambda: len(shown("localFolderTile")) == 6, "all tiles drawn again")
        tile = shown("localFolderTile")[0]
        thumb = next(item for item in tile.childItems() if item.objectName() == "localFolderThumb")
        wait(lambda: thumb.property("paintedWidth") > 0, "thumbnail drawn")
        assert thumb.property("source").toString().startswith("image://localthumbs/"), thumb.property("source")

        # --- The preview opens on a double click and closes with Esc.
        click(tile, "tile", double=True)
        preview = find("localFolderPreview")
        wait(lambda: preview.property("visible") and local.selectedKey, "preview open")
        assert find("localFolderPreviewMaximize").property("visible")
        assert window.property("modalOpen")
        preview_media = find("localFolderPreviewImage")
        wait(lambda: preview_media.property("ready"), "preview MediaPreview ready")
        assert preview_media.property("canZoomIn")
        wait(lambda: str(photos.name) not in find("localFolderPreviewInfo").property("text")
             and find("localFolderPreviewInfo").property("text"), "photo details")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: not preview.property("visible"), "preview closed")
        assert preview_media.property("_released"), "preview released handle on close"
        # Retired shortcuts do nothing. Ctrl+F and F1 retain the current item.
        opened = local.selectedKey
        QTest.keyClick(window, Qt.Key.Key_F)
        QTest.keyClick(window, Qt.Key.Key_B)
        assert local.selectedKey == opened and not local.filterSummary
        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: find("localFolderSearch").property("activeFocus"), "Ctrl+F focuses search")
        assert local.selectedKey == opened
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: find("localFolderGrid").property("activeFocus"), "Esc returns focus to grid")
        QTest.keyClick(window, Qt.Key.Key_F1)
        help_dialog = find("shortcutHelp")
        wait(lambda: help_dialog.property("selected") and not window.property("modalOpen"), "key list")
        assert any(section["title"] == "폴더 정리" for section in help_dialog.property("sections").toVariant())
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: window.property("currentScreen") == 3 and not help_dialog.property("visible"), "key list closed")
        assert local.selectedKey == opened
        # Dragging across tiles draws a rectangle and picks what it touches.
        tiles = sorted(shown("localFolderTile"), key=lambda item: (item.mapToScene(QPointF(0, 0)).y(),
                                                                   item.mapToScene(QPointF(0, 0)).x()))
        begin, finish = point_of(tiles[0]), point_of(tiles[1])
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, begin)
        for step in range(1, 7):
            QTest.mouseMove(window, QPoint(begin.x() + (finish.x() - begin.x()) * step // 6, begin.y()))
            settle(15)
        wait(lambda: find("localFolderBand").property("visible"), "selection rectangle")
        wait(lambda: local.selectedCount == 2, "two tiles picked by the rectangle")
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, finish)
        settle(60)
        assert not find("localFolderBand").property("visible")
        assert set(local.selectedKeys) == {tiles[0].property("key"), tiles[1].property("key")}, local.selectedKeys
        grid = find("localFolderGrid")
        current = tiles[0].parentItem()
        grid.setProperty("currentIndex", current.property("index"))
        accessible = QQmlExpression(qmlContext(current), current, "Accessible.selected")
        assert accessible.evaluate()[0] is True
        local.toggleSelection(current.property("key"))
        assert current.property("key") not in local.selectedKeys
        assert accessible.evaluate()[0] is False, "focused tile was still reported as selected after deselection"
        local.toggleSelection(current.property("key"))
        first, last = find("localFolderSelectLoaded"), find("localFolderRecycleSelected")
        bar = find("localFolderSelectionBar")
        for width in (680, 512, 464):
            window.resize(width, 480)
            settle(120)
            assert abs(point_of(first).y() - point_of(last).y()) <= 1, (point_of(first), point_of(last))
            assert not find("localFolderSelectionCount").property("truncated")
            for name in ("localFolderChange", "localFolderDensity", "localFolderSelectionToggle"):
                control = find(name)
                assert control.mapToScene(QPointF(control.width(), 0)).x() <= window.width(), name
        picked = list(local.selectedKeys)
        click(find("localFolderInvertSelection"))
        assert not set(picked).intersection(local.selectedKeys)
        assert len(picked) + local.selectedCount == local.model.count
        QTest.keyClick(window, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: local.selectedKeys == picked, "reverse the folder selection again")
        assert bar.mapToScene(QPointF(bar.width(), 0)).x() >= last.mapToScene(QPointF(last.width(), 0)).x()
        window.resize(1280, 860)
        settle(120)
        local.clearSelection()
        local.setSelectionMode(False)

        # A mode switch can cancel restoration before the timer reaches its first tick.
        view, grid = find("localFolderView"), find("localFolderGrid")
        view.setProperty("pendingAnchor", 1)
        assert QMetaObject.invokeMethod(view, "placeAnchor")
        assert not grid.property("highlightFollowsCurrentItem")
        local.setDuplicateOnly(True)
        assert grid.property("highlightFollowsCurrentItem"), "mode switch left the grid highlight frozen"
        local.setDuplicateOnly(False)
        wait(lambda: not local.model.busy and local.model.count == 6, "normal grid restored")

        # --- Duplicates: found and shown as groups, with the gallery's tools.
        click("localFolderDuplicates")
        wait(lambda: shown("localFolderDuplicateTools"), "duplicate tools shown")
        assert find("localDuplicateHelp").property("visible")
        assert find("localFolderNear").property("text") == "비슷한 사진도 검사"
        click("localFolderScanDuplicates")
        wait(lambda: not local.filesLocked and local.duplicateCount == 4, "duplicates found")
        wait(lambda: shown("localDuplicateReview") and len(shown("duplicateGroup")) == 2, "duplicate view")

        def mark_first_group():
            group = shown("duplicateGroup")[0]
            click(next(item for item in group.findChildren(QQuickItem) if item.objectName() == "duplicateGroupDistinct"),
                  "not duplicates")
            wait(lambda: len(shown("duplicateGroup")) == 1 and local.distinctDuplicateCount == 1, "group marked")

        # "중복 아님" taken back, set again and cleared.
        mark_first_group()
        click("localFolderUndoDistinct")
        wait(lambda: len(shown("duplicateGroup")) == 2 and local.distinctDuplicateCount == 0, "mark taken back")
        mark_first_group()
        assert find("localFolderClearDistinct").property("text") == "중복 아님 1개 초기화",             find("localFolderClearDistinct").property("text")
        click("localFolderClearDistinct")
        wait(lambda: len(shown("duplicateGroup")) == 2 and local.distinctDuplicateCount == 0, "marks cleared")
        # Every copy picked at once and sent with the visible button and the gallery's confirmation.
        click("localFolderSelectDuplicates")
        wait(lambda: len(local.selectedKeys) == 2, "copies chosen")
        # An update must leave the current selection and layout intact.
        # Closing it restores access to the folder's controls.
        updates = controller.updates
        with patch.object(updates, "_found", {"version": "9.0.0", "notes": "\n".join(["변경 내용"] * 4),
                                              "installable": True, "size": 90000000}), \
                patch.object(updates, "_state", "available"), patch.object(updates, "_launcher_known", True), \
                patch.object(updates, "_cached_launcher", base / "LuvBox.exe"):
            updates.changed.emit()
            window.resize(680, 480)
            settle(120)
            tools, review = find("localFolderTools"), find("localDuplicateReview")
            wait(lambda: window.property("modalOpen") and find("updateNotes").property("visible"), "modal notice")
            assert local.selectedCount == 2 and not find("localDeleteConfirmation").property("visible")
            before_notice_close = (tools.height(), review.height(), bar.height())
            click("updateLaterButton")
            wait(lambda: not window.property("modalOpen"), "folder accessible again")
            assert before_notice_close == (tools.height(), review.height(), bar.height())
            settle(100)
            assert review.height() >= 120
            assert review.mapToScene(QPointF(0, review.height())).y() <= bar.mapToScene(QPointF(0, 0)).y()
            for item in (bar, last):
                assert item.mapToScene(QPointF(0, item.height())).y() <= window.height()
            for name in ("localFolderScanDuplicates", "localFolderSearch"):
                item = find(name)
                item.forceActiveFocus(Qt.FocusReason.TabFocusReason)
                wait(lambda: item.hasActiveFocus() and 0 <= item.mapToItem(tools, QPointF(0, 0)).y()
                     <= tools.height() - item.height() + 1, name + " revealed")
        updates.changed.emit()
        window.resize(1280, 860)
        settle(120)
        assert local.selectedCount == 2
        click("localFolderRecycleSelected")
        confirmation = find("localDeleteConfirmation")
        wait(lambda: confirmation.property("visible"), "confirmation")
        assert not any(item.isVisible() for item in items("deleteKeepSwitch")), "no X re-download switch here"
        assert emphasised() == ["confirmRecycle"], emphasised()
        click(next(item for item in shown("confirmRecycle")), "move")
        wait(lambda: not controller.localManagement.mutating and len(list(bin_folder.iterdir())) == 2, "moved")
        left = sorted(path.name for path in photos.iterdir())
        assert len([name for name in left if name.startswith("photo0")]) == 1, left
        assert len([name for name in left if name.startswith("photo1")]) == 1, left
        # What the Recycle Bin did is said on the tab's status line, as in the gallery.
        wait(lambda: "휴지통 이동 2개" in find("localFolderStatus").property("text"), "the move's result shown")
        # An X save running elsewhere does not switch this tab's comparison off ...
        controller._preparing = True
        controller.changed.emit()
        settle(40)
        assert controller.busy and not find("localDuplicateReview").property("workBusy")
        controller._preparing = False
        controller.changed.emit()
        # ... but a Recycle Bin that waits (a save into an overlapping folder) shows on the button.
        click("localFolderDuplicates")
        wait(lambda: not local.filterDuplicateOnly and not local.model.busy and local.model.count > 0,
             "folder list loaded again")
        local.selectLoaded()
        wait(lambda: local.selectedCount > 0, "photos picked")
        # The folder lies inside the X save folder and a save is running: the app holds the Recycle Bin.
        local.checkXOverlap(str(base))
        wait(lambda: local.overlapsXLibrary, "overlap checked")
        controller.download._running = True
        controller._state_changed()
        settle(40)
        assert controller.localManagement.locked
        recycle = find("localFolderRecycleSelected")
        assert not recycle.property("enabled") and recycle.property("tip"), (recycle.property("enabled"),
                                                                              recycle.property("tip"))
        QTest.keyClick(window, Qt.Key.Key_Delete)
        settle(60)
        assert not find("localDeleteConfirmation").property("visible")
        assert "저장" in find("localFolderStatus").property("text"), find("localFolderStatus").property("text")
        controller.download._running = False
        local.checkXOverlap(str(base / "X 저장"))
        controller._state_changed()
        settle(40)
        assert not controller.localManagement.locked
        local.clearSelection()
        local.setSelectionMode(False)
        # A focused order list keeps letters for itself: D does not open the duplicate view behind it.
        local.selectLoaded()
        wait(lambda: local.selectedCount > 0, "photos picked again")
        combo = find("localFolderOrder")
        combo.forceActiveFocus()
        settle(40)
        QTest.keyClick(window, Qt.Key.Key_D)
        settle(60)
        assert not local.filterDuplicateOnly
        QTest.keyClick(window, Qt.Key.Key_Delete)          # not a letter: the list passes it on
        settle(60)
        assert not find("localDeleteConfirmation").property("visible") and not controller.localManagement.mutating
        local.clearSelection()
        local.setSelectionMode(False)
        local.setDuplicateOnly(True)
        wait(lambda: local.filterDuplicateOnly, "duplicate view for the next step")

        click("localFolderDuplicates")
        wait(lambda: not local.filterDuplicateOnly, "list again")
        assert loaded() == [], ("the folder tab loaded optional processing modules", loaded())

        # --- A recent folder taken off the list from the empty tab (reached via the recent-folder menu's close action).
        from luvbox import local_store

        click("localFolderRecentButton")
        wait(lambda: find("localFolderRecentMenu").property("visible"), "recent menu")
        assert find("localFolderRecentMenu").property("contentItem").isVisible()
        assert any(item.property("text") == displayed for item in items("localFolderRecentEntry"))
        click("localFolderCloseAction")
        wait(lambda: not local.hasFolder and shown("localFolderEmpty"), "empty tab again")
        wait(lambda: shown("localFolderForget"), "the recent folder offers ×")
        assert shown("localFolderRecent")[0].property("text") == displayed
        click(shown("localFolderForget")[0], "take it off")
        dialog = find("localFolderForgetDialog")
        wait(lambda: dialog.property("visible"), "asked first")
        assert dialog.property("path") == str(photos)
        assert any(item.property("text") == displayed for item in dialog.findChildren(QQuickItem))
        assert window.property("modalOpen")
        # One main button in the dialog (the empty tab's own stays behind it).
        assert [name for name in emphasised() if name != "localFolderChoose"] == ["localFolderForgetConfirm"],             emphasised()
        assert not find("localFolderForgetErase").property("checked")
        click(next(item for item in shown("localFolderForgetConfirm")), "confirm")
        wait(lambda: not dialog.property("visible") and list(local.recentFolders) == [], "off the list")
        assert local_store.store_path(photos).exists()

        scrolled_folder = base / "scrolled"
        scrolled_folder.mkdir()
        with Image.new("RGB", (32, 24), (90, 30, 150)) as sample:
            sample.save(scrolled_folder / "scrolled-00.jpg")
        sample = (scrolled_folder / "scrolled-00.jpg").read_bytes()
        for index in range(1, 32):
            (scrolled_folder / f"scrolled-{index:02}.jpg").write_bytes(sample)
        assert local.openFolder(str(scrolled_folder))
        wait(lambda: not local.model.busy and local.model.count == 32, "scrollable folder loaded")
        window.resize(464, 480)
        settle(120)
        grid = find("localFolderGrid")
        grid.setProperty("contentY", grid.property("originY") + 2 * grid.property("cellHeight"))
        settle(120)
        scrolled = grid.property("contentY")
        assert scrolled > grid.property("originY")
        visible = sorted((item for item in shown("localFolderTile")
                          if 30 < grid.mapFromScene(QPointF(point_of(item))).y() < grid.height() - 30),
                         key=lambda item: (point_of(item).y(), point_of(item).x()))
        first, second = visible[:2]
        begin, finish = point_of(first), point_of(second)
        assert begin.y() == finish.y()
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, begin)
        for step in range(1, 7):
            QTest.mouseMove(window, QPoint(begin.x() + (finish.x() - begin.x()) * step // 6, begin.y()))
            settle(15)
        band = find("localFolderBand")
        wait(lambda: band.property("visible") and local.selectedCount == 2, "scrolled folder band selects two tiles")
        corner = band.mapToItem(grid, QPointF(0, 0))
        expected = grid.mapFromScene(QPointF(begin))
        assert abs(corner.x() - expected.x()) < 2 and abs(corner.y() - expected.y()) < 2, (corner, expected)
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, finish)
        assert set(local.selectedKeys) == {first.property("key"), second.property("key")}

        # --- Back to the gallery tab: chosen alone again.
        click("navGallery")
        wait(lambda: window.property("currentScreen") == 1, "gallery shown")
        assert find("navGallery").property("checked") and not find("navLocalFolder").property("checked")

        controller.requestClose()
        wait(lambda: controller.shutdownReady, "shutdown")
        window.close()
        wheel_filter.close()
        delete(engine)
        engine = None
        delete(controller)
        controller = None
        errors = [m for m in messages if any(term in m for term in (
            "ReferenceError", "TypeError", "Binding loop", "Cannot assign", "Cannot read", "is not a type",
            "Unable to assign", "Error:"))]
        assert not errors, errors
        print(json.dumps({"ok": True}))
    except BaseException:
        import traceback
        traceback.print_exc()
        print("qt messages:", messages[-15:], file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
    finally:
        if controller is not None:
            controller.requestClose()
            wait(lambda: controller.shutdownReady, "cleanup")
        if engine is not None:
            delete(engine)
        qInstallMessageHandler(previous)
        resources.close()


@unittest.skipUnless(find_spec("PySide6") is not None, "Qt dependencies are not installed")
class LocalFolderSceneTests(unittest.TestCase):
    def test_the_folder_tab_in_the_real_window(self):
        try:
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scene"],
                                    cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
                                    env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        except subprocess.TimeoutExpired as error:
            self.fail("scene timed out: " + str(error.stdout or "") + str(error.stderr or ""))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout.splitlines()[-1])["ok"])


if __name__ == "__main__":
    if "--scene" in sys.argv:
        scene()
    else:
        unittest.main()
