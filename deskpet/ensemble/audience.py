"""Temporary floor rules and walk-in positions for the desktop audience."""
from deskpet.desktop.screen_edges import DOWN, nearest_space
from .stage import transport_span


class BandAudience:
    def __init__(self, desk, band):
        self.desk = desk
        self.band = band
        self.saved_motion = None
        self.targets = {}
        self.next_layout = 0.
        band.presenceChanged.connect(self._presence)

    def clear(self):
        self.targets.clear()
        self.next_layout = 0.

    def _presence(self, present):
        self.clear()
        home = self.desk.home
        if present:
            self.saved_motion = (home.gravity_direction, home.orbit_enabled)
            direction, orbit = DOWN, False
        else:
            direction, orbit = self.saved_motion
            self.saved_motion = None
        # New visitors inherit the current home rules. Restore the entire
        # live group, including anyone who arrived during this performance.
        for pet in (home, *self.desk.visitor_pets):
            pet.gravity_direction = direction
            pet.orbit_enabled = orbit
            # Fall on the next free frame, never in the middle of a handoff,
            # pointer drag, scripted interaction or manual control.
            pet.band_realign = True

    def _ready(self, pet):
        link = getattr(pet, "visit_link", None)
        return (pet.mode in ("walk", "dance") and pet.surface == DOWN
                and pet.exit_direction is None and not pet.control.active
                and not pet.menu_open and not pet.music and not pet.rig.carrying
                and not pet.file_drag_over and pet.file_press is None
                and not (link and (link.wait_for_handoff or link.closed))
                and not self.desk.policy_controls(pet)
                and not any(p.role == pet.rig.name for p in self.band.players.values()))

    def _layout(self, now):
        desk = self.desk
        players = [p for p in self.band.players.values() if p.isVisible()]
        previous, self.targets = self.targets, {}
        self.next_layout = now+.15
        if not players:
            return
        pets = (desk.home, *desk.visitor_pets, *desk.leaving)
        for screen in {p.display for p in pets if not p.isHidden()}:
            if screen in desk.hidden_screens or (self.band.stage_screen and screen.name() == self.band.stage_screen):
                continue
            area = screen.availableGeometry()
            occupied = [(b.rect.left(), b.rect.right()) for b in desk.benches_on(screen)]
            for player in players:
                if player.display == screen:
                    rect = player.geometry()
                    occupied.append((rect.left(), rect.right()+1))
            controls = transport_span(area, self.band.player_rect, players)
            if controls:
                occupied.append(controls)
            waiting = []
            for pet in pets:
                if pet.display != screen or pet.isHidden():
                    continue
                if pet not in desk.leaving and self._ready(pet):
                    waiting.append(pet)
                elif pet.surface == DOWN and pet.root.y() >= area.bottom()-2*pet.size_percent:
                    x, r = pet.root.x(), .88*pet.size_percent
                    occupied.append((x-r, x+r))
            # Keep previously allocated places first. Never reserve the
            # entire transparent input window around a regular pet.
            def priority(pet):
                x = previous.get(pet, pet.root.x())
                r = .52*pet.size_percent
                blocked = any(a < x+r and b > x-r for a, b in occupied)
                return blocked, pet not in previous, pet.root.x()

            for pet in sorted(waiting, key=priority):
                preferred = previous.get(pet, pet.root.x())
                for factor in (.88, .52):
                    radius = factor*pet.size_percent
                    target = nearest_space(area, occupied, preferred, radius, gap=8.)
                    if target is not None:
                        self.targets[pet] = target
                        occupied.append((target-radius, target+radius))
                        break

    def advance(self, pet, dt, now, floor, rhythm):
        if not self._ready(pet):
            self.targets.pop(pet, None)
            return False
        if now >= self.next_layout:
            self._layout(now)
        target = self.targets.get(pet)
        if target is None:
            return False
        if abs(pet.root.x()-target) > .01:
            pet.approach_dance(target, dt, floor)
            return True
        return pet.dance_tick(dt, now, floor, state=rhythm, choice="应援跳")
