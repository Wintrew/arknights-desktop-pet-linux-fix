"""Exercise resident editing, keyboard selection, and the live settings entry."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QItemSelectionModel, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from deskpet.desktop.resident_picker import ResidentPicker
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


INSTALLED = ("阿米娅", "万顷", "塞雷娅", "伊芙利特", "缪尔赛思")


class ResidentPickerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch("deskpet.desktop.resident_picker.installed_roles", return_value=INSTALLED))

    def show_picker(self, initial=INSTALLED[:1]):
        self.desktop = SimpleNamespace(resident_roles=initial, set_resident_roles=Mock())
        picker = ResidentPicker(self.desktop)
        self.addCleanup(picker.close)
        picker.show()
        self.app.processEvents()
        return picker

    def click_role(self, picker, name):
        item = picker.items[name]
        self.app.processEvents()
        picker.roles.scrollToItem(item)
        point = picker.roles.visualItemRect(item).center()
        self.assertTrue(picker.roles.viewport().rect().contains(point))
        QTest.mouseClick(picker.roles.viewport(), Qt.LeftButton, Qt.NoModifier, point)
        self.app.processEvents()

    def test_search_only_shows_installed_roles_and_preserves_the_order_of_clicks(self):
        picker = self.show_picker()
        self.assertEqual(tuple(picker.items), INSTALLED)
        self.assertIn("切换干员", picker.message.text())
        self.assertFalse(picker.apply_button.isEnabled())
        self.click_role(picker, "塞雷娅")
        picker.search.setText("塔露拉")
        self.assertTrue(picker.empty.isVisible())
        picker.search.setText("万")
        self.assertFalse(picker.empty.isVisible())
        self.click_role(picker, "万顷")
        picker.search.clear()
        self.assertTrue(picker.items["塞雷娅"].isSelected())
        expected = ("阿米娅", "塞雷娅", "万顷")
        self.assertEqual(tuple(card.name for card in picker.cards), expected)
        self.desktop.set_resident_roles.assert_not_called()
        picker.apply_button.click()
        self.desktop.set_resident_roles.assert_called_once_with(expected)
        self.assertEqual(picker.result(), QDialog.Accepted)

    def test_primary_and_limit_are_enforced_in_both_rows_and_grid(self):
        picker = self.show_picker(INSTALLED[:3])
        self.assertFalse(picker.cards[0].isEnabled())
        self.click_role(picker, "阿米娅")
        self.assertIn("主控", picker.message.text())
        self.assertTrue(picker.items["阿米娅"].isSelected())
        self.click_role(picker, "伊芙利特")
        self.assertIn("最多", picker.message.text())
        self.assertFalse(picker.items["伊芙利特"].isSelected())
        self.assertEqual(tuple(picker.selected), INSTALLED[:3])
        self.assertFalse(picker.apply_button.isEnabled())

    def test_can_replace_both_companions_while_filter_hides_the_old_ones(self):
        picker = self.show_picker(INSTALLED[:3])
        picker.search.setText("伊芙")
        picker.cards[1].click()
        self.click_role(picker, "伊芙利特")
        picker.cards[1].click()
        picker.cards[2].click()
        self.assertFalse(picker.search.text())
        self.click_role(picker, "缪尔赛思")
        picker.apply_button.click()
        self.desktop.set_resident_roles.assert_called_once_with(("阿米娅", "伊芙利特", "缪尔赛思"))

    def test_small_dialog_supports_keyboard_and_cancel_without_saving(self):
        picker = self.show_picker()
        picker.resize(420, 350)
        self.app.processEvents()
        self.assertFalse(picker.windowFlags() & (Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus))
        self.assertLessEqual(picker.width(), 420)
        self.assertLessEqual(picker.height(), 350)
        for widget in (*picker.cards, picker.roles, picker.apply_button, picker.cancel_button):
            self.assertTrue(picker.rect().contains(widget.geometry()))
        picker.roles.setFocus()
        picker.roles.setCurrentRow(1, QItemSelectionModel.NoUpdate)
        QTest.keyClick(picker.roles, Qt.Key_Space)
        self.assertEqual(tuple(picker.selected), INSTALLED[:2])
        QTest.keyClick(picker.roles, Qt.Key_Escape)
        self.assertFalse(picker.isVisible())
        self.desktop.set_resident_roles.assert_not_called()

    def test_apply_failure_preserves_the_draft_and_can_be_retried(self):
        picker = self.show_picker()
        self.click_role(picker, "万顷")
        self.desktop.set_resident_roles.side_effect = [ValueError("资源缺失"), RuntimeError("无法载入"), None]
        for message in ("资源缺失", "无法载入"):
            picker.apply_button.click()
            self.assertTrue(picker.isVisible())
            self.assertIn(message, picker.message.text())
            self.assertTrue(picker.items["万顷"].isSelected())
        picker.apply_button.click()
        self.assertEqual(picker.result(), QDialog.Accepted)

    def test_general_page_updates_count_and_controls_follow_a_new_primary(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        settings = QSettings(str(root / "prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        home = Amiya()
        home.timer.stop()
        desk = RoamingDesktop(home, identity_directory=root / "identity")
        self.addCleanup(desk.close)
        dialog = home.show_settings()
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.residents.text(), "常驻干员 1/3")
        dialog.residents.click()
        picker = dialog.resident_picker
        self.assertIs(picker.parentWidget(), dialog)
        self.click_role(picker, "万顷")
        picker.apply_button.click()
        self.assertIsNone(dialog.resident_picker)
        self.assertEqual(desk.resident_roles, INSTALLED[:2])
        self.assertEqual(dialog.residents.text(), "常驻干员 2/3")
        dialog.residents.click()
        dialog.resident_picker.cards[1].click()
        dialog.resident_picker.cancel_button.click()
        self.assertEqual(desk.resident_roles, INSTALLED[:2])
        new_home, = desk.residents
        new_home.timer.stop()
        home.set_face_override(2)
        self.assertTrue(desk.make_primary(new_home))
        self.assertIs(dialog.home, new_home)
        self.assertIn("万顷", dialog.role.text())
        self.assertEqual(dialog.faces.currentData(), 2)
        dialog.faces.setCurrentIndex(dialog.faces.findData(1))
        dialog.moves.setCurrentText("背身踏拍")
        self.assertEqual(new_home.face_override, 1)
        self.assertEqual(new_home.dance_choice, "背身踏拍")
        self.assertIsNone(home.face_override)
        self.assertEqual(home.dance_choice, "自动编舞")
        dialog.residents.click()
        self.assertEqual(dialog.resident_picker.cards[0].name, "万顷")
        dialog.resident_picker.cancel_button.click()
