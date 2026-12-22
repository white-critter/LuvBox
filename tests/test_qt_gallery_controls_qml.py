"""Exercise product author/date filters, selection and recycle cancellation."""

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


def scene():
    from contextlib import ExitStack, closing
    from datetime import datetime, timezone, timedelta
    from unittest.mock import patch

    from PIL import Image
    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPointF, Qt, qInstallMessageHandler
    from PySide6.QtGui import QAccessible, QAccessibleActionInterface
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtQuickControls2 import QQuickStyle
    from shiboken6 import delete

    sys.path.insert(0, str(ROOT))
    from luvbox.history import HistoryStore
    from luvbox.storage import resolve_storage
    from luvbox.qt_app import ApplicationController
    from luvbox.qt_wheel import WheelInputFilter

    QQuickStyle.setStyle("Basic")
    application = QApplication([])
    messages = []
    previous = qInstallMessageHandler(lambda _level, _context, message: messages.append(message))
    controller = engine = window = None
    resources = ExitStack()

    def settle():
        application.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(.003)

    def wait(predicate, label):
        until = time.monotonic() + 8
        while time.monotonic() < until:
            settle()
            if predicate():
                return
        raise AssertionError(label + ": timeout")

    def find(name):
        result = window.findChild(QObject, name)
        if result is not None:
            return result
        stack = [window.contentItem()]
        popup = window.findChild(QObject, "galleryDatePickerPopup")
        if popup is not None and popup.property("contentItem") is not None:
            stack.append(popup.property("contentItem"))
        while stack:
            current = stack.pop()
            if current.objectName() == name:
                return current
            stack.extend(current.childItems())
        raise AssertionError("Missing product control: " + name)

    def click(name):
        # QQuick Layouts are polished on a frame boundary.  After opening or
        # closing the filters the button may be visible while mapToScene still
        # reports its previous position; let the new layout reach the window.
        QTest.qWait(30)
        item = find(name)
        assert item.property("visible") and item.property("enabled"), name
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        settle()

    def show_october():
        # The calendar opens on the current month; the fixture posts are in October 2026.
        picker = find("galleryDatePickerPopup")
        picker.setProperty("viewYear", 2026)
        picker.setProperty("viewMonth", 9)
        settle()

    def invoke(item, method):
        assert QMetaObject.invokeMethod(item, method), method

    try:
        folder = resources.enter_context(tempfile.TemporaryDirectory(prefix="luvbox-gallery-controls-"))
        resources.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": folder}))
        resources.enter_context(patch("luvbox.qt_schedule.task_status", return_value={"registered": False}))
        base = Path(folder)
        paths = resolve_storage(base / "사진 폴더", "offline")
        files = []
        with closing(HistoryStore.for_storage(paths)) as store:
            for index, author, day in ((100, "alice", 1), (101, "alice", 1),
                                        (102, "alice2", 1), (103, "bob", 1), (104, "alice", 2)):
                path = paths.media_dir / f"{author}_{index}_1.png"
                Image.new("RGB", (48, 32), (200, 30, 50)).save(path)
                store.record_media("flat", {"tweet_id": str(index), "num": 1, "type": "photo",
                                            "author": {"name": author},
                                            "date": datetime(2026, 10, day, 12, tzinfo=timezone(timedelta(hours=9)))}, path)
                files.append(path)
        preferences = base / "LuvBox/settings.json"
        preferences.write_text(json.dumps({"account": "offline", "output_dir": str(paths.output_dir)}), encoding="utf-8")
        originals = {path: path.read_bytes() for path in files}
        controller = ApplicationController()
        wheel = WheelInputFilter()
        engine = QQmlApplicationEngine()
        engine.addImageProvider("thumbs", controller.library.provider)
        engine.setInitialProperties({"appController": controller, "galleryModel": controller.library.model,
                                     "wheelInputFilter": wheel})
        engine.load(ROOT / "assets/qt/MainWindow.qml")
        assert engine.rootObjects(), messages
        window = engine.rootObjects()[0]
        wait(lambda: not controller.busy, "save screen ready")
        hint = find("saveReadinessHint")
        assert hint.property("visible") and "X 계정" in hint.property("text")
        assert not find("saveStartButton").property("enabled")
        # A saved token without a verified handle still needs a typed account.
        controller.accounts._connected = True
        controller.accounts.changed.emit()
        account_input = find("saveAccountInput")
        account_input.setProperty("text", "")
        settle()
        assert hint.property("visible") and "아이디" in hint.property("text")
        assert not find("saveStartButton").property("enabled")
        account_input.setProperty("text", "offline")
        settle()
        assert not hint.property("visible") and find("saveStartButton").property("enabled")
        controller.accounts._connected = False
        controller.accounts.changed.emit()
        window.setProperty("currentScreen", 1)
        wait(lambda: not controller.library.model.busy and controller.library.model.total == 5
             and len(controller.library.authors) == 3, "initial gallery")
        def toolbar_separated(label):
            # The search row, the filter chips, the two buttons beside them and the status
            # line: every visible control stays inside the window and none covers another.
            QTest.qWait(30)
            settle()
            for bar_name, minimum in (("gallerySearchRow", 4), ("galleryFilterBar", 7),
                                      ("galleryFilterRow", 3), ("galleryStatusLine", 1)):
                bar = find(bar_name)
                kids = [child for child in bar.childItems()
                        if child.property("visible") and child.property("width") >= 1 and child.property("height") >= 1]
                rects = []
                for child in kids:
                    origin = child.mapToScene(QPointF(0, 0))
                    rect = (origin.x(), origin.y(), child.property("width"), child.property("height"))
                    assert rect[0] >= 8 and rect[0] + rect[2] <= width - 8, (label, bar_name, rect, width)
                    rects.append((child.objectName(), rect))
                for index, (left_name, left) in enumerate(rects):
                    for right_name, right in rects[index + 1:]:
                        apart = (left[0] + left[2] <= right[0] + 0.5 or right[0] + right[2] <= left[0] + 0.5
                                 or left[1] + left[3] <= right[1] + 0.5 or right[1] + right[3] <= left[1] + 0.5)
                        assert apart, (label, bar_name, left_name, left, right_name, right)
                assert len(rects) >= minimum, (label, bar_name, [name for name, _rect in rects])
            # The rows follow each other from top to bottom: search, filters, status, pictures.
            tops = [find(name).mapToScene(QPointF(0, 0)).y()
                    for name in ("gallerySearchRow", "galleryFilterRow", "galleryStatusLine", "galleryGrid")]
            assert tops == sorted(tops) and len(set(tops)) == 4, (label, tops)

        for width, height in ((680, 480), (1080, 760)):
            window.setWidth(width)
            window.setHeight(height)
            settle()
            QTest.qWait(40)
            model = controller.library.model
            count = find("galleryCount")
            narrow = count.property("width")
            model._total = 1234567
            model._busy = True
            model.changed.emit()
            wait(lambda: find("galleryBusy").property("visible") and count.property("width") > narrow + 20,
                 "status line count grew while loading")
            toolbar_separated(f"busy {width}")
            model._busy = False
            model._total = 5
            model.changed.emit()
            wait(lambda: not find("galleryBusy").property("visible") and model.total == 5, "toolbar idle")
            toolbar_separated(f"idle {width}")
            # The quick filters are always in reach; only the date range folds away.
            author_combo = find("galleryAuthorFilter")
            for name in ("galleryFavoriteFilter", "galleryDuplicateFilter", "galleryAiMenuButton",
                         "galleryAuthorFilter", "galleryHashtagFilter", "galleryUserTagFilter", "galleryFilterToggle"):
                assert find(name).property("visible"), name
            assert author_combo.property("displayText") == "작성자"
            # Nothing is filtered yet, so there is nothing to clear.
            assert not find("galleryFilterReset").property("visible")
            if not find("galleryFilterToggle").property("checked"):
                assert not find("galleryDateFrom").property("visible")
                click("galleryFilterToggle")
            wait(lambda: find("galleryDateFrom").property("visible"), "date range shown")
            # The chips are placed on the next pass of the event loop and the rows on the next frame.
            QTest.qWait(40)
            settle()
            labels = [row["label"] for row in author_combo.property("model")]
            assert labels == ["작성자 전체", "@alice · 미디어 3개", "@alice2 · 미디어 1개", "@bob · 미디어 1개"], labels
            def inside(name, bar):
                node = find(name)
                while node is not None:
                    if node.objectName() == bar:
                        return True
                    node = node.parent()
                return False

            assert inside("galleryFilterToggle", "galleryFilterBar")
            assert inside("galleryFilterReset", "galleryFilterBar")
            names = ("galleryFavoriteFilter", "galleryDuplicateFilter", "galleryAiMenuButton",
                     "galleryAuthorFilter", "galleryHashtagFilter", "galleryUserTagFilter",
                     "galleryDateField", "galleryDateFrom",
                     "galleryDateTo", "galleryFilterToggle", "galleryRefresh", "gallerySelectionToggle")
            placed = []
            for name in names:
                item = find(name)
                origin = item.mapToScene(QPointF(0, 0))
                rect = (origin.x(), origin.y(), item.property("width"), item.property("height"))
                assert item.property("visible") and rect[2] >= 36 and rect[3] >= 36, (name, rect)
                assert rect[0] >= 16 and rect[0] + rect[2] <= width - 16, (name, rect, width)
                placed.append(rect)
            for index, left in enumerate(placed):
                for right in placed[index + 1:]:
                    apart = (left[0] + left[2] <= right[0] + 0.5 or right[0] + right[2] <= left[0] + 0.5
                             or left[1] + left[3] <= right[1] + 0.5 or right[1] + right[3] <= left[1] + 0.5)
                    assert apart, (left, right)
            bar = find("galleryFilterBar")
            kids = [child for child in bar.childItems() if child.property("visible")]
            total = sum(child.width() for child in kids) + 8 * max(0, len(kids) - 1)
            bands = [child.mapToScene(QPointF(0, 0)).y() for child in kids]
            if total <= bar.property("width") + 1:
                assert max(bands) - min(bands) <= 2, (width, total, bar.property("width"), bands)
            else:
                assert max(bands) - min(bands) >= 30, (width, total, bar.property("width"), bands)
            assert author_combo.property("width") <= 280 and find("galleryDateFrom").property("width") >= 136
            open_grid = find("galleryGrid").property("height")
            open_bar = find("galleryFilterBar").property("height")
            click("galleryFilterToggle")
            wait(lambda: not find("galleryDateFrom").property("visible")
                 and not find("galleryDateField").property("visible")
                 and find("galleryAuthorFilter").property("visible")
                 and find("galleryFilterToggle").property("visible"), "date range hidden")
            QTest.qWait(40)
            settle()
            closed_bar = find("galleryFilterBar").property("height")
            if closed_bar < open_bar - 20:
                # The range had a line of its own: the pictures get that line back.
                wait(lambda: find("galleryGrid").property("height") > open_grid + 20, "grid grew")
            else:
                assert closed_bar <= open_bar, (closed_bar, open_bar)
            click("galleryFilterToggle")
            wait(lambda: find("galleryDateFrom").property("visible"), "date range reopened")
            QTest.qWait(40)
            settle()
            assert find("galleryFilterBar").property("height") == open_bar, "the same lines come back"
            assert find("galleryHashtagFilter").property("displayText") == "해시태그"
            stats = find("statisticsDialog")
            invoke(stats, "open")
            wait(lambda: stats.property("visible"), "statistics dialog")
            assert 0 <= stats.property("x") and stats.property("width") <= width - 16, (width, stats.property("width"))
            assert 0 <= stats.property("y") and stats.property("height") <= height - 16, (height, stats.property("height"))
            invoke(stats, "close")
            wait(lambda: not stats.property("visible"), "statistics closed")
            # AI classification lives in its own toolbar menu, with a count per category.
            click("galleryAiMenuButton")
            ai_menu = find("galleryAiMenu")
            wait(lambda: ai_menu.property("visible"), "ai menu open")
            wait(lambda: len(controller.library.aiCategoryCounts) == 5, "ai counts loaded")
            assert all(row["count"] == 0 for row in controller.library.aiCategoryCounts)
            assert "0장" in find("galleryAiCategory_인물").property("text")
            invoke(find("galleryAiClear"), "click")
            confirm = find("aiClearConfirm")
            wait(lambda: confirm.property("visible"), "ai clear confirmation")
            assert confirm.property("width") + confirm.property("x") <= width
            assert confirm.property("height") + confirm.property("y") <= height
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not confirm.property("visible"), "ai clear cancelled")
            date_from, date_to = find("galleryDateFrom"), find("galleryDateTo")
            picker = find("galleryDatePickerPopup")
            from datetime import date, timedelta
            for button, days in (("galleryRecentWeek", 7), ("galleryRecentMonth", 30)):
                click("galleryDateFrom")
                wait(lambda: picker.property("visible"), "quick range calendar")
                today_date = date.fromisoformat(picker.property("todayIso"))
                click(button)
                wait(lambda: not picker.property("visible") and not controller.library.model.busy, "range applied")
                assert controller.library.dateFrom == (today_date - timedelta(days=days - 1)).isoformat()
                assert controller.library.dateTo == today_date.isoformat()
            controller.library.setAdvancedFilters(controller.library.filterAuthor, controller.library.dateField, "", "")
            wait(lambda: not controller.library.model.busy, "cleared quick range")
            # A date is applied the moment it is chosen: Space opens the calendar, a day closes it.
            invoke(date_from, "forceActiveFocus")
            settle()
            assert date_from.property("activeFocus")
            QTest.keyClick(window, Qt.Key.Key_Space)
            wait(lambda: picker.property("visible"), "date picker open via keyboard")
            today = int(picker.property("todayIso")[-2:])
            wait(lambda: find(f"datePickerDay_{today}").property("activeFocus"), "today receives focus")
            show_october()
            click("datePickerDay_1")
            wait(lambda: not picker.property("visible"), "date picker close")
            wait(lambda: controller.library.dateFrom == "2026-10-01" and not controller.library.model.busy, "start date applied")
            assert date_from.property("text") == "2026-10-01"
            assert controller.library.model.total == 5
            # Backspace clears it again.
            invoke(date_from, "forceActiveFocus")
            settle()
            QTest.keyClick(window, Qt.Key.Key_Backspace)
            wait(lambda: controller.library.dateFrom == "" and not controller.library.model.busy, "start date cleared")
            assert date_from.property("text") == ""
            if width == 1080:
                invoke(date_from, "forceActiveFocus")
                settle()
                QTest.keyClick(window, Qt.Key.Key_Space)
                wait(lambda: picker.property("visible"), "date picker for a keyboard day")
                show_october()
                invoke(find("datePickerDay_1"), "forceActiveFocus")
                settle()
                for key, month, day in ((Qt.Key.Key_Left, 8, 30), (Qt.Key.Key_Right, 9, 1),
                                        (Qt.Key.Key_Up, 8, 24), (Qt.Key.Key_Down, 9, 1)):
                    QTest.keyClick(window, key)
                    settle()
                    assert picker.property("viewMonth") == month, (key, month, day)
                    assert find(f"datePickerDay_{day}").property("activeFocus")
                assert controller.library.dateFrom == "" and controller.library.dateTo == ""
                # Crossing New Year's Day goes to December of the previous year.
                picker.setProperty("viewYear", 2027)
                picker.setProperty("viewMonth", 0)
                settle()
                invoke(find("datePickerDay_1"), "forceActiveFocus")
                QTest.keyClick(window, Qt.Key.Key_Left)
                settle()
                assert (picker.property("viewYear"), picker.property("viewMonth")) == (2026, 11)
                assert find("datePickerDay_31").property("activeFocus")
                QTest.keyClick(window, Qt.Key.Key_Right)
                settle()
                assert (picker.property("viewYear"), picker.property("viewMonth")) == (2027, 0)
                assert find("datePickerDay_1").property("activeFocus")
                for year, month, day, key, iso in (
                    (1, 0, 1, Qt.Key.Key_Left, "0001-01-01"),
                    (9999, 11, 31, Qt.Key.Key_Right, "9999-12-31"),
                ):
                    picker.setProperty("viewYear", year)
                    picker.setProperty("viewMonth", month)
                    settle()
                    item = find(f"datePickerDay_{day}")
                    invoke(item, "forceActiveFocus")
                    QTest.keyClick(window, key)
                    settle()
                    assert (picker.property("viewYear"), picker.property("viewMonth")) == (year, month)
                    assert item.property("activeFocus") and item.property("isoDate") == iso
                QTest.keyClick(window, Qt.Key.Key_Return)
                wait(lambda: not picker.property("visible") and controller.library.dateFrom == "9999-12-31",
                     "last date allowed for an open-ended range")
                invoke(date_to, "forceActiveFocus")
                QTest.keyClick(window, Qt.Key.Key_Space)
                wait(lambda: picker.property("visible"), "end picker opens near the start date")
                last_day = find("datePickerDay_31")
                assert not last_day.property("enabled")
                wait(lambda: find("datePickerDay_30").property("activeFocus"), "last valid end date receives focus")
                QTest.keyClick(window, Qt.Key.Key_Right)
                settle()
                assert find("datePickerDay_30").property("activeFocus")
                inaccessible_day = QAccessible.queryAccessibleInterface(last_day)
                assert inaccessible_day is not None and inaccessible_day.state().disabled
                inaccessible_day.actionInterface().doAction(QAccessibleActionInterface.pressAction())
                settle()
                assert picker.property("visible") and controller.library.dateTo == ""
                QTest.keyClick(window, Qt.Key.Key_Return)
                wait(lambda: not picker.property("visible") and controller.library.dateTo == "9999-12-30",
                     "last valid end date applied")
                assert controller.library.dateFrom == "9999-12-30"
                invoke(date_from, "forceActiveFocus")
                QTest.keyClick(window, Qt.Key.Key_Space)
                wait(lambda: picker.property("visible"), "start picker for a closed date range")
                assert not find("datePickerDay_31").property("enabled")
                QTest.keyClick(window, Qt.Key.Key_Escape)
                wait(lambda: not picker.property("visible"), "close range picker")
                for field in (date_from, date_to):
                    invoke(field, "forceActiveFocus")
                    QTest.keyClick(window, Qt.Key.Key_Backspace)
                wait(lambda: controller.library.dateFrom == "" and controller.library.dateTo == "",
                     "clear both date limits")
                invoke(date_from, "forceActiveFocus")
                QTest.keyClick(window, Qt.Key.Key_Space)
                wait(lambda: picker.property("visible"), "date picker reopened")
                show_october()
                invoke(find("datePickerDay_1"), "forceActiveFocus")
                QTest.keyClick(window, Qt.Key.Key_Right)
                QTest.keyClick(window, Qt.Key.Key_Return)
                wait(lambda: not picker.property("visible") and controller.library.dateFrom == "2026-10-02"
                     and not controller.library.model.busy, "keyboard chose the next day")
                invoke(date_from, "forceActiveFocus")
                settle()
                QTest.keyClick(window, Qt.Key.Key_Space)
                wait(lambda: picker.property("visible"), "reopen the selected date")
                wait(lambda: find("datePickerDay_2").property("activeFocus"), "selected day receives focus")
                QTest.keyClick(window, Qt.Key.Key_Right)
                wait(lambda: find("datePickerDay_3").property("activeFocus"), "focus a different date")
                QTest.keyClick(window, Qt.Key.Key_Escape)
                wait(lambda: not picker.property("visible") and date_from.property("activeFocus"),
                     "Escape returns focus to the date field")
                assert controller.library.dateFrom == "2026-10-02" and controller.library.dateTo == ""
                QTest.keyClick(window, Qt.Key.Key_Space)
                wait(lambda: picker.property("visible") and find("datePickerDay_2").property("activeFocus"),
                     "reopening returns to the applied date")
                day = QAccessible.queryAccessibleInterface(find("datePickerDay_1"))
                assert day is not None and day.actionInterface() is not None
                day.actionInterface().doAction(QAccessibleActionInterface.pressAction())
                wait(lambda: not picker.property("visible") and controller.library.dateFrom == "2026-10-01"
                     and not controller.library.model.busy, "accessible press chose the date")
                invoke(date_from, "forceActiveFocus")
                settle()
                QTest.keyClick(window, Qt.Key.Key_Backspace)
                wait(lambda: controller.library.dateFrom == "" and not controller.library.model.busy,
                     "keyboard date cleared")
            # Range: 2026-10-01 .. 2026-10-01.
            for field, name in ((date_from, "galleryDateFrom"), (date_to, "galleryDateTo")):
                click(name)
                wait(lambda: picker.property("visible"), "date picker open by mouse")
                show_october()
                click("datePickerDay_1")
                wait(lambda: not picker.property("visible"), "date picker close by mouse")
            wait(lambda: (controller.library.dateFrom, controller.library.dateTo) == ("2026-10-01", "2026-10-01")
                 and not controller.library.model.busy and controller.library.model.total == 4, "date range applied")
            # Choosing an author applies at once and keeps the dates.
            invoke(author_combo, "forceActiveFocus")
            settle()
            QTest.keyClick(window, Qt.Key.Key_Down)
            wait(lambda: controller.library.filterAuthor == "alice" and not controller.library.model.busy
                 and controller.library.model.total == 2, "author applied without a search step")
            assert (controller.library.dateFrom, controller.library.dateTo) == ("2026-10-01", "2026-10-01")
            assert author_combo.property("currentIndex") == 1
            assert author_combo.property("displayText") == "@alice" and author_combo.property("chosen")
            assert find("galleryFilterToggle").property("checked"), "the date range stays open"
            assert find("galleryFilterToggle").property("lit"), "the date chip is lit while a date is applied"
            # Now there is something to clear, and the button for it joins the chips.
            reset = find("galleryFilterReset")
            wait(lambda: reset.property("visible"), "clear-filters button shown")
            QTest.qWait(30)
            origin = reset.mapToScene(QPointF(0, 0))
            assert reset.property("width") >= 36 and reset.property("height") >= 36
            assert origin.x() >= 16 and origin.x() + reset.property("width") <= width - 16, (origin.x(), width)
            toolbar_separated(f"filtered {width}")
            # A start date after the end moves the end along instead of failing.
            click("galleryDateFrom")
            wait(lambda: picker.property("visible"), "date picker for an impossible range")
            show_october()
            click("datePickerDay_2")
            wait(lambda: controller.library.dateFrom == "2026-10-02" and not controller.library.model.busy, "range kept in order")
            assert controller.library.dateTo == "2026-10-02" and controller.library.model.total == 1
            assert controller.library.filterAuthor == "alice"
            # Back to the first day for the selection checks below.
            for name in ("galleryDateFrom", "galleryDateTo"):
                click(name)
                wait(lambda: picker.property("visible"), "date picker again")
                show_october()
                click("datePickerDay_1")
                wait(lambda: not picker.property("visible"), "date picker closed again")
            wait(lambda: (controller.library.dateFrom, controller.library.dateTo) == ("2026-10-01", "2026-10-01")
                 and not controller.library.model.busy and controller.library.model.total == 2, "exact author/date")
            assert "작성자 @alice" in find("galleryActiveFilters").property("text")
            assert find("galleryGrid").property("height") > 40
            click("gallerySelectionToggle")
            click("gallerySelectLoaded")
            assert controller.library.selectedCount == 2
            click("galleryInvertSelection")
            assert controller.library.selectedCount == 0
            invoke(find("galleryAuthorFilter"), "forceActiveFocus")
            QTest.keyClick(window, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
            assert controller.library.selectedCount == 0, "filter focus must block selection shortcuts"
            invoke(find("galleryGrid"), "forceActiveFocus")
            QTest.keyClick(window, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
            wait(lambda: controller.library.selectedCount == 2, "invert loaded gallery items")
            if width == 680:
                with patch.object(controller.library, "deletionManifest", side_effect=ValueError("changed")):
                    click("galleryRecycleSelected")
                    wait(lambda: bool(controller.management.error) and not controller.management.mutating,
                         "failed deletion preparation")
                notice = find("galleryManagementMessage")
                assert notice.property("visible") and notice.property("text") == controller.management.error
            click("galleryRecycleSelected")
            confirmation = find("deleteConfirmation")
            wait(lambda: confirmation.property("visible"), "delete confirmation")
            assert controller.management.deleteCount == 2
            if width == 680:
                QTest.keyClick(window, Qt.Key.Key_Escape)
            else:
                invoke(confirmation, "reject")
            wait(lambda: not controller.management.deleteConfirmationPending, "cancel deletion")
            assert {path: path.read_bytes() for path in files} == originals
            click("gallerySelectionToggle")
            authors_queries = []
            original_authors = controller.library._repository.authors
            with patch.object(controller.library._repository, "authors",
                              side_effect=lambda gen: (authors_queries.append(gen), original_authors(gen))[1]):
                click("galleryFilterReset")
                wait(lambda: not controller.library.model.busy and controller.library.model.total == 5, "reset filter")
                assert authors_queries == [], authors_queries
            assert controller.library.selectedCount == 0
            assert controller.library.filterSummary == ""
        # Search field clear button and Escape key
        search_field = find("searchBox")
        search_field.setProperty("text", "alice")
        settle()
        wait(lambda: find("searchClearButton").property("visible"), "clear button visible")
        click("searchClearButton")
        settle()
        wait(lambda: search_field.property("text") == "", "clear button empties search field")
        wait(lambda: not find("searchClearButton").property("visible"), "clear button hidden")
        search_field.setProperty("text", "bob")
        invoke(search_field, "forceActiveFocus")
        settle()
        QTest.keyClick(window, Qt.Key.Key_Escape)
        settle()
        wait(lambda: search_field.property("text") == "", "Escape empties search field")
        invoke(search_field, "forceActiveFocus")
        settle()
        assert search_field.property("activeFocus")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        settle()
        assert not search_field.property("activeFocus"), "Escape on empty search removes focus"
        assert find("galleryGrid").property("activeFocus"), "Escape on empty search returns focus to gallery" 
        # Choosing files is screen state: it stays available while a save runs, by button,
        # Ctrl+click and Space alike. Only the move to the Recycle Bin waits for the save.
        window.setWidth(1080)
        window.setHeight(760)
        controller._download._running = True
        controller._download.changed.emit()
        wait(lambda: controller.busy, "a save is running")
        assert find("gallerySelectionToggle").property("enabled")
        click("gallerySelectionToggle")
        assert controller.library.selectionMode
        click("gallerySelectLoaded")
        assert controller.library.selectedCount == 5
        assert not find("galleryRecycleSelected").property("enabled")
        assert "작업이 끝나면" in find("gallerySelectionCount").property("text")
        click("gallerySelectionClear")
        click("gallerySelectionToggle")
        assert not controller.library.selectionMode and controller.library.selectedCount == 0
        tiles = []
        stack = list(find("galleryGrid").property("contentItem").childItems())
        while stack:
            node = stack.pop()
            if node.objectName() == "galleryTile" and node.property("visible"):
                tiles.append(node)
            stack.extend(node.childItems())
        first_tile = min(tiles, key=lambda node: (node.y(), node.x()))
        point = first_tile.mapToScene(QPointF(first_tile.width() / 2, first_tile.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, point)
        settle()
        assert controller.library.selectedCount == 1, controller.library.selectedCount
        QTest.keyClick(window, Qt.Key.Key_Delete)
        settle()
        notice = find("galleryManagementMessage")
        assert notice.property("visible") and "작업이 끝난 뒤" in notice.property("text")
        assert controller.management.deleteConfirmationPending is False
        assert {path: path.read_bytes() for path in files} == originals
        controller._download._running = False
        controller._download.changed.emit()
        wait(lambda: not controller.busy, "the save ended")
        assert controller.library.selectedCount == 1, "the choice survives the end of the save"
        assert find("galleryRecycleSelected").property("enabled")
        click("gallerySelectionClear")
        click("gallerySelectionToggle")
        # The preview names every tag of the photo: the AI's label in its own colour without
        # a remove mark, a typed tag with one. The chips once showed no name at all, and the
        # controls beside them were smaller than every other button.
        with closing(HistoryStore.for_storage(paths, create_media=False)) as store:
            store.record_tweets([("100", "여행 #나들이", ["나들이"])])
            store.save_ai_tags([("flat", "100", 1, "photo", "풍경·배경")])
            store.add_tag("flat", "100", 1, "photo", "여행")
        tagged_key = next(row["key"] for row in controller.library.model._rows if "_100_" in row["key"])
        controller.library.selectItem(tagged_key)
        wait(lambda: not controller.library.selectionBusy and controller.library.selectedKey == tagged_key
             and len(controller.library.selectedTags) == 2, "select the tagged item")
        tagged_preview = find("previewDialog")
        invoke(tagged_preview, "open")
        wait(lambda: tagged_preview.property("visible"), "open the tagged preview")
        QTest.qWait(40)
        settle()
        def named_items(name):
            # What a Repeater makes is found through the visual tree: the chips sit in the same Flow as the field.
            found, pending = [], [find("inlineTagField").parentItem().parentItem()]
            while pending:
                node = pending.pop()
                if node.objectName() == name:
                    found.append(node)
                pending.extend(node.childItems())
            return found

        chips = named_items("previewTagChip")
        named = sorted((chip.property("tagName"), chip.property("isAi")) for chip in chips)
        assert named == [("여행", False), ("풍경·배경", True)], named
        shown = sorted(item.property("text") for item in named_items("previewTagName"))
        assert shown == ["#여행", "AI · #풍경·배경"], shown
        # An AI tag carries "yes" and "not this"; a typed tag only its remove mark.
        marks = {chip.property("tagName"): sorted(item.objectName() for item in chip.findChildren(QQuickItem)
                                                  if item.objectName().startswith("previewTag")
                                                  and item.objectName() != "previewTagName" and item.property("visible"))
                 for chip in chips}
        assert marks == {"여행": ["previewTagRemove"], "풍경·배경": ["previewTagConfirm", "previewTagRemove"]}, marks
        compact = find("previewAiCorrect").property("height")
        assert compact >= 28, compact
        assert find("previewAiCorrect").property("text") == "+ AI 태그"
        for name in ("inlineTagField", "inlineTagAdd"):
            assert find(name).property("height") == compact, (name, find(name).property("height"))
        assert all(chip.property("height") == compact for chip in chips), "chips are as tall as the buttons"
        assert find("inlineTagAdd").property("font").pixelSize() >= 13

        def tab_to(action):
            for _ in range(60):
                if action.property("activeFocus"):
                    return
                QTest.keyClick(window, Qt.Key.Key_Tab)
                settle()
            raise AssertionError(f"{action.objectName()} cannot be reached with Tab")

        user_chip = next(chip for chip in chips if chip.property("tagName") == "여행")
        remove = user_chip.findChild(QQuickItem, "previewTagRemove")
        tab_to(remove)
        accessible = QAccessible.queryAccessibleInterface(remove)
        assert accessible.role() == QAccessible.Role.Button
        assert "여행" in accessible.text(QAccessible.Text.Name)
        assert remove.property("visualFocus")
        QTest.keyClick(window, Qt.Key.Key_Space)
        wait(lambda: not any(row["tag"] == "여행" for row in controller.library.selectedTags),
             "Space removed the focused tag")

        window.resize(680, 480)
        for index in range(12):
            assert controller.library.addSelectedTag("추가 태그 " * 6 + str(index).zfill(2))
        meta_scroll = find("previewMetaScroll")
        flick = meta_scroll.property("contentItem")
        last_tag = "추가 태그 " * 6 + "11"
        wait(lambda: len(named_items("previewTagChip")) == 13 and flick.property("contentHeight") > flick.height(),
             "metadata needs scrolling")
        last_chip = next(chip for chip in named_items("previewTagChip") if chip.property("tagName") == last_tag)
        last_remove = last_chip.findChild(QQuickItem, "previewTagRemove")
        tab_to(find("previewAuthorButton"))
        tab_to(last_remove)

        def focus_is_visible():
            top = last_remove.mapToItem(flick, QPointF(0, 0)).y()
            return (flick.property("contentY") > 0 and top >= -1
                    and top + last_remove.height() <= flick.height() + 1)

        wait(focus_is_visible, "focused tag action scrolls into view in the smallest preview")
        hashtag = named_items("previewHashtagChip")[0]
        tab_to(hashtag)
        QTest.keyClick(window, Qt.Key.Key_Return)
        wait(lambda: not tagged_preview.property("visible") and controller.library.filterHashtag == "#나들이"
             and not controller.library.model.busy, "Return filtered by the focused hashtag")
        click("galleryFilterReset")
        wait(lambda: not controller.library.model.busy and controller.library.model.total == 5,
             "clear the hashtag filter")
        window.resize(1080, 760)
        # A missing tile must not make selecting and recycling the other
        # visible files impossible. Only the disposable fixture is removed.
        files[-1].unlink()
        controller.library.refresh()
        wait(lambda: not controller.library.model.busy and controller.library.model.total == 5, "missing gallery item")
        QTest.qWait(40)
        grid_stack = list(find("galleryGrid").property("contentItem").childItems())
        placeholders = []
        while grid_stack:
            node = grid_stack.pop()
            if node.objectName() == "galleryTileMissingPlaceholder":
                placeholders.append(node)
            grid_stack.extend(node.childItems())
        assert any(item.property("visible") for item in placeholders), "missing tile placeholder should be visible"
        missing_key = next(row["key"] for row in controller.library.model._rows if row.get("missing"))
        controller.library.selectItem(missing_key)
        wait(lambda: not controller.library.busy and controller.library.selectedKey == missing_key, "select missing item")
        preview_dialog = find("previewDialog")
        invoke(preview_dialog, "open")
        wait(lambda: preview_dialog.property("visible"), "open missing preview dialog")
        assert find("previewMissingBox").property("visible"), "preview missing placeholder should be visible"
        inline_tag = find("inlineTagField")
        inline_tag.setProperty("text", "###")
        assert inline_tag.property("cleanTag") == "", "hashes-only tag must normalize to empty"
        inline_tag.setProperty("text", "#풍경")
        assert inline_tag.property("cleanTag") == "풍경", "tag prefix stripped cleanly"
        invoke(inline_tag, "forceActiveFocus")
        settle()
        assert preview_dialog.property("textInputFocused") is True, "inlineTagField focus blocks preview shortcuts"
        invoke(preview_dialog, "close")
        wait(lambda: not preview_dialog.property("visible"), "close missing preview dialog")
        assert inline_tag.property("text") == "", "closing preview clears inlineTagField"
        click("gallerySelectionToggle")
        click("gallerySelectLoaded")
        assert controller.library.selectedCount == 4
        assert "제외" in controller.library.status
        click("galleryRecycleSelected")
        confirmation = find("deleteConfirmation")
        wait(lambda: confirmation.property("visible"), "available files confirmation")
        assert controller.management.deleteCount == 4
        invoke(confirmation, "reject")
        wait(lambda: not controller.management.deleteConfirmationPending, "cancel available files")
        assert window.findChild(QObject, "managementNavigation") is None
        controller.requestClose()
        wait(lambda: controller.shutdownReady, "shutdown")
        window.close()
        wheel.close()
        delete(engine)
        engine = None
        delete(controller)
        controller = None
        errors = [m for m in messages if any(term in m for term in (
            "ReferenceError", "TypeError", "Binding loop", "Cannot assign", "Cannot read", "is not a type"))]
        assert not errors, errors
        print(json.dumps({"ok": True, "sizes": ["680x480", "1080x760"],
                          "filters": True, "selection": True, "cancel_preserves_files": True,
                          "qml_errors": errors}))
    finally:
        if controller is not None:
            controller.requestClose()
            wait(lambda: controller.shutdownReady, "cleanup")
        if engine is not None:
            delete(engine)
        qInstallMessageHandler(previous)
        resources.close()


@unittest.skipUnless(find_spec("PySide6") is not None, "Qt dependencies are not installed")
class GalleryControlsSceneTests(unittest.TestCase):
    def test_real_product_filters_selection_and_recycle_cancel(self):
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scene"],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=55,
                                env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout.splitlines()[-1])["ok"])


if __name__ == "__main__":
    if "--scene" in sys.argv:
        scene()
    else:
        unittest.main()
