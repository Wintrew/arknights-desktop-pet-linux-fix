"""Run with QT_QPA_PLATFORM=cocoa python -m tests.macos_input_smoke."""
import ctypes as ct
from functools import lru_cache
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QMargins, QPoint, QPointF, QProcess, QSettings, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QImage, QPainter, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from deskpet.animation.contacts import world_anchor
from deskpet.animation.rig import CHEST
from deskpet.desktop.pinned_pose import PinnedPose
from deskpet.desktop.window_edges import raise_overlay
from pet import Amiya, pet_window_flags, visible_region


class NSPoint(ct.Structure):
    _fields_ = [("x", ct.c_double), ("y", ct.c_double)]


@lru_cache(maxsize=1)
def cocoa_api():
    objc = ct.CDLL("/usr/lib/libobjc.A.dylib")
    selector = objc.sel_registerName
    selector.argtypes, selector.restype = (ct.c_char_p,), ct.c_void_p
    objc.objc_getClass.argtypes, objc.objc_getClass.restype = (ct.c_char_p,), ct.c_void_p
    return objc, selector


def cocoa_message(target, method, result, *params):
    objc, selector = cocoa_api()
    send = ct.CFUNCTYPE(result, ct.c_void_p, ct.c_void_p, *(kind for kind, _ in params))(("objc_msgSend", objc))
    return send(target, selector(method), *(value for _, value in params))


def cocoa_window(widget):
    window = cocoa_message(int(widget.winId()), b"window", ct.c_void_p)
    if not window:
        raise AssertionError("Qt widget is missing its Cocoa window")
    return window


def cocoa_ignores_mouse(widget):
    return cocoa_message(cocoa_window(widget), b"ignoresMouseEvents", ct.c_bool)


def cocoa_app():
    objc, _ = cocoa_api()
    return cocoa_message(objc.objc_getClass(b"NSApplication"), b"sharedApplication", ct.c_void_p)


def post_cocoa_key(text, code, down):
    """Send to AppKit's current key window, without selecting a Qt widget or posting system-wide."""
    objc, _ = cocoa_api()
    app = cocoa_app()
    window = cocoa_message(app, b"keyWindow", ct.c_void_p)
    if not window:
        raise AssertionError("No native key window")
    number = cocoa_message(window, b"windowNumber", ct.c_long)
    chars = cocoa_message(objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", ct.c_void_p,
                          (ct.c_char_p, text.encode()))
    event = cocoa_message(
        objc.objc_getClass(b"NSEvent"),
        b"keyEventWithType:location:modifierFlags:timestamp:windowNumber:context:"
        b"characters:charactersIgnoringModifiers:isARepeat:keyCode:",
        ct.c_void_p, (ct.c_ulong, 10 if down else 11), (NSPoint, NSPoint()), (ct.c_ulong, 0),
        (ct.c_double, time.monotonic()), (ct.c_long, number), (ct.c_void_p, None),
        (ct.c_void_p, chars), (ct.c_void_p, chars), (ct.c_bool, False), (ct.c_ushort, code))
    cocoa_message(app, b"postEvent:atStart:", None, (ct.c_void_p, event), (ct.c_bool, False))


def cocoa_mouse_target(point):
    """Find the actual AppKit mouse-down target across window levels."""
    objc, _ = cocoa_api()
    primary = QApplication.primaryScreen().geometry()
    position = NSPoint(point.x()-primary.x(), primary.bottom()+1-point.y())
    return cocoa_message(objc.objc_getClass(b"NSWindow"), b"windowNumberAtPoint:belowWindowWithWindowNumber:",
                         ct.c_long, (NSPoint, position), (ct.c_long, 0))


def post_cocoa_mouse_move(widget, point):
    """Exercise the AppKit monitor without moving the desktop's real cursor."""
    objc, _ = cocoa_api()
    local = widget.mapFromGlobal(point)
    position = NSPoint(local.x(), widget.height()-local.y())
    number = cocoa_message(cocoa_window(widget), b"windowNumber", ct.c_long)
    event = cocoa_message(
        objc.objc_getClass(b"NSEvent"),
        b"mouseEventWithType:location:modifierFlags:timestamp:windowNumber:context:eventNumber:clickCount:pressure:",
        ct.c_void_p, (ct.c_ulong, 5), (NSPoint, position), (ct.c_ulong, 0), (ct.c_double, time.monotonic()),
        (ct.c_long, number), (ct.c_void_p, None), (ct.c_long, 0), (ct.c_long, 0), (ct.c_float, 0.),
    )
    cocoa_message(cocoa_app(), b"postEvent:atStart:", None, (ct.c_void_p, event), (ct.c_bool, False))


class MacOSInputSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() != "cocoa":
            raise RuntimeError("The macOS input smoke tests require a Cocoa desktop")
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        settings = QSettings(str(Path(folder) / "prefs.ini"), QSettings.IniFormat)
        settings.setValue("windowSeatingEnabled", False)
        with patch("pet.QSettings", return_value=settings):
            self.pet = Amiya("阿米娅", size=100)
        self.back = QWidget(None, pet_window_flags())
        self.back.setAttribute(Qt.WA_ShowWithoutActivating)
        self.back.setAutoFillBackground(True)
        self.addCleanup(self.back.close)
        self.addCleanup(self.pet.rig.close)
        self.addCleanup(self.pet.close)
        self.addCleanup(self.pet.cancel_pointer_interaction)
        self.addCleanup(self.pet.timer.stop)
        self.pet.timer.stop()
        area = self.pet.display.availableGeometry()
        self.cursor = area.topLeft()
        # QTest sends events to the test window. The global pointer sampled
        # by the frame clock comes from the same logical desktop coordinate.
        self.enterContext(patch("pet.QCursor.pos", side_effect=lambda: self.cursor))
        self.center_over_back_window()
        self.back.show()
        self.pet.show()
        raise_overlay(self.pet)
        self.assertTrue(QTest.qWaitForWindowExposed(self.pet, 3000))

    def center_over_back_window(self):
        area = self.pet.display.availableGeometry()
        self.pet.root = QPointF(area.center())
        self.pet.redraw()
        bounds = self.pet.geometry().marginsAdded(QMargins(24, 160, 24, 32))
        self.back.setGeometry(bounds.intersected(area))

    def until(self, check, message, timeout=3.):
        deadline = time.monotonic()+timeout
        # A Cocoa paint can finish after the deadline. Always inspect the
        # result of the last event dispatch before declaring a timeout.
        while not check():
            if time.monotonic() >= deadline:
                pet = self.pet
                self.fail(f"{message} (mode={pet.mode}, lifted={pet.pin_lifted}, "
                          f"origin={pet.pin_hold.origin}, elapsed={time.monotonic()-pet.pin_hold.since:.2f})")
            QTest.qWait(20)

    def move_pointer(self, point):
        self.cursor = QPoint(point)
        self.pet.cocoa_pointer.refresh()
        QTest.mouseMove(self.pet.windowHandle(), self.pet.mapFromGlobal(point), 0)

    def enter_control(self):
        pet = self.pet
        self.cursor = world_anchor(pet, "chest").toPoint()
        pet.cocoa_pointer.refresh()
        QTest.mouseDClick(pet, Qt.LeftButton, pos=pet.mapFromGlobal(self.cursor))
        self.release_actor()
        self.assertTrue(pet.control.active)
        hint = pet.control.hint
        self.until(lambda: cocoa_message(cocoa_window(hint), b"isKeyWindow", ct.c_bool),
                   "操作提示未获得 macOS 键盘焦点")
        self.assertTrue(cocoa_ignores_mouse(hint))
        self.assertFalse(cocoa_message(cocoa_window(pet), b"canBecomeKeyWindow", ct.c_bool))
        return pet.control

    def test_native_key_dispatch_to_click_through_guide(self):
        control = self.enter_control()
        x = self.pet.root.x()
        for text, code, key in (("d", 2, Qt.Key_D), ("\uf701", 125, Qt.Key_Down),
                                ("1", 18, Qt.Key_1), (" ", 49, Qt.Key_Space)):
            post_cocoa_key(text, code, True)
            self.until(lambda: key in control.keys, f"{key} 按下未送达")
            control.advance(.04)
            post_cocoa_key(text, code, False)
            self.until(lambda: not control.keys, f"{key} 松开未送达")
        self.assertGreater(self.pet.root.x(), x)
        self.assertIsNotNone(control.jump)
        post_cocoa_key("\x1b", 53, True)
        self.until(lambda: not control.active, "Esc 未退出操作模式")
        self.assertIsNone(control.hint)

    def test_switching_apps_stops_control_and_restacking_stays_in_background(self):
        control = self.enter_control()
        post_cocoa_key("a", 0, True)
        self.until(lambda: Qt.Key_A in control.keys, "控制模式未收到 A")
        # Give another process focus without selecting any of the user's windows.
        other = QProcess()
        other.start(sys.executable, ["-c", """
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication([])
window = QWidget(None, Qt.FramelessWindowHint)
window.resize(32, 32)
window.show()
window.raise_()
window.activateWindow()
QTimer.singleShot(10000, app.quit)
app.exec()
"""])
        self.addCleanup(other.waitForFinished, 3000)
        self.addCleanup(other.terminate)
        self.until(lambda: not control.active and self.app.applicationState() == Qt.ApplicationInactive,
                   "切换应用后未停止控制")
        self.assertFalse(control.keys)
        self.pet.reveal_on_desktop()
        raise_overlay(self.back)
        raise_overlay(self.pet)
        QTest.qWait(200)
        self.assertEqual(other.state(), QProcess.Running)
        self.assertFalse(cocoa_message(cocoa_app(), b"isActive", ct.c_bool))
        self.assertFalse(cocoa_message(cocoa_window(self.pet), b"hasShadow", ct.c_bool))

    def press_actor(self):
        point = world_anchor(self.pet, "chest").toPoint()
        self.assertIs(self.app.topLevelAt(point), self.pet)
        self.cursor = point
        self.pet.cocoa_pointer.refresh()
        self.assertFalse(cocoa_ignores_mouse(self.pet))
        QTest.mousePress(self.pet, Qt.LeftButton, pos=self.pet.mapFromGlobal(point))
        self.assertEqual(self.pet.mode, "held")
        self.assertIs(QWidget.mouseGrabber(), self.pet)

    def release_actor(self):
        QTest.mouseRelease(self.pet, Qt.LeftButton, pos=self.pet.mapFromGlobal(self.cursor))

    def lift(self):
        # Resolve Chinese fallback glyphs before timing the first countdown
        # frame on a fresh macOS runner. Keep the actual hold on the real clock.
        self.pet.fontMetrics().horizontalAdvance("固定位置 2.0s")
        self.press_actor()
        self.move_pointer(self.cursor-QPoint(0, 120))
        self.assertFalse(cocoa_ignores_mouse(self.pet))
        self.pet.timer.start()
        self.until(lambda: self.pet.pin_hold.origin is not None, "拎起后未开始计时")
        self.until(lambda: self.pet.pin_hold.progress is not None, "拎起后未显示固定倒计时")

    def test_mask_respects_transparency_with_both_facings_and_carrying_states(self):
        """校验实际屏幕上的 Qt 窗体路由和物理像素遮罩。"""
        pet = self.pet
        for carrying in (False, True):
            pet.carry_files(carrying)
            for facing in (1, -1):
                with self.subTest(carrying=carrying, facing=facing):
                    pet.facing = facing
                    pet.rig.step(.14, 1, 0., 0.)
                    pet.redraw()
                    QTest.qWait(50)
                    corner = pet.mapToGlobal(QPoint(8, 8))
                    bounds = pet.body_region.boundingRect()
                    center = world_anchor(pet, "chest").toPoint()
                    ears = pet.mapToGlobal(QPoint(bounds.center().x(), bounds.top()+12))
                    for point, widget in ((corner, self.back), (ears, self.back), (center, pet)):
                        self.cursor = point
                        post_cocoa_mouse_move(self.back, point)
                        number = cocoa_message(cocoa_window(widget), b"windowNumber", ct.c_long)
                        self.until(lambda: cocoa_ignores_mouse(pet) == (widget is self.back)
                                   and cocoa_mouse_target(point) == number,
                                   f"鼠标位置 {point} 的原生窗口路由不正确", timeout=.5)
                    self.assertFalse(pet.mask().isEmpty())
                    mask = QImage(pet.frame.size(), QImage.Format_ARGB32_Premultiplied)
                    mask.setDevicePixelRatio(pet.frame.devicePixelRatio())
                    mask.fill(Qt.transparent)
                    painter = QPainter(mask)
                    painter.setClipRegion(pet.mask())
                    painter.fillRect(pet.rect(), Qt.white)
                    painter.end()
                    alpha = bytes(pet.frame.constBits())[3::4]
                    coverage = bytes(mask.constBits())[3::4]
                    self.assertTrue(any(0 < a < 255 for a in alpha))
                    self.assertFalse(any(a and not covered for a, covered in zip(alpha, coverage)))

    def test_countdown_restarts_and_pin_survives_resize_and_passthrough(self):
        self.lift()
        pet = self.pet
        self.assertEqual(pet.mode, "held")
        work_area = pet.display.availableGeometry().translated(-pet.pos()).intersected(pet.rect())
        timer = pet.pin_countdown_rect(work_area)
        self.assertFalse(timer.isEmpty())
        self.assertTrue(pet.mask().contains(timer.center()))
        self.assertFalse(pet.body_region.contains(timer.center()))

        self.move_pointer(self.cursor+QPoint(28, 0))
        self.until(lambda: pet.pin_hold.progress is None, "移动后倒计时仍在继续", timeout=.5)
        self.until(lambda: pet.pin_hold.progress is not None, "移动后没有重新计时")
        restarted = pet.pin_hold.since
        self.until(lambda: pet.mode == "pinned", "倒计时结束后仍未固定")
        self.assertGreaterEqual(time.monotonic()-restarted, 4.)
        self.assertIsNone(QWidget.mouseGrabber())
        self.release_actor()
        self.assertEqual(pet.mode, "pinned")
        anchor = QPointF(pet.pin.anchor)

        self.move_pointer((world_anchor(pet, "shoulder", 1)+QPointF(30, 5)).toPoint())
        self.until(lambda: pet.pin.weight > .6, "空闲手未响应靠近的鼠标")
        pet.set_character_size(60)
        self.assertLess((pet.root+pet.held_offset()-anchor).manhattanLength(), .01)
        pet.set_character_size(100)
        pet.set_mouse_passthrough(True)
        self.until(lambda: pet.pin.side is None, "鼠标穿透时手还在追踪指针")
        self.assertTrue(cocoa_ignores_mouse(pet))
        self.assertEqual(pet.pin.anchor, anchor)
        pet.set_mouse_passthrough(False)
        self.press_actor()
        self.assertIsNone(pet.pin)
        self.release_actor()
        self.assertEqual(pet.mode, "fall")

    def test_angelina_broom_and_seat_have_independent_native_input(self):
        pet = self.pet
        pet.switch_role("予愿安洁莉娜")
        pet.rig.step(.18, 0, 0., 0., walk_broom=True)
        pet.redraw()
        broom = pet.background_layer
        self.assertTrue(QTest.qWaitForWindowExposed(broom, 3000))
        self.assertTrue(cocoa_ignores_mouse(broom))
        self.move_pointer(world_anchor(pet, "chest").toPoint())
        self.assertFalse(cocoa_ignores_mouse(pet))
        pet.set_flight_passthrough(True)
        self.assertTrue(cocoa_ignores_mouse(pet))
        pet.set_flight_passthrough(False)
        self.assertFalse(cocoa_ignores_mouse(pet))

        pet.start_rest()
        pet.advance_rest(.3, pet.rest_area())
        pet.redraw()
        bench = pet.background_layer
        self.assertTrue(QTest.qWaitForWindowExposed(bench, 3000))
        self.assertTrue(cocoa_ignores_mouse(bench))
        empty_seat = visible_region(bench.source, bench.size()).translated(bench.pos()-pet.pos()) - pet.mask()
        self.assertFalse(empty_seat.isEmpty())
        at = pet.mapFromGlobal(world_anchor(pet, "chest").toPoint())
        self.assertTrue(pet.mask().contains(at))
        self.move_pointer(pet.mapToGlobal(at))
        QTest.mouseClick(pet, Qt.LeftButton, pos=at)
        self.assertEqual(pet.mode, "rise")

    def test_angelina_passes_fringe_and_broom_clicks_to_the_window_behind(self):
        pet = self.pet
        pet.switch_role("予愿安洁莉娜")
        # Switching a walking character now aligns it to the screen edge.
        # Keep all three hit-test regions over the receiving window.
        self.center_over_back_window()
        back = cocoa_window(self.back)
        window = cocoa_window(pet)
        level = cocoa_message(window, b"level", ct.c_long)
        cocoa_message(back, b"setLevel:", None, (ct.c_long, level-1))
        cocoa_message(back, b"orderFrontRegardless", None)
        back_number = cocoa_message(back, b"windowNumber", ct.c_long)
        pet_number = cocoa_message(window, b"windowNumber", ct.c_long)

        for facing in (-1, 1):
            with self.subTest(facing=facing):
                pet.facing = facing
                pet.rig.step(.18, 0, 0., 0., walk_broom=True)
                pet.redraw()
                QTest.qWait(50)
                prop = pet.background_layer
                broom = visible_region(prop.composed_frame(), prop.size()).translated(prop.pos()-pet.pos())
                bounds = QRegion(self.back.geometry().translated(-pet.pos()).intersected(pet.rect()))
                body = pet.input_region
                for region in (broom-body, pet.mask()-body, bounds-pet.mask()-broom):
                    sample = region.intersected(bounds)
                    self.assertFalse(sample.isEmpty())
                    self.cursor = world_anchor(pet, "chest").toPoint()
                    post_cocoa_mouse_move(self.back, self.cursor)
                    self.until(lambda: not cocoa_ignores_mouse(pet) and cocoa_mouse_target(self.cursor) == pet_number,
                               "光标回到角色本体时没有恢复点击", timeout=.35)
                    self.cursor = pet.mapToGlobal(sample.begin().center())
                    post_cocoa_mouse_move(pet, self.cursor)
                    self.until(lambda: cocoa_ignores_mouse(pet) and cocoa_mouse_target(self.cursor) == back_number,
                               "透明区域的点击没有穿到后面的窗体", timeout=.35)

    def test_enabling_passthrough_cancels_a_running_hold_countdown(self):
        self.lift()
        pet = self.pet
        pet.set_mouse_passthrough(True)
        self.assertEqual(pet.mode, "fall")
        self.assertIsNone(pet.pin_hold.progress)
        self.assertIsNone(pet.pin)
        self.assertIsNone(QWidget.mouseGrabber())
        self.release_actor()
        self.until(lambda: pet.mode == "walk", "取消抓取后未落地并恢复行走")

    def test_tickle_and_context_release_on_a_pinned_window(self):
        pet = self.pet
        pet.mode, pet.grip, pet.side = "pinned", CHEST, 0
        pet.rig.walk(False)
        pet.pin = PinnedPose(world_anchor(pet, "chest"))
        anchor = QPointF(pet.pin.anchor)
        pet.pin.advance(pet, QPointF(self.cursor), .03, time.monotonic())
        pet.redraw()
        midpoint = ((world_anchor(pet, "chest")+world_anchor(pet, "hip"))*.5).toPoint()
        left, right = midpoint-QPoint(12, 0), midpoint+QPoint(12, 0)
        self.assertIs(self.app.topLevelAt(left), pet)
        self.assertIs(self.app.topLevelAt(right), pet)
        self.move_pointer(left)
        self.move_pointer(right)
        self.assertIsNone(pet.tickle_started, "单次划动误触发挠痒")
        for point in (left, right, left, right, left, right):
            self.move_pointer(point)
            QTest.qWait(25)
        self.assertIsNotNone(pet.tickle_started, "在躯干上快速往返未触发挠痒")
        pet.timer.start()
        self.until(lambda: pet.tickle_started is None, "挠痒反应未结束")
        self.assertEqual(pet.mode, "pinned")
        self.assertLess((world_anchor(pet, "chest")-anchor).manhattanLength(), .01)

        chosen = []

        def select_unpin():
            menu = self.app.activePopupWidget()
            if not isinstance(menu, QMenu):
                return
            for action in menu.actions():
                if action.text() == "解除固定" and action.isEnabled():
                    chosen.append(action.text())
                    menu.setActiveAction(action)
                    QTest.keyClick(menu, Qt.Key_Return)
                    break
            else:
                menu.close()

        timer = QTimer(pet)
        timer.timeout.connect(select_unpin)
        timer.start(20)
        deadline = QTimer(pet)
        deadline.setSingleShot(True)
        deadline.timeout.connect(lambda: self.app.activePopupWidget() and self.app.activePopupWidget().close())
        deadline.start(1500)
        try:
            local = pet.mapFromGlobal(world_anchor(pet, "chest").toPoint())
            event = QContextMenuEvent(QContextMenuEvent.Mouse, local, pet.mapToGlobal(local))
            QApplication.sendEvent(pet, event)
        finally:
            deadline.stop()
            timer.stop()
        self.assertEqual(chosen, ["解除固定"])
        self.assertEqual(pet.mode, "fall")


if __name__ == "__main__":
    unittest.main()
