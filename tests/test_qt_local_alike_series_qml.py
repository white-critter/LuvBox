"""The 폴더 정리 tab compares several '비슷함' photos one after another, in its real window.

The gallery's round is in test_qt_duplicate_alike_series_qml. This tab has its
own duplicate tools, its own Recycle Bin controller and its own comparison
window (without the switch about later saves): '비슷함 차례로 비교' shows each
similar photo beside the photo its group keeps, sends or keeps it as answered,
and stays open until the last one.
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


def scene(shots=None):
    """``shots`` is a folder for window captures at each step, for a look at the result."""
    import faulthandler

    faulthandler.dump_traceback_later(80, exit=True)
    from contextlib import ExitStack
    import random
    from unittest.mock import patch

    from PIL import Image, ImageDraw, ImageFilter
    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPoint, QPointF, Qt, qInstallMessageHandler
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtQuick import QQuickItem
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression, qmlContext
    from PySide6.QtQuickControls2 import QQuickStyle
    from shiboken6 import delete

    sys.path.insert(0, str(ROOT))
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
        base = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix="luvbox-folder-series-qml-")))
        resources.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": str(base)}))
        resources.enter_context(patch("luvbox.qt_schedule.task_status", return_value={"registered": False}))
        photos = base / "정리할 사진"
        photos.mkdir()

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

        # Three photos, each with the same picture saved smaller beside it.
        for name, seed in (("가", 7), ("나", 29), ("다", 43)):
            photo(seed).save(photos / f"{name}.jpg", "JPEG", quality=95)
            photo(seed).resize((900, 675), Image.Resampling.LANCZOS).save(photos / f"{name} 작게.jpg", "JPEG", quality=85)
        bin_folder = base / "bin"
        bin_folder.mkdir()

        def recycle(path, expected=None):
            target = bin_folder / Path(path).name
            until = time.monotonic() + 3
            while True:
                try:
                    Path(path).rename(target)
                    return str(target)
                except PermissionError:
                    if time.monotonic() >= until:
                        raise
                    time.sleep(.02)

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
        local, management = controller.localFolder, controller.localManagement

        def shot(name):
            if shots is not None:
                settle(200)
                window.grabWindow().save(str(Path(shots) / (name + ".png")))

        click("navLocalFolder")
        wait(lambda: window.property("currentScreen") == 3, "folder tab shown")
        assert local.openFolder(str(photos))
        wait(lambda: local.hasFolder and not local.filesLocked and local.model.count == 6, "folder listed")

        # The duplicate view with similar photos: the button that compares them one after another.
        click("localFolderDuplicates")
        wait(lambda: shown("localFolderDuplicateTools"), "duplicate tools shown")
        compare_all = find("localFolderCompareAlike")
        assert local.alikeCount == 0 and not compare_all.property("visible")
        click("localFolderNear")
        click("localFolderScanDuplicates")
        wait(lambda: not local.filesLocked and local.duplicateCount == 6 and not local.model.busy
             and local.alikeCount == 3, "similar photos found")
        wait(lambda: compare_all.property("visible") and compare_all.property("enabled"), "the button offered")
        assert compare_all.property("text") == "비슷함 차례로 비교"
        order = [local.model._rows[local.model._positions[key]]["caption"] for key in local.loadedAlikeKeys()]
        assert sorted(order) == ["가 작게.jpg", "나 작게.jpg", "다 작게.jpg"], order
        shot("1-folder-cards")

        dialog = find("localAlikeConfirmation")
        closings = []
        dialog.closed.connect(lambda: closings.append(True))

        def visible(name):
            found = shown(name)
            assert len(found) == 1, (name, len(found))
            return found[0]

        def shown_pair(index, label):
            """The window shows this similar photo beside the photo its group keeps, both drawn."""
            def there():
                keeper, target = shown("alikeKeeperPicture"), shown("alikeTargetPicture")
                return bool(dialog.property("visible") and dialog.property("opened") and keeper and target
                            and attached(keeper[0], "status === Image.Ready")
                            and attached(target[0], "status === Image.Ready")
                            and keeper[0].property("source").toString().endswith(order[index].replace(" 작게", ""))
                            and target[0].property("source").toString().endswith(order[index])
                            and shown("confirmAlikeRecycle")[0].property("enabled"))
            wait(there, label)

        def attached(item, expression):
            return QQmlExpression(qmlContext(item), item, expression).evaluate()[0]

        click(compare_all, "compare the similar photos")
        shown_pair(0, "the first pair")
        assert dialog.property("title") == "이 사진을 휴지통으로 보낼까요? (1/3)", dialog.property("title")
        # A folder has no saves to skip: no switch about later saves.
        assert not any(item.isVisible() for item in items("alikeKeepSwitch"))
        assert visible("keepAlikePhoto").property("text") == "남기고 다음"
        assert visible("cancelAlikeRecycle").property("text") == "그만하기"
        assert emphasised() == ["confirmAlikeRecycle"], emphasised()
        shot("2-folder-first-of-three")

        # Sent: the window stays and shows the next pair.
        click(visible("confirmAlikeRecycle"), "send the first")
        wait(lambda: [path.name for path in bin_folder.iterdir()] == [order[0]], "the first similar photo moved")
        shown_pair(1, "the second pair")
        assert not closings and dialog.property("title").endswith("(2/3)"), dialog.property("title")

        # Kept: nothing moves, the last pair is shown.
        click(visible("keepAlikePhoto"), "keep the second")
        shown_pair(2, "the last pair")
        assert not closings and dialog.property("title").endswith("(3/3)")
        assert visible("keepAlikePhoto").property("text") == "남기기"
        assert (photos / order[1]).exists()

        click(visible("confirmAlikeRecycle"), "send the last")
        wait(lambda: not dialog.property("visible") and not management.mutating and not local.model.busy
             and not local.duplicatesSettling, "the round over")
        assert len(closings) == 1
        assert sorted(path.name for path in bin_folder.iterdir()) == sorted([order[0], order[2]])
        assert sorted(path.name for path in photos.iterdir()) == sorted(["가.jpg", "나.jpg", "다.jpg", order[1]])
        assert management.status == "‘비슷함’ 3장 중 휴지통 이동 2장 · 그대로 둔 사진 1장", management.status
        assert not management.error
        wait(lambda: local.alikeCount == 1 and local.duplicateCount == 2, "one similar photo left")
        shot("3-folder-round-over")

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
class LocalAlikeSeriesSceneTests(unittest.TestCase):
    def test_the_folder_tab_compares_similar_photos_one_after_another(self):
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
        folder = sys.argv[sys.argv.index("--screenshots") + 1] if "--screenshots" in sys.argv else None
        if folder is not None:
            Path(folder).mkdir(parents=True, exist_ok=True)
        scene(folder)
    else:
        unittest.main()
