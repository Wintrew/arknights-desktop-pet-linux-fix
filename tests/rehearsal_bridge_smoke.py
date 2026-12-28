"""Exercise the band's notification-only Qt connection and settings in a dedicated Qt process."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QFileDialog, QPushButton, QTabWidget, QVBoxLayout, QWidget

from deskpet.animation import role_assets as assets
from deskpet.animation.performances import IDLES, IDLE_SHEET, PERFORMANCES, SHEET
from deskpet.animation.role_assets import PackError
from deskpet.desktop.rehearsal import Rehearsal, add_page
from deskpet.ensemble import PlaybackClock, SLOTS, packs, slot_for
from deskpet.ensemble.stage import Player, role_for
from deskpet.rehearsal.server import RehearsalServer


class RehearsalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(assets, "pack_directory", return_value=self.root))
        self.settings = QSettings(str(self.root / "test.ini"), QSettings.IniFormat)
        self.server = RehearsalServer(self.settings, name="rehearsal-test-"+uuid.uuid4().hex)
        self.addCleanup(QTest.qWait, 20)  # Drain queued pipe closures before the next Qt event loop.
        self.addCleanup(self.server.close)
        self.client = None

    def until(self, check):
        deadline = monotonic()+8
        while not check():
            if monotonic() > deadline:
                self.fail(f"Timeout. Last state: {self.server.connection_status}")
            QTest.qWait(10)

    def connect(self):
        self.server.start()
        self.assertTrue(self.server.server.isListening(), self.server.server.errorString())
        socket = QLocalSocket()
        self.addCleanup(socket.abort)
        socket.connectToServer(self.server.name)
        self.until(lambda: socket.state() == QLocalSocket.ConnectedState)
        return socket

    def send(self, kind, **extra):
        if self.client is None:
            self.client = self.connect()
        self.client.write((json.dumps({"v": 1, "type": kind, **extra})+"\n").encode())

    def read(self, kind):
        self.until(self.client.canReadLine)
        event = json.loads(bytes(self.client.readLine()))
        self.assertEqual(event["type"], kind, event)
        return event

    def hello(self):
        self.send("hello", bandOnly=True)
        return self.read("hello")

    def test_notifications_only(self):
        self.assertEqual(self.hello(), dict(v=1, type="hello", bandOnly=True, autoBand=False))
        mixes, clocks = [], []
        self.server.mixChanged.connect(mixes.append)
        self.server.playbackSync.connect(clocks.append)
        self.send("mix.changed", job="song", enabled=True, tracks=[dict(id="piano", gain=1)])
        self.send("playback.sync", job="song", playing=True, active=["piano"], positionMs=300)
        self.until(lambda: len(clocks) == 1)
        self.assertEqual(mixes[0]["job"], "song")
        self.assertEqual(clocks[0]["active"], ["piano"])
        self.assertFalse(self.client.canReadLine())
        self.send("analysis.start", job="invalid", path=str(self.root/"invalid"))
        self.until(lambda: self.server.client is None)
        self.assertFalse(mixes[-1]["enabled"])
        self.assertFalse(hasattr(self.server, "process"))
        self.assertFalse(hasattr(self.server, "solo"))

    def test_legacy_and_uninvited_connections(self):
        self.send("hello")
        self.until(lambda: self.client.state() == QLocalSocket.UnconnectedState)
        self.client = self.connect()
        self.hello()
        other = self.connect()
        other.write(b'{"v":1,"type":"hello","bandOnly":true,"automatic":true}\n')
        self.until(lambda: other.state() == QLocalSocket.UnconnectedState)
        self.assertEqual(self.client.state(), QLocalSocket.ConnectedState)
        self.server.set_enabled(False)
        self.until(lambda: self.client.state() == QLocalSocket.UnconnectedState)

    def test_auto_band_markers_and_preferences(self):
        self.enterContext(patch("deskpet.rehearsal.server.endpoint", return_value=self.server.name))
        self.enterContext(patch("deskpet.rehearsal.server.HOME", self.root))
        marker = self.root / "auto-band"
        ready = self.root / "band-ready"
        self.assertFalse(self.hello()["autoBand"])
        self.assertFalse(marker.exists())
        self.assertTrue(ready.is_file())
        self.server.set_auto_band(True)
        self.assertTrue(self.read("band.settings")["autoBand"])
        self.assertTrue(marker.is_file())
        self.settings.setValue("rehearsal/band", False)
        self.server.band_settings_changed()
        self.assertFalse(self.read("band.settings")["autoBand"])
        self.assertFalse(ready.exists())
        self.assertFalse(marker.exists())
        self.settings.setValue("rehearsal/band", True)
        self.server.band_settings_changed()
        self.assertTrue(ready.exists() and marker.exists())
        self.server.close()
        self.assertFalse(ready.exists() or marker.exists())

    def test_other_pets_can_cheer_without_system_audio(self):
        self.settings.setValue("rehearsal/enabled", False)
        widget = QWidget()
        widget.display = self.app.primaryScreen()
        widget.mouse_passthrough = False
        widget.gravity_direction, widget.orbit_enabled = -2, True
        desk = SimpleNamespace(home=widget, settings=self.settings, hidden_screens=(), desktop_pet_limit=10,
                               visitor_pets=[])
        concert = Rehearsal(desk)
        self.addCleanup(concert.close)
        concert.server.mixChanged.emit(dict(job="one", enabled=True, tracks=[dict(id="drums")]))
        self.assertEqual((widget.gravity_direction, widget.orbit_enabled), (2, False))
        sync = dict(job="one", playing=True, active=["drums"], bpm=120, beat0Ms=100, positionMs=1100)
        concert.server.playbackSync.emit(sync)
        now = monotonic()
        rhythm = concert.cheer_for("电弧", now)
        self.assertEqual(rhythm.period, .5)
        self.assertAlmostEqual(rhythm.beats(rhythm.audible), 2)
        self.assertIsNone(concert.cheer_for("祐天寺若麦", now))
        self.assertIsNone(concert.cheer_for("电弧", now+1))
        concert.set_cheering(False)
        self.assertIsNone(concert.cheer_for("电弧", now))
        concert.set_cheering(True)
        concert.server.playbackSync.emit(dict(sync, active=[]))
        self.assertIsNotNone(concert.cheer_for("电弧", now))
        concert.server.playbackSync.emit(dict(sync, muted=True))
        self.assertIsNone(concert.cheer_for("电弧", now))
        concert.server.playbackSync.emit(sync)
        concert.server.playbackSync.emit(dict(sync, playing=False))
        self.assertIsNone(concert.cheer_for("电弧", now))
        guest = SimpleNamespace(gravity_direction=2, orbit_enabled=False)
        desk.visitor_pets.append(guest)
        concert.band.set_enabled(False)
        for pet in (widget, guest):
            self.assertEqual((pet.gravity_direction, pet.orbit_enabled), (-2, True))
        self.assertFalse(self.settings.contains("gravityDirection") or self.settings.contains("orbitEnabled"))

    def test_playback_clock_works_without_score(self):
        clock = PlaybackClock()
        self.assertEqual(slot_for("voice_2", "voice_2"), "lead")
        self.assertEqual(slot_for("voice_1", "voice_2"), "choir")
        self.assertEqual(slot_for("snare", ""), "drums")
        clock.sync({"positionMs": 6250, "playing": True, "rate": 2})
        self.assertEqual(clock.sample(clock.updated+.5), 7.25)
        clock.sync({"positionMs": 5500, "playing": False})
        self.assertIsNone(clock.sample(clock.updated+10))

    def test_original_clips_only_match_the_verified_instrument(self):
        expected = {
            "violin": "阿米娅（医疗）", "cello": "塑心", "piano": "丰川祥子", "guitar": "若叶睦",
            "bass": "八幡海铃", "drums": "祐天寺若麦", "lead": "三角初华", "choir": "三角初华",
        }
        self.assertEqual(packs.candidates("other"), ())
        self.assertEqual(packs.candidates("strings"), ("阿米娅（医疗）", "塑心"))
        self.assertEqual(slot_for("strings", "voice_1"), "strings")
        self.assertFalse(Player("strings", "丰川祥子").available)
        for slot, role in expected.items():
            with self.subTest(slot=slot):
                self.assertEqual(packs.candidates(slot), (role,))
                performer = Player(slot, role)
                performer.load()
                self.assertFalse(performer.sheet.isNull())
                performer.advance(0.)
                self.assertEqual(performer.frame, 1)
                performer.advance(performer.duration*.5)
                self.assertEqual(performer.frame, 24)
                performer.advance(performer.duration)
                self.assertEqual(performer.frame, 1)
                performer.advance(None)
                self.assertEqual(performer.frame, 0)
                performer.close()
                self.assertIsNone(performer.sheet)
        for slot, invalid in [("piano", "阿米娅"), ("violin", "丰川祥子"), ("choir", "空"), ("guitar", "三角初华")]:
            self.settings.setValue("rehearsal/role/"+slot, invalid)
            self.assertEqual(role_for(self.settings, slot), "")
            self.assertFalse(Player(slot, invalid).available)
            with self.assertRaises(PackError):
                packs.load(slot, invalid)

    def test_quiet_clips_keep_moving_with_audio_paused(self):
        for key, action in PERFORMANCES.items():
            with self.subTest(role=action.role), patch("deskpet.ensemble.player.monotonic") as now:
                p = Player(action.slot, action.role)
                self.addCleanup(p.close)
                p.load()
                self.assertIsNotNone(p.idle_sheet)
                self.assertEqual(p.idle_sheet.height(), packs.SIZE*IDLES[key].rows)
                p.advance(1.)
                self.assertIs(p._image(), p.sheet)
                now.return_value = 0.
                p.advance(None)
                self.assertEqual((p.frame, p.idle_frame), (0, 0))
                self.assertIs(p._image(), p.idle_sheet)
                first = p.grab().toImage()
                now.return_value = IDLES[key].seconds*.5
                p.advance(None)
                self.assertNotEqual(first, p.grab().toImage())
                self.assertEqual(p.frame, 0)
                self.assertEqual(p.idle_frame, packs.COLS*IDLES[key].rows//2)
                now.return_value = IDLES[key].seconds
                p.advance(None)
                self.assertEqual(first, p.grab().toImage())
                p.advance(0.)
                self.assertEqual((p.frame, p.idle_frame), (1, 0))
                p.close()
                self.assertIsNone(p.idle_sheet)

    def test_legacy_install_uses_bundled_idle_without_mutating_it(self):
        key = "char_4185_amoris"
        bundled = assets.action_source(key)
        old = self.root/"old"
        old.mkdir()
        (old/SHEET).write_bytes(assets.read_action_archive(bundled, key))
        archive = assets.build_role_pack(key, self.root, assets=old)
        installed = assets.install_role_pack(key, archive)
        original = (installed/"manifest.json").read_bytes()
        self.assertEqual(assets.action_source(key), installed/SHEET)
        self.assertEqual(assets.action_source(key, IDLE_SHEET), bundled)
        self.assertFalse(packs.load("drums", "祐天寺若麦", idle=True)[0].isNull())
        self.assertFalse((installed/IDLE_SHEET).exists())
        self.assertEqual((installed/"manifest.json").read_bytes(), original)
        with patch.object(assets, "ROOT", self.root/"no-bundle"):
            p = Player("drums", "祐天寺若麦")
            self.addCleanup(p.close)
            p.load()
            self.assertIsNone(p.idle_sheet)
            p.advance(1.)
            self.assertNotEqual(p.frame, 0)
            p.advance(None)
            self.assertEqual(p.frame, 0)
            self.assertIs(p._image(), p.sheet)
        assets.install_role_pack(key, bundled)
        self.assertEqual(assets.action_source(key, IDLE_SHEET), installed/IDLE_SHEET)
        assets.install_role_pack(key, archive)
        self.assertEqual(assets.action_source(key, IDLE_SHEET), installed/IDLE_SHEET)
        (installed/IDLE_SHEET).write_bytes(b"damaged")
        self.assertEqual(assets.action_source(key, IDLE_SHEET), bundled)
        self.assertEqual(assets.action_source(key), installed/SHEET)

    def test_role_package_rejects_unknown_source_clip_or_unreviewed_sheet(self):
        key = "char_1037_amiya3"
        path = assets.action_source(key)
        with ZipFile(path) as archive:
            info = json.loads(archive.read("manifest.json"))
            data = archive.read(SHEET)
            idle = archive.read(IDLE_SHEET)
        self.assertEqual(assets.import_role_pack(path), "阿米娅（医疗）")
        installed = self.root / ".installed-v2" / key / SHEET
        self.assertEqual(assets.action_source(key), installed)
        source = self.root / "import.zip"
        bad = b"x"*len(data)
        forged = {**info["files"], SHEET: {"size": len(data), "sha256": hashlib.sha256(bad).hexdigest()}}
        wrong_idle = {**info["files"], IDLE_SHEET: info["files"][SHEET]}
        for patch_info, payload in [({"source": key}, data), ({"clip": "Idle"}, data), ({"slot": "piano"}, data),
                                    ({"idleClip": "Attack"}, data), ({"files": wrong_idle}, data),
                                    ({"files": forged}, bad), ({}, bad), ({"extraFile": True}, data)]:
            with ZipFile(source, "w") as archive:
                archive.writestr("manifest.json", json.dumps({**info, **patch_info}))
                archive.writestr(SHEET, payload)
                archive.writestr(IDLE_SHEET, data if patch_info.get("files") == wrong_idle else idle)
                if patch_info.get("extraFile"):
                    archive.writestr("../bad", b"")
            with self.assertRaises(PackError):
                assets.import_role_pack(source)
        self.assertEqual(installed.read_bytes(), data)
        with patch.object(assets, "ROOT", self.root / "no-bundled-resources"):
            installed.write_bytes(bad)
            self.assertEqual(packs.candidates("violin"), ())
            legacy = self.root / "ensemble-v1" / path.name
            legacy.parent.mkdir()
            legacy.write_bytes(path.read_bytes())
            self.assertEqual(packs.candidates("violin"), ("阿米娅（医疗）",))
            self.assertFalse(packs.load("violin", "阿米娅（医疗）")[0].isNull())

    def test_packaged_pet_resolves_the_same_verified_performance_archives(self):
        with patch.object(sys, "frozen", True, create=True):
            for key, action in PERFORMANCES.items():
                archive = assets.ROOT / assets.PACK_REPOSITORY_PATH / assets.pack_filename(key)
                self.assertEqual(assets.action_source(key), archive)
                self.assertIn(action.role, packs.candidates(action.slot))
                user_zip = self.root / archive.name
                user_zip.write_bytes(archive.read_bytes())
                self.assertEqual(assets.action_source(key), user_zip)
                user_zip.write_bytes(b"wrong zip")
                self.assertEqual(assets.action_source(key), archive)

    def test_settings_imports_regular_and_performance_assets_together(self):
        sources = [str(assets.action_source(key)) for key in PERFORMANCES]
        wardrobe = assets.ROOT / assets.PACK_REPOSITORY_PATH / assets.pack_filename("丰川祥子")
        self.enterContext(patch.object(assets, "ROOT", self.root / "no-bundled-resources"))
        assets.import_role_pack(wardrobe)
        self.assertTrue(assets.role_available("丰川祥子"))
        self.assertEqual(packs.candidates("piano"), ())
        self.settings.setValue("rehearsal/role/violin", "塞雷娅")
        self.settings.setValue("rehearsal/enabled", False)
        self.settings.setValue("rehearsal/role/piano", "")
        dialog = QDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.desk = SimpleNamespace(home=dialog, settings=self.settings)
        dialog.tabs = QTabWidget(dialog)

        def page(title):
            widget = QWidget(dialog.tabs)
            dialog.tabs.addTab(widget, title)
            return QVBoxLayout(widget)

        dialog.page = page
        rehearsal = dialog.desk.rehearsal = Rehearsal(dialog.desk)
        self.addCleanup(rehearsal.close)
        add_page(dialog)
        self.assertEqual(dialog.tabs.tabText(dialog.band_tab), "音乐与乐队")
        self.assertEqual([b.text() for b in dialog.findChildren(QPushButton)], ["导入角色资源"])
        self.assertFalse(dialog.auto_band_switch.isEnabled())
        self.assertTrue(dialog.cheer_switch.isChecked())
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "导入角色资源")
        selectors = {b.accessibleName(): b for b in dialog.findChildren(QComboBox)}
        self.assertFalse(selectors[SLOTS["piano"]].isEnabled())
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(wardrobe), *sources], "")):
            button.click()
        self.assertEqual(len(list((self.root / ".installed-v2").glob("*/manifest.json"))), 8)
        self.assertEqual(self.settings.value("rehearsal/role/piano"), "")
        for slot in ("piano", "violin", "guitar", "lead", "choir"):
            combo = selectors[SLOTS[slot]]
            self.assertTrue(combo.isEnabled())
            self.assertEqual([combo.itemData(i) for i in range(combo.count())], ["", *packs.candidates(slot)])
        self.assertEqual(selectors[SLOTS["violin"]].currentData(), "")
        self.assertEqual(selectors[SLOTS["piano"]].currentData(), "")
        self.assertEqual(selectors[SLOTS["lead"]].currentData(), "三角初华")
        selectors[SLOTS["piano"]].setCurrentIndex(1)
        self.assertEqual(self.settings.value("rehearsal/role/piano"), "丰川祥子")
        self.assertFalse(rehearsal.server.server.isListening())


if __name__ == "__main__":
    unittest.main()
