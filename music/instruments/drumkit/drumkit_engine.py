"""drumkit: how the prepared strokes are played. Our own code.

  vel_db            velocity -> level: (v/96)^1.6 below 96, (v/96)^1.2 above (the `drums` folder's law, so the
                    percussion family answers velocity the same way): v30 -16.2 dB, v64 -5.6 dB, v127 +2.9 dB.
  Pool              every take of one stroke (all layers and alternate takes), sorted by its own measured
                    loudness. A hit asks for a loudness; the pool offers the takes that were really played about
                    that loud (the 6 nearest within 3 dB), one of them is drawn (never the one just used) and
                    trimmed to the exact level. So the recorded timbre follows the velocity, a run of equal hits
                    never repeats a take, and a take whose layer label is off by a few dB still lands where it
                    was played.
  Voice             one sounding take: where it starts, its gain, its peak ceiling, and what may stop it.
  plan_cuts         the kit's physics between strokes: a hi-hat stroke stops every more open stroke still ringing,
                    the pedal stops them all; a kick stroke damps the previous one; a cymbal carries a limited
                    number of ringing strokes (the library player's own limits); `choke` damps a cymbal by hand.
  mix_voices        adds the voices into the track; limit_peaks keeps single strokes under their ceiling.
  bus_limit         safety limiter for strokes that coincide (copied from drums_engine: folders do not import
                    each other).
  recorded_roll     a roll of any length from the recorded rolls of the jazz kit (five dynamics, loop points).
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field

import numpy as np
from scipy import signal
from scipy.ndimage import minimum_filter1d

from core import SR
from core.analysis import lufs_momentary_max
from core.dsp import mix_into, raised_cosine

from drumkit_prep import PRE, prepared

REF_LUFS = -21.0          # a drum (kick, snare, tom) at velocity 96: momentary-max loudness. CONTRACT: -20 +-2
V_TOP = 127.0             # the loudest recorded takes of a stroke are velocity 127
CEIL_DB = -3.3            # peak ceiling of one stroke (CONTRACT: <= -3 dBFS at velocity 127)
BUS_LIMIT_DB = -1.8       # ceiling of the summed kit (CONTRACT: chord peak < -1 dBFS, true peak < -0.5 dBTP)
JITTER_DB = 0.25          # level scatter of a stroke (1 sigma, clipped at 2)
NEAR, NEAR_DB, NEAR_MIN = 6, 3.0, 3


def vel_db(v) -> np.ndarray:
    v = np.maximum(np.asarray(v, dtype=float), 1.0)
    r = 20.0 * np.log10(v / 96.0)
    return np.where(v <= 96.0, 1.6 * r, 1.2 * r)


VEL_TOP_DB = float(vel_db(V_TOP))


# ================================================================================================ pools
def source(name: str):
    """The prepared takes of a stroke: the jazz kit's strokes (j_...) come from their own catalogue and cache."""
    if name.startswith("j_"):
        from drumkit_jazz_prep import prepared as prepared_jazz
        return prepared_jazz(name)
    return prepared(name)


class Pool:
    def __init__(self, name: str):
        pr = source(name)
        self.name = name
        self.pr = pr
        self.entries = sorted(pr.entries, key=lambda e: (e["lufs"], e["layer"], e["take"]))
        self.lufs = np.array([e["lufs"] for e in self.entries])
        self.peak = np.array([e["peak"] for e in self.entries])
        self.top = float(np.mean(self.lufs[-4:]))          # loudness of the stroke played as hard as recorded
        self.memory = 2 if name.startswith("j_") else 1    # how many of the takes last played are not played again
        self._capped: dict = {}

    def natural(self, vel: float) -> float:
        """The loudness (in the takes' own scale) a stroke of this velocity was recorded at."""
        return self.top + float(vel_db(vel)) - VEL_TOP_DB

    def pick(self, natural_lufs: float, rng, state: dict) -> int:
        d = np.abs(self.lufs - natural_lufs)
        order = np.argsort(d, kind="stable")
        near = [int(i) for i in order[:NEAR] if d[i] <= NEAR_DB]
        if len(near) < NEAR_MIN:
            near = [int(i) for i in order[:NEAR_MIN]]
        last = state.get(("last", self.name))
        cand = [i for i in near if i != last] or near
        if self.memory > 1:                                # the jazz kit: nor the take before that, if two or more are left
            before = state.get(("before", self.name))      # (with one left the takes would only go round in a circle)
            rest = [i for i in cand if i != before]
            cand = rest if len(rest) >= 2 else cand
            state[("before", self.name)] = last
        i = cand[int(rng.integers(len(cand)))]
        state[("last", self.name)] = i
        return i

    def audio(self, i: int) -> np.ndarray:
        return self.pr.take(self.entries[i])

    def capped(self, i: int, crest_db: float) -> tuple[float, float]:
        """Headroom for take i: (limiter threshold in the take's own scale, 0 = untouched; its momentary-max
        loudness afterwards) so that peak - loudness <= crest_db. Limiting the attack also lowers the loudness
        (a kick's click is much of it), so the threshold is moved until both agree. Measured once per take."""
        key = (i, round(float(crest_db), 2))
        hit = self._capped.get(key)
        if hit is None:
            lufs, thr = float(self.lufs[i]), 0.0
            if self.peak[i] - lufs > crest_db:
                x = np.asarray(self.audio(i)[: int(2.0 * SR)], dtype=np.float64)
                thr_db = lufs + crest_db
                for _ in range(8):                         # threshold and loudness always measured together
                    lufs = lufs_momentary_max(limit_head(x, 10.0 ** (thr_db / 20.0)))
                    if thr_db - lufs <= crest_db + 0.05:
                        break
                    thr_db = 0.5 * (thr_db + lufs + crest_db)
                thr = 10.0 ** (thr_db / 20.0)
            hit = self._capped[key] = (thr, lufs)
        return hit


