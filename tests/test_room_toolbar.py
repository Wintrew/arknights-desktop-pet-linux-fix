"""Offscreen checks for the desktop room editing bar."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.rooms import scene, store
from deskpet.rooms.toolbar import EditBar


class EditBarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        catalog = {key: dict(name=name, width=width, depth=10) for key, name, width in (
            ("orange", "橘色简约", 34), ("white", "纯色简约", 34), ("meeting", "会客室", 46),
            ("missing", "未下载", 34))}
        self.furniture = {
            "sofa": dict(name="矮沙发", location="FLOOR", rotate=True),
            "wall": dict(name="壁钟", location="WALL", rotate=True),
            "floor": dict(name="地板", location="NONE", rotate=False),
        }
        self.layout = dict(theme="white", items=[
            dict(pack="white", id=fid, x=2, y=2, dir=0) for fid in self.furniture])
        self.enterContext(patch.object(store, "catalog", return_value=catalog))
        self.enterContext(patch.object(store, "installed", side_effect=lambda tid: tid != "missing"))
        self.enterContext(patch.object(scene, "furniture", return_value=self.furniture))
        self.parent = QWidget()
        self.parent.resize(1200, 400)
        self.addCleanup(self.parent.deleteLater)
        self.addCleanup(self.parent.close)
        self.bar = EditBar(self.parent, self.layout)
        self.parent.show()
        self.app.processEvents()

    def test_responsive_rows_keep_all_actions_visible(self):
        bar = self.bar
        controls = [bar.placed, *bar.buttons.values()]
        for width in (1920, 720, 640, 410, 360, 320, 1080):
            with self.subTest(width=width):
                height = bar.fit(width)
                self.assertEqual(height, bar.height())
                self.assertLessEqual(bar.width(), min(width, 1080))
                rows = {widget.y() for widget in controls}
                if width >= 720:
                    self.assertEqual(len(rows), 1)
                elif 360 <= width <= 410:
                    self.assertEqual(len(rows), 2)
                for i, widget in enumerate(controls):
                    self.assertTrue(widget.isVisible())
                    self.assertTrue(bar.rect().contains(widget.geometry()))
                    self.assertGreater(widget.width(), 0)
                    for other in controls[i+1:]:
                        self.assertFalse(widget.geometry().intersects(other.geometry()))

    def test_refresh_is_silent_and_dispatches_only_requested_actions(self):
        bar = self.bar
        picks, actions = [], []
        bar.picked.connect(picks.append)
        bar.action.connect(actions.append)
        self.assertEqual(bar.placed.currentIndex(), -1)
        self.assertFalse(bar.buttons["undo"].isEnabled())
        for index, rotate, remove in ((0, True, True), (1, False, True), (2, False, False), (-1, False, False)):
            bar.refresh(self.layout, index, True)
            self.assertEqual(bar.buttons["rotate"].isEnabled(), rotate)
            self.assertEqual(bar.buttons["remove"].isEnabled(), remove)
        self.assertEqual(picks, [])
        bar.placed.setCurrentIndex(0)
        self.assertEqual(picks, [0])
        bar.refresh(self.layout, 0, True)
        self.assertIn("矮沙发", bar.placed.currentText())
        for key in ("rotate", "remove", "undo", "reset", "save", "done", "cancel"):
            bar.buttons[key].click()
        self.assertEqual(actions, ["rotate", "remove", "undo", "reset", "save", "done", "cancel"])
        self.layout["items"].clear()
        bar.refresh(self.layout, 0, True)
        self.assertEqual(bar.placed.count(), 0)
        self.assertFalse(bar.buttons["remove"].isEnabled())
        self.assertEqual(picks, [0])

    def test_library_shows_compatible_installed_packs_and_sends_item_ids(self):
        bar = self.bar
        additions = []
        bar.added.connect(lambda theme, fid: additions.append((theme, fid)))
        for _ in range(2):
            bar.library.aboutToShow.emit()
        themes = bar.library.actions()
        self.assertEqual([a.text() for a in themes], ["纯色简约", "橘色简约"])
        orange = themes[1].menu()
        for _ in range(2):
            orange.aboutToShow.emit()
        items = orange.actions()
        self.assertEqual([a.text() for a in items], ["矮沙发", "壁钟", "替换 · 地板"])
        items[0].trigger()
        items[2].trigger()
        self.assertEqual(additions, [("orange", "sofa"), ("orange", "floor")])
        self.assertEqual(len(self.layout["items"]), 3)
