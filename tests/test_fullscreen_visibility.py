"""Fullscreen transitions and the single desktop surface for occupied seats."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya, visible_region


class FullscreenVisibilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = QSettings(str(self.folder/"prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))
        self.screens = self.enterContext(patch("deskpet.network.roaming_ui.fullscreen_screens", return_value=()))
        self.home = Amiya("阿米娅", size=80)
        self.desk = RoamingDesktop(self.home, identity_directory=self.folder)
        self.addCleanup(self.desk.close)
        self.home.timer.stop()
        self.home.show()
        self.screen = self.home.display
        self.area = self.screen.availableGeometry()

    def guest(self, role="万顷"):
        guest = Amiya(role, owner=role, size=80)
        guest.timer.stop()
        guest.desktop = self.desk
        guest.local_guest = True
        self.desk.local_guests[guest] = float("inf")
        guest.show()
        return guest

    def sit(self, pet, bench=None):
        pet.start_rest(bench)
        pet.advance_rest(.30, self.area)
        pet.redraw()
        self.assertEqual(pet.mode, "rest")

    def test_bench_includes_both_sprites_without_cutouts_from_passing_windows(self):
        guest = self.guest()
        self.sit(self.home)
        self.sit(guest, self.home.bench)
        layer = self.home.background_layer
        self.assertTrue(layer.isVisible() and layer.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(guest.background_layer is None or guest.background_layer.isHidden())
        image = layer.composed_frame()
        visible = visible_region(image, layer.size()).translated(layer.pos())
        # Neither head could appear in the old furniture-only window.
        top = self.home.bench.rect.toAlignedRect().top()
        for pet in (self.home, guest):
            body = pet.body_region.translated(pet.pos())
            head = body.boundingRect()
            head.setBottom(top-10)
            self.assertGreater((visible & body & head).boundingRect().height(), 40)
        walker = self.guest("缄默德克萨斯")
        walker.root.setX(self.home.root.x())
        walker.redraw()
        self.assertEqual(image, layer.composed_frame())
        self.home.hide()
        self.assertFalse(layer.isVisible())
        self.assertTrue(guest.background_layer.isVisible())
        self.home.show()
        self.assertTrue(layer.isVisible())
        self.assertFalse(guest.background_layer.isVisible())

    def test_switch_hides_shared_bench_and_restores_sitters_on_their_screen_only(self):
        guest, other = self.guest(), self.guest("缄默德克萨斯")
        other.display = object()
        self.sit(self.home)
        self.sit(guest, self.home.bench)
        self.screens.return_value = (self.screen,)
        toggle = self.home.show_settings().fullscreen
        self.assertTrue(toggle.isChecked())
        toggle.click()
        self.assertFalse(self.settings.value("showInFullscreen", True, type=bool))
        self.assertTrue(self.home.settings_dialog.isVisible())
        self.assertTrue(other.isVisible())
        for pet in (self.home, guest):
            self.assertTrue(pet.isHidden() and pet.fullscreen_hidden)
            pet.tick()
            pet.redraw()
            self.assertTrue(pet.background_layer is None or pet.background_layer.isHidden())
        self.screens.return_value = ()
        self.desk.refresh_fullscreen()
        self.assertTrue(self.home.isVisible() and guest.isVisible())
        self.assertIs(self.home.bench, guest.bench)
        self.assertTrue(self.home.background_layer.isVisible())
        self.screens.return_value = (self.screen,)
        self.desk.refresh_fullscreen()
        toggle.click()
        self.assertTrue(self.home.isVisible() and self.home.background_layer.isVisible())
        self.assertTrue(self.settings.value("showInFullscreen", False, type=bool))

    def test_startup_arrivals_and_real_departures_do_not_flash_or_resurrect(self):
        self.settings.setValue("showInFullscreen", False)
        self.screens.return_value = (self.screen,)
        home = Amiya("阿米娅", size=60)
        desk = RoamingDesktop(home, identity_directory=self.folder/"second")
        self.addCleanup(desk.close)
        home.timer.stop()
        home.show()
        self.assertTrue(home.isHidden() and home.fullscreen_hidden)
        home.reveal_on_desktop()
        self.assertTrue(home.isHidden())
        self.desk.set_show_in_fullscreen(False)
        guest = self.guest()
        self.assertTrue(guest.isHidden() and guest.fullscreen_hidden)
        self.desk.end_local_visit(guest)
        home.hide()
        self.screens.return_value = ()
        desk.refresh_fullscreen()
        self.desk.refresh_fullscreen()
        self.assertTrue(home.isHidden())
        self.assertTrue(self.home.isVisible())
        self.assertFalse(self.desk.local_guests)

    def test_control_overlays_close_and_hidden_pet_does_not_keep_walking(self):
        self.assertTrue(self.home.control.start())
        hint, guide = self.home.control.hint, self.home.control.guide
        self.screens.return_value = (self.screen,)
        self.desk.set_show_in_fullscreen(False)
        self.assertFalse(self.home.control.active)
        self.assertTrue(hint.isHidden() and guide.isHidden())
        x = self.home.root.x()
        for _ in range(6):
            self.home.last_time -= .04
            self.home.tick()
        self.assertEqual(self.home.root.x(), x)
        self.desk.set_show_in_fullscreen(True)
        self.assertTrue(self.home.isVisible())
        self.assertFalse(self.home.control.active)

    def test_windows_reasserts_the_visible_group_once_on_fullscreen_entry(self):
        self.sit(self.home)
        self.screens.return_value = (self.screen,)
        with (patch.object(QApplication, "platformName", return_value="windows"),
              patch("deskpet.desktop.depth_order._win_order") as order):
            self.desk.refresh_fullscreen()
            self.assertEqual([call.args for call in order.call_args_list],
                             [(int(w.winId()), 0) for w in (self.home, self.home.background_layer)])
            order.reset_mock()
            self.desk.refresh_fullscreen()
            order.assert_not_called()
            self.desk.set_show_in_fullscreen(False)
            self.assertTrue(self.home.background_layer.isHidden())
            order.assert_not_called()

    def test_visit_accepted_while_hidden_only_restores_on_return(self):
        self.screens.return_value = (self.screen,)
        self.desk.set_show_in_fullscreen(False)
        with patch.object(self.desk.net, "active", SimpleNamespace(offer={"direction": 1})):
            self.desk.away_changed(True)
            self.screens.return_value = ()
            self.desk.refresh_fullscreen()
            self.assertTrue(self.home.isHidden())
            self.assertFalse(self.home.fullscreen_hidden)
        self.desk.away_changed(False)
        self.assertTrue(self.home.isVisible())
