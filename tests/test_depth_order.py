"""Exercise control-mode window stacking and the furniture alpha mask."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.desktop.background import BackgroundLayer
from deskpet.desktop.depth_order import DepthOrder, raise_on_fullscreen


class DepthOrderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        widget = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        widget.setAttribute(Qt.WA_ShowWithoutActivating)
        widget.setGeometry(40, 40, 24, 24)
        widget.show()
        self.addCleanup(widget.close)
        return widget

    def actor(self):
        view = self.window()
        view.mode = "walk"
        view.window_seat = view.gpu_display = view.background_layer = view.edge_view = None
        view.host_layer = SimpleNamespace(host=0)
        view.control = SimpleNamespace(active=False, depth=0)
        view.display = self.app.primaryScreen()
        view.desktop = self.desk
        return view

    def setUp(self):
        files = SimpleNamespace(fallen_packets={}, parcels=[])
        self.desk = SimpleNamespace(files=files, leaving=set(), pair_contact=None)
        self.home = self.desk.home = self.actor()
        self.guest = self.actor()
        self.desk.visitor_pets = [self.guest]
        self.control = self.home.control
        self.control.active = True
        self.control.guide, self.control.hint = self.window(), self.window()
        self.order = DepthOrder()

    def pair(self, *members, front, arm=None):
        for pet in members:
            pet.mode = "pair"
        self.desk.pair_contact = SimpleNamespace(pets=members, front_index=front, overlay=arm,
                                                 screen=members[0].display)
        return self.desk.pair_contact

    def test_native_owner_and_gpu_cross_the_floor_together_without_per_frame_raises(self):
        home, guest = self.home, self.guest
        canvas = self.window()
        home.gpu_display = SimpleNamespace(available=True, window=canvas)
        chair = guest.background_layer = self.window()
        packet = self.desk.files.fallen_packets[guest] = self.window()
        shelf = self.window()
        shelf.dragging = False
        item = SimpleNamespace(shelf=shelf, layer=SimpleNamespace(host=0))
        self.desk.files.parcels.append(item)
        with (patch.object(QApplication, "platformName", return_value="windows"),
              patch("deskpet.desktop.depth_order._win_order") as native):
            def check(*windows):
                self.order.sync(home)
                self.assertEqual([call.args for call in native.call_args_list],
                                 [(int(w.winId()), 0) for w in windows])
                native.reset_mock()

            guide, hint = self.control.guide, self.control.hint
            check(guide, guest, chair, packet, home, canvas, shelf, hint)
            self.control.depth = 1
            check(guide, home, canvas, guest, chair, packet, shelf, hint)
            self.control.depth = 270
            home.move(120, 150)
            check()
            guest.host_layer.host = item.layer.host = 123
            check(guide, home, canvas, packet, hint)
            canvas.hide()
            check(guide, home, packet, hint)
            self.order.clear()
            check(guide, home, packet, hint)

    def test_gesture_orders_crossing_views_but_interactions_retain_their_own_order(self):
        home, guest = self.home, self.guest
        home.mode = "gesture"
        self.control.depth = 80
        edge = guest.edge_view = self.actor()
        other = self.actor()
        other.move(100000, 100000)
        self.desk.leaving.add(other)
        raised = []
        with (patch.object(QApplication, "platformName", return_value="xcb"),
              patch.object(QWidget, "raise_", lambda widget: raised.append(widget))):
            self.order.sync(home)
            self.assertEqual(raised, [self.control.guide, home, guest, edge, self.control.hint])
            raised.clear()
            home.mode = "pair"
            edge.hide()
            self.order.sync(home)
            self.assertFalse(raised)
            home.mode = "hover"
            self.control.depth = 0
            self.order.sync(home)
            self.assertEqual(raised, [self.control.guide, guest, home, self.control.hint])

    def test_carrier_passenger_and_arm_cross_the_front_plane_together(self):
        home, guest = self.home, self.guest
        other = self.actor()
        arm = self.window()
        self.desk.visitor_pets.append(other)
        self.pair(home, guest, front=1, arm=arm)
        raised = []
        with (patch.object(QApplication, "platformName", return_value="xcb"),
              patch.object(QWidget, "raise_", lambda widget: raised.append(widget))):
            self.order.sync(home)
            self.assertEqual(raised, [self.control.guide, other, home, guest, arm, self.control.hint])
            raised.clear()
            self.control.depth = guest.control.depth = 50.
            self.order.sync(home)
            self.assertEqual(raised, [self.control.guide, home, guest, arm, other, self.control.hint])

    def test_automatic_pair_orders_only_its_members_and_new_visible_contact_tiles(self):
        home, guest = self.home, self.guest
        self.control.active = False
        pair = self.pair(guest, home, front=0)
        canvases = [self.window(), self.window()]
        for pet, canvas in zip((home, guest), canvases):
            pet.gpu_display = SimpleNamespace(available=True, window=canvas)
        with (patch.object(QApplication, "platformName", return_value="windows"),
              patch("deskpet.desktop.depth_order._win_order") as native):
            def check(*windows):
                self.order.sync(home)
                self.assertEqual([call.args for call in native.call_args_list],
                                 [(int(w.winId()), 0) for w in windows])
                native.reset_mock()

            check(home, canvases[0], guest, canvases[1])
            home.move(75, 75)
            check()
            pair.overlay = self.window()
            check(home, canvases[0], guest, canvases[1], pair.overlay)
            pair.overlay.hide()
            check(home, canvases[0], guest, canvases[1])
            pair.front_index = 1
            check(guest, canvases[1], home, canvases[0])
            check()

    def test_fullscreen_and_control_keep_the_same_pair_order_regardless_of_initiator(self):
        home, guest = self.home, self.guest
        hint, guide = self.control.hint, self.control.guide
        other = self.actor()
        self.desk.visitor_pets.append(other)
        arm = self.window()
        with (patch.object(QApplication, "platformName", return_value="windows"),
              patch("deskpet.desktop.depth_order._win_order") as native):
            def check(*windows):
                expected = [(int(w.winId()), 0) for w in (guide, *windows, hint)]
                self.order.clear()
                self.order.sync(home)
                self.assertEqual([call.args for call in native.call_args_list], expected)
                native.reset_mock()
                raise_on_fullscreen(home, (home.display,))
                self.assertEqual([call.args for call in native.call_args_list], expected)
                native.reset_mock()

            self.pair(home, guest, front=1, arm=arm)
            check(other, home, guest, arm)
            self.pair(guest, home, front=1)
            check(other, guest, home)
            home.mode = "hover"
            self.pair(guest, other, front=0, arm=arm)
            check(other, guest, arm, home)
            self.pair(home, front=0)
            check(guest, other, home)

    def test_guests_on_another_monitor_keep_their_own_contact_order(self):
        partner = self.actor()
        self.desk.visitor_pets.append(partner)
        second = SimpleNamespace(availableGeometry=lambda: QRect(3000, 0, 800, 600))
        arm = self.window()
        for guest in (self.guest, partner):
            guest.display = second
            guest.move(3050, 80)
        arm.move(3050, 80)
        self.pair(self.guest, partner, front=0, arm=arm)
        raised = []
        with (patch.object(QApplication, "platformName", return_value="xcb"),
              patch.object(QWidget, "raise_", lambda widget: raised.append(widget))):
            self.order.sync(self.home)
            self.assertEqual(raised, [self.control.guide, partner, self.guest, arm, self.home, self.control.hint])
            raised.clear()
            self.control.active = False
            self.order.sync(self.home)
            self.assertEqual(raised, [partner, self.guest, arm])

    def test_foreground_bench_covers_distant_pet_but_never_its_sitter(self):
        home, guest = self.home, self.guest
        layer = BackgroundLayer(guest, guest.windowFlags())
        layer.setGeometry(guest.geometry())
        self.addCleanup(layer.close)
        layer.source = QImage(guest.size(), QImage.Format_ARGB32_Premultiplied)
        layer.source.fill(Qt.red)
        for actor, x in ((home, 6), (guest, 15)):
            actor.frame = layer.source.copy()
            actor.frame.fill(Qt.transparent)
            actor.frame.setPixelColor(x, 12, Qt.white)
            actor._painted_bounds = QRect(x, 12, 1, 1)
        for active, distance, alpha in ((True, 0, 0), (True, 90, 255), (False, 90, 0)):
            self.control.active, self.control.depth = active, distance
            image = layer.composed_frame()
            self.assertEqual(image.pixelColor(6, 12).alpha(), alpha)
            self.assertEqual(image.pixelColor(15, 12).alpha(), 0)
