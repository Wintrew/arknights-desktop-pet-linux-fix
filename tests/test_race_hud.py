"""Exercise the clickable race board without starting desktop pets."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.desktop import race_hud
from deskpet.desktop.race_model import Race


class RaceHudTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.track = SimpleNamespace(length=4000., turns=(1000., 2000., 3000.))
        self.race = Race(self.track, ["一号", "二号", "三号", "很长的名字"*5], seed=8)
        self.hud = race_hud.RaceHud(self.race)
        self.addCleanup(self.hud.close)
        self.clicks = []
        self.hud.takeOver.connect(self.clicks.append)

    def point(self, row):
        y = race_hud._GRID + (row+.5)*race_hud._ROW
        return QPoint(self.hud.width()//2, round(y*self.hud.height()/self.hud.sizeHint().height()))

    def test_scaled_board_and_rows_on_a_second_screen(self):
        area = QRect(-1180, 50, 480, 540)
        self.hud.fit(area)
        self.assertLessEqual((self.hud.geometry().center()-area.center()).manhattanLength(), 2)
        self.assertTrue(area.contains(self.hud.geometry()))
        self.assertGreaterEqual(self.hud.y()-area.y(), 120)
        self.race.racers[3].distance = 50.
        self.hud.grab()
        QTest.mouseClick(self.hud, Qt.LeftButton, pos=self.point(0))
        QTest.mouseClick(self.hud, Qt.LeftButton, pos=self.point(2))
        self.assertEqual(self.clicks, [3, 1])

    def test_pass_during_click_keeps_selected_rider(self):
        self.hud.grab()
        QTest.mousePress(self.hud, Qt.LeftButton, pos=self.point(1))
        self.race.racers[1].distance = 100.
        self.hud.grab()
        QTest.mouseRelease(self.hud, Qt.LeftButton, pos=self.point(1))
        self.assertEqual(self.clicks, [1])

    def test_no_takeover_for_aiming_finished_riders_or_footer(self):
        self.hud.refresh(aiming=True)
        QTest.mouseClick(self.hud, Qt.LeftButton, pos=self.point(1))
        self.hud.refresh()
        QTest.mouseClick(self.hud, Qt.LeftButton, pos=self.point(4))
        self.race.racers[0].finish = 50.
        QTest.mouseClick(self.hud, Qt.LeftButton, pos=self.point(0))
        self.race.done = True
        QTest.mouseClick(self.hud, Qt.LeftButton, pos=self.point(2))
        self.assertFalse(self.clicks)

    def test_time_gaps_and_cues_appear_in_their_correct_phases(self):
        def labels():
            self.hud.refresh()
            with patch.object(race_hud, "_label", wraps=race_hud._label) as render:
                self.assertFalse(self.hud.grab().isNull())
            return [call.args[4] for call in render.call_args_list]

        self.assertIn("3", labels())
        self.race.countdown = 0.
        self.assertIn("GO!", labels())
        self.race.elapsed = 12.5
        first = self.race.racers[0]
        first.distance, first.velocity = 999., 200.
        self.race.racers[1].distance = 500.
        first.splits.append((500., 12.))
        texts = labels()
        self.assertIn("+0.50 s", texts)
        self.assertIn("立即按下", texts)
        first.sp = 100
        self.assertIn("立即加速", labels())
        self.race.take_over(None)
        self.assertIn("全员 AI 驾驶", labels())
        first.finish = 63.25
        self.race.done = True
        texts = labels()
        self.assertIn("冠军", texts)
        self.assertIn("01:03.25", texts)

    def test_static_artwork_is_reused_until_order_or_control_changes(self):
        self.hud.grab()
        base = self.hud._backdrop
        self.race.countdown, self.race.elapsed = 0., 10.
        self.hud.grab()
        self.assertIs(base, self.hud._backdrop)
        self.race.take_over(2)
        self.hud.grab()
        self.assertIsNot(base, self.hud._backdrop)
        saved = self.hud._backdrop
        self.race.racers[2].distance = 100.
        self.hud.grab()
        self.assertIsNot(saved, self.hud._backdrop)

    def test_corner_cue_and_energy_bypass_the_normal_refresh_cap(self):
        self.race.countdown, self.race.elapsed = 0., 5.
        first = self.race.racers[0]
        first.velocity = 200.
        with patch.object(race_hud, "perf_counter", return_value=20.), patch.object(self.hud, "update") as update:
            self.hud.refresh()
            self.hud.refresh()
            self.assertEqual(update.call_count, 1)
            first.distance = 999.
            self.hud.refresh()
            self.assertEqual(update.call_count, 2)
            self.race.drift()
            self.hud.refresh()
            self.assertEqual(update.call_count, 3)
