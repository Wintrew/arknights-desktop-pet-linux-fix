"""Race start, real Qt input, results and restoration of the desktop pets."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.desktop import stool_race
from deskpet.desktop.race_view import AimView
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms import store
from pet import Amiya


class StoolCupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = QSettings(str(root/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))
        self.enterContext(patch.object(store, "data_directory", return_value=root/"rooms"))
        self.home = Amiya("逻各斯", size=60)
        self.desk = RoamingDesktop(self.home, identity_directory=root/"identity")
        self.addCleanup(self.desk.close)
        self.home.show()
        self.desk.set_resident_roles(("逻各斯", "新约能天使", "旅骨"))
        for pet in (self.home, *self.desk.visitor_pets):
            pet.timer.stop()
        self.app.processEvents()

    def start(self):
        self.desk.cup_action.trigger()
        cup = self.desk.cup
        self.assertIsNotNone(cup)
        cup.timer.stop()
        self.app.processEvents()
        self.assertTrue(cup.hud.isVisible())
        self.assertEqual(len(cup.views), len({s.availableGeometry().getRect() for s in QApplication.screens()}))
        return cup

    def test_restore_free_ride_and_five_pets_without_persisting_race_gravity(self):
        for role in ("凛御银灰", "予愿安洁莉娜"):
            visitor = self.desk.new_local_pet(role)
            self.desk.local_guests[visitor] = time.monotonic()+30.
            visitor.show()
        stool_race.toggle(self.home)
        pets = (self.home, *self.desk.visitor_pets)
        state = [(p.gravity_direction, p.orbit_enabled, p.rig.stool, p.timer.isActive()) for p in pets]
        cup = self.start()
        self.assertEqual(len(cup.race.racers), 5)
        self.assertTrue(all(not p.isVisible() and not p.timer.isActive() for p in pets))
        self.assertTrue(all(r.rig.stool for r in cup.riders))
        self.desk.cup_action.trigger()
        self.assertIsNone(self.desk.cup)
        self.assertTrue(all(p.isVisible() for p in pets))
        self.assertEqual(state, [(p.gravity_direction, p.orbit_enabled, p.rig.stool, p.timer.isActive())
                                 for p in pets])
        self.assertFalse(self.settings.contains("orbitEnabled"))

    def test_dismissing_context_menu_preserves_tray_exit_and_second_race(self):
        def choose():
            menu = self.app.activePopupWidget()
            action = next(a for a in menu.actions() if a.text() == "圆凳竞赛")
            menu.setActiveAction(action)
            QTest.keyClick(menu, Qt.Key_Return)

        QTimer.singleShot(0, choose)
        self.home.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint(150, 100)))
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertIsNotNone(self.desk.cup)
        self.assertEqual(self.desk.cup_action.text(), "退出圆凳竞赛")
        self.desk.cup_action.trigger()
        self.assertIsNone(self.desk.cup)
        self.start()

    def test_race_controls_do_not_trigger_normal_shortcuts(self):
        cup = self.start()
        race = cup.race
        driver = race.racers[0]
        race.countdown = 0.
        QTest.keyPress(cup.hud, Qt.Key_W)
        cup.last -= .15
        cup.tick()
        self.assertGreater(driver.speed, 0.)
        previous = driver.speed
        QTest.keyPress(cup.hud, Qt.Key_S)
        cup.last -= .04
        cup.tick()
        self.assertLess(driver.speed, previous)
        QTest.keyRelease(cup.hud, Qt.Key_S)
        QTest.keyRelease(cup.hud, Qt.Key_W)
        driver.velocity = race.max_speed
        for bend in race.track.turns[:3]:
            driver.distance = bend
            QTest.keyClick(cup.hud, Qt.Key_F)
        self.assertEqual(driver.sp, 100)
        cup.render(.02)
        self.assertTrue(any(text.startswith("SP +") for _, text, _, _ in cup.notices))
        QTest.keyClick(cup.hud, Qt.Key_R)
        self.assertGreater(driver.boost, 0)
        self.assertEqual(driver.sp, 0)
        self.assertFalse(self.desk.stool_race)
        QTest.keyClick(cup.hud, Qt.Key_E)
        self.assertEqual(len(race.bananas), 1)
        self.assertIsNone(self.home.control.editor)
        QTest.keyClick(cup.hud, Qt.Key_Tab)
        self.assertEqual(race.player, 1)
        QTest.keyClick(cup.hud, Qt.Key_T)
        self.assertIsNone(race.player)
        QTest.keyClick(cup.hud, Qt.Key_Tab)
        self.assertEqual(race.player, 0)
        QTest.keyClick(cup.hud, Qt.Key_Escape)
        self.assertIsNone(self.desk.cup)

    def test_race_drive_keys_and_overlapping_presses(self):
        cup = self.start()
        cup.race.countdown = 0.
        driver = cup.race.racers[0]
        baseline = cup.race.max_speed*.5

        def check_tick(direction):
            driver.velocity = baseline
            with patch("deskpet.desktop.stool_cup.perf_counter", return_value=cup.last+.04):
                cup.tick()
            if direction:
                self.assertGreater((driver.speed-baseline)*direction, 0.)
            else:
                self.assertAlmostEqual(driver.speed, baseline)

        for key, direction in ((Qt.Key_W, 1), (Qt.Key_D, 1), (Qt.Key_A, -1), (Qt.Key_S, -1),
                               (Qt.Key_Up, 0), (Qt.Key_Down, 0)):
            with self.subTest(key=key):
                QTest.keyPress(cup.hud, key)
                check_tick(direction)
                QTest.keyRelease(cup.hud, key)
        for first, second, direction in ((Qt.Key_W, Qt.Key_D, 1), (Qt.Key_A, Qt.Key_S, -1)):
            with self.subTest(first=first, second=second):
                QTest.keyPress(cup.hud, first)
                QTest.keyPress(cup.hud, second)
                QTest.keyRelease(cup.hud, first)
                check_tick(direction)
                QTest.keyRelease(cup.hud, second)
                check_tick(0)
        for throttle, brake in ((Qt.Key_W, Qt.Key_A), (Qt.Key_D, Qt.Key_S)):
            with self.subTest(throttle=throttle, brake=brake):
                QTest.keyPress(cup.hud, brake)
                QTest.keyPress(cup.hud, throttle)
                check_tick(-1)
                QTest.keyRelease(cup.hud, brake)
                check_tick(1)
                QTest.keyRelease(cup.hud, throttle)

    def test_aim_cancel_and_fire_while_holding_throttle(self):
        cup = self.start()
        cup.race.step(4, True)
        board = cup.hud
        QTest.keyPress(board, Qt.Key_D)
        QTest.keyClick(board, Qt.Key_Q)
        self.app.processEvents()
        self.assertTrue(all(v.isVisible() and not v.arc.isEmpty() for v in cup.aims))
        QTest.keyClick(board, Qt.Key_Q)
        self.assertFalse(cup.aiming)
        self.assertFalse(cup.race.snowballs)
        QTest.keyClick(board, Qt.Key_Q)
        self.app.processEvents()
        QTest.mouseClick(cup.aims[0], Qt.LeftButton, pos=QPoint(170, 220))
        self.app.processEvents()
        self.assertIn(Qt.Key_D, cup.held)
        self.assertFalse(cup.aiming)
        self.assertTrue(all(not v.isVisible() for v in cup.aims))
        self.assertEqual(len(cup.race.snowballs), 1)
        self.assertGreater(cup.race.racers[0].snow_cd, 0)
        QTest.keyClick(board, Qt.Key_Q)
        self.assertFalse(cup.aiming)
        cup.application_state(Qt.ApplicationInactive)
        self.assertFalse(cup.held)

    def test_five_laps_replay_and_display_change(self):
        cup = self.start()
        QTest.keyClick(cup.hud, Qt.Key_T)
        cup.race.step(240)
        cup.tick()
        self.app.processEvents()
        self.assertTrue(cup.race.done)
        self.assertFalse(cup.timer.isActive())
        self.assertEqual(cup.race.racers[cup.race.ranking()[0]].distance, 5*cup.track.length)
        QTest.keyClick(cup.hud, Qt.Key_Return)
        self.assertTrue(cup.timer.isActive())
        self.assertEqual(cup.race.countdown, 3.)
        self.assertFalse(cup.race.done)
        cup.screen_changed()
        self.assertIsNone(self.desk.cup)
        self.assertTrue(self.home.isVisible())

    def test_missing_resource_does_not_hide_the_desktop(self):
        with patch("deskpet.desktop.stool_cup.Rider", side_effect=RuntimeError("缺少素材")):
            self.desk.toggle_cup()
        self.assertTrue(self.home.isVisible())
        self.assertIsNone(self.desk.cup)
        self.assertEqual(self.desk.cup_action.text(), "圆凳竞赛")

    def test_recall_ends_the_cup_and_restores_crossing_companion(self):
        rider = self.desk.residents[0]
        rider.mode = "cross"
        rider.cross_target = rider.display
        rider.redraw()
        self.assertTrue(rider.edge_view.isVisible())
        self.start()
        self.assertFalse(rider.edge_view.isVisible())
        self.desk.recall_home()
        self.assertIsNone(self.desk.cup)
        self.assertTrue(self.home.isVisible())
        self.assertTrue(rider.edge_view.isVisible())

    def test_changing_the_roster_closes_only_the_active_race(self):
        cup = self.start()
        self.desk.set_resident_roles(self.desk.resident_roles)
        self.assertIs(self.desk.cup, cup)
        self.desk.set_resident_roles(("逻各斯", "凛御银灰"))
        self.assertIsNone(self.desk.cup)
        self.assertTrue(self.home.isVisible())
        self.assertTrue(self.desk.residents[0].isVisible())

    def test_only_the_screen_with_the_target_draws_the_power_label(self):
        view = AimView(QRect(1200, 0, 800, 600))
        self.addCleanup(view.deleteLater)
        view.refresh([(225, 420), (232, 387), (244, 354)])
        image = view.grab().toImage()
        ratio = image.devicePixelRatio()
        self.assertEqual(image.pixelColor(int(10*ratio), int(310*ratio)), image.pixelColor(0, 0))
