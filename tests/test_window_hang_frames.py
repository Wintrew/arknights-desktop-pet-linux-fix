import unittest
from types import SimpleNamespace

from PySide6.QtCore import QPointF, QRect

from deskpet.animation.roster import STANDING_ROLES
from deskpet.desktop.window_descent import WindowDescent
from deskpet.desktop.window_hang import WindowHang


class WindowHangFramesTest(unittest.TestCase):
    def test_all_roster_lower_their_boots_under_fixed_grips(self):
        """验证各角色在扒住窗沿后的手部抓点固定，脚部随身体放下。"""
        for role in STANDING_ROLES:
            with self.subTest(role=role):
                rear = WindowHang(role)
                positions = []
                for i in range(25):
                    image, grip, feet = rear.frame(i / 24, 200)
                    self.assertTrue(image.hasAlphaChannel())
                    self.assertTrue(image.rect().contains(grip.toPoint()))
                    self.assertLessEqual(feet.y(), image.height())
                    positions.append(feet - grip)
                self.assertGreater(positions[-1].y()-positions[0].y(), 42)
                for current, previous in zip(positions[1:], positions):
                    self.assertLess(abs(current.x()-previous.x()), 2.5)
                    self.assertLess(abs(current.y()-previous.y()), 10)
                self.assertIs(rear.frame(1, 200), rear.frame(1, 200))
                larger = rear.frame(1, 400)
                self.assertAlmostEqual(larger[2].y()/2, feet.y(), delta=1)

    def test_draws_native_cell_and_keeps_anchors_while_crossing_dpi_levels(self):
        """验证不同像素比下使用合适的原始图集区域，并保留手脚锚点。"""
        rear = WindowHang("阿米娅")
        cell, hands, feet = rear.cell(.5)
        descent = WindowDescent.__new__(WindowDescent)
        descent.back, descent.extension, descent.clearance = rear, .5, None
        pet = SimpleNamespace(rig=SimpleNamespace(standing_height=rear.standing*.40),
                              window_seat=SimpleNamespace(point=QPointF(220., 200.)),
                              display=SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1200, 1000)))
        for dpr in (1., 1.5, 2., 3.):
            pet.devicePixelRatioF = lambda: dpr
            descent.update_frame(pet)
            self.assertEqual(descent.feet_offset, (feet-hands)*.40)
            self.assertEqual(descent.target.topLeft(), hands*-.40)
            if dpr == 1.:
                self.assertEqual(descent.source, descent.image.rect())
                self.assertAlmostEqual(descent.source.height(), cell.height()/2, delta=.5)
            else:
                self.assertIs(descent.image, rear.sheet)
                self.assertEqual(descent.source, cell)
