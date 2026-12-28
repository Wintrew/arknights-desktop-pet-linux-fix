import errno
from hashlib import sha256
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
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

    def test_operator_bundle_accepts_verified_performances_without_treating_them_as_outfits(self):
        action = "char_4182_oblvns"
        part = roles.ROOT / roles.PACK_REPOSITORY_PATH / roles.pack_filename(action)
        outer = self.bundle("Arknights-Operators-2.9.0.zip", self.operator)
        with ZipFile(outer, "a") as package:
            package.write(part, "packs/"+part.name)
        with patch.object(roles, "urlopen", side_effect=AssertionError):
            result = bundles.install_bundles()
            self.assertEqual(result.failures, [])
            self.assertEqual(result.operators, 2)
            self.assertEqual(roles.installed_roles(), (self.role,))
            self.assertTrue(roles.role_available(action))
            self.assertIsNone(roles.role_asset_root(action, "unexpected"))
            self.assertEqual(bundles.install_bundles().installed, 0)
        copies = {a.path for a in bundles.find_installed_archives().removable}
        self.assertEqual(copies, {outer, self.inbox/self.operator.name, self.inbox/part.name})
        # The downloaded package cannot be removed if even the optional idle
        # animation differs from its independently installed copy.
        idle = roles._cached_pack(action)/roles.IDLE_SHEET
        idle.write_bytes(b"x"*idle.stat().st_size)
        self.assertEqual({a.path for a in bundles.find_installed_archives().removable},
                         {self.inbox/self.operator.name})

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

    def test_posix_unsupported_hardlinks_only_omit_redundant_inner_zips(self):
        first = self.bundle("Arknights-Operators-2.9.0.zip", self.operator)
        second = self.bundle()

        def unsupported(source, target):
            raise OSError(errno.EOPNOTSUPP, "links unavailable")

        with patch.object(bundles, "os", SimpleNamespace(name="posix", path=os.path, link=unsupported)):
            result = bundles.install_bundles()
        self.assertEqual(result.failures, [])
        self.assertEqual((result.operators, result.rooms, result.extracted), (1, 1, 0))
        self.assertEqual({a.path for a in result.removable}, {first, second})
        self.assertEqual(set(self.inbox.glob("*.zip")), {first, second})
        self.assertEqual(bundles.delete_verified_archives(result.removable), [])
        self.assertTrue(store.installed(self.theme))
        self.assertTrue(roles.role_available(self.role))

    def test_posix_link_error_preserves_concurrent_target_and_source(self):
        outer = self.bundle()

        def race(source, target):
            target.write_bytes(b"personal")
            raise OSError(errno.EPERM, "links unavailable")

        with patch.object(bundles, "os", SimpleNamespace(name="posix", path=os.path, link=race)):
            result = bundles.install_bundles()
        self.assertTrue(result.failures)
        self.assertFalse(result.removable)
        self.assertTrue(outer.exists())
        self.assertEqual((self.inbox/self.room.name).read_bytes(), b"personal")

    def test_already_installed_rooms_do_not_recreate_archives(self):
        store.install(self.theme, self.room)
        self.bundle()
        with patch.object(bundles, "_copy", side_effect=AssertionError("redundant extraction")):
            result = bundles.install_bundles()
        self.assertEqual(result.skipped, 1)
        self.assertFalse(result.removable)
        self.assertFalse((self.inbox/self.room.name).exists())

    def test_manual_scan_works_without_history_and_never_installs(self):
        legacy = self.bundle("Arknights-Desktop-Pet-2.8.0-Role-Packs.zip", self.operator)
        room_bundle = self.bundle()
        self.assertEqual(bundles.find_installed_archives().removable, [])
        self.assertFalse(roles.role_available(self.role))
        self.assertFalse(store.installed(self.theme))
        result = bundles.install_bundles()
        self.assertEqual(result.installed, 2)
        unrelated = self.inbox/"private.zip"
        with ZipFile(unrelated, "w") as archive:
            archive.writestr("private.txt", b"private")
        progress = []
        with patch.object(roles, "install_role_pack", side_effect=AssertionError("scan installed role")), \
                patch.object(store, "install", side_effect=AssertionError("scan installed room")):
            result = bundles.find_installed_archives(progress=lambda n, count: progress.append((n, count)))
        self.assertEqual(progress[-1], (5, 5))
        self.assertEqual(result.failures, [])
        self.assertEqual({a.path for a in result.removable},
                         {legacy, room_bundle, self.inbox/self.operator.name, self.inbox/self.room.name})
        self.assertEqual(bundles.delete_verified_archives(result.removable), [])
        self.assertTrue(unrelated.exists())
        self.assertTrue(store.installed(self.theme))
        self.assertTrue(roles.role_available(self.role))

    def test_external_import_remembers_only_selected_copy_and_rejects_replacements(self):
        renamed = self.root/"download.zip"
        renamed.write_bytes(self.room.read_bytes())
        result = bundles.install_bundles(renamed)
        self.assertEqual(result.rooms, 1)
        bundles.remember_external_archives(result.removable)
        self.assertEqual(bundles.find_installed_archives().removable, result.removable)
        self.assertEqual(bundles.find_installed_archives(self.inbox).removable, [])
        self.assertEqual({a.path for a in bundles.find_installed_archives(self.root).removable},
                         {renamed, self.room})
        replacement = self.root/"replacement"
        replacement.write_bytes(renamed.read_bytes())
        replacement.replace(renamed)
        self.assertFalse(bundles.find_installed_archives().removable)
        self.assertFalse(bundles.find_installed_archives(renamed).removable)
        self.assertTrue(bundles.delete_verified_archives(result.removable))
        self.assertTrue(renamed.exists())

    def test_deletion_rechecks_every_installed_file_even_when_size_unchanged(self):
        self.bundle("Arknights-Operators-2.9.0.zip", self.operator)
        self.bundle()
        bundles.install_bundles()
        verified = bundles.find_installed_archives().removable
        self.assertEqual(len(verified), 4)
        model = roles._cached_pack(self.role)/roles.required_role_files(self.role)[0]
        model.write_bytes(b"x"*model.stat().st_size)
        room = store.pack_path(self.theme)
        room.write_bytes(b"x"*room.stat().st_size)
        self.assertFalse(bundles.find_installed_archives().removable)
        self.assertEqual(len(bundles.delete_verified_archives(verified)), 4)
        self.assertTrue(all(a.path.exists() for a in verified))

    def test_bundled_atlas_may_differ_only_by_line_endings(self):
        source = self.root/"assets"
        atlas = source/(roles.pack_id(self.role)+".atlas")
        lf = b"portrait.png\nsize: 256,256\n"
        crlf = lf.replace(b"\n", b"\r\n")
        with patch.object(roles, "ASSET_ROOT", source):
            for packed, builtin in ((crlf, lf), (lf, crlf)):
                atlas.write_bytes(packed)
                roles.build_role_pack(self.role, self.root, assets=source)
                outer = self.bundle("Arknights-Operators-2.9.0.zip", self.operator)
                atlas.write_bytes(builtin)
                verified = bundles.find_installed_archives(outer).removable
                self.assertEqual([item.path for item in verified], [outer])
                atlas.write_bytes(builtin.replace(b"256", b"128"))
                self.assertFalse(bundles.find_installed_archives(outer).removable)
                self.assertTrue(bundles.delete_verified_archives(verified))
                self.assertTrue(outer.is_file())

    def test_line_ending_conversion_never_applies_to_binary_assets(self):
        source = self.root/"assets"
        image = source/(roles.pack_id(self.role)+".png")
        image.write_bytes(b"abc\r\nxyz")
        roles.build_role_pack(self.role, self.root, assets=source)
        image.write_bytes(b"abc\nxyz")
        with patch.object(roles, "ASSET_ROOT", source):
            self.assertFalse(bundles.find_installed_archives(self.operator).removable)

    def test_supplemental_data_or_runtime_files_are_never_removable(self):
        outer = self.bundle()
        store.install(self.theme, self.room)
        self.assertFalse(bundles.find_installed_archives(store.pack_path(self.theme)).removable)
        with ZipFile(outer, "a") as z:
            z.writestr("extra.txt", b"retain")
        self.assertFalse(bundles.find_installed_archives(outer).removable)
        renamed = self.root/"old-operator.zip"
        renamed.write_bytes(self.operator.read_bytes())
        roles.install_role_pack(self.role, self.operator)
        self.assertEqual(len(bundles.find_installed_archives(renamed).removable), 1)
        with renamed.open("ab") as output:
            output.write(b"keep my appended data")
        self.assertFalse(bundles.find_installed_archives(renamed).removable)

    def test_cancelled_scan_or_deletion_leaves_originals(self):
        self.bundle()
        result = bundles.install_bundles()
        done = []
        scan = bundles.find_installed_archives(progress=lambda i, n: done.append(i),
                                                cancelled=lambda: bool(done and done[-1]))
        self.assertTrue(scan.cancelled)
        self.assertEqual(scan.removable, [])
        self.assertTrue(bundles.delete_verified_archives(result.removable, cancelled=lambda: True))
        self.assertTrue(all(a.path.exists() for a in result.removable))

    def test_cancel_after_final_digest_still_preserves_download(self):
        item, = bundles.install_bundles(self.room).removable
        signed = bundles.Archive.signed
        reads = []

        def finish(archive, check):
            result = signed(archive, check)
            if archive.path == self.room:
                reads.append(archive)
            return result

        with patch.object(bundles.Archive, "signed", finish):
            failures = bundles.delete_verified_archives([item], cancelled=lambda: len(reads) == 2)
        self.assertIn("取消", failures[0])
        self.assertTrue(self.room.exists())

    def test_verifies_optional_files_even_if_default_role_is_available(self):
        source = self.root/"assets"
        optional = next(name for name in roles.role_files(self.role) if name.startswith("portraits/"))
        extra = source/optional
        extra.parent.mkdir()
        extra.write_bytes(b"picture")
        roles.build_role_pack(self.role, self.root, assets=source)
        self.assertTrue(bundles.install_bundles(self.operator).operators)
        self.assertTrue(bundles.find_installed_archives(self.operator).removable)
        (roles._cached_pack(self.role)/optional).unlink()
        self.assertTrue(roles.role_available(self.role))
        self.assertFalse(bundles.find_installed_archives(self.operator).removable)
        with patch.object(roles, "ASSET_ROOT", source):
            self.assertTrue(bundles.find_installed_archives(self.operator).removable)

    def test_link_to_an_installed_room_does_not_count_as_an_independent_copy(self):
        store.install(self.theme, self.room)
        installed = store.pack_path(self.theme)
        installed.unlink()
        try:
            installed.symlink_to(self.room)
        except OSError:
            # Windows without developer mode still supports regular file links.
            installed.hardlink_to(self.room)
        saved = bundles.Archive.capture(self.room)
        self.assertFalse(bundles.find_installed_archives(self.room).removable)
        self.assertTrue(bundles.delete_verified_archives([saved]))
        self.assertTrue(self.room.exists())
