"""One grounded pose for the desktop and every OBS view of a motion session."""

from collections import deque
from dataclasses import replace
import math

from PySide6.QtCore import QPointF
from PySide6.QtGui import QTransform

from deskpet.animation.actions._base import ease
from deskpet.animation.blink import CLOSED_PHASE
from deskpet.animation.contact_layers import paint_contact
from deskpet.animation.contacts import free_hands, reach_hand, world_anchor
from deskpet.animation.rig import DENSITY, DESKTOP_BASE_SCALE, FOREARM, PALM
from deskpet.animation.wheelchair import uses_seat
from deskpet.mocap.frame import MotionFrame
from deskpet.mocap.reach import ArmReach, WristAtNose


def _clamp(value, low=0., high=1.):
    return max(low, min(high, value))


def _follow_angle(value, target, dt):
    # Suppress small landmark oscillations but catch a deliberate turn quickly.
    change = target-value
    rate = 5. + 28.*ease((abs(change)-2.5)/9.)
    return value + change*(1.-math.exp(-rate*dt))


class _Pet:
    """A rig in stage pixels. Never takes ownership of the supplied rig."""

    def __init__(self, rig, x, facing):
        self.rig, self.facing = rig, facing
        self.root = QPointF(x, 0.)
        self.step(.35)
        # Remember the ordering in the unposed rig, even if the arms cross.
        sides = sorted(rig.profile.hand_sides, key=lambda i: self.rig.shoulder(i).x()*facing)
        free = free_hands(rig)
        self.control_sides = tuple(i if i in free else None for i in sides)
        self.sides = tuple(i for i in self.control_sides if i is not None)
        self.front = self.sides[-1 if facing > 0 else 0] if self.sides else None

    def basis(self):
        return QTransform().scale(self.facing, 1.)

    def step(self, dt, travel=0.):
        self.rig.walk(travel > 0.)
        if travel:
            dt = travel/max(1., self.rig.walk_speed)
        self.rig.step(dt, 0, 0., 0., mount_visible=False, redraw=False)
        self.ground()

    def ground(self):
        self.root.setY(self.rig.support()[2])

    def paint(self, painter, parts=None):
        painter.save()
        painter.translate(self.root)
        painter.scale(self.facing, 1.)
        if parts is None:
            self.rig.paint(painter)
        else:
            self.rig.paint_parts(painter, parts)
        painter.restore()


