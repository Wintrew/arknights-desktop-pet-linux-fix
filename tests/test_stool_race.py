"""Check the workshop race through the desktop, including real keyboard events."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.animation.wheelchair import pair_allowed, uses_seat
from deskpet.desktop import stool_race
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms import store
from pet import Amiya


class StoolRaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=folder/"rooms"))
        prefs = QSettings(str(folder/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=prefs))
        self.leader = Amiya("逻各斯", size=60)
        self.desk = RoamingDesktop(self.leader, identity_directory=folder/"identity")
        self.addCleanup(self.desk.close)
        self.leader.show()
        self.desk.set_resident_roles(("逻各斯", "水灯心", "蕾缪安"))
        self.second, self.third = self.desk.residents
        self.pets = (self.leader, self.second, self.third)
        for pet in self.pets:
            pet.timer.stop()
        self.app.processEvents()

    def test_turn_glide_and_restore_wheelchair(self):
        leader = self.leader
        self.assertFalse(stool_race.toggle(self.second))
        self.assertTrue(self.second.set_wheelchair(True))
        self.assertTrue(leader.control.start())
        hint = leader.control.hint
        self.assertIs(hint.race, False)
        QTest.keyClick(hint, Qt.Key_G)
        self.assertTrue(hint.race)
        for pet in self.pets:
            self.assertTrue(uses_seat(pet.rig))
            self.assertIsNotNone(pet.rig.stool)
            self.assertTrue(pet.rig.sitting)
            self.assertFalse(pet.rig.paints_mesh())
        self.assertFalse(pair_allowed("push_wheelchair", leader, self.second))
        facings = [p.facing for p in self.pets]
        QTest.keyClick(hint, Qt.Key_R)
        self.assertEqual([p.facing for p in self.pets], [-f for f in facings])
        for _ in range(12):
            leader.control.advance(.03)
        self.assertAlmostEqual(leader.rig.stool.direction, leader.facing)
        leader.root.setX(leader.display.availableGeometry().center().x())
        QTest.keyPress(hint, Qt.Key_D)
        for _ in range(6):
            leader.control.advance(.025)
        QTest.keyClick(hint, Qt.Key_R)
        for _ in range(15):
            leader.control.advance(.025)
        self.assertEqual(leader.facing, -1)
        self.assertEqual(leader.rig.stool.direction, -1.)
        self.assertLess(leader.rig.stool.vx, 0.)
        QTest.keyClick(hint, Qt.Key_R)
        leader.control.advance(.025)
        QTest.keyRelease(hint, Qt.Key_D)
        x = leader.root.x()
        leader.control.advance(.025)
        self.assertGreater(leader.root.x(), x)
        for _ in range(24):
            leader.control.advance(.035)
        self.assertEqual(leader.rig.stool.vx, 0.)
        QTest.keyClick(hint, Qt.Key_G)
        self.assertFalse(self.desk.stool_race)
        self.assertTrue(all(not p.rig.stool for p in self.pets))
        self.assertFalse(leader.rig.sitting)
        self.assertTrue(self.second.rig.wheelchair)
        self.assertIsNotNone(self.second.rig.wheelchair_layout)

    def test_wait_for_busy_rider_and_stop_on_handoff(self):
        self.second.carry_files(True)
        stool_race.toggle(self.leader)
        self.assertIsNone(self.second.rig.stool)
        self.second.carry_files(False)
        self.second.last_time -= .03
        self.second.tick()
        self.assertIsNotNone(self.second.rig.stool)
        self.assertTrue(self.desk.make_primary(self.second))
        self.assertFalse(self.desk.stool_race)
        self.assertTrue(all(not p.rig.stool for p in self.pets))
        self.assertFalse(stool_race.can_lead(self.leader))

    def test_sustained_speed_skids_tips_and_recovers_only_logos(self):
        p = self.leader
        p.facing = 1
        p.root.setX(p.display.availableGeometry().left()+105.)
        stool_race.toggle(p)
        ride = p.rig.stool
        leans = []
        with patch.object(p.timer, "frame_delta", return_value=.025):
            for _ in range(240):
                p.tick()
                if ride.skid:
                    leans.append(ride.lean*ride.skid_side)
                    if abs(ride.lean) > 90.:
                        self.assertLess(ride.traction, .01)
                        self.assertGreater(ride.lift, 0.)
                        self.assertGreater(p.body_region.boundingRect().width(), p.body_region.boundingRect().height())
                elif leans:
                    break
        self.assertLess(min(leans), -15.)
        self.assertGreater(max(leans), 90.)
        self.assertEqual((ride.skid, ride.lean, ride.traction), (0., 0., 1.))
        self.assertGreater(ride.cooldown, 0.)
        self.assertTrue(self.desk.stool_race)
        for _ in range(200):
            self.second.rig.stool.stride(self.second, .025)
        self.assertEqual(self.second.rig.stool.skid, 0.)

    def test_fast_manual_reversal_can_skid_and_interrupt_cleanly(self):
        p = self.leader
        self.assertTrue(p.control.start())
        stool_race.toggle(p)
        ride = p.rig.stool
        p.root.setX(p.display.availableGeometry().left()+100.)
        p.control.keys.add(Qt.Key_D)
        for _ in range(34):
            p.control.advance(.025)
        self.assertFalse(ride.skid)
        stool_race.reverse(p)
        for _ in range(13):
            p.control.advance(.025)
        self.assertGreater(ride.skid, 0.)
        self.assertLess(ride.traction, 1.)
        self.assertGreater(ride.drift, 0.)
        self.assertTrue(p.control.active)
        stool_race.toggle(p)
        self.assertIsNone(p.rig.stool)
        self.assertEqual(p.angle, 0.)

    def test_direction_keys_also_skid_after_a_fast_run(self):
        p = self.leader
        self.assertTrue(p.control.start())
        hint = p.control.hint
        for start, back in ((Qt.Key_A, Qt.Key_D), (Qt.Key_Right, Qt.Key_Left)):
            with self.subTest(start=start):
                p.root.setX(p.display.availableGeometry().center().x())
                QTest.keyClick(hint, Qt.Key_G)
                ride = p.rig.stool
                QTest.keyPress(hint, start)
                for _ in range(35):
                    p.control.advance(.025)
                QTest.keyRelease(hint, start)
                self.assertFalse(ride.skid)
                QTest.keyPress(hint, back)
                for _ in range(10):
                    p.control.advance(.025)
                QTest.keyRelease(hint, back)
                self.assertGreater(ride.drift, 0.)
                self.assertNotEqual(ride.lean, 0.)
                QTest.keyClick(hint, Qt.Key_G)

    def test_high_five_faces_partner_on_the_stool(self):
        leader = self.leader
        self.third.hide()
        leader.root.setX(300.)
        self.second.root.setX(405.)
        leader.facing = -1
        self.assertTrue(leader.control.start())
        hint = leader.control.hint
        QTest.keyClick(hint, Qt.Key_G)
        QTest.keyClick(hint, Qt.Key_9)
        self.assertIsNotNone(self.desk.pair_contact)
        for _ in range(14):
            leader.last_time -= .035
            leader.tick()
        self.assertEqual(leader.mode, "pair")
        self.assertEqual(leader.facing, 1)
        self.assertEqual(leader.rig.stool.direction, leader.facing)
        self.assertEqual(self.second.rig.stool.direction, self.second.facing)

    def test_outfit_and_role_switch_while_gliding(self):
        stool_race.toggle(self.leader)
        self.leader.switch_role("逻各斯", "build_char_4133_logos_ambiencesynesthesia#6")
        self.leader.tick()
        self.assertIsNotNone(self.leader.rig.stool)
        self.leader.switch_role("阿米娅")
        self.assertFalse(self.desk.stool_race)
        self.assertTrue(all(not p.rig.stool for p in self.pets))
