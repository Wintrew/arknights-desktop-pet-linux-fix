"""Drive the actual desktop scheduler with local rigs, a mock clock and no input hooks."""
from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.desktop.cameos import Livestream, NightSign, Stare, Whirlwind
from deskpet.desktop.easter_eggs import HOLD_SECONDS
from deskpet.desktop.tenzin import Tenzin
from deskpet.desktop.water_clone import WaterClone
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms import store
from pet import Amiya


class EasterEggTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=self.folder/"rooms"))
        prefs = QSettings(str(self.folder/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=prefs))
        self.clock = self.enterContext(patch("deskpet.desktop.easter_eggs.datetime"))
        self.clock.now.return_value = datetime(2026, 1, 1, 12)
        self.idle = self.enterContext(patch("deskpet.desktop.easter_eggs.recent_input", return_value=True))

    def roster(self, *names):
        home = Amiya(names[0], 60)
        self.desk = RoamingDesktop(home, identity_directory=self.folder/"identity")
        self.addCleanup(self.desk.close)
        self.eggs = self.desk.eggs
        self.eggs.timer.stop()
        home.show()
        self.desk.set_resident_roles(names)
        pets = (home, *self.desk.residents)
        for pet in pets:
            pet.timer.stop()
        return pets

    def scan(self, now=100.):
        with patch("deskpet.desktop.easter_eggs.time.monotonic", return_value=now):
            self.eggs.scan()
        return self.eggs.current

    def assert_visible(self, window):
        self.assertTrue(window.isVisible())
        self.assertTrue(window.windowFlags() & Qt.WindowTransparentForInput)
        image = window.grab().toImage()
        self.assertTrue(any(bytes(image.constBits())[3::4]))

    def test_activity_required_once_per_local_night_including_midnight(self):
        pet, = self.roster("阿米娅")
        self.assertIsNone(self.scan())
        self.clock.now.return_value = datetime(2026, 1, 1, 23)
        self.idle.return_value = False
        self.assertIsNone(self.scan())
        self.idle.return_value = True
        sign = self.scan()
        self.assertIsInstance(sign, NightSign)
        self.assertTrue(self.eggs.advance(pet, .8))
        self.assert_visible(sign)
        self.assertTrue(pet.display.availableGeometry().contains(sign.geometry()))
        self.assertFalse(self.eggs.advance(pet, sign.duration))
        self.assertTrue(sign.isHidden())
        self.eggs.pause_until = 0.
        self.clock.now.return_value = datetime(2026, 1, 2, 1)
        self.assertIsNone(self.scan())
        self.clock.now.return_value = datetime(2026, 1, 3, 5)
        self.assertIsNone(self.scan())
        self.clock.now.return_value = datetime(2026, 1, 3, 23)
        self.assertIsInstance(self.scan(), NightSign)

    def test_long_lift_calls_kaltsit_once_and_does_not_release_the_target(self):
        target, doctor = self.roster("阿米娅", "凯尔希")
        doctor.root.setX(100.)
        target.mode = "held"
        target.grab_start = QPointF(580., 500.)
        target.last_cursor = QPointF(580., 240.)
        target.pin_lifted = True
        self.assertIsNone(self.scan(0.))
        self.assertIsNone(self.scan(HOLD_SECONDS-.01))
        stare = self.scan(HOLD_SECONDS)
        self.assertIsInstance(stare, Stare)
        for _ in range(100):
            self.eggs.advance(doctor, .04)
        self.assertGreater(doctor.root.x(), 400.)
        self.assertGreater(stare.watching, 0.)
        self.assertEqual(doctor.facing, 1)
        self.assert_visible(stare)
        self.assertEqual(target.mode, "held")
        self.assertFalse(self.eggs.advance(doctor, stare.duration))
        self.assertIsNone(self.scan(30.))
        target.grab_start = QPointF(400., 400.)
        self.assertIsNone(self.scan(31.))
        self.assertIsInstance(self.scan(34.), Stare)

    def test_lone_livestream_guest_stands_beside_centered_host(self):
        host, guest = self.roster("尤里卡", "凯尔希")
        center = host.display.availableGeometry().center().x()
        unit = max(p.rig.standing_height for p in (host, guest))
        host.root.setX(center)
        guest.root.setX(center+1.5*unit)
        self.eggs.ready[host.rig.name] = 0.
        scene = self.scan()
        self.assertIsInstance(scene, Livestream)
        for _ in range(50):
            self.eggs.advance(host, .04)
        self.assertEqual(host.root.x(), center)
        self.assertGreater(abs(guest.root.x()-center), .4*unit)
        self.assertTrue(scene.frame.left()+.25*unit <= guest.root.x() <= scene.frame.right()-.25*unit)

    def test_live_guests_run_in_once_per_frame_and_resume_after_interruption(self):
        host, first, second = self.roster("尤里卡", "凯尔希", "逻各斯")
        host.root.setX(105.)
        first.root.setX(600.)
        second.root.setX(700.)
        self.assertIsNone(self.scan(0.))
        scene = self.scan(71.)
        self.assertIsInstance(scene, Livestream)
        self.assertEqual(len(scene.actors), 3)
        for pet in (first, host, second):
            with patch.object(pet.timer, "frame_delta", return_value=.04):
                pet.tick()
        self.assertAlmostEqual(scene.elapsed, .04)
        self.assertLess(first.root.x(), 600.)
        self.assert_visible(scene)
        for _ in range(65):
            self.eggs.advance(host, .04)
        self.assertTrue(all(scene.frame.left() < p.root.x() < scene.frame.right() for p in scene.actors))
        self.assertGreater(abs(first.root.x()-second.root.x()), .4*host.rig.standing_height)
        second.interactionStarted.emit()
        self.assertIsNone(self.eggs.current)
        self.assertTrue(scene.isHidden())
        self.assertTrue(all(p.rig._moving and p.mode == "walk" for p in (host, first, second)))
        self.eggs.pause_until = 0.
        self.assertIsNone(self.scan(72.))

    def test_whirlwind_only_lifts_nearby_free_operators_and_lands(self):
        host, near, far = self.roster("霍尔海雅", "水灯心", "阿米娅")
        host.root.setX(150.)
        near.root.setX(230.)
        far.root.setX(700.)
        self.eggs.ready[host.rig.name] = 0.
        near.file_drag_over = True
        self.assertIsNone(self.scan())
        near.file_drag_over = False
        scene = self.scan()
        self.assertIsInstance(scene, Whirlwind)
        self.assertEqual(scene.actors, (host, near))
        start = QPointF(near.root)
        for _ in range(40):
            self.eggs.advance(host, .04)
        self.assertLess(near.root.y(), start.y()-50.)
        self.assert_visible(scene)
        self.assertFalse(self.eggs.advance(far, .04))
        self.assertEqual(far.root.x(), 700.)
        for _ in range(70):
            self.eggs.advance(host, .04)
        self.assertIsNone(self.eggs.current)
        self.assertAlmostEqual(near.root.y(), scene.floor+near.ground_offset())
        self.assertAlmostEqual(near.angle, 0.)
        self.assertAlmostEqual(near.root.x(), start.x(), delta=1.)

    def test_grab_mid_whirlwind_keeps_contact_and_other_guest_falls_safely(self):
        host, caught, other = self.roster("霍尔海雅", "缪尔赛思", "阿米娅")
        for i, pet in enumerate((host, caught, other)):
            pet.root.setX(200.+100.*i)
        self.eggs.ready[host.rig.name] = 0.
        self.assertIsInstance(self.scan(), Whirlwind)
        self.eggs.advance(host, 1.)
        start = QPointF(caught.root)
        caught._window_seating_enabled = False
        hit = (caught.origin + caught.basis().map(caught.rig.head_bounds().center())).toPoint()
        QTest.mousePress(caught, Qt.LeftButton, pos=hit)
        self.assertIsNone(self.eggs.current)
        self.assertEqual(caught.mode, "held")
        self.assertEqual(caught.root, start)
        self.assertEqual(other.mode, "fall")
        QTest.mouseRelease(caught, Qt.LeftButton, pos=hit)
        with patch.object(other.timer, "frame_delta", return_value=.04):
            for _ in range(32):
                other.tick()
        self.assertEqual(other.mode, "walk")
        self.assertAlmostEqual(other.root.y(), other.display.availableGeometry().bottom()-6.+other.ground_offset())

    def test_hide_switch_and_manual_control_cancel_or_block_effects(self):
        owner, guest = self.roster("凛御银灰", "阿米娅")
        self.eggs.ready[owner.rig.name] = 0.
        self.assertTrue(owner.control.start())
        self.assertIsNone(self.scan())
        owner.control.stop()
        owner.mode = "walk"
        self.assertIsInstance(self.scan(), Tenzin)
        owner.switch_role("缪尔赛思")
        self.assertIsNone(self.eggs.current)
        self.eggs.ready[owner.rig.name] = self.eggs.pause_until = 0.
        guest.hide()
        self.assertIsNone(self.scan())
        guest.show()
        clone = self.scan()
        self.assertIsInstance(clone, WaterClone)
        self.assertFalse(self.eggs.advance(owner, .3))
        self.assert_visible(clone)
        owner.hide()
        self.assertIsNone(self.eggs.current)
        self.assertTrue(clone.isHidden())


if __name__ == "__main__":
    unittest.main()
