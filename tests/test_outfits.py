"""End-to-end wardrobe checks with actual Spine rigs and isolated preferences."""
from contextlib import closing
import math
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from deskpet.animation import role_assets
from deskpet.animation.outfit_bindings import OUTFIT_PROFILES
from deskpet.animation.outfits import CATEGORY_BY_ROLE, CATEGORIES, CLOUD_STUDIO, outfit_available, outfit_choices
from deskpet.animation.portraits import portrait
from deskpet.animation.rig import Rig
from deskpet.animation.roster import ROSTER
from deskpet.desktop.window_hang import WindowHang
from deskpet.network.roaming_ui import RoamingDesktop
from pet import Amiya


class OutfitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.settings = QSettings(str(self.root / "wardrobe.ini"), QSettings.IniFormat)
        self.enterContext(patch("pet.QSettings", return_value=self.settings))

    def pet(self, **kwargs):
        pet = Amiya(**kwargs)
        self.addCleanup(lambda: pet.rig.close())
        self.addCleanup(pet.close)
        pet.timer.stop()
        return pet

    def preview_role(self, pet, role):
        pet.show_role_picker()
        picker = pet.role_picker
        picker.roles.setCurrentItem(picker.roles.findItems(role, Qt.MatchExactly)[0])
        return picker

    def test_every_outfit_has_one_owner_and_a_matching_front_and_back(self):
        self.assertEqual(set(CATEGORY_BY_ROLE), set(ROSTER))
        self.assertEqual(set(CATEGORIES), set(CATEGORY_BY_ROLE.values()))
        self.assertEqual({r for r, c in CATEGORY_BY_ROLE.items() if c == "联动"},
                         {r for r, p in ROSTER.items() if not p.asset.startswith("build_char_")})
        seen = set()
        for name in ROSTER:
            choices = outfit_choices(name)
            self.assertEqual(choices[0], ("", "默认服装"))
            for key, title in choices[1:]:
                with self.subTest(role=name, outfit=title):
                    self.assertNotIn(key, seen)
                    seen.add(key)
                    self.assertTrue(outfit_available(name, key))
                    self.assertEqual(portrait(name, key).width(), 144)
                    hang = WindowHang(name, outfit=key)
                    self.assertTrue(hang.available)
                    self.assertEqual(hang.path.stem, key)
                    with closing(Rig(name, .6, outfit=key)) as rig:
                        self.assertEqual(rig.name, name)
                        self.assertEqual(rig.profile.asset, key)
                        rig.step(.3, 0, 0., 0., redraw=False)
                        self.assertGreater(rig.walk_speed, 0.)
                        rig.walk(False)
                        rig.step(.4, 0, 0., 0., hands=1.)
                        self.assertTrue(any(rig.frame.constBits()[3::4]))
                        for side in rig.profile.hand_sides:
                            self.assertTrue(math.isfinite(rig.palm(side).x()))
                        rig.step(.1, 0, 0., 0., dance=(1., 1., 1., .9, 0., 0.), turn=.5)
                        self.assertEqual(rig.turn_view.back.path.stem, key)
                        self.assertTrue(rig.turn_view.back.available)
                        for move, label in (("背身踏拍", "step"), ("背身回望", "glance")):
                            rig.step(.1, 0, 0., 0., dance=(1., 1., 1., .9, 0., 0.),
                                     rear_pose=(move, .5, .5))
                            rear = rig.turn_view.rear_view
                            self.assertTrue(rear.available)
                            self.assertEqual(rear.path.stem, f"{key.removeprefix('build_')}-{label}")
        self.assertNotIn(CLOUD_STUDIO, seen)
        self.assertEqual(seen | {CLOUD_STUDIO}, set(OUTFIT_PROFILES))

    def test_studio_skin_never_becomes_the_desktop_or_visitor_outfit(self):
        self.settings.setValue("outfits/build_char_4091_ulika", CLOUD_STUDIO)
        self.assertEqual(self.pet(role="尤里卡").rig.outfit, "")
        self.assertEqual(self.pet(role="尤里卡", owner="好友", outfit=CLOUD_STUDIO).rig.outfit, "")

    def test_applying_on_the_same_role_replaces_the_rig_and_survives_relaunch(self):
        pet = self.pet()
        first = pet.rig
        pet.show_role_picker()
        picker = pet.role_picker
        picker.outfits.setCurrentRow(1)
        self.assertIs(pet.rig, first)
        picker.apply_button.click()
        chosen = outfit_choices("阿米娅")[1][0]
        self.assertIsNone(first.handle)
        self.assertEqual(pet.rig.outfit, chosen)
        self.assertEqual(self.pet().rig.outfit, chosen)
        pet.select_home_role("万顷")
        pet.show_role_picker()
        picker = pet.role_picker
        picker.roles.setCurrentItem(picker.roles.findItems("阿米娅", Qt.MatchExactly)[0])
        self.assertEqual(picker.preview.rig.outfit, chosen)
        picker.outfits.setCurrentRow(0)
        picker.reject()
        self.assertEqual(pet.rig.name, "万顷")
        self.assertEqual(self.pet(role="阿米娅").rig.outfit, chosen)
        pet.select_home_role("阿米娅", "")
        self.assertEqual(self.pet().rig.outfit, "")

    def test_default_outfit_for_another_role_survives_cancel_and_can_be_cleared(self):
        preferred, last = (asset for asset, _ in outfit_choices("阿米娅")[1:3])
        # An existing installation only recorded the last applied outfit.
        self.settings.setValue("role", "万顷")
        self.settings.setValue("outfits/build_char_002_amiya", last)
        pet = self.pet()
        original = pet.rig
        picker = self.preview_role(pet, "阿米娅")
        self.assertEqual(picker.preview.rig.outfit, last)
        self.assertFalse(picker.default_button.isChecked())
        picker.outfits.setCurrentRow(1)
        picker.default_button.click()
        self.assertTrue(picker.isVisible())
        self.assertTrue(picker.default_button.isChecked())
        self.assertIsNone(picker.role)
        self.assertIs(pet.rig, original)
        self.assertEqual(self.settings.value("role"), "万顷")
        self.assertEqual(self.pet(role="阿米娅").rig.outfit, preferred)
        picker.outfits.setCurrentRow(0)
        picker.reject()

        picker = self.preview_role(pet, "阿米娅")
        self.assertEqual(picker.preview.rig.outfit, preferred)
        self.assertTrue(picker.default_button.isChecked())
        picker.default_button.click()
        self.assertTrue(picker.isVisible())
        self.assertFalse(picker.default_button.isChecked())
        picker.reject()
        self.assertIs(pet.rig, original)
        picker = self.preview_role(pet, "阿米娅")
        self.assertEqual(picker.preview.rig.outfit, last)
        picker.reject()

    def test_default_outfit_takes_priority_on_restart_and_local_visits_after_a_temporary_switch(self):
        preferred, temporary = (asset for asset, _ in outfit_choices("阿米娅")[1:3])
        home = Amiya()
        desk = RoamingDesktop(home, identity_directory=self.root / "identity")
        self.addCleanup(desk.close)
        home.timer.stop()
        home.select_home_role("阿米娅", preferred)
        picker = self.preview_role(home, "阿米娅")
        picker.default_button.click()
        picker.outfits.setCurrentRow(2)
        picker.apply_button.click()
        self.assertEqual(home.rig.outfit, temporary)
        picker = self.preview_role(home, "阿米娅")
        self.assertEqual(picker.preview.rig.outfit, preferred)
        self.assertTrue(picker.default_button.isChecked())
        self.assertFalse(picker.outfits.currentItem().data(Qt.UserRole))
        self.assertTrue(picker.outfits.item(2).data(Qt.UserRole))
        picker.reject()
        self.assertEqual(self.pet().rig.outfit, preferred)
        self.assertEqual(self.pet(role="阿米娅", owner="好友", outfit=temporary).rig.outfit, temporary)

        home.select_home_role("万顷")
        home.show()
        desk.set_local_visits(True)
        with patch("deskpet.network.roaming_ui.installed_roles", return_value=("阿米娅",)):
            desk.local_visit_tick()
        guest, = desk.local_guests
        self.assertEqual((guest.rig.name, guest.rig.outfit), ("阿米娅", preferred))

    def test_original_outfit_is_an_explicit_default_distinct_from_no_preference(self):
        alternate = outfit_choices("阿米娅")[1][0]
        pet = self.pet()
        pet.select_home_role("阿米娅", alternate)
        picker = self.preview_role(pet, "阿米娅")
        picker.outfits.setCurrentRow(0)
        picker.default_button.click()
        picker.reject()
        self.assertEqual(pet.rig.outfit, alternate)
        restarted = self.pet()
        self.assertEqual(restarted.rig.outfit, "")
        picker = self.preview_role(restarted, "阿米娅")
        picker.default_button.click()
        picker.reject()
        self.assertEqual(self.pet().rig.outfit, alternate)

    def test_missing_and_unreadable_outfits_cannot_be_set_as_default(self):
        pet = self.pet()
        missing = outfit_choices("阿米娅")[1][0]
        with (
            patch("deskpet.desktop.role_picker.outfit_available",
                  side_effect=lambda role, asset: asset != missing and outfit_available(role, asset)),
            patch("deskpet.desktop.role_picker.copied_archive", return_value=None),
        ):
            picker = self.preview_role(pet, "阿米娅")
            picker.outfits.setCurrentRow(1)
            self.assertIsNone(picker.preview.rig)
            self.assertFalse(picker.default_button.isEnabled())
        with patch("deskpet.desktop.role_preview.Rig", side_effect=RuntimeError("模型无法读取")):
            picker.outfits.setCurrentRow(2)
        self.assertIsNone(picker.preview.rig)
        self.assertFalse(picker.default_button.isEnabled())
        picker.outfits.setCurrentRow(0)
        self.assertTrue(picker.default_button.isEnabled())
        picker.reject()
        self.assertEqual(self.pet().rig.outfit, "")

    def test_invalid_default_outfit_falls_back_to_the_last_applied_skin(self):
        last = outfit_choices("阿米娅")[1][0]
        self.settings.setValue("outfits/build_char_002_amiya", last)
        for value in ("../elsewhere", outfit_choices("万顷")[1][0], ["a"]):
            with self.subTest(value=value):
                self.settings.setValue("defaultOutfits/build_char_002_amiya", value)
                self.assertEqual(self.pet().rig.outfit, last)

    def test_unknown_or_unrelated_outfit_falls_back_for_visitors_and_saved_settings(self):
        for value in ("../elsewhere", outfit_choices("万顷")[1][0], ["a"]):
            self.assertFalse(outfit_available("阿米娅", value))
            self.settings.setValue("outfits/build_char_002_amiya", value)
            self.assertEqual(self.pet().rig.outfit, "")
            self.assertEqual(self.pet(role="阿米娅", owner="访客", outfit=value).rig.outfit, "")

    def test_installed_legacy_pack_can_be_upgraded_offline_and_is_not_downgraded(self):
        name = "万顷"
        key = outfit_choices(name)[1][0]
        legacy = self.root / "legacy"
        legacy.mkdir()
        for path in role_assets.required_role_files(name):
            shutil.copyfile(role_assets.ASSET_ROOT / path, legacy / path)
        old = role_assets.build_role_pack(name, self.root / "old", assets=legacy)
        packs = self.root / "packs"
        role_assets.build_role_pack(name, packs, assets=role_assets.ASSET_ROOT)
        self.enterContext(patch.object(role_assets, "ASSET_ROOT", self.root / "empty"))
        self.enterContext(patch.object(role_assets, "pack_directory", return_value=packs))
        self.enterContext(patch.object(role_assets, "urlopen", side_effect=AssertionError))
        role_assets.install_role_pack(name, old)
        self.assertTrue(role_assets.role_available(name))
        self.assertFalse(outfit_available(name, key))
        self.assertTrue(role_assets.prepare_role(name, outfit=key))
        role_assets.install_role_pack(name, old)
        self.assertTrue(outfit_available(name, key))
        with closing(Rig(name, outfit=key)) as rig:
            rig.step(.3, 0, 0., 0., hands=1.)
            self.assertTrue(any(rig.frame.constBits()[3::4]))
