from hashlib import sha256
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from deskpet import resource_bundles as bundles
from deskpet.animation import role_assets as roles
from deskpet.rooms import store


class ResourceBundlesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.inbox = self.root/"packs"
        self.inbox.mkdir()
        self.enterContext(patch.object(roles, "pack_directory", return_value=self.inbox))
        self.enterContext(patch.object(roles, "ASSET_ROOT", self.root/"basic"))
        self.enterContext(patch.object(store, "data_directory", return_value=self.root/"rooms"))
        self.role = "缪尔赛思"
        assets = self.root/"assets"
        assets.mkdir()
        for name in roles.required_role_files(self.role):
            (assets/name).write_bytes(name.encode())
        self.operator = roles.build_role_pack(self.role, self.root, assets=assets)
        self.theme = "furni_one"
        self.room = self.root/(self.theme+".zip")
        with ZipFile(self.room, "w") as archive:
            archive.writestr("room.json", "{}")
        self.row = dict(id=self.theme, size=self.room.stat().st_size, sha256=sha256(self.room.read_bytes()).hexdigest())
        self.enterContext(patch.object(store, "catalog", return_value={self.theme: self.row}))

    def bundle(self, name="Arknights-Rooms-2.9.0.zip", inner=None):
        path = self.inbox/name
        inner = inner or self.room
        with ZipFile(path, "w") as archive:
            archive.writestr("packs/", b"")
            archive.write(inner, "packs/"+inner.name)
        return path

    def test_both_bundles_keep_originals_and_repeat_without_new_prompt(self):
        first = self.bundle("Arknights-Operators-2.9.0.zip", self.operator)
        second = self.bundle()
        self.assertTrue(bundles.has_bundles())
        progress = []
        result = bundles.install_bundles(progress=lambda a, b: progress.append((a,b)))
        self.assertEqual(result.failures, [])
        self.assertEqual(progress, [(0,2),(1,2),(2,2)])
        self.assertEqual((result.operators, result.rooms, result.extracted), (1,1,2))
        self.assertEqual({item.path for item in result.removable},
                         {first, second, self.inbox/self.operator.name, self.inbox/self.room.name})
        self.assertTrue(all(i.path.is_file() for i in result.removable))
        again = bundles.install_bundles()
        self.assertEqual((again.installed, again.removable, again.failures), (0, [], []))
        self.assertEqual(bundles.delete_installed_archives(result.removable), [])
        self.assertFalse(bundles.has_bundles())
        self.assertTrue(store.installed(self.theme))
        self.assertTrue(roles.role_available(self.role))

    def test_single_legacy_bundle_and_renamed_room(self):
        path = self.bundle("Arknights-Desktop-Pet-2.8.0-Role-Packs.zip", self.operator)
        self.assertEqual(bundles.install_bundles(path).operators, 1)
        renamed = self.inbox/"my-theme.zip"
        renamed.write_bytes(self.room.read_bytes())
        self.assertEqual(bundles.install_bundles(renamed).rooms, 1)
        self.assertTrue(renamed.exists())
        with self.assertRaises(ValueError):
            bundles.Archive.capture(store.pack_path(self.theme))

    def test_loose_zips_and_replaced_downloads(self):
        for path in (self.room, self.operator):
            (self.inbox/path.name).write_bytes(path.read_bytes())
        self.assertTrue(bundles.has_bundles())
        result = bundles.install_bundles()
        self.assertEqual(result.installed, 2)
        download = self.inbox/self.room.name
        download.write_bytes(b"x"*self.room.stat().st_size)
        self.assertEqual(len(bundles.delete_installed_archives(result.removable)), 1)
        self.assertTrue(download.exists())
        self.assertTrue(store.installed(self.theme))

    def test_unknown_duplicate_traversal_and_link_members_fail_before_writing(self):
        link = ZipInfo(self.room.name)
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ("../"+self.room.name, "a\\b.zip", "/"+self.room.name,
                     "duplicate/"+self.room.name, "unknown.zip", link):
            with self.subTest(name=name):
                archive = self.bundle()
                with ZipFile(archive, "a") as outer:
                    outer.writestr(name, self.room.read_bytes())
                result = bundles.install_bundles()
                self.assertTrue(result.failures)
                self.assertFalse(result.removable)
                self.assertFalse(store.installed(self.theme))
                self.assertFalse((self.inbox/self.room.name).exists())

    def test_failures_leave_the_archive_and_no_staging_files(self):
        path = self.bundle()
        with patch.object(bundles.shutil, "disk_usage") as usage:
            usage.return_value.free = 0
            self.assertIn("空间不足", bundles.install_bundles().failures[0])
        result = bundles.install_bundles(cancelled=lambda: True)
        self.assertTrue(result.cancelled)
        self.assertFalse(result.removable)
        with ZipFile(path, "w") as archive:
            archive.writestr(self.room.name, b"!"*self.room.stat().st_size)
        self.assertTrue(bundles.install_bundles().failures)
        self.assertEqual(list(self.inbox.iterdir()), [path])

    def test_preserves_existing_unknown_file(self):
        self.bundle()
        original = self.inbox/self.room.name
        original.write_bytes(b"keep it")
        result = bundles.install_bundles()
        self.assertTrue(result.failures)
        self.assertFalse(result.removable)
        self.assertEqual(original.read_bytes(), b"keep it")

    def test_already_installed_rooms_do_not_recreate_archives(self):
        store.install(self.theme, self.room)
        self.bundle()
        with patch.object(bundles, "_copy", side_effect=AssertionError("redundant extraction")):
            result = bundles.install_bundles()
        self.assertEqual(result.skipped, 1)
        self.assertFalse(result.removable)
        self.assertFalse((self.inbox/self.room.name).exists())
