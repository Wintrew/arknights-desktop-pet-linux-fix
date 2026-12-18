"""Wardrobe selection, filtering, and lifetime of the live Spine model."""
import os
from pathlib import Path
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu

from deskpet.animation.outfits import CATEGORIES, CATEGORY_BY_ROLE, outfit_choices
from deskpet.animation.roster import ROSTER
from deskpet.desktop.role_cards import DEFAULT_OUTFIT
from deskpet.desktop.role_picker import RolePicker


class WardrobeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def picker(self, *, size=(1024, 680), outfit="", selections=None):
        picker = RolePicker("阿米娅", QRect(0, 0, *size), outfit=outfit, selections=selections)
        self.addCleanup(picker.close)
        picker.show()
        self.app.processEvents()
        return picker

    def wait_for(self, condition):
        deadline = monotonic() + 2
        while not condition() and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertTrue(condition())

    def test_category_and_search_filter_together_and_empty_results_cannot_apply(self):
        picker = self.picker()
        self.assertEqual(picker.categories.count(), 1 + len(CATEGORIES))
        for row, category in enumerate(CATEGORIES, 1):
            picker.categories.setCurrentRow(row)
            self.app.processEvents()
            visible = {item.text() for item in picker.roles.findItems("", Qt.MatchContains)
                       if not item.isHidden()}
            self.assertEqual(visible, {role for role in ROSTER
                                       if CATEGORY_BY_ROLE.get(role, "联动") == category})
            if visible:
                self.assertIn(picker.name_label.text(), visible)
        picker.search.setText("一个不存在的名字")
        self.assertIsNone(picker.preview.rig)
        self.assertFalse(picker.apply_button.isEnabled())
        self.assertTrue(picker.empty.isVisible())
        picker.categories.setCurrentRow(0)
        picker.search.setText("阿米娅")
        self.assertEqual(picker.name_label.text(), "阿米娅")
        self.assertTrue(picker.apply_button.isEnabled())

    def test_kjerag_alters_use_their_canonical_names_and_classes(self):
        picker = self.picker()
        for query, name, category in (("领域银灰", "凛御银灰", "先锋"), ("初雪", "圣聆初雪", "术师")):
            with self.subTest(query=query):
                picker.search.setText(query)
                self.app.processEvents()
                self.assertEqual(picker.name_label.text(), name)
                self.assertEqual(picker.preview.rig.name, name)
                self.assertEqual(CATEGORY_BY_ROLE[name], category)

    def test_outfit_is_preselected_and_switch_releases_the_previous_preview(self):
        first, alternate = outfit_choices("阿米娅")[:2]
        picker = self.picker(outfit=alternate[0])
        self.assertEqual(picker.outfits.currentRow(), 1)
        self.assertEqual(picker.outfit_label.text(), alternate[1])
        preview = picker.preview
        original = preview.rig
        self.assertIsNotNone(original)
        self.assertTrue(preview.timer.isActive())
        old_frame = original.frame.copy()
        self.wait_for(lambda: old_frame != original.frame)
        self.assertNotEqual(old_frame, original.frame)
        outfit = picker.outfits.item(0)
        QTest.mouseClick(picker.outfits.viewport(), Qt.LeftButton,
                         pos=picker.outfits.visualItemRect(outfit).center())
        self.assertTrue(picker.isVisible())
        self.assertIsNone(picker.role)
        self.assertIsNone(original.handle)
        self.assertEqual(picker.outfit_label.text(), first[1])
        live = preview.rig
        picker.apply_button.click()
        self.assertEqual(picker.result(), QDialog.Accepted)
        self.assertEqual((picker.role, picker.outfit), ("阿米娅", ""))
        self.assertIsNone(live.handle)
        self.assertFalse(preview.timer.isActive())

    def test_double_click_on_outfit_returns_its_asset_and_preserves_role(self):
        picker = self.picker()
        accepted = QSignalSpy(picker.accepted)
        item = picker.outfits.item(1)
        point = picker.outfits.visualItemRect(item).center()
        QTest.mouseClick(picker.outfits.viewport(), Qt.LeftButton, pos=point)
        QTest.mouseDClick(picker.outfits.viewport(), Qt.LeftButton, pos=point)
        self.assertEqual(picker.result(), QDialog.Accepted)
        self.assertEqual(accepted.count(), 1)
        self.assertEqual((picker.role, picker.outfit), ("阿米娅", outfit_choices("阿米娅")[1][0]))

    def test_outfit_context_menu_marks_default_without_changing_current_or_original_portrait(self):
        picker = self.picker()
        saved = QSignalSpy(picker.default_changed)
        strip = picker.outfits
        original = strip.item(0).data(Qt.DecorationRole).toImage()
        skin = strip.item(1)
        point = strip.visualItemRect(skin).center()

        class Menu(QMenu):
            def exec(menu, pos):
                action, = menu.actions()
                self.assertEqual(action.text(), "设为默认皮肤")
                return action

        with patch("deskpet.desktop.role_picker.QMenu", Menu):
            self.app.sendEvent(strip.viewport(), QContextMenuEvent(
                QContextMenuEvent.Mouse, point, strip.viewport().mapToGlobal(point)))
        self.assertEqual(saved.count(), 1)
        self.assertEqual(saved.at(0), ["阿米娅", outfit_choices("阿米娅")[1][0]])
        self.assertTrue(skin.data(DEFAULT_OUTFIT))
        self.assertFalse(skin.data(Qt.UserRole))
        self.assertTrue(strip.item(0).data(Qt.UserRole))
        self.assertEqual(picker.roles.currentItem().data(Qt.DecorationRole).toImage(),
                         skin.data(Qt.DecorationRole).toImage())
        picker.refresh_packs()
        self.assertEqual(strip.item(0).data(Qt.DecorationRole).toImage(), original)
        self.assertTrue(strip.item(1).data(DEFAULT_OUTFIT))
        self.assertIsNone(picker.role)

    def test_saved_choices_are_copied_and_current_outfit_has_priority(self):
        amiya = outfit_choices("阿米娅")[1][0]
        wanqing = outfit_choices("万顷")[1][0]
        saved = {"阿米娅": amiya, "万顷": wanqing}
        picker = self.picker(selections=saved)
        self.assertEqual(picker.preview.rig.outfit, "")
        picker.roles.setCurrentItem(picker.roles.findItems("万顷", Qt.MatchExactly)[0])
        self.assertEqual(picker.preview.rig.outfit, wanqing)
        picker.outfits.setCurrentRow(0)
        picker.reject()
        self.assertEqual(saved, {"阿米娅": amiya, "万顷": wanqing})

    def test_model_error_keeps_picker_open_and_another_selection_recovers(self):
        picker = self.picker()
        with patch("deskpet.desktop.role_preview.Rig", side_effect=RuntimeError("测试模型加载失败")):
            picker.outfits.setCurrentRow(1)
        self.assertIsNone(picker.preview.rig)
        self.assertIn("测试模型加载失败", picker.message.text())
        picker.choose(picker.roles.currentItem())
        self.assertTrue(picker.isVisible())
        picker.outfits.setCurrentRow(0)
        self.assertIsNotNone(picker.preview.rig)
        self.assertFalse(picker.message.isVisible())
        self.assertTrue(picker.apply_button.isEnabled())

    def test_old_pack_can_be_replaced_to_install_an_outfit(self):
        asset, _ = outfit_choices("阿米娅")[1]
        for local in (True, False):
            with self.subTest(local=local):
                installed = {""}
                with (
                    patch("deskpet.desktop.role_picker.outfit_available",
                          side_effect=lambda role, skin: skin in installed),
                    patch("deskpet.desktop.role_picker.copied_archive", return_value=None) as copied,
                    patch("deskpet.desktop.role_picker.prepare_role") as prepare,
                    patch("deskpet.desktop.role_picker.download_role_pack") as download,
                ):
                    def install(role, **kwargs):
                        installed.add(asset)
                        return True

                    prepare.side_effect = download.side_effect = install
                    picker = self.picker()
                    if local:
                        copied.return_value = Path("operator.zip")
                    picker.outfits.setCurrentRow(1)
                    self.assertIsNone(picker.preview.rig)
                    self.assertEqual(picker.apply_button.text(), "导入资源" if local else "下载资源")
                    picker.apply_button.click()
                    self.wait_for(lambda: picker.task is None)
                    self.assertEqual(picker.result(), QDialog.Accepted)
                    self.assertEqual((picker.role, picker.outfit), ("阿米娅", asset))
                    if local:
                        self.assertEqual(prepare.call_args.kwargs["outfit"], asset)
                        download.assert_not_called()
                    else:
                        download.assert_called_once()
                        prepare.assert_not_called()

    def test_download_all_upgrades_a_partial_pack_once_without_applying_it(self):
        missing = {asset for asset, _ in outfit_choices("阿米娅") if asset}
        self.assertGreater(len(missing), 1)

        def install(role, **kwargs):
            missing.clear()

        with (
            patch("deskpet.desktop.role_picker.outfit_available",
                  side_effect=lambda role, skin: skin not in missing),
            patch("deskpet.desktop.role_picker.download_role_pack", side_effect=install) as download,
        ):
            picker = self.picker()
            self.assertIsNotNone(picker.preview.rig)
            self.assertEqual(picker.apply_button.text(), "应用")
            self.assertTrue(picker.download_all.isEnabled())
            download.assert_not_called()
            picker.download_all.click()
            picker.download_all.click()
            self.wait_for(lambda: picker.task is None)
            self.assertIsNone(picker.task)
            download.assert_called_once()
            self.assertEqual(download.call_args.args, ("阿米娅",))
            self.assertFalse(picker.download_all.isEnabled())
            self.assertTrue(picker.isVisible())
            self.assertIsNone(picker.role)

    def test_outfit_rows_do_not_overlap_near_scrollbar_threshold(self):
        picker = self.picker(size=(640, 480))
        strip = picker.outfits
        for row in range(strip.count()):
            strip.setCurrentRow(row)
            self.app.processEvents()
            rect = strip.visualItemRect(strip.item(row))
            self.assertEqual(rect.height(), strip.viewport().width())
            if row:
                self.assertGreater(rect.top(), strip.visualItemRect(strip.item(row - 1)).bottom())

    def test_small_screen_can_scroll_both_lists_and_cancel(self):
        choices = tuple(("", f"服装 {i}") for i in range(20))
        with patch("deskpet.desktop.role_picker.outfit_choices", return_value=choices):
            picker = self.picker(size=(800, 600))
        self.assertLessEqual(picker.width(), 800)
        self.assertLessEqual(picker.height(), 600)
        self.assertGreater(picker.roles.verticalScrollBar().maximum(), 0)
        self.assertGreater(picker.outfits.verticalScrollBar().maximum(), 0)
        self.assertGreater(picker.preview.width(), picker.outfits.width())
        current = picker.preview.rig
        picker.reject()
        self.assertIsNone(picker.role)
        self.assertIsNone(current.handle)
