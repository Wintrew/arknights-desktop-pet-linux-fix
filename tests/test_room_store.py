import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from deskpet.rooms import store


class RoomStoreTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.user = self.root / "user"
        self.assets = self.root / "assets/rooms"
        self.assets.mkdir(parents=True)
        self.enterContext(patch.object(store, "ROOT", self.root))
        self.enterContext(patch.object(store, "data_directory", return_value=self.user))
        self.enterContext(patch.dict(os.environ, {"ARKNIGHTS_ROOM_PACKS": ""}))
        self.enterContext(patch.object(sys, "frozen", False, create=True))
        self.enterContext(patch.object(sys, "executable", str(self.root / "portable/app.exe")))
        self.enterContext(patch.object(store, "_tls_context"))
        self.network = self.enterContext(patch.object(store, "urlopen"))
        store.catalog.cache_clear()
        self.addCleanup(store.catalog.cache_clear)
        self.table = self.assets / "catalog.json"
        self.archives = self.root / "room-packs/v1"
        self.archives.mkdir(parents=True)
        themes = []
        for key in ("furni_set_s1_01", "furni_set_s1_02"):
            archive = self.archives / (key + ".zip")
            with ZipFile(archive, "w") as pack:
                pack.writestr("theme.json", json.dumps({"id": key}))
            themes.append(dict(id=key, name=key, size=archive.stat().st_size, width=34, depth=10,
                               count=1, sha256=hashlib.sha256(archive.read_bytes()).hexdigest()))
        self.table.write_text(json.dumps({"version": 1, "themes": themes}))
        self.first, self.second = (row["id"] for row in themes)
        self.zip = self.archives / (self.first + ".zip")
        self.item = dict(id="furni_s1_sofa_01", pack=self.second, x=11, y=2, dir=1)
        self.layout = dict(theme=self.first, items=[self.item])

    def test_source_pack_is_installed_only_on_request(self):
        self.assertEqual(list(store.catalog()), [self.first, self.second])
        self.assertEqual(store.preview_path(self.first), self.assets / (self.first + ".jpg"))
        self.assertFalse(store.installed(self.first))
        self.assertFalse(self.user.exists())
        installed = store.install(self.first)
        self.assertEqual(installed.read_bytes(), self.zip.read_bytes())
        self.assertEqual(installed, store.pack_path(self.first))
        self.assertTrue(store.installed(self.first))
        self.assertFalse(store.installed(self.second))
        self.network.assert_not_called()

    def test_manual_import_identifies_by_content_even_for_equal_size_zips(self):
        renamed = self.root / "my-theme.zip"
        renamed.write_bytes(self.zip.read_bytes())
        self.assertEqual(store.identify(renamed), self.first)
        with self.assertRaises(store.RoomError):
            store.install(self.second, renamed)
        self.assertFalse(store.installed(self.second))
        self.assertTrue(store.install(self.first, renamed).is_file())
        self.network.assert_not_called()

    def test_invalid_replacements_do_not_overwrite_the_active_copy(self):
        target = store.install(self.first)
        old = target.read_bytes()
        for bad in (old[:-1], old + b"!", b"!" + old[1:]):
            with self.subTest(size=len(bad)):
                self.zip.write_bytes(bad)
                with self.assertRaises(store.RoomError):
                    store.install(self.first)
                self.assertEqual(target.read_bytes(), old)
                self.assertEqual(list(target.parent.iterdir()), [target])
        self.assertTrue(store.installed(self.first))
        target.write_bytes(bad)
        os.utime(target, (1, 1))
        self.assertFalse(store.installed(self.first))

    def test_unknown_id_and_path_traversal_are_rejected(self):
        with self.assertRaises(store.RoomError):
            store.install("../fake")
        self.assertFalse(self.user.exists())
        data = json.loads(self.table.read_bytes())
        data["themes"][0]["id"] = "../fake"
        self.table.write_text(json.dumps(data))
        store.catalog.cache_clear()
        with self.assertRaises(store.RoomError):
            store.catalog()
        self.network.assert_not_called()

    def test_frozen_app_honors_local_pack_directory(self):
        with patch.object(sys, "frozen", True), patch.dict(os.environ, {"ARKNIGHTS_ROOM_PACKS": str(self.archives)}):
            store.install(self.first)
        self.network.assert_not_called()

    def test_frozen_app_loads_offline_packs_next_to_executable(self):
        sys.frozen = True
        offline = Path(sys.executable).parent / "room-packs/v1"
        offline.mkdir(parents=True)
        (offline / self.zip.name).write_bytes(self.zip.read_bytes())
        self.assertEqual(store.install(self.first).read_bytes(), self.zip.read_bytes())
        self.network.assert_not_called()

    def test_download_cancellation_and_retry(self):
        sys.frozen = True
        responses = []
        for _ in range(2):
            response = BytesIO(self.zip.read_bytes())
            response.geturl = lambda: "https://example.test/rooms.zip"
            responses.append(response)
        self.network.side_effect = responses
        progress = []
        with self.assertRaisesRegex(store.RoomError, "取消"):
            store.install(self.first, progress=lambda *args: progress.append(args), cancelled=lambda: bool(progress))
        self.assertEqual(progress[-1], (self.zip.stat().st_size,) * 2)
        self.assertFalse(store.installed(self.first))
        store.install(self.first)
        self.assertTrue(store.installed(self.first))
        request = self.network.call_args.args[0]
        self.assertTrue(request.full_url.endswith(f"/refs/heads/main/room-packs/v1/{self.first}.zip"))
        self.assertTrue(all(r.closed for r in responses))

    def test_not_published_and_insecure_redirect_fail_without_installing(self):
        sys.frozen = True
        response = BytesIO(self.zip.read_bytes())
        response.geturl = lambda: "http://example.test/rooms.zip"
        self.network.side_effect = [HTTPError("https://example.test/", 404, "Not Found", {}, None), response]
        for detail in ("未发布", "不安全"):
            with self.assertRaisesRegex(store.RoomError, detail):
                store.install(self.first)
        self.assertFalse(store.installed(self.first))

    def test_named_layout_and_applied_room_are_independent_snapshots(self):
        name = "我的房间 / 测试"
        store.save_layout(" " + name, self.layout)
        store.select(self.layout)
        self.item["x"] = 3
        store.save_layout(name, self.layout)
        self.assertEqual(store.layouts(), {name: self.layout})
        store.delete_layout(name)
        self.assertEqual(store.layouts(), {})
        self.assertEqual(store.selected()["items"][0]["x"], 11)
        store.select(None)
        self.assertIsNone(store.selected())

    def test_invalid_layouts_cannot_replace_a_valid_one(self):
        store.save_layout("甲", self.layout)
        store.select(self.layout)
        for changes in ({"pack": "unknown"}, {"id": "../foo"}, {"x": -1}, {"y": 65}, {"dir": 4}, {"dir": False}):
            with self.subTest(changes=changes):
                invalid = dict(theme=self.first, items=[self.item | changes])
                with self.assertRaises(store.RoomError):
                    store.save_layout("甲", invalid)
                with self.assertRaises(store.RoomError):
                    store.select(invalid)
        self.assertEqual(store.layouts(), {"甲": self.layout})
        self.assertEqual(store.selected(), self.layout)
        with self.assertRaises(store.RoomError):
            store.save_layout(" ", self.layout)
        with self.assertRaises(store.RoomError):
            store.save_layout("乙", dict(theme=self.first, items=[self.item] * 129))
        store.save_layout("空房", dict(theme=self.first, items=[]))
        self.assertEqual(store.layouts()["空房"]["items"], [])

    def test_corrupt_file_is_not_replaced_and_bad_entries_are_isolated(self):
        self.user.mkdir()
        path = self.user / "layouts.json"
        path.write_bytes(b"{")
        self.assertEqual(store.layouts(), {})
        with self.assertRaises(store.RoomError):
            store.save_layout("乙", self.layout)
        self.assertEqual(path.read_bytes(), b"{")
        path.write_text(json.dumps({"bad": {}, "ok": self.layout}))
        self.assertEqual(store.layouts(), {"ok": self.layout})
        store.save_layout("乙", self.layout)
        self.assertIn("bad", json.loads(path.read_bytes()))
