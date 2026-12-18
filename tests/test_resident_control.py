"""Switch the active resident through real Qt mouse and keyboard events."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms import store
from pet import Amiya


class ResidentControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=self.folder / "rooms"))
        self.settings = QSettings(str(self.folder / "prefs.ini"), QSettings.IniFormat)
        self.settings.setValue("windowSeatingEnabled", False)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))
        self.open_desktop()
        self.addCleanup(lambda: self.desk.close())
        self.desk.set_resident_roles(("阿米娅", "万顷", "塞雷娅"))
        self.first = self.desk.home
        self.second, self.third = self.desk.residents
        for pet in self.desk.residents:
            pet.timer.stop()
        self.app.processEvents()

    def open_desktop(self):
        self.desk = RoamingDesktop(Amiya(size=60), identity_directory=self.folder / "identity")
        self.desk.home.show()
        self.desk.home.timer.stop()

    def double_click(self, actor):
        point = actor.body_region.boundingRect().center()
        QTest.mouseClick(actor, Qt.LeftButton, pos=point)
        QTest.mouseDClick(actor, Qt.LeftButton, pos=point)
        QTest.mouseRelease(actor, Qt.LeftButton, pos=point)
        self.app.processEvents()

    def test_two_handoffs_keep_positions_rigs_and_one_keyboard_target(self):
        pets = (self.first, self.second, self.third)
        rigs = [pet.rig for pet in pets]
        self.assertEqual(len({int(pet.root.x()) for pet in pets}), 3)
        for pet in (self.second, self.third, self.first):
            positions = [actor.root.x() for actor in pets]
            self.double_click(pet)
            self.assertIs(self.desk.home, pet)
            self.assertEqual([p for p in pets if p.control.active], [pet])
            self.assertEqual([p for p in pets if p.badge_arrow == "home"], [pet])
            self.assertEqual([p.rig for p in pets], rigs)
            self.assertEqual([p.root.x() for p in pets], positions)
            self.assertEqual(self.settings.value("role"), pet.rig.name)
            self.assertEqual(self.desk.net.role, pet.rig.name)
            self.assertIs(self.app.focusWidget(), pet.control.hint)
            x = pet.root.x()
            QTest.keyClick(pet.control.hint, Qt.Key_Right)
            pet.last_time -= .04
            pet.tick()
            self.assertGreater(pet.root.x(), x)
        self.double_click(self.first)
        self.assertFalse(any(p.control.active for p in pets))

    def test_profile_tray_and_settings_survive_retiring_the_original_home(self):
        dialog = self.first.show_settings()
        self.double_click(self.second)
        self.assertIs(dialog.home, self.second)
        self.assertEqual(self.second.settings_dialog, dialog)
        self.assertIn("万顷", dialog.role.text())
        dialog.close()
        self.assertIsNone(self.second.settings_dialog)
        self.desk.set_resident_roles(("万顷", "塞雷娅"))
        QCoreApplication.sendPostedEvents(self.first, QEvent.DeferredDelete)
        with patch.object(self.desk.net, "wall") as wall:
            self.third.wallHit.emit(1)
            wall.assert_not_called()
            self.second.wallHit.emit(1)
            self.assertEqual(wall.call_args.args[1], "万顷")
        self.desk.tray_passthrough.trigger()
        self.assertTrue(self.second.mouse_passthrough)
        self.assertTrue(self.third.mouse_passthrough)
        self.desk.tray_passthrough.trigger()
        self.desk.local_visit_timer.start()
        self.assertTrue(self.desk.local_visit_timer.isActive())
        self.desk.close()
        self.open_desktop()
        self.assertEqual(self.desk.resident_roles, ("万顷", "塞雷娅"))

    def test_existing_resident_selected_in_role_picker_without_duplicate(self):
        self.first.select_home_role("塞雷娅")
        self.assertIs(self.desk.home, self.third)
        self.assertEqual(self.desk.resident_roles, ("塞雷娅", "万顷", "阿米娅"))
        self.assertFalse(self.third.control.active)
        self.third.select_home_role("伊芙利特")
        self.assertEqual(self.desk.resident_roles, ("伊芙利特", "万顷", "阿米娅"))
        self.desk.close()
        self.open_desktop()
        self.assertEqual(self.desk.resident_roles, ("伊芙利特", "万顷", "阿米娅"))

    def test_same_actor_keeps_its_file_across_handoff(self):
        path = self.folder / "便签.txt"
        path.write_text("暂存", encoding="utf8")
        self.assertTrue(self.desk.files.drop(self.second, [path]))
        parcel = self.desk.files.parcel_in_hand(self.second)
        self.assertTrue(self.desk.make_primary(self.second))
        self.assertIs(self.desk.files.parcel_in_hand(self.desk.home), parcel)
        self.assertTrue(parcel.local_only)
        self.assertTrue(self.desk.make_primary(self.third))
        self.assertIs(self.desk.files.parcel_in_hand(self.second), parcel)
        self.assertIsNone(self.desk.files.parcel_in_hand(self.third))

    def test_inactive_or_departing_guest_cannot_take_control(self):
        self.assertFalse(self.desk.make_primary(None))
        with patch.object(self.desk.files, "sender_busy", return_value=True):
            self.assertFalse(self.desk.make_primary(self.second))
        self.assertIs(self.desk.home, self.first)
        self.desk.set_resident_roles(("阿米娅", "塞雷娅"))
        self.assertFalse(self.desk.make_primary(self.second))

    def test_opening_then_cancelling_the_replacement_submenu_preserves_every_slot(self):
        visitor = self.desk.new_local_pet("伊芙利特")
        self.desk.local_guests[visitor] = float("inf")
        visitor.show()
        visitor.timer.stop()
        rows = []
        previous = self.desk.resident_roles

        def open_submenu():
            menu = self.app.activePopupWidget()
            try:
                join = next(action for action in menu.actions() if action.text() == "加入常驻队列")
                submenu = join.menu()
                del join
                submenu.popup(QPoint(300, 200))
                rows.extend(action.text() for action in submenu.actions())
                submenu.close()
            finally:
                menu.close()

        QTimer.singleShot(0, open_submenu)
        visitor.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint(30, 30)))
        self.assertEqual(rows, ["替换 阿米娅（主控）", "替换 万顷", "替换 塞雷娅"])
        self.assertEqual(self.desk.resident_roles, previous)
        self.assertIn(visitor, self.desk.local_guests)
