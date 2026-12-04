import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QSettings, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtNetwork import QTcpSocket
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.network.file_hand import packet_rect
from pet import Amiya
from deskpet.animation.rig import CHEST
from deskpet.network.roaming_ui import RoamingDesktop


class VisitorGripTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = QSettings(str(directory / "settings.ini"), QSettings.IniFormat)
        settings.setValue("windowSeatingEnabled", False)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.desk = RoamingDesktop(Amiya(), identity_directory=directory)
        self.addCleanup(self.desk.close)
        self.desk.home.show()
        self.desk.home.timer.stop()

    def courier_link(self):
        link = self.desk.net.watch(QTcpSocket())
        link.live = True
        link.offer = dict(role="阿米娅", size=100, direction=1, delivery="a"*32)
        return link

    def held_guest(self):
        link = self.courier_link()
        self.desk.net.incoming.add(link)
        self.desk.arrive(link, dict(link.offer, name="博士"))
        guest = self.desk.guests[link]
        guest.enter_screen(0)
        guest.timer.stop()
        point = guest.origin + guest.basis().map(guest.rig.grip_point(CHEST, 0))
        press = QMouseEvent(QEvent.MouseButtonPress, point, QPointF(guest.pos())+point,
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(guest, press)
        self.assertEqual(guest.mode, "held")
        self.assertIs(QWidget.mouseGrabber(), guest)
        return link, guest

    def test_remote_recall_during_grip_releases_mouse_and_defers_rig_cleanup(self):
        link, guest = self.held_guest()
        rig = guest.rig
        link.close()
        self.assertNotIn(link, self.desk.guests)
        self.assertIsNone(QWidget.mouseGrabber())
        self.assertIsNone(guest.grab_start)
        self.assertTrue(guest.isHidden())
        self.assertFalse(guest.timer.isActive())
        release = QMouseEvent(QEvent.MouseButtonRelease, QPointF(), QPointF(),
                              Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        with patch.object(guest, "place_held") as place:
            QApplication.sendEvent(guest, release)
            place.assert_not_called()
        self.assertIsNotNone(rig.handle)
        QCoreApplication.sendPostedEvents(guest, QEvent.DeferredDelete)
        self.assertIsNone(rig.handle)

    def test_connection_loss_during_handoff_does_not_restart_retired_guest(self):
        link, guest = self.held_guest()
        with patch.object(link, "send", side_effect=lambda *args, **kwargs: link.close()):
            self.desk.return_courier(guest, link)
        self.assertIsNone(QWidget.mouseGrabber())
        self.assertTrue(guest.isHidden())
        self.assertFalse(guest.timer.isActive())
        self.assertIsNone(guest.portal)

    def test_packet_drag_requires_left_button_on_move_after_press(self):
        home = self.desk.home
        home.carry_files(True)
        point = home.origin + home.basis().map(packet_rect(home).center())
        global_point = QPointF(home.pos()) + point
        delta = QPointF(QApplication.startDragDistance()+1, 0)
        for buttons in (Qt.NoButton, Qt.LeftButton):
            with self.subTest(buttons=buttons), patch.object(self.desk.files, "take_from_hand") as drag:
                press = QMouseEvent(QEvent.MouseButtonPress, point, global_point,
                                    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
                QApplication.sendEvent(home, press)
                self.assertIsNotNone(home.file_press)
                move = QMouseEvent(QEvent.MouseMove, point+delta, global_point+delta,
                                   Qt.NoButton, buttons, Qt.NoModifier)
                QApplication.sendEvent(home, move)
                self.assertIsNone(home.file_press)
                if buttons == Qt.LeftButton:
                    drag.assert_called_once_with(home)
                else:
                    drag.assert_not_called()

    def test_hidden_sender_returns_even_if_recipient_keeps_the_file(self):
        home = self.desk.home
        home.hide()
        self.desk.net.active = self.courier_link()
        self.desk.away_changed(True)
        self.assertTrue(self.desk.courier_wait.isActive())
        self.desk.courier_wait.timeout.emit()
        self.assertIsNone(self.desk.net.active)
        self.assertTrue(home.isVisible())
        self.assertEqual(home.mode, "walk")

    def test_departed_visitor_restores_a_sender_hidden_after_early_pickup(self):
        home = self.desk.home
        link = self.courier_link()
        self.desk.net.active = link
        self.desk.away_changed(True)
        self.desk.net.receive(link, dict(type="courier-return", delivery=link.offer["delivery"], direction=-1))
        self.assertEqual(home.mode, "portal-enter")
        home.hide()
        home.timer.stop()
        link.close()
        self.assertIsNone(self.desk.net.active)
        self.assertTrue(home.isVisible())
        self.assertTrue(home.timer.isActive())
        for _ in range(250):
            if not home.portal:
                break
            home.advance_portal(.04)
        self.assertEqual(home.mode, "walk")
        self.assertFalse(home.body_region.isEmpty())
