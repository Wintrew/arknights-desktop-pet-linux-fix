"""Session-only social preferences. No Qt, pet references or model inference."""
from dataclasses import dataclass
import random


@dataclass(frozen=True)
class Personality:
    initiative: float = .5
    playfulness: float = .5
    warmth: float = .5


NEUTRAL = Personality()
SHARED = frozenset(("greet", "high_five", "chase", "stroll"))
ACTIONS = SHARED | {"wave", "nod"}


def _personality(card):
    # The bundled cards describe traits in Chinese prose. Treat each cue group
    # as a soft hint once, regardless of how often that wording occurs.
    traits = card.get("traits") or ""
    outgoing = any(word in traits for word in ("主动", "积极", "热忱", "直率", "爽利", "自信"))
    reserved = any(word in traits for word in ("腼腆", "疏离", "沉默", "冷淡", "克制", "言行极少"))
    lively = any(word in traits for word in ("轻快", "轻松", "玩笑", "戏谑", "调侃", "灵动", "冲动"))
    calm = any(word in traits for word in ("沉稳", "冷静", "谨慎", "严谨", "沉静", "审慎", "专注"))
    warm = any(word in traits for word in ("温和", "亲和", "耐心", "关切", "体察", "共情", "关怀"))
    return Personality(.5 + .23*outgoing + .12*lively - .28*reserved,
                       .5 + .34*lively + .10*outgoing - .20*calm - .13*reserved,
                       .5 + .30*warm + .12*outgoing - .20*reserved)


@dataclass
class _History:
    shared: int = 0
    last: str = ""
    initiator: str = ""


def _pair(a, b):
    return (a, b) if a <= b else (b, a)


class SocialMind:
    """Decide only on shortlisted encounters. Only completed actions change memory."""
    def __init__(self, cards, rng=None):
        self.rng = rng if rng is not None else random.Random()
        self._traits = {name: _personality(card) for name, card in cards.items()}
        self._pairs = {}
        self._favorites = {}
        self._last = {}

    def personality(self, name: str) -> Personality:
        return self._traits.get(name, NEUTRAL)

    def affinity(self, a: str, b: str) -> float:
        record = self._pairs.get(_pair(a, b))
        return min(1., .25 * record.shared) if record else 0.

    def buddy(self, name: str) -> str | None:
        """A pair must be each other's favorite. Keep existing ties stable."""
        other = self._favorites.get(name)
        return other if other is not None and self._favorites.get(other) == name else None

    def completed(self, initiator: str, other: str, op: str):
        if op not in ACTIONS:
            return
        record = self._pairs.setdefault(_pair(initiator, other), _History())
        record.last, record.initiator = op, initiator
        self._last[initiator] = op
        if op not in SHARED:
            return
        self._last[other] = op
        record.shared += 1
        if record.shared < 2 or initiator == other:
            return
        for name, partner in ((initiator, other), (other, initiator)):
            current = self._favorites.get(name)
            if current is None or record.shared > self._pairs[_pair(name, current)].shared:
                self._favorites[name] = partner

    def choose(self, a: str, b: str, allowed: set[str]) -> tuple[str, bool] | None:
        """Return (action, B initiates). A silent encounter is always possible."""
        if ACTIONS.isdisjoint(allowed):
            return None
        history = self._pairs.get(_pair(a, b))
        familiarity = self.affinity(a, b)
        actor, partner = self.personality(a), self.personality(b)
        # Let the quieter partner take a turn after a successful invitation.
        first = actor.initiative * (.5 if history and history.initiator == a else 1.)
        second = partner.initiative * (.5 if history and history.initiator == b else 1.)
        swap = self.rng.random() * (first + second) < second
        if swap:
            actor, partner = partner, actor
        if self.rng.random() > .81 + .15*actor.initiative + .04*familiarity:
            return None

        weights = {"wave": .4 + actor.initiative, "nod": 1.1 - actor.initiative}
        # A hesitant responder can decline a joint activity without preventing
        # a one-sided wave. Shared history makes active invitations more likely.
        if self.rng.random() < .72 + .22*partner.warmth + .06*familiarity:
            play = (actor.playfulness + partner.playfulness) / 2
            warmth = (actor.warmth + partner.warmth) / 2
            weights.update(greet=1.5 if familiarity else 4.5,
                           high_five=(.6 + warmth) * (2.6 if familiarity else 1.),
                           chase=(.25 + 1.7*play) * (2.9 if familiarity else 1.),
                           stroll=(.45 + warmth + .45*(1-play)) * (2.4 if familiarity else 1.))
        options = [op for op in weights if op in allowed]
        if not options:
            return None
        if history and history.last in options and len(options) > 1:
            options.remove(history.last)
        for name in (a, b):
            last = self._last.get(name)
            if last in options:
                weights[last] *= .4
        selected = self.rng.choices(options, weights=[weights[op] for op in options])[0]
        return selected, swap
