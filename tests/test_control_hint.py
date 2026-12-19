"""Exercise the transparent guide without activating a real desktop window."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

from deskpet.desktop.control_hint import ControlHint


SOLO = ("点头", "招手", "行礼", "后空翻", "坐下 / 起身")
PAIRED = ("拖拉", "牵手跑", "扛上肩", "击掌", "拥抱")


class ControlHintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.hint = ControlHint()
        self.addCleanup(self.hint.close)

    def test_xwayland_hint_is_unmanaged_and_above_the_room(self):
        with patch("deskpet.desktop.control_hint.x11_bypasses_window_manager", return_value=True), \
                patch.object(QApplication, "platformName", return_value="xcb"):
            hint = ControlHint()
        self.addCleanup(hint.close)
        flags = hint.windowFlags()
        self.assertTrue(flags & Qt.X11BypassWindowManagerHint)
        self.assertTrue(flags & Qt.WindowStaysOnTopHint)
        self.assertFalse(flags & Qt.WindowTransparentForInput)
        self.assertFalse(flags & Qt.WindowDoesNotAcceptFocus)

    def test_click_through_and_position_on_different_work_areas(self):
        hint = self.hint
        for area in (QRect(0, 30, 1280, 740), QRect(0, 0, 800, 600), QRect(-800, -100, 800, 400)):
            hint.present(area, SOLO, PAIRED)
            self.assertTrue(hint.isVisible())
            self.assertTrue(area.contains(hint.geometry()))
            self.assertLessEqual(area.right()-hint.geometry().right(), 20)
            self.assertLessEqual(abs(area.center().y()-hint.geometry().center().y()), 1)
        for flag in (Qt.FramelessWindowHint, Qt.WindowStaysOnTopHint, Qt.NoDropShadowWindowHint):
            self.assertTrue(hint.windowFlags() & flag)
        self.assertFalse(hint.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertNotEqual(hint.focusPolicy(), Qt.NoFocus)
        self.assertTrue(hint.testAttribute(Qt.WA_ShowWithoutActivating))
        if self.app.platformName() == "cocoa":
            from tests.macos_input_smoke import cocoa_ignores_mouse
            self.assertTrue(cocoa_ignores_mouse(hint))
            self.assertFalse(hint.windowHandle().flags() & Qt.WindowTransparentForInput)
        elif self.app.platformName() == "xcb":
            from Xlib import X
            from Xlib.display import Display
            from Xlib.ext import shape
            self.app.sync()
            display = Display()
            self.addCleanup(display.close)
            window = display.create_resource_object("window", int(hint.winId()))
            keys = X.KeyPressMask | X.KeyReleaseMask
            self.assertEqual(window.get_attributes().all_event_masks & keys, keys)
            self.assertFalse(window.shape_get_rectangles(shape.SK.Input).rectangles)
        else:
            self.assertTrue(hint.windowFlags() & Qt.WindowTransparentForInput)
            self.assertTrue(hint.testAttribute(Qt.WA_TransparentForMouseEvents))

    def test_key_feedback_and_transient_status_do_not_shift_the_guide(self):
        hint = self.hint
        area = self.app.primaryScreen().availableGeometry()
        hint.present(area, SOLO, PAIRED)
        self.app.processEvents()
        geometry = hint.geometry()
        idle = hint.grab().toImage()
        self.assertEqual(idle.pixelColor(0, 0).alpha(), 0)
        for key in (Qt.Key_Left, Qt.Key_Up, Qt.Key_Down, Qt.Key_Right,
                    Qt.Key_W, Qt.Key_A, Qt.Key_S, Qt.Key_D, Qt.Key_Space, Qt.Key_Tab, Qt.Key_Escape,
                    *range(Qt.Key_0, Qt.Key_9+1)):
            hint.set_pressed({int(key)})
            self.assertNotEqual(idle, hint.grab().toImage(), key)
        hint.set_status("附近没有可以互动的干员")
        self.assertTrue(hint.status_timer.isActive())
        hint.present(area, SOLO, PAIRED)
        self.assertEqual(hint.geometry(), geometry)
        self.assertTrue(hint.status)
        hint.status_timer.timeout.emit()
        self.assertFalse(hint.status)
        hint.set_status("请稍后重试")
        hint.hide()
        self.assertFalse(hint.status_timer.isActive())
        hint.present(area, SOLO, PAIRED)
        self.assertEqual(idle, hint.grab().toImage())

    def test_jump_follows_movement_and_leaves_room_for_status_on_small_screen(self):
        hint = self.hint
        area = QRect(0, 0, 640, 400)
        # Cocoa moves a tool below the menu bar even on a simulated small screen.
        area.moveTopLeft(self.app.primaryScreen().availableGeometry().topLeft())
        hint.present(area, SOLO, PAIRED)
        hint.set_status("正在靠近同伴")
        with patch.object(hint, "_outlined_text", wraps=hint._outlined_text) as draw:
            idle = hint.grab().toImage()
        captions = [call.args[2] for call in draw.call_args_list]
        self.assertEqual(captions[3:6], ["走近", "跳跃", "单人动作"])
        self.assertEqual(captions[-2:], ["退出控制", hint.status])
        self.assertTrue(area.contains(hint.geometry()))
        hint.set_pressed({Qt.Key_Space})
        down = hint.grab().toImage()
        self.assertNotEqual(down, idle)
        hint.set_status("")
        bottom = QRect(0, down.height()*95//100, down.width(), down.height()//20)
        self.assertNotEqual(down.copy(bottom), hint.grab().toImage().copy(bottom))

    def test_nearby_name_moves_to_active_row_and_long_actions_keep_stop_hint(self):
        hint = self.hint
        hint.present(QRect(0, 0, 800, 600), SOLO, PAIRED)

        def captions():
            with patch.object(hint, "_outlined_text", wraps=hint._outlined_text) as draw:
                hint.grab()
            return [call.args[2] for call in draw.call_args_list]

        name = "阿米娅"
        controls = "松开移动键停步，按数字键结束"
        phrases = (("拖拉", name), ("牵着", name, "跑"), ("把", name, "扛上肩"),
                   ("和", name, "击掌"), ("拥抱", name))
        self.assertEqual(captions()[-6:-1], list(PAIRED))
        hint.set_target(name)
        preview = captions()
        self.assertEqual(preview[preview.index("多人动作")+1:-1], [word for row in phrases for word in row])
        for digit, phrase in zip("67890", phrases):
            key = ord(digit)
            hint.set_target(name, key)
            self.assertEqual((hint.target_name, hint.active_key), (name, key))
            text = captions()
            self.assertEqual(text.count(name), 1)
            start = text.index(name)-1
            self.assertEqual(text[start:start+len(phrase)], list(phrase))
            self.assertEqual(controls in text, digit in "678")
            hint.set_pressed({key})
            down = hint.grab().toImage()
            hint.set_pressed(set())
            self.assertEqual(hint.grab().toImage(), down)

        hint.set_target(name, Qt.Key_6)
        hint.set_status("正在靠近同伴")
        self.assertNotIn(controls, captions())
        hint.status_timer.timeout.emit()
        self.assertIn(controls, captions())
        hint.hide()
        self.assertEqual(hint.target_name, "")
        self.assertIsNone(hint.active_key)

    def test_tab_shares_the_paired_heading_without_covering_actions_or_status(self):
        hint = self.hint
        area = QRect(0, 0, 640, 400)
        area.moveTopLeft(self.app.primaryScreen().availableGeometry().topLeft())
        hint.present(area, SOLO, PAIRED)
        hint.set_target("万顷", out_of_range=True)
        with (patch.object(hint, "_row", wraps=hint._row) as rows,
              patch.object(hint, "_outlined_text", wraps=hint._outlined_text) as draw):
            idle = hint.grab().toImage()
        tab, = (c for c in rows.call_args_list if c.args[2] == "切换互动对象")
        self.assertEqual(tab.args[3], ((Qt.Key_Tab, "Tab"),))
        labels = [c.args[2] for c in draw.call_args_list]
        self.assertEqual(labels[labels.index("切换互动对象")+1], "多人动作")
        heading = draw.call_args_list[labels.index("多人动作")].args[1]
        self.assertEqual(heading.y(), tab.args[1])
        self.assertEqual(labels[-4:], ["退出控制", "请靠近", "万顷", "再互动"])
        hint.set_pressed({Qt.Key_Tab})
        down = hint.grab().toImage()
        self.assertNotEqual(idle, down)
        # The numeric key column and the heading's divider stay untouched.
        right = QRect(idle.width()*2//3, 0, idle.width()//3, idle.height())
        self.assertEqual(idle.copy(right), down.copy(right))
        self.assertTrue(area.contains(hint.geometry()))

    def test_approach_reminder_tracks_distance_and_defers_to_temporary_status(self):
        hint = self.hint
        hint.present(QRect(0, 0, 800, 600), SOLO, PAIRED)
        name = "缄默德克萨斯" * 8

        def labels():
            with patch.object(hint, "_outlined_text", wraps=hint._outlined_text) as draw:
                hint.grab()
            return [c.args[2] for c in draw.call_args_list]

        hint.set_target(name, out_of_range=True)
        far = labels()
        self.assertEqual((far[-3], far[-1]), ("请靠近", "再互动"))
        self.assertTrue(far[-2].startswith("缄默"))
        self.assertLess(len(far[-2]), len(name))
        self.assertFalse(hint.status_timer.isActive())
        hint.set_status("请先放下手中的文件")
        self.assertEqual(labels()[-1], hint.status)
        hint.status_timer.timeout.emit()
        self.assertEqual(labels(), far)
        hint.set_target(name)
        self.assertNotIn("请靠近", labels())
        hint.set_target(name, Qt.Key_7, out_of_range=True)
        self.assertEqual(labels()[-1], "松开移动键停步，按数字键结束")
        hint.set_target(name, out_of_range=True)
        hint.hide()
        self.assertFalse(hint.out_of_range)

    def test_long_name_is_elided_without_displacing_action_or_key(self):
        hint = self.hint
        hint.present(QRect(0, 0, 800, 600), SOLO, PAIRED)
        name = "缄默德克萨斯"*10
        hint.set_target(name, Qt.Key_7)
        with patch.object(hint, "_outlined_text", wraps=hint._outlined_text) as draw:
            image = hint.grab().toImage()
        labels = [call.args[2] for call in draw.call_args_list]
        start = labels.index("牵着")
        short_name = labels[start+1]
        self.assertEqual(labels[start+2], "跑")
        self.assertEqual(draw.call_args_list[start].args[3], Qt.white)
        self.assertEqual(draw.call_args_list[start+2].args[3], Qt.white)
        self.assertTrue(short_name.startswith("缄默"))
        self.assertLess(len(short_name), len(name))
        color = draw.call_args_list[labels.index(short_name)].args[3]
        self.assertGreater(color.red(), color.green())
        hint.set_target("", Qt.Key_7)
        key_width = round(image.width()*.1)
        keys = QRect(image.width()-key_width, 0, key_width, image.height())
        self.assertEqual(image.copy(keys), hint.grab().toImage().copy(keys))

    def test_push_label_tracks_which_partner_is_seated(self):
        hint = self.hint
        hint.present(QRect(0, 0, 800, 600), SOLO, PAIRED)
        name = "蕾缪安"

        def captions(**flags):
            hint.set_target(name, Qt.Key_6, **flags)
            with patch.object(hint, "_outlined_text", wraps=hint._outlined_text) as draw:
                hint.grab()
            return [call.args[2] for call in draw.call_args_list]

        for flags, phrase in (({"target_seated": True}, ["推着", name, "的轮椅"]),
                              ({"seated": True}, ["请", name, "推我"])):
            labels = captions(**flags)
            start = labels.index("多人动作")+1
            self.assertEqual(labels[start:start+3], phrase)
            self.assertNotIn("拖拉", labels)
            self.assertEqual(labels[-1], "自动推行一段，按数字键提前结束")
        self.assertIn("拖拉", captions())
        hint.set_target(name, seated=True, target_seated=True)
        with patch.object(hint, "_outlined_text", wraps=hint._outlined_text) as draw:
            hint.grab()
        labels = [call.args[2] for call in draw.call_args_list]
        self.assertEqual(labels.count(name), 2)  # High five and hug remain available.
