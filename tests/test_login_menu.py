import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from deskpet.animation.outfits import default_outfit, outfit_choices, set_default_outfit
from deskpet.animation.roster import ROSTER
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


class LoginMenuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """创建菜单、角色选择器和设置测试共用的 Qt 应用。"""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        """将桌宠配置替换为独立的临时设置文件。"""
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.settings = QSettings(str(Path(temp) / "profile.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))

    def pet(self, **options):
        """创建桌宠测试角色，停止其自动计时并登记清理。"""
        pet = Amiya(**options)
        pet.timer.stop()
        self.addCleanup(lambda: pet.rig.close())
        self.addCleanup(pet.close)
        self.addCleanup(lambda: pet.settings_dialog and pet.settings_dialog.close())
        return pet

    def with_menu(self, pet, select):
        """在模拟右键菜单里执行测试选项回调。"""
        class Menu(QMenu):
            def exec(self, pos):
                """将菜单项按文本索引后交给测试回调处理。"""
                return select({action.text(): action for action in self.actions()})
        with patch("pet.QMenu", Menu):
            pet.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))

    def test_wanqing_from_menu_is_restored_for_owner_only(self):
        """验证本机角色切到万顷后可以恢复，远端访客沿用自己的角色。"""
        self.settings.setValue("role", "已经移除的干员")
        home = self.pet()
        self.assertEqual(home.rig.name, "阿米娅")
        def choose(actions):
            """从独立设置窗口打开角色选择器。"""
            actions["设置"].trigger()
            home.settings_dialog.role.click()
        self.with_menu(home, choose)
        picker = home.role_picker
        self.addCleanup(lambda: home.role_picker and home.role_picker.close())
        self.assertTrue(home.menu_open)
        self.app.processEvents()
        roles = picker.roles
        self.assertEqual(roles.count(), len(ROSTER))
        self.assertEqual(roles.currentItem().text(), "阿米娅")
        for row in range(roles.count()):
            item = roles.item(row)
            self.assertFalse(item.data(Qt.DecorationRole).isNull(), item.text())
        choice = roles.findItems("万顷", Qt.MatchExactly)[0]
        roles.scrollToItem(choice)
        QTest.mouseClick(roles.viewport(), Qt.LeftButton, pos=roles.visualItemRect(choice).center())
        self.assertIs(home.role_picker, picker)
        self.assertEqual(home.rig.name, "阿米娅")
        self.assertEqual(picker.name_label.text(), "万顷")
        picker.apply_button.click()
        self.assertIsNone(home.role_picker)
        self.assertFalse(home.menu_open)
        self.assertEqual(home.windowTitle(), "万顷")
        self.assertEqual(self.pet().rig.name, "万顷")
        visitor = self.pet(role="塞雷娅", owner="访客")
        self.assertEqual(visitor.rig.name, "塞雷娅")
        def check_guest(actions):
            """检查访客菜单只有允许的动作且不出现设置子菜单。"""
            self.assertEqual({text for text, action in actions.items() if action.isEnabled() and not action.isSeparator()},
                             {"坐下休息", "后空翻", "坐上轮椅", "送回主人身边"})
            self.assertFalse(actions["单人操作"].isEnabled())
            self.assertFalse(any(action.menu() for action in actions.values()))
        self.with_menu(visitor, check_guest)
        self.assertEqual(self.settings.value("role"), "万顷")

    def test_quick_outfit_change_keeps_seat_and_explicit_default(self):
        home = self.pet()
        home.show()
        home.start_rest()
        seat = home.bench
        preferred, temporary = (key for key, _ in outfit_choices("阿米娅")[1:3])
        set_default_outfit(self.settings, "阿米娅", preferred)

        def select(actions):
            skins = {a.data(): a for a in actions["切换皮肤"].menu().actions()}
            self.assertTrue(skins[""].isChecked())
            self.assertFalse(skins[""].isEnabled())
            self.assertIn("默认", skins[preferred].text())
            self.assertFalse(skins[temporary].icon().isNull())
            return skins[temporary]

        self.with_menu(home, select)
        self.assertEqual(home.rig.outfit, temporary)
        self.assertIs(home.bench, seat)
        self.assertEqual(home.mode, "rest")
        self.assertIsNone(home.role_picker)
        self.assertEqual(default_outfit(self.settings, "阿米娅"), preferred)
        self.assertEqual(self.pet().rig.outfit, preferred)
        set_default_outfit(self.settings, "阿米娅", None)
        self.assertEqual(self.pet().rig.outfit, temporary)

    def test_quick_outfit_blocks_missing_skins_and_omits_single_outfit_menu(self):
        home = self.pet()
        original = home.rig

        def select_missing(actions):
            missing = actions["切换皮肤"].menu().actions()[1]
            self.assertIn("未安装", missing.text())
            self.assertFalse(missing.isEnabled())
            return missing

        with patch("pet.outfit_available", side_effect=lambda role, asset: not asset):
            self.with_menu(home, select_missing)
        self.assertIs(home.rig, original)
        self.assertFalse(self.settings.contains("role"))
        single = next(name for name in ROSTER if len(outfit_choices(name)) == 1)
        self.with_menu(self.pet(role=single), lambda actions: self.assertNotIn("切换皮肤", actions))

    def test_dance_choice_can_be_set_before_playback(self):
        """验证尚未开启系统音频采集时也能选择固定舞步。"""
        home = self.pet()
        def choose(actions):
            """检查当前舞步选择，并在菜单中切换到背身踏拍。"""
            actions["设置"].trigger()
            moves = home.settings_dialog.moves
            self.assertEqual(moves.currentText(), "自动编舞")
            moves.setCurrentText("背身踏拍")
        self.with_menu(home, choose)
        self.assertEqual(home.dance_choice, "背身踏拍")
        self.assertIsNone(home.music)

    def test_role_picker_cancel_and_confirm_with_keyboard(self):
        """验证用键盘取消或确认角色选择时得到相应结果。"""
        home = self.pet(role="阿米娅")
        self.addCleanup(lambda: home.role_picker and home.role_picker.close())
        home.show_role_picker()
        self.app.processEvents()
        QTest.keyClick(home.role_picker.roles, Qt.Key_Escape)
        self.assertIsNone(home.role_picker)
        self.assertEqual(home.rig.name, "阿米娅")

        home.show_role_picker()
        self.app.processEvents()
        roles = home.role_picker.roles
        QTest.keyClick(roles, Qt.Key_Right)
        name = roles.currentItem().text()
        self.assertNotEqual(name, "阿米娅")
        QTest.keyClick(roles, Qt.Key_Return)
        self.assertIsNone(home.role_picker)
        self.assertEqual(home.rig.name, name)

    def test_each_menu_reads_registration_and_toggles_it(self):
        """验证每次打开菜单都会读取真实注册状态，切换时提交相反的值。"""
        home = self.pet()
        for enabled in (False, True):
            with (self.subTest(enabled=enabled),
                  patch("deskpet.desktop.autostart.is_enabled", return_value=enabled),
                  patch("deskpet.desktop.autostart.set_enabled") as update):
                def toggle(actions):
                    """核对开机启动菜单的勾选状态，再触发切换。"""
                    actions["设置"].trigger()
                    dialog = home.settings_dialog
                    self.assertEqual(dialog.startup.isChecked(), enabled)
                    dialog.startup.click()
                    dialog.close()
                self.with_menu(home, toggle)
                update.assert_called_once_with(not enabled)

    def test_window_seating_switch_is_shared_and_survives_restart(self):
        """验证窗沿开关由本机和访客共享，重新创建角色后仍能恢复。"""
        home = self.pet()
        visitor = self.pet(owner="访客")
        host = RoamingDesktop(home, identity_directory=Path(self.settings.fileName()).parent / "identity")
        self.addCleanup(host.close)
        host.local_guests[visitor] = float("inf")
        visitor.desktop = host
        self.assertTrue(home.window_seating_enabled)
        def toggle(actions):
            """核对一级动作与独立设置窗口，并关闭窗沿入座。"""
            self.assertEqual([name for name, action in actions.items() if action.menu()], ["切换皮肤"])
            actions["设置"].trigger()
            self.assertNotIn("允许坐上窗沿", actions)
            self.assertTrue({"坐下休息", "后空翻", "随音乐起舞", "退出桌宠"} <= actions.keys())
            self.assertTrue(home.settings_dialog.seating.isChecked())
            home.settings_dialog.seating.click()
        visitor.mode = "perch"
        with (patch.object(home, "clear_window_highlight") as home_clear,
              patch.object(visitor, "clear_window_highlight") as guest_clear,
              patch.object(visitor, "start_window_descent") as descend):
            self.with_menu(home, toggle)
            home_clear.assert_called_once()
            guest_clear.assert_called_once()
            descend.assert_called_once()
        self.assertFalse(home.window_seating_enabled)
        self.assertFalse(visitor.window_seating_enabled)
        restarted = self.pet()
        self.assertFalse(restarted.window_seating_enabled)
        restarted.show_settings().seating.click()
        self.assertTrue(self.pet().window_seating_enabled)

    def test_settings_reuse_live_fps_and_controls(self):
        """独立窗口可以调整帧率、表情和大小，关闭后重开保留上限。"""
        home = self.pet(size=100)
        self.with_menu(home, lambda actions: actions["设置"].trigger())
        dialog = home.settings_dialog
        self.assertIs(home.show_settings(), dialog)
        self.assertFalse(dialog.isModal())
        self.assertEqual(dialog.fps.currentData(), 60)
        dialog.fps.setCurrentText("45 FPS")
        self.assertEqual(home.frame_rate, 45)
        dialog.sizes.setCurrentIndex(dialog.sizes.findData(80))
        self.assertEqual(home.size_percent, 80)
        dialog.faces.setCurrentText("微笑")
        self.assertEqual(home.face_override, 1)
        dialog.faces.setCurrentText("随互动变化")
        self.assertIsNone(home.face_override)
        dialog.close()
        self.assertIsNone(home.settings_dialog)
        self.assertEqual(self.pet().show_settings().fps.currentData(), 45)

    def test_support_page_copies_group_and_opens_project_links(self):
        dialog = self.pet().show_settings()
        support = dialog.tabs.count()-1
        self.assertEqual(dialog.tabs.tabText(support), "帮助与支持")
        dialog.tabs.setCurrentIndex(support)
        dialog.copy_group.click()
        self.assertEqual(self.app.clipboard().text(), "978533157")
        self.assertEqual(dialog.copy_group.text(), "已复制")
        with patch("deskpet.desktop.settings.QDesktopServices.openUrl") as open_url:
            dialog.repository.click()
            dialog.open_release.click()
        self.assertEqual([call.args[0].toString() for call in open_url.call_args_list], [
            "https://github.com/tangjiewei0336/arknights-desktop-pet",
            "https://github.com/tangjiewei0336/arknights-desktop-pet/releases/latest",
        ])
        dialog.auto_update.click()
        self.assertFalse(self.settings.value("updates/automatic", type=bool))

    def test_release_notice_updates_the_settings_and_tray_links(self):
        home = self.pet()
        desk = RoamingDesktop(home, identity_directory=Path(self.settings.fileName()).parent / "identity")
        self.addCleanup(desk.close)
        dialog = home.show_settings()
        dialog.tabs.setCurrentIndex(dialog.tabs.count()-1)
        desk.updates.release_tag = "v2.5.0"
        desk.updates.status = "发现正式版 v2.5.0"
        desk.updates.changed.emit()
        self.assertEqual(dialog.update_status.text(), "发现正式版 v2.5.0")
        self.assertIn("v2.5.0", desk.tray_update.text())
        with patch("deskpet.desktop.updates.QDesktopServices.openUrl") as open_url:
            desk.tray_update.trigger()
            dialog.open_release.click()
            with patch.object(desk.tray, "isSystemTrayAvailable", return_value=False):
                desk.notify_update("v2.5.0")
            notice = desk.release_notice
            self.assertFalse(notice.isModal())
            self.assertEqual(open_url.call_count, 2)
            next(button for button in notice.buttons() if notice.buttonRole(button) == QMessageBox.AcceptRole).click()
        self.assertEqual([call.args[0].toString() for call in open_url.call_args_list], [
            "https://github.com/tangjiewei0336/arknights-desktop-pet/releases/tag/v2.5.0",
        ] * 3)
        home.show_settings(network=True)
        self.assertEqual(dialog.tabs.tabText(dialog.tabs.currentIndex()), "局域网与互信")

    def test_settings_persist_opacity_and_real_input_transparency(self):
        home = self.pet(size=60)
        home.show()
        dialog = home.show_settings()
        self.assertEqual(dialog.faces.count(), 7)
        dialog.faces.setCurrentText("惊讶")
        dialog.opacity.setCurrentIndex(dialog.opacity.findData(60))
        self.assertAlmostEqual(home.windowOpacity(), .6, delta=.01)
        dialog.passthrough.click()
        self.assertTrue(home.isVisible())
        self.assertTrue(home.windowFlags() & Qt.WindowTransparentForInput)
        self.assertFalse(home.acceptDrops())
        home.mode = "hover"
        home.hover_time = 1.2
        home.redraw()
        self.assertFalse(any(button.isVisible() for button in home.buttons))
        restarted = self.pet()
        self.assertEqual((restarted.face_override, restarted.opacity_percent), (9, 60))
        self.assertTrue(restarted.mouse_passthrough)
        dialog.passthrough.click()
        self.assertFalse(home.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(home.acceptDrops())

    def test_autostart_error_restores_switch(self):
        """开机注册操作失败时，开关应恢复为之前的状态。"""
        with (patch("deskpet.desktop.autostart.is_enabled", return_value=False),
              patch("deskpet.desktop.autostart.set_enabled", side_effect=OSError("denied")),
              patch("deskpet.desktop.settings.QMessageBox.warning") as warning):
            dialog = self.pet().show_settings()
            dialog.startup.click()
            warning.assert_called_once()
            self.assertFalse(dialog.startup.isChecked())
