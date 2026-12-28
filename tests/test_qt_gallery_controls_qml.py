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
    from PySide6.QtGui import QAccessible, QAccessibleActionInterface, QFont, QFontDatabase
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from shiboken6 import delete

    sys.path.insert(0, str(ROOT))
    from luvbox.history import HistoryStore
    from luvbox.storage import resolve_storage
    from luvbox.qt_app import ApplicationController
    from luvbox.qt_wheel import WheelInputFilter

    QQuickStyle.setStyle("Basic")
    application = QApplication([])
    for face in ("Regular", "Bold"):
        QFontDatabase.addApplicationFont(str(ROOT / "assets/fonts/Pretendard" / f"Pretendard-{face}.ttf"))
    font = QFont("Pretendard")
    font.setPixelSize(14)
    application.setFont(font)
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
            for bar_name, minimum in (("gallerySearchRow", 6), ("galleryFilterBar", 4),
                                      ("galleryStatusLine", 0)):
                bar = find(bar_name)
                kids = [child for child in bar.childItems()
                        if child.property("visible") and child.property("width") >= 1 and child.property("height") >= 1]
                if bar_name == "galleryFilterBar" and find("galleryOpenPreview").isVisible():
                    kids.append(find("galleryOpenPreview"))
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
            ordered = ["searchBox", "gallerySearchRow", "galleryFilterRow", "galleryStatusLine", "galleryGrid"]
            tops = [find(name).mapToScene(QPointF(0, 0)).y() for name in ordered if find(name).isVisible()]
            assert tops == sorted(set(tops)) and len(tops) >= 4, (label, tops)

        def date_row(label):
            # A range can move below the other filters. Its fields must never
            # form separate lines, even when first opened in a narrow window.
            bar = find("galleryFilterBar")
            fields = [find(name) for name in ("galleryDateField", "galleryDateFrom",
                                              "galleryDateSeparator", "galleryDateTo")]
            for endpoint in (fields[1], fields[3]):
                value = endpoint.findChild(QObject, "dateValue")
                assert value.isVisible() and not value.property("truncated"), (label, value.property("text"))
            reset = find("galleryFilterReset")
            if reset.isVisible():
                fields.append(reset)
            positions = [item.mapToItem(bar, QPointF(0, item.height() / 2)) for item in fields]
            assert max(p.y() for p in positions) - min(p.y() for p in positions) <= 1, (label, positions)
            assert all(positions[i].x() + fields[i].width() < positions[i + 1].x()
                       for i in range(len(fields) - 1)), (label, positions)
            assert positions[-1].x() + fields[-1].width() <= bar.width() + 0.5, (label, positions, bar.width())
            assert bar.height() <= fields[0].height() * 2 + bar.property("spacing") + 1, (label, bar.height())

        for width, height in ((464, 480), (680, 480), (1080, 760)):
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
            for name in ("galleryDuplicateFilter", "gallerySavedSearches",
                         "galleryAuthorFilter", "galleryFilterToggle", "themeToggle"):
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

            assert window.findChild(QObject, "galleryFavoriteFilter") is None
            assert inside("galleryAuthorFilter", "galleryFilterBar")
            assert inside("galleryFilterToggle", "galleryFilterBar")
            assert inside("galleryFilterReset", "galleryFilterBar")
            names = ("galleryDuplicateFilter", "gallerySavedSearches",
                     "galleryAuthorFilter", "themeToggle", "searchBox",
                     "galleryDateField", "galleryDateFrom",
                     "galleryDateTo", "galleryFilterToggle", "galleryRefresh", "gallerySelectionToggle")
            placed = []
            for name in names:
                item = find(name)
                origin = item.mapToScene(QPointF(0, 0))
                rect = (origin.x(), origin.y(), item.property("width"), item.property("height"))
                assert item.property("visible") and rect[2] >= 36 and rect[3] >= 36, (name, rect)
                margin = 4 if name in ("galleryDuplicateFilter", "gallerySavedSearches") and width < 512 else 8
                assert rect[0] >= margin and rect[0] + rect[2] <= width - 8, (name, rect, width)
                placed.append(rect)
            for index, left in enumerate(placed):
                for right in placed[index + 1:]:
                    apart = (left[0] + left[2] <= right[0] + 0.5 or right[0] + right[2] <= left[0] + 0.5
                             or left[1] + left[3] <= right[1] + 0.5 or right[1] + right[3] <= left[1] + 0.5)
                    assert apart, (left, right)
            bar = find("galleryFilterBar")
            kids = [child for child in bar.childItems() if child.property("visible")]
            total = sum(child.width() for child in kids) + 8 * max(0, len(kids) - 1)
            bands = [child.mapToScene(QPointF(0, child.height() / 2)).y() for child in kids]
            if total <= bar.property("width") + 1:
                assert max(bands) - min(bands) <= 2, (width, total, bar.property("width"), bands)
            else:
                assert max(bands) - min(bands) >= 30, (width, total, bar.property("width"), bands)
            assert author_combo.property("width") <= 280
            assert find("galleryDateFrom").property("width") >= (118 if width < 600 else 136)
            date_row(f"first open at {width}")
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
            stats = find("statisticsDialog")
            invoke(stats, "open")
            wait(lambda: stats.property("visible"), "statistics dialog")
            assert 0 <= stats.property("x") and stats.property("width") <= width - 16, (width, stats.property("width"))
            assert 0 <= stats.property("y") and stats.property("height") <= height - 16, (height, stats.property("height"))
            invoke(stats, "close")
            wait(lambda: not stats.property("visible"), "statistics closed")
            date_from, date_to = find("galleryDateFrom"), find("galleryDateTo")
            picker = find("galleryDatePickerPopup")
            if width in (464, 680):
                icon = date_from.findChild(QObject, "dateCalendarIcon")
                painted = []
                icon.painted.connect(lambda: painted.append(icon.property("darkTheme")))
                for dark in (True, False):
                    click("themeToggle")
                    wait(lambda: painted and painted[-1] == dark, "calendar redrawn with the new palette")
                # Wide digits, both clear buttons and a preview action used to
                # leave too little room for the day at the end of each date.
                assert controller.library.setAdvancedFilters("", "posted", "2000-08-08", "2028-02-29")
                wait(lambda: not model.busy and model.total == 5, "wide date range applied")
                find("galleryGrid").setProperty("currentIndex", 0)
                wait(lambda: find("galleryOpenPreview").isVisible(), "preview action")
                QTest.qWait(60)
                date_row("wide dates with preview")
                toolbar_separated(f"preview with dates {width}")
                assert not count.property("truncated")
                find("galleryGrid").setProperty("currentIndex", -1)
            from datetime import date, timedelta
            for button, days in (("galleryRecentWeek", 7), ("galleryRecentMonth", 30)):
                click("galleryDateFrom")
                wait(lambda: picker.property("visible"), "quick range calendar")
                today_date = date.fromisoformat(picker.property("todayIso"))
                click(button)
                wait(lambda: not picker.property("visible") and not controller.library.model.busy, "range applied")
                assert controller.library.dateFrom == (today_date - timedelta(days=days - 1)).isoformat()
                assert controller.library.dateTo == today_date.isoformat()
                QTest.qWait(45)
                date_row(f"last {days} days at {width}")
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
                # Arrow navigation must leave exactly one day in the Tab sequence.
                QTest.keyClick(window, Qt.Key.Key_Tab)
                wait(lambda: find("datePickerToday").property("activeFocus"), "Tab leaves the date grid")
                QTest.keyClick(window, Qt.Key.Key_Backtab)
                wait(lambda: find("datePickerDay_1").property("activeFocus"), "Backtab restores the chosen day")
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
            margin = 8 if width < 512 else 16
            assert origin.x() >= 16 and origin.x() + reset.property("width") <= width - margin, (origin.x(), width)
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
        # A post, including its original punctuation, is readable and searchable.
        post = ("여행 일기 🏞️\n" * 45) + "İstanbul의 어느 봄날 #나들이Day\n산책"
        with closing(HistoryStore.for_storage(paths, create_media=False)) as store:
            store.record_tweets([("100", post)])
        post_key = next(row["key"] for row in controller.library.model._rows if "_100_" in row["key"])
        controller.library.selectItem(post_key)
        wait(lambda: not controller.library.selectionBusy and controller.library.selectedKey == post_key
             and controller.library.selectedBody == post, "select original post")
        post_preview = find("previewDialog")
        invoke(post_preview, "open")
        wait(lambda: post_preview.property("visible"), "open the post preview")
        QTest.qWait(40)
        settle()
        assert window.findChild(QObject, "previewTagChip") is None
        assert window.findChild(QObject, "inlineTagField") is None
        assert window.findChild(QObject, "galleryAiMenuButton") is None
        assert window.findChild(QObject, "galleryHashtagFilter") is None
        invoke(post_preview, "close")
        wait(lambda: not post_preview.property("visible"), "close preview")
        field = find("searchBox")
        field.setProperty("text", " #나들이day 산책 ")
        invoke(field, "accepted")
        wait(lambda: not controller.library.model.busy and controller.library.model.total == 1, "literal post search")
        only = controller.library.model._rows[0]["key"]
        controller.library.selectItem(only)
        invoke(post_preview, "open")
        text_area = find("previewBodyText")
        scroll = find("previewBodyScroll")
        wait(lambda: post_preview.property("detailsVisible") and text_area.property("selectedText").replace("\u2029", "\n") == "#나들이Day\n산책"
             and scroll.property("contentItem").property("contentY") > 0, "show the match in a long post")
        click("previewDetailsButton")
        wait(lambda: not post_preview.property("detailsVisible"), "allow hiding the match")
        assert window.findChild(QObject, "previewFavoriteButton") is None
        QTest.keyClick(window, Qt.Key.Key_F)
        controller.library.changed.emit()
        assert not post_preview.property("detailsVisible")
        assert controller.library.selectedKey == only
        invoke(post_preview, "close")
        wait(lambda: not post_preview.property("visible"), "close the search match")
        click("galleryFilterReset")
        wait(lambda: not controller.library.model.busy and controller.library.model.total == 5, "clear text search")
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
        invoke(preview_dialog, "close")
        wait(lambda: not preview_dialog.property("visible"), "close missing preview dialog")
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
            "ReferenceError", "TypeError", "Binding loop", "Cannot assign", "Cannot read", "is not a type",
            "Cannot set activeFocusOnTab"))]
        assert not errors, errors
        print(json.dumps({"ok": True, "sizes": ["464x480", "680x480", "1080x760"],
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
