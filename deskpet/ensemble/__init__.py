"""Local ensemble seats and playback timing."""
from math import isfinite
from time import monotonic


# Slots represent instruments, not claims about which stems an analysis found.
SLOTS = {
    "strings": "弓弦乐组",
    "piano": "钢琴 / 键盘", "violin": "小提琴", "cello": "大提琴", "guitar": "吉他",
    "bass": "贝斯", "drums": "鼓组", "lead": "主唱", "choir": "和声", "other": "其他伴奏",
}
PARTS = {"piano": ("piano_high", "piano_low"), "drums": ("kick", "snare", "hats", "cymbals")}


def slot_for(key, lead):
    if key.startswith("voice_") or key == "vocals":
        return "lead" if key == lead else "choir"
    for group, children in PARTS.items():
        if key in children:
            return group
    return key if key in SLOTS else "other"


def number(value, default=0.):
    try:
        value = float(value)
        if isfinite(value):
            return value
    except (TypeError, ValueError, OverflowError):
        pass
    return default


class PlaybackClock:
    """Interpolate absolute song time between RHINE's playback.sync messages."""

    def __init__(self):
        self.position = 0.
        self.playing = False
        self.rate = 1.
        self.updated = monotonic()

    def sync(self, message):
        self.updated = monotonic()
        self.position = number(message.get("positionMs"))/1000
        self.rate = min(4., max(.1, number(message.get("rate"), 1.)))
        self.playing = message.get("playing") is True

    def sample(self, now):
        if self.playing:
            return self.position + max(0., now-self.updated)*self.rate
        return None
