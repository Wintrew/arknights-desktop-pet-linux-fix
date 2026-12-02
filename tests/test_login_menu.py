import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication, QMenu

from pet import Amiya


class LoginMenuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.settings = QSettings(str(Path(temp) / "profile.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))

    def pet(self, **options):
        pet = Amiya(**options)
        pet.timer.stop()
        self.addCleanup(lambda: pet.rig.close())
        self.addCleanup(pet.close)
        return pet

    def with_menu(self, pet, select):
        class Menu(QMenu):
            def exec(self, pos):
                select({action.text(): action for action in self.actions()})
        with patch("pet.QMenu", Menu):
            pet.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(), QPoint()))

    def test_wanqing_from_menu_is_restored_for_owner_only(self):
        self.settings.setValue("role", "已经移除的干员")
        home = self.pet()
        self.assertEqual(home.rig.name, "阿米娅")
        def choose(actions):
            roles = actions["切换角色"].menu().actions()
            next(action for action in roles if action.text() == "万顷").trigger()
        self.with_menu(home, choose)
        self.assertEqual(home.windowTitle(), "万顷")
        self.assertEqual(self.pet().rig.name, "万顷")
        visitor = self.pet(role="塞雷娅", owner="访客")
        self.assertEqual(visitor.rig.name, "塞雷娅")
        self.with_menu(visitor, lambda actions: self.assertNotIn("开机启动", actions))
        self.assertEqual(self.settings.value("role"), "万顷")

    def test_each_menu_reads_registration_and_toggles_it(self):
        home = self.pet()
        for enabled in (False, True):
            with (self.subTest(enabled=enabled),
                  patch("pet.autostart.is_enabled", return_value=enabled),
                  patch("pet.autostart.set_enabled") as update):
                def toggle(actions):
                    action = actions["开机启动"]
                    self.assertEqual(action.isChecked(), enabled)
                    action.trigger()
                self.with_menu(home, toggle)
                update.assert_called_once_with(not enabled)