_POOLS: dict[str, Pool] = {}


def pool(name: str) -> Pool:
    p = _POOLS.get(name)
    if p is None:
        p = _POOLS[name] = Pool(name)
    return p


# ================================================================================================ voices
@dataclass
class Voice:
    start: int                    # sample of the event: the take's first arrival lands on it
    buf: np.ndarray               # (n, 2) prepared audio (PRE samples of pre-roll before the first arrival)
    gain: float
    cap: float = 0.0              # limiter threshold in the take's own scale (0: none): the stroke's headroom
    ceil: float = 0.0             # absolute peak ceiling after the gain (0: none): the guarantee
    group: str = ""               # what it belongs to: "hat", "kick", a cymbal ...
    stroke: str = ""
    rank: float = 0.0             # hi-hat: how open (0 tight .. 5 open; 5.5 foot splash)
    limit: int = 0                # most strokes of this kind ringing at once (0: no limit)
    cut: tuple | None = None      # (sample in buf, tau low band s, tau high band s) once something stops it
    env: np.ndarray | None = None  # gain curve over buf (swishes, rolls of continuous brush noise)

    @property
    def end(self) -> int:
        return self.start - PRE + len(self.buf)


@dataclass
class Stop:
    """Something that silences ringing voices at a moment: a closing hi-hat, a hand on a cymbal."""
    at: int
    group: str
    below: float = -1.0           # hi-hat: stops voices more open than this rank; -1: every voice of the group
    tau_lo: float = 0.03
    tau_hi: float = 0.03
    before: int = 1 << 62         # only voices that started before this sample (default: before `at`)


HAT_TAU = 0.025                   # s: closing the hi-hat (-60 dB after 0.17 s)
KICK_TAU = 0.008                  # s: the beater lands on a head still moving (the player: release 0.01 s)
HEAD_TAU = 0.030                  # s: jazz toms: a stroke on a head still ringing takes the old ring away
LIMIT_TAU = 0.045                 # s: a cymbal stroke pushed out by newer ones (the player: release 0.3 s)
CHOKE_TAU = (0.075, 0.035)        # s: a hand on a cymbal, body and highs (as cymbals_fx)


def plan_cuts(voices: list[Voice], stops: list[Stop]) -> None:
    """Give every voice the earliest moment something stops it. A stop only looks at the voices of its group
    that can still be sounding (found by bisection), so a long piece costs no more per stroke than a short one."""
    def cut(v: Voice, at: int, tau_lo: float, tau_hi: float) -> None:
        off = at - (v.start - PRE)
        if off >= len(v.buf):
            return
        off = max(off, PRE + int(0.002 * SR))            # never inside the attack it belongs to
        if v.cut is None or off < v.cut[0]:
            v.cut = (off, tau_lo, tau_hi)

    groups: dict[str, list[Voice]] = {}
    for v in voices:
        if v.group:
            groups.setdefault(v.group, []).append(v)
    index = {}
    for g, vs in groups.items():
        vs.sort(key=lambda v: v.start)
        index[g] = ([v.start for v in vs], max(len(v.buf) for v in vs))
    for s in stops:
        vs = groups.get(s.group)
        if not vs:
            continue
        starts, longest = index[s.group]
        hi = bisect_left(starts, min(s.at, s.before))                # voices that started before the stop ...
        lo = bisect_left(starts, s.at - longest - PRE)               # ... and can still be sounding
        for v in vs[lo:hi]:
            if s.below >= 0 and v.rank <= s.below:
                continue
            cut(v, s.at, s.tau_lo, s.tau_hi)
    by_stroke: dict[str, list[Voice]] = {}
    for v in voices:
        if v.limit:
            by_stroke.setdefault(v.stroke, []).append(v)
    for vs in by_stroke.values():
        vs.sort(key=lambda v: v.start)
        for i, v in enumerate(vs):
            n = vs[i].limit
            if i + n < len(vs):
                cut(v, vs[i + n].start, LIMIT_TAU, LIMIT_TAU)


