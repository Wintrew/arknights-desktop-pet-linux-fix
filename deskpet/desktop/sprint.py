"""水灯心的连点加速，沿用牵手跑的脚步和桌宠的落地恢复。"""
import math
import random
import shutil
import sys
import time
from collections import deque

from PySide6.QtCore import QPointF, QProcess, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication

from deskpet import ROOT
from deskpet.animation.actions._running import pose_running
from deskpet.animation.contacts import free_hands
from deskpet.animation.rig import HAND, LEG
from deskpet.animation.wheelchair import uses_seat
from deskpet.desktop.pose_sprite import pose_sprite
from deskpet.desktop.screen_edges import DOWN, surface_floor


DURATION = 10.
TRIP_CLICKS = 5
TRIP_CHANCE = .30
GHOST_INTERVAL = .085
GHOST_LIFETIME = .38
SOUND_SETTING = "sprintSound"


def _play_boom():
    """One quiet, asynchronous cue. The wake also works on silent desktops."""
    sound = ROOT / "assets/effects/sprint_boom.wav"
    if QApplication.platformName() in ("offscreen", "minimal") or not sound.is_file():
        return
    if sys.platform == "win32":
        import winsound
        try:
            winsound.PlaySound(str(sound), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass  # No playback device.
    else:
        player = "/usr/bin/afplay" if sys.platform == "darwin" else shutil.which("paplay") or shutil.which("pw-play")
        if player:
            QProcess.startDetached(player, [str(sound)])


class Sprint:
    def __init__(self):
        self.cancel()
        self.clicks = 0
        self.until = 0.
        self.phase = 0.
        self.base = None
        self.near = set()
        self.pose_time = None
        self.ghosts = deque(maxlen=5)
        self.sounded = False

    def cancel(self):
        self.origin = None

    def press(self, pet, event):
        self.cancel()
        if (event.button() != Qt.LeftButton or pet.mode not in ("walk", "hover")
                or pet.surface != DOWN or pet.exit_direction is not None or pet.descent
                or pet.menu_open or pet.rig.carrying or uses_seat(pet.rig)
                or pet.control.editor or (pet.control.furniture and pet.control.furniture.pose)
                or pet.effects.target.contains(event.position())
                or not pet.body_region.contains(event.position().toPoint())):
            return
        self.origin = event.globalPosition()
        self.pressed = time.monotonic()

    def move(self, event):
        if (self.origin is not None and
                (event.globalPosition()-self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.cancel()

    def release(self, pet, event):
        self.move(event)
        if self.origin is None:
            return False
        self.cancel()
        now = time.monotonic()
        if (event.button() != Qt.LeftButton or pet.hands_free_drag
                or now-self.pressed >= QApplication.startDragTime()/1000.
                or pet.mode not in ("held", "walk", "hover") or pet.pin_lifted
                or uses_seat(pet.rig) or pet.rig.carrying):
            return False
        if not self.active(now):
            self.phase = 0.
            self.base = None
        self.clicks += 1
        self.until = now+DURATION
        if not pet.control.active:
            # The ordinary press may already have picked up a hand or boot.
            # A stationary click should resume travel without a landing delay.
            pet.cancel_pointer_interaction()
            pet.clear_window_highlight()
            pet.mode = "walk"
            pet.grip = HAND
            pet.angle = pet.spin = pet.weight = pet.air = pet.hands = pet.grip_speed = 0.
            pet.velocity = QPointF()
            pet.skip_hover = True
            pet.rig.walk(True)
        event.accept()
        return True

    def active(self, now=None):
        if not self.clicks:
            return False
        if (time.monotonic() if now is None else now) >= self.until:
            self.clicks = 0
            self.near.clear()
            self.ghosts.clear()
            self.sounded = False
            return False
        return True

    @property
    def factor(self):
        return 1.+.2*self.clicks

    def walk(self, pet, area, stride):
        if uses_seat(pet.rig) or pet.rig.carrying:
            pet.walk_across_displays(area, stride)
            return
        start = pet.root.x()
        pet.walk_across_displays(area, stride*self.factor)
        if pet.mode == "walk" and pet.surface == DOWN:
            self.pose(pet, abs(pet.root.x()-start), surface_floor(area, DOWN), 1.)
            self.pass_by(pet, start)

    def pose(self, pet, distance, floor, scale):
        """Advance the gait by actual travel, including projected manual movement."""
        self.pose_time = pet.last_time if distance > 0 else None
        if distance > 0 and self.clicks >= TRIP_CLICKS and not self.sounded:
            self.sounded = True
            if pet.settings.value(SOUND_SETTING, True, type=bool):
                _play_boom()
        rig = pet.rig
        height = rig.standing_height
        stride = .59*height
        self.phase = (self.phase+distance/(stride*scale)) % 1.
        if self.base is None:
            # The underlying walk shifts both feet sideways. Use one neutral
            # origin for the run so a planted foot stays put as the body moves.
            center = .5*(rig.sole_point(0).x()+rig.sole_point(1).x())
            self.base = center/height, rig.support()[2]/height
        center, offset = self.base
        pet.spin = 0.
        pet.root.setY(floor+offset*height*scale)
        pose_running(pet, self.phase, stride, center*height, floor, 1., scale=scale)
        for hand in free_hands(rig):
            swing = math.cos(math.tau*(self.phase+.5*hand))
            target = rig.shoulder(hand)+QPointF(.45*swing, .69-.12*swing)*rig.arm_span(hand)
            rig.aim_hand(hand, target, 1., redraw=False)

    def trail(self, pet):
        """Draw recent running poses and a pressure wave on the click-through prop layer."""
        if (self.clicks < TRIP_CLICKS or self.pose_time != pet.last_time or not pet.angle
                or pet.mode not in ("walk", "hover") or pet.surface != DOWN or pet.portal
                or uses_seat(pet.rig) or pet.rig.carrying):
            self.ghosts.clear()
            return None
        now = time.monotonic()
        height = pet.rig.standing_height
        if self.ghosts and (pet.facing != self.heading or height != self.height or now-self.ghosts[-1][0] > .2):
            self.ghosts.clear()
        if not self.ghosts:
            self.heading, self.height, self.burst = pet.facing, height, now
        if not self.ghosts or now-self.ghosts[-1][0] >= GHOST_INTERVAL:
            image, rect = pose_sprite(pet.rig)
            if image.isNull():
                return None
            with QPainter(image) as tint:
                tint.setCompositionMode(QPainter.CompositionMode_SourceAtop)
                tint.fillRect(image.rect(), QColor(51, 209, 255, 148))
            self.ghosts.append((now, QPointF(pet.root), rect, image))

        # Local +x always faces forward. Preserve the actual travel of the
        # runner, including depth movement and the small lift of each step.
        bounds = QRectF(-1.55*height, -1.24*height, 2.*height, 1.54*height).toAlignedRect()
        wake = QImage(bounds.size(), QImage.Format_ARGB32_Premultiplied)
        wake.fill(Qt.transparent)
        inverse = pet.basis().inverted()[0]
        with QPainter(wake) as p:
            p.translate(-bounds.topLeft())
            if pet.control.room and pet.control.depth > 0:
                hidden = pet.control.room.occluded(pet.geometry(), pet.control.furniture.visible_depth)
                if not hidden.isEmpty():
                    p.setClipRegion(QRegion(bounds)-inverse.map(hidden.translated(-pet.origin.toPoint())))
            p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
            for stamp, root, rect, image in self.ghosts:
                age = now-stamp
                if .025 < age < GHOST_LIFETIME:
                    p.setOpacity(.53*(1.-age/GHOST_LIFETIME))
                    p.drawImage(rect.translated(inverse.map(root-pet.root)), image)
            p.setOpacity(1.)
            p.scale(height, height)
            _paint_wake(p, now-self.burst)
        return QPointF(bounds.topLeft()), wake

    def pass_by(self, pet, start):
        """One roll per encounter, even at high frame rates or if a step spans a whole guest."""
        desk, end = pet.desktop, pet.root.x()
        if (self.clicks < TRIP_CLICKS or not desk or pet.control.depth > 1.
                or pet.control.platform_height or pet.control.jump):
            self.near.clear()
            return
        if abs(end-start) < .01:
            return
        near = set()
        for other in (desk.home, *desk.visitor_pets):
            if (other is pet or other in desk.eggs.actors or other.surface != DOWN or other.gravity_direction != DOWN
                    or other.display != pet.display or other.isHidden() or other.control.active
                    or other.mode not in ("walk", "hover") or other.exit_direction is not None
                    or other.menu_open or other.descent or other.portal or other.file_drag_over
                    or other.rig.carrying or uses_seat(other.rig) or desk.policy_controls(other)):
                continue
            reach = .17*min(pet.rig.standing_height, other.rig.standing_height)
            x = other.root.x()
            if min(start, end)-reach <= x <= max(start, end)+reach:
                near.add(id(other))
                if id(other) not in self.near and random.random() < TRIP_CHANCE:
                    _stumble(other, 1 if end > start else -1)
        self.near = near


def _paint_wake(p, elapsed):
    """Two expanding shock fronts, followed by thin trails of blue spray."""
    for i in range(7):
        t = (elapsed*2.8 + i*.37) % 1.
        y = -.82 + .115*i
        p.setPen(QPen(QColor(107, 236, 255, round(205*math.sin(math.pi*t))), .008 if i%2 else .014))
        p.drawLine(QPointF(-.19-.57*t, y), QPointF(-.33-.91*t, y+.035))
    for delay in (0., .11):
        t = (elapsed % 1.45-delay)/.55
        if 0. <= t < 1.:
            centre = QPointF(-.11-.73*t, -.54)
            for colour, width in (("#38c8ff", .052), ("#e8feff", .017)):
                p.setOpacity((1.-t)*(.52 if width > .02 else 1.))
                p.setPen(QPen(QColor(colour), width))
                p.drawEllipse(centre, .08+.18*t, .31+.28*t)


def _stumble(pet, direction):
    """Pitch forward over a caught foot, then hand off to the normal fall and recovery."""
    pet.rig.walk(False)
    pet.grip = LEG
    pet.begin_fall()
    pet.spin = direction*12.
    pet.velocity = QPointF(direction*100., -150.)*math.sqrt(pet.size_percent/100.)
    pet.skip_hover = True
