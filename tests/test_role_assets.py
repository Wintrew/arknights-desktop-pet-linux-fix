from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile, ZipInfo

from deskpet.animation import role_assets as packs


class RolePackTest(unittest.TestCase):
    role = "缪尔赛思"

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = root / "source"
        self.data = root / "user-packs"
        self.build = root / "build"
        self.enterContext(patch.object(packs, "ASSET_ROOT", root / "builtin"))
        self.enterContext(patch.object(packs, "pack_directory", return_value=self.data))
        self.required = packs.required_role_files(self.role)
        for filename in self.required:
            (self.source / filename).parent.mkdir(parents=True, exist_ok=True)
            (self.source / filename).write_bytes(filename.encode("ascii"))
        self.archive = packs.build_role_pack(self.role, self.build, assets=self.source)

    def test_packs_use_stable_ids_and_exact_owned_assets(self):
        self.assertEqual(packs.BUILTIN_ROLES, ("阿米娅", "新约能天使"))
        whale = packs.role_files("大肥鱼")
        self.assertIn("build_char_202_demkni.skel", whale)
        self.assertIn("dafeiyu/dress.png", whale)
        self.assertIn("hang/dafeiyu.png", whale)
        self.assertIn("effects/oxi_fire.png", packs.role_files("塔露拉（友方）"))
        self.assertTrue(packs.download_url(self.role).endswith("/role-packs/v2/build_char_249_mlyss.zip"))
        self.assertFalse(any(shared in whale for shared in packs.SHARED_FILES))

    def test_wardrobe_install_preserves_the_legacy_cache(self):
        legacy = self.data / ".installed-v1" / packs.pack_id(self.role)
        with ZipFile(self.archive) as archive:
            archive.extractall(legacy)
        self.assertEqual(packs.role_asset_root(self.role), legacy)
        current = packs.install_role_pack(self.role, self.archive)
        self.assertEqual(current, self.data / ".installed-v2" / packs.pack_id(self.role))
        self.assertEqual(packs.role_asset_root(self.role), current)
        for name in self.required:
            self.assertEqual((legacy / name).read_bytes(), (self.source / name).read_bytes())

    def test_copy_zip_and_prepare_works_without_network(self):
        self.data.mkdir()
        copy = self.data / self.archive.name
        copy.write_bytes(self.archive.read_bytes())
        self.assertFalse(packs.role_available(self.role))
        self.assertEqual(packs.copied_archive(self.role), copy)
        with patch.object(packs, "urlopen") as network:
            self.assertTrue(packs.prepare_role(self.role))
            network.assert_not_called()
        self.assertEqual(packs.installed_roles(), (self.role,))
        self.assertEqual(packs.asset_path(self.role, self.required[0]).read_bytes(),
                         (self.source / self.required[0]).read_bytes())

    def test_manually_extracted_folder_is_recognized(self):
        manual = self.data / packs.pack_id(self.role)
        with ZipFile(self.archive) as archive:
            archive.extractall(manual)
        self.assertEqual(packs.role_asset_root(self.role), manual)
        (manual / self.required[0]).unlink()
        self.assertFalse(packs.role_available(self.role))

    def test_invalid_paths_links_and_digests_are_rejected(self):
        invalid = self.build / "invalid.zip"
        for kind in ("escape", "link", "digest"):
            with self.subTest(kind=kind):
                with ZipFile(self.archive) as source, ZipFile(invalid, "w") as target:
                    for entry in source.infolist():
                        payload = source.read(entry)
                        if entry.filename == self.required[0]:
                            if kind == "link":
                                entry = ZipInfo(entry.filename)
                                entry.create_system = 3
                                entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                            elif kind == "digest":
                                payload = b"!" * len(payload)
                        target.writestr(entry, payload)
                    if kind == "escape":
                        target.writestr("../unsafe.png", b"bad")
                with self.assertRaises(packs.PackError):
                    packs.install_role_pack(self.role, invalid)
                self.assertFalse(packs.role_available(self.role))

    def test_reinstall_repairs_missing_cache_files_and_preserves_concurrent_installs(self):
        previous = packs.install_role_pack(self.role, self.archive)
        (previous / self.required[1]).write_bytes(b"")
        self.assertFalse(packs.role_available(self.role))
        (previous / self.required[0]).unlink()
        with ThreadPoolExecutor(max_workers=3) as workers:
            paths = list(workers.map(lambda _job: packs.install_role_pack(self.role, self.archive), range(3)))
        self.assertEqual(paths, [previous] * 3)
        self.assertTrue(packs.role_available(self.role))

    def test_default_missing_zip_uses_only_pinned_official_files(self):
        requested = []
        progress = []

        def open_url(request, **_options):
            url = request.full_url
            requested.append(url)
            if url == packs.download_url(self.role):
                raise HTTPError(url, 404, "Not Found", {}, None)
            self.assertTrue(url.startswith(packs._PINNED_ASSETS))
            filename = url.removeprefix(packs._PINNED_ASSETS)
            if filename not in self.required:
                raise HTTPError(url, 404, "Not Found", {}, None)
            return self.response(url, (self.source / filename).read_bytes())

        with patch.object(packs, "urlopen", side_effect=open_url):
            root = packs.download_role_pack(self.role, lambda received, total: progress.append((received, total)))
        self.assertEqual(root, packs.role_asset_root(self.role))
        self.assertEqual(requested[0], packs.download_url(self.role))
        self.assertEqual(len(requested), len(packs.role_files(self.role)) + 1)
        self.assertEqual(progress[-1], (sum((self.source / name).stat().st_size for name in self.required), 0))

    def test_downloaded_zip_cancellation_leaves_no_installed_role(self):
        url = packs.download_url(self.role)
        payload = self.archive.read_bytes()
        cancelled = []
        with patch.object(packs, "urlopen", return_value=self.response(url, payload)):
            with self.assertRaisesRegex(packs.PackError, "已取消"):
                packs.download_role_pack(self.role, lambda *_: cancelled.append(True), lambda: bool(cancelled))
        self.assertFalse(packs.role_available(self.role))

    def test_available_zip_uses_one_download(self):
        url = packs.download_url(self.role)
        with patch.object(packs, "urlopen", return_value=self.response(url, self.archive.read_bytes())) as network:
            self.assertEqual(packs.download_role_pack(self.role), packs.role_asset_root(self.role))
            network.assert_called_once()

    def test_custom_404_never_downloads_from_official_fallback(self):
        custom = "https://example.invalid/operator.zip"
        with patch.object(packs, "download_url", return_value=custom):
            with patch.object(packs, "urlopen", side_effect=HTTPError(custom, 404, "Not Found", {}, None)) as network:
                with self.assertRaises(packs.PackError):
                    packs.download_role_pack(self.role)
                network.assert_called_once()

    @staticmethod
    def response(url, payload):
        result = BytesIO(payload)
        result.geturl = lambda: url
        result.headers = {"Content-Length": str(len(payload))}
        return result
