"""Head-label preferences and ownership cues on the real transparent frames."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRect, QSettings
from PySide6.QtWidgets import QApplication

from deskpet.desktop.head_badge import ARROW_WIDTH
from deskpet.desktop.quick_display import PetFrameDisplay
from deskpet.desktop.screen_edges import UP
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


class HeadBadgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = QSettings(str(root / "profile.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.home = Amiya()
        self.home.timer.stop()
        self.desk = RoamingDesktop(self.home, identity_directory=root / "identity")
        self.addCleanup(self.desk.close)
        self.friend = Amiya(owner="好友")
        self.local = Amiya(owner="阿米娅")
        self.local.local_guest = True
        self.desk.guests["friend"] = self.friend
        self.addCleanup(self.desk.dispose_pet, self.friend)
        self.desk.local_guests[self.local] = float("inf")
        for visitor in self.desk.visitor_pets:
            visitor.desktop = self.desk
            visitor.timer.stop()
            visitor.redraw()

    def assert_color(self, color, expected):
        channels = {"red": color.red(), "green": color.green(), "blue": color.blue()}
        self.assertGreater(color.alpha(), 225)
        dominant = channels.pop(expected)
        self.assertGreater(dominant, max(channels.values()))

    def assert_arrow(self, pet, expected):
        rect = pet.arrow_rect
        self.assertEqual(rect.width(), ARROW_WIDTH)
        center = rect.center()
        color = pet.frame.pixelColor(center * pet.frame.devicePixelRatio())
        self.assert_color(color, expected)
        self.assertFalse(pet.input_region.contains(center))
        if pet.name_rect.isEmpty():
            self.assertEqual(rect, pet.badge_rect)
        else:
            self.assertLess(rect.bottom(), pet.name_rect.top())
            self.assertLessEqual(abs(center.x()-pet.name_rect.center().x()), 1)
            self.assertEqual(rect.united(pet.name_rect), pet.badge_rect)

    def test_settings_switch_preserves_identity_and_clears_hidden_names(self):
        switch = self.home.show_settings().head_labels
        self.assertTrue(switch.isChecked())
        self.assert_arrow(self.home, "blue")
        self.assert_arrow(self.friend, "green")
        self.assertTrue(self.local.arrow_rect.isEmpty())
        self.assertEqual(self.local.name_rect, self.local.badge_rect)
        old_bottom = self.friend.name_rect.bottom()
        for guest in (self.friend, self.local):
            self.assertFalse(guest.name_rect.isEmpty())
            self.assertTrue(guest.input_contains(guest.name_rect.center()))
        old_name = self.local.name_rect.center()
        switch.click()
        self.assert_arrow(self.home, "blue")
        self.assert_arrow(self.friend, "green")
        self.assertTrue(self.friend.name_rect.isEmpty())
        self.assertEqual(self.friend.arrow_rect.bottom(), old_bottom)
        self.assertTrue(self.local.badge_rect.isEmpty())
        self.assertFalse(self.local.input_contains(old_name))
        self.assertEqual(self.local.frame.pixelColor(old_name * self.local.frame.devicePixelRatio()).alpha(), 0)
        self.desk.rename_guest("friend", "新名字")
        self.assertEqual(self.friend.owner, "新名字")
        self.assertTrue(self.friend.name_rect.isEmpty())
        restarted = Amiya(owner="新访客")
        self.addCleanup(self.desk.dispose_pet, restarted)
        self.assertFalse(restarted.show_head_labels)
        self.assert_arrow(restarted, "green")
        switch.click()
        self.assertFalse(self.friend.name_rect.isEmpty())
        self.assertFalse(self.local.name_rect.isEmpty())

    def test_red_target_replaces_guest_arrow_and_survives_hidden_names(self):
        for guest in (self.friend, self.local):
            with self.subTest(guest=guest.owner):
                before = guest.frame.copy()
                name_rect = guest.name_rect
                guest.control_target = True
                guest.redraw()
                self.assert_arrow(guest, "red")
                self.assertEqual(guest.name_rect, name_rect)
                self.assertTrue(guest.input_contains(guest.name_rect.center()))
                self.home.set_show_head_labels(False)
                self.assertTrue(guest.name_rect.isEmpty())
                self.assert_arrow(guest, "red")
                center = guest.badge_rect.center() * guest.frame.devicePixelRatio()
                guest.control_target = False
                guest.redraw()
                if guest.local_guest:
                    self.assertTrue(guest.badge_rect.isEmpty())
                    self.assertEqual(guest.frame.pixelColor(center).alpha(), 0)
                else:
                    self.assert_arrow(guest, "green")
                self.home.set_show_head_labels(True)
                self.assertEqual(guest.frame, before)

    def test_gpu_badge_texture_changes_when_only_target_status_changes(self):
        display = SimpleNamespace(widget=self.friend, window=Mock(), badge_item=Mock(), _badge_key=None)
        display.window.devicePixelRatio.return_value = 1.
        rect = self.friend.badge_rect
        for target, expected in ((False, "green"), (True, "red"), (False, "green")):
            self.friend.control_target = target
            PetFrameDisplay._present_badge(display, rect)
            image, = display.badge_item.submit.call_args.args
            self.assert_color(image.pixelColor(self.friend.arrow_rect.center()-rect.topLeft()), expected)
            self.assertGreater(image.pixelColor(self.friend.name_rect.center()-rect.topLeft()).alpha(), 200)
        self.assertEqual(display.badge_item.submit.call_count, 3)

    def test_three_gpu_arrows_move_on_mesh_frames_without_repainting_the_mask(self):
        self.local.control_target = True
        for pet, kind in ((self.home, "home"), (self.friend, "friend"), (self.local, "target")):
            gpu = Mock(available=True, supports_mesh=True)
            with self.subTest(kind=kind), patch.object(pet, "gpu_display", gpu):
                pet.redraw()
                self.assertEqual(pet.badge_arrow, kind)
                old_frame = pet.frame.cacheKey()
                old_rect = pet.badge_rect
                first = gpu.present.call_args.kwargs["badge"]
                start = first.topLeft() + QPointF(pet.pos())
                pet.root.setX(pet.root.x()+.25)
                pet.root.setY(pet.root.y()-4.)
                pet.rig.draw_mesh()
                pet.redraw(reuse_input=True)
                current = gpu.present.call_args.kwargs["badge"]
                self.assertTrue(pet.rig.mesh_only)
                self.assertEqual(pet.frame.cacheKey(), old_frame)
                self.assertEqual(pet.badge_rect, old_rect)
                end = current.topLeft() + QPointF(gpu.present.call_args.kwargs["corner"])
                self.assertAlmostEqual(end.x()-start.x(), .25, places=3)
                self.assertAlmostEqual(end.y()-start.y(), -4., places=3)
                display = SimpleNamespace(widget=pet, window=Mock(), badge_item=Mock(), _badge_key=None)
                display.window.devicePixelRatio.return_value = 2.
                for rect in (first, current):
                    PetFrameDisplay._present_badge(display, rect)
                display.badge_item.submit.assert_called_once()
                display.badge_item.setPosition.assert_called_with(current.topLeft())

    def test_silverash_wings_do_not_move_the_walking_badge(self):
        for owner, size, facing in (("", 100, 1), ("好友", 80, -1), ("凛御银灰", 60, 1)):
            with self.subTest(owner=owner, size=size):
                pet = Amiya(role="凛御银灰", owner=owner, size=size)
                self.addCleanup(self.desk.dispose_pet, pet)
                pet.timer.stop()
                pet.facing = facing
                area = pet.display.availableGeometry()
                pet.root.setX(area.center().x())
                pet.align_to_surface(area, pet.ground_offset())
                tips, tops = [], []
                for phase in (0., .08, .125, .25, .333, .5, .75, .915):
                    pet.rig.set_walk_phase(phase)
                    pet.rig.step(0., 0, 0., 0.)
                    pet.redraw()
                    tips.append(pet.body_region.boundingRect().top())
                    tops.append(pet.badge_rect.top())
                    self.assertLess(pet.badge_rect.bottom(), tips[-1])
                    self.assertEqual(pet.name_rect.isEmpty(), not owner)
                self.assertGreater(max(tips)-min(tips), 10)
                self.assertEqual(len(set(tops)), 1)

    def test_silverash_mesh_refresh_keeps_the_same_badge_anchor(self):
        pet = self.gpu_walker()
        pet.switch_role("凛御银灰")
        pet.redraw()
        old = pet.gpu_display.present.call_args.kwargs["badge"]
        pet.rig.set_walk_phase(.08)
        pet.rig.step(0., 0, 0., 0., redraw=False)
        pet.rig.draw_mesh()
        pet.redraw(reuse_input=True)
        self.assertTrue(pet.rig.mesh_only)
        self.assertEqual(pet.gpu_display.present.call_args.kwargs["badge"].top(), old.top())
        pet.redraw()
        self.assertEqual(pet.gpu_display.present.call_args.kwargs["badge"].top(), old.top())

    def test_silverash_edge_crossing_keeps_the_walking_anchor_on_floor_and_ceiling(self):
        pet = self.friend
        pet.switch_role("凛御银灰")
        area = pet.display.availableGeometry()
        for surface in (pet.surface, UP):
            pet.surface = surface
            pet.root.setX(area.center().x())
            pet.align_to_surface(area, pet.ground_offset())
            pet.mode = "walk"
            pet.redraw()
            y = pet.badge_rect.top() + pet.y()
            for mode in ("enter", "cross", "exit"):
                with self.subTest(surface=surface, mode=mode):
                    pet.mode = mode
                    for phase in (0., .08, .25):
                        pet.rig.set_walk_phase(phase)
                        pet.rig.step(0., 0, 0., 0.)
                        pet.redraw()
                        self.assertEqual(pet.badge_rect.top() + pet.y(), y)

    def gpu_walker(self):
        pet = self.home
        # The default offscreen desktop can be narrower than one pet at high DPI.
        area = QRect(0, 0, 1440, 900)
        self.enterContext(patch.object(pet.display, "availableGeometry", return_value=area))
        gpu = Mock(available=True, supports_mesh=True, draws_mesh=True)
        self.enterContext(patch.object(pet, "gpu_display", gpu))
        pet.root.setX(area.center().x())
        pet.align_to_surface(area, pet.ground_offset())
        pet.redraw()
        return pet

    def test_gpu_walk_never_batches_visible_steps_across_mask_refreshes(self):
        pet = self.gpu_walker()
        previous = pet.pos()
        for direction in (1, -1):
            for step in range(1, 41):
                with self.subTest(direction=direction, step=step):
                    window, key = pet.pos(), pet.frame.cacheKey()
                    pet.root.setX(pet.root.x()+direction*.75)
                    reuse = step % 5 != 0
                    if reuse:
                        pet.rig.draw_mesh()
                    pet.redraw(reuse_input=reuse)
                    submission = pet.gpu_display.present.call_args.kwargs
                    corner = submission.get("corner", pet.pos())
                    # A native move can show the preceding frame for one refresh.
                    # Its displacement must never include several earlier steps.
                    self.assertIn(direction*(corner.x()-previous.x()), (0, 1))
                    self.assertEqual(submission["pose"].map(QPointF()) + QPointF(corner), pet.root)
                    self.assertAlmostEqual(submission["badge"].center().x() + corner.x(), pet.root.x())
                    self.assertEqual(pet.origin + QPointF(pet.pos()), pet.root)
                    if reuse:
                        self.assertEqual(pet.pos(), window)
                        self.assertEqual(pet.frame.cacheKey(), key)
                    else:
                        self.assertEqual(pet.pos(), corner)
                    previous = corner

    def test_gpu_walk_refreshes_the_hit_shape_at_the_new_position(self):
        pet = self.gpu_walker()
        window, body = pet.pos(), pet.body_region
        self.assertFalse(body.isEmpty())
        pet.root.setX(pet.root.x()+6.)
        pet.redraw()
        self.assertEqual(pet.x(), window.x()+6)
        self.assertEqual(pet.body_region, body)
        self.assertFalse(pet.input_contains(pet.arrow_rect.center()))

    def test_gpu_walk_updates_input_when_mesh_reuse_falls_back_to_a_full_frame(self):
        pet = self.gpu_walker()
        previous = pet.pos()
        pet.root.setX(pet.root.x()+3.)
        pet.rig.draw_mesh()
        pet.redraw(reuse_input=True)
        self.assertEqual(pet.pos(), previous)
        pet.rig.draw()
        pet.redraw(reuse_input=True)
        self.assertEqual(pet.x(), previous.x()+3)
        self.assertEqual(pet.origin + QPointF(pet.pos()), pet.root)

    def test_stacked_badge_fits_near_top_and_on_ceiling(self):
        pet = self.friend
        area = pet.display.availableGeometry()
        pet.owner = "很长的名字"*6
        pet.root.setY(pet.root.y()-(pet.y()+pet.body_region.boundingRect().top()-area.top()-8))
        pet.root.setX(area.left()+40)
        for surface in (pet.surface, UP):
            with self.subTest(surface=surface):
                pet.surface = surface
                if surface == UP:
                    pet.align_to_surface(area, pet.ground_offset())
                pet.redraw()
                self.assert_arrow(pet, "green")
                self.assertTrue(pet.badge_below)
                self.assertGreater(pet.arrow_rect.top(), pet.body_region.boundingRect().bottom())
                self.assertTrue(area.contains(pet.badge_rect.translated(pet.pos())))
                self.assertTrue(pet.input_contains(pet.name_rect.center()))

    def test_crossing_preserves_independent_arrow_and_label_rows(self):
        self.local.control_target = True
        for guest, color in ((self.friend, "green"), (self.local, "red")):
            guest.start_exit(1)
            guest.timer.stop()
            self.assert_arrow(guest, color)
            self.assertTrue(guest.input_contains(guest.name_rect.center()))

    def test_pin_countdown_avoids_the_stacked_badge_and_body_near_top(self):
        pet = self.friend
        pet.mode = "held"
        pet.pin_hold.progress = .5
        area = pet.display.availableGeometry()
        for gap in (5, 55):
            with self.subTest(gap=gap):
                pet.root.setY(pet.root.y()-(pet.y()+pet.body_region.boundingRect().top()-area.top()-gap))
                pet.redraw()
                visible = area.translated(-pet.pos()).intersected(pet.rect())
                timer = pet.pin_countdown_rect(visible)
                self.assertTrue(visible.contains(timer))
                self.assertFalse(timer.intersects(pet.badge_rect))
                self.assertFalse(timer.intersects(pet.body_region.boundingRect()))

    def test_departures_preserve_markers_and_guest_input_without_labels(self):
        self.home.set_show_head_labels(False)
        for pet in (self.home, self.friend, self.local):
            pet.start_exit(1)
            pet.timer.stop()
        self.assert_arrow(self.home, "blue")
        self.assert_arrow(self.friend, "green")
        self.assertTrue(self.local.badge_rect.isEmpty())
        self.assertFalse(self.local.input_region.isEmpty())
        self.assertFalse(self.friend.input_region.isEmpty())
