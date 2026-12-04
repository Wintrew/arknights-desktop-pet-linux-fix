"""Streaming beat estimates from 10 ms full-band, bass and treble measurements."""
from collections import deque
import ctypes as ct
from dataclasses import dataclass
import math
import random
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

    mood: str = "舒缓"
    section: str = "引入"
    lyrical: bool = False
    calm: bool = False

    def beats(self, now):
        return (now-self.origin)/self.period


def tonal_color(chroma):
    """Major/minor evidence from pitch-class profiles; abstain on ambiguous harmony."""
    if sum(v > .12*max(chroma) for v in chroma) < 3:
        return ""
    mean = sum(chroma)/12
    norm = math.sqrt(sum((v-mean)**2 for v in chroma))
    if norm < .001:
        return ""
    scores = []
    # Krumhansl–Kessler key profiles, compared at all twelve transpositions.
    for profile in ((6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88),
                    (6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17)):
        center = sum(profile)/12
        scale = norm*math.sqrt(sum((v-center)**2 for v in profile))
        scores.append(max(sum((chroma[(i+k)%12]-mean)*(v-center) for i,v in enumerate(profile))/scale
                          for k in range(12)))
    if max(scores) < .65 or abs(scores[0]-scores[1]) < .09:
        return ""
    return "明朗" if scores[0] > scores[1] else "低回"


