"""Exercise settings, automatic save, run history and unsaved media in the real window.

Set LUVBOX_SCENE_SHOTS to a folder to also keep a screenshot of each state.
"""

from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
try:
    from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
except ModuleNotFoundError:      # run as a script: the tests folder is the path
    import app_data_isolation  # noqa: F401


ROOT = Path(__file__).resolve().parents[1]


def scene():
    from contextlib import ExitStack, closing
    from datetime import datetime, timedelta, timezone
    import tempfile
    from threading import Event
    import time
    from unittest.mock import patch

    from PIL import Image
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt, QUrl, qInstallMessageHandler
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from shiboken6 import delete

    sys.path.insert(0, str(ROOT))
    from luvbox import save_results, thumbcache, unsaved
    from luvbox.activity import record_outcome
    from luvbox.history import HistoryStore
    from luvbox.qt_app import ApplicationController
    from luvbox.qt_wheel import WheelInputFilter
    from luvbox.storage import resolve_storage

    QQuickStyle.setStyle("Basic")
    app = QApplication([])
    # The offscreen platform has no fonts of its own; with the app's font the captures show their text.
    from PySide6.QtGui import QFont, QFontDatabase
    for filename in ("Pretendard-Regular.ttf", "Pretendard-Bold.ttf"):
        QFontDatabase.addApplicationFont(str(ROOT / "assets/fonts/Pretendard" / filename))
    icons = Path(os.environ.get("WINDIR", "")) / "Fonts" / "segmdl2.ttf"
    if icons.is_file():
        QFontDatabase.addApplicationFont(str(icons))
    font = QFont("Pretendard")
    font.setPixelSize(14)
    app.setFont(font)
    messages = []
    previous = qInstallMessageHandler(lambda _level, _context, message: messages.append(message))
    controller = engine = wheel = window = None
    resources = ExitStack()
    shots = os.environ.get("LUVBOX_SCENE_SHOTS")

    def settle():
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(.003)

    def wait(predicate, label):
        until = time.monotonic() + 12
        while time.monotonic() < until:
            settle()
            if predicate():
                return
        state = (f" [busy={controller.busy} canStart={controller.canStart} error={controller.error!r} "
                 f"status={controller.status!r}]" if controller is not None else "")
        raise AssertionError(label + ": timeout" + state)

    def find(name):
        result = window.findChild(QObject, name)
        if result is None:
            raise AssertionError("Missing product control: " + name)
        return result

    def items(parent):
        yield parent
        for child in parent.childItems():
            yield from items(child)

    def inside(popup):
        return items(popup.property("contentItem"))

    def visible_texts():
        return [str(item.property("text")) for item in items(window.contentItem())
                if item.property("visible") and isinstance(item.property("text"), str)]

    def shot(name):
        if shots:
            QTest.qWait(120)
            Path(shots).mkdir(parents=True, exist_ok=True)
            window.grabWindow().save(str(Path(shots) / f"{name}.png"))

    def click(target):
        QTest.qWait(40)  # Wait for Qt Quick layout polish before mapping coordinates.
        item = find(target) if isinstance(target, str) else target
        assert item.property("visible") and item.property("enabled"), target
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        assert 0 <= point.x() < window.width() and 0 <= point.y() < window.height(), (
            target, point.x(), point.y(), window.width(), window.height())
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        settle()

    def click_text(text):
        matching = [item for item in items(window.contentItem())
                    if item.property("text") == text and item.property("visible") and item.property("enabled")
                    and item.metaObject().indexOfSignal("clicked()") >= 0]
        assert len(matching) == 1, (text, len(matching))
        click(matching[0])

    def reveal(item):
        # Scroll the nearest scrolling ancestor until the control sits inside its viewport.
        view = item.parentItem()
        while view is not None and (view.property("contentY") is None or view.property("contentHeight") is None):
            view = view.parentItem()
        if view is None:
            return
        for _ in range(8):
            top = view.mapToScene(QPointF(0, 0)).y()
            middle = item.mapToScene(QPointF(0, item.height() / 2)).y()
            if top + 8 <= middle <= top + view.height() - 8:
                return
            limit = max(0, view.property("contentHeight") - view.height())
            target = view.property("contentY") + (middle - top) - view.height() / 2
            view.setProperty("contentY", max(0, min(limit, target)))
            QTest.qWait(80)
        raise AssertionError("could not scroll the control into view: " + str(item.objectName()))

    try:
        folder = resources.enter_context(tempfile.TemporaryDirectory(prefix="luvbox-records-qml-"))
        resources.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": folder}))
        resources.enter_context(patch("luvbox.qt_schedule.task_status", return_value={"registered": False}))
        resources.enter_context(patch("luvbox.qt_schedule.register_task", side_effect=AssertionError("real schedule mutation")))
        resources.enter_context(patch("luvbox.download_service.DownloadService.start",
                                      side_effect=AssertionError("network must remain unused")))
        base = Path(folder)
        resources.enter_context(patch.object(Path, "home", return_value=base))
        paths = resolve_storage(base / "사진 폴더", "offline")
        files = []
        with closing(HistoryStore.for_storage(paths)) as store:
            for ident, author, day in ((100, "alice", 1), (101, "alice", 2), (102, "bob", 2)):
                path = paths.media_dir / f"{author}_{ident}_1.png"
                Image.new("RGB", (48, 32), (200, 30, 50)).save(path)
                store.record_media("flat", {"tweet_id": str(ident), "num": 1, "type": "photo", "author": {"name": author},
                                            "date": datetime(2026, 10, day, 12, tzinfo=timezone(timedelta(hours=9)))}, path)
                files.append(path)
            # A saved photo whose file was removed in Explorer: a "파일 없음" tile in the gallery.
            gone = paths.media_dir / "erin_400_1.png"
            Image.new("RGB", (48, 32), (30, 200, 50)).save(gone)
            store.record_media("flat", {"tweet_id": "400", "num": 1, "type": "photo", "author": {"name": "erin"},
                                        "date": datetime(2026, 10, 3, 12, tzinfo=timezone(timedelta(hours=9)))}, gone)
            moved = paths.media_dir / "옮긴 사진" / gone.name
            moved.parent.mkdir()
            gone.rename(moved)
            run_id = store.start_run("flat", scan_mode="full")
            store.finish_run(run_id, "finished", saved=2, skipped=0, message="이전 저장 완료")
            # A run only the catalog remembers (saved before the ledger existed).
            old_run = store.start_run("flat", scan_mode="full")
            store.finish_run(old_run, "finished", saved=7, skipped=3, message="이전 버전에서 저장")
            with store._db:
                store._db.execute("UPDATE runs SET started_at='2026-10-01T09:00:00+09:00' WHERE id=?", (old_run,))
            store.record_declined("flat", {"tweet_id": "302", "num": 1, "type": "animated_gif",
                                           "author": {"name": "dave"}}, paths.media_dir / "dave_302_1.gif")
        original = {path: path.read_bytes() for path in files}
        record_outcome({"run_id": "scheduled-fixture", "status": "error", "message": "X 연결이 만료됐습니다.",
                        "saved": 0, "skipped": 4},
                       origin="scheduled", account="offline", output_dir=str(paths.output_dir),
                       started_at="2026-10-30T09:00:00+09:00")
        record_outcome({"run_id": "manual-fixture", "status": "finished", "saved": 12, "skipped": 340,
                        "size_skipped": 1, "failed_media": 1, "history_run_id": run_id,
                        "finished_at": "2026-10-31T21:08:00+09:00",
                        "message": "X가 보여 주는 좋아요 목록을 모두 확인했습니다. 삭제된 게시물은 빠질 수 있습니다."},
                       origin="manual", account="offline", output_dir=str(paths.output_dir),
                       started_at="2026-10-31T21:05:00+09:00")
        record_outcome({"run_id": "other-account", "status": "finished", "saved": 1}, origin="manual",
                       account="someone_else", output_dir=str(base / "다른 폴더"),
                       started_at="2026-10-29T08:00:00+09:00")
        later = {"posted_at": "2026-10-02T09:30:00+09:00", "author": "carol", "detail": "파일을 받지 못했습니다."}
        fixture_rows = [
            {"tweet_id": "300", "num": 1, "media_type": "photo", "reason": "failed", **later},
            {"tweet_id": "301", "num": 2, "media_type": "video", "reason": "size", "width": 1280, "height": 720,
             "duration": 133, "size_bytes": 340 * 1048576, "limit_mb": 200,
             "detail": "크기 제한(200MB)을 넘어 저장하지 않았습니다.", **{k: v for k, v in later.items() if k != "detail"}},
            {"tweet_id": "302", "num": 1, "media_type": "animated_gif", "reason": "excluded", "author": "dave",
             "detail": "저장 확인에서 ‘이 사진 다시 받지 않기’를 골랐습니다."},
        ]
        unsaved.record(fixture_rows, account="offline", output_dir=str(paths.output_dir))
        scope = save_results.scope("offline", paths.output_dir, False)
        with patch.object(save_results, "_now", return_value="2026-10-31T21:05:01+09:00"):
            receipt, _ = save_results.begin(scope, run_id, ())
        save_results.finish(scope, receipt, "stopped", 1, 0, {
            ("100", 1, "photo"): ("waiting", "", 0, 0),  # already saved
            ("300", 1, "photo"): ("failed", "carol", 0, 0),
            ("301", 2, "video"): ("size", "carol", 340 * 1048576, 200),
            ("303", 1, "photo"): ("waiting", "", 0, 0)}, set(), media={("flat", "101", 1, "photo")})
        preview_cache = thumbcache.Cache("offline")
        try:
            preview_cache.put(("302", 1, "animated_gif"), Image.new("RGB", (48, 32), (20, 80, 200)))
        finally:
            preview_cache.close()
        (base / "LuvBox/settings.json").write_text(json.dumps({"account": "offline", "output_dir": str(paths.output_dir)}),
                                                    encoding="utf-8")
        controller = ApplicationController()
        controller._accounts._connected = True
        controller._accounts._authentication_state = "saved"
        controller._accounts.changed.emit()
        wheel = WheelInputFilter()
        engine = QQmlApplicationEngine()
        engine.addImageProvider("thumbs", controller.library.provider)
        engine.addImageProvider("unsavedpreview", controller.records.preview_provider())
        engine.setInitialProperties({"appController": controller, "galleryModel": controller.library.model,
                                     "wheelInputFilter": wheel})
        engine.load(ROOT / "assets/qt/MainWindow.qml")
        assert engine.rootObjects(), messages
        window = engine.rootObjects()[0]
        wait(lambda: controller.schedule.known and not controller.schedule.busy and controller.records.unsavedCount == 2,
             "schedule lookup and unsaved count")

        started = []
        retry_patch = patch("luvbox.qt_download.DownloadController.start",
                            side_effect=lambda options: started.append(options) or True)
        resources.enter_context(retry_patch)

        sizes = [(464, 480), (512, 480), (680, 480), (1080, 760)]
        for width, height in sizes:
            tag = f"{width}x{height}"
            window.setWidth(width)
            window.setHeight(height)
            window.setProperty("currentScreen", 0)
            QTest.qWait(120)

            # There is no management screen or menu any more.
            assert window.findChild(QObject, "managementNavigation") is None
            assert not any(text in ("관리", "삭제 이력") for text in visible_texts()), visible_texts()
            # The save screen points at media that were not saved, and says what its counters count.
            summary = find("saveUnsavedSummary")
            assert summary.property("visible"), "unsaved summary"
            assert any("저장하지 못한 미디어 2개" in text for text in visible_texts())
            assert "이미 저장됨" in find("saveCounters").property("text")
            shot(f"{tag}-save")
            start = find("saveStartButton")
            assert start.mapToItem(find("saveScroll"), QPointF(0, start.height())).y() <= find("saveScroll").height()
            started.clear()
            reveal(find("saveResultsButton"))
            click("saveResultsButton")
            results = find("saveResultDialog")
            wait(lambda: results.property("visible") and not controller.records.resultBusy, "results")
            report = controller.records.saveResult
            assert report.get("totals") == [3, 1, 1, 1, 0], report
            shot(f"{tag}-results")
            assert report["mediaCount"] == 1 and report["mediaLabel"] == "사진 1개"
            assert not window.property("modalOpen")
            click("deleteSaveResult")
            wait(lambda: results.property("confirmationOpen") and window.property("modalOpen"), "delete confirmation")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not window.property("modalOpen") and results.property("visible"), "cancel only confirmation")
            assert controller.records.saveResult["id"] == report["id"]
            click("showResultMedia")
            wait(lambda: window.property("currentScreen") == 1 and not results.property("visible")
                 and controller.library.showingResult and controller.library.model.total == 1
                 and controller.library.model.rowCount() == 1, "only newly saved photos")
            assert "_101_1_photo" in controller.library.model._rows[0]["key"]
            def new_tiles():
                return [tile for tile in items(window.contentItem()) if tile.objectName() == "galleryTile"
                        and tile.property("visible") and tile.property("activeTile") and tile.property("imageReady")
                        and "_101_1_photo" in tile.property("key")]

            wait(lambda: len(new_tiles()) == 1, "new photo loaded")
            shot(f"{tag}-new-photos")
            # At the minimum window height the middle of a tall card can
            # be clipped. Double-click the visible portion of the photo.
            tile = new_tiles()[0]
            point = tile.mapToScene(QPointF(tile.width() / 2, 60)).toPoint()
            QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            QTest.qWait(80)
            QTest.mouseDClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            preview_dialog = find("previewDialog")
            wait(lambda: preview_dialog.property("visible") and "_101_1_photo" in controller.library.selectedKey
                 and not controller.library.busy and controller.library.selectedPreviewUrl, "preview new photo")
            assert not controller.library.canNext and not controller.library.canPrevious
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not preview_dialog.property("visible"), "back to the same result")
            assert controller.library.showingResult and controller.library.model.total == 1
            click("galleryEndResult")
            wait(lambda: not controller.library.showingResult and controller.library.model.total > 1, "all photos")
            window.setProperty("currentScreen", 0)
            reveal(find("saveResultsButton"))
            click("saveResultsButton")
            wait(lambda: results.property("visible") and not controller.records.resultBusy, "reopen latest")
            click_text("미시도 1")
            wait(lambda: controller.records.saveResult.get("filter") == "waiting", "remaining only")
            click(next(item for item in inside(results) if item.objectName() == "pickResultRow"))
            controller.records.changed.emit()
            assert "선택한 1개" in find("resumeSaveResult").property("text")
            click("resumeSaveResult")
            wait(lambda: started and not controller.busy and not results.property("visible"), "resume")
            assert started[0].targets == ("303_1",)
            window.setProperty("currentScreen", 1)
            wait(lambda: find("gallerySavedSearches").property("visible"), "search button")
            click("gallerySavedSearches")
            searches = find("savedSearchDialog")
            wait(lambda: searches.property("selected") and not window.property("modalOpen"), "search page")
            find("savedSearchName").setProperty("text", "내 사진 " + tag)
            click("saveCurrentSearch")
            wait(lambda: "내 사진 " + tag in controller.savedSearchNames and not controller.busy, "named search")
            shot(f"{tag}-searches")
            def manage(name):
                row = next(item for item in inside(searches) if item.objectName() == "applySavedSearch"
                           and item.property("text") == name)
                click(next(item for item in row.parentItem().childItems() if item.objectName() == "manageSavedSearch"))
                wait(lambda: searches.property("managing"), "manage search")

            manage("내 사진 " + tag)
            find("renameSearchField").setProperty("text", "다시 볼 사진 " + tag)
            click("renameSearchButton")
            wait(lambda: "다시 볼 사진 " + tag in controller.savedSearchNames and not controller.busy, "rename search")
            controller.library.search("산책")
            manage("다시 볼 사진 " + tag)
            conditions = {item.objectName(): item.property("text") for item in inside(searches)
                          if item.objectName().endswith("SearchConditions")}
            assert "산책" in conditions["currentSearchConditions"]
            assert "산책" not in conditions["savedSearchConditions"]
            click("replaceSearch")
            shot(f"{tag}-search-change")
            click("cancelSearchEdit")
            assert "산책" not in controller.searchSummary("다시 볼 사진 " + tag)
            click("replaceSearch")
            click("confirmSearchEdit")
            wait(lambda: not controller.busy and not searches.property("managing"), "replace search")
            controller.library.search("")
            click_text("다시 볼 사진 " + tag)
            wait(lambda: window.property("currentScreen") == 1 and controller.library.searchText == "산책",
                 "search opens gallery")
            controller.library.resetFilters()
            window.setProperty("currentScreen", 0)
            QTest.qWait(80)

            # Settings → advanced reaches automatic save, run history and unsaved media.
            click("settingsButton")
            preferences = find("preferencesDialog")
            wait(lambda: preferences.property("visible"), "settings open")
            save_gifs = find("saveGifsSwitch")
            reveal(save_gifs)
            save_gifs.forceActiveFocus()
            QTest.qWait(100)
            old_value = save_gifs.property("checked")
            scroll = find("preferencesScroll").property("contentItem")
            geometry = (preferences.property("height"), save_gifs.mapToScene(QPointF()), scroll.property("contentY"))
            update = controller._settings.update
            release = Event()

            def slow_update(changes):
                if not release.wait(5):
                    raise TimeoutError("settings check did not release the write")
                return update(changes)

            with (patch.object(controller._settings, "update", side_effect=slow_update),
                  patch.object(controller._accounts, "_identity", {"handle": "offline", "user_id": "100"})):
                try:
                    click(save_gifs)
                    QTest.qWait(160)
                    assert controller.busy and not controller.operationBusy
                    assert save_gifs.property("checked") != old_value and save_gifs.property("enabled")
                    assert not find("preferencesBusyNote").property("visible")
                    assert not find("saveReadinessHint").property("visible")
                    assert geometry == (preferences.property("height"), save_gifs.mapToScene(QPointF()),
                                        scroll.property("contentY"))
                finally:
                    release.set()
                wait(lambda: not controller.busy, "switch setting written")
            toggle = find("advancedSettingsToggle")
            if not toggle.property("checked"):
                reveal(toggle)
                click(toggle)
            for name in ("preferencesScheduleButton", "preferencesRunHistoryButton", "preferencesUnsavedButton"):
                reveal(find(name))
                assert find(name).property("visible"), name
            # Settings and gallery count the two failed saves and one missing file, excluding deliberate skips.
            assert find("preferencesUnsavedButton").property("text") == "저장 못 한 미디어 (3)"
            assert find("galleryUnsavedButton").property("text") == "저장 못 한 미디어"
            assert find("galleryUnsavedButton").property("badge") == "3"
            assert find("galleryUnsavedButton").property("description") == "저장 못 한 미디어 3개"
            assert "예약이 없어요" in find("preferencesScheduleSummary").property("text")
            shot(f"{tag}-settings-advanced")
            # While a save runs the records stay readable; only the changeable options are locked.
            controller._download._running = True
            controller._download.changed.emit()
            wait(lambda: controller.busy, "a save is running")
            for name in ("preferencesScheduleButton", "preferencesRunHistoryButton", "preferencesUnsavedButton"):
                assert find(name).property("enabled"), name
            assert find("videoLimitField").property("visible") and not find("videoLimitField").property("enabled")
            assert find("advancedSettingsToggle").property("enabled")
            assert find("preferencesBusyNote").property("visible")
            controller._download._running = False
            controller._download.changed.emit()
            wait(lambda: not controller.busy, "the save ended")

            # Run history: every account at once, short rows, no scope switch.
            reveal(find("preferencesRunHistoryButton"))
            click("preferencesRunHistoryButton")
            history = find("runHistoryDialog")
            wait(lambda: history.property("visible") and controller.records.runTotal == 4
                 and not controller.records.runBusy, "run history")
            rows = controller.records.runRows
            assert [row["account"] for row in rows] == ["@offline", "@offline", "@someone_else", "@offline"], rows
            assert (rows[0]["status"], rows[0]["summary"], rows[0]["message"]) == (
                "완료", "저장 12개 · 이미 저장됨 340개 · 저장 못 함 2개", ""), rows[0]
            assert rows[1]["message"] == "X 연결이 만료됐습니다."
            assert rows[3]["origin"] == "이전 기록"
            assert not any("모든 계정" in text for text in visible_texts())
            overlay = history.property("parent")
            assert history.property("x") >= -1 and history.property("y") >= -1
            assert history.property("x") + history.property("width") <= overlay.width() + 1
            assert history.property("y") + history.property("height") <= overlay.height() + 1
            assert overlay == find("workspace") and not window.property("modalOpen")
            assert find("navigation").property("visible") and not preferences.property("visible")
            assert history.property("width") == min(history.property("preferredWidth"), overlay.width())
            assert history.property("height") >= min(680, overlay.height() - 56)
            list_box = find("runHistoryList")
            content = history.property("contentItem")
            wait(lambda: find("runHistoryList").property("width") > history.property("width") * 0.7,
                 "history list filled the page")
            assert list_box.property("width") > history.property("width") * 0.7, (
                list_box.property("width"), content.property("width") if content is not None else None,
                content.property("height") if content is not None else None,
                history.property("width"), history.property("availableWidth"), width, height)
            if width >= 1080:
                # The list resizes with the app. It never floats over the sidebar.
                before_width, before_height = history.width(), history.height()
                window.resize(680, 480)
                wait(lambda: history.width() < before_width and history.height() < before_height,
                     "history page follows the window")
                QTest.qWait(60)
                assert abs(history.width() - overlay.width()) <= 1
                assert abs(history.height() - overlay.height()) <= 1
                assert history.mapToScene(QPointF()).x() >= window.property("sideWidth")
                assert list_box.width() > history.width() * 0.8
                assert list_box.mapToScene(QPointF(list_box.width(), list_box.height())).y() <= window.height()
                window.resize(width, height)
                wait(lambda: history.width() == before_width and history.height() == before_height, "page restored")
                QTest.qWait(60)
            shot(f"{tag}-run-history")
            click(next(item for item in inside(history) if item.property("text") == "저장 결과"
                       and item.property("visible") and item.metaObject().indexOfSignal("clicked()") >= 0))
            wait(lambda: results.property("visible") and controller.records.saveResult.get("id") == receipt,
                 "open the matching result from history")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not results.property("visible") and history.property("visible"), "back to history")
            assert not preferences.property("visible") and not window.property("modalOpen")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not history.property("visible"), "history closed")
            assert preferences.property("visible")

            # Unsaved media: a page of its own, shown like the gallery, reached from the settings.
            reveal(find("preferencesUnsavedButton"))
            click("preferencesUnsavedButton")
            page = find("unsavedReview")
            wait(lambda: window.property("currentScreen") == 2 and not preferences.property("visible")
                 and page.property("visible") and controller.records.unsavedView == "unsaved"
                 and controller.records.unsavedTotal == 2 and not controller.records.unsavedBusy, "unsaved page")

            def tiles():
                found = [item for item in items(page) if item.objectName() == "unsavedTile" and item.property("visible")]
                return sorted(found, key=lambda item: (item.mapToScene(QPointF(0, 0)).y(), item.mapToScene(QPointF(0, 0)).x()))

            def tile_of(tweet):
                order = [row["token"] for row in controller.records.unsavedRows]
                token = next(token for token, row in controller.records._unsaved_tokens.items() if row["tweet_id"] == tweet)
                return tiles()[order.index(token)]

            wait(lambda: len(tiles()) == 2, "two tiles")
            reasons = {row["reasonLabel"] for row in controller.records.unsavedRows}
            assert reasons == {"저장 실패", "용량 제한"}, reasons
            texts = visible_texts()
            assert any("영상 · 1280×720 · 2분 13초 · 약 340MB" in text for text in texts), texts
            assert any("설정 › 고급에서 크기 제한을 올린 뒤" in text for text in texts), texts
            assert all(not row["preview"] for row in controller.records.unsavedRows)
            # The page uses the window, not a small box in it.
            assert page.width() >= width - window.property("sideWidth") - 60 and page.height() >= height - 140, (page.width(), page.height())
            assert find("unsavedViewFailed").property("text") == "저장하지 못함 (2)"
            assert find("unsavedViewMissing").property("text") == "없어진 파일 (1)"
            assert find("unsavedViewExcluded").property("text") == "직접 제외 (1)"
            assert find("unsavedRetry").property("text") == "가능한 1개 다시 저장"
            shot(f"{tag}-unsaved")

            click("unsavedViewExcluded")
            wait(lambda: controller.records.unsavedView == "excluded" and controller.records.unsavedTotal == 1
                 and not controller.records.unsavedBusy and len(tiles()) == 1, "excluded view")
            assert controller.records.unsavedRows[0]["reasonLabel"] == "직접 제외"
            assert controller.records.unsavedRows[0]["preview"].startswith("image://unsavedpreview/")
            preview = next(item for item in items(page) if item.objectName() == "unsavedPreview")
            wait(lambda: preview.property("paintedWidth") > 0, "excluded local preview")
            shot(f"{tag}-unsaved-excluded")

            # A saved file that is gone: taken out of the gallery, and brought back from the excluded list.
            click("unsavedViewMissing")
            wait(lambda: controller.records.unsavedView == "missing" and controller.records.unsavedTotal == 1
                 and not controller.records.unsavedBusy and len(tiles()) == 1, "missing view")
            assert controller.records.unsavedRows[0]["reasonLabel"] == "파일 없음"
            assert find("unsavedSettle").property("text") == "모두 갤러리에서 빼기"
            click(tiles()[0])
            wait(lambda: controller.records.unsavedSelectedCount == 1, "missing tile picked")
            assert find("unsavedSettle").property("text") == "선택한 1개 갤러리에서 빼기"
            assert find("unsavedRetry").property("text") == "선택한 1개 다시 받기"
            assert find("unsavedOpenSource").property("visible")
            shot(f"{tag}-unsaved-missing")
            click("locatePhoto")
            relink = find("relinkDialog")
            wait(lambda: relink.property("visible"), "moved photo")
            shot(f"{tag}-relink")
            assert any("옮긴 사진" in text for text in visible_texts())
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not relink.property("visible"), "cancel relink")
            assert moved.exists() and not gone.exists()
            click("unsavedSettle")
            wait(lambda: controller.records.missingCount == 0 and controller.records.excludedCount == 2
                 and not controller.records.unsavedBusy, "missing file excluded")
            assert "1개를 갤러리에서 뺐습니다" in find("unsavedMessage").property("text")
            assert find("unsavedEmpty").property("visible")
            click("unsavedViewExcluded")
            wait(lambda: controller.records.unsavedView == "excluded" and controller.records.unsavedTotal == 2
                 and not controller.records.unsavedBusy and len(tiles()) == 2, "two excluded")
            click(tile_of("400"))
            wait(lambda: controller.records.unsavedSelectedCount == 1, "excluded tile picked")
            assert find("unsavedSettle").property("text") == "선택한 1개 제외 해제"
            click("unsavedSettle")
            wait(lambda: controller.records.missingCount == 1 and controller.records.excludedCount == 1
                 and not controller.records.unsavedBusy, "exclusion released")

            click("unsavedViewFailed")
            wait(lambda: controller.records.unsavedView == "unsaved" and controller.records.unsavedTotal == 2
                 and not controller.records.unsavedBusy and len(tiles()) == 2, "back to failed view")

            # One retry reaches the downloader as exactly that media, and the save screen takes over.
            started.clear()
            click(tile_of("300"))
            wait(lambda: controller.records.unsavedSelectedCount == 1, "failed tile picked")
            assert find("unsavedRetry").property("text") == "선택한 1개 다시 저장"
            click("unsavedRetry")
            wait(lambda: bool(started), "retry started")
            assert started[0].targets == ("300_1",), started[0].targets
            assert window.property("currentScreen") == 0
            wait(lambda: not controller.busy, "retry prepared")

            # Raising the limit makes the size-limited media retryable; "all" sends both.
            controller.setPreference("max_video_mb", 500)
            wait(lambda: not controller.busy, "limit saved")
            window.setProperty("currentScreen", 1)
            chip = find("galleryUnsavedButton")
            wait(lambda: chip.property("visible") and chip.property("badge") == "3", "gallery button")
            click(chip)
            wait(lambda: window.property("currentScreen") == 2 and controller.records.unsavedView == "unsaved"
                 and controller.records.retryableCount == 2 and not controller.records.unsavedBusy, "both retryable")
            started.clear()
            assert find("unsavedRetry").property("text") == "모두 다시 저장"
            click("unsavedRetry")
            wait(lambda: bool(started), "retry all started")
            assert set(started[0].targets) == {"300_1", "301_video_2"}, started[0].targets
            controller.setPreference("max_video_mb", 200)
            wait(lambda: not controller.busy, "settled")

            # Forgetting a row changes only the list.
            window.setProperty("currentScreen", 2)
            wait(lambda: controller.records.unsavedTotal == 2 and not controller.records.unsavedBusy
                 and len(tiles()) == 2, "list before dismiss")
            click(tile_of("300"))
            wait(lambda: controller.records.unsavedSelectedCount == 1, "tile picked for dismiss")
            assert find("unsavedSettle").property("text") == "선택한 1개 목록에서 지우기"
            click("unsavedSettle")
            wait(lambda: page.property("confirmationOpen") and window.property("modalOpen"), "dismiss confirmation")
            assert controller.records.unsavedTotal == 2
            click("confirmUnsavedChange")
            wait(lambda: controller.records.unsavedTotal == 1 and not controller.records.unsavedBusy, "row forgotten")
            assert {path: path.read_bytes() for path in files} == original
            unsaved.record(fixture_rows[:2], account="offline", output_dir=str(paths.output_dir))
            controller.records.refresh()
            wait(lambda: controller.records.unsavedTotal == 2 and not controller.records.unsavedBusy, "restored fixture")
            # Esc and the back button return to the gallery.
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: window.property("currentScreen") == 1, "back to the gallery")
            window.setProperty("currentScreen", 0)
            click("settingsButton")
            wait(lambda: preferences.property("visible"), "settings for the schedule")

            # Automatic save is a dialog of the settings now; a confirmation still guards a change.
            reveal(find("preferencesScheduleButton"))
            click("preferencesScheduleButton")
            schedule = find("scheduleDialog")
            wait(lambda: schedule.property("visible"), "schedule dialog")
            assert "예약이 없어요" in find("scheduleSummary").property("text")
            assert controller.outputFolder == str(paths.output_dir)
            assert any("저장 폴더: 내 폴더 › 사진 폴더" in text for text in visible_texts())
            assert not any(str(base) in text for text in visible_texts())
            save = find("scheduleSaveButton")
            reveal(save)
            shot(f"{tag}-schedule")
            click(save)
            confirmation = find("scheduleConfirmation")
            wait(lambda: confirmation.property("visible"), "schedule confirmation")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not confirmation.property("visible"), "cancel schedule")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not schedule.property("visible"), "schedule closed")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not preferences.property("visible"), "settings closed")

            # The save screen's own shortcut opens the same schedule dialog.
            reveal(find("saveScheduleButton"))
            click("saveScheduleButton")
            wait(lambda: schedule.property("visible"), "schedule from save screen")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            wait(lambda: not schedule.property("visible"), "schedule closed again")
            # And the unsaved summary opens that page directly, on the failures.
            reveal(find("saveUnsavedButton"))
            click("saveUnsavedButton")
            wait(lambda: window.property("currentScreen") == 2 and controller.records.unsavedView == "unsaved",
                 "unsaved from save screen")
            click("unsavedBack")
            wait(lambda: window.property("currentScreen") == 1, "back button")

        window.setProperty("currentScreen", 2)
        click("unsavedViewMissing")
        wait(lambda: not controller.records.unsavedBusy and controller.records.unsavedView == "missing"
             and len(tiles()) == 1, "reopen missing to confirm")
        click(tiles()[0])
        click("locatePhoto")
        wait(lambda: relink.property("visible"), "confirm photo")
        click("confirmRelink")
        wait(lambda: not controller.records.unsavedBusy and not controller.records.unsavedMutating
             and controller.records.missingCount == 0, "linked moved photo")
        assert moved.is_file() and not gone.exists()
        assert {path: path.read_bytes() for path in files} == original
        assert controller.records.canUndoLink
        content = moved.read_bytes()
        shot("connected")
        click("undoPhotoLink")
        wait(lambda: not controller.records.unsavedBusy and not controller.records.unsavedMutating
             and controller.records.missingCount == 1 and len(tiles()) == 1, "undo last link")
        assert moved.read_bytes() == content and not gone.exists() and not controller.records.canUndoLink
        click(tiles()[0])
        click("locatePhoto")
        wait(lambda: relink.property("visible") and find("chooseMovedPhoto").property("enabled"), "pick moved photo")
        controller.records.choosePhoto(QUrl.fromLocalFile(str(paths.media_dir.parent / "outside.png")))
        wait(lambda: not controller.records.findingPhoto and controller.records.unsavedError, "outside blocked")
        assert not find("confirmRelink").property("enabled")
        controller.records.choosePhoto(QUrl.fromLocalFile(str(moved)))
        wait(lambda: not controller.records.findingPhoto and find("confirmRelink").property("enabled"), "preview choice")
        controller.records.choosePhoto(QUrl("invalid"))
        wait(lambda: not find("confirmRelink").property("enabled"), "clear invalid selection")
        assert relink.property("visible") and find("chooseMovedPhoto").property("enabled")
        controller.records.choosePhoto(QUrl.fromLocalFile(str(moved)))
        wait(lambda: not controller.records.findingPhoto and find("confirmRelink").property("enabled"), "pick again")
        shot("manual-photo")
        click("confirmRelink")
        wait(lambda: not controller.records.unsavedBusy and not controller.records.unsavedMutating
             and controller.records.missingCount == 0, "manually linked moved photo")
        assert moved.read_bytes() == content and not gone.exists()

        # Paging must not turn a one-photo retry into a request for everything.
        window.setProperty("currentScreen", 0)
        large, _ = save_results.begin(scope, old_run, ())
        save_results.finish(scope, large, "stopped", 0, 0,
                            {(str(n), 1, "photo"): ("failed", "", 0, 0) for n in range(600, 701)}, set())
        reveal(find("saveResultsButton"))
        click("saveResultsButton")
        wait(lambda: controller.records.saveResult.get("id") == large, "large result")
        click(next(item for item in inside(results) if item.objectName() == "pickResultRow"))
        click("resultNextPage")
        wait(lambda: controller.records.saveResult.get("page") == 1, "result page two")
        assert "선택한 1개" in find("resumeSaveResult").property("text")
        started.clear()
        click("resumeSaveResult")
        wait(lambda: started and not controller.busy, "one selected across pages")
        assert started[0].targets == ("600_1",), started[0].targets
        assert started[0].retry_view == "result" and started[0].retry_marks == (str(large),)
        started.clear()
        click("saveResultsButton")
        wait(lambda: controller.records.saveResult.get("id") == large, "reopen result")
        click(next(item for item in inside(results) if item.objectName() == "pickResultRow"))
        other, _ = save_results.begin(scope, old_run + 100, ())
        save_results.finish(scope, other, "finished", 1, 0, {}, {("600", 1, "photo")})
        click("resultNextPage")
        wait(lambda: controller.records.saveResult.get("page") == 1, "selection resolved")
        assert not find("resumeSaveResult").property("enabled")
        assert find("clearResultPicks").property("text") == "전체로 전환" and not started
        shot("resolved-pick")
        click("clearResultPicks")
        wait(lambda: "100개" in find("resumeSaveResult").property("text"), "explicit return to all")
        click("showRemaining")
        wait(lambda: controller.records.saveResult.get("id") == -1, "all pending")
        before = len(save_results.remaining(scope))
        click(next(item for item in inside(results) if item.objectName() == "pickResultRow"))
        click("removePending")
        shot("queue-remove")
        assert results.property("confirmationOpen") and window.property("modalOpen")
        click("confirmResultChange")
        wait(lambda: not controller.records.resultBusy and len(save_results.remaining(scope)) == before - 1,
             "dismiss only the selected pending item")
        assert not find("resumeSaveResult").property("enabled")
        assert "1개를 대기 목록" in controller.records.saveResult["note"]
        click("refreshSaveResult")
        wait(lambda: not controller.records.resultBusy, "refresh keeps selection empty")
        assert not find("resumeSaveResult").property("enabled")
        assert not started and {path: path.read_bytes() for path in files} == original

        # A real gallery opened from one mixed-media receipt, including a GIF stored as MP4.
        from luvbox.media import ffmpeg_path
        members = set()
        with closing(HistoryStore.for_storage(paths)) as store:
            for ident, kind, suffix in (("1601", "photo", "png"), ("1602", "video", "mp4"),
                                        ("1603", "animated_gif", "gif"), ("1604", "animated_gif", "mp4")):
                path = paths.media_dir / f"summer_{ident}_1.{suffix}"
                if suffix == "mp4":
                    subprocess.run([str(ffmpeg_path()), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                                    "testsrc2=size=96x64:rate=8", "-t", "1", "-an", "-c:v", "mpeg4", str(path)],
                                   check=True, capture_output=True, timeout=30,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                else:
                    with Image.new("RGB", (100, 80), "#427699") as image:
                        if suffix == "gif":
                            with Image.new("RGB", (100, 80), "#81a299") as second:
                                image.save(path, save_all=True, append_images=[second], duration=200, loop=0)
                        else:
                            image.save(path)
                store.record_media("flat", {"tweet_id": ident, "num": 1, "type": kind,
                                            "author": {"name": "summer"}}, path)
                members.add(("flat", ident, 1, kind))
        mixed, _ = save_results.begin(scope, old_run + 105, ())
        shortcut = save_results.finish(scope, mixed, "finished", 4, 3, {}, set(), media=members)
        click("showRemaining")
        wait(lambda: not controller.records.resultBusy and controller.records.saveResult.get("id") == mixed,
             "mixed save result")
        assert find("resultMediaBreakdown").property("text") == "사진 1개 · 영상 1개 · GIF 2개"
        assert not find("resumeSaveResult").property("visible")
        shot("mixed-result")
        click("showResultMedia")
        library = controller.library
        wait(lambda: window.property("currentScreen") == 1 and library.showingResult
             and not library.model.busy and library.model.count == 4, "just the four new items")
        ordered = list(library.model._rows)
        assert {row["media_type"] for row in ordered} == {"photo", "video", "animated_gif"}
        assert {row["key"].split("_")[2] for row in ordered} == {item[1] for item in members}
        wait(lambda: len({item.property("key") for item in items(window.contentItem())
                           if item.objectName() == "galleryTile" and item.property("activeTile")
                           and item.property("imageReady")}) == len(members), "mixed thumbnails")
        shot("mixed-gallery")
        library.selectItem(ordered[0]["key"])
        preview_dialog.open()
        for index, row in enumerate(ordered):
            if index:
                click("previewNextButton")
            wait(lambda: library.selectedKey == row["key"] and not library.selectionBusy
                 and find("selectedMedia").property("ready"), "decode " + row["key"])
            assert library.selectedMediaType == row["media_type"]
        assert not library.canNext and library.canPrevious
        QTest.keyClick(window, Qt.Key.Key_Escape)
        wait(lambda: not preview_dialog.property("visible"), "close final mixed preview")
        assert library.showingResult and not started
        click("galleryEndResult")
        wait(lambda: not library.showingResult and library.model.total > 4, "return to full gallery")
        # The shortcut on the save screen is tied to that run, even if another run finished later.
        window.setProperty("currentScreen", 0)
        window.resize(512, 480)
        later, _ = save_results.begin(scope, old_run + 106, ())
        save_results.finish(scope, later, "finished", 0, 4, {}, set())
        download = controller.download
        assert not find("viewNewMediaButton").property("visible")
        for event in ({"type": "finished", "status": "finished", "saved": 4, "skipped": 3, "media_result": shortcut},
                      {"type": "process_exit", "code": 0}):
            download._handle(event)
            download.eventReceived.emit(event)
            download.changed.emit()
        button = find("viewNewMediaButton")
        wait(lambda: button.property("visible") and button.property("enabled"), "save screen shortcut")
        shot("short-save")
        assert not button.property("truncated") and not find("saveStartButton").property("truncated")
        click(button)
        wait(lambda: window.property("currentScreen") == 1 and library.showingResult
             and library.model.count == 4 and not library.model.busy, "shortcut opened the exact run")
        # Each gallery reload issues a new key prefix. Compare layout, post, position and type.
        assert {r["key"].split("_", 1)[1] for r in library.model._rows} == {
            r["key"].split("_", 1)[1] for r in ordered}
        controller._begin_manual_outcome()
        assert not controller.records.hasNewMedia and not controller.viewNewMedia()
        controller.requestClose()
        wait(lambda: controller.shutdownReady, "shutdown")
        window.close()
        wheel.close()
        delete(engine)
        engine = None
        delete(controller)
        controller = None
        errors = [message for message in messages if any(term in message for term in (
            "ReferenceError", "TypeError", "Binding loop", "Cannot assign", "Cannot read", "is not a type"))]
        assert not errors, errors
        print(json.dumps({"ok": True, "sizes": [f"{w}x{h}" for w, h in sizes], "qml_errors": errors}))
    finally:
        if controller is not None:
            controller.requestClose()
            wait(lambda: controller.shutdownReady, "cleanup")
        if engine is not None:
            delete(engine)
        if wheel is not None:
            wheel.close()
        qInstallMessageHandler(previous)
        resources.close()


@unittest.skipUnless(find_spec("PySide6") is not None, "Qt dependencies are not installed")
class RecordsDialogsSceneTests(unittest.TestCase):
    def test_settings_schedule_history_and_unsaved_media_in_the_real_window(self):
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scene"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=150,
                                env={**os.environ, "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM", "offscreen"),
                                     "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout.splitlines()[-1])["ok"])


if __name__ == "__main__":
    if "--scene" in sys.argv:
        scene()
    else:
        unittest.main()
