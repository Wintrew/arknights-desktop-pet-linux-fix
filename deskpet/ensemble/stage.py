"""Synchronize desktop musicians with RHINE's audible parts."""
from time import monotonic

from PySide6.QtCore import QObject, QRect, QTimer, Signal
from PySide6.QtWidgets import QApplication

from . import SLOTS, PlaybackClock, number, packs, slot_for
from .player import Player

REST_SECONDS = 1.


def role_for(settings, slot):
    candidates = packs.candidates(slot)
    default = candidates[0] if candidates else ""
    role = settings.value("rehearsal/role/"+slot, default, type=str)
    return role if role in candidates else ""


def _player_rect(message):
    box = message.get("playerRect")
    if not isinstance(box, dict):
        return QRect()
    return QRect(*(int(max(-100000, min(100000, number(box.get(field)))))
                   for field in ("x", "y", "width", "height")))


def transport_span(area, player_rect, players):
    """Reserve RHINE's controls only where the player meets the bottom row."""
    visible = area.intersected(player_rect)
    if not visible.isValid() or visible.bottom() < area.bottom()-max(p.height() for p in players):
        return None
    middle, half = visible.center().x(), min(190, area.width()//9)
    return middle-half, middle+half


def default_centres(area, player_rect, players):
    """Fill the bottom edges first. Leave a gap for the transport controls."""
    middle, gap = area.center().x(), min(190, area.width()//9)
    left, right = transport_span(area, player_rect, players) or (middle-gap, middle+gap)
    room = (left-area.left(), area.right()-right)
    sides = ([], [])
    used = [0, 0]
    for p in players:
        side = min((0, 1), key=lambda i: (used[i]+p.width()/2)/max(1, room[i]))
        sides[side].append(p)
        used[side] += p.width()+8

    for side, row in enumerate(sides):
        if not row:
            continue
        # On a narrow desktop bring their centres closer, keeping each
        # musician at normal pet scale and the outer sprites on screen.
        ends = (row[0].width()+row[-1].width())/2
        spread = min(1., max(0., room[side]-ends-8)/max(1., used[side]-8-ends))
        start = 8 + row[0].width()/2
        offset = 0
        for p in row:
            x = round(start+(offset+(p.width()-row[0].width())/2)*spread)
            yield p, area.right()-x if side else area.left()+x
            offset += p.width()+8


class Ensemble(QObject):
    presenceChanged = Signal(bool)

    def __init__(self, desk, server):
        super().__init__()
        self.desk = desk
        self.server = server
        self.settings = desk.settings
        self.enabled = self.settings.value("rehearsal/band", True, type=bool)
        self.players = {}
        self.clock = PlaybackClock()
        self.job = ""
        self.stage_screen = ""
        self.player_rect = QRect()
        self.layout = None
        self.audible_ids = set()
        self.play_until = {}
        self.cheer_until = 0.
        self.message = {}
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.advance)
        server.mixChanged.connect(self.mix)
        server.playbackSync.connect(self.sync)
        server.statusChanged.connect(self._check_automatic)

    def _check_automatic(self):
        if self.message.get("automatic") and not self.server.follow_playback:
            self.mix({})

    def sync(self, message):
        if self.job and message.get("job") == self.job:
            previous = self.clock.updated
            expected = self.clock.sample(monotonic())
            self.clock.sync(message)
            now = self.clock.updated
            self.stage_screen = message.get("stageScreen", "")
            self.player_rect = _player_rect(message)
            if (not self.clock.playing or message.get("muted") or now-previous > 1.
                    or expected is None or abs(expected-self.clock.position) > .4):
                self._reset_activity()
            if not self.clock.playing or message.get("muted"):
                return
            # Start the grace period at the first quiet packet. More quiet
            # packets must not keep extending it. Measure real time even at 2x.
            parts = message.get("active")
            active = {k for k in parts[:64] if isinstance(k, str)} if isinstance(parts, list) else set()
            self.cheer_until = float("inf") if active else min(self.cheer_until, now+REST_SECONDS)
            for key in self.audible_ids:
                if key in active:
                    self.play_until[key] = float("inf")
                elif key in self.play_until:
                    self.play_until[key] = min(self.play_until[key], now+REST_SECONDS)

    def _reset_activity(self):
        self.play_until.clear()
        self.cheer_until = 0.

    def set_enabled(self, value):
        self.enabled = value
        self.settings.setValue("rehearsal/band", value)
        self.server.band_settings_changed()
        self.rebuild()

    def set_role(self, slot, role):
        if slot not in SLOTS:
            return
        self.settings.setValue("rehearsal/role/"+slot, role if role in packs.candidates(slot) else "")
        self.rebuild()

    def reload_roles(self):
        for player in self.players.values():
            player.close()
        self.rebuild()

    def mix(self, message):
        if not message.get("enabled") or not isinstance(message.get("tracks"), list):
            message = {}
        job = message.get("job", "")
        if job != self.job:
            self.clock = PlaybackClock()
            self.stage_screen = ""
            self._reset_activity()
            self.job = job
        self.player_rect = _player_rect(message)
        self.message = message
        self.rebuild()

    def rebuild(self):
        had_players = bool(self.players)
        rows = self.message.get("tracks", []) if self.enabled else []
        lead = self.message.get("leadId", "voice_1")
        # The same performer can sing several voices or cover a recorded
        # stem and its MIDI parts. Keep one window and follow any audible ID.
        old = {p.role: p for p in self.players.values()}
        members = {}
        self.players = {}
        for row in rows[:24]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                continue
            key = row["id"]
            slot = slot_for(key, lead)
            role = role_for(self.settings, slot)
            if not role:
                continue
            if role not in members:
                player = old.pop(role, None) or Player(slot, role, self.settings)
                player.slot = slot
                player.gain = 0.
                player.solo = False
                player.audible_parts.clear()
                self.players[key] = members[role] = player
            player = members[role]
            gain = number(row.get("gain"), 1.)
            if gain > 0:
                player.audible_parts.add(key)
                player.gain = max(player.gain, gain)
            player.solo |= row.get("solo") is True
        for player in old.values():
            player.close()
            player.deleteLater()
        self.audible_ids = {key for p in members.values() for key in p.audible_parts}
        for key in self.play_until.keys() - self.audible_ids:
            del self.play_until[key]
        if not self.audible_ids:
            self.cheer_until = 0.
        self.layout = None
        if not self.players:
            self.timer.stop()
        elif not self.timer.isActive():
            self.timer.start()
        if bool(self.players) != had_players:
            self.presenceChanged.emit(bool(self.players))

    def _arrange(self):
        home = self.desk.home
        screens = QApplication.screens()
        percent = getattr(home, "size_percent", 100)
        layout = (home.display, percent, self.player_rect, [(s, s.availableGeometry()) for s in screens])
        if layout == self.layout:
            return
        self.layout = layout
        for player in self.players.values():
            player.set_size(percent)
        area = home.display.availableGeometry()
        for player, x in default_centres(area, self.player_rect, self.players.values()):
            player.place(home.display, screens, x)

    def advance(self):
        if not self.players:
            return
        self._arrange()
        now = monotonic()
        seconds = self.clock.sample(now) if now-self.clock.updated <= 1. else None

        def performing(player):
            return seconds is not None and any(now < self.play_until.get(k, 0.) for k in player.audible_parts)

        # Preserve the desktop population limit. Load at most one musician
        # per event-loop turn, keeping an in-progress drag on screen.
        remaining = self.desk.desktop_pet_limit-1
        for others in ("guests", "local_guests", "leaving"):
            remaining -= len(getattr(self.desk, others, ()))
        seats = sorted((p for p in self.players.values() if p.available), key=lambda p: (
            not p.captures_pointer(), not p.solo, not performing(p), not p.gain, p.slot == "choir"))
        seats = seats[:max(0, remaining)]
        loaded = False
        for player in self.players.values():
            if player not in seats:
                if player.sheet is not None:
                    player.close()
                continue
            screen = player.display
            if screen in self.desk.hidden_screens or (self.stage_screen and self.stage_screen == screen.name()):
                player.hide()
                continue
            if not loaded and not player.attempted:
                loaded = True
                player.load()
            if player.sheet is not None:
                player.set_passthrough(self.desk.home.mouse_passthrough)
                player.advance(seconds if performing(player) else None)
                if not player.isVisible():
                    player.show()

    def release(self):
        self.mix({})
        self.deleteLater()
