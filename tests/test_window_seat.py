import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

from music import Rhythm
from pet import Amiya
from rig import CHEST, LEG, Rig
from roster import ROSTER
from window_seat import find_seat


def window(rect, native_id=1, seatable=True):
    return SimpleNamespace(id=native_id, rect=rect, seatable=seatable)


class WindowSeatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_needs_exposed_space_for_head_legs_and_whole_width(self):
        area = QRect(-800, 0, 800, 600)
        margins = (45, 50, 115, 53)
        host = window(QRect(-700, 250, 550, 330))
        front = window(QRect(-800, 70, 330, 155), 2, False)
        offer = find_seat([front, host], area, margins, -500)
        self.assertEqual(offer.window_id, 1)
        self.assertGreater(offer.point.x()-45, front.rect.right())
        self.assertIsNone(find_seat([front, host], area, margins, -600, near_y=250, max_dy=20, max_dx=20))
        for rect in (QRect(-700, 50, 550, 330), QRect(-700, 560, 550, 40), QRect(-700, 250, 50, 330)):
            self.assertIsNone(find_seat([window(rect)], area, margins, -500))
        self.assertIsNone(find_seat([host], area, margins, -400, near_y=400, max_dy=20, max_dx=20))

    def test_music_moves_both_boots_without_unseating_any_role(self):
        for name in ROSTER:
            with self.subTest(name=name):
                rig = Rig(name)
                try:
                    rig.sit()
                    rig.step(.45, 0, 0., 0.)
                    hip = rig.hip()
                    rig.step(0., 0, 0., 0., seat_swing=1.)
                    first = [rig.grip_point(LEG, i) for i in (0, 1)]
                    rig.step(0., 0, 0., 0., seat_swing=-1.)
                    self.assertLess((rig.hip()-hip).manhattanLength(), .05)
                    for i in (0, 1):
                        self.assertGreater((rig.grip_point(LEG, i)-first[i]).manhattanLength(), 2.)
                finally:
                    rig.close()

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(temp)/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.query = self.enterContext(patch("pet.visible_windows"))

    def open_pet(self):
        pet = Amiya(size=80)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        area = pet.display.availableGeometry()
        self.host = window(QRect(area.left()+50, area.center().y(), area.width()-100, 150))
        self.query.return_value = [self.host]
        return pet

    def menu(self, pet, choose):
        class Menu(QMenu):
            def exec(self, pos):
                commands = next(a.menu() for a in self.actions() if a.text() == "动作")
                return choose({a.text(): a for a in commands.actions()})
        with patch("pet.QMenu", Menu):
            pet.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))

    def test_menu_follow_music_click_and_chest_landing(self):
        pet = self.open_pet()
        pet.start_perch(find_seat([self.host], pet.display.availableGeometry(), pet.seat_margins(), pet.root.x()))
        self.assertEqual(pet.mode, "perch")
        pet.start_flip()
        self.menu(pet, lambda items: self.assertFalse(items["后空翻"].isEnabled()))
        self.assertEqual(pet.mode, "perch")
        self.assertIsNone(pet.bench)
        start = pet.last_time
        pet.music = SimpleNamespace(state=Rhythm(start, start, .4, True, .9), stop_event=SimpleNamespace(is_set=lambda: False), error="")
        for i in range(16):
            pet.advance_perch(.04, start+i*.04)
        self.assertGreater(pet.perch_amplitude, .5)
        self.assertAlmostEqual(pet.root.y()+pet.rig.hip().y()+4.8, self.host.rect.top())
        self.host.rect.translate(14, -12)
        pet.advance_perch(.04, start+1.)
        self.assertAlmostEqual(pet.root.y()+pet.rig.hip().y()+4.8, self.host.rect.top())
        pet.music = None
        for i in range(30):
            pet.advance_perch(.04, start+1.1+i*.04)
        self.assertLess(pet.perch_amplitude, .01)
        pet.redraw()
        pt = pet.origin+pet.basis().map(pet.rig.grip_point(CHEST, 0))
        for kind, buttons in ((QMouseEvent.MouseButtonPress, Qt.LeftButton),
                              (QMouseEvent.MouseButtonRelease, Qt.NoButton)):
            self.app.sendEvent(pet, QMouseEvent(kind, pt, QPointF(pet.pos())+pt, Qt.LeftButton, buttons, Qt.NoModifier))
        self.assertEqual((pet.mode, pet.grip), ("unperch", CHEST))
        pet.start_flip()
        self.assertEqual(pet.mode, "unperch")
        lengths = []
        for i in range(38):
            pet.advance_window_descent(.04, start+3.+i*.04)
            if .48 < pet.descent.time < 1.36:
                self.assertAlmostEqual(pet.descent.grip.y(), self.host.rect.top())
                lengths.append(pet.descent.feet_offset.y())
        self.assertGreater(lengths[-1], lengths[0]+10.)
        self.assertEqual((pet.mode, pet.grip), ("fall", CHEST))
        self.assertLess(pet.velocity.y(), 0.)
        modes = set()
        for _ in range(100):
            pet.last_time -= .03
            pet.tick()
            modes.add(pet.mode)
        self.assertTrue({"fall", "land", "walk"} <= modes)
        self.assertIsNone(pet.descent)

    def test_release_at_window_and_missing_host(self):
        pet = self.open_pet()
        hip = pet.rig.hip()
        at = self.host.rect.topLeft() + QPoint(self.host.rect.width()//2, 0)
        pet.root = QPointF(at)-hip
        pet.mode = "held"
        pet.last_cursor = QPointF(at)
        self.app.sendEvent(pet, QMouseEvent(QMouseEvent.MouseButtonRelease, QPointF(), QPointF(at),
                                           Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
        self.assertEqual(pet.mode, "perch")
        self.query.return_value = []
        pet.refresh_perch()
        self.assertEqual((pet.mode, pet.grip), ("fall", CHEST))
        self.assertIsNone(pet.window_seat)
