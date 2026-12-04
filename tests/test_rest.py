"""Resting uses the same entry points as the desktop and visiting pets."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from pet import Amiya, ROSTER
from deskpet.animation.rig import CHEST, HAND, LEG


class RestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = QSettings(str(Path(tmp.name)/"settings.ini"), QSettings.IniFormat)
        with patch("pet.QSettings", return_value=settings):
            self.pet = Amiya(size=100)
        self.pet.timer.stop()
        self.addCleanup(self.pet.rig.close)
        self.addCleanup(self.pet.close)

    def select_rest(self):
        class RestMenu(QMenu):
            def exec(self, pos):
                return next(a for a in self.actions() if a.text() == "坐下休息" and a.isEnabled())

        with patch("pet.QMenu", RestMenu):
            self.pet.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(10, 10), QPoint(10, 10)))
        self.assertEqual(self.pet.mode, "rest")

    def step(self, frames=20):
        for _ in range(frames):
            self.pet.last_time -= .02
            self.pet.tick()

    def mouse(self, kind, local):
        button = Qt.NoButton if kind == QMouseEvent.MouseMove else Qt.LeftButton
        held = Qt.NoButton if kind == QMouseEvent.MouseButtonRelease else Qt.LeftButton
        ev = QMouseEvent(kind, local, QPointF(self.pet.pos())+local, button, held, Qt.NoModifier)
        self.app.sendEvent(self.pet, ev)

    def test_sit_cannot_be_dragged_and_click_resumes_walk(self):
        p = self.pet
        self.select_rest()
        self.step()
        self.assertEqual(p.rest_progress, 1.)
        self.assertFalse(any(b.isVisible() for b in p.buttons))
        for kind, side in ((HAND, 0), (CHEST, 0), (LEG, 1)):
            at = p.origin+p.basis().map(p.rig.grip_point(kind, side))
            self.mouse(QMouseEvent.MouseButtonPress, at)
            self.mouse(QMouseEvent.MouseMove, at+QPointF(45, -22))
            self.mouse(QMouseEvent.MouseButtonRelease, at)
            self.assertEqual(p.mode, "rest")
            self.assertIsNot(QWidget.mouseGrabber(), p)
        at = p.origin+p.basis().map(p.rig.grip_point(CHEST, 0))
        self.mouse(QMouseEvent.MouseButtonPress, at)
        self.mouse(QMouseEvent.MouseButtonRelease, at)
        self.assertEqual(p.mode, "rise")
        with patch("pet.QCursor.pos", return_value=p.mapToGlobal(at.toPoint())):
            self.step()
            self.assertEqual(p.mode, "walk")
            old_x = p.root.x()
            self.step(3)
            self.assertNotEqual(old_x, p.root.x())
        self.assertEqual(p.rest_progress, 0.)

    def test_roles_sizes_and_visitor(self):
        p = self.pet
        p.owner = "访客"
        p.facing = -1
        self.select_rest()
        self.step()
        for name in ROSTER:
            p.switch_role(name)
            for size in (60, 80, 100):
                p.set_character_size(size)
                self.step(2)
                floor = p.rest_area().bottom()-6
                self.assertAlmostEqual(p.bench_rect.bottom(), floor, places=3)
                hip = p.root + p.basis().map(p.rig.hip())
                self.assertAlmostEqual(hip.x(), p.rest_x, places=3)
                self.assertAlmostEqual(hip.y()+6*size/100,
                                       p.bench_rect.top()+.10*p.bench_rect.height(), places=3)
                self.assertEqual(p.mode, "rest")
        p.enter_screen(1)
        self.assertEqual(p.mode, "enter")
        self.assertEqual(p.rest_progress, 0.)

    def test_talulah_raises_and_lowers_her_hand_on_the_authored_side(self):
        pet = self.pet
        pet.switch_role("塔露拉（友方）")
        rig = pet.rig
        rig.walk(False)
        rig.step(.45, 0, 0., 0.)
        for facing in (-1, 1):
            pet.facing = facing
            def palm_offset():
                return pet.basis().map(rig.palm(0))-pet.basis().map(rig.grip_point(CHEST, 0))
            relaxed = palm_offset()
            self.assertGreater(relaxed.x()*facing, 0.)
            for greeting in (True, False):
                for frame in range(41):
                    mix = 1.-abs(frame-20)/20.
                    rig.step(1/60, 0, 0. if greeting else mix, 0., hands=mix if greeting else 0.)
                    hand = palm_offset()
                    self.assertGreater(hand.x()*relaxed.x(), 0.)
                    if frame == 20:
                        self.assertLess(hand.y(), relaxed.y()-35.)

    def test_single_armed_talulah_has_one_hand_and_two_independent_boots_to_grab(self):
        p = self.pet
        p.switch_role("塔露拉（友方）")
        for facing in (-1, 1):
            p.facing = facing
            targets = list(p.grip_targets())
            self.assertCountEqual([(kind, side) for kind, side, _, _ in targets],
                                  [(HAND, 0), (LEG, 0), (LEG, 1), (CHEST, 0)])
            for kind, side, center, _ in targets:
                self.assertEqual(p.pick_grip(center), (kind, side))
