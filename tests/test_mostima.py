"""Exercise Mostima's passing effect with the normal desktop walk loop."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtWidgets import QApplication

from deskpet.desktop.mostima import walk_delta
from deskpet.desktop.screen_edges import RIGHT
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms import store
from pet import Amiya


class MostimaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=folder/"rooms"))
        prefs = QSettings(str(folder/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=prefs))
        self.walker = walker = Amiya("水灯心", 60)
        self.desk = RoamingDesktop(walker, identity_directory=folder/"identity")
        self.addCleanup(self.desk.close)
        walker.show()
        self.desk.set_resident_roles(("水灯心", "莫斯提马"))
        self.caster, = self.desk.residents
        center = walker.display.availableGeometry().center().x()
        for pet, facing in ((walker, 1), (self.caster, -1)):
            pet.timer.stop()
            pet.mouse_passthrough = True
            pet.facing = facing
            pet.root.setX(center - 32.*facing)
            self.enterContext(patch.object(pet.timer, "frame_delta", return_value=.04))
        self.caster.tick()

    def test_walk_clip_and_distance_slow_together_then_recover(self):
        pet, caster = self.walker, self.caster
        speed = pet.rig.walk_speed
        times = []
        with patch.object(pet.rig, "step", wraps=pet.rig.step) as step:
            for _ in range(30):
                start, other = pet.root.x(), caster.root.x()
                pet.tick()
                caster.tick()
                times.append(step.call_args.args[0])
                self.assertAlmostEqual(pet.root.x()-start, speed*times[-1])
                self.assertAlmostEqual(other-caster.root.x(), .04*caster.rig.walk_speed)
        self.assertLess(times[0], .02)
        self.assertGreater(min(times), 0.)
        self.assertGreater(pet.root.x(), caster.root.x())
        self.assertEqual(times[-1], .04)
        self.assertEqual(pet.rig.walk_speed, speed)

    def test_only_when_approaching_on_the_same_floor(self):
        pet, caster = self.walker, self.caster
        for actor, attr, value in (
                (pet, "facing", -1), (caster, "surface", RIGHT), (caster, "_display", object()),
                (caster, "local_guest", False), (caster, "mode", "held"), (pet, "mode", "hover"),
                (pet.rig, "carrying", True), (pet.rig, "wheelchair", True),
                (caster, "exit_direction", RIGHT), (pet.control, "active", True),
                (self.desk, "cup", object()), (self.desk.eggs, "current", object())):
            with self.subTest(attr=attr), patch.object(actor, attr, value):
                self.assertEqual(walk_delta(pet, .04), .04)
        pet.root.setX(caster.root.x()-3.*caster.rig.standing_height)
        self.assertEqual(walk_delta(pet, .04), .04)
        pet.root.setX(caster.root.x()+10.)
        self.assertEqual(walk_delta(pet, .04), .04)
        pet.facing, caster.facing = -1, 1
        self.assertLess(walk_delta(pet, .04), .04)

    def test_sprint_and_role_change_cancel_immediately(self):
        pet = self.walker
        self.assertLess(walk_delta(pet, .04), .04)
        pet.sprint.clicks, pet.sprint.until = 1, float("inf")
        start = pet.root.x()
        pet.tick()
        self.assertAlmostEqual(pet.root.x()-start, .04*pet.rig.walk_speed*1.2)
        pet.sprint.clicks = 0
        self.caster.switch_role("阿米娅")
        self.assertEqual(walk_delta(pet, .04), .04)

    def test_primary_switch_and_departure_do_not_leave_a_slow_walker(self):
        pet, caster = self.walker, self.caster
        self.assertTrue(self.desk.make_primary(caster))
        caster.tick()
        self.assertLess(walk_delta(pet, .04), .04)
        self.assertTrue(self.desk.make_primary(pet))
        caster.tick()
        self.desk.remove_resident(caster)
        QCoreApplication.sendPostedEvents(caster, QEvent.DeferredDelete)
        self.assertEqual(walk_delta(pet, .04), .04)