class _Arm:
    def __init__(self):
        self.offset = QPointF()
        self.weight = 0.
        self.history = deque()
        self.reach = ArmReach()
        self.estimated = False
        self.recovery = 0.
        self.missing = 0.
        self.direction = None
        self.moving = 0.
        self.first_aim = True

    def update(self, dt, now, hand, *, tracked):
        self.moving = max(0., self.moving-dt)
        self.estimated = bool(hand and hand.estimated)
        self.recovery = .15 if self.estimated else max(0., self.recovery-dt)
        if hand is None:
            # A missed hand on a still-live pose must not repeatedly blend
            # the arm back to idle. The hold carries no gesture evidence.
            self.missing += dt
            if not tracked or self.missing > .115:
                self.weight = max(0., self.weight-dt/.18)
                if not self.weight:
                    self.direction = None
                    self.first_aim = True
            self.history.clear()
            return
        self.missing = 0.
        vector = QPointF(hand.x, hand.y)
        vector /= max(1., math.hypot(hand.x, hand.y))
        delta = vector-self.offset
        error = math.hypot(delta.x(), delta.y())
        if error > .15 and self.weight and not self.recovery:
            # Finish a fast reach before engaging the filter for small noise.
            self.moving = .10
        rate = 5.5 + 42.*ease((error-.04)/.15)
        if self.moving:
            rate = max(rate, 32.)
        if self.recovery:
            rate = 10.
        self.offset += delta*(1.-math.exp(-rate*dt) if self.weight and error > .002 else 1.)
        length = math.hypot(self.offset.x(), self.offset.y())
        if self.direction is None:
            self.direction = self.offset/length if length > .12 else QPointF(0., -1.)
        elif length > .12:
            angle = math.atan2(self.direction.y(), self.direction.x())
            turn = math.remainder(math.atan2(self.offset.y(), self.offset.x())-angle, math.tau)
            # Near the shoulder, a few pixels otherwise turn the folded
            # forearm through a half-circle. Preserve fast motion at full reach.
            limit = dt*(10.+70.*ease((length-.12)/.30))
            angle += _clamp(turn, -limit, limit)
            self.direction = QPointF(math.cos(angle), math.sin(angle))
        self.weight = min(1., self.weight+dt/.085)
        if hand.estimated or hand.gesture != "open" or hand.y > -.08:
            self.history.clear()
            return
        self.history.append((now, hand.x))
        while now-self.history[0][0] > .65:
            self.history.popleft()

    def waving(self):
        if len(self.history) < 3:
            return False
        # Require a change of direction, not just an arm moving into view.
        start, end = self.history[0][1], self.history[-1][1]
        return any(x > max(start, end)+.16 or x < min(start, end)-.16 for _, x in self.history)

    def aim(self, pet, side, strength=1., wrist=0., left=False):
        if self.weight > 0.:
            shoulder = world_anchor(pet, "shoulder", side)
            length = math.hypot(self.offset.x(), self.offset.y())
            # At the shoulder, very small errors can rotate a folded forearm
            # by 180 degrees. Keep the previous angle inside the IK dead zone.
            target = shoulder + self.direction*max(length, .12)*pet.rig.arm_span(side)
            if wrist:
                # Put the cuff under the nose. The visible palm extends beyond
                # the wrist, so the two hands finish on opposite sides of it.
                delta = QPointF(.04, .024) if left else QPointF(-.065, .036)
                cuff = pet.root + pet.rig.mouth() + delta*pet.rig.standing_height
                target += (cuff-target)*wrist
            # Choose the low elbow once, then keep the same IK solution even
            # through the transition into and out of a wrist-to-face pose.
            reach_hand(pet, side, target, self.weight*strength, redraw=False, elbow_down=self.first_aim)
            self.first_aim = False


