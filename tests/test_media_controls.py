"""Exercise the floating media controls on real pet windows without sending system keys."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pet import Amiya
from deskpet.animation.rig import CHEST


class MediaControlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = QSettings(str(Path(tmp.name) / "settings.ini"), QSettings.IniFormat)
        settings_patch = patch("pet.QSettings", return_value=settings)
        settings_patch.start()
        self.addCleanup(settings_patch.stop)
        cursor_patch = patch("pet.QCursor.pos")
        self.cursor = cursor_patch.start()
        self.addCleanup(cursor_patch.stop)

    def open_pet(self, **options):
        pet = Amiya(**options)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        pet.show()
        self.app.processEvents()
        return pet

    def hover_at(self, pet, point, frames=1):
        self.cursor.return_value = pet.mapToGlobal(point)
        for _ in range(frames):
            pet.last_time -= .03
            pet.tick()

    def chest(self, pet):
        return (pet.origin + pet.basis().map(pet.rig.grip_point(CHEST, 0))).toPoint()

    def test_head_height_and_visitor_name_at_display_edges(self):
        for size, edge, owner in ((60, "left", "访客"), (80, "middle", ""), (100, "right", "访客")):
            with self.subTest(size=size, edge=edge):
                pet = self.open_pet(size=size, owner=owner)
                area = pet.display.availableGeometry()
                pet.root.setX({"left": area.left()+12, "middle": area.center().x(),
                               "right": area.right()-12}[edge])
                pet.redraw()
                initial_body = pet.body_region.boundingRect()
                self.hover_at(pet, self.chest(pet), 23)
                self.assertTrue(all(b.isVisible() for b in pet.buttons))
                first = pet.buttons[0].geometry()
                # The row meets the crown, so short characters don't require a trip above their head.
                self.assertGreaterEqual(first.bottom(), initial_body.top())
                self.assertLess(first.center().y(), initial_body.center().y())
                for button in pet.buttons:
                    self.assertTrue(area.contains(button.rect().translated(button.mapToGlobal(QPoint()))))
                if owner:
                    badge = pet.name_rect
                    self.assertTrue(area.contains(badge.translated(pet.pos())))
                    self.assertTrue(all(not badge.intersects(b.geometry()) for b in pet.buttons))
                    self.hover_at(pet, first.center(), 30)
                    self.assertEqual(badge, pet.name_rect)
                pet.hide()

    def test_slow_approach_padded_clicks_and_leave(self):
        pet = self.open_pet(size=60)
        entry_body = pet.body_region
        self.hover_at(pet, self.chest(pet), 30)
        buttons = pet.buttons
        self.assertEqual([b.accessibleName() for b in buttons], ["上一首", "播放 / 暂停", "下一首"])
        row = buttons[0].geometry().united(buttons[-1].geometry())
        # Pick a transparent point en route from the outside of an ear to an end button.
        # Lingering here tests a real gap, even when the arms change pose underneath.
        gap = next((QPoint(x, y) for y in range(row.bottom()+1, entry_body.boundingRect().center().y())
                    for x in (row.left()+1, row.right()-1)
                    if not entry_body.contains(QPoint(x, y)) and not pet.input_region.contains(QPoint(x, y))), None)
        self.assertIsNotNone(gap, "Expected a gap between a side control and the small pet")
        start = self.chest(pet)
        for step in range(1, 17):
            self.hover_at(pet, (QPointF(start) + (QPointF(gap)-start)*(step/16)).toPoint())
        self.hover_at(pet, gap, 20)
        self.assertEqual(pet.mode, "hover")
        self.assertTrue(all(b.isVisible() for b in buttons))

        with patch("pet.send_media", return_value=None) as send:
            start = gap
            for button in buttons:
                # A corner inside the hit box but outside the painted round icon.
                local = QPoint(button.width()//12, button.height()//12)
                target = button.mapTo(pet, local)
                for step in range(1, 17):
                    self.hover_at(pet, (QPointF(start) + (QPointF(target)-start)*(step/16)).toPoint())
                self.assertTrue(pet.input_region.contains(target))
                self.assertIs(pet.childAt(target), button)
                QTest.mouseClick(pet.childAt(target), Qt.LeftButton, pos=local)
                start = target
            self.assertEqual(send.call_args_list, [call(i, pet) for i in range(3)])

        self.hover_at(pet, QPoint(-pet.width(), -pet.height()), 24)
        self.assertEqual(pet.mode, "walk")
        self.assertTrue(all(b.isHidden() for b in buttons))