def louder_channel(y: np.ndarray) -> np.ndarray:
    """|y| of the louder channel per sample (numpy's max over the short axis is ten times slower)."""
    return np.maximum(np.abs(y[:, 0]), np.abs(y[:, 1]))


def limit_peaks(y: np.ndarray, thr: float, look: float = 0.002) -> np.ndarray:
    """Transient limiter: gain min(1, thr / |x|), held over +-look (minimum filter) and smoothed with a 1.5 ms
    Hann window: it touches a few ms around a stroke's peak. (drums_engine.limit_peaks, written again here.)"""
    a = louder_channel(y)
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    L = int(look * SR)
    g = minimum_filter1d(g, size=2 * L + 1, mode="nearest")
    h = np.hanning(max(3, int(0.0015 * SR)))
    g = np.convolve(np.pad(g, len(h), mode="edge"), h / h.sum(), mode="same")[len(h):-len(h)]
    return y * g[:, None]


HEAD = int(0.12 * SR)             # a stroke's peak lies in its first 120 ms


def limit_head(y: np.ndarray, thr: float) -> np.ndarray:
    """limit_peaks on the attack; on the whole stroke only if something later still exceeds thr."""
    m = min(len(y), HEAD)
    if np.abs(y[:m]).max() > thr:
        y = y.copy()
        y[:m] = limit_peaks(y[:m], thr)
    if len(y) > m and np.abs(y[m:]).max() > thr:
        y = limit_peaks(y, thr)
    return y


_SPLIT = signal.butter(2, 3000.0, "low", fs=SR, output="sos")


def _decay(n: int, tau: float) -> np.ndarray:
    g = np.exp(-np.arange(n) / (tau * SR))
    k = min(n, int(0.005 * SR))
    g[n - k:] *= raised_cosine(k, False)
    return g


def render_voice(v: Voice) -> np.ndarray:
    """The voice as float64 audio: gain, peak ceiling, and the damping if something stops it."""
    n = len(v.buf)
    if v.cut is not None:
        off, tau_lo, tau_hi = v.cut
        n = min(n, off + int(9.0 * max(tau_lo, tau_hi) * SR))
    y = np.asarray(v.buf[:n], dtype=np.float64)
    if v.cap:
        y = limit_head(y, v.cap)
    y = y * v.gain
    if v.env is not None:
        y *= v.env[:n, None]
    if v.ceil:
        y = limit_head(y, v.ceil)
    if v.cut is not None and off < n:
        if tau_lo == tau_hi:
            y[off:] *= _decay(n - off, tau_lo)[:, None]
        else:                                             # a hand: the highs die first
            lo = signal.sosfilt(_SPLIT, y, axis=0)
            hi = y - lo
            lo[off:] *= _decay(n - off, tau_lo)[:, None]
            hi[off:] *= _decay(n - off, tau_hi)[:, None]
            y = lo + hi
    return y


def mix_voices(out: np.ndarray, voices: list[Voice]) -> None:
    for v in voices:
        mix_into(out, render_voice(v), v.start - PRE)


# ================================================================================================ bus limiter
def _release_follow_py(gs, rc):
    out = np.empty_like(gs)
    g = 1.0
    for i in range(len(gs)):
        r = 1.0 - (1.0 - g) * rc
        g = gs[i] if gs[i] < r else r
        out[i] = g
    return out


try:
    from numba import njit as _njit
    _release_follow = _njit(cache=True)(_release_follow_py)
except Exception:  # pragma: no cover
    _release_follow = _release_follow_py


