"""Exercise the keyboard guide through Qt, actual pets, and the interaction engine."""
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, Qt
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from deskpet.desktop.screen_edges import LEFT
from deskpet.network.roaming_ui import RoamingDesktop
from deskpet.rooms import scene, store
from pet import Amiya


class ManualControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store, "data_directory", return_value=folder / "rooms"))
        settings = QSettings(str(folder / "prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=settings))
        self.home = Amiya("阿米娅", size=60)
        self.desk = RoamingDesktop(self.home, identity_directory=folder / "identity")
        self.addCleanup(self.desk.close)
        self.home._window_seating_enabled = False
        self.home.timer.stop()
        self.home.show()
        self.app.processEvents()
        self.control = self.home.control

    def guest(self, dx=90, *, local=True, role="阿米娅"):
        guest = Amiya(role, size=60, owner="访客")
        guest.desktop = self.desk
        guest.local_guest = local
        if local:
            self.desk.local_guests[guest] = float("inf")
        else:
            self.desk.guests["friend"] = guest
            self.addCleanup(self.desk.dispose_pet, guest)
        guest.timer.stop()
        guest.root.setX(self.home.root.x()+dx)
        guest.redraw()
        guest.show()
        self.app.processEvents()
        return guest

    def enter(self):
        point = self.home.body_region.boundingRect().center()
        QTest.mouseClick(self.home, Qt.LeftButton, pos=point)
        self.assertEqual(self.home.mode, "fall")
        QTest.mouseDClick(self.home, Qt.LeftButton, pos=point)
        self.app.processEvents()
        self.assertTrue(self.control.active)
        self.assertTrue(self.control.hint.isVisible())
        self.assertTrue(self.control.guide.isVisible())
        self.assertIs(self.app.focusWidget(), self.control.hint)
        self.assertFalse(self.home.captures_pointer())

    def frames(self, count=1):
        for _ in range(count):
            self.home.last_time -= .04
            self.home.tick()
            self.desk.advance_policy()

    def test_only_home_body_can_toggle_and_escape_returns_to_walk(self):
        for guest in (self.guest(), self.guest(-100, local=False)):
            point = guest.body_region.boundingRect().center()
            QTest.mouseDClick(guest, Qt.LeftButton, pos=point)
            QTest.mouseRelease(guest, Qt.LeftButton, pos=point)
            self.assertFalse(guest.control.active)
        QTest.mouseDClick(self.home, Qt.LeftButton, pos=self.home.badge_rect.center())
        self.assertFalse(self.control.active)
        self.enter()
        self.frames(24)
        self.assertFalse(any(button.isVisible() for button in self.home.buttons))
        QTest.mouseDClick(self.home, Qt.LeftButton, pos=self.home.body_region.boundingRect().center())
        self.assertFalse(self.control.active)
        self.enter()
        QTest.keyClick(self.control.hint, Qt.Key_Escape)
        self.assertFalse(self.control.active)
        self.assertIsNone(self.control.hint)
        self.assertEqual(self.home.mode, "walk")
        self.assertTrue(self.home.windowFlags() & Qt.WindowDoesNotAcceptFocus)

    def select_empty_room(self):
        image = QImage(1200, 440, QImage.Format_RGBA8888)
        image.fill(Qt.transparent)
        frame = scene.Frame(image, bytearray([255])*(1200*440), bytearray(1200*440*2), 402.)
        render = self.enterContext(patch.object(scene, "render", return_value=frame))
        store.select({"theme": "furni_set_s1_01", "items": []})
        return render

    def test_saved_view_renders_once_and_unknown_view_uses_default(self):
        render = self.select_empty_room()
        for saved, index in ((scene.VIEWS[3][0], 3), ("过期视角", 0)):
            self.home.settings.setValue("room/view", saved)
            render.reset_mock()
            self.assertTrue(self.control.start())
            name, far, span = scene.VIEWS[index]
            render.assert_called_once()
            self.assertEqual(render.call_args.kwargs, dict(frame=False, far_scale=far, span=span))
            self.assertEqual(self.control.room.camera.projection, dict(far_scale=far, span=span))
            self.assertEqual(self.control.hint.room_view, name)
            self.control.stop()

    def test_external_stop_while_panned_restores_the_walk_position(self):
        self.select_empty_room()
        c, pet = self.control, self.home
        self.enter()
        c.room.camera.u = .08
        c._move(0.)
        expected = pet.root.x()
        c.edit_room()
        ed = c.editor
        # Fit a narrow editor, then pan to the opposite end of the room.
        area = QRect(c.area.left(), c.area.top(), 390, 750)
        ed.arrange(area, area.bottom()-6)
        ed._place(ed.maximum, area.right()+1-ed.maximum)
        self.assertLess(pet.root.x(), area.left())
        c.stop()
        self.assertIsNone(c.editor)
        self.assertIsNone(c.room)
        self.assertAlmostEqual(pet.root.x(), expected)
        self.assertFalse(pet.body_region.isEmpty())
        self.assertEqual(pet.mode, "walk")

    def test_selected_room_tracks_solo_and_pair_until_exit(self):
        render = self.select_empty_room()
        guest = self.guest()
        self.enter()
        control, hint = self.control, self.control.hint
        camera = control.room.camera
        self.assertIs(control.room, control.guide.room)
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(12)
        QTest.keyRelease(hint, Qt.Key_W)
        if control.area.width() < camera.rest_width:
            self.assertLess(camera.zoom, 1.)
        fraction = control.depth/control.span
        self.frames(50)
        self.assertAlmostEqual(control.depth/control.span, fraction)
        self.assertEqual(camera.zoom, 1.)
        QTest.keyPress(hint, Qt.Key_S)
        self.frames(18)
        QTest.keyRelease(hint, Qt.Key_S)
        self.assertEqual(control.depth, 0.)
        QTest.keyClick(hint, Qt.Key_7)
        self.frames(100)
        self.assertIs(guest.control.room, control.room)
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(10)
        QTest.keyRelease(hint, Qt.Key_W)
        self.assertGreater(control.depth, 0.)
        self.assertAlmostEqual(guest.control.scale, control.scale)
        self.assertAlmostEqual(guest.control.span, control.span)
        QTest.keyClick(hint, Qt.Key_Escape)
        self.assertIsNone(guest.control.room)
        self.assertIsNone(control.room)
        self.assertFalse(control.active)
        self.assertEqual(control.scale, 1.)
        render.assert_called_once()

    def enter_furnished_room(self):
        from deskpet.rooms import surfaces
        image = QImage(1200, 440, QImage.Format_RGBA8888)
        image.fill(Qt.transparent)
        frame = scene.Frame(image, bytearray([255])*(1200*440), bytearray(), 402.)
        self.enterContext(patch.object(scene, "render", return_value=frame))
        tid = "furni_set_s1_01"
        store.select({"theme": tid, "items": [
            dict(pack=tid, id="bed", x=14, y=4, dir=0),
            dict(pack=tid, id="sofa", x=22, y=4, dir=2),
            dict(pack=tid, id="chair", x=9, y=4, dir=1)]})
        supports = (surfaces.Surface(0, "床", "bed", 14., 20., 4., 7., 1.25),
                    surfaces.Surface(1, "沙发", "sofa", 22., 28., 4., 7., 1.4),
                    surfaces.Surface(2, "椅子", "chair", 9., 11., 4., 6., 1.2))
        self.enterContext(patch.object(surfaces, "build", return_value=supports))
        self.enter()
        return self.control.furniture

    def test_room_stops_at_a_table_then_jumps_and_routes_back_around_it(self):
        from deskpet.rooms import obstacles
        from deskpet.rooms.navigation import RADIUS
        block = obstacles.Block(0, 14., 20., 4., 7., 1.25)
        self.enterContext(patch.object(obstacles, "build", return_value=(block,)))
        m = self.enter_furnished_room()
        c = self.control
        def walk(key, count):
            QTest.keyPress(c.hint, key)
            for _ in range(count):
                c.advance(.025)
            QTest.keyRelease(c.hint, key)
        walk(Qt.Key_W, 50)
        self.assertAlmostEqual(m.position[1], 7.+RADIUS)
        self.assertEqual(m.elevation, 0.)
        QTest.keyClick(c.hint, Qt.Key_P)
        walk(Qt.Key_Up, 8)
        self.assertAlmostEqual(m.position[1], 7.+RADIUS)
        QTest.keyClick(c.hint, Qt.Key_Space)
        walk(Qt.Key_W, 17)
        for _ in range(24):
            c.advance(.025)
        self.assertEqual(m.elevation, block.height)
        walk(Qt.Key_W, 27)
        for _ in range(18):
            c.advance(.025)
        self.assertLess(m.position[1], 4.)
        self.assertEqual(m.elevation, 0.)
        QTest.keyClick(c.hint, Qt.Key_4)
        self.assertIsNotNone(c.pending)
        for _ in range(140):
            c.advance(.025)
            self.assertTrue(m.plan.clear(*m.position))
            if not c.pending:
                break
        self.assertEqual(self.home.mode, "flip")
        self.assertEqual(c.depth, 0.)

    def test_room_size_and_projection_keep_world_coordinates_and_desktop_preference(self):
        from deskpet.rooms.interaction import STANDING_HEIGHT
        home, control = self.home, self.control
        old_height = home.rig.standing_height
        furniture = self.enter_furnished_room()
        self.assertEqual(home.size_percent, 60)
        self.assertAlmostEqual(home.rig.standing_height, furniture.unit*STANDING_HEIGHT)
        self.assertEqual(len(control.hint.paired), 5)
        self.assertEqual(len(control.hint.solo), 5)
        QTest.keyPress(control.hint, Qt.Key_W)
        for _ in range(20):
            control.advance(.04)
        QTest.keyRelease(control.hint, Qt.Key_W)
        x, z = furniture.position
        self.assertAlmostEqual(z, furniture.rows - .8*5.2)
        for name, far, span in (*scene.VIEWS[1:], scene.VIEWS[0], scene.VIEWS[1]):
            QTest.keyClick(control.hint, Qt.Key_P)
            self.assertEqual(control.hint.room_view, name)
            self.assertEqual(furniture.camera.projection, dict(far_scale=far, span=span))
            self.assertAlmostEqual(furniture.position[0], x)
            self.assertAlmostEqual(furniture.position[1], z)
            self.assertAlmostEqual(home.rig.standing_height*control.scale, furniture.unit*STANDING_HEIGHT)
        QTest.keyClick(control.hint, Qt.Key_Escape)
        self.assertAlmostEqual(home.rig.standing_height, old_height)
        self.assertEqual(home.size_percent, 60)
        self.assertTrue(control.start())
        self.assertEqual(control.hint.room_view, scene.VIEWS[1][0])
        control.stop()

    def test_room_jump_descends_onto_surface_then_steps_off(self):
        furniture = self.enter_furnished_room()
        c = self.control
        QTest.keyPress(c.hint, Qt.Key_W)
        for _ in range(9):
            c.advance(.04)
        QTest.keyClick(c.hint, Qt.Key_Space)
        for _ in range(9):
            c.advance(.04)
        self.assertIsNone(furniture.support)
        self.assertGreater(c.lift, 2.*furniture.unit)
        QTest.keyRelease(c.hint, Qt.Key_W)
        for _ in range(20):
            c.advance(.04)
        self.assertIsNone(c.jump)
        self.assertEqual(furniture.support.kind, "bed")
        self.assertAlmostEqual(c.platform_height, 1.25*furniture.unit)
        self.assertAlmostEqual(self.home.root.y()-self.home.ground_offset(), c.floor)
        QTest.keyPress(c.hint, Qt.Key_S)
        for _ in range(17):
            c.advance(.04)
        QTest.keyRelease(c.hint, Qt.Key_S)
        self.assertEqual(c.platform_height, 0.)
        self.assertIsNone(furniture.support)

    def test_room_recline_on_bed_and_sofa_wake_and_exit(self):
        old_height = self.home.rig.standing_height
        furniture = self.enter_furnished_room()
        c = self.control
        QTest.keyClick(c.hint, Qt.Key_F)
        self.assertIsNone(furniture.pose)
        furniture.set_z(6.)
        c.advance(.04)
        self.assertEqual(c.hint.furniture_action, "躺上床")
        QTest.keyClick(c.hint, Qt.Key_F)
        c.advance(.04)
        self.assertGreater(furniture.pose.elapsed, 0)
        self.assertEqual(c.hint.furniture_action, "起身")
        self.assertLess(furniture.visible_depth, furniture.fraction)
        QTest.keyClick(c.hint, Qt.Key_F)
        self.assertIsNone(furniture.pose)
        QTest.keyPress(c.hint, Qt.Key_D)
        for _ in range(38):
            c.advance(.04)
        QTest.keyRelease(c.hint, Qt.Key_D)
        self.assertEqual(c.hint.furniture_action, "躺上沙发")
        QTest.keyClick(c.hint, Qt.Key_F)
        self.assertEqual(furniture.support.kind, "sofa")
        self.assertEqual(self.home.facing, -1)
        QTest.keyClick(c.hint, Qt.Key_P)
        self.assertIsNotNone(furniture.pose)
        QTest.keyClick(c.hint, Qt.Key_D)
        self.assertIsNone(furniture.pose)
        c.advance(.04)
        QTest.keyClick(c.hint, Qt.Key_F)
        QTest.keyClick(c.hint, Qt.Key_Escape)
        self.assertIsNone(furniture.pose)
        self.assertIsNone(c.furniture)
        self.assertAlmostEqual(self.home.rig.standing_height, old_height)

    def test_sofa_sit_and_lie_down_without_creating_a_bench(self):
        furniture = self.enter_furnished_room()
        c, pet = self.control, self.home
        furniture.camera.u = 25/furniture.camera.columns
        furniture.set_z(8.)
        c.advance(.04)
        self.assertEqual((c.hint.seat_action, c.hint.furniture_action), ("坐上沙发", "躺上沙发"))
        QTest.keyClick(c.hint, Qt.Key_5)
        for _ in range(10):
            c.advance(.04)
        self.assertTrue(pet.rig.sitting)
        self.assertIsNone(pet.bench)
        self.assertEqual((c.hint.seat_action, c.hint.furniture_action), ("起身", "躺上沙发"))
        sofa = furniture.support
        self.assertEqual(sofa.kind, "sofa")
        for _ in range(2):
            QTest.keyClick(c.hint, Qt.Key_P)
            c.advance(.04)
            hip = pet.root+pet.basis().map(pet.rig.hip())
            self.assertAlmostEqual(hip.x(), furniture.camera.actor_x(furniture.fraction))
            self.assertAlmostEqual(hip.y(), c.floor-6*pet.rig.scale*c.scale)
        QTest.keyClick(c.hint, Qt.Key_F)
        self.assertFalse(pet.rig.sitting)
        self.assertEqual((c.hint.seat_action, c.hint.furniture_action), ("坐上沙发", "起身"))
        self.assertIs(furniture.support, sofa)
        QTest.keyClick(c.hint, Qt.Key_5)
        self.assertTrue(pet.rig.sitting)
        self.assertIs(furniture.support, sofa)
        QTest.keyClick(c.hint, Qt.Key_5)
        self.assertIsNone(furniture.pose)
        self.assertFalse(pet.rig.sitting)
        self.assertEqual(furniture.elevation, 0.)
        self.assertGreater(furniture.position[1], sofa.z1)
        self.assertIsNone(pet.bench)

    def test_chair_keys_movement_and_desktop_bench_fallback(self):
        furniture = self.enter_furnished_room()
        c, pet = self.control, self.home
        self.assertEqual(c.hint.seat_action, "")
        QTest.keyClick(c.hint, Qt.Key_5)
        self.assertIsNotNone(pet.bench)
        self.frames(12)
        QTest.keyClick(c.hint, Qt.Key_5)
        self.frames(14)
        self.assertIsNone(pet.bench)
        furniture.camera.u = 10/furniture.camera.columns
        furniture.set_z(6.5)
        c.advance(.04)
        for key, leave in ((Qt.Key_F, Qt.Key_5), (Qt.Key_5, Qt.Key_D), (Qt.Key_5, Qt.Key_F)):
            self.assertEqual(c.hint.furniture_action, "坐上椅子")
            QTest.keyClick(c.hint, key)
            c.advance(.04)
            self.assertEqual(furniture.support.kind, "chair")
            self.assertTrue(pet.rig.sitting)
            self.assertEqual(pet.facing, -1)
            self.assertEqual(c.hint.furniture_action, "起身")
            QTest.keyClick(c.hint, leave)
            c.advance(.04)
            self.assertIsNone(furniture.pose)
            self.assertFalse(pet.rig.sitting)
            self.assertIsNone(pet.bench)
        QTest.keyClick(c.hint, Qt.Key_5)
        QTest.keyClick(c.hint, Qt.Key_Escape)
        self.assertFalse(pet.rig.sitting)
        self.assertIsNone(c.furniture)

    def test_room_seat_temporarily_hides_a_personal_wheelchair(self):
        self.home.set_wheelchair(True)
        furniture = self.enter_furnished_room()
        c, rig = self.control, self.home.rig
        furniture.camera.u = 10/furniture.camera.columns
        furniture.set_z(6.)
        c.advance(.04)
        QTest.keyClick(c.hint, Qt.Key_5)
        c.advance(.04)
        self.assertTrue(rig.wheelchair)
        self.assertIsNone(rig.wheelchair_layout)
        QTest.keyClick(c.hint, Qt.Key_5)
        self.assertIsNotNone(rig.wheelchair_layout)
        self.assertTrue(rig.wheelchair)

    def test_movement_stops_on_release_and_stays_inside_the_desktop(self):
        self.enter()
        hint = self.control.hint
        start_x, start_y = self.home.root.x(), self.control.floor
        self.home.next_rest = 0.
        QTest.keyPress(hint, Qt.Key_Left)
        QTest.keyPress(hint, Qt.Key_Up)
        self.frames(8)
        dx, dy = start_x-self.home.root.x(), start_y-self.control.floor
        self.assertGreater(dx, 0)
        self.assertAlmostEqual(dx, dy)
        self.assertLess(math.hypot(dx, dy), 220*.04*8)
        self.assertGreater(math.hypot(dx, dy), 220*.04*8*self.control.scale)
        self.assertEqual(self.home.facing, -1)
        QTest.keyRelease(hint, Qt.Key_Up)
        QTest.keyRelease(hint, Qt.Key_Left)
        self.frames(15)
        self.assertAlmostEqual(start_x-self.home.root.x(), dx)
        self.assertAlmostEqual(start_y-self.control.floor, dy)
        QTest.keyClick(hint, Qt.Key_Right)
        self.frames()
        self.assertGreater(self.home.root.x(), start_x-dx)
        QTest.keyPress(hint, Qt.Key_Down)
        QTest.keyPress(hint, Qt.Key_Right)
        self.frames(140)
        area = self.home.display.availableGeometry()
        self.assertTrue(area.contains(self.home.body_region.boundingRect().translated(self.home.pos())))
        self.assertEqual(self.control.floor, area.bottom()-6)
        self.assertIsNone(self.home.bench)
        self.assertIsNone(self.desk.net.pending)

    def test_wasd_and_arrows_share_the_same_projected_speed_and_limits(self):
        self.enter()
        hint = self.control.hint
        base = self.control.floor
        start = self.home.root.x()
        def walk(*keys, frames=8):
            for key in keys:
                QTest.keyPress(hint, key)
            self.frames(frames)
            for key in keys:
                QTest.keyRelease(hint, key)

        walk(Qt.Key_W)
        depth = self.control.depth
        self.assertGreater(depth, 0)
        self.assertAlmostEqual(self.control.floor, base-depth)
        self.assertAlmostEqual(self.home.root.y()-self.home.ground_offset(), base-depth)
        walk(Qt.Key_Down)
        self.assertAlmostEqual(self.control.depth, 0)
        walk(Qt.Key_Up, Qt.Key_W)
        self.assertAlmostEqual(self.control.depth, depth)
        walk(Qt.Key_W, Qt.Key_Down, Qt.Key_A, Qt.Key_Right)
        self.assertAlmostEqual(self.control.depth, depth)
        self.assertAlmostEqual(self.home.root.x(), start)
        walk(Qt.Key_S)
        self.assertAlmostEqual(self.control.depth, 0)
        walk(Qt.Key_Up, frames=100)
        self.assertEqual(self.control.depth, self.control.span)
        self.assertAlmostEqual(self.control.scale, .6)
        self.assertAlmostEqual(self.home.basis().m22(), .6)
        walk(Qt.Key_A, Qt.Key_Left)
        self.assertAlmostEqual(self.home.root.x(), start-220*.04*8*.6)
        walk(Qt.Key_D)
        self.assertAlmostEqual(self.home.root.x(), start)
        guide = self.control.guide
        QTest.keyClick(hint, Qt.Key_Escape)
        self.assertFalse(guide.isVisible())
        self.assertIsNone(self.control.guide)
        self.assertEqual(self.control.depth, 0)
        self.assertEqual(self.home.basis().m22(), 1)
        self.assertEqual(self.home.size_percent, 60)
        self.frames(80)
        self.assertEqual(self.home.mode, "walk")

    def test_all_solo_keys_with_elevation_and_repeat_filtering(self):
        self.enter()
        hint = self.control.hint
        QTest.keyPress(hint, Qt.Key_Up)
        self.frames(10)
        QTest.keyRelease(hint, Qt.Key_Up)
        floor = self.control.floor
        for key, action in zip((Qt.Key_1, Qt.Key_2, Qt.Key_3), ("nod", "wave", "bow")):
            with self.subTest(action=action):
                QTest.keyClick(hint, key)
                self.assertEqual(self.desk.gesture_action.action, action)
                self.frames(3)
                self.assertAlmostEqual(self.home.root.y()-self.home.ground_offset(), floor)
                self.frames(55)
                self.assertEqual(self.home.mode, "hover")
        QTest.keyClick(hint, Qt.Key_4)
        self.frames(4)
        self.assertGreater(self.control.depth, 0.)
        self.frames(8)
        self.assertEqual(self.control.depth, 0.)
        self.assertEqual(self.home.mode, "flip")
        self.frames(45)
        QTest.keyPress(hint, Qt.Key_5)
        self.frames(10)
        self.app.processEvents()
        self.app.sendEvent(hint, QKeyEvent(QEvent.KeyPress, Qt.Key_5, Qt.NoModifier, "5", True))
        self.assertEqual(self.home.mode, "rest")
        QTest.keyRelease(hint, Qt.Key_5)
        QTest.keyClick(hint, Qt.Key_5)
        self.frames(10)
        self.assertIsNone(self.home.bench)
        self.assertTrue(self.control.active)

    def test_space_jumps_once_per_press_and_lands_at_the_same_depth(self):
        self.enter()
        hint = self.control.hint
        before = self.home.root.x()
        for depth in (0., self.control.span):
            self.control.depth = depth
            self.frames(3)
            floor, scale = self.control.floor, self.control.scale
            QTest.keyPress(hint, Qt.Key_Space)
            self.frames(9)
            self.assertGreater(self.control.lift, .39*self.home.rig.standing_height*scale)
            self.assertAlmostEqual(self.control.floor, floor)
            self.assertAlmostEqual(self.control.scale, scale)
            self.assertLess(self.home.root.y()-self.home.ground_offset(), floor-30*scale)
            self.assertFalse(self.control.guide._shadow_rect().isEmpty())
            self.app.sendEvent(hint, QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier, " ", True))
            self.frames(22)
            self.assertIsNone(self.control.jump)
            self.assertIsNone(self.control.guide._shadow)
            self.assertAlmostEqual(self.home.root.y()-self.home.ground_offset(), floor)
            self.assertAlmostEqual(self.home.root.x(), before)
            QTest.keyRelease(hint, Qt.Key_Space)

    def test_jump_can_be_steered_but_does_not_restart_or_trigger_a_contact_in_midair(self):
        guest = self.guest()
        self.enter()
        hint = self.control.hint
        start = self.home.root.x()
        QTest.keyClick(hint, Qt.Key_Space)
        QTest.keyPress(hint, Qt.Key_Right)
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(8)
        jump = self.control.jump
        self.assertGreater(self.control.lift, 0.)
        self.assertGreater(self.control.depth, 0.)
        self.assertAlmostEqual(self.home.root.x()-start, self.control.depth)
        self.assertIsNone(self.desk.nearby_contact_partner(guest, self.home, allow_approach=True))
        QTest.keyClick(hint, Qt.Key_Space)
        QTest.keyClick(hint, Qt.Key_9)
        QTest.keyClick(hint, Qt.Key_4)
        self.assertIs(self.control.jump, jump)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIsNone(self.control.pending)
        QTest.keyRelease(hint, Qt.Key_W)
        QTest.keyRelease(hint, Qt.Key_Right)
        depth = self.control.depth
        self.frames(15)
        self.assertIsNone(self.control.jump)
        self.assertAlmostEqual(self.control.depth, depth)
        self.assertAlmostEqual(self.home.root.y()-self.home.ground_offset(), self.control.floor)
        QTest.keyClick(hint, Qt.Key_1)
        self.assertEqual(self.home.mode, "gesture")

    def test_jump_with_files_and_escape_in_the_air(self):
        self.home.carry_files(True)
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_Space)
        self.frames(8)
        self.assertTrue(self.home.rig.carrying)
        self.assertGreater(self.control.lift, 0.)
        QTest.keyClick(hint, Qt.Key_Escape)
        self.assertIsNone(self.control.jump)
        self.assertFalse(self.control.active)
        self.assertEqual(self.home.mode, "fall")
        self.frames(60)
        self.assertEqual(self.home.mode, "walk")
        self.assertTrue(self.home.rig.carrying)

    def test_manual_partners_jump_together_and_keep_their_action_on_landing(self):
        guest = self.guest()
        self.enter()
        hint = self.control.hint
        for key in (Qt.Key_7, Qt.Key_8, Qt.Key_6):
            with self.subTest(key=key):
                guest.root.setX(self.home.root.x()+80)
                QTest.keyClick(hint, key)
                pair = self.desk.pair_contact
                self.frames(95)
                self.assertTrue(pair.can_jump)
                baseline = [pet.root.y() for pet in pair.pets]
                QTest.keyClick(hint, Qt.Key_Space)
                QTest.keyPress(hint, Qt.Key_A)
                self.frames(9)
                QTest.keyRelease(hint, Qt.Key_A)
                self.assertGreater(self.control.lift, 0.)
                self.assertAlmostEqual(pair.floor+self.control.lift, self.control.floor)
                for pet, y in zip(pair.pets, baseline):
                    self.assertLess(pet.root.y(), y-20.)
                self.frames(15)
                self.assertIs(self.desk.pair_contact, pair)
                self.assertAlmostEqual(pair.floor, self.control.floor)
                self.assertIsNone(self.control.jump)
                QTest.keyClick(hint, key)
                self.assertIsNone(self.desk.pair_contact)
                with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
                    for _ in range(55):
                        guest.last_time -= .04
                        guest.tick()
                        self.frames()

    def test_number_key_releases_airborne_partner_without_interrupting_jump(self):
        guest = self.guest()
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_7)
        self.frames(70)
        QTest.keyClick(hint, Qt.Key_Space)
        self.frames(9)
        self.assertGreater(self.control.lift, 0.)
        QTest.keyClick(hint, Qt.Key_1)
        self.assertIsNone(self.desk.pair_contact)
        self.assertEqual(guest.mode, "fall")
        self.assertEqual(self.home.mode, "hover")
        self.assertGreater(self.control.lift, 0.)
        self.frames(16)
        self.assertIsNone(self.control.jump)
        self.assertAlmostEqual(self.home.root.y()-self.home.ground_offset(), self.control.floor)

    def test_five_pair_keys_choose_the_closest_available_guest_and_release(self):
        far = self.guest(-180)
        near = self.guest(90, local=False)
        self.enter()
        for key, action in zip((Qt.Key_6, Qt.Key_7, Qt.Key_8, Qt.Key_9, Qt.Key_0),
                               ("drag", "hand_run", "carry", "high_five", "hug")):
            with self.subTest(action=action):
                QTest.keyClick(self.control.hint, key)
                pair = self.desk.pair_contact
                self.assertIsNotNone(pair)
                self.assertEqual((pair.action, pair.actor, pair.passenger), (action, self.home, near))
                self.frames(3)
                self.desk.interrupt_actions(self.home)
                self.frames()
                self.assertTrue(self.control.active)
                self.assertEqual(near.mode, "walk")
                self.assertEqual(far.mode, "walk")
        near.hide()
        QTest.keyClick(self.control.hint, Qt.Key_9)
        self.assertIs(self.desk.pair_contact.passenger, far)
        self.frames(180)
        self.assertIsNone(self.desk.pair_contact)
        self.assertTrue(self.control.active)
        self.assertEqual(self.home.mode, "hover")

    def test_key_six_pushes_lemuen_and_returns_to_drag_for_a_walking_partner(self):
        rider = self.guest(role="蕾缪安")
        self.enter()
        hint = self.control.hint
        for key in (Qt.Key_7, Qt.Key_8):
            QTest.keyClick(hint, key)
            self.assertIsNone(self.desk.pair_contact)
            self.assertIn("轮椅", hint.status)
        QTest.keyClick(hint, Qt.Key_6)
        pair = self.desk.pair_contact
        self.assertEqual((pair.action, pair.pets), ("push_wheelchair", (self.home, rider)))
        self.assertIsNone(pair.manual)
        self.assertEqual(hint.active_key, Qt.Key_6)
        QTest.keyClick(hint, Qt.Key_Space)
        self.assertIsNone(self.control.jump)
        self.frames(4)
        QTest.keyClick(hint, Qt.Key_1)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIsNone(self.desk.gesture_action)
        rider.hide()
        other = self.guest()
        self.frames()
        QTest.keyClick(hint, Qt.Key_6)
        self.assertEqual(self.desk.pair_contact.action, "drag")
        self.assertIs(self.desk.pair_contact.passenger, other)

    def test_controlled_rider_rolls_at_walk_speed_and_can_request_a_push(self):
        self.home.set_wheelchair(True)
        guest = self.guest(role="新约能天使")
        self.assertTrue(self.control.start())
        hint = self.control.hint
        for key in (Qt.Key_Space, Qt.Key_4, Qt.Key_5, Qt.Key_7, Qt.Key_8):
            QTest.keyClick(hint, key)
            self.assertIn("轮椅", hint.status)
            self.assertIsNone(self.control.jump)
            self.assertIsNone(self.control.pending)
            self.assertEqual(self.home.mode, "hover")
        start = self.home.root.x()
        QTest.keyPress(hint, Qt.Key_A)
        self.control.advance(.04)
        QTest.keyRelease(hint, Qt.Key_A)
        dx = start-self.home.root.x()
        self.assertAlmostEqual(dx, self.home.rig.walk_speed*.04)
        self.assertAlmostEqual(dx, self.home.rig.chair_travel)
        QTest.keyClick(hint, Qt.Key_6)
        pair = self.desk.pair_contact
        self.assertEqual((pair.action, pair.pets), ("push_wheelchair", (guest, self.home)))
        self.assertTrue(pair.running)
        self.assertEqual((self.control.target, hint.active_key), (guest, Qt.Key_6))
        for _ in range(350):
            if not self.desk.pair_contact:
                break
            self.desk.advance_pair_contact(guest, .04)
            self.frames()
        self.assertIsNone(self.desk.pair_contact)
        self.assertTrue(self.home.rig.wheelchair)
        self.assertTrue(self.control.active)
        self.assertEqual(self.home.mode, "hover")

    def test_partner_leaving_chair_during_approach_does_not_trigger_drag(self):
        guest = self.guest()
        guest.set_wheelchair(True)
        self.enter()
        hint = self.control.hint
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(5)
        QTest.keyRelease(hint, Qt.Key_W)
        QTest.keyClick(hint, Qt.Key_6)
        self.assertEqual(self.control.pending, ("push_wheelchair", guest))
        guest.set_wheelchair(False)
        self.frames()
        self.assertIsNone(self.control.pending)
        self.assertGreater(self.control.depth, 0.)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIn("轮椅", hint.status)
        self.home.set_wheelchair(True)
        guest.set_wheelchair(True)
        QTest.keyClick(hint, Qt.Key_6)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIn("轮椅", hint.status)

    def test_every_contact_walks_to_the_partner_plane_before_starting(self):
        guest = self.guest()
        self.enter()
        hint = self.control.hint
        for key, action in zip((Qt.Key_6, Qt.Key_7, Qt.Key_8, Qt.Key_9, Qt.Key_0),
                               ("drag", "hand_run", "carry", "high_five", "hug")):
            with self.subTest(action=action):
                QTest.keyPress(hint, Qt.Key_W)
                self.frames(6)
                QTest.keyRelease(hint, Qt.Key_W)
                before = self.control.depth
                self.assertIsNone(self.desk.nearby_contact_partner(self.home))
                self.assertFalse(self.desk.start_pair_contact(guest, action, self.home))
                QTest.keyClick(hint, key)
                self.frames()
                self.assertLess(self.control.depth, before)
                self.assertGreater(self.control.depth, 0)
                self.assertIsNone(self.desk.pair_contact)
                self.frames(10)
                self.assertEqual(self.control.depth, guest.control.depth)
                pair = self.desk.pair_contact
                self.assertEqual((pair.action, pair.passenger), (action, guest))
                self.desk.interrupt_actions(self.home)
                self.frames()

    def test_approach_cancels_on_input_or_departure_without_retargeting(self):
        partner = self.guest()
        self.guest(-130)
        self.enter()
        hint = self.control.hint
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(8)
        QTest.keyRelease(hint, Qt.Key_W)
        QTest.keyClick(hint, Qt.Key_0)
        self.frames()
        depth = self.control.depth
        QTest.keyClick(hint, Qt.Key_A)
        self.frames(12)
        self.assertEqual(self.control.depth, depth)
        self.assertIsNone(self.control.pending)
        QTest.keyClick(hint, Qt.Key_9)
        self.frames()
        partner.hide()
        self.frames(20)
        self.assertIsNone(self.control.pending)
        self.assertIsNone(self.desk.pair_contact)
        self.assertTrue(hint.status)
        self.assertGreater(self.control.depth, 0)

    def test_target_preview_tracks_nearest_guest_then_locks_until_release(self):
        local = self.guest(-120)
        friend = self.guest(80, local=False, role="新约能天使")
        self.home.set_show_head_labels(False)
        self.enter()
        hint = self.control.hint
        self.assertEqual(hint.target_name, "新约能天使")
        self.assertIsNone(hint.active_key)
        self.assertEqual(friend.badge_arrow, "target")
        self.assertIsNone(local.badge_arrow)
        local.root.setX(self.home.root.x()-50)
        self.frames()
        self.assertEqual(hint.target_name, "阿米娅")
        self.assertEqual(friend.badge_arrow, "friend")
        self.assertEqual(local.badge_arrow, "target")
        QTest.keyClick(hint, Qt.Key_7)
        friend.root.setX(self.home.root.x()+10)
        self.frames()
        self.assertIs(self.control.target, local)
        self.assertEqual(hint.active_key, Qt.Key_7)
        self.assertEqual(local.badge_arrow, "target")
        QTest.keyClick(hint, Qt.Key_7)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIsNone(hint.active_key)
        self.assertEqual(hint.target_name, "新约能天使")
        self.assertIsNone(local.badge_arrow)
        self.assertEqual(friend.badge_arrow, "target")
        QTest.keyClick(hint, Qt.Key_Escape)
        self.assertIsNone(self.control.target)
        self.assertEqual(friend.badge_arrow, "friend")
        self.assertFalse(hint.target_name)

    def test_tab_selects_the_other_resident_for_all_five_actions(self):
        self.desk.set_resident_roles(("阿米娅", "万顷", "塞雷娅"))
        near, other = self.desk.residents
        for guest, dx in ((near, 80), (other, -180)):
            guest.timer.stop()
            guest.root.setX(self.home.root.x()+dx)
        self.enter()
        hint = self.control.hint
        self.assertIs(self.control.target, near)
        QTest.keyClick(hint, Qt.Key_Tab)
        self.assertIs(self.desk.home, self.home)
        self.assertEqual(hint.target_name, "塞雷娅")
        self.assertEqual(other.badge_arrow, "target")
        self.assertFalse(near.control_target)
        self.assertIs(self.app.focusWidget(), hint)
        for key in "67890":
            with self.subTest(key=key):
                near.root.setX(self.home.root.x()+10)
                self.frames()
                self.assertIs(self.control.target, other)
                QTest.keyClick(hint, ord(key))
                self.assertIs(self.desk.pair_contact.passenger, other)
                QTest.keyClick(hint, Qt.Key_Tab)
                self.assertIs(self.control.target, other)
                self.desk.interrupt_actions(self.home)
                self.frames()
                self.assertIs(self.control.target, other)
        QTest.keyClick(hint, Qt.Key_Tab)
        self.assertIs(self.control.target, near)
        QTest.keyClick(hint, Qt.Key_Tab)
        self.desk.remove_resident(other)
        self.assertIs(self.control.target, near)
        self.assertFalse(other.control_target)

    def test_tab_order_is_stable_and_backtab_reverses_it(self):
        first = self.guest(60, local=False)
        second = self.guest(130)
        third = self.guest(-190)
        self.enter()
        hint = self.control.hint
        self.assertIs(self.control.target, first)
        for modifier in (Qt.AltModifier, Qt.ControlModifier, Qt.MetaModifier):
            event = QKeyEvent(QEvent.KeyPress, Qt.Key_Tab, modifier)
            self.assertFalse(self.control.eventFilter(hint, event))
        QTest.keyPress(hint, Qt.Key_Tab)
        self.assertIn(Qt.Key_Tab, hint.pressed)
        for kind in (QEvent.KeyRelease, QEvent.KeyPress):
            self.app.sendEvent(hint, QKeyEvent(kind, Qt.Key_Tab, Qt.NoModifier, "", True))
        QTest.keyRelease(hint, Qt.Key_Tab)
        self.assertIs(self.control.target, second)
        third.root.setX(self.home.root.x()+20)
        self.frames()
        QTest.keyClick(hint, Qt.Key_Tab)
        self.assertIs(self.control.target, third)
        QTest.keyClick(hint, Qt.Key_Tab, Qt.ShiftModifier)
        self.assertIs(self.control.target, second)
        QTest.keyClick(hint, Qt.Key_Backtab)
        self.assertIs(self.control.target, first)
        self.assertFalse(hint.pressed)
        QTest.keyClick(hint, Qt.Key_Escape)
        self.assertFalse(first.control_target)
        self.assertTrue(self.control.start())
        self.assertIs(self.control.target, third)

    def test_distant_selection_does_not_redirect_to_the_nearest_guest(self):
        near = self.guest(70)
        far = self.guest(1000)
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_Tab)
        self.assertTrue(hint.out_of_range)
        QTest.keyClick(hint, Qt.Key_9)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIs(self.control.target, far)
        far.root.setX(self.home.root.x()-160)
        self.frames()
        self.assertFalse(hint.out_of_range)
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(6)
        QTest.keyRelease(hint, Qt.Key_W)
        QTest.keyClick(hint, Qt.Key_9)
        QTest.keyClick(hint, Qt.Key_Tab)
        self.assertEqual(self.control.pending, ("high_five", far))
        self.frames(10)
        self.assertIs(self.desk.pair_contact.passenger, far)
        self.assertFalse(near.control_target)

    def test_tab_skips_unavailable_guests_and_recovers_after_deletion(self):
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_Tab)
        self.assertTrue(hint.status)
        self.assertIsNone(self.control.target)
        near = self.guest(70)
        hidden = self.guest(-90)
        hidden.hide()
        other = self.guest(160)
        self.frames()
        QTest.keyClick(hint, Qt.Key_Tab)
        self.assertIs(self.control.target, other)
        self.desk.local_guests.pop(other)
        self.desk.dispose_pet(other)
        self.app.sendPostedEvents(other, QEvent.DeferredDelete)
        QTest.keyClick(hint, Qt.Key_0)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIs(self.control.target, near)
        QTest.keyClick(hint, Qt.Key_0)
        self.assertIs(self.desk.pair_contact.passenger, near)

    def test_digit_cancels_approach_without_starting_a_second_action(self):
        partner = self.guest()
        self.enter()
        hint = self.control.hint
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(9)
        QTest.keyRelease(hint, Qt.Key_W)
        for key in (Qt.Key_6, Qt.Key_7, Qt.Key_8):
            with self.subTest(key=key):
                QTest.keyClick(hint, key)
                self.frames()
                self.assertEqual(hint.active_key, key)
                self.assertIs(self.control.target, partner)
                depth = self.control.depth
                QTest.keyClick(hint, Qt.Key_2)
                self.frames(12)
                self.assertIsNone(self.control.pending)
                self.assertIsNone(hint.active_key)
                self.assertEqual(self.control.depth, depth)
                self.assertIsNone(self.desk.gesture_action)
                self.assertIsNone(self.desk.pair_contact)
                self.assertTrue(self.control.active)

    def check_long_action(self, start, stop):
        partner = self.guest()
        self.enter()
        hint = self.control.hint
        QTest.keyPress(hint, start)
        pair = self.desk.pair_contact
        self.assertIs(pair.manual, self.control)
        self.app.sendEvent(hint, QKeyEvent(QEvent.KeyPress, start, Qt.NoModifier, chr(start), True))
        QTest.keyRelease(hint, start)
        self.frames(230)
        self.assertIs(self.desk.pair_contact, pair)
        self.assertEqual(hint.active_key, start)
        self.assertIs(self.control.target, partner)
        if start != Qt.Key_7:
            self.assertEqual(pair.phase, "hold")
        self.assertAlmostEqual(self.home.root.x(), pair.stage if start == Qt.Key_7 else pair.staging_x)
        start_x = self.home.root.x()
        QTest.keyPress(hint, Qt.Key_Right)
        self.frames(6)
        QTest.keyRelease(hint, Qt.Key_Right)
        self.assertAlmostEqual(self.home.root.x()-start_x, 220*.04*6)
        self.assertEqual(self.home.facing, 1)
        facing_right = partner.facing
        if start != Qt.Key_7:
            self.assertEqual(pair.toward, -1)
            self.assertLess(partner.angle, 0.)
        now = self.home.root.x()
        self.frames(9)
        self.assertAlmostEqual(self.home.root.x(), now)
        QTest.keyPress(hint, Qt.Key_A)
        self.frames(6)
        QTest.keyRelease(hint, Qt.Key_A)
        self.assertAlmostEqual(self.home.root.x(), start_x)
        self.assertEqual(self.home.facing, -1)
        self.assertEqual(partner.facing, -facing_right)
        if start != Qt.Key_7:
            self.assertEqual(pair.toward, 1)
            self.assertGreater(partner.angle, 0.)
        QTest.keyPress(hint, Qt.Key_Up)
        self.frames(7)
        QTest.keyRelease(hint, Qt.Key_Up)
        self.assertGreater(self.control.depth, 0)
        self.assertEqual(self.control.depth, partner.control.depth)
        self.assertAlmostEqual(pair.floor, self.control.floor)
        self.assertAlmostEqual(self.home.basis().determinant()**2, partner.basis().determinant()**2)
        head = partner.origin+partner.basis().map(partner.rig.head_bounds().center())
        arrow = partner.arrow_rect
        self.assertAlmostEqual(arrow.left()+arrow.width()/2, head.x(), delta=1.)
        self.assertLess(partner.arrow_rect.bottom(), partner.name_rect.top())
        QTest.keyPress(hint, Qt.Key_S)
        self.frames(7)
        QTest.keyRelease(hint, Qt.Key_S)
        self.assertEqual(self.control.depth, 0.)
        self.assertEqual(partner.control.depth, 0.)
        QTest.keyClick(hint, stop)
        self.assertIsNone(self.desk.pair_contact)
        self.assertIsNone(self.desk.gesture_action)
        self.assertIsNone(self.desk.policy_runner)
        self.assertIsNone(hint.active_key)
        if start == Qt.Key_8:
            self.assertFalse(pair.overlay.isVisible())
        self.frames()
        self.assertEqual(self.home.mode, "hover")
        self.assertTrue(self.control.active)
        QTest.keyClick(hint, Qt.Key_1)
        self.assertEqual(self.desk.gesture_action.action, "nod")

    def test_drag_waits_for_same_digit(self):
        self.check_long_action(Qt.Key_6, Qt.Key_6)

    def test_hand_run_waits_for_another_pair_digit(self):
        self.check_long_action(Qt.Key_7, Qt.Key_0)

    def test_carry_waits_for_a_solo_digit(self):
        self.check_long_action(Qt.Key_8, Qt.Key_1)

    def test_carry_turn_at_edge_keeps_foot_position_and_shoulder_contact(self):
        guest = self.guest(-90)
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_8)
        pair = self.desk.pair_contact
        self.frames(90)
        hand = pair.hand
        QTest.keyPress(hint, Qt.Key_Right)
        self.frames(60)
        QTest.keyRelease(hint, Qt.Key_Right)
        edge = self.home.root.x()
        self.assertEqual(self.home.facing, 1)
        QTest.keyClick(hint, Qt.Key_Left)
        self.frames()
        self.assertEqual(self.home.facing, -1)
        self.assertAlmostEqual(edge-self.home.root.x(), 220*.04)
        self.assertEqual(pair.hand, hand)
        self.assertLess((pair.shoulder_driver()-pair.passenger_anchor()).manhattanLength(), 1.)
        self.assertGreater(guest.angle, 0.)
        QTest.keyPress(hint, Qt.Key_Right)
        QTest.keyPress(hint, Qt.Key_Up)
        self.frames(20)
        QTest.keyRelease(hint, Qt.Key_Right)
        QTest.keyRelease(hint, Qt.Key_Up)
        near_edge = self.home.root.x()
        QTest.keyPress(hint, Qt.Key_Down)
        self.frames(6)
        QTest.keyRelease(hint, Qt.Key_Down)
        self.assertLess(self.home.root.x(), near_edge)
        self.assertEqual(self.home.facing, 1)

    def test_interrupt_mid_carry_returns_both_pets_to_the_floor(self):
        partner = self.guest()
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_8)
        pair = self.desk.pair_contact
        QTest.keyPress(hint, Qt.Key_Left)
        for _ in range(150):
            self.frames()
            if pair.phase == "travel":
                break
        self.assertEqual(pair.phase, "travel")
        QTest.keyRelease(hint, Qt.Key_Left)
        self.assertTrue(pair.overlay.isVisible())
        QTest.keyClick(hint, Qt.Key_6)
        self.assertFalse(pair.overlay.isVisible())
        self.assertEqual(partner.mode, "fall")
        self.assertFalse(partner.control_target)
        self.assertIsNone(self.desk.pair_contact)
        with patch("pet.QCursor.pos", return_value=QPoint(-10000, -10000)):
            for _ in range(60):
                partner.last_time -= .04
                partner.tick()
                self.frames()
        self.assertEqual((self.home.mode, partner.mode), ("hover", "walk"))
        self.assertAlmostEqual(partner.root.y()-partner.ground_offset(), self.control.floor)

    def test_stopping_in_depth_releases_guest_without_moving_the_player(self):
        partner = self.guest()
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_6)
        self.frames(100)
        QTest.keyPress(hint, Qt.Key_W)
        self.frames(16)
        QTest.keyRelease(hint, Qt.Key_W)
        self.frames(4)
        depth = self.control.depth
        self.assertGreater(depth, 0.)
        self.assertAlmostEqual(partner.control.depth, depth)
        QTest.keyClick(hint, Qt.Key_7)
        self.frames(5)
        self.assertIsNone(self.desk.pair_contact)
        self.assertEqual(self.control.depth, depth)
        self.assertEqual(partner.mode, "fall")
        self.assertEqual(partner.control.depth, 0.)
        self.assertFalse(partner.control_target)
        self.assertFalse(partner.control.active)

    def test_target_is_removed_when_a_visitor_is_disposed_between_frames(self):
        guest = self.guest()
        self.enter()
        self.assertTrue(guest.control_target)
        self.desk.local_guests.pop(guest)
        self.desk.dispose_pet(guest)
        self.app.sendPostedEvents(guest, QEvent.DeferredDelete)
        self.frames()
        self.assertIsNone(self.control.target)
        self.assertFalse(self.control.hint.target_name)

    def test_no_partner_feedback_and_cleanup_when_switching_windows(self):
        self.enter()
        hint = self.control.hint
        QTest.keyClick(hint, Qt.Key_0)
        self.assertTrue(hint.status)
        self.assertIsNone(self.desk.pair_contact)
        QTest.keyPress(hint, Qt.Key_Up)
        self.frames(6)
        other = QWidget()
        self.addCleanup(other.close)
        other.show()
        other.activateWindow()
        self.app.processEvents()
        self.assertFalse(self.control.active)
        self.assertFalse(self.control.keys)
        self.assertFalse(hint.isVisible())
        self.assertEqual(self.home.mode, "fall")

    def test_exit_restores_gravity_and_removes_hints_on_hide_or_recall(self):
        self.home.set_gravity_direction(LEFT)
        self.assertTrue(self.control.start())
        QTest.keyClick(self.control.hint, Qt.Key_Escape)
        self.assertEqual((self.home.mode, self.home.surface), ("fall", LEFT))
        self.assertTrue(self.control.start())
        self.desk.recall_home()
        self.home.timer.stop()
        self.assertFalse(self.control.active)
        self.assertTrue(self.control.start())
        self.home.hide()
        self.assertFalse(self.control.active)
        self.assertIsNone(self.control.hint)
