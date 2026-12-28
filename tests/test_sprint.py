"""Exercise Brigid's click, running stride and incidental contact through Qt."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.desktop.sprint import TRIP_CLICKS
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms import store
from pet import Amiya


class SprintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=folder/"rooms"))
        settings = QSettings(str(folder/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.pet = pet = Amiya("水灯心", size=80)
        self.desk = RoamingDesktop(pet, identity_directory=folder/"identity")
        self.addCleanup(self.desk.close)
        pet._window_seating_enabled = False
        pet.timer.stop()
        pet.facing = 1
        pet.root.setX(pet.display.availableGeometry().center().x())
        pet.show()
        pet.redraw()
        self.app.processEvents()
        self.sprint = pet.sprint

    def click(self, n=1):
        point = self.pet.body_region.boundingRect().center()
        self.assertTrue(self.pet.body_region.contains(point))
        for _ in range(n):
            QTest.mouseClick(self.pet, Qt.LeftButton, pos=point)

    def guest(self):
        guest = Amiya("阿米娅", size=80, owner="访客")
        guest.desktop = self.desk
        guest.local_guest = True
        self.desk.local_guests[guest] = float("inf")
        guest.timer.stop()
        guest.root.setX(self.pet.root.x()+1.)
        guest.show()
        guest.redraw()
        self.app.processEvents()
        return guest

    def test_each_click_adds_a_fifth_until_ten_seconds_after_last_click(self):
        p = self.pet
        with patch("deskpet.desktop.sprint.time.monotonic", return_value=100.) as clock:
            self.click()
            self.assertEqual(p.mode, "walk")
            self.assertAlmostEqual(self.sprint.factor, 1.2)
            clock.return_value = 109.
            self.click(2)
        self.assertTrue(self.sprint.active(118.99))
        self.assertAlmostEqual(self.sprint.factor, 1.6)
        start = p.root.x()
        with patch.object(p.timer, "frame_delta", return_value=.02):
            with patch("pet.time.monotonic", return_value=118.99):
                p.tick()
            self.assertAlmostEqual(p.root.x()-start, p.rig.walk_speed*.02*1.6)
            self.assertGreater(self.sprint.phase, 0.)
            self.assertGreater(p.angle, 0.)
            start = p.root.x()
            with patch("pet.time.monotonic", return_value=119.):
                p.tick()
            self.assertEqual(self.sprint.clicks, 0)
            self.assertAlmostEqual(p.root.x()-start, p.rig.walk_speed*.02)
        self.click()
        self.assertEqual(self.sprint.clicks, 1)
        p.switch_role("阿米娅")
        self.assertIsNone(p.sprint)

    def test_drag_away_and_back_cancels_the_click(self):
        p = self.pet
        point = p.body_region.boundingRect().center()
        self.assertIsNotNone(p.pick_grip(QPointF(point)))
        QTest.mousePress(p, Qt.LeftButton, pos=point)
        self.assertEqual(p.mode, "held")
        QTest.mouseMove(p, point+QPoint(2*QApplication.startDragDistance(), 0))
        QTest.mouseRelease(p, Qt.LeftButton, pos=point)
        self.assertEqual(p.mode, "fall")
        self.assertFalse(self.sprint.active())

    def test_manual_movement_uses_sprint_and_does_not_lean_when_stopped(self):
        p, c = self.pet, self.pet.control
        self.assertTrue(c.start())
        self.click(2)
        self.assertTrue(c.active)
        self.assertAlmostEqual(self.sprint.factor, 1.4)
        c.keys.add(Qt.Key_D)
        start = p.root.x()
        c._move(.02)
        distance = p.root.x()-start
        self.assertGreater(p.angle, 0.)
        c.keys.clear()
        c._move(.02)
        self.assertEqual(p.angle, 0.)
        self.sprint.until = 0.
        start = p.root.x()
        c.keys.add(Qt.Key_D)
        c._move(.02)
        self.assertAlmostEqual(distance, 1.4*(p.root.x()-start))
        self.assertEqual(p.angle, 0.)

    def test_full_speed_records_real_poses_and_clears_the_prop_layer(self):
        p = self.pet
        with (patch("deskpet.desktop.sprint.time.monotonic", return_value=100.) as now,
              patch.object(p.timer, "frame_delta", return_value=.025)):
            self.click(TRIP_CLICKS-1)
            p.tick()
            self.assertIsNone(p.background_layer)
            self.click()
            p.tick()
            layer = p.background_layer
            self.assertTrue(layer.isVisible())
            self.assertTrue(layer.windowFlags() & Qt.WindowTransparentForInput)
            first = layer.source.copy()
            for _ in range(12):
                now.return_value += .025
                p.tick()
            self.assertNotEqual(first, layer.source)
            ghosts = self.sprint.ghosts
            self.assertGreaterEqual(len(ghosts), 3)
            self.assertLess(ghosts[0][1].x(), ghosts[-1][1].x())
            self.assertNotEqual(ghosts[0][3], ghosts[-1][3])
            now.return_value = self.sprint.until
            p.tick()
            self.assertFalse(ghosts)
            self.assertTrue(layer.isHidden())

    def test_manual_trail_appears_only_in_motion(self):
        p, c = self.pet, self.pet.control
        self.assertTrue(c.start())
        self.click(TRIP_CLICKS)
        c.keys.add(Qt.Key_A)
        c._move(.02)
        self.assertTrue(p.background_layer.isVisible())
        c.keys.clear()
        c._move(.02)
        self.assertTrue(p.background_layer.isHidden())
        self.assertFalse(self.sprint.ghosts)

    def test_boom_once_per_sprint_and_optional_mute_keeps_trail(self):
        pet, control = self.pet, self.pet.control
        self.assertTrue(control.start())
        with patch("deskpet.desktop.sprint._play_boom") as boom:
            self.click(TRIP_CLICKS)
            control._move(.02)
            boom.assert_not_called()
            for key in (Qt.Key_A, Qt.Key_D):
                control.keys.add(key)
                control._move(.02)
                control.keys.clear()
                control._move(.02)
            boom.assert_called_once()
            self.sprint.until = 0.
            self.click(TRIP_CLICKS)
            control.keys.add(Qt.Key_A)
            control._move(.02)
            self.assertEqual(boom.call_count, 2)
            self.sprint.until = 0.
            settings = pet.show_settings()
            settings.sprint_sound.click()
            settings.close()
            self.assertTrue(control.start())
            self.click(TRIP_CLICKS)
            control.keys.add(Qt.Key_A)
            control._move(.02)
            self.assertEqual(boom.call_count, 2)
            self.assertTrue(pet.background_layer.isVisible())

    def test_fast_run_in_depth_still_stops_at_furniture(self):
        from PySide6.QtGui import QImage
        from deskpet.rooms import obstacles, scene
        from deskpet.rooms.navigation import RADIUS
        from deskpet.rooms.interaction import WALK_SPEED

        image = QImage(1200, 440, QImage.Format_RGBA8888)
        image.fill(Qt.transparent)
        frame = scene.Frame(image, bytearray([255])*(1200*440), bytearray(1200*440*2), 402.)
        self.enterContext(patch.object(scene, "render", return_value=frame))
        store.select(dict(theme="furni_set_s1_01", items=[]))
        wall = obstacles.Block(0, 14., 20., 4., 7., 1.25)
        self.enterContext(patch.object(obstacles, "build", return_value=(wall,)))
        c = self.pet.control
        self.assertTrue(c.start())
        self.click(10)
        before = c.furniture.position[1]
        c.keys.add(Qt.Key_W)
        c._move(.04)
        self.assertAlmostEqual(before-c.furniture.position[1], WALK_SPEED*3.*.04)
        for _ in range(30):
            c._move(.04)
        self.assertAlmostEqual(c.furniture.position[1], wall.z1+RADIUS)
        self.assertEqual(self.pet.angle, 0.)

    def test_one_roll_per_pass_and_stumble_recovers(self):
        guest = self.guest()
        s, p = self.sprint, self.pet
        self.click(TRIP_CLICKS-1)
        with patch("deskpet.desktop.sprint.random.random", return_value=.9) as roll:
            s.pass_by(p, p.root.x()-1.)
            roll.assert_not_called()
            self.click()
            for _ in range(12):
                s.pass_by(p, p.root.x()-1.)
            roll.assert_called_once()
            self.assertEqual(guest.mode, "walk")
            p.root.setX(guest.root.x()+90.)
            s.pass_by(p, p.root.x()-1.)
            roll.return_value = .01
            s.pass_by(p, guest.root.x()-90.)
            self.assertEqual(roll.call_count, 2)
        self.assertEqual(guest.mode, "fall")
        angles = []
        for _ in range(70):
            guest.last_time -= .03
            guest.tick()
            angles.append(guest.angle)
            if guest.mode == "walk":
                break
        self.assertGreater(max(angles), .7)
        self.assertEqual(guest.mode, "walk")
        self.assertAlmostEqual(guest.angle, 0.)

    def test_no_stumble_across_depth_or_during_a_drag_or_seated_ride(self):
        guest = self.guest()
        self.click(TRIP_CLICKS)
        p, s = self.pet, self.sprint
        with patch("deskpet.desktop.sprint.random.random", return_value=0.) as roll:
            p.control.depth = 10.
            s.pass_by(p, p.root.x()-1.)
            p.control.depth = 0.
            guest.mode = "held"
            s.pass_by(p, p.root.x()-1.)
            guest.mode = "walk"
            with patch.object(guest.rig, "stool", object()):
                s.pass_by(p, p.root.x()-1.)
            roll.assert_not_called()
        self.assertEqual(guest.mode, "walk")


if __name__ == "__main__":
    unittest.main()
