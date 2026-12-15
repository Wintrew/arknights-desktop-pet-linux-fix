"""Map a cropped camera view to one arm. All geometry is shoulder-relative."""

from dataclasses import replace
import math

from deskpet.mocap.frame import ArmView, HandPose


class WristAtNose:
    """Latch one measured wrist by shoulder-relative distance, even with a fist."""

    def __init__(self):
        self.side = None
        self.active = False
        self.amount = 0.
        self._since = self._last_seen = self._stamp = None

    @property
    def near(self):
        return self._since is not None

    def _release(self):
        self.active = False
        self._since = self._last_seen = None

    def update(self, dt, frame, controls):
        if frame is None:
            self._release()
            self._stamp = None
        elif frame.timestamp != self._stamp:
            now = frame.timestamp
            if self._stamp is not None and not 0. < now-self._stamp <= .2:
                self._release()
            self._stamp = now
            distances = {i: hand.nose_distance for i, hand in enumerate((frame.left, frame.right))
                         if hand and not hand.estimated and hand.nose_distance is not None
                         and (len(controls) == 1 or (i < len(controls) and controls[i] is not None))}
            if self.near:
                distance = distances.get(self.side)
                if distance is None:
                    if now-self._last_seen > .12:
                        self._release()
                elif distance > (.44 if self.active else .34):
                    self._release()
                else:
                    self._last_seen = now
                    self.active = self.active or now-self._since >= .12
            if not self.near and distances:
                side = min(distances, key=distances.get)
                if distances[side] <= .34:
                    if side != self.side:
                        self.amount = 0.
                    self.side = side
                    self._since = self._last_seen = now
        self.amount = min(1., self.amount+dt/.14) if self.active else max(0., self.amount-dt/.15)


def _stretch(value, room):
    # Keep small movements near the shoulder quiet. Reach most of the rig's
    # range before the palm leaves the frame, even when seated close to a lens.
    extra = max(0., min(.9, .86 / max(.1, room) - 1.))
    t = max(0., min(1., (abs(value) - .05) / .18))
    return value * (1. + extra * t*t*(3. - 2.*t))


def _near_edge(x, y, view):
    return any(distance >= .1 and distance >= .6*room and room-distance <= .16
               for distance, room in ((-x, view.left), (x, view.right), (-y, view.top)))


class ArmReach:
    """Use only measured samples as anchors. Predictions never feed the next one."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._anchor = None
        self._stamp = None

    def update(self, now: float, hand: HandPose | None, view: ArmView | None, *, side=0):
        if view is None or (hand and hand.estimated):
            self.reset()
            return hand
        if self._stamp is not None and not 0. < now-self._stamp < .3:
            self.reset()
        self._stamp = now
        elbow = view.elbow
        if elbow and not .08 <= math.hypot(*elbow) <= .78:
            elbow = None
        if hand:
            self._anchor = (now, hand, elbow) if _near_edge(hand.x, hand.y, view) else None
        else:
            hand = self._predict(now, view, elbow)
            if not hand:
                return None
        room = view.left if hand.x < 0 else view.right
        if side:
            # The image can slide around a stationary pose. Use the horizontal
            # room with the torso centred (half a shoulder span = 1/3 arm).
            # Only the occlusion logic above needs the actual crop boundaries.
            room = .5*(view.left + view.right) - side*math.copysign(1./3., hand.x)
        return replace(hand, x=_stretch(hand.x, room),
                       y=_stretch(hand.y, view.top) if hand.y < 0 else hand.y)

    def _predict(self, now, view, elbow):
        if self._anchor:
            stamp, last, origin = self._anchor
            age = now-stamp
            if elbow and origin and age <= .9:
                # Translate the last observed forearm, keeping bent elbows bent.
                x, y = last.x + elbow[0]-origin[0], last.y + elbow[1]-origin[1]
                if _near_edge(x, y, view):
                    return HandPose(x, y, estimated=True)
            if age <= .32:
                return HandPose(last.x, last.y, estimated=True)
            self._anchor = None
        # A visible upper arm pointing out of the crop is useful even if the
        # wrist was already out of shot at startup. Avoid guessing in the middle.
        if elbow and math.hypot(*elbow) >= .24 and _near_edge(*elbow, view):
            scale = 1. + .32/math.hypot(*elbow)
            return HandPose(elbow[0]*scale, elbow[1]*scale, estimated=True)
        return None