class MotionStage:
    """The actor follows the camera. An optional partner responds on the right."""

    front_index = 1

    def __init__(self, actor_rig, partner_rig=None):
        self.actor = _Pet(actor_rig, 0., 1)
        self.partner = _Pet(partner_rig, 0., -1) if partner_rig else None
        self.height = actor_rig.standing_height
        if self.partner:
            self._fit_partner()
            self.height = max(self.height, partner_rig.standing_height)
            self.actor.root.setX(-.34*self.height)
            self.partner.root.setX(.40*self.height)
        self.pets = (self.actor, self.partner) if self.partner else (self.actor,)
        self.hands = tuple(pet.front for pet in self.pets)
        self.left, self.right = _Arm(), _Arm()
        self.wrist = WristAtNose()
        self.edge_compensation = True
        self.time = self.elapsed = self._held = 0.
        self._tilt = self._lean = self._nod = 0.
        self._last_frame = self._stamp = None
        self._age = self._release = 0.
        self._intent = self.action = "idle"
        self._pat_arm = self.right
        self._pat_samples = deque()
        self._short_reach = False
        self.contact_active = self._latched = False
        self.contact_confirmed = False
        self._strike = None
        self.pat_target = None

    def _fit_partner(self):
        """Fit only the independent stage rig. A seated guest cannot bend its knees."""
        rig = self.partner.rig
        h = rig.standing_height
        self._tall = -rig.mouth().y()-rig.support()[2] > .72*h
        if self._tall:
            # Taller crossover models have a much smaller head and longer legs.
            factor = min(1., 1.025*self.height/h)
        elif uses_seat(rig):
            factor = min(1., .875*self.height/h)
        else:
            return
        if factor < .999:
            rig.set_scale(factor*rig.scale/(DENSITY*DESKTOP_BASE_SCALE))
            self.partner.ground()

    def advance(self, dt: float, frame: MotionFrame | None):
        """Advance both skeletons once. Repainting multiple views never resamples them."""
        self._age += max(0., dt)
        dt = _clamp(dt, 0., .10)
        self.time += dt
        if self._age >= .18 or not self.edge_compensation or (frame and not frame.tracked):
            self.left.reach.reset()
            self.right.reach.reset()
        fresh = frame is not None and frame.timestamp != self._stamp
        if fresh:
            self._stamp, self._age = frame.timestamp, 0.
            if frame.tracked and self.edge_compensation:
                frame = replace(frame,
                                left=self.left.reach.update(self._stamp, frame.left, frame.left_view, side=-1),
                                right=self.right.reach.update(self._stamp, frame.right, frame.right_view, side=1))
            self._last_frame = frame if frame.tracked else None
        current = self._last_frame if self._age < .18 else None
        self.wrist.update(dt, current, self.actor.control_sides)
        self.left.update(dt, self.time, current.left if current else None, tracked=current is not None)
        self.right.update(dt, self.time, current.right if current else None, tracked=current is not None)
        if self.wrist.near:
            self.left.history.clear()
            self.right.history.clear()
        if self.wrist.active != (self.action == "sniff"):
            self._begin("sniff" if self.wrist.active else "idle")
            self._intent, self._held, self._release = "idle", 0., 0.
            self._latched = False
            self._pat_samples.clear()
        self._follow(dt, current)
        self.contact_active = self.contact_confirmed = False
        self.pat_target = None
        if self.partner:
            if not self.wrist.active:
                self._recognize(dt, None if self.wrist.near else current, fresh)
            self._respond(dt)
        for pet in self.pets:
            pet.rig.draw()

    def _follow(self, dt, current):
        actor = self.actor
        rig = actor.rig
        actor.step(dt)
        self._tilt = _follow_angle(self._tilt, _clamp(current.tilt, -24., 24.) if current else 0., dt)
        self._lean = _follow_angle(self._lean, _clamp(current.lean, -15., 15.) if current else 0., dt)
        self._nod = _follow_angle(self._nod, _clamp(current.nod, -12., 16.) if current else 0., dt)
        rig.rotate_joint("chest", self._lean, redraw=False)
        lift = ease(self.wrist.amount)
        bow = (3. if self.wrist.side == 0 else 6.)*lift
        rig.rotate_joint("head", _clamp(self._tilt+self._nod+bow, -28., 28.), redraw=False)
        actor.ground()
        if current:
            rig.set_live_face(_clamp(current.blink), _clamp(current.smile), _clamp(current.mouth))
        if len(actor.control_sides) == 1 and actor.sides:
            # Use the most clearly tracked side on one-armed outfits.
            arm = self.right if self.right.weight >= self.left.weight else self.left
            if lift:
                arm = (self.left, self.right)[self.wrist.side]
            arm.aim(actor, actor.sides[0], wrist=lift, left=arm is self.left)
        else:
            # Keep the free hand on the correct side if its partner is carrying a prop.
            for index, (arm, side) in enumerate(zip((self.left, self.right), actor.control_sides)):
                if side is not None:
                    # Either hand can request a pat. Only the hand facing the
                    # partner can reach its forehead without crossing the body.
                    transfer = self.action == "pat" and arm is self.left and arm is self._pat_arm
                    fade = ease(self.elapsed/.22)*(1.-ease(self._release/.18)) if transfer else 0.
                    arm.aim(actor, side, 1.-fade, wrist=lift if self.wrist.side == index else 0.,
                            left=arm is self.left)

    def _begin(self, action):
        self.action, self.elapsed = action, 0.
        self._strike = None
        self.left.history.clear()
        self.right.history.clear()

    @property
    def pat_detected(self):
        return self._intent == "pat"

    def _pat_ready(self, frame, fresh):
        """Count independent observations of one hand, allowing brief dropouts."""
        if frame is None or None in self.hands:
            self._pat_samples.clear()
            return False, False
        arms = [(self.right, frame.right), (self.left, frame.left)]
        visible = [arm for arm, hand in arms if hand and not hand.estimated
                   and hand.gesture == "down" and hand.y < .18]
        if visible and self._pat_arm not in visible:
            self._pat_arm = visible[0]
            self._pat_samples.clear()
        if fresh:
            samples = self._pat_samples
            if samples and not 0. < frame.timestamp-samples[-1][0] <= .20:
                samples.clear()
            while samples and frame.timestamp-samples[0][0] > .32:
                samples.popleft()
            samples.append((frame.timestamp, bool(visible)))
        if not visible:
            return False, False
        times = [t for t, valid in self._pat_samples if valid]
        # Ignore leading empty frames. A single held camera frame or one
        # good sample on each side of a long gap cannot initiate a pat.
        if len(times) < 2 or times[-1]-times[0] < .15:
            return True, False
        total = sum(t >= times[0] for t, _ in self._pat_samples)
        return True, len(times) >= .6*total and max(b-a for a, b in zip(times, times[1:])) <= .2

    def _recognize(self, dt, frame, fresh):
        self.elapsed += dt
        intent = "idle"
        palm, ready = self._pat_ready(frame, fresh)
        hand = frame.right if frame else None
        if palm:
            intent = "pat"
        elif (hand and not hand.estimated and hand.gesture == "open" and hand.y < .14
              and None not in self.hands):
            view = frame.right_view
            self._short_reach = bool(self.edge_compensation and view and view.right < .5)
            if hand.x > (-.16 if self._short_reach else .08):
                intent = "high_five"
        self._held = self._held+dt if self._intent == intent else dt
        self._intent = intent
        if ready and self.action != "pat":
            self._latched = False
            self._release = 0.
            self._begin("pat")
            return
        if intent == "idle" and self._held >= .18:
            self._latched = False
        if self.action == "wave":
            if self.elapsed < 1.2:
                return
            self._begin("idle")
        if self.action != "idle":
            # A couple of ambiguous camera samples should not drop contact.
            self._release = self._release+dt if intent != self.action else 0.
            if self._release >= .18 or (self._strike is not None and self.time-self._strike >= .48):
                self._begin("idle")
                self._release = 0.
            return
        if not self._latched and self.partner.front is not None and (self.left.waving() or self.right.waving()):
            self._begin("wave")
            self._latched = True
        elif self._held >= .32 and intent == "high_five" and not self._latched:
            self._begin(intent)

    def _respond(self, dt):
        pet, actor = self.partner, self.actor
        rig = pet.rig
        target = .40*self.height
        if self.action == "high_five":
            span = sum(p.rig.arm_span(p.front) for p in self.pets)
            front = sum(p.rig.shoulder(p.front).x() for p in self.pets)
            target = actor.root.x()+front+.82*span
        elif self.action == "pat":
            target = actor.root.x()+(.279 if uses_seat(rig) else .30 if self._tall else .355)*self.height
        dx = target-pet.root.x()
        # Settle near the target. Do not chase the shoulder's breathing motion.
        step = max(rig.walk_speed, (1.1 if self.action == "pat" else .75)*self.height)*dt
        travel = _clamp(dx, -step, step) if abs(dx) > .015*self.height else 0.
        pet.root.setX(pet.root.x()+travel)
        pet.step(dt, abs(travel))
        weight = ease(self.elapsed/.32)*(1.-ease((self._release-.06)/.12))
        close = 1.-ease((abs(dx-travel)/self.height-.015)/.14)
        if self.action == "wave":
            phase = self.elapsed/1.2
            swing = .22*math.sin(4.*math.pi*phase)
            hand = pet.front
            goal = world_anchor(pet, "shoulder", hand)+QPointF(-.88+swing, -.40-swing)*rig.arm_span(hand)
            rig.set_action_face(1)
            reach_hand(pet, hand, goal, weight*ease((1.-phase)/.21), redraw=False)
        elif self.action == "high_five":
            self._clap(weight, close)
        elif self.action == "pat":
            self._pat(weight, close)

    def _clap(self, weight, close):
        actor, other = self.pets
        recoil = 0. if self._strike is None else ease((self.time-self._strike-.12)/.35)
        weight *= 1.-recoil
        a, b = (world_anchor(p, "shoulder", p.front) for p in self.pets)
        for pet, point in zip(self.pets, (a, b)):
            pet.rig.crouch(max(0., max(a.y(), b.y())-point.y())*.85*weight, redraw=False)
            pet.ground()
        a, b = (world_anchor(p, "shoulder", p.front) for p in self.pets)
        first, second = (p.rig.arm_span(p.front) for p in self.pets)
        reach = (1. if self._short_reach else ease((self.right.offset.x()-.15)/.28))*weight*close
        # A shared point on the overlapping reach arcs, following the user's y.
        target = a+(b-a)*(first/max(1., first+second))
        target.setY(target.y()+min(first, second)*_clamp(self.right.offset.y(), -.42, .04))
        ready = b+QPointF(-.52, -.54)*second
        reach_hand(other, other.front, ready+(target-ready)*reach, weight, redraw=False, elbow_down=True)
        if reach > 0.:
            error = reach_hand(actor, actor.front, target, reach, redraw=False, elbow_down=True)
            gap = (world_anchor(other, "hand", other.front)-world_anchor(actor, "hand", actor.front)).manhattanLength()
            self.contact_active = reach > .7 and self._intent == self.action
            self.contact_confirmed = self.contact_active and error < 2. and gap < 2.
            if self._strike is None and self.contact_confirmed:
                self._strike = self.time
                self._latched = True
        if self._strike is not None:
            other.rig.set_action_face(1)
            other.rig.rotate_joint("head", -8.*weight, redraw=False)

    def _pat(self, weight, close):
        actor, other = self.pets
        rig = other.rig
        h = rig.standing_height
        # Once the palm is confirmed, close the remaining distance with the
        # partner's bow and the actor's arm, even with no lateral room.
        amount = weight
        rig.rotate_joint("chest", 9., amount, redraw=False)
        rig.rotate_joint("head", 17., amount, redraw=False)
        other.ground()
        # The bounding rectangle includes ears, horns and hats. Use a point on
        # the brow relative to the mouth and rotate it with the bow instead.
        offset = self._pat_arm.offset
        move = _clamp((offset.x()-.18)*.065, 0., .035)
        crown = .15 if self._tall else .23 if uses_seat(rig) else .255
        brow = QTransform().rotate(26.*amount).map(QPointF((.043+move)*h, -crown*h))
        shoulder = world_anchor(actor, "shoulder", actor.front)
        height = shoulder.y()+_clamp(offset.y(), -.54, -.42)*actor.rig.arm_span(actor.front)
        depth = height-other.root.y()-rig.mouth().y()-brow.y()
        if not uses_seat(rig):
            rig.crouch(_clamp(depth, 0., (.27 if self._tall else .21)*h)*amount, redraw=False)
            other.ground()
        self.pat_target = other.root+other.basis().map(rig.mouth()+brow)
        blend = amount*close
        if blend:
            gap = reach_hand(actor, actor.front, self.pat_target, blend, redraw=False, elbow_down=True)
            self.contact_active = blend > .7 and self._intent == self.action
            self.contact_confirmed = self.contact_active and gap < 3.
            if self.contact_confirmed:
                rig.set_action_face(1)
                rig.set_blink(CLOSED_PHASE)

    def paint(self, painter):
        """Composite the current frame in stage coordinates, with the floor at y=0."""
        # Bowing puts tall ears behind the host. Bring a raised forearm
        # forward over its own hair without changing the rest of the draw order.
        pets = reversed(self.pets) if self.action == "pat" else self.pets
        for pet in pets:
            pet.paint(painter)
            for hand in pet.sides:
                dy = pet.rig.palm(hand).y() - pet.rig.shoulder(hand).y()
                front = 1.-ease((dy/max(1., pet.rig.arm_span(hand))-.08)/.24)
                if front > 0.:
                    painter.save()
                    painter.setOpacity(painter.opacity()*front)
                    pet.paint(painter, FOREARM[hand] | PALM[hand])
                    painter.restore()
        if self.contact_active and self.action == "high_five":
            paint_contact(painter, self, painter.device().devicePixelRatioF())
