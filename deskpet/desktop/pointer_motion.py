"""Recognize still holds and quick reversals in desktop logical pixels."""
from collections import deque
import math

from PySide6.QtCore import QPointF


class PinHold:
    tolerance = 6.

    def __init__(self):
        self.reset()

    def reset(self):
        self.origin = None
        self.since = 0.
        self.progress = None

    def update(self, cursor, now):
        """After two quiet seconds expose the countdown, then finish after two more."""
        if self.origin is None or (cursor-self.origin).manhattanLength() > self.tolerance:
            self.origin = QPointF(cursor)
            self.since = now
        elapsed = now-self.since
        self.progress = min(1., (elapsed-2.)/2.) if elapsed >= 2. else None
        return elapsed >= 4.


class TickleMotion:
    def __init__(self):
        self.cooldown_until = 0.
        self.samples = deque()
        self.reset()

    def reset(self):
        self.point = None
        self.last_move = 0.
        self.samples.clear()

    def update(self, cursor, now):
        """Recognize three quick direction changes, ignoring small pointer jitter."""
        if now < self.cooldown_until:
            return False
        if self.point is None or now-self.last_move > .20:
            self.reset()
            self.point = QPointF(cursor)
            self.last_move = now
            return False
        delta = cursor-self.point
        distance = math.hypot(delta.x(), delta.y())
        if distance < 6.:
            return False
        self.point = QPointF(cursor)
        self.last_move = now
        self.samples.append((now, delta/distance, distance))
        while self.samples[0][0] < now-.48:
            self.samples.popleft()
        directions = [direction for _, direction, _ in self.samples]
        reversals = sum(QPointF.dotProduct(a, b) < -.25 for a, b in zip(directions, directions[1:]))
        if reversals >= 3 and sum(length for _, _, length in self.samples) >= 34.:
            self.reset()
            self.cooldown_until = now+1.1
            return True
        return False