def bus_limit(y: np.ndarray, thr_db: float = BUS_LIMIT_DB, look: float = 0.003, release: float = 0.08):
    """Safety peak limiter on the summed kit, in place: look-ahead (minimum filter + Hann ramp: a smooth gain
    curve), exponential release. Idle unless strokes coincide; it only works on the stretches around samples over
    the threshold (from 2 look-aheads before to 1 s after, by when the release is back at unity within 4e-6), so
    a long track costs no extra memory. Returns (audio, deepest gain reduction in dB, share of samples touched).
    (The limiter of drums_engine.bus_limit, written again here and made local.)"""
    thr = 10.0 ** (thr_db / 20.0)
    a = louder_channel(y)
    over = np.flatnonzero(a > thr)
    if not len(over):
        return y, 0.0, 0.0
    L = int(look * SR)
    tail = int(1.0 * SR)
    gaps = np.flatnonzero(np.diff(over) > tail + 2 * L)
    firsts = np.concatenate([[over[0]], over[gaps + 1]])
    lasts = np.concatenate([over[gaps], [over[-1]]])
    h = np.hanning(L + 1)
    h /= h.sum()
    rc = float(np.exp(-1.0 / (release * SR)))
    deepest, touched = 1.0, 0
    for f, l in zip(firsts, lasts):
        i0, i1 = max(0, int(f) - 2 * L), min(len(y), int(l) + tail)
        g = np.minimum(1.0, thr / np.maximum(a[i0:i1], 1e-12))
        g = minimum_filter1d(g, size=2 * L + 1, mode="nearest")
        g = signal.oaconvolve(np.pad(g, L, mode="edge"), h, mode="same")[L:-L]
        g = _release_follow(np.ascontiguousarray(np.minimum(g, 1.0)), rc)
        y[i0:i1] *= g[:, None]
        deepest = min(deepest, float(g.min()))
        touched += int(np.count_nonzero(g < 0.999))
    return y, float(20 * np.log10(deepest)), touched / len(y)


# ================================================================================================ loops
def loop_texture(src: np.ndarray, n: int, rng, seg=(1.2, 2.6), xfade: float = 0.12) -> np.ndarray:
    """n samples of a continuous recording (brush stir or flutter), from a random place; past its end it goes on
    with random-length stretches from random places, joined by equal-power crossfades (never a fixed loop)."""
    N = len(src)
    edge = int(0.05 * SR)
    xf = int(xfade * SR)
    if n + 2 * edge <= N:
        s = int(rng.integers(edge, N - n - edge + 1))
        return np.asarray(src[s: s + n], dtype=np.float64)
    fin = np.sqrt(raised_cosine(xf, True))[:, None]
    fout = np.sqrt(raised_cosine(xf, False))[:, None]
    parts, have, last = [], 0, -N
    while have < n:
        L = int(min(rng.uniform(*seg) * SR, N - 2 * edge))
        for _ in range(8):
            s = int(rng.integers(edge, N - edge - L + 1))
            if abs(s - last) > L // 2:
                break
        piece = np.asarray(src[s: s + L], dtype=np.float64).copy()
        if parts:
            prev = parts[-1]
            prev[-xf:] = prev[-xf:] * fout + piece[:xf] * fin
            piece = piece[xf:]
        parts.append(piece)
        have += len(piece)
        last = s + L
    return np.concatenate(parts)[:n]


# ================================================================================================ recorded rolls
ROLL_HOP = 480                    # samples: the roll's level is planned in steps of 10 ms
ROLL_XFADE = 0.08                 # s: joining two stretches of roll
ROLL_DWELL = 15                   # steps (0.15 s) a recorded dynamic is kept at least
ROLL_HYST_DB = 1.5                # how much nearer another recorded dynamic must be before the roll moves to it
ROLL_REACH = 0.030                # s: a new stretch is moved by up to this much so that its strokes fall on the old one's


def _level_2ms(x: np.ndarray) -> np.ndarray:
    m = np.abs(np.asarray(x, dtype=np.float64)).sum(axis=1)
    nf = len(m) // 96
    return np.sqrt((m[: nf * 96].reshape(nf, 96) ** 2).mean(axis=1))


def _pulse_shift(old: np.ndarray, new: np.ndarray, reach: int) -> int:
    """Samples by which to move the new stretch so that its strokes fall on the old one's: the lag (in steps of
    2 ms, within +-reach) at which the level curves of the two agree best. `new` begins `reach` samples before
    the place the old stretch is compared with."""
    eo = _level_2ms(old)
    en = _level_2ms(new)
    eo = eo - eo.mean()
    best, lag = -np.inf, 0
    for j in range(0, len(en) - len(eo) + 1):
        seg = en[j: j + len(eo)]
        c = float(np.dot(eo, seg - seg.mean()) / (np.linalg.norm(eo) * np.linalg.norm(seg - seg.mean()) + 1e-20))
        if c > best:
            best, lag = c, j
    return lag * 96 - reach


