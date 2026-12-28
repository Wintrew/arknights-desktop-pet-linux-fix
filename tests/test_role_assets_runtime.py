import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, QSettings, QThreadPool
from PySide6.QtWidgets import QApplication

from deskpet.animation import role_assets
from deskpet.animation.backview import BackView
from deskpet.animation.operator_effects import TALULAH
from deskpet.animation.outfits import outfit_available, outfit_choices
from deskpet.desktop.role_picker import RolePicker
from deskpet.desktop.window_hang import WindowHang
from pet import Amiya


class RoleAssetsRuntimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.original = role_assets.ASSET_ROOT
        self.bundled = temp / "assets"
        self.packs = temp / "role-packs"
        self.enterContext(patch.object(role_assets, "ASSET_ROOT", self.bundled))
        self.enterContext(patch.object(role_assets, "pack_directory", return_value=self.packs))
        self.settings = QSettings(str(temp / "settings.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))

    def bundle_rig(self, role):
        for name in role_assets.required_role_files(role):
            target = self.bundled / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.original / name, target)

    def make_pet(self, role=None):
        pet = Amiya(role, size=80)
        pet.timer.stop()
        self.addCleanup(pet.rig.close)
        self.addCleanup(pet.close)
        return pet

    def test_picker_imports_local_zips_on_open_and_refresh_without_removing_files(self):
        self.bundle_rig("阿米娅")
        shutil.copytree(self.original / "portrait-previews", self.bundled / "portrait-previews")
        source = self.packs.parent / "source"
        source.mkdir()
        for name in role_assets.required_role_files("万顷"):
            (source / name).write_bytes(name.encode())
        archive = role_assets.build_role_pack("万顷", self.packs, assets=source)
        original = archive.read_bytes()
        action = "char_4182_oblvns"
        action_zip = role_assets.ROOT / role_assets.PACK_REPOSITORY_PATH / role_assets.pack_filename(action)
        shutil.copyfile(action_zip, self.packs / action_zip.name)
        self.enterContext(patch.object(role_assets, "urlopen", side_effect=AssertionError))
        picker = RolePicker("阿米娅", QRect(0, 0, 1024, 680))
        self.addCleanup(picker.close)

        def finish_import():
            self.assertTrue(QThreadPool.globalInstance().waitForDone(3000))
            self.app.processEvents()
            self.assertIsNone(picker.task)
            self.assertIsNone(picker.role)

        finish_import()
        self.assertTrue(role_assets.role_available("万顷"))
        self.assertTrue(role_assets.role_available(action))
        self.assertFalse(role_assets.role_available("丰川祥子"))
        self.assertEqual(role_assets.action_source(action).parent, self.packs / ".installed-v2" / action)
        self.assertEqual((self.packs / action_zip.name).read_bytes(), action_zip.read_bytes())
        self.assertEqual(archive.read_bytes(), original)
        with patch.object(role_assets, "_unpack") as unpack:
            picker.refresh.click()
            finish_import()
            unpack.assert_not_called()

        broken = self.packs / role_assets.pack_filename("缪尔赛思")
        broken.write_bytes(b"bad zip")
        outfit = outfit_choices("万顷")[1][0]
        for suffix in ("atlas", "skel", "png"):
            (source / f"{outfit}.{suffix}").write_bytes(suffix.encode())
        role_assets.build_role_pack("万顷", self.packs, assets=source)
        updated = archive.read_bytes()
        picker.refresh.click()
        finish_import()
        self.assertTrue(outfit_available("万顷", outfit))
        self.assertEqual(archive.read_bytes(), updated)
        self.assertEqual(broken.read_bytes(), b"bad zip")
        self.assertIn("缪尔赛思", picker.message.text())
        self.assertIn("已导入 1 个", picker.message.text())

    def test_slim_install_recovers_saved_role_and_loads_copied_costume(self):
        for name in role_assets.BUILTIN_ROLES:
            self.bundle_rig(name)
        self.assertEqual(role_assets.installed_roles(), role_assets.BUILTIN_ROLES)
        self.settings.setValue("role", "大肥鱼")
        pet = self.make_pet()
        self.assertEqual(pet.rig.name, "阿米娅")

        role_assets.build_role_pack("大肥鱼", self.packs, assets=self.original)
        self.assertTrue(role_assets.prepare_role("大肥鱼"))
        pet.select_home_role("大肥鱼")
        self.addCleanup(pet.rig.close)
        self.assertEqual(pet.rig.name, "大肥鱼")
        self.assertTrue(WindowHang("大肥鱼").available)
        self.assertFalse(BackView("大肥鱼").frame(0.5).isNull())
        self.assertFalse(BackView("大肥鱼", "背身踏拍").frame(0.5).isNull())

    def test_missing_optional_images_skip_skill_and_drop_from_window(self):
        self.bundle_rig(TALULAH)
        pet = self.make_pet(TALULAH)
        pet.effects.ready_at = 0.
        pet.redraw()
        self.assertTrue(pet.effects.target.isEmpty())
        self.assertIsNone(pet.effects.rain)
        self.assertTrue(BackView(TALULAH, "背身踏拍").frame(0.5).isNull())

        pet.mode = "perch"
        pet.perch_progress = 1.
        pet.start_window_descent()
        self.assertEqual(pet.mode, "fall")
        self.assertIsNone(pet.descent)
