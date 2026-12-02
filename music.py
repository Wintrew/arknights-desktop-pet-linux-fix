"""Streaming beat estimates from 10 ms full-band and bass energy measurements."""
from collections import deque
import ctypes as ct
from dataclasses import dataclass
import math
import sys
import threading
import time


@dataclass(frozen=True)
class Rhythm:
    audible: float = -math.inf
    origin: float = 0.
    period: float = .55
    locked: bool = False
    energy: float = 0.

    def beats(self, now):
        return (now-self.origin)/self.period


class BeatTracker:
    def __init__(self):
        self.hits = deque(maxlen=18)
        self.origin = None
        self.period = .55
        self.locked = False
        self.previous = self.noise = self.energy = self.peak_rise = 0.
        self.audible = self.last_hit = -math.inf
        self.sound_since = None

    def onset(self, now):
        self.last_hit = now
        self.hits.append(now)
        intervals = [b-a for a, b in zip(self.hits, list(self.hits)[1:])]
        if len(intervals) < 3:
            return
        candidates = [d*k for d in intervals for k in (.5, 1., 2.) if .30 <= d*k <= 1.]
        if not candidates:
            return

        def score(period):
            total = 0.
            for i, d in enumerate(intervals):
                error, weight = min(((abs(d/period-r), w) for r, w in ((.5,.68),(1.,1.),(2.,.72))),
                                    key=lambda pair: pair[0])
                total += .9**(len(intervals)-i-1)*weight*max(0., 1.-error/.16)
            return total

        best = max(candidates, key=score)
        if score(best) < .62*sum(.9**i for i in range(len(intervals))):
            self.locked = False
            return
        if not self.locked or abs(best-self.period) > .10*self.period:
            self.origin, self.period = now, best
        else:
            beat = (now-self.origin)/self.period
            self.period += .14*(best-self.period)
            # Offbeat accents provide tempo evidence but do not move the beat grid.
            correction = (beat-round(beat))*.22 if abs(beat-round(beat)) < .2 else 0.
            self.origin = now-(beat-correction)*self.period
        self.locked = True

    def feed(self, now, rms, bass):
        if now-self.audible > 1.1:
            self.hits.clear()
            self.locked = False
            self.sound_since = None
            self.origin = None
        if rms > .002:
            if self.sound_since is None:
                self.sound_since = self.origin = now
            self.audible = now
        level = math.log1p(65*rms) + math.log1p(90*bass)
        rise = max(0., level-self.previous)
        self.previous = level
        # Quiet subdivisions (e.g. hi-hat eighths over kick quarters)
        # should not double the perceived tempo. Follow recent accent strength.
        self.peak_rise = max(rise, .995*self.peak_rise)
        if rms > .004 and rise > max(.075, 2.8*self.noise, .20*self.peak_rise) and now-self.last_hit > .16:
            self.onset(now)
        self.noise += .035*(rise-self.noise)
        self.energy += .023*(min(1., math.log1p(22*rms)/1.55)-self.energy)

    def snapshot(self, now):
        audible = self.audible if self.sound_since is not None and now-self.sound_since > .35 else -math.inf
        return Rhythm(audible, self.origin or 0., self.period, self.locked and now-self.last_hit < 2., self.energy)


class MusicInput:
    def __init__(self, api):
        self.api = api
        self.stop_event = threading.Event()
        self.state = Rhythm()
        self.error = ""
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        api = self.api
        api.music_read.argtypes = [ct.POINTER(ct.c_float), ct.c_int]
        api.music_start.restype = api.music_read.restype = ct.c_int
        api.music_stop.restype = None
        code = api.music_start()
        if code:
            hint = ("请在系统设置的「隐私与安全性」中允许桌宠录制系统音频，然后重新开启。"
                    if sys.platform == "darwin" else "请确认默认播放设备可用，然后重新开启。")
            self.error = f"无法获取系统音频（{code}）。{hint}"
            return
        try:
            buffer = (ct.c_float * 1024)()
            tracker = BeatTracker()
            last = None
            while not self.stop_event.wait(.016):
                count = api.music_read(buffer, 512)
                if count < 0:
                    self.error = "播放设备已断开，请选择播放设备后重新开启随音乐起舞。"
                    break
                if count:
                    now = time.monotonic()
                    # Anchor the sample clock to arrival time after a stream gap.
                    start = now-count*.01 if last is None or abs(now-last-count*.01)>.09 else last
                    for i in range(count):
                        tracker.feed(start+(i+1)*.01, buffer[2*i], buffer[2*i+1])
                    last = start+count*.01
                    self.state = tracker.snapshot(last)
        finally:
            api.music_stop()
