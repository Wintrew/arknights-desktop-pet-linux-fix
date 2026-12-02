import unittest

from roster import ROSTER
from window_hang import WindowHang


class WindowHangFramesTest(unittest.TestCase):
    def test_all_roster_lower_their_boots_under_fixed_grips(self):
        for role in ROSTER:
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