def recorded_roll(p: Pool, natural: np.ndarray, target: np.ndarray, n_d: int, n_t: int, rng) -> tuple[np.ndarray, list]:
    """n_d + n_t samples of a recorded roll (the first PRE samples are its pre-roll: the first stroke is at PRE).

    p         the roll's takes: one continuous recording per dynamic, each with the loop (steady part) of its file
    natural   per 10 ms: the loudness wanted in the takes' own scale (which recorded dynamic is played)
    target    per 10 ms: the loudness wanted at the output (what the chosen recording is trimmed to)
    The roll begins on a stroke inside the steady part of the recording (one of its `starts`, drawn), plays on
    through the file, and at the end of its loop goes back into the loop. When the dynamic moves nearer to
    another recorded dynamic (by ROLL_HYST_DB, one step at a time, each kept ROLL_DWELL steps at least) it changes
    to that recording. Every join is an equal-power crossfade of ROLL_XFADE with the new stretch moved so that
    its strokes fall on the old one's. After n_d samples the roll runs out over n_t. Returns the audio and
    [(sample, layer)] of the changes."""
    lv = p.lufs
    nh = len(natural)
    k = int(np.argmin(np.abs(lv - natural[0])))
    changes, last = [(0, k)], 0
    for i in range(1, nh):
        b = int(np.argmin(np.abs(lv - natural[i])))
        if b != k and i - last >= ROLL_DWELL and abs(lv[k] - natural[i]) - abs(lv[b] - natural[i]) > ROLL_HYST_DB:
            k += 1 if b > k else -1
            changes.append((i * ROLL_HOP, k))
            last = i
    n = n_d + n_t
    xf = int(ROLL_XFADE * SR)
    reach = int(ROLL_REACH * SR)
    fin = np.sqrt(raised_cosine(xf, True))[:, None]
    fout = np.sqrt(raised_cosine(xf, False))[:, None]
    gain_db = np.interp(np.arange(n), np.arange(nh) * ROLL_HOP, np.asarray(target, dtype=float))
    out = np.zeros((n, 2))
    t, ci = 0, 0
    k = changes[0][1]
    src = p.audio(k)
    lo, hi = p.entries[k]["loop"]
    starts = p.entries[k].get("starts") or [lo + PRE]
    pos = int(starts[int(rng.integers(len(starts)))]) - PRE
    while t < n:
        t_change = changes[ci + 1][0] if ci + 1 < len(changes) else n
        length = min(t_change - t, hi - xf - pos, n - t)          # until the next change or the loop's end
        take = min(length + xf, len(src) - pos, n - t)
        seg = np.asarray(src[pos: pos + take], dtype=np.float64).copy()
        if t > 0:
            seg[:xf] *= fin[: len(seg[:xf])]
        else:
            seg[:PRE] *= raised_cosine(PRE, True)[: len(seg[:PRE]), None]
        if take > length:                                         # it goes on under the next stretch, fading
            seg[length:] *= fout[: take - length]
        seg *= 10.0 ** ((gain_db[t: t + take] - lv[k]) / 20.0)[:, None]
        out[t: t + take] += seg
        t += length
        if t >= n:
            break
        old = np.asarray(src[pos + length: pos + length + xf], dtype=np.float64)
        if t >= t_change and ci + 1 < len(changes):               # another recorded dynamic
            ci += 1
            k = changes[ci][1]
            src = p.audio(k)
            lo, hi = p.entries[k]["loop"]
            want = int(rng.integers(lo + reach, max(lo + reach + 1, hi - (hi - lo) // 3)))
        else:                                                     # the loop's end: back into the loop
            want = int(rng.integers(lo + reach, lo + reach + max(1, (hi - lo) // 4)))
        new = np.asarray(src[want - reach: want + xf + reach], dtype=np.float64)
        pos = want + (_pulse_shift(old, new, reach) if len(old) == xf and len(new) == xf + 2 * reach else 0)
    k_t = min(n_t, n)
    out[n - k_t:] *= raised_cosine(k_t, False)[:, None]
    return out, changes


@dataclass
class Plan:
    """What one render collects before anything is mixed."""
    voices: list = field(default_factory=list)
    stops: list = field(default_factory=list)
    state: dict = field(default_factory=dict)
