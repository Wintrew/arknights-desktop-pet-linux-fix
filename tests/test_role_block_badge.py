"""Local visit badges share a portrait with the active and download icons."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QListWidgetItem, QStyleOptionViewItem

from deskpet.desktop.role_cards import LOCAL_VISIT_BLOCKED, PACK_ACTION, PortraitList


class RoleBlockBadgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def render(self, blocked, *, width=78, strip=False, active=False, download=False, scale=1):
        view = PortraitList(strip=strip)
        item = QListWidgetItem("阿米娅", view)
        item.setData(LOCAL_VISIT_BLOCKED, blocked)
        item.setData(Qt.UserRole, active)
        item.setData(PACK_ACTION, "下载资源" if download else "")
        option = QStyleOptionViewItem()
        option.initFrom(view)
        option.rect = QRect(0, 0, width, width if strip else max(104, width+24))
        image = QImage(option.rect.size()*scale, QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(scale)
        image.fill(Qt.transparent)
        with QPainter(image) as painter:
            view.itemDelegate().paint(painter, option, view.indexFromItem(item))
        return image

    def test_badge_stays_at_top_left_and_leaves_room_for_other_indicators(self):
        for width, scale in ((52, 1), (78, 2), (150, 1)):
            with self.subTest(width=width, scale=scale):
                blocked = self.render(True, width=width, scale=scale)
                plain = self.render(False, width=width, scale=scale)
                badge = QRect(7*scale, 7*scale, 32*scale, 16*scale)
                self.assertNotEqual(blocked.copy(badge), plain.copy(badge))
                self.assertEqual(blocked.copy(0, 30*scale, blocked.width(), blocked.height()-30*scale),
                                 plain.copy(0, 30*scale, plain.width(), plain.height()-30*scale))
                for status in ({"active": True}, {"download": True}):
                    combined = self.render(True, width=width, scale=scale, **status)
                    self.assertNotEqual(combined, blocked)
                    self.assertEqual(combined.copy(badge), blocked.copy(badge))

    def test_outfit_strip_does_not_display_operator_badges(self):
        self.assertEqual(self.render(False, strip=True), self.render(True, strip=True))
