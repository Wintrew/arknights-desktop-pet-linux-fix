"""Five-lap stool race. Distances are unwrapped logical pixels, times are seconds."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
import math
import random


LAPS = 5
TURN_WINDOW = .22
BOOST_DURATION = 2.2
SNOW_COOLDOWN = 4.
BANANA_COOLDOWN = 6.
THROW_RANGE = 620.
FINISH_GRACE = 15.


@dataclass
class Racer:
    name: str
    distance: float
    velocity: float = 0.
    sp: int = 0
    boost: float = 0.
    slow: float = 0.
    snow_cd: float = 0.
    banana_cd: float = 0.
    finish: float | None = None
    last_turn: float = -math.inf
    splits: list = field(default_factory=list)

    @property
    def speed(self):
        # Preserve the underlying speed so that repeated hits never compound.
        return self.velocity * (.5 if self.slow else 1.)


@dataclass
class _Pilot:
    start: float
    decide: float
    use_item: float
    throttle: int = 1


@dataclass
class Banana:
    owner: int
    distance: float
    x: float
    y: float
    life: float = 3.


@dataclass
class Snowball:
    owner: int
    x: float
    y: float
    dx: float
    dy: float
    arc_x: float
    arc_y: float
    duration: float
    age: float = 0.

    def __post_init__(self):
        self.origin = self.x, self.y

    def point(self, fraction):
        bend = 4.*fraction*(1.-fraction)
        x, y = self.origin
        return x+self.dx*fraction+self.arc_x*bend, y+self.dy*fraction+self.arc_y*bend


class Race:
    """Only this clock advances the field, regardless of the number of pet windows."""

    def __init__(self, track, names, seed=None):
        if not names or track.length <= 0:
            raise ValueError("A race needs a course and at least one rider")
        self.track = track
        self.max_speed = min(820., track.length/11.6)
        self.acceleration = self.max_speed/1.35
        self.finish_line = LAPS*track.length
        self.countdown = 3.
        self.elapsed = 0.
        self.done = False
        self.player = 0
        self.snowballs = []
        self.bananas = []
        self.events = []
        self._first_finish = None
        self._idle = 0.
        self._rng = rng = random.Random(seed)
        spacing = min(86., .18*track.length/len(names))
        self.racers = [Racer(name, -i*spacing) for i, name in enumerate(names)]
        self._pilots = [_Pilot(rng.uniform(.06, .35), 0., rng.uniform(2.2, 5.))
                        for _ in self.racers]
        for racer in self.racers:
            racer.splits.append((racer.distance, 0.))

    @property
    def go_time(self):
        return 0. if self.countdown else max(0., 1.-self.elapsed)

    def take_over(self, index):
        if self.done or (index is not None and
                         (not 0 <= index < len(self.racers) or self.racers[index].finish is not None)):
            return False
        self.player = index
        self._idle = 0.
        return True

    def ranking(self):
        def key(i):
            racer = self.racers[i]
            return -racer.distance, racer.finish if racer.finish is not None else math.inf
        return sorted(range(len(self.racers)), key=key)

    def gap(self, i):
        """Compare times at the trailing rider's position, including across lap seams."""
        leader, rider = self.racers[self.ranking()[0]], self.racers[i]
        if rider.finish is not None:
            return rider.finish-leader.finish
        distance = rider.distance
        if distance >= leader.distance:
            return 0.
        # A staggered starting grid has no measured split behind the pole position.
        splits = leader.splits
        n = bisect_left(splits, (distance,))
        if not n:
            stamp = (distance-splits[0][0])/self.max_speed
        else:
            x, t = splits[n-1]
            end, stop = splits[n] if n < len(splits) else (leader.distance, self.elapsed)
            stamp = t+(distance-x)*(stop-t)/(end-x)
        return max(0., self.elapsed-stamp)

    def _bend(self, rider, upcoming=False):
        turns = self.track.turns
        if not turns:
            return math.inf
        length = self.track.length
        lap, pos = divmod(rider.distance, length)
        k = bisect_right(turns, pos)
        ahead = turns[k] if k < len(turns) else turns[0]+length
        behind = turns[k-1] if k else turns[-1]-length
        if not upcoming and pos-behind < ahead-pos:
            return lap*length+behind
        return lap*length+ahead

    def next_turn(self, i):
        racer = self.racers[i]
        if not racer.speed or self.done or racer.finish is not None:
            return math.inf
        return (self._bend(racer, upcoming=True)-racer.distance)/racer.speed

    def near_turn(self, i):
        rider = self.racers[i]
        bend = self._bend(rider)
        return (not self.done and not self.countdown and rider.finish is None and
                rider.sp < 100 and rider.speed > .1*self.max_speed and
                bend > rider.last_turn+1e-7 and abs(bend-rider.distance) <= TURN_WINDOW*rider.speed)

    def drift(self):
        return self.player is not None and self._drift(self.player)

    def _drift(self, i):
        if not self.near_turn(i):
            return False
        rider = self.racers[i]
        rider.last_turn = self._bend(rider)
        perfect = abs(rider.last_turn-rider.distance) <= .09*rider.speed
        reward = min(40 if perfect else 25, 100-rider.sp)
        rider.sp += reward
        self.events.append(("sp", i, reward))
        return True

    def _active(self, i):
        return i is not None and not self.done and not self.countdown and self.racers[i].finish is None

    def use_boost(self):
        return self._boost(self.player)

    def _boost(self, i):
        if not self._active(i):
            return False
        rider = self.racers[i]
        if rider.sp < 100 or rider.boost:
            return False
        rider.sp = 0
        rider.boost = BOOST_DURATION
        self.events.append(("boost", i, rider.boost))
        return True

    def drop_banana(self):
        return self._banana(self.player)

    def _banana(self, i):
        if not self._active(i) or self.racers[i].banana_cd:
            return False
        racer = self.racers[i]
        pos = self.track.sample(racer.distance)
        self.bananas.append(Banana(i, racer.distance, pos.x, pos.y))
        racer.banana_cd = BANANA_COOLDOWN
        return True

    def _center(self, distance):
        # The local up direction changes on each wall. The arc bends into the screen.
        pos = self.track.sample(distance)
        angle = math.radians(pos.angle)
        nx, ny = math.sin(angle), -math.cos(angle)
        return pos.x+40.*nx, pos.y+40.*ny, nx, ny

    def _shot(self, i, x, y):
        sx, sy, nx, ny = self._center(self.racers[i].distance)
        dx, dy = x-sx, y-sy
        distance = math.hypot(dx, dy)
        power = min(1., distance/THROW_RANGE)
        if distance > THROW_RANGE:
            dx *= THROW_RANGE/distance
            dy *= THROW_RANGE/distance
        height = 20.+power*72.
        return Snowball(i, sx, sy, dx, dy, height*nx, height*ny, .16+.38*power)

    def trajectory(self, x, y):
        if not self._active(self.player):
            return []
        ball = self._shot(self.player, x, y)
        return [ball.point(j/24.) for j in range(25)]

    def throw(self, x, y):
        if not self._active(self.player):
            return False
        return self._throw(self.player, x, y)

    def _throw(self, i, x, y):
        if self.racers[i].snow_cd:
            return False
        self.snowballs.append(self._shot(i, x, y))
        self.racers[i].snow_cd = SNOW_COOLDOWN
        return True

    def _bot(self, i, racer):
        """AI varies its decisions, never its physics, hit radius or item cooldowns."""
        pilot, rng = self._pilots[i], self._rng
        if self.elapsed < pilot.start:
            return 0
        if self.elapsed < pilot.decide:
            return pilot.throttle
        pilot.decide = self.elapsed+rng.uniform(.1, .18)
        if self.near_turn(i) and rng.random() < .34:
            self._drift(i)
        if racer.sp == 100 and not racer.slow:
            self._boost(i)
        pilot.throttle = 1
        if not racer.boost and racer.speed > self.max_speed*.9 and self.next_turn(i) < .25:
            if rng.random() < .27:
                pilot.throttle = -1
        if self.elapsed >= pilot.use_item:
            pilot.use_item = self.elapsed+rng.uniform(2.6, 5.2)
            self._bot_item(i, racer)
        return pilot.throttle

    def _bot_item(self, i, racer):
        others = [r for r in self.racers if r is not racer and r.finish is None]
        if not others:
            return
        if not racer.banana_cd and any(0 < racer.distance-r.distance < self.max_speed*1.8 for r in others):
            if self._rng.random() < .63:
                self._banana(i)
                return
        if racer.snow_cd:
            return
        ahead = [r for r in others if 0 < r.distance-racer.distance < THROW_RANGE]
        if ahead:
            target = min(ahead, key=lambda r: r.distance)
            # Lead a moving target using the same time of flight as the user's preview.
            error = self._rng.uniform(-60., 60.)
            x, y, *_ = self._center(target.distance)
            for _ in range(3):
                flight = self._shot(i, x, y).duration
                x, y, *_ = self._center(target.distance+target.speed*flight+error)
            self._throw(i, x, y)

    def _hit(self, i):
        self.racers[i].slow = 1.
        self.events.append(("hit", i, 1.))

    def _items(self, dt, previous):
        for peel in self.bananas[:]:
            # Use track distance, not Euclidean distance between adjacent monitors.
            contacts = []
            for i, r in enumerate(self.racers):
                if i == peel.owner or r.finish is not None:
                    continue
                travelled = r.distance-previous[i]
                ahead = (peel.distance-previous[i]) % self.track.length
                if travelled and ahead <= travelled:
                    contacts.append((ahead/travelled, i))
            if contacts:
                fraction, i = min(contacts)
                if fraction*dt <= peel.life:
                    self._hit(i)
                    self.bananas.remove(peel)
                    continue
            peel.life = max(0., peel.life-dt)
            if peel.life < 1e-9:
                self.bananas.remove(peel)
        if not self.snowballs:
            return
        centers = [self._center(r.distance) for r in self.racers]
        for ball in self.snowballs[:]:
            ball.age = min(ball.duration, ball.age+dt)
            ball.x, ball.y = ball.point(ball.age/ball.duration)
            for i, (x, y, _, _) in enumerate(centers):
                if (i != ball.owner and self.racers[i].finish is None and
                        math.hypot(x-ball.x, y-ball.y) <= 33.):
                    self._hit(i)
                    self.snowballs.remove(ball)
                    break
            else:
                if ball.age >= ball.duration:
                    self.snowballs.remove(ball)

    def _advance(self, i, racer, throttle, dt):
        cap = self.max_speed*(1.5 if racer.boost else 1.)
        acceleration = self.acceleration*(2. if racer.boost else 1.)
        if throttle < 0:
            acceleration, cap = -self.acceleration*2., 0.
        elif racer.velocity > cap:
            acceleration = -self.acceleration
        elif not throttle and not racer.boost:
            acceleration = 0.
        # Integrate the linear ramp up to its cap, then coast for the rest of the step.
        ramp = min(dt, (cap-racer.velocity)/acceleration) if acceleration else 0.
        speed = racer.speed
        racer.velocity = max(0., racer.velocity+acceleration*ramp)
        if not speed and racer.speed and racer.splits[-1][1] < self.elapsed:
            # Preserve the end of a stop as well as its start for split interpolation.
            racer.splits.append((racer.distance, self.elapsed))
        ramp_distance = (speed+racer.speed)*ramp*.5
        stride = ramp_distance+racer.speed*(dt-ramp)
        remaining = self.finish_line-racer.distance
        if stride >= remaining:
            if remaining <= 0.:
                crossing = 0.
            elif remaining <= ramp_distance:
                # Solve d = vt + at²/2 within the ramp, including a possible slow effect.
                rate = (racer.speed-speed)/ramp
                final = math.sqrt(max(0., speed*speed+2.*rate*remaining))
                crossing = 2.*remaining/(speed+final)
            else:
                crossing = ramp+(remaining-ramp_distance)/racer.speed
            racer.finish = self.elapsed+crossing
            racer.distance = self.finish_line
            racer.velocity = 0.
            if self._first_finish is None or racer.finish < self._first_finish:
                self._first_finish = racer.finish
        else:
            racer.distance += stride
        # A fixed time interval keeps the gap accurate even during a slow restart.
        if (racer.finish is not None or (speed and not racer.speed)
                or (stride and self.elapsed+dt-racer.splits[-1][1] >= .04)):
            racer.splits.append((racer.distance, racer.finish or self.elapsed+dt))
        for name in ("boost", "slow", "snow_cd", "banana_cd"):
            remaining = getattr(racer, name)-dt
            setattr(racer, name, remaining if remaining > 1e-9 else 0.)

    def step(self, dt, accelerate=False, brake=False):
        if self.done or not math.isfinite(dt) or dt <= 0.:
            return
        waiting = min(dt, self.countdown)
        self.countdown -= waiting
        if self.countdown < 1e-9:
            self.countdown = 0.
        dt -= waiting
        # Bound projectile travel per collision test even on a busy desktop.
        while dt > 1e-9 and not self.done:
            delta = min(dt, 1./120.)
            manual = -1 if brake else int(accelerate)
            if self.player is not None and self.racers[self.player].finish is None:
                self._idle = self._idle+delta if not manual and not self.racers[self.player].speed else 0.
                if self._idle >= 12.:
                    self.take_over(None)
            previous = [r.distance for r in self.racers]
            commands = [manual if i == self.player or r.finish is not None else self._bot(i, r)
                        for i, r in enumerate(self.racers)]
            finishers = []
            for i, racer in enumerate(self.racers):
                if racer.finish is None:
                    self._advance(i, racer, commands[i], delta)
                    if racer.finish is not None:
                        finishers.append((racer.finish, i))
            for stamp, i in sorted(finishers):
                self.events.append(("finish", i, stamp))
            self._items(delta, previous)
            self.elapsed += delta
            dt -= delta
            if self._first_finish is not None:
                self.done = (self.elapsed >= self._first_finish+FINISH_GRACE or
                             all(r.finish is not None for r in self.racers))
