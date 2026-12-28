"""Drive the actual desktop scheduler with local rigs, a mock clock and no input hooks."""
from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.desktop.cameos import Livestream, NightSign, Stare, Whirlwind
from deskpet.desktop.easter_eggs import HOLD_SECONDS
from deskpet.desktop.flowing_shape import FlowingShape
from deskpet.desktop.soul_shadow import SoulShadow
from deskpet.desktop.sprint import TRIP_CLICKS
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

    def drop(self, owner, heights):
        owner._window_seating_enabled = False
        owner.root.setX(360.)
        owner.align_to_surface(owner.display.availableGeometry(), owner.ground_offset())
        owner.redraw()
        hit = (owner.origin+owner.basis().map(owner.rig.head_bounds().center())).toPoint()
        QTest.mousePress(owner, Qt.LeftButton, pos=hit)
        self.assertEqual(owner.mode, "held")
        release = hit-QPoint(0, round(heights*owner.rig.standing_height))
        QTest.mouseRelease(owner, Qt.LeftButton, pos=release)
        self.assertEqual(owner.mode, "fall")
        with patch.object(owner.timer, "frame_delta", return_value=.04):
            for _ in range(110):
                owner.tick()
                if self.eggs.current or (owner.mode == "walk" and not self.eggs.splash):
                    break
        return self.eggs.current

    def test_high_drop_plays_complete_authored_summon_without_a_partner(self):
        owner, = self.roster("缪尔赛思")
        self.assertIsNone(self.drop(owner, .35))
        for outfit, heights, form in (("", 1.35, "A"), ("build_char_249_mlyss_boc#8", 2.32, "B"),
                                      ("build_char_249_mlyss_ambiencesynesthesia#6", 1.35, "A")):
            with self.subTest(outfit=outfit):
                owner.switch_role("缪尔赛思", outfit)
                scene = self.drop(owner, heights)
                self.assertIsInstance(scene, FlowingShape)
                self.assertEqual(scene.track, "Start")
                for start, track in scene.timeline:
                    self.assertTrue(self.eggs.advance(owner, start+.28-scene.elapsed))
                    self.assertEqual(scene.track, track)
                    self.assertTrue(owner.display.availableGeometry().contains(scene.geometry()))
                    self.assert_visible(scene)
                self.assertIn("Change_"+form, [name for _, name in scene.timeline])
                self.assertFalse(self.eggs.advance(owner, scene.duration))
                self.assertFalse(scene.token.close.alive)
                self.assertTrue(scene.isHidden())
                self.assertTrue(owner.rig._moving)

    def test_cancel_pending_or_active_summon_and_do_not_trip_the_caster(self):
        owner, runner = self.roster("缪尔赛思", "水灯心")
        owner.root.setY(100.)
        self.eggs.released(owner)
        self.assertIsNotNone(self.eggs.splash)
        owner.interactionStarted.emit()
        self.assertIsNone(self.eggs.splash)
        scene = self.drop(owner, 1.3)
        self.assertIsInstance(scene, FlowingShape)
        self.assertNotIn(owner, self.desk.social.actors())
        runner.sprint.clicks = TRIP_CLICKS
        runner.root.setX(owner.root.x()+80.)
        with patch("deskpet.desktop.sprint.random.random", return_value=0.):
            runner.sprint.pass_by(runner, owner.root.x()-80.)
        self.assertEqual(owner.mode, "walk")
        owner.hide()
        self.assertFalse(scene.token.close.alive)
        self.assertIsNone(self.eggs.current)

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

    def test_backflip_deploys_matching_shadow_and_only_caster_camouflages(self):
        owner, guest = self.roster("维什戴尔", "旅骨")
        owner.set_character_opacity(80)
        for key in ("", "build_char_1035_wisdel_game#9", "build_char_1035_wisdel_sale#14"):
            owner.switch_role("维什戴尔", key)
            owner.root.setX(380.)
            owner.facing = 1
            owner.start_flip()
            for _ in range(120):
                owner.advance_flip(.025, owner.display.availableGeometry())
                if owner.mode == "walk":
                    break
            self.assertEqual(owner.mode, "walk")
            if not key:
                self.assertIsNone(self.eggs.current)
                continue
            shadow = self.eggs.current
            self.assertIsInstance(shadow, SoulShadow)
            self.assertFalse(self.eggs.advance(owner, .75))
            self.assert_visible(shadow)
            self.assertLess(owner.windowOpacity(), .5)
            self.assertAlmostEqual(guest.windowOpacity(), .8, delta=.01)
            self.assertEqual(owner.opacity_percent, 80)
            owner.root.setX(shadow.origin.x()-owner.rig.standing_height*2.)
            self.eggs.advance(owner, .1)
            self.assertAlmostEqual(owner.windowOpacity(), .8, delta=.01)
            owner.root.setX(shadow.origin.x())
            self.eggs.advance(owner, .4)
            self.assertLess(owner.windowOpacity(), .5)
            owner.set_character_opacity(66)
            self.eggs.advance(owner, .1)
            self.assertLess(owner.windowOpacity(), .4)
            owner.interactionStarted.emit()
            self.assertIsNone(self.eggs.current)
            self.assertTrue(shadow.isHidden())
            self.assertFalse(shadow.token.close.alive)
            self.assertAlmostEqual(owner.windowOpacity(), .66, delta=.01)
            owner.set_character_opacity(80)

    def test_hover_after_backflip_keeps_the_shadow_until_pickup(self):
        owner, = self.roster("维什戴尔")
        owner.switch_role("维什戴尔", "build_char_1035_wisdel_sale#14")
        owner._window_seating_enabled = False
        owner.root.setX(375.)
        owner.start_flip()
        with patch.object(owner.timer, "frame_delta", return_value=.04):
            for _ in range(80):
                owner.tick()
                if self.eggs.current:
                    break
            shadow = self.eggs.current
            self.assertIsInstance(shadow, SoulShadow)
            hit = (owner.origin+owner.basis().map(owner.rig.head_bounds().center())).toPoint()
            with patch("pet.QCursor.pos", return_value=owner.mapToGlobal(hit)):
                for _ in range(15):
                    owner.tick()
            self.assertEqual(owner.mode, "hover")
            self.assertIs(self.eggs.current, shadow)
            self.assertLess(owner.windowOpacity(), .5)
            QTest.mousePress(owner, Qt.LeftButton, pos=hit)
            self.assertEqual(owner.mode, "held")
            self.assertIsNone(self.eggs.current)
            self.assertTrue(shadow.isHidden())
            self.assertEqual(owner.windowOpacity(), 1.)
            QTest.mouseRelease(owner, Qt.LeftButton, pos=hit)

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
