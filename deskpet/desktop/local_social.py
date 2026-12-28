"""Offline encounters. Only the chosen pair needs to prepare any animations."""
from itertools import combinations
import random
from time import monotonic

from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication

from deskpet.animation.wheelchair import uses_seat
from deskpet.desktop.screen_edges import DOWN
from deskpet.desktop.social_motion import SocialMotion, can_move
from deskpet.social.local import SocialMind
from deskpet.social.planner import MAX_DISTANCE, Choice, encounter_distance


TITLES = {"greet": "挥手问好", "high_five": "击掌", "chase": "追逐打闹", "stroll": "结伴散步",
          "rest": "偷偷摸鱼", "watch": "围观", "nod": "点头", "wave": "挥手"}
TRIALS = ("greet", "high_five", "chase", "stroll", "rest")
TRAVEL = ("chase", "stroll")
GESTURES = ("wave", "nod", "high_five")


class LocalEncounters:
    """One social scene at a time, owned separately from player and cloud scripts."""
    def __init__(self, director):
        self.director = director
        self.desk = director.desktop
        self.enabled = False
        self.mind = None
        self.status = "本地运行，无需密钥。开启后会切换到本地模式。"
        self.members = ()
        self.runner = self.motion = None
        self.launching = False
        self.rest = None
        self.held = {}
        self.trial = None
        self.last = {}
        self.retry = {}
        self.rng = random.Random()

    def start(self, cards):
        self.enabled = True
        if self.mind is None:
            self.mind = SocialMind(cards, self.rng)
        self.next_pair = self.next_watch = monotonic()
        self.next_idle = self.next_pair + 65.
        self.status = "等待同屏干员相遇 · 拎起一位干员试试"

    def stop(self):
        if not self.enabled:
            return
        self.enabled = False
        self.trial = None
        self.held.clear()
        self._cancel()
        self._wake()
        self.status = "本地互动已关闭"

    def interrupt(self, pet):
        # Called by RoamingDesktop before it releases its own policy/action.
        if self.launching:
            return
        if pet in self.members:
            self._finish(False)
        if self.rest and pet is self.rest[0]:
            self.rest = None
        self.held.pop(pet, None)
        self.next_idle = max(self.next_idle, monotonic() + 65.)

    def _play(self, program, actor, partner=None):
        # run_policy notifies the social director for each participant. An
        # invitation or its closing high-five is not a user takeover.
        self.launching = True
        try:
            if not self.desk.run_policy(program, actor, partner):
                return False
            self.runner = self.desk.policy_runner
            return True
        finally:
            self.launching = False

    def _cancel(self):
        if self.runner is not None and self.runner is self.desk.policy_runner:
            self.desk.interrupt_actions(self.members[0])
        if self.members:
            self._finish(False)

    def _wake(self):
        if self.rest:
            pet, bench = self.rest
            self.rest = None
            if pet.mode == "rest" and pet.bench is bench and pet.rest_press is None:
                pet.start_rise()

    def _check_rest(self):
        if not self.rest:
            return
        pet, bench = self.rest
        if pet.mode != "rest" or pet.bench is not bench:
            self.rest = None
        elif not pet.mouse_passthrough and pet.rest_press is None:
            cursor, height = QCursor.pos(), pet.rig.standing_height
            if (abs(cursor.x()-pet.root.x()) < .85*height
                    and abs(cursor.y()-(pet.rest_floor-.5*height)) < .85*height):
                self._wake()
                self.status = f"{pet.rig.name}发现博士，起身继续走"

    def _take_break(self, actors, now):
        options = [p for p in actors if not uses_seat(p.rig) and now >= p.join_after]
        if not options:
            return False
        pet = self.rng.choices(options, weights=[
            1.3 - self.mind.personality(p.rig.name).playfulness for p in options])[0]
        pet.start_rest(automatic=True)
        if pet.mode != "rest":
            return False
        pet.rest_until = now + self.rng.uniform(9., 16.)
        self.rest = pet, pet.bench
        self.status = f"{pet.rig.name}在偷偷摸鱼 · 鼠标靠近会起身"
        self.next_idle = now + self.rng.uniform(100., 155.)
        self.next_pair = max(self.next_pair, now + 10.)
        return True

    def request_trial(self, kind):
        """Play at the next safe opportunity, never move a pet to stage a preview."""
        if self.enabled and kind in TRIALS:
            self.trial = kind, monotonic() + 45.
            self.status = f"等待合适的站位 · {TITLES[kind]}"

    def _busy(self):
        d = self.desk
        return d.cup or d.stool_race or d.home.control.active

    def _actors(self, pets):
        return [p for p in self.director.actors(local_pets=pets)
                if p.gravity_direction == DOWN and not p.fullscreen_hidden
                and not (p.control.depth or p.control.pending or p.rig.stool
                         or p.waiting_for_duet or (p.sprint and p.sprint.active()))]

    def tick(self, now):
        d = self.desk
        self._check_rest()
        if self.trial and now >= self.trial[1]:
            self.status = "暂时没有合适的站位，请让干员在同一屏幕靠近后重试"
            self.trial = None
        if self._busy():
            self._cancel()
            return
        if self.motion:
            if self.motion.status == "completed":
                # Waiting for the next scan lets both actors finish their last
                # batched movement frame before switching to a shared contact.
                if not self.runner and not self._play({"op": "high_five"}, *self.members):
                    self._finish(True)
            elif not self.motion.valid():
                self._cancel()
            return
        effects = getattr(d, "eggs", None)
        if (self.members or d.policy_runner or d.pair_contact or d.gesture_action
                or (effects and effects.current)
                or QApplication.activePopupWidget() or QApplication.activeModalWidget()):
            return

        # A network visitor belongs to its sender. Only use local windows here.
        pets = (d.home, *d.residents, *d.local_guests)
        held = {p: p.grab_start for p in pets if p.mode == "held" and p.grab_start is not None and p.isVisible()}
        fresh = [p for p, grip in held.items() if self.held.get(p) is not grip]
        self.held = held
        if held:
            if fresh and now >= self.next_watch:
                self._watch(fresh[0], self._actors(pets), now)
            return
        if any(p.menu_open for p in pets):
            return
        requested = self.trial[0] if self.trial else None
        idle = now >= self.next_idle and self.rest is None
        if not requested and not idle and (now < self.next_pair or len(pets) < 2):
            return
        actors = self._actors(pets)
        if requested == "rest" or (idle and not requested):
            if self._take_break(actors, now):
                self.trial = None
                return
            self.next_idle = now + 8.
            if requested:
                return
        if len(actors) < 2 or (not requested and now < self.next_pair):
            return
        pair = self._shortlist(actors, now, requested)
        if pair and self._invite(pair, requested):
            self.trial = None
        elif pair and not requested:
            # A declined invitation does not count as a successful encounter.
            self.retry[self._key(pair)] = now + 7.

    @staticmethod
    def _key(pair):
        return tuple(sorted(p.rig.name for p in pair))

    def _shortlist(self, actors, now, requested):
        views = {p: self.director.view(p) for p in actors}
        best, best_score = None, float("-inf")
        for p, q in combinations(actors, 2):
            if p.display != q.display:
                continue
            a, b = views[p], views[q]
            distance = encounter_distance(a, b)
            if not .48 <= distance <= MAX_DISTANCE:
                continue
            dx = b.x - a.x
            approaching = a.facing * dx > 0 and b.facing * dx < 0
            if not requested:
                if not approaching and a.facing != b.facing:
                    continue
                if self.retry.get(self._key((p, q)), 0.) > now:
                    continue
                if max(self.last.get(a.role, 0.), self.last.get(b.role, 0.)) > now - 21.:
                    continue
            if requested in TRAVEL and not (can_move(p, q, requested) or can_move(q, p, requested)):
                continue
            # Prefer a readable gap, partners moving toward one another and
            # familiar faces. A long absence outweighs familiarity.
            score = 1.2*approaching - abs(distance-1.25)
            score += .6*self.mind.affinity(a.role, b.role) + .8*(self.mind.buddy(a.role) == b.role)
            score += sum(min(1., (now-self.last.get(name, now-100.))/100.) for name in (a.role, b.role))
            if score > best_score:
                best, best_score = (p, q), score
        return best

    def _invite(self, pair, requested):
        scene = self.director.scene(pair, GESTURES)
        if not scene:
            return False
        legal = {(c.op, c.actor == "B") for c in scene.choices}
        for reverse in (False, True):
            p, q = pair[::-1] if reverse else pair
            if ("greet", reverse) in legal:
                for op in TRAVEL:
                    if can_move(p, q, op):
                        legal.add((op, reverse))
        decision = ((requested, False) if requested else
                    self.mind.choose(scene.a.role, scene.b.role, {op for op, _ in legal}))
        if not decision:
            return False
        op, swap = decision
        if (op, swap) not in legal:
            swap = not swap
            if (op, swap) not in legal:
                return False
        p, q = pair[::-1] if swap else pair
        program = Choice("A", "greet" if op in TRAVEL else op).policy()
        if not self._play(program, p, q):
            return False
        self.members = p, q
        self.kind = op
        if op in TRAVEL or op == "greet":
            # Hold the listener in place while each half of the invitation plays.
            p.social_walk = q.social_walk = self
        self.status = f"{p.rig.name}和{q.rig.name} · {TITLES[op]}"
        return True

    def _watch(self, subject, actors, now):
        watcher = min((p for p in actors if p is not subject and p.display == subject.display),
                      key=lambda p: abs(p.root.x()-subject.root.x()), default=None)
        if watcher is None:
            return
        facing = watcher.facing
        watcher.facing = 1 if subject.root.x() >= watcher.root.x() else -1
        if not self._play({"op": "nod", "duration_s": .95}, watcher):
            watcher.facing = facing
            return
        # Only the observer is a participant. The held pet stays with the mouse.
        self.desk.gesture_action.facing = facing
        self.members = (watcher,)
        self.kind = "watch"
        self.next_watch = now + 6.
        self.status = f"{watcher.rig.name}在围观{subject.rig.name}"

    def policy_finished(self, runner):
        if runner is not self.runner:
            return
        self.runner = None
        if runner.status != "completed" or self._busy():
            self._finish(False)
        elif self.kind in TRAVEL and not self.motion:
            p, q = self.members
            if can_move(p, q, self.kind):
                self.motion = SocialMotion(p, q, self.kind)
            else:
                self._finish(False)
        else:
            self._finish(True)

    def advance(self, pet, dt):
        """Return True only when this actor's frame was submitted here."""
        if pet.mode != "walk" or pet.file_drag_over or pet.rig.carrying or self._busy():
            self._cancel()
            return False
        if self.motion and self.motion.status == "running":
            result = self.motion.advance(dt, pet)
            if result == "running":
                return True
            if result != "completed" or self.kind != "chase":
                self._finish(result == "completed")
                return False
        if self.motion is None or self.motion.status == "completed":
            other = self.members[1] if pet is self.members[0] else self.members[0]
            pet.facing = 1 if other.root.x() >= pet.root.x() else -1
            pet.rig.walk(False)
            pet.rig.step(dt, pet.side, 0., 0., face=pet.face_override or 0, redraw=False)
            pet.align_to_surface(pet.display.availableGeometry(), pet.ground_offset())
            pet.render_motion()
            return True
        return False

    def _finish(self, success):
        now = monotonic()
        if self.motion is not None:
            self.motion.cancel()
            self.motion = None
        if success and len(self.members) == 2:
            p, q = self.members
            a, b = p.rig.name, q.rig.name
            self.mind.completed(a, b, self.kind)
            self.last[a] = self.last[b] = now
            self.retry[self._key(self.members)] = now + 47.
            self.next_pair = now + self.rng.uniform(13., 19.)
            if self.mind.buddy(a) == b:
                self.status = f"固定搭档 · {a}和{b} · {TITLES[self.kind]}"
            else:
                self.status = f"刚刚 · {a}和{b} · {TITLES[self.kind]}"
        elif not success:
            self.next_pair = max(self.next_pair, now + 3.)
            self.status = "互动已中断，等待下次相遇"
        for pet in self.members:
            if pet.social_walk is self:
                pet.social_walk = None
                if pet.mode == "walk" and not pet.rig.carrying:
                    pet.rig.walk(True)
        self.runner = None
        self.members = ()
