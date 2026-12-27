"""Schedule short, interruptible encounters on the ordinary desktop."""
import ctypes
from datetime import datetime, timedelta
import random
import sys
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCursor

from deskpet.animation.wheelchair import uses_seat
from deskpet.desktop.cameos import Livestream, NightSign, Stare, Whirlwind
from deskpet.desktop.screen_edges import DOWN
from deskpet.desktop.tenzin import Tenzin
from deskpet.desktop.water_clone import WaterClone


AMBIENT = {"凛御银灰": Tenzin, "尤里卡": Livestream, "霍尔海雅": Whirlwind, "缪尔赛思": WaterClone}
HOLD_SECONDS = 2.5


def recent_input(mouse_moved):
    """Use only elapsed idle time. Other platforms can rely on cursor movement."""
    if sys.platform == "win32":
        info = (ctypes.c_uint32 * 2)(8, 0)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return (ctypes.windll.kernel32.GetTickCount() - info[1]) % 2**32 < 60000
    return mouse_moved


class EasterEggs:
    def __init__(self, desktop):
        self.desktop = desktop
        self.current = self.owner = None
        self.actors = ()
        self.ready = {}
        self.held = {}
        self.pause_until = 0.
        self.last_night = None
        self.cursor = QCursor.pos()
        self.moved_at = -float("inf")
        self.timer = QTimer(desktop)
        self.timer.timeout.connect(self.scan)
        self.timer.start(400)

    def available(self, pet):
        desk = self.desktop
        return (desk.available_for_duet(pet, modes=("walk",))
                and pet.gravity_direction == DOWN and not pet.fullscreen_hidden
                and not (pet.control.active or pet.control.depth or pet.control.jump or pet.control.pending
                         or pet.portal or pet.descent or pet.window_seat or pet.rig.stool
                         or pet.tickle_started is not None or pet.file_press is not None
                         or pet.waiting_for_duet or desk.policy_controls(pet)
                         or pet is desk.duet_traveller or (desk.duet and pet in (desk.home, desk.duet.guest))
                         or (desk.gesture_action and desk.gesture_action.target is pet)
                         or (pet.sprint and pet.sprint.active())
                         or (pet is desk.home and (desk.net.pending or desk.net.active or desk.outbound_delivery))))

    def scan(self):
        desk = self.desktop
        now = time.monotonic()
        pets = (desk.home, *desk.visitor_pets)
        cursor = QCursor.pos()
        if cursor != self.cursor:
            self.cursor, self.moved_at = cursor, now
        # Pinning replaces a stationary hold after four seconds. Count each
        # actual pickup once, even if the user keeps moving the pointer.
        held = {}
        for pet in pets:
            if pet.mode == "held" and pet.grab_start is not None and pet.isVisible():
                grip, since = self.held.get(pet, (None, now))
                held[pet] = (pet.grab_start, since if grip is pet.grab_start else now)
        self.held = held
        if desk.cup or desk.stool_race or desk.home.control.active:
            self.finish()
            return
        for pet, (_, since) in held.items():
            if now - since < HOLD_SECONDS or not (pet.pin_lifted or pet.hands_free_drag):
                continue
            for doctor in pets:
                if (doctor is not pet and doctor.rig.name == "凯尔希" and doctor.display == pet.display
                        and self.available(doctor)):
                    held[pet] = (pet.grab_start, float("inf"))
                    self.finish()
                    self.start(doctor, Stare(doctor, pet))
                    return

        if self.current is not None or now < self.pause_until or held:
            return
        local = datetime.now()
        night = (local - timedelta(hours=5)).date()
        if (local.hour >= 23 or local.hour < 5) and self.last_night != night:
            for pet in pets:
                if pet.rig.name == "阿米娅" and self.available(pet) and recent_input(now-self.moved_at < 60.):
                    self.last_night = night
                    self.start(pet, NightSign(pet))
                    return

        # Keep the schedule by role so changing outfit or replacing a guest
        # cannot multiply the number of timers or leave references to windows.
        for pet in pets:
            name = pet.rig.name
            if name not in AMBIENT:
                continue
            if name not in self.ready:
                self.ready[name] = now + random.uniform(25., 70.)
            if now < self.ready[name] or not self.available(pet):
                continue
            others = [p for p in pets if p is not pet and p.display == pet.display and self.available(p)]
            others.sort(key=lambda p: abs(p.root.x()-pet.root.x()))
            scene = AMBIENT[name]
            if scene is Tenzin and uses_seat(pet.rig):
                continue
            if scene is Whirlwind:
                others = [p for p in others if abs(p.root.x()-pet.root.x()) <= 2.*pet.rig.standing_height
                          and not uses_seat(p.rig)]
            if scene in (Whirlwind, WaterClone) and not others:
                continue
            self.ready[name] = now + random.uniform(100., 200.)
            self.start(pet, scene(pet, others))
            return

    def start(self, owner, effect):
        self.owner, self.current = owner, effect
        self.screen = owner.display
        self.area = self.screen.availableGeometry()
        # Tenzin and the water double are purely visual. Only staged scenes
        # take over movement, and only for their own participants.
        self.actors = getattr(effect, "actors", ())
        self.members = {p: (p.rig, p.size_percent) for p in (owner, *self.actors)}

    def advance(self, pet, dt):
        """One clock drives the scene. Return whether it supplied this pet's frame."""
        if self.current is None or pet not in self.members:
            return False
        if (self.desktop.cup or self.desktop.stool_race or self.desktop.home.control.active
                or any((p.rig, p.size_percent) != original or not self.available(p)
                       or p.display != self.screen or p.display.availableGeometry() != self.area
                       for p, original in self.members.items())):
            self.finish()
            return False
        if pet is self.owner and not self.current.advance(dt):
            self.finish()
            return False
        return pet in self.actors

    def interrupt(self, pet):
        if self.current is not None and pet in self.members:
            self.finish()

    def finish(self):
        if self.current is None:
            return
        effect, self.current = self.current, None
        self.members.clear()
        self.owner, self.actors = None, ()
        self.pause_until = time.monotonic() + 12.
        effect.close()

    def close(self):
        self.timer.stop()
        self.held.clear()
        self.finish()