class MusicPhrases:
    """Keep short phrase summaries; compare earlier passages after intervening contrast."""
    def __init__(self):
        self.history = deque(maxlen=120)
        self.section, self.mood = "引入", "舒缓"
        self.samples = []
        self.length = 200
        self.chorus_level = None
        self.chorus_grace = 0
        self.pitch_sum = [0.]*12
        self.pitch_frames = []
        self.expression_scores = deque(maxlen=3)
        self.mood_scores = deque(maxlen=3)
        self.lyrical = self.calm = False

    def feed(self, energy, bass, bright, attack, period, locked, chroma=(), rms=0.):
        if not self.samples:
            self.length = max(100, round(400*period))
        for i, value in enumerate(chroma):
            self.pitch_sum[i] += value
        # The native meter delivers a new pitch profile every 350 ms.
        if chroma and len(self.samples) % 35 == 0:
            total = sum(chroma)
            if total > .001:
                self.pitch_frames.append(tuple(v/total for v in chroma))
        self.samples.append((energy, bass, bright, attack, rms))
        if len(self.samples) < self.length:
            return
        samples, self.samples = self.samples, []
        level, low, color, pulse, mean_rms = (sum(col)/len(samples) for col in zip(*samples))
        # Eight bins keep the distribution of accents within a four-beat group.
        bins = [samples[i*self.length//8:(i+1)*self.length//8] for i in range(8)]
        pattern = [sum(s[3] for s in bucket)/len(bucket) for bucket in bins]
        peak = max(.05, max(pattern))
        pattern = tuple(v/peak for v in pattern)
        active = locked and (period < .54 or pulse > .06)
        if active and level > .53 and (low > .43 or pulse > .08):
            self.mood = "激昂"
        elif locked and (color > .21 or (period < .56 and level > .30)):
            self.mood = "轻快"
        elif low > .56 and color < .20:
            self.mood = "沉稳"
        else:
            self.mood = "舒缓"

        pitches = tuple(v/self.length for v in self.pitch_sum)
        self.pitch_sum = [0.]*12
        tone = tonal_color(pitches)
        if tone == "低回" and self.mood in ("舒缓", "沉稳"):
            self.mood = tone
        elif tone == "明朗" and self.mood == "轻快":
            self.mood = tone
        # A lyrical chorus can have loud drums. Look for pitched material that
        # rises and falls across a phrase, even after the arrangement gets loud.
        # Normalizing by its own RMS keeps this independent of output volume.
        profiles, self.pitch_frames = self.pitch_frames, []
        pitched = (len(profiles) >= 2 and mean_rms > 0. and sum(pitches) > .18*mean_rms
                   and sum(max(p) for p in profiles)/len(profiles) > .16)
        score = motion = 0.
        self.calm = False
        if pitched:
            floor = sorted(sample[4] for sample in samples)[len(samples)//4]/mean_rms
            # Short pitched drum hits separated by silence do not sustain a line.
            # A single rest within a melody should not cancel its whole phrase.
            score = .10
            if floor > .12:
                self.calm = pulse < .045 or (pulse < .12 and low < .50 and level < .61)
                motion = sum(sum(abs(a-b) for a,b in zip(previous, current))
                             for previous,current in zip(profiles, profiles[1:]))/(len(profiles)-1)
                score = min(.40, 1.-floor) + .11*motion
                if locked:
                    score -= max(0., 1./period-2.) * min(.08, .30*pulse)
        self.expression_scores.append(score)
        expression = sum(self.expression_scores)/len(self.expression_scores)
        self.lyrical = self.calm or expression >= (.21 if self.lyrical else .29)
        if self.lyrical:
            self.mood = "低回" if tone == "低回" else ("舒缓" if self.calm else "抒情")
        if len(profiles) >= 2 and mean_rms > .002:
            self.update_mood(samples, period, color, pulse, tone, expression, motion)
        total = sum(pitches)
        pitch_distribution = tuple(v/total for v in pitches) if total > .001 else ()
        past = list(self.history)
        recent = sorted(item[0] for item in past[-24:])
        baseline = recent[len(recent)//3] if recent else level
        elevated = locked and level > max(.44, baseline+.10)
        self.history.append((level, low, color, pattern, pitch_distribution, elevated))
        if len(past) < 2:
            return
        previous = past[-1][0]
        if level < previous-.13 or (self.section == "回落" and level < baseline-.04):
            self.section, self.chorus_level = "回落", None
            return

        # A return needs a distinct intervening passage, so an unchanging loop
        # never qualifies just because it is loud or has lasted a long time.
        repeated = reprised = varied = False
        contrast = False
        for k in range(len(past)-2, 0, -1):
            old_level, old_low, old_color, old_pattern, old_pitch, old_elevated = past[k]
            if contrast and len(past)-k >= 4:
                shape = min(sum(abs(pattern[i]-old_pattern[(i+k)%8]) for i in range(8))/8
                            for k in (0, 2, 4, 6))
                if shape < .17 and abs(level-old_level) < .13:
                    color_change = abs(old_color-color)+abs(old_low-low)
                    harmonic_change = sum(abs(x-y) for x,y in zip(pitch_distribution, old_pitch))
                    # Require consecutive matching phrases; a single chord or
                    # similar drum fill is too little evidence for a chorus.
                    prev = past[-1]
                    old_prev = past[k-1]
                    pair_matches = (abs(prev[0]-old_prev[0]) < .13 and
                                    abs(prev[1]-old_prev[1])+abs(prev[2]-old_prev[2]) < .25 and
                                    sum(abs(a-b) for a,b in zip(prev[4],old_prev[4])) < .55)
                    match = color_change < .20 and harmonic_change < .52 and pair_matches
                    repeated |= match
                    reprised |= match and old_elevated and old_prev[5] and abs(old_level-level) < .07
                    varied |= shape < .13 and (color_change > .28 or harmonic_change > .74)
            contrast |= abs(old_level-level) > .15 or abs(old_color-color) > .22

        if locked and repeated and (level > baseline+.10 or reprised) and level > .37:
            self.section, self.chorus_level = "副歌候选", level
            self.chorus_grace = 2
        elif self.chorus_level is not None and self.chorus_grace and locked and abs(level-self.chorus_level) < .07:
            self.section = "副歌候选"
            self.chorus_grace -= 1
        elif varied and locked and not repeated:
            self.section, self.chorus_level = "变奏候选", None
        elif level > previous+.10:
            self.section, self.chorus_level = "渐强", None
        elif locked and level > max(.44, baseline+.10):
            self.section, self.chorus_level = "高潮", None
        else:
            self.section, self.chorus_level = "展开", None

    def update_mood(self, samples, period, brightness, attack, tone, expression, motion):
        # A repeated bass accent can drive a slow song. Compare its envelope
        # with the preceding beat; output gain cancels in this correlation.
        bass = [s[1]*s[4] for s in samples]
        center = sum(bass)/len(bass)
        bass = [v-center for v in bass]
        lag = round(period*100)
        power = sum(v*v for v in bass)/len(bass)
        periodicity = sum(a*b for a,b in zip(bass[lag:], bass))/((len(bass)-lag)*power+1e-12)
        treble = sorted(s[2]*s[4] for s in samples)
        treble_floor = treble[len(treble)//4]/(sum(treble)/len(treble)+1e-5)

        # Two ridge fits to song-level PMEmo listener ratings on 100 distinct
        # development artists. Their inputs are relative to the current phrase.
        arousal = -2.04 + 4.90*brightness + 1.03*treble_floor + 1.06*periodicity
        valence = -2.17 + 3.24*brightness + 2.19*treble_floor
        self.mood_scores.append((arousal, valence))
        arousal, valence = (sum(axis)/len(axis) for axis in zip(*self.mood_scores))
        accented = attack > .025 or (periodicity > .35 and power > (.12*center)**2)
        if arousal > 0 and accented:
            self.calm = False
            if arousal > .50 and motion < .60 and (expression < .26 or periodicity > .25):
                self.lyrical = False
            self.mood = "激昂"
            if valence > .16:
                self.mood = "明朗" if tone == "明朗" else "轻快"
        elif valence < -.16 and tone != "明朗":
            self.mood = "低回"
        elif self.lyrical and not self.calm:
            self.mood = "抒情"
        else:
            self.mood = "沉稳" if self.mood == "沉稳" else "舒缓"


REFERENCE_MOVES = ("点额抱心", "斜指侧点", "开掌敬礼")
FOOTWORK_MOVES = ("并步横移", "交替提膝")
SOFT_MOVES = ("侧点轻礼", "花瓣托颊")
STAGE_MOVES = ("切分肩律", "月牙侧弧", "爵士方步", "恰恰点换", "回眸定格")
REAR_MOVES = ("背身踏拍", "背身回望")
EIGHT_BEAT_MOVES = (*REAR_MOVES, *REFERENCE_MOVES, *FOOTWORK_MOVES, *SOFT_MOVES, *STAGE_MOVES)
WEIGHTED_MOVES = ("应援跳", "交替挥手", *REFERENCE_MOVES, "轻轻摇头", *FOOTWORK_MOVES, *SOFT_MOVES, *STAGE_MOVES)

# Each repertoire is shuffled anew over a performance. Reserve the knee lift
# separately so a larger repertoire can add variety without clustering lifts.
GENTLE = ("轻轻摇头", "点额抱心", "花瓣托颊", "侧点轻礼", "月牙侧弧", "回眸定格")
MELODIC = (*GENTLE, "并步横移", "恰恰点换", "背身回望")
BRIGHT = ("并步横移", "花瓣托颊", "点额抱心", "侧点轻礼", "点步摆臂", "开掌敬礼", *STAGE_MOVES)
RISING = ("并步横移", "背身踏拍", "交替挥手", "侧点轻礼", "斜指侧点", "切分肩律", "爵士方步", "恰恰点换", "月牙侧弧")
DRIVING = ("应援跳", "背身踏拍", "并步横移", "开掌敬礼", "花瓣托颊", "斜指侧点", "切分肩律", "恰恰点换", "爵士方步")
PEAK = ("斜指侧点", "背身踏拍", "应援跳", "并步横移", "开掌敬礼", "花瓣托颊", "交替挥手", "切分肩律", "爵士方步", "回眸定格")
GROOVE = ("点步摆臂", "背身回望", "交替挥手", "切分肩律", "月牙侧弧", "爵士方步", "回眸定格")


def choose_move(state, phrase, seed=0, previous=None):
    if state.calm or state.section in ("引入", "回落") or not state.locked:
        return "轻轻摇头"
    knee_interval = 0
    knee_slot = 2
    if state.lyrical:
        bright = state.mood in ("轻快", "明朗", "激昂") and state.energy > .48
        pool = MELODIC if bright else GENTLE
    elif state.section in ("副歌候选", "高潮"):
        pool, knee_interval = PEAK, 7
    elif state.section in ("渐强", "变奏候选"):
        pool, knee_interval = RISING, 5
    elif state.mood == "激昂":
        pool, knee_interval = DRIVING, 6
        knee_slot = 0
    elif state.mood in ("轻快", "明朗"):
        pool, knee_interval = BRIGHT, 7
    elif state.mood in ("舒缓", "低回"):
        pool = GENTLE
    else:
        pool = GROOVE

    figure = phrase // 2
    if knee_interval:
        # Keep the accents of the previous choreography, including the strong
        # opening on driving passages. Shuffle the material between them.
        cycle, slot = divmod(figure, knee_interval)
        if slot == knee_slot and previous != "交替提膝":
            return "交替提膝"
        figure -= cycle + (slot > knee_slot)

    cycle, slot = divmod(figure, len(pool))
    rng = random.Random(f"{seed}/{pool[0]}/{len(pool)}/{cycle}")
    order = rng.sample(pool, len(pool))
    if previous == order[slot]:
        slot = (slot + 1) % len(order)
    return order[slot]


def schedule_move(state, phrase, requested, current, move_start, turn_start, playing=True, *, seed=0):
    """Choose the next phrase and its turn downbeat for one dancer or a pair."""
    downbeat = 4*phrase
    if requested != "自动编舞":
        if requested == "乐句转身" and downbeat-turn_start >= 8:
            turn_start = downbeat
        return requested, turn_start
    if current in EIGHT_BEAT_MOVES and downbeat-move_start < 8:
        return current, turn_start
    peak = (state.locked and not state.lyrical and state.section in ("高潮", "副歌候选")
            and state.mood in ("激昂", "轻快", "明朗") and state.energy >= .58)
    if playing and peak and downbeat >= 8 and downbeat-turn_start >= 24:
        return "乐句转身", downbeat
    previous = current if downbeat-move_start >= 8 else None
    return choose_move(state, phrase, seed, previous), turn_start


class BeatEnvelope:
    """Recover a beat grid when syncopation splits consecutive onset intervals."""
    def __init__(self):
        self.samples = deque(maxlen=600)
        self.tick = 0
        self.last_lock = -math.inf
        self.period = None
        self.challenge = None

    def feed(self, now, novelty, seed):
        self.samples.append(novelty)
        self.tick += 1
        if len(self.samples) < 500 or self.tick % 96:
            return None
        mean = sum(self.samples)/len(self.samples)
        values = [v-mean for v in self.samples]
        power = sum(v*v for v in values)/len(values)
        if power < .0001:
            return None
        # At 100 Hz one frame is 10 ms. Sample the autocorrelation at four
        # multiples of each candidate; this tolerates offbeats and missed kicks.
        correlations = [0.]
        n = len(values)
        for lag in range(1, 402):
            products = sum(a*b for a,b in zip(values[lag:], values))
            correlations.append(products/((n-lag)*power))

        def corr(t):
            i = int(t)
            return correlations[i]+(t-i)*(correlations[i+1]-correlations[i])

        def score(t):
            return (corr(t)+.8*corr(2*t)+.6*corr(3*t)+.7*corr(4*t)+.25*corr(.5*t))*(1.-.003*(t-30))

        candidates = [i*.25 for i in range(120,401)]
        period = max(candidates, key=score)
        strongest = score(period)
        prior = self.period if now-self.last_lock < 5 else seed
        if prior:
            near = [t for t in candidates if abs(t/100-prior) < .045*prior]
            if near:
                stable = max(near, key=score)
                # Prefer recent tempo on weak bars. A competing subdivision
                # has to persist for a second analysis before replacing it.
                stable_score = score(stable)
                if stable_score > .16 and (stable_score >= .66*strongest or
                        self.challenge is None or abs(period-self.challenge) > 2):
                    self.challenge = period if abs(period-stable) > 2 else None
                    period = stable
                    strongest = stable_score
                elif abs(period-stable) > 2:
                    if self.challenge is None or abs(self.challenge-period)>2:
                        self.challenge = period
                        return None
        if strongest < (.15 if prior and abs(period/100-prior)<.045*prior else .30) or corr(period)<.06:
            return None
        # Pick the strongest accent phase in the recent multi-band envelope.
        bins = [0.]*24
        for i, value in enumerate(self.samples):
            bins[round((i%period)*24/period)%24] += value
        peak = max(range(24), key=lambda i: bins[i]+.5*(bins[i-1]+bins[(i+1)%24]))
        anchor = now-(n-1)*.01+peak*period/2400
        self.period, self.last_lock = period/100, now
        return self.period, anchor


class BeatTracker:
    def __init__(self):
        self.phrases = MusicPhrases()
        self.envelope = BeatEnvelope()
        self.last_treble = 0.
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
        if now-self.envelope.last_lock < 2.2:
            return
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

    def feed(self, now, rms, bass, treble=0., chroma=()):
        if now-self.audible > 1.1 and self.sound_since is not None:
            self.phrases = MusicPhrases()
            self.envelope = BeatEnvelope()
            self.last_treble = 0.
            self.previous = self.noise = self.energy = self.peak_rise = 0.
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

        if self.sound_since is not None:
            treble_level = math.log1p(90*treble)
            novelty = rise + .6*max(0., treble_level-self.last_treble)
            self.last_treble = treble_level
            grid = self.envelope.feed(now, novelty, self.period if self.locked else None)
            if grid:
                period, anchor = grid
                if self.locked and abs(self.period-period) < .05*period:
                    beat = (now-self.origin)/self.period
                    phase_error = math.remainder((now-anchor)/period-beat, 1.)
                    self.origin = now-(beat+.20*phase_error)*period
                else:
                    self.origin = anchor
                self.period, self.locked = period, True
            self.phrases.feed(min(1., math.log1p(12*rms)/1.80), min(1., bass/max(.003,rms)),
                              min(1., treble/max(.003,rms)), min(1., rise), self.period,
                              self.locked and now-max(self.last_hit,self.envelope.last_lock) < 2., chroma, rms)

    def snapshot(self, now):
        audible = self.audible if self.sound_since is not None and now-self.sound_since > .35 else -math.inf
        # Subdivide a slow detected beat for display and dancing. Keeping its
        # original downbeat also keeps every other dance beat on the music.
        dance_period = self.period/2 if self.period > 60./80 else self.period
        return Rhythm(audible, self.origin or 0., dance_period, self.locked and now-max(self.last_hit,self.envelope.last_lock) < 2., self.energy,
                      self.phrases.mood, self.phrases.section, self.phrases.lyrical, self.phrases.calm)


def capture_error(code, *, disconnected=False):
    if sys.platform.startswith("linux"):
        hints = {
            1: "无法连接 PulseAudio 或 PipeWire-Pulse，请确认当前桌面会话的音频服务正在运行。",
            2: "默认播放设备没有可用的监听源，请在声音设置中选择输出设备。",
            3: "播放设备的监听连接已断开，请确认当前输出设备可用。",
            4: "音频服务连接超时，请检查 PulseAudio 或 PipeWire-Pulse 的运行状态。",
        }
        return hints.get(abs(code), f"获取系统回放音频失败（{code}）。") + "恢复后请重新开启随音乐起舞。"
    if disconnected:
        return "播放设备已断开，请选择播放设备后重新开启随音乐起舞。"
    hint = ("请在系统设置的「隐私与安全性」中允许桌宠录制系统音频，然后重新开启。"
            if sys.platform == "darwin" else "请确认默认播放设备可用，然后重新开启。")
    return f"无法获取系统音频（{code}）。{hint}"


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
            self.error = capture_error(code)
            return
        error = ""
        try:
            buffer = (ct.c_float * (15*512))()
            tracker = BeatTracker()
            last = None
            while not self.stop_event.wait(.016):
                count = api.music_read(buffer, 512)
                if count < 0:
                    error = capture_error(count, disconnected=True)
                    break
                if count:
                    now = time.monotonic()
                    # Anchor the sample clock to arrival time after a stream gap.
                    start = now-count*.01 if last is None or abs(now-last-count*.01)>.09 else last
                    for i in range(count):
                        offset = 15*i
                        tracker.feed(start+(i+1)*.01, *buffer[offset:offset+3], buffer[offset+3:offset+15])
                    last = start+count*.01
                    self.state = tracker.snapshot(last)
        finally:
            api.music_stop()
            self.error = error
