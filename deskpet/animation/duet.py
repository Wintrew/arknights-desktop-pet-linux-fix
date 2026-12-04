"""A pair's positions, beat clock and choreography on the receiving desktop."""
import math
import random

from deskpet.animation.music import schedule_move


class Duet:
    def __init__(self, home, guest, area):
        self.home, self.guest = home, guest
        self.screen = home.display
        self.area = area.getRect()
        self.sizes = home.size_percent, guest.size_percent
        left, right = (home, guest) if home.root.x() <= guest.root.x() else (guest, home)
        lo = area.left()+85.*left.size_percent/100
        hi = area.right()+1-85.*right.size_percent/100
        gap = min(hi-lo, .88*(left.size_percent+right.size_percent))
        self.targets = {}
        if gap >= .52*(left.size_percent+right.size_percent):
            center = min(hi-gap/2, max(lo+gap/2, (left.root.x()+right.root.x())/2))
            self.targets = {left: center-gap/2, right: center+gap/2}
        self.left = left
        self.ready = set()
        self.start_time = None
        self.clock_time = None
        self.period = .55
        self.beat = 0.
        self.phrase = -1
        self.move = None
        self.move_start = 0
        self.last_turn = -math.inf
        self.seed = random.getrandbits(32)

    def advance(self, pet, dt, now, floor, state):
        if self.start_time is None or now < self.start_time:
            if pet.approach_dance(self.targets[pet], dt, floor):
                self.ready.add(pet)
            else:
                self.ready.discard(pet)
            if len(self.ready) == 2:
                for dancer in self.targets:
                    dancer.facing = 1 if dancer is self.left else -1
                if self.start_time is None:
                    phase = state.beats(now) % 1. if state.locked else 0.
                    self.period = state.period
                    self.start_time = self.clock_time = now+(1.-phase)*state.period
            return

        # Use elapsed wall time, including the gap between the two window
        # timers. Re-reading at the same instant must return the same beat.
        if now > self.clock_time:
            elapsed = now-self.clock_time
            advance = elapsed/self.period
            if state.locked:
                error = math.remainder(state.beats(now)-(self.beat+advance), 1.)
                advance += max(-advance*.25, min(advance*.25, error*(-math.expm1(-3.*elapsed))))
            self.beat += advance
            self.clock_time = now
        self.period = state.period
        phrase = int(self.beat//4)
        if self.phrase != phrase:
            self.phrase = phrase
            self.select_move(state, phrase)
        pet.dance_tick(dt, now, floor, state=state, beat=self.beat, choice=self.move)

    def select_move(self, state, phrase):
        beat = 4*phrase
        move, self.last_turn = schedule_move(state, phrase, self.home.dance_choice, self.move,
                                             self.move_start, self.last_turn, seed=self.seed)
        if move != self.move:
            self.move = move
            self.move_start = beat
