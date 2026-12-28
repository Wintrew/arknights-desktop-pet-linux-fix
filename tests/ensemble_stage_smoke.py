"""Offscreen regressions using the seven reviewed, packaged animations."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSettings, Qt, Signal
from PySide6.QtGui import QBitmap, QMouseEvent, QRegion
from PySide6.QtWidgets import QApplication, QPushButton

from deskpet.animation import role_assets
from deskpet.animation.performances import PERFORMANCES
from deskpet.ensemble import packs
from deskpet.ensemble.stage import Ensemble, default_centres


class Server(QObject):
    mixChanged = Signal(dict)
    playbackSync = Signal(dict)
    statusChanged = Signal()
    follow_playback = True

    def band_settings_changed(self):
        self.statusChanged.emit()


def mouse(player, kind, point):
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    event = QMouseEvent(kind, QPointF(player.mapFromGlobal(point)), QPointF(point), button, held, Qt.NoModifier)
    QApplication.sendEvent(player, event)


def drag(player, delta):
    local = player.rect().center()
    origin = player.mapToGlobal(local)
    mouse(player, QEvent.MouseButtonPress, origin)
    mouse(player, QEvent.MouseMove, origin+delta)
    mouse(player, QEvent.MouseButtonRelease, origin+delta)


def visible_bounds(player):
    return QRegion(QBitmap.fromImage(player.grab().toImage().createAlphaMask())).boundingRect()


class StageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(role_assets, "pack_directory", return_value=root))
        self.home = SimpleNamespace(display=self.app.primaryScreen(), size_percent=100, mouse_passthrough=False)
        self.desk = SimpleNamespace(home=self.home, settings=QSettings(str(root/"stage.ini"), QSettings.IniFormat),
                                    desktop_pet_limit=10, hidden_screens=())
        self.server = Server()
        self.stage = Ensemble(self.desk, self.server)
        self.addCleanup(self.stage.release)

    def mix(self, *tracks, job="song", automatic=True):
        rows = [dict(id=t) if isinstance(t, str) else t for t in tracks]
        self.server.mixChanged.emit(dict(enabled=True, job=job, automatic=automatic, tracks=rows))
        for _ in rows:
            self.stage.advance()
        return self.stage.players

    def sync(self, *active, job="song", playing=True, positionMs=700, **options):
        self.server.playbackSync.emit(dict(job=job, positionMs=positionMs, playing=playing, active=list(active), **options))
        self.stage.advance()

    def test_real_size_ground_and_idle_to_playing(self):
        players = self.mix(*(a.slot for a in PERFORMANCES.values()), "other")
        self.assertEqual(len(players), 7)
        area = self.home.display.availableGeometry()
        for p in players.values():
            self.assertTrue(p.isWindow() and p.isVisible())
            self.assertFalse(p.findChildren(QPushButton))
            self.assertEqual(p.frame, 0)
            self.assertEqual(p.geometry().bottom(), area.bottom())
            self.assertTrue(area.contains(p.geometry()))
            self.assertTrue(p.input_contains(p.rect().center()))
            self.assertFalse(p.input_contains(QPoint(0, 0)))
        drums = players["drums"]
        ground = visible_bounds(drums)
        self.assertEqual(drums.role, "祐天寺若麦")
        self.assertGreater(ground.width(), 245)
        self.assertAlmostEqual(ground.height(), visible_bounds(players["guitar"]).height(), delta=10)
        positions = [p.geometry() for p in players.values()]
        self.sync(*players)
        self.assertTrue(all(p.frame for p in players.values()))
        self.assertEqual([p.geometry() for p in players.values()], positions)
        self.assertEqual(visible_bounds(drums).bottom(), ground.bottom())
        for percent in (80, 60):
            self.home.size_percent = percent
            self.stage.advance()
            self.assertEqual(drums.geometry().bottom(), area.bottom())
            self.assertAlmostEqual(visible_bounds(drums).width(), ground.width()*percent/100, delta=2)
        # Every cell, including a high drumstick, fits the stable crop.
        for p in players.values():
            for i in range(packs.COLS*packs.ROWS):
                cell = p.sheet.copy(i%packs.COLS*packs.SIZE, i//packs.COLS*packs.SIZE, packs.SIZE, packs.SIZE)
                bounds = QRegion(QBitmap.fromImage(cell.createAlphaMask())).boundingRect()
                self.assertTrue(p.crop.contains(bounds), (p.role, i, bounds))

    def test_activity_grouping_mute_and_pause(self):
        players = self.mix(dict(id="piano", gain=0), "piano_high", dict(id="piano_low", gain=0),
                           "drums", "kick", "voice_1", "voice_2", automatic=False)
        self.assertEqual(list(players), ["piano", "drums", "voice_1"])
        keys, drums, vocals = players.values()
        self.sync("piano_low", "voice_2", "kick")
        self.assertFalse(keys.frame)
        self.assertTrue(drums.frame and vocals.frame)
        self.sync("piano_high")
        self.assertTrue(keys.frame)
        self.assertTrue(drums.frame and vocals.frame)
        self.sync("piano_high", playing=False)
        self.assertFalse(keys.frame or drums.frame or vocals.frame)
        self.sync("drums")
        self.assertTrue(drums.frame)
        self.sync()
        self.assertTrue(drums.isVisible() and drums.frame)
        self.sync("drums", muted=True)
        self.assertFalse(drums.frame)
        self.sync("drums")
        self.stage.clock.updated -= 2
        self.stage.advance()
        self.assertFalse(drums.frame)
        self.mix("drums", job="other")
        self.sync("drums")
        self.assertFalse(drums.frame)
        self.server.follow_playback = False
        self.server.statusChanged.emit()
        self.assertFalse(self.stage.players or self.stage.timer.isActive())

    def test_one_second_of_continuous_rest_per_instrument(self):
        drums, piano = self.mix("drums", "kick", "piano").values()

        def at(ms, *active, position=None):
            now = 100.+ms/1000
            with patch("deskpet.ensemble.monotonic", return_value=now), \
                    patch("deskpet.ensemble.stage.monotonic", return_value=now):
                self.sync(*active, positionMs=ms*2 if position is None else position, rate=2.)

        at(0, "kick", "piano")
        at(125)
        at(875, "drums")
        at(1000)
        at(1124)
        self.assertTrue(drums.frame and piano.frame)
        at(1125)
        self.assertTrue(drums.frame)
        self.assertFalse(piano.frame)
        at(1999)
        self.assertTrue(drums.frame)
        at(2000)
        self.assertFalse(drums.frame)
        at(2125, "drums")
        at(2250, position=50000)
        self.assertFalse(drums.frame)
        at(2375, "drums")
        self.mix(dict(id="drums", gain=0))
        self.assertFalse(drums.frame)
        self.mix("drums")
        at(2500)
        self.assertFalse(drums.frame)

    def test_drag_persists_only_one_player(self):
        drummer, keys = self.mix("drums", "piano").values()
        initial, other = drummer.pos(), keys.pos()
        mouse(drummer, QEvent.MouseButtonPress, initial)
        self.assertFalse(drummer.captures_pointer())
        drag(drummer, QPoint())
        self.assertFalse(self.desk.settings.contains(drummer.position_key))
        delta = QPoint(25 if initial.x() < 50 else -25, -100)
        drag(drummer, delta)
        grounded = initial+QPoint(delta.x(), 0)
        self.assertEqual(drummer.pos(), grounded)
        self.assertEqual(keys.pos(), other)
        self.assertFalse(self.desk.settings.contains(keys.position_key))
        self.sync("drums", playerRect=dict(x=50, y=0, width=500, height=1000))
        self.assertEqual(drummer.pos(), grounded)
        self.stage.set_enabled(False)
        self.assertFalse(drummer.isVisible())
        self.desk.settings.sync()
        self.stage.set_enabled(True)
        self.stage.advance()
        new = self.stage.players["drums"]
        self.assertIsNot(new, drummer)
        self.assertEqual(new.pos(), grounded)
        self.home.size_percent = 60
        self.stage.advance()
        self.assertEqual(new.geometry().bottom(), self.home.display.availableGeometry().bottom())
        self.mix("drums", job="second")
        self.assertEqual(self.stage.players["drums"].pos(), new.pos())

    def test_negative_origin_display_restore_and_disconnect(self):
        screen = SimpleNamespace(name=lambda: "left", availableGeometry=lambda: QRect(-1920, -80, 1920, 1040))
        p = self.mix("guitar")["guitar"]
        target = QPoint(-1200, 200)
        with patch.object(QApplication, "screenAt", return_value=screen):
            drag(p, target-p.pos())
        target.setY(screen.availableGeometry().bottom()+1-p.height())
        self.assertEqual(p.pos(), target)
        self.assertEqual(p.saved["screen"], "left")
        home = self.home.display
        p.place(home, [home], 100)
        self.assertTrue(home.availableGeometry().contains(p.geometry()))
        p.place(home, [home, screen], 100)
        self.assertEqual(p.pos(), target)
        self.desk.settings.sync()
        reopened = QSettings(self.desk.settings.fileName(), QSettings.IniFormat)
        self.assertEqual(reopened.value(p.position_key), p.saved)
        self.desk.hidden_screens = [screen]
        self.stage.advance()
        self.assertFalse(p.isVisible())
        self.desk.hidden_screens = []
        self.sync("guitar", stageScreen="left")
        self.assertFalse(p.isVisible())
        self.sync("guitar")
        self.assertTrue(p.isVisible())

    def test_passthrough_limits_and_missing_role(self):
        drums, keys = self.mix("drums", "piano").values()
        self.home.mouse_passthrough = True
        self.stage.advance()
        self.assertTrue(drums.windowFlags() & Qt.WindowTransparentForInput)
        self.assertTrue(drums.testAttribute(Qt.WA_TransparentForMouseEvents))
        old = drums.pos()
        drag(drums, QPoint(0, -50))
        self.assertEqual(drums.pos(), old)
        self.home.mouse_passthrough = False
        self.desk.desktop_pet_limit = 3
        self.desk.local_guests = ["guest"]
        self.sync("piano")
        self.assertFalse(drums.isVisible())
        self.assertTrue(keys.isVisible())
        self.assertFalse(keys.windowFlags() & Qt.WindowTransparentForInput)
        self.stage.set_role("piano", "")
        self.stage.advance()
        self.assertEqual(list(self.stage.players), ["drums"])
        self.assertTrue(drums.isVisible())
        self.assertFalse(keys.isVisible())

    def test_default_positions_leave_transport_clear(self):
        players = self.mix("drums", "piano", "bass", "guitar", "voice_1")
        area = QRect(-1920, 0, 1920, 1040)
        for rect in (area, QRect(), QRect(-1920, 240, 1280, 800)):
            middle = (rect if rect.isValid() else area).center().x()
            controls = QRect(middle-160, area.bottom()-130, 320, 130)
            for player, x in default_centres(area, rect, players.values()):
                bounds = QRect(x-player.width()//2, area.bottom()+1-player.height(),
                               player.width(), player.height())
                self.assertFalse(controls.intersects(bounds))
                self.assertTrue(area.contains(bounds))
