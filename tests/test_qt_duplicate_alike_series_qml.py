"""Several '비슷함' photos are compared one after another, in one window.

'비슷함 차례로 비교' in the duplicate view, or several '비슷함' photos picked and
sent with '휴지통으로', opens the comparison for the first: the photo its group
keeps on the left, this photo on the right, and where in the round it is
("1/4"). '이 사진 휴지통으로' sends this one photo, '남기고 다음' leaves it; either
way the window stays and shows the next pair. '그만하기' or Escape ends the
round and leaves the rest. A photo that cannot be compared is passed over and
the reason is told with the result.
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


def scene(shots=None):
    """``shots`` is a folder for window captures at each step, for a look at the result."""
    import faulthandler

    faulthandler.dump_traceback_later(50, exit=True)
    from contextlib import ExitStack, closing
    from datetime import datetime, timezone, timedelta
    import random
    from unittest.mock import patch

    from PIL import Image, ImageDraw, ImageFilter
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt, qInstallMessageHandler
    from PySide6.QtGui import QFont, QFontDatabase, QMouseEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression, qmlContext
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QSignalSpy, QTest
    from shiboken6 import delete

    sys.path.insert(0, str(ROOT))
    from luvbox.history import HistoryStore
    from luvbox.storage import resolve_storage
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
    controller = engine = window = folder = None
    resources = ExitStack()

    def settle(milliseconds=0):
        until = time.monotonic() + milliseconds / 1000
        while True:
            application.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if time.monotonic() >= until:
                return
            time.sleep(.003)

    def wait(predicate, label):
        until = time.monotonic() + 10
        while time.monotonic() < until:
            settle()
            if predicate():
                return
            time.sleep(.003)
        raise AssertionError(label + ": timeout")

    def find(name):
        result = window.findChild(QObject, name)
        if result is None:
            raise AssertionError("Missing product control: " + name)
        return result

    def every(name, top=None):
        found = []
        stack = [top or window.contentItem()]
        while stack:
            item = stack.pop()
            if item.objectName() == name and item.isVisible():
                found.append(item)
            stack.extend(item.childItems())
        return sorted(found, key=lambda item: (item.mapToScene(QPointF(0, 0)).y(), item.mapToScene(QPointF(0, 0)).x()))

    def overlay(name):
        """A control inside a popup: popups live on the window's overlay, not under the content item."""
        return every(name, attached(window.contentItem(), "Overlay.overlay"))

    def shot(name):
        if shots is not None:
            settle(200)
            window.grabWindow().save(str(Path(shots) / (name + ".png")))

    def post(kind, item, button, held):
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        position = QPointF(window.mapToGlobal(point.toPoint()))
        QCoreApplication.postEvent(window, QMouseEvent(kind, point, position, button, held,
                                                       Qt.KeyboardModifier.NoModifier))

    def press(item):
        # Posted events, as in the other duplicate scenes: QTest.mouseClick keeps Python's lock while
        # Qt's image thread may call the thumbnail provider. A control that just appeared is placed
        # by its layout a moment later, so wait before reading its position.
        settle(60)
        post(QEvent.Type.MouseButtonPress, item, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        post(QEvent.Type.MouseButtonRelease, item, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        settle(30)

    def double_press(item):
        # What the system sends for a double click, with times, as the gallery reload scene does.
        settle(450)
        point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        position = QPointF(window.mapToGlobal(point.toPoint()))
        start = int(time.monotonic() * 1000)
        for kind, after in ((QEvent.Type.MouseButtonPress, 0), (QEvent.Type.MouseButtonRelease, 5),
                            (QEvent.Type.MouseButtonPress, 80), (QEvent.Type.MouseButtonDblClick, 80),
                            (QEvent.Type.MouseButtonRelease, 85)):
            held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
            event = QMouseEvent(kind, point, position, Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier)
            event.setTimestamp(start + after)
            QCoreApplication.postEvent(window, event)
        settle(30)

    def key(code):
        # Posted keys pass the window's shortcuts by (Delete in the preview is one), so this one is typed.
        settle(60)
        QTest.keyClick(window, code)
        settle(30)

    def click(name):
        settle(30)
        item = find(name)
        assert item.property("visible") and item.property("enabled"), name
        press(item)

    def tweet(key):
        return key.split("_")[2]

    def attached(item, expression):
        return QQmlExpression(qmlContext(item), item, expression).evaluate()[0]

    try:
        folder = resources.enter_context(tempfile.TemporaryDirectory(prefix="luvbox-duplicate-series-"))
        resources.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": folder}))
        resources.enter_context(patch("luvbox.qt_schedule.task_status", return_value={"registered": False}))
        base = Path(folder)
        kept = base / "simulated-recycle"
        kept.mkdir()
        elsewhere = base / "moved-away"
        elsewhere.mkdir()
        paths = resolve_storage(base / "사진 폴더", "offline")

        def photo(seed, size=(1200, 900)):
            """A busy picture without text, as the near rule's own tests use."""
            randomizer = random.Random(seed)
            image = Image.new("RGB", (9, 7))
            image.putdata([tuple(randomizer.randrange(256) for _ in range(3)) for _ in range(63)])
            image = image.resize(size, Image.Resampling.BICUBIC)
            draw = ImageDraw.Draw(image)
            for _ in range(25):
                x, y, radius = randomizer.randrange(size[0]), randomizer.randrange(size[1]), randomizer.randrange(20, 120)
                draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                             fill=tuple(randomizer.randrange(256) for _ in range(3)))
            return image.filter(ImageFilter.GaussianBlur(2))

        files = {}
        with closing(HistoryStore.for_storage(paths)) as store:
            def add(number, source=None, image=None, **options):
                path = paths.media_dir / f"user_{number}_1.jpg"
                if source is not None:
                    path.write_bytes(files[source].read_bytes())
                else:
                    image.save(path, "JPEG", **options)
                files[number] = path
                store.record_media("flat", {"tweet_id": str(number), "num": 1, "type": "photo",
                                            "author": {"name": "user"},
                                            "date": datetime(2026, 10, 1, 12, tzinfo=timezone(timedelta(hours=9)))}, path)

            # Four near pairs (a photo, and the same photo saved smaller under the number two higher),
            # a group of two identical files, a photo alone.
            for number, seed in ((501, 7), (801, 29), (901, 43), (1001, 61)):
                add(number, image=photo(seed), quality=95)
                add(number + 2, image=photo(seed).resize((900, 675), Image.Resampling.LANCZOS), quality=85)
            add(601, image=photo(11, (800, 600)), quality=92)
            add(602, source=601)
            add(701, image=photo(23, (800, 600)), quality=92)
        (base / "LuvBox").mkdir(exist_ok=True)
        (base / "LuvBox/settings.json").write_text(
            json.dumps({"account": "offline", "output_dir": str(paths.output_dir), "gallery_density": 0}),
            encoding="utf-8")

        def move(path, expected):
            path = Path(path)
            target = kept / path.name
            until = time.monotonic() + 3
            while True:
                try:
                    path.rename(target)
                    return str(target)
                except PermissionError:
                    if time.monotonic() >= until:
                        raise
                    time.sleep(.02)

        resources.enter_context(patch("luvbox.deletion.recycle_file", side_effect=move))
        controller = ApplicationController()
        wheel_filter = WheelInputFilter()
        engine = QQmlApplicationEngine()
        engine.addImageProvider("thumbs", controller.library.provider)
        engine.setInitialProperties({"appController": controller, "galleryModel": controller.library.model,
                                     "wheelInputFilter": wheel_filter})
        engine.load(ROOT / "assets/qt/MainWindow.qml")
        assert engine.rootObjects(), messages
        window = engine.rootObjects()[0]
        # Tall enough for the three cards that are left when the photos are picked by hand.
        window.setWidth(1100)
        window.setHeight(1100)
        window.setProperty("currentScreen", 1)
        library, model, management = controller.library, controller.library.model, controller.management
        wait(lambda: not controller.busy and not model.busy and model.count == 11, "gallery loaded")

        click("galleryDuplicateFilter")
        wait(lambda: library.filterDuplicateOnly and not model.busy, "duplicate view")
        compare_all = find("galleryCompareAlike")
        # Nothing found yet: no similar photo, no button.
        assert library.alikeCount == 0 and not compare_all.property("visible")
        click("galleryDuplicateNear")
        click("galleryScanDuplicates")
        wait(lambda: not library.busy and library.duplicateCount == 10 and not model.busy and model.count == 10,
             "near scan finished")
        # Five cards; the window shows the first of them.
        wait(lambda: len(library.duplicateGroups) == 5 and len(every("duplicateGroup")) >= 2, "group cards shown")
        # The similar photos in the order shown; each is the smaller save of the photo two numbers lower.
        order = [tweet(key) for key in library.loadedAlikeKeys()]
        assert sorted(order) == ["1003", "503", "803", "903"], order
        assert library.alikeCount == 4
        wait(lambda: compare_all.property("visible") and compare_all.property("enabled"), "the button offered")
        assert compare_all.property("text") == "비슷함 차례로 비교"
        small = [files[int(number)] for number in order]
        big = [files[int(number) - 2] for number in order]
        shot("1-cards")

        dialog = find("alikeConfirmation")
        closings = QSignalSpy(dialog, dialog.metaObject().method(dialog.metaObject().indexOfSignal("closed()")))
        assert closings.isValid()
        send_button, keep_button, stop_button = (find("confirmAlikeRecycle"), find("keepAlikePhoto"),
                                                 find("cancelAlikeRecycle"))
        switch = find("alikeKeepSwitch")
        message = find("galleryManagementMessage")

        def title():
            return dialog.property("title")

        def shown_pair(index, label):
            """The window shows this similar photo beside the photo its group keeps, both drawn."""
            def there():
                keeper, target = overlay("alikeKeeperPicture"), overlay("alikeTargetPicture")
                return bool(dialog.property("visible") and dialog.property("opened") and keeper and target
                            and attached(keeper[0], "status === Image.Ready")
                            and attached(target[0], "status === Image.Ready")
                            and keeper[0].property("source").toString().endswith(big[index].name)
                            and target[0].property("source").toString().endswith(small[index].name)
                            and send_button.property("enabled"))
            wait(there, label)

        def held(action):
            """Run ``action`` on a file whose thumbnail may be being read."""
            until = time.monotonic() + 5
            while True:
                try:
                    return action()
                except PermissionError:
                    if time.monotonic() >= until:
                        raise
                    settle(20)

        # The button: the first similar photo beside the photo kept, and where in the round this is.
        press(compare_all)
        shown_pair(0, "the first pair")
        assert title() == "이 사진을 휴지통으로 보낼까요? (1/4)", title()
        assert (management.comparePosition, management.compareTotal) == (1, 4)
        assert library.selectedCount == 0 and not find("deleteConfirmation").property("visible")
        assert keep_button.property("visible") and keep_button.property("text") == "남기고 다음"
        assert stop_button.property("text") == "그만하기"
        # Send, keep, stop from left to right; the keys start on the one that sends nothing.
        places = [button.mapToScene(QPointF(0, 0)).x() for button in (send_button, keep_button, stop_button)]
        assert places == sorted(places) and len(set(places)) == 3, places
        assert keep_button.property("activeFocus")
        assert "‘비슷함’ 사진 한 장만" in overlay("alikeSummaryText")[0].property("text")
        assert all(path.exists() for path in files.values())
        shot("2-first-of-four")

        # '이 사진 휴지통으로': this one photo goes. The window stays and shows the next pair.
        press(send_button)
        wait(lambda: not small[0].exists(), "the first similar photo recycled")
        shown_pair(1, "the second pair")
        assert closings.count() == 0, closings.count()
        assert title().endswith("(2/4)"), title()
        assert (kept / small[0].name).exists()
        assert all(path.exists() for path in files.values() if path != small[0])
        shot("3-second-of-four")

        # Space on '남기고 다음': this photo stays and the next pair is shown.
        wait(lambda: keep_button.property("activeFocus"), "the keys on the keep button")
        key(Qt.Key.Key_Space)
        shown_pair(2, "the third pair")
        assert closings.count() == 0 and title().endswith("(3/4)"), title()
        assert small[1].exists() and not management.status.startswith("휴지통")

        # The switch stays as the person left it for the rest of the round.
        assert switch.property("checked")
        press(switch)
        wait(lambda: not switch.property("checked"), "the switch off")
        press(send_button)
        wait(lambda: not small[2].exists(), "the third similar photo recycled")
        shown_pair(3, "the last pair")
        assert not switch.property("checked")
        assert title().endswith("(4/4)") and keep_button.property("text") == "남기기", title()
        assert closings.count() == 0
        shot("4-last-of-four")

        # '그만하기': the photo on screen stays, and the status line says what became of the four.
        press(stop_button)
        wait(lambda: not dialog.property("visible") and not management.mutating
             and not management.deleteConfirmationPending, "the round stopped")
        assert closings.count() == 1
        assert small[3].exists() and small[1].exists() and all(path.exists() for path in big)
        assert management.status == "‘비슷함’ 4장 중 휴지통 이동 2장 · 그대로 둔 사진 1장 · 비교하지 않은 사진 1장", \
            management.status
        assert management.compareTotal == 0
        wait(lambda: not window.property("transientNotice"), "earlier notices gone")
        wait(lambda: message.property("visible") and "휴지통 이동 2장" in message.property("text"),
             "the result in the status line")
        wait(lambda: not model.busy and not library.duplicatesSettling and library.duplicateCount == 6
             and model.count == 6, "the two pairs left with the copies")
        wait(lambda: len(every("duplicateCompare")) == 2 and library.alikeCount == 2, "two similar photos left")
        shot("5-stopped")

        # Both picked and sent with '휴지통으로': the same round, over the photos picked. Escape stops it.
        picked = [tile for tile in every("duplicateTile")
                  if tweet(attached(tile, "tile.modelData.key")) in (order[1], order[3])]
        assert len(picked) == 2, len(picked)
        for tile in picked:
            press(tile)
        wait(lambda: library.selectedCount == 2, "both similar photos picked")
        click("galleryRecycleSelected")
        shown_pair(1, "the photo kept before, again")
        assert title().endswith("(1/2)"), title()
        key(Qt.Key.Key_Escape)
        wait(lambda: not dialog.property("visible") and not management.mutating
             and not management.deleteConfirmationPending, "taken back")
        # Nothing was sent or kept: the same word as for one comparison cancelled.
        assert management.status == "파일을 유지했습니다" and not management.error, management.status
        assert small[1].exists() and small[3].exists() and library.selectedCount == 2
        assert closings.count() == 2

        # The photo kept of the first is gone (moved outside LuvBox): it cannot be compared, the round
        # goes on with the other, and the reason is told when the round ends.
        held(lambda: os.replace(big[1], elsewhere / big[1].name))
        click("galleryRecycleSelected")
        shown_pair(3, "the round goes on with the other photo")
        assert title().endswith("(2/2)") and keep_button.property("text") == "남기기", title()
        press(send_button)
        wait(lambda: not dialog.property("visible") and not management.mutating and not model.busy
             and not library.duplicatesSettling, "the round over")
        assert not small[3].exists() and (kept / small[3].name).exists()
        assert small[1].exists() and big[3].exists()
        assert management.error == ("‘비슷함’ 2장 중 휴지통 이동 1장 · 보내지 못한 사진 1장\n"
                                    "남길 사진 파일이 없어 이 사진을 보낼 수 없습니다."), management.error
        assert not management.status
        wait(lambda: message.property("visible") and "보내지 못한 사진 1장" in message.property("text"),
             "the reason in the status line")
        assert closings.count() == 3
        assert sorted(path.name for path in kept.iterdir()) == sorted(small[index].name for index in (0, 2, 3))
        shot("6-one-could-not-go")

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
            "Unable to assign", "Parameter", "injection"))]
        assert not errors, errors
        print(json.dumps({"ok": True, "qml_errors": errors}))
    except BaseException:
        import shutil
        import traceback
        traceback.print_exc()
        print("qt messages:", messages[-10:], file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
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
class DuplicateAlikeSeriesSceneTests(unittest.TestCase):
    def test_similar_photos_are_compared_one_after_another_in_one_window(self):
        try:
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--scene"],
                                    cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
                                    env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"})
        except subprocess.TimeoutExpired as error:
            self.fail("scene timed out: " + str(error.stdout or "") + str(error.stderr or ""))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout.splitlines()[-1])["ok"])


if __name__ == "__main__":
    if "--scene" in sys.argv:
        folder = sys.argv[sys.argv.index("--screenshots") + 1] if "--screenshots" in sys.argv else None
        if folder is not None:
            Path(folder).mkdir(parents=True, exist_ok=True)
        scene(folder)
    else:
        unittest.main()
