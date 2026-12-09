"""Shared machinery of the small_percussion folder (aux_percussion, hand_drums, toms). Our own code.

The ideas are the drums folder's (prepared takes, per-take loudness normalisation, dithered velocity layers,
round robins that never repeat, rolls extended by random splices, a safety bus limiter); nothing is imported
from there (CONTRACT 1: no imports between instrument folders). What is different here:

  attack      Every take is aligned on its ATTACK, not on its first sample: the attack sample lands exactly on
              the event time and whatever sounds before it (a shaker's swish, a tambourine's wind-up, 2 ms of
              pre-roll for a struck sound) is placed before the event. Two detectors:
                strike   first sample where the 0.5 ms RMS envelope reaches -20 dB of its maximum
                gesture  half-rise: the 10 ms RMS envelope first reaches -6 dB (half) of its maximum
  levels      Every take is normalised by its own loudness: a hit at velocity 96 sits at REF_LUFS (-20 LUFS
              momentary max). A stroke that would peak above PEAK_STROKE_DB (-3.2 dBTP) has its transient
              limited (a few ms); that only happens to loud strokes of sounds with a high crest factor. Each
              take may be limited by at most MAX_LIMIT_DB (4 dB) and only as far as it costs under LIMIT_LOSS_DB
              (1 dB) of loudness: measured per take, so a drum with a stick spike may be limited and a clave,
              which is nothing but its transient, may not. A sound whose hardest stroke would need more is
              lowered by the excess instead (peak-matched): level_db() (computed from the prepared takes,
              deterministic) is 0 for a sound at the reference level and negative for a peak-matched one.
  rolls       RecordedRoll: a recorded roll or shake, started on its own first stroke, extended by segments
              cut at envelope minima (so a shake's pulse keeps its rhythm) and ended by the take's own
              recorded stop and ring. StrokeRoll: single strokes of a OneShot (hand drums, shaker).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

from core import SR
from core.analysis import loudness_curve, lufs_momentary_max
from core.dsp import biquad, mix_into, raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument
from core.paths import library
from core.resample import resample
from core.samples import load_sample

REF_LUFS = -20.0          # CONTRACT 5: velocity-96 hit, momentary-max loudness
PEAK_STROKE_DB = -3.2     # no single stroke leaves the instrument above this (CONTRACT 5: -3 dBFS at velocity 127)
MAX_LIMIT_DB = 4.0        # ... and its transient is never turned down by more than this to get there,
LIMIT_LOSS_DB = 1.0       # nor by so much that the stroke loses more than this in loudness (a click IS its transient)
ROLL_REL_DB = -1.0        # steady part of a velocity-96 roll re REF_LUFS (median momentary loudness)
CTRL = 64                 # control-rate block (samples) for roll dynamics
STRIKE_PRE = 0.002        # s of pre-roll kept before a struck attack (first half fades in)
STRIKE_DB = -20.0         # strike attack: envelope first reaches this (dB re its maximum)
GESTURE_DB = -6.0         # gesture attack: half-rise before the envelope maximum


# ============================================================================================ velocity
def vel_db(v, g_lo: float = 1.6, g_hi: float = 1.2):
    """Level (dB) of a stroke at velocity v relative to velocity 96: power law on v/96, exponent g_lo below 96
    (v30 = -16.2 dB, v64 = -5.6 dB) and g_hi above (v127 = +2.9 dB). The same curve as the drums folder, so the
    percussion section shares one dynamic scale."""
    v = np.maximum(np.asarray(v, dtype=float), 1.0)
    r = 20.0 * np.log10(v / 96.0)
    return np.where(v <= 96.0, g_lo * r, g_hi * r)


# ============================================================================================ envelopes
def rms_env(x: np.ndarray, win: float) -> np.ndarray:
    """Centred moving RMS (linear) of the louder channel, window `win` seconds, one value per sample."""
    m = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    k = max(1, int(round(win * SR)))
    # (the running sum inside uniform_filter1d can leave values a hair below zero: clamp before the root)
    return np.sqrt(np.maximum(uniform_filter1d(m.astype(np.float64) ** 2, size=k, mode="constant"), 0.0))


def strike_attack(x: np.ndarray, rel_db: float = STRIKE_DB, win: float = 0.0005) -> int:
    """Sample index where a struck sound starts: the 0.5 ms envelope first reaches rel_db of its maximum."""
    e = rms_env(x, win)
    return int(np.argmax(e >= e.max() * 10.0 ** (rel_db / 20.0)))


def gesture_attack(x: np.ndarray, rel_db: float = GESTURE_DB, win: float = 0.010, search: float = 0.0) -> int:
    """Sample index of the half-rise of a shaken or scraped sound: where the 10 ms envelope first reaches rel_db
    (half) of its maximum (the maximum inside the first `search` seconds if given). The FIRST crossing: a long
    scrape has several maxima of almost the same height, and the last rise before 'the' maximum would jump
    between them."""
    e = rms_env(x, win)
    n = len(e) if search <= 0 else min(len(e), int(search * SR))
    return int(np.argmax(e[:n] >= e[:n].max() * 10.0 ** (rel_db / 20.0)))


def frame_db(x: np.ndarray, hop: float = 0.01) -> np.ndarray:
    m = x.mean(axis=1) if x.ndim == 2 else x
    w = max(1, int(hop * SR))
    nf = len(m) // w
    if nf == 0:
        return np.array([-200.0])
    return 10.0 * np.log10((m[: nf * w].reshape(nf, w).astype(np.float64) ** 2).mean(axis=1) + 1e-20)


def fade_tail(y: np.ndarray, start_db: float, end_db: float, i_from: int = 0, min_fade: float = 0.04) -> np.ndarray:
    """Fade the natural decay out between the points where the 10 ms envelope first falls start_db and end_db
    below its peak (searched after sample i_from), then cut. A take that never gets that quiet (cut off in the
    source file) is faded over its last 30 % instead: no truncated tail."""
    w = int(0.01 * SR)
    env = frame_db(y)
    f0 = min(len(env) - 1, i_from // w)
    ip = f0 + int(np.argmax(env[f0:]))
    pk = env[ip]
    after = env[ip:]
    ia = np.nonzero(after < pk + start_db)[0]
    ib = np.nonzero(after < pk + end_db)[0]
    n = len(y)
    b = min(n, (ip + int(ib[0])) * w) if len(ib) else n
    if len(ia):
        a = (ip + int(ia[0])) * w
    else:
        a = n - max(int(min_fade * SR), int(0.3 * (n - ip * w)))
    a = max(ip * w, min(a, b - int(min_fade * SR)))
    a = max(0, a)
    out = y[:b].copy()
    if b > a:
        out[a:b] *= release_curve(b - a, 3.0)[:, None]
    return out


def true_abs(y: np.ndarray, floor: float = 0.0) -> np.ndarray:
    """Per-sample magnitude of the louder channel including what lies between the samples (4x oversampled),
    computed only around samples above `floor` (elsewhere the plain sample magnitude)."""
    a = np.abs(y).max(axis=1)
    idx = np.nonzero(a > floor)[0]
    if not len(idx):
        return a
    cuts = np.nonzero(np.diff(idx) > 256)[0]
    starts = np.concatenate([[idx[0]], idx[cuts + 1]])
    ends = np.concatenate([idx[cuts], [idx[-1]]])
    out = a.copy()
    for i0, i1 in zip(starts, ends):
        lo, hi = max(0, i0 - 64), min(len(y), i1 + 65)
        up = np.abs(signal.resample_poly(y[lo:hi], 4, 1, axis=0)).max(axis=1).reshape(-1, 4).max(axis=1)
        out[lo:hi] = np.maximum(out[lo:hi], up)
    return out


def limit_peaks(y: np.ndarray, thr: float, look: float = 0.002) -> np.ndarray:
    """Transient limiter: per-sample gain min(1, thr/|x|) on the true (oversampled) magnitude, spread over
    +-look (min filter) and smoothed with a 1.5 ms Hann window. Touches only the few ms around a peak."""
    a = true_abs(y, thr * 0.7)
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    L = int(look * SR)
    g = minimum_filter1d(g, size=2 * L + 1, mode="nearest")
    h = np.hanning(max(3, int(0.0015 * SR)))
    g = np.convolve(np.pad(g, len(h), mode="edge"), h / h.sum(), mode="same")[len(h):-len(h)]
    return y * g[:, None]


def shelf(y: np.ndarray, f0: float, gain_db: float) -> np.ndarray:
    if abs(gain_db) < 0.05:
        return y
    return signal.sosfilt(biquad("highshelf", f0, 0.7, gain_db, SR), y, axis=0)


# ============================================================================================ takes
@dataclass(frozen=True)
class Take:
    """One library recording and how it is made ready. Frozen: it is the cache key of prepare()."""
    lib: str                      # "vsco2ce" | "vcsl"
    rel: str                      # path inside the library
    kind: str = "strike"          # "strike" | "gesture" (attack detector) | "roll" (kept whole)
    semis: float = 0.0            # pitch shift by resampling (the length scales too, like another size)
    hp: float = 30.0              # high-pass (Hz), 0 = off
    hp_order: int = 2
    lp: float = 0.0               # low-pass (Hz), 0 = off
    t0: float = 0.0               # use the file from here (s) ...
    t1: float = 0.0               # ... to here (0 = the end)
    pre_max: float = 0.30         # gesture: longest lead-in kept before the attack (s)
    pre_db: float = -34.0         # gesture: the lead-in starts where the envelope last was this far under its peak
    max_len: float = 0.0          # hard cap after the attack (s), 0 = none
    hold: float = -1.0            # extra decay starts this long after the attack (< 0: off)
    tau: float = 0.0              # extra decay time constant (s)
    fade_db: tuple = (-40.0, -62.0)   # tail fade from/to (dB re the envelope peak)
    max_crest: float = 0.0        # cap of peak - momentary-max loudness (dB); 0 = off
    centre: bool = True           # balance the two channels' energy (CONTRACT 6: instruments are centred)

    @property
    def path(self):
        return library(self.lib) / self.rel


@dataclass(frozen=True)
class Prepared:
    audio: np.ndarray             # (n, 2) float32, read-only
    attack: int                   # index of the attack inside audio: this sample goes on the event time
    lufs: float                   # momentary-max loudness of audio
    peak_db: float                # sample peak of audio
    tp_db: float = 0.0            # true (4x oversampled) peak of audio
    limit_db: float = 0.0         # how far this take's transient may be limited (0..MAX_LIMIT_DB)
    info: tuple = ()              # ((name, value), ...) measurements for the calibration report

    @property
    def norm(self) -> float:
        """Gain that puts this take at REF_LUFS."""
        return 10.0 ** ((REF_LUFS - self.lufs) / 20.0)

    @property
    def peak_at_ref(self) -> float:
        """True peak (dBTP) when the take plays at REF_LUFS."""
        return self.tp_db + (REF_LUFS - self.lufs)


def _load(t: Take) -> np.ndarray:
    x = np.asarray(load_sample(t.path), dtype=np.float64)
    if t.t0 or t.t1:
        x = x[int(t.t0 * SR): int(t.t1 * SR) if t.t1 else len(x)]
    step = 2.0 ** (t.semis / 12.0)
    if abs(step - 1.0) > 1e-12:
        x = resample(x, step).astype(np.float64)
    if t.hp:
        x = signal.sosfilt(signal.butter(t.hp_order, t.hp, "high", fs=SR, output="sos"), x, axis=0)
    if t.lp:
        x = signal.sosfilt(signal.butter(2, t.lp, "low", fs=SR, output="sos"), x, axis=0)
    if t.centre:
        p = (x ** 2).mean(axis=0) + 1e-20
        d = float(np.clip(5.0 * np.log10(p[0] / p[1]), -3.0, 3.0))     # half the level difference, dB
        x = x * np.array([10.0 ** (-d / 20.0), 10.0 ** (d / 20.0)])[None, :]
    return x


@lru_cache(maxsize=4096)
def prepare(t: Take) -> Prepared:
    """Pitch-shift and filter the take, find its attack, keep the lead-in before it, fade the tail out."""
    x = _load(t)
    if t.kind == "roll":                       # the first stroke of the roll: a strike inside the first 250 ms
        on = strike_attack(x[: int(0.25 * SR)])
        pre = min(on, int(STRIKE_PRE * SR))
        y = x[on - pre:].copy()
        k = min(len(y), int(0.001 * SR)) if pre else 0
        if k:
            y[:k] *= raised_cosine(k, True)[:, None]
        att = pre
        raw_att = on
    elif t.kind == "gesture":
        att0 = gesture_attack(x)
        e = rms_env(x, 0.010)
        ip = att0 + int(np.argmax(e[att0: att0 + int(0.25 * SR)])) if att0 < len(e) else att0
        quiet = np.nonzero(e[:att0] < e[ip] * 10.0 ** (t.pre_db / 20.0))[0]
        start = int(quiet[-1]) if len(quiet) else 0
        start = max(start, att0 - int(t.pre_max * SR), 0)
        y = x[start:].copy()
        att = att0 - start
        k = min(att, int(0.004 * SR))
        if k > 0:
            y[:k] *= raised_cosine(k, True)[:, None]
        elif len(y):
            k = min(len(y), int(0.0005 * SR))
            y[:k] *= raised_cosine(k, True)[:, None]
        raw_att = att0
    else:
        att0 = strike_attack(x)
        pre = int(round(STRIKE_PRE * SR))
        raw_att = att0
        if att0 < pre:
            x = np.concatenate([np.zeros((pre - att0, 2)), x])
            att0 = pre
        y = x[att0 - pre:].copy()
        k = min(pre // 2, int(0.004 * SR))
        y[:k] *= raised_cosine(k, True)[:, None]
        att = pre
    if t.max_len:
        y = y[: att + int(t.max_len * SR)]
    if t.hold >= 0 and t.tau > 0:
        tt = (np.arange(len(y)) - att) / SR
        y *= np.where(tt < t.hold, 1.0, np.exp(-np.maximum(tt - t.hold, 0.0) / t.tau))[:, None]
    if t.kind == "roll":
        k = min(len(y), int(0.03 * SR))
        y[len(y) - k:] *= raised_cosine(k, False)[:, None]
    else:
        y = fade_tail(y, t.fade_db[0], t.fade_db[1], i_from=max(0, att - int(0.001 * SR)))
    if t.max_crest > 0:
        thr = 10.0 ** ((lufs_momentary_max(y) + t.max_crest) / 20.0)
        if np.abs(y).max() > thr:
            y = limit_peaks(y, thr)
    lu = lufs_momentary_max(y)
    pk_lin = float(np.abs(y).max()) + 1e-12
    tp_lin = float(true_abs(y, 0.5 * pk_lin).max()) + 1e-12
    limit = 0.0
    if t.kind != "roll":                          # what would MAX_LIMIT_DB of limiting cost this take in loudness?
        loss = lu - lufs_momentary_max(limit_peaks(y, tp_lin * 10.0 ** (-MAX_LIMIT_DB / 20.0)))
        limit = MAX_LIMIT_DB * min(1.0, LIMIT_LOSS_DB / max(loss, 1e-6))
    y = np.ascontiguousarray(y, dtype=np.float32)
    y.flags.writeable = False
    info = (("file_attack_ms", round((raw_att / SR + t.t0) * 1000.0, 2)), ("lead_in_ms", round(att / SR * 1000.0, 2)),
            ("seconds", round(len(y) / SR, 3)), ("limit_allowed_db", round(limit, 2)))
    return Prepared(y, int(att), float(lu), float(20 * np.log10(pk_lin)), float(20 * np.log10(tp_lin)), float(limit), info)


# ============================================================================================ one-shots
_HP1K = signal.butter(4, 1000.0, "high", fs=SR, output="sos")


def attack_similarity(a: Prepared, b: Prepared, win: float = 0.04, lag: int = 48) -> float:
    """Largest normalised cross-correlation (within +-1 ms) of two takes' attacks above 1 kHz (first 40 ms).
    Two different strokes of one drum score 0.3-0.6; files that are the same stroke score above 0.9."""
    seg = []
    for p in (a, b):
        m = p.audio[p.attack: p.attack + int(win * SR)].mean(axis=1).astype(np.float64)
        seg.append(signal.sosfilt(_HP1K, np.concatenate([np.zeros(480), m]))[480:])
    n = min(len(seg[0]), len(seg[1]))
    x, y = seg[0][:n], seg[1][:n]
    best = 0.0
    for lg in range(-lag, lag + 1, 2):
        u, v = (x[lg:], y[: n - lg]) if lg >= 0 else (x[:lg], y[-lg:])
        best = max(best, float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-20)))
    return best


@dataclass
class Layer:
    vel: float                    # velocity this layer represents
    takes: tuple                  # alternating takes (Take, ...)


class OneShot:
    """Velocity layers x alternating takes x detune variants of one sound. render() returns the stroke at its
    calibrated velocity-96 level (the velocity gain is applied by the instrument) and the attack index."""
    SAME_TAKE = 0.90

    def __init__(self, name: str, layers: list[Layer], detune=(-5.0, -1.5, 1.5, 5.0), jitter_db: float = 0.3,
                 tilt_db: float = 3.0, tilt_hz: float = 3000.0, color_db: float = 1.0, color_hz=(600.0, 5000.0),
                 spread: float = 8.0, level_db: float | None = None):
        self.name = name
        self.layers = sorted(layers, key=lambda L: L.vel)
        self.detune = tuple(detune)       # cents; (0,) for long-ringing sounds (no beating with the last ring)
        self.jitter_db = jitter_db
        self.tilt_db, self.tilt_hz = tilt_db, tilt_hz
        self.color_db, self.color_hz = color_db, color_hz
        self.spread = spread              # velocity scatter before the layer choice: neighbour layers lend their takes
        self._level_db = level_db
        self._groups = None

    def all_takes(self) -> list[Take]:
        return [t for L in self.layers for t in L.takes]

    def groups(self) -> dict:
        """take -> group id. Takes of one layer whose attacks correlate above SAME_TAKE are one group: the
        libraries ship some 'round robins' that are the same stroke twice (measured up to 0.99). Alternating
        between them is not alternating, so the picker moves to another GROUP whenever it can."""
        if self._groups is None:
            g, nxt = {}, 0
            for L in self.layers:
                pp = [prepare(t) for t in L.takes]
                ids = list(range(nxt, nxt + len(pp)))
                for i in range(len(pp)):
                    for j in range(i + 1, len(pp)):
                        if attack_similarity(pp[i], pp[j]) > self.SAME_TAKE:
                            old, new = ids[j], ids[i]
                            ids = [new if x == old else x for x in ids]
                nxt += len(pp)
                g.update(dict(zip(L.takes, ids)))
            self._groups = g
        return self._groups

    def n_distinct(self) -> list[int]:
        """Distinct takes (groups) per layer, soft to loud."""
        g = self.groups()
        return [len({g[t] for t in L.takes}) for L in self.layers]

    def n_takes(self) -> int:
        return len(self.all_takes())

    def level_db(self) -> float:
        """Level of a velocity-96 stroke re REF_LUFS: 0 unless a take would need more transient limiting than it
        is allowed (Prepared.limit_db) to stay under PEAK_STROKE_DB at the highest velocity its layer is played
        at (the next layer's velocity, 127 for the top layer; half the velocity tilt is counted); then lower by
        the excess. Soft layers, played with little gain, do not hold a sound back."""
        if self._level_db is None:
            worst = -200.0
            for i, L in enumerate(self.layers):
                v_hi = min(127.0, (self.layers[i + 1].vel if i + 1 < len(self.layers) else 127.0) + self.spread)
                tilt = 0.5 * max(0.0, self.tilt_db * (v_hi - 96.0) / 96.0)
                worst = max(worst, max(prepare(t).peak_at_ref - prepare(t).limit_db for t in L.takes) + float(vel_db(v_hi)) + tilt)
            self._level_db = float(min(0.0, PEAK_STROKE_DB - worst))
        return self._level_db

    def layer_index(self, vel: float, rng) -> int:
        """Dithered layer choice between the two layers around vel: probability of the upper one = position
        between them (timbre follows velocity smoothly on average, and no two takes are ever mixed)."""
        vs = [L.vel for L in self.layers]
        if vel <= vs[0]:
            return 0
        if vel >= vs[-1]:
            return len(vs) - 1
        i = int(np.searchsorted(vs, vel, side="right") - 1)
        frac = (vel - vs[i]) / (vs[i + 1] - vs[i])
        return i + 1 if rng.random() < frac else i

    def pick(self, vel: float, rng, state: dict) -> Take:
        """A layer (dithered, optionally scattered by +-spread velocities), then a take from another group than
        the one this sound played last (else another take, else another detune of the only take)."""
        if self.spread > 0:
            vel = float(np.clip(vel + rng.uniform(-self.spread, self.spread), 1.0, 127.0))
        li = self.layer_index(vel, rng)
        L = self.layers[li]
        combos = [(r, d) for r in range(len(L.takes)) for d in range(len(self.detune))]
        last = state.get(self.name)
        cand = combos
        if last is not None:
            g = self.groups()
            for rule in (lambda c: g[L.takes[c[0]]] != g[last[0]], lambda c: L.takes[c[0]] != last[0], lambda c: c[1] != last[1]):
                cc = [c for c in combos if rule(c)]
                if cc:
                    cand = cc
                    break
        c = cand[int(rng.integers(len(cand)))]
        state[self.name] = (L.takes[c[0]], c[1])
        state["last_take"] = L.takes[c[0]]
        t = L.takes[c[0]]
        dt = self.detune[c[1]]
        return replace(t, semis=round(t.semis + dt / 100.0, 4)) if dt else t

    def render(self, vel: float, rng, state: dict, color: float = 1.0) -> tuple[np.ndarray, int]:
        t = self.pick(vel, rng, state)
        p = prepare(t)
        jit = rng.uniform(-self.jitter_db, self.jitter_db)
        y = p.audio.astype(np.float64) * (p.norm * 10.0 ** ((self.level_db() + jit) / 20.0))
        # harder = brighter inside a layer too (0 dB at v96)
        y = shelf(y, self.tilt_hz, self.tilt_db * (min(vel, 127.0) - 96.0) / 96.0)
        if self.color_db > 0 and color > 0 and t.kind == "strike":     # where it was struck: another mode mix every
            # time (not for shaken or scraped takes: noise is never the same twice, and their half-rise must not move)
            f = float(np.exp(rng.uniform(np.log(self.color_hz[0]), np.log(self.color_hz[1]))))
            y = signal.sosfilt(biquad("peak", f, 1.2, rng.uniform(-1.0, 1.0) * self.color_db * color, SR), y, axis=0)
        if t.kind == "gesture":                 # the velocity tilt reshapes a slow rise (its highs come up later):
            return y, gesture_attack(y)         # re-find the half-rise
        return y, p.attack


# ============================================================================================ recorded rolls
def _smooth(v: np.ndarray, k: int) -> np.ndarray:
    k = max(1, k)
    return np.convolve(np.pad(v, k, mode="edge"), np.ones(k) / k, mode="same")[k:-k]


@lru_cache(maxsize=256)
def roll_geometry(t: Take, body: tuple | None, level_win: float, level_amount: float):
    """(audio float32, a, b, stop, body_lufs, minima) of a prepared roll take.
    a..b: the steady body used for extension (samples); stop: where the recorded roll stops and its ring begins;
    minima: sample indices of envelope minima inside the body (splice points: a shake keeps its pulse)."""
    y = prepare(t).audio.astype(np.float64)
    w = int(0.01 * SR)
    env = frame_db(y)                                   # 10 ms frames
    es = 10 * np.log10(_smooth(10 ** (env / 10), 15))   # 150 ms smoothing
    n = len(es)
    med = float(np.median(es[n // 8: max(n // 8 + 1, n // 2)]))
    above = np.nonzero(es > med - 6.0)[0]
    stop_f = int(above[-1]) if len(above) else n - 1
    settled = np.nonzero(es[: max(1, stop_f)] > med - 2.5)[0]
    a_f = int(settled[0]) + 15 if len(settled) else 20
    b_f = stop_f - 30
    if body:
        a_f, b_f = int(body[0] * 100), int(body[1] * 100)
    b_f = max(b_f, a_f + 60)
    a, b, stop = a_f * w, min(len(y) - 1, b_f * w), min(len(y) - 1, stop_f * w)
    if level_amount > 0:      # slow leveller: brings the take's opening (a recorded accent, or a quiet start) and
        m = y.mean(axis=1) ** 2   # the player's wander toward the body's own level; the strokes are left alone

        def sm(v, sec):
            k = max(3, int(sec * SR) | 1)
            return signal.oaconvolve(np.pad(v, k, mode="reflect"), np.hanning(k) / np.hanning(k).sum(), mode="same")[k:-k]
        local = sm(m, level_win) + 1e-14
        target = float(np.median(local[a:b]))
        gdb = np.clip(level_amount * 10.0 * np.log10(target / local), -8.0, 6.0)
        wgt = np.zeros(len(y))
        r = int(0.2 * SR)
        if b > 2 * r:
            wgt[:b] = 1.0
            wgt[b - r: b] = raised_cosine(r, False)
        y = y * (10.0 ** (gdb * wgt / 20.0))[:, None]
    _, lk = loudness_curve(y[a:b], 0.4, 0.05)
    # splice points: minima of the 20 ms envelope, at least 40 ms apart
    e = rms_env(y[a:b], 0.02)
    hop = int(0.005 * SR)
    eh = e[::hop]
    k = 8
    mins = [i for i in range(k, len(eh) - k) if eh[i] == eh[i - k: i + k + 1].min()]
    minima = a + np.array(mins, dtype=np.int64) * hop if mins else np.array([a, b], dtype=np.int64)
    out = np.ascontiguousarray(y, dtype=np.float32)
    out.flags.writeable = False
    return out, int(a), int(b), int(stop), float(np.median(lk)), minima


@dataclass
class RollLayer:
    vel: float
    take: Take                    # kind="roll"
    body: tuple | None = None     # (a, b) seconds of the steady part, auto if None


class RecordedRoll:
    """A roll or shake built from recorded takes, one per dynamic layer.
    start    the take's own first stroke, on the event time (prepare() aligns it)
    body     the take, then random runs of its steady part joined at envelope minima with equal-power crossfades
             (never a fixed loop, and a shake's pulse train is never cut in the middle of a pulse)
    dynamics velocity * expr at control rate: level, and the layer nearest the current dynamic (neighbours
             crossfade over layer_xfade seconds when the dynamic crosses their midpoint)
    end      the take's recorded stop and ring-out, crossfaded in at the note-off (ring_tau shortens a ring
             that would not fit in the instrument's tail)."""

    def __init__(self, name: str, layers: list[RollLayer], seg=(0.5, 1.2), xfade: float = 0.05, end_xfade: float = 0.04,
                 max_end: float = 5.0, ring_tau: float = 0.0, ring_hold: float = 0.5, level_win: float = 0.25,
                 level_amount: float = 0.7, layer_xfade: float = 0.3, tilt_db: float = 3.0, tilt_hz: float = 3000.0):
        self.name = name
        self.layers = sorted(layers, key=lambda L: L.vel)
        self.seg, self.xfade, self.end_xfade = seg, xfade, end_xfade
        self.max_end, self.ring_tau, self.ring_hold = max_end, ring_tau, ring_hold
        self.level_win, self.level_amount = level_win, level_amount
        self.layer_xfade = layer_xfade
        self.tilt_db, self.tilt_hz = tilt_db, tilt_hz
        self._level_db = None

    def geom(self, L: RollLayer):
        return roll_geometry(L.take, L.body, self.level_win, self.level_amount)

    def norm(self, L: RollLayer) -> float:
        return 10.0 ** ((REF_LUFS + ROLL_REL_DB - self.geom(L)[4]) / 20.0)

    def level_db(self) -> float:
        """0 unless a take, played at velocity 127, would peak above PEAK_STROKE_DB - 1; then just enough lower."""
        if self._level_db is None:
            worst = -200.0
            for L in self.layers:
                y, a, b, _, _, _ = self.geom(L)
                worst = max(worst, 20 * np.log10(np.abs(y[:b]).max() * self.norm(L) + 1e-12))
            top = float(vel_db(127.0)) + self.tilt_db * 31.0 / 96.0
            self._level_db = float(min(0.0, PEAK_STROKE_DB - 1.0 - (worst + top)))
        return self._level_db

    def texture(self, L: RollLayer, n_need: int, rng) -> np.ndarray:
        y, a, b, stop, _, minima = self.geom(L)
        xf = int(self.xfade * SR)
        fin = np.sqrt(raised_cosine(xf, True))[:, None]
        fout = np.sqrt(raised_cosine(xf, False))[:, None]
        parts = [y[: min(b, n_need + xf)].astype(np.float64)]
        have = len(parts[0])
        last = b
        cuts = minima[(minima >= a + xf) & (minima <= b - xf)]
        if len(cuts) < 2:
            cuts = np.array([a + xf, b - xf], dtype=np.int64)
        while have < n_need:
            want = int(rng.uniform(*self.seg) * SR)
            for _ in range(8):                      # do not re-use the stretch just played
                s = int(cuts[int(rng.integers(len(cuts) - 1))])
                if abs(s - last) > want // 2:
                    break
            later = cuts[cuts >= min(s + want, b - xf)]
            e_ = int(later[0]) if len(later) else int(cuts[-1])
            if e_ - s < 2 * xf:
                s, e_ = int(cuts[0]), int(cuts[-1])
            piece = y[s - xf // 2: e_ + xf // 2].astype(np.float64)
            prev = parts[-1]
            prev[-xf:] = prev[-xf:] * fout + piece[:xf] * fin
            parts.append(piece[xf:].copy())
            have += len(piece) - xf
            last = e_
        return np.concatenate(parts)[:n_need]

    def ending(self, L: RollLayer) -> np.ndarray:
        y, a, b, stop, _, _ = self.geom(L)
        i0 = max(0, stop - int(self.end_xfade * SR))
        seg = y[i0: i0 + int(self.max_end * SR)].astype(np.float64)
        if self.ring_tau > 0:
            tt = np.arange(len(seg)) / SR
            seg *= np.exp(-np.maximum(tt - self.ring_hold, 0.0) / self.ring_tau)[:, None]
        if len(seg) > int(0.1 * SR):
            seg = fade_tail(seg, -38.0, -60.0)
        k = min(len(seg), int(0.03 * SR))
        seg[len(seg) - k:] *= raised_cosine(k, False)[:, None]
        return seg

    def render(self, e: NoteEvent, rng) -> tuple[np.ndarray, int]:
        """(audio at its calibrated level with the velocity gain applied, attack index)."""
        att = prepare(self.layers[0].take).attack
        nD = max(1, int(round(e.duration * SR))) + att
        xe = int(self.end_xfade * SR)
        nb = nD // CTRL + 2
        tb = (np.arange(nb) * CTRL - att) / SR
        dyn = np.clip(np.asarray(e.dynamic_at(np.clip(tb, 0.0, e.duration)), dtype=float), 0.0, 1.0)
        v_eq = np.maximum(127.0 * dyn, 1.0)
        vs = np.array([L.vel for L in self.layers])
        weights = nearest_layer_weights(v_eq, vs, int(self.layer_xfade * SR / CTRL))
        lev = 10.0 ** ((vel_db(v_eq) + self.level_db()) / 20.0)
        ends = [self.ending(L) for L in self.layers]
        out = np.zeros((nD + max(len(en) for en in ends), 2))
        fin = np.sqrt(raised_cosine(xe, True))[:, None]
        fout = np.sqrt(raised_cosine(xe, False))[:, None]
        x_blk = np.arange(nb) * CTRL
        for L, w, en in zip(self.layers, weights, ends):
            if w.max() < 1e-3:
                continue
            g = np.interp(np.arange(nD), x_blk, w * lev * self.norm(L))
            body = self.texture(L, nD, rng) * g[:, None]
            j0 = max(0, nD - xe)
            body[j0:] *= fout[xe - (nD - j0):]
            out[:nD] += body
            en = en * g[-1]
            k = min(xe, len(en))
            en[:k] *= fin[:k]
            mix_into(out, en, nD - xe)
        # brighter when louder: one shelf for the whole roll, set by its loudest moment (0 dB at v96)
        out = shelf(out, self.tilt_hz, self.tilt_db * (float(v_eq.max()) - 96.0) / 96.0)
        return out, strike_attack(out[: att + int(0.25 * SR)])     # the first stroke as it now sounds


def nearest_layer_weights(v: np.ndarray, vs: np.ndarray, k_blocks: int) -> list[np.ndarray]:
    """Roll layer weights: the take nearest the current dynamic plays alone; neighbours crossfade (equal power)
    when the dynamic crosses their midpoint. A held mix of two takes would sound like two players."""
    k = len(vs)
    if k == 1:
        return [np.ones_like(v)]
    idx = np.argmin(np.abs(v[:, None] - vs[None, :]), axis=1)
    onehot = np.zeros((len(v), k))
    onehot[np.arange(len(v)), idx] = 1.0
    if k_blocks > 2:
        h = np.hanning(k_blocks)
        h /= h.sum()
        sm = np.stack([np.convolve(np.pad(onehot[:, j], k_blocks, mode="edge"), h, mode="same")[k_blocks:-k_blocks]
                       for j in range(k)], axis=1)
        onehot = sm / np.maximum(sm.sum(axis=1, keepdims=True), 1e-12)
    return [np.sqrt(onehot[:, j]) for j in range(k)]


# ============================================================================================ stroke rolls
class StrokeRoll:
    """A roll made of single strokes of a OneShot (hand drums: fingers alternating). Strokes sit on a grid of
    1/rate with a little timing and level scatter (the first one exactly on the event), every stroke is a
    different take, and each is damped a little by the next (the finger that lands damps the head)."""

    def __init__(self, shots: OneShot, rate: float = 14.0, jitter_ms: float = 2.5, vscale: float = 0.80,
                 hand_db: float = -1.0, damp: float = 0.10, rel_db: float = ROLL_REL_DB):
        self.shots, self.rate, self.jitter_ms = shots, rate, jitter_ms
        self.vscale, self.hand_db, self.damp, self.rel_db = vscale, hand_db, damp, rel_db
        self._trim = None

    def times(self, D: float, rng) -> np.ndarray:
        n = max(1, int(np.floor(D * self.rate - 0.35)) + 1)
        t = np.arange(n) / self.rate
        j = np.clip(rng.normal(0, self.jitter_ms / 1000.0, n), -2 * self.jitter_ms / 1000.0, 2 * self.jitter_ms / 1000.0)
        j[0] = 0.0
        return np.maximum(t + j, 0.0)

    def _raw(self, e: NoteEvent, rng, state: dict) -> tuple[np.ndarray, int]:
        times = self.times(e.duration, rng)
        strokes = []
        for i, t in enumerate(times):
            d = float(np.clip(e.dynamic_at(t), 0.0, 1.0))
            v = float(np.clip(127.0 * d * self.vscale * (1.0 + rng.normal(0.0, 0.03)), 1.0, 127.0))
            y, att = self.shots.render(v, rng, state, color=0.5)
            if self.damp > 0:
                tt = (np.arange(len(y)) - att) / SR - 1.0 / self.rate
                y = y * np.where(tt < 0, 1.0, np.exp(-np.maximum(tt, 0) / self.damp))[:, None]
            g = 10.0 ** ((float(vel_db(v)) + (self.hand_db if i % 2 else 0.0)) / 20.0)
            strokes.append((y * g, att, t))
        pre = max(att for _, att, _ in strokes[:1]) + 16         # the first stroke's whole lead-in comes before the event
        n = pre + max(int(round(t * SR)) - att + len(y) for y, att, t in strokes)
        out = np.zeros((n, 2))
        for y, att, t in strokes:
            mix_into(out, y, pre + int(round(t * SR)) - att)
        return out, pre

    def trim_db(self) -> float:
        """Level trim so the steady part of a velocity-96 roll sits at REF_LUFS + rel_db + the sound's level:
        measured once on a humanised roll with a fixed seed (deterministic)."""
        if self._trim is None:
            buf, pre = self._raw(NoteEvent(60, 0.0, 4.0, 96, "roll"), np.random.default_rng(4343), {})
            _, lk = loudness_curve(buf[pre + int(0.6 * SR): pre + int(3.6 * SR)], 0.4, 0.05)
            self._trim = float(REF_LUFS + self.rel_db + self.shots.level_db() - np.median(lk))
        return self._trim

    def render(self, e: NoteEvent, rng, state: dict) -> tuple[np.ndarray, int]:
        trim = self.trim_db()
        buf, pre = self._raw(e, rng, state)
        return buf * 10.0 ** (trim / 20.0), pre


# ============================================================================================ bus limiter
def bus_limit(y: np.ndarray, thr_db: float = -1.8, look: float = 0.003, release: float = 0.08) -> tuple[np.ndarray, float]:
    """Safety limiter on the summed output (true peak): acts only where several ff strokes coincide (single
    strokes stay under -3.2 dBFS). Look-ahead gain (min filter, Hann ramp) with an exponential release computed
    in 32-sample blocks. Returns (audio, deepest gain reduction in dB)."""
    thr = 10.0 ** (thr_db / 20.0)
    if np.abs(y).max() <= thr * 0.7:           # more than 3 dB under: no inter-sample peak reaches the threshold
        return y, 0.0
    a = true_abs(y, thr * 0.7)
    if a.max() <= thr:
        return y, 0.0
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    L = int(look * SR)
    g = minimum_filter1d(g, size=2 * L + 1, mode="nearest")
    B = 32
    nb = -(-len(g) // B)
    gb = np.pad(g, (0, nb * B - len(g)), constant_values=1.0).reshape(nb, B).min(axis=1)
    rc = float(np.exp(-B / (release * SR)))
    rel = np.empty(nb)
    cur = 1.0
    first = int(np.argmax(gb < 1.0))
    rel[:first] = 1.0
    for i in range(first, nb):
        r = 1.0 - (1.0 - cur) * rc
        cur = gb[i] if gb[i] < r else r
        rel[i] = cur
    slow = np.interp(np.arange(len(g)), np.arange(nb) * B + B, rel, left=1.0)
    g = np.minimum(g, slow)
    h = np.hanning(L + 1)
    g = np.minimum(signal.oaconvolve(np.pad(g, L, mode="edge"), h / h.sum(), mode="same")[L:-L], g)
    g = minimum_filter1d(g, size=3, mode="nearest")
    return y * g[:, None], float(20 * np.log10(g.min()))


# ============================================================================================ instrument
class KeyedPercussion(Instrument):
    """Key-mapped percussion. Subclasses fill self.sounds {key: OneShot} and self.rolls {key: RecordedRoll |
    StrokeRoll} and define KEYMAP {key: {"name", "arts", "source"}}.

    Articulations: hit (rings out naturally, the duration is ignored), roll (lasts the duration, follows
    velocity * expr, then stops and rings), choke (a hit damped by hand at the event end)."""
    unpitched = True
    family = "percussion"
    KEYMAP: dict = {}
    KEYS: dict = {}               # name -> key, for composing by name
    BUS_LIMIT_DB = -1.8
    CHOKE_S = 0.09
    STROKE_CEIL = 10.0 ** (PEAK_STROKE_DB / 20.0)

    def __init__(self, **options):
        super().__init__(**options)
        self.sounds: dict = {}
        self.rolls: dict = {}
        self.last_gain_reduction_db = 0.0
        self.build()
        arts: dict = {}
        for k, spec in self.KEYMAP.items():
            for a in spec["arts"]:
                lo, hi = arts.get(a, (k, k))
                arts[a] = (min(lo, k), max(hi, k))
        self.ranges = dict(sorted(arts.items(), key=lambda kv: ("hit", "roll", "choke").index(kv[0])))

    def build(self) -> None:
        raise NotImplementedError

    # ---- validation ---------------------------------------------------------------------------------------
    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            k = int(round(e.pitch))
            if abs(e.pitch - k) > 1e-9 or k not in self.KEYMAP:
                out.append(f"{self.id}: key {e.pitch} is not mapped (keys {sorted(self.KEYMAP)}) at t={e.start:.2f}")
            elif e.articulation in self.ranges and e.articulation not in self.KEYMAP[k]["arts"]:
                out.append(f"{self.id}: key {k} ({self.KEYMAP[k]['name']}) has no '{e.articulation}' "
                           f"(has {self.KEYMAP[k]['arts']}) at t={e.start:.2f}")
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["keymap"] = {k: {"name": v["name"], "articulations": list(v["arts"])} for k, v in sorted(self.KEYMAP.items())}
        return d

    # ---- rendering ----------------------------------------------------------------------------------------
    def render_event(self, e: NoteEvent, rng, state: dict) -> tuple[np.ndarray, int]:
        """(buffer, attack index): the buffer is mixed so that its attack sample lands on the event time."""
        key = int(round(e.pitch))
        if e.articulation == "roll":
            r = self.rolls[key]
            y, att = r.render(e, rng, state) if isinstance(r, StrokeRoll) else r.render(e, rng)
            if float(np.abs(y).max()) > self.STROKE_CEIL * 0.75 and float(true_abs(y, self.STROKE_CEIL * 0.7).max()) > self.STROKE_CEIL:
                y = limit_peaks(y, self.STROKE_CEIL)
            return y, att
        y, att = self.sounds[key].render(e.velocity, rng, state)
        y = y * 10.0 ** (float(vel_db(e.velocity)) / 20.0)
        pk = float(np.abs(y).max())
        if pk > self.STROKE_CEIL * 0.75:
            pk = float(true_abs(y, self.STROKE_CEIL * 0.7).max())
        if pk > self.STROKE_CEIL:              # a loud stroke of a high-crest sound: limit its transient (a few ms),
            t = state.get("last_take")         # as far as that take allows; the rest (rare: an unlucky colour) is
            lim = prepare(t).limit_db if t is not None else MAX_LIMIT_DB     # plain gain
            over = 20.0 * np.log10(pk / self.STROKE_CEIL)
            if lim <= 0:
                y = y * (self.STROKE_CEIL / pk)
            else:
                if over > lim + 0.3:
                    y = y * 10.0 ** (-(over - lim) / 20.0)
                y = limit_peaks(y, self.STROKE_CEIL)
        t = state.get("last_take")
        if t is not None:
            # The attack of the stroke exactly as it leaves the instrument (float32, with the velocity tilt, the
            # colour and the limiter): they move the -20 dB mark of a noisy onset by up to 2 ms, and a slow rise can
            # touch its half-way mark twice within 2 ms, where rounding alone decides. A clean strike does not move.
            y32 = y[: att + int(0.6 * SR)].astype(np.float32)
            att = strike_attack(y32) if t.kind == "strike" else gesture_attack(y32)
        if e.articulation == "choke":
            g = att + int(round(e.duration * SR))
            if g < len(y):
                r = min(len(y) - g, int(self.CHOKE_S * SR))
                y = y[: g + r].copy()
                y[g:] *= release_curve(r, 4.0)[:, None]
        return y, att

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        state: dict = {}
        self.last_takes = []                   # per event: the take that was played (None for a roll): for the tests
        for e in notes:
            state["last_take"] = None
            buf, att = self.render_event(e, rng, state)
            self.last_takes.append(None if e.articulation == "roll" else state["last_take"])
            start = int(round(e.start * SR)) - att
            if start < 0:                      # a lead-in that would begin before 0 s: start what is left of it
                cut = -start                   # softly at 0 (never the attack itself: a stroke written at 0 s
                buf = buf[cut:].copy()         # starts on its attack sample)
                k = min(len(buf), int(0.003 * SR), max(0, att - cut))
                if k > 0:
                    buf[:k] *= raised_cosine(k, True)[:, None]
                start = 0
            mix_into(out, buf, start)
        out, self.last_gain_reduction_db = bus_limit(out, self.BUS_LIMIT_DB)
        return out

    # ---- reports ------------------------------------------------------------------------------------------
    def calibration(self) -> dict:
        """Per key: the level rule's result, per take: where its attack was found, loudness and peak."""
        rep = {}
        for k in sorted(self.KEYMAP):
            row = {"name": self.KEYMAP[k]["name"]}
            if k in self.sounds:
                s = self.sounds[k]
                row["hit_level_db"] = round(s.level_db(), 2)
                row["hit_target_lufs"] = round(REF_LUFS + s.level_db(), 2)
                row["distinct_takes_per_layer"] = s.n_distinct()
                row["takes"] = {}
                for L in s.layers:
                    for t in L.takes:
                        p = prepare(t)
                        row["takes"][f"{t.lib}:{t.rel}" + (f" ({t.semis:+.2f} st)" if t.semis else "")] = {
                            "layer_vel": L.vel, "kind": t.kind, **dict(p.info), "lufs_m_max": round(p.lufs, 2),
                            "peak_dbfs": round(p.peak_db, 2), "true_peak_dbtp": round(p.tp_db, 2),
                            "crest_db": round(p.tp_db - p.lufs, 2)}
            if k in self.rolls:
                r = self.rolls[k]
                if isinstance(r, RecordedRoll):
                    row["roll_level_db"] = round(r.level_db(), 2)
                    row["roll_takes"] = {}
                    for L in r.layers:
                        y, a, b, stop, lu, minima = r.geom(L)
                        row["roll_takes"][f"{L.take.lib}:{L.take.rel}" + (f" ({L.take.semis:+.2f} st)" if L.take.semis else "")] = {
                            "layer_vel": L.vel, "body_s": [round(a / SR, 2), round(b / SR, 2)], "stop_s": round(stop / SR, 2),
                            "body_lufs_median": round(lu, 2), "splice_points": int(len(minima))}
                else:
                    row["roll"] = {"strokes_per_s": r.rate, "trim_db": round(r.trim_db(), 2)}
            rep[str(k)] = row
        return rep
