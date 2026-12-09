"""Shared machinery of the drums folder (taiko, bass_drum, snare). Our own code (CC0 like the rest).

Pieces
  Prep / prepare()   one library sample made ready to play: trimmed to its onset (1 ms fade-in pre-roll, so
                     every hit starts on the grid), optional pitch shift (core.resample windowed sinc),
                     filters, an optional extra decay, a natural tail fade (no truncated tails), optional
                     transient limiting (crest factor cap, for headroom). Cached per process.
  measure()          momentary-max loudness and peak of a prepared sample -> per-sample normalisation, so
                     every round robin and every layer plays at exactly the level the velocity curve asks.
  OneShotSet         velocity layers x round robins x detune variants of one stroke type. Layer choice is
                     dithered between the two neighbouring layers (timbre follows velocity smoothly on
                     average, no phasing from mixing two takes); round robins never repeat back to back;
                     small random level, pitch and "strike position" colour changes against machine-gunning.
  SampleRoll         a roll built from recorded roll takes: one take per dynamic layer, equal-power layer
                     crossfades following velocity * expr (crescendo = timbre + level), extended beyond the
                     take by random-length, random-position segments with equal-power crossfades (no fixed
                     loop -> no loop pulse), ended by the take's own recorded stop (or a recorded release).
  StrokeRoll         a roll built from single strokes (taiko): alternating hands, grid-locked strokes with a
                     little timing / level scatter, each stroke a full OneShotSet hit.
  KeyedDrum          Instrument base: key map validation, event dispatch, and a safety bus limiter (-1.8 dBFS,
                     look-ahead, acts only where several ff strokes coincide; single strokes are calibrated
                     below -3 dBFS).
  spike_scan/declick a sensitive HF spike detector and a band-limited repair for ticks inside sample decays.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from scipy import signal
from scipy.ndimage import minimum_filter1d

from core import SR
from core.analysis import loudness_curve, lufs_momentary_max
from core.dsp import biquad, mix_into, raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument
from core.paths import library
from core.resample import resample
from core.samples import load_sample

REF_LUFS = -20.0          # CONTRACT 5: velocity-96 hit, momentary-max loudness
CTRL = 64                 # control-rate block (samples) for roll dynamics


# ============================================================================================ velocity
def vel_db(v: float | np.ndarray, g_lo: float = 1.6, g_hi: float = 1.2) -> np.ndarray:
    """Level (dB) of a stroke at velocity v relative to velocity 96. Power law on v/96: exponent g_lo below
    96 (v30 = -16 dB, v64 = -5.6 dB), a gentler g_hi above (v127 = +2.9 dB) to keep ff peaks under -3 dBFS."""
    v = np.maximum(np.asarray(v, dtype=float), 1.0)
    r = 20.0 * np.log10(v / 96.0)
    return np.where(v <= 96.0, g_lo * r, g_hi * r)


# ============================================================================================ prepare
@dataclass(frozen=True)
class Prep:
    lib: str                      # "vsco2ce" | "vcsl"
    rel: str                      # path inside the library
    semis: float = 0.0            # pitch shift (resampling: duration scales too, like a real smaller drum)
    hp: float = 0.0               # high-pass (Hz), 0 = off
    hp_order: int = 2
    lp: float = 0.0               # low-pass (Hz), 0 = off
    hold: float = -1.0            # extra decay starts this many s after the onset (< 0: off)
    tau: float = 0.0              # extra decay time constant (s): tightens a ringing drum
    max_len: float = 6.0          # s, hard cap (the tail fade always ends by then)
    fade_db: tuple = (-42.0, -64.0)   # tail fade from/to (dB re the envelope peak)
    max_crest: float = 0.0        # cap of peak - momentary-max loudness (dB); 0 = off
    pre_ms: float = 1.0           # pre-roll kept before the onset (raised-cosine fade-in)
    onset_db: float = -30.0       # onset = first sample above peak + onset_db (after filtering)
    trim_tail: bool = True        # False for roll takes: keep the whole take (only a 30 ms end fade)
    gain_db: float = 0.0          # static trim before normalisation (used for release takes)

    @property
    def path(self):
        return library(self.lib) / self.rel


def onset_index(x: np.ndarray, rel_db: float = -32.0) -> int:
    m = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    thr = m.max() * 10.0 ** (rel_db / 20.0)
    return int(np.argmax(m > thr))


def frame_db(x: np.ndarray, hop: float = 0.01) -> np.ndarray:
    m = x.mean(axis=1) if x.ndim == 2 else x
    w = max(1, int(hop * SR))
    nf = len(m) // w
    if nf == 0:
        return np.array([-200.0])
    return 10.0 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)


def fade_tail(y: np.ndarray, start_db: float, end_db: float, min_fade: float = 0.06) -> np.ndarray:
    """Fade the natural decay out between the points where the 10 ms envelope first falls start_db and
    end_db below its peak (exponential-shaped curve landing exactly on 0), then cut. A take that never gets
    that quiet (cut off in the source file) is faded over its last 30 % instead: no truncated tail."""
    env = frame_db(y)
    w = int(0.01 * SR)
    ip = int(np.argmax(env))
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
    out = y[:b].copy()
    if b > a:
        out[a:b] *= release_curve(b - a, 3.0)[:, None]
    return out


def limit_peaks(y: np.ndarray, thr: float, look: float = 0.002) -> np.ndarray:
    """Transparent-ish transient limiter: per-sample gain min(1, thr/|x|), spread over +-look (min filter)
    and smoothed with a 1.5 ms Hann window. Touches only the first few ms of a stroke."""
    a = np.abs(y).max(axis=1)
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    L = int(look * SR)
    g = minimum_filter1d(g, size=2 * L + 1, mode="nearest")
    h = np.hanning(max(3, int(0.0015 * SR)))
    g = np.convolve(np.pad(g, len(h), mode="edge"), h / h.sum(), mode="same")[len(h):-len(h)]
    return y * g[:, None]


def spike_scan(x: np.ndarray, threshold_db: float = 15.0, floor_db: float = -70.0, hf_hz: float = 3000.0,
               sr: int = SR) -> list[tuple[float, float]]:
    """Copy of the ORIGINAL core.analysis.find_clicks (1 ms frames vs the MEDIAN of +-25 ms). The lead later
    made the core version compare with the loudest neighbour (fewer false alarms on bright tones); that
    version misses a pair of ticks 12 ms apart (each hides the other), which is exactly what the giant drum's
    p_1 take has. The drums folder keeps this more sensitive detector for the declicker and its own tests."""
    from scipy.ndimage import median_filter
    m = x.mean(axis=1) if x.ndim == 2 else x
    h = signal.sosfilt(signal.butter(4, hf_hz, "high", fs=sr, output="sos"), np.asarray(m, dtype=np.float64))
    w = int(0.001 * sr)
    nf = len(h) // w
    if nf < 60:
        return []
    fr = (h[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20
    med = median_filter(fr, size=51, mode="nearest")
    ex = 10 * np.log10(fr / (med + 1e-20))
    lvl = 10 * np.log10(fr)
    out, last = [], -10
    for i in np.nonzero((ex > threshold_db) & (lvl > floor_db))[0]:
        if i - last > 5:
            out.append((i * w / sr, float(ex[i])))
        last = i
    return out


def declick(y: np.ndarray, t_min: float = 0.02, threshold_db: float = 15.0) -> tuple[np.ndarray, int]:
    """Remove isolated HF spikes after the attack (a recording tick or stick rattle in a take): above
    2 kHz, inside +-3 ms of each spike found by spike_scan, the band is turned down to the median level of
    the surrounding 30 ms (smooth Hann-shaped gain). Returns (audio, spikes fixed)."""
    cl = [c for c in spike_scan(y, threshold_db=threshold_db, floor_db=-90.0) if c[0] > t_min]
    if not cl:
        return y, 0
    sos = signal.butter(4, 2000.0, "low", fs=SR, output="sos")
    lf = signal.sosfiltfilt(sos, y, axis=0)
    hf = y - lf
    e = (hf ** 2).mean(axis=1)
    w1 = int(0.001 * SR)
    for t, _ in cl:
        c = int(t * SR) + w1 // 2
        a, b = max(0, c - 3 * w1), min(len(y), c + 3 * w1)
        lo, hi = max(0, c - 30 * w1), min(len(y), c + 30 * w1)
        fr = e[lo: hi][: (hi - lo) // w1 * w1].reshape(-1, w1).mean(axis=1)
        ref = float(np.median(fr)) + 1e-20
        cur = float(e[a:b].max()) + 1e-20
        g = min(1.0, np.sqrt(ref / cur))
        hf[a:b] *= (1.0 - (1.0 - g) * np.hanning(b - a))[:, None]
    return lf + hf, len(cl)


@lru_cache(maxsize=4096)
def prepare(p: Prep) -> np.ndarray:
    """Pitch-shift and filter the whole take, then trim it to its onset (measured on the filtered signal, so
    a high-passed soft stroke still starts on the grid), keep pre_ms of pre-roll under a raised-cosine
    fade-in, apply the optional extra decay, the tail fade and the crest cap."""
    x = np.asarray(load_sample(p.path), dtype=np.float64)
    step = 2.0 ** (p.semis / 12.0)
    if abs(step - 1.0) > 1e-12:
        x = resample(x, step).astype(np.float64)
    if p.hp:
        x = signal.sosfilt(signal.butter(p.hp_order, p.hp, "high", fs=SR, output="sos"), x, axis=0)
    if p.lp:
        x = signal.sosfilt(signal.butter(2, p.lp, "low", fs=SR, output="sos"), x, axis=0)
    pre = int(round(p.pre_ms * 1e-3 * SR))
    on = onset_index(x, p.onset_db)
    if on < pre:
        x = np.concatenate([np.zeros((pre - on, 2)), x])
        on = pre
    y = x[on - pre:].copy()
    if p.max_len:
        y = y[: int(p.max_len * SR)]
    if pre > 0:
        y[:pre] *= raised_cosine(pre, True)[:, None]
    if p.hold >= 0 and p.tau > 0:
        t = np.arange(len(y)) / SR - pre / SR
        y *= np.where(t < p.hold, 1.0, np.exp(-(t - p.hold) / p.tau))[:, None]
    if p.trim_tail:
        y = fade_tail(y, p.fade_db[0], p.fade_db[1])
    else:
        k = min(len(y), int(0.03 * SR))
        y[len(y) - k:] *= raised_cosine(k, False)[:, None]
    if p.trim_tail:      # one-shots: repair ticks in the decay (rolls are full of legitimate transients)
        y, _ = declick(y)
    if p.max_crest > 0:
        lu = lufs_momentary_max(y)
        thr = 10.0 ** ((lu + p.max_crest) / 20.0)
        if np.abs(y).max() > thr:
            y = limit_peaks(y, thr)
    if p.gain_db:
        y *= 10.0 ** (p.gain_db / 20.0)
    y = np.ascontiguousarray(y, dtype=np.float32)
    y.flags.writeable = False
    return y


@lru_cache(maxsize=4096)
def measure(p: Prep) -> tuple[float, float]:
    """(momentary-max LUFS, peak dBFS) of the prepared sample."""
    y = prepare(p)
    return lufs_momentary_max(y), float(20 * np.log10(np.abs(y).max() + 1e-12))


def norm_gain(p: Prep) -> float:
    return 10.0 ** ((REF_LUFS - measure(p)[0]) / 20.0)


@lru_cache(maxsize=4096)
def attack_db(p: Prep, win: float = 0.06) -> float:
    """Energy (dB) of the first `win` s of the prepared sample after loudness normalisation: what makes one
    stroke of a fast roll sound louder than its neighbours (the 400 ms loudness window sees several)."""
    y = prepare(p)[: int(win * SR)].astype(np.float64) * norm_gain(p)
    return float(10.0 * np.log10(np.mean(y ** 2) + 1e-20))


def shelf(y: np.ndarray, f0: float, gain_db: float, kind: str = "highshelf", q: float = 0.7) -> np.ndarray:
    if abs(gain_db) < 0.05:
        return y
    return signal.sosfilt(biquad(kind, f0, q, gain_db, SR), y, axis=0)


# ============================================================================================ one-shots
@dataclass
class Layer:
    vel: float                    # velocity this layer represents
    preps: tuple                  # round robins (Prep, ...)
    groups: tuple | None = None   # source group per round robin (takes that are near-identical share one)

    def group(self, i: int):
        return self.groups[i] if self.groups else i


class OneShotSet:
    """Velocity layers x round robins x detune variants of one stroke type, normalised to REF_LUFS."""

    def __init__(self, name: str, layers: list[Layer], detune=(-9.0, -3.0, 3.0, 9.0), gain_jitter_db: float = 0.25,
                 tilt_db: float = 2.0, tilt_hz: float = 2500.0, color_db: float = 0.8, spread: float = 0.0):
        self.name = name
        self.spread = spread          # velocity scatter (+-) before the layer choice: borrows neighbour layers
        self.layers = sorted(layers, key=lambda L: L.vel)
        self.detune = tuple(detune)
        self.gain_jitter_db = gain_jitter_db
        self.tilt_db = tilt_db
        self.tilt_hz = tilt_hz
        self.color_db = color_db

    def all_preps(self) -> list[Prep]:
        return [p for L in self.layers for p in L.preps]

    def layer_index(self, vel: float, rng, sharp: float = 1.0) -> int:
        """Dithered layer choice between the two layers around vel: probability of the upper one = position
        between them (sharp > 1 narrows the random zone to the midpoint: steadier timbre inside a roll)."""
        vs = [L.vel for L in self.layers]
        if vel <= vs[0]:
            return 0
        if vel >= vs[-1]:
            return len(vs) - 1
        i = int(np.searchsorted(vs, vel, side="right") - 1)
        frac = (vel - vs[i]) / (vs[i + 1] - vs[i])
        frac = float(np.clip((frac - 0.5) * sharp + 0.5, 0.0, 1.0))
        return i + 1 if rng.random() < frac else i

    def pick(self, vel: float, rng, state: dict, sharp: float = 1.0, detune_scale: float = 1.0) -> Prep:
        """Layer (dithered, optionally scattered by +-spread), then a round robin from a different source
        group than this set's previous stroke (else a different take, else a different detune)."""
        if self.spread > 0 and sharp <= 1.0:
            vel = float(np.clip(vel + rng.uniform(-self.spread, self.spread), 1.0, 127.0))
        li = self.layer_index(vel, rng, sharp)
        L = self.layers[li]
        combos = [(r, d) for r in range(len(L.preps)) for d in range(len(self.detune))]
        last = state.get(self.name)
        cand = combos
        if last is not None:
            lp, ld = last
            for rule in (lambda c: (li, L.group(c[0])) != lp.get("group"), lambda c: L.preps[c[0]] != lp.get("prep"),
                         lambda c: c[1] != ld):
                cc = [c for c in combos if rule(c)]
                if cc:
                    cand = cc
                    break
        c = cand[int(rng.integers(len(cand)))]
        state[self.name] = ({"group": (li, L.group(c[0])), "prep": L.preps[c[0]]}, c[1])
        p = L.preps[c[0]]
        dt = round(self.detune[c[1]] * detune_scale, 1)
        return replace(p, semis=p.semis + dt / 100.0) if dt else p

    def attack_ref(self) -> float:
        if not hasattr(self, "_attack_ref"):
            self._attack_ref = float(np.median([attack_db(p) for p in self.all_preps()]))
        return self._attack_ref

    def render(self, vel: float, rng, state: dict, color: bool = True, sharp: float = 1.0,
               attack_norm: bool = False, detune_scale: float = 1.0) -> np.ndarray:
        """One stroke at REF_LUFS-normalised level (velocity gain NOT applied), float64 (n, 2).
        attack_norm: level the stroke by its first 60 ms instead of its 400 ms loudness (for fast rolls)."""
        p = self.pick(vel, rng, state, sharp, detune_scale)
        jit = rng.uniform(-self.gain_jitter_db, self.gain_jitter_db)
        if attack_norm:
            jit += self.attack_ref() - attack_db(p)
        y = prepare(p).astype(np.float64) * (norm_gain(p) * 10.0 ** (jit / 20.0))
        # velocity brightness inside a layer (harder = brighter), 0 dB at v96
        y = shelf(y, self.tilt_hz, self.tilt_db * (min(vel, 127.0) - 96.0) / 96.0)
        if color and self.color_db > 0:    # strike position: a slightly different mode mix every stroke
            f = float(np.exp(rng.uniform(np.log(500.0), np.log(3000.0))))
            c = self.color_db * (color if isinstance(color, float) else 1.0)
            y = signal.sosfilt(biquad("peak", f, 1.2, rng.uniform(-c, c), SR), y, axis=0)
        return y


# ============================================================================================ sample rolls
@dataclass
class RollLayer:
    vel: float
    prep: Prep                    # the roll take (trim_tail=False)
    stop: float | None = None     # s in the prepared take where the recorded roll stops (natural ending)
    rel: Prep | None = None       # separate release take (starts where the roll stops)
    body: tuple | None = None     # (a, b) s of the steady part used for extension; auto if None


def _smooth_db(x: np.ndarray, win: float = 0.05) -> np.ndarray:
    e = frame_db(x, 0.01)
    k = max(1, int(win / 0.01))
    p = 10 ** (e / 10)
    p = np.convolve(p, np.ones(k) / k, mode="same")
    return 10 * np.log10(p + 1e-20)


@lru_cache(maxsize=256)
def roll_geometry(p: Prep, natural_stop: bool) -> tuple[float, float, float, float | None, float]:
    """(start, body_a, body_b, stop, body_lufs) of a prepared roll take.
    start: where the take has settled after its opening accent (first point after the opening maximum whose
    100 ms-smoothed envelope is within 1.5 dB of the body median) - rolls start at the written dynamic.
    stop: for a take with a recorded ending, where it stops rolling (last point within 5 dB of the median)."""
    y = prepare(p)
    env = _smooth_db(y, 0.1)
    n = len(env)
    med = float(np.median(env[50: max(51, n // 2)]))
    i_max = int(np.argmax(env[:100]))
    cand = np.nonzero(env[i_max:] <= med + 1.5)[0]
    start = (i_max + int(cand[0])) * 0.01 if len(cand) else 0.3
    stop = None
    if natural_stop:
        above = np.nonzero(env > med - 5.0)[0]
        stop = float(above[-1] * 0.01)
        b = stop - 0.3
    else:
        b = len(y) / SR - 0.25
    a = start
    _, lk = loudness_curve(y[int(a * SR): int(b * SR)], 0.4, 0.05)
    return start, a, b, stop, float(np.median(lk))


class SampleRoll:
    """See the module docstring. level_db: steady roll loudness (median momentary) relative to REF_LUFS at
    equal velocity (before the instrument's calibration trim). start_shot: an optional single stroke that
    articulates the first note of the roll (start_db relative to a hit at the roll's opening dynamic)."""

    def __init__(self, name: str, layers: list[RollLayer], seg=(0.45, 1.1), xfade: float = 0.07,
                 end_xfade: float = 0.04, level_db: float = -1.0, max_end: float = 1.4,
                 start_shot: "OneShotSet | None" = None, start_db: float = -6.0, start_fade: float = 0.003,
                 level_out: float = 0.0, level_win: float = 0.25, layer_xfade: float = 0.3):
        self.name = name
        self.layer_xfade = layer_xfade
        self.level_out = level_out
        self.level_win = level_win
        self.layers = sorted(layers, key=lambda L: L.vel)
        self.seg = seg
        self.xfade = xfade
        self.end_xfade = end_xfade
        self.level_db = level_db
        self.max_end = max_end
        self.start_shot = start_shot
        self.start_db = start_db
        self.start_fade = start_fade

    def take(self, L: RollLayer) -> np.ndarray:
        """The prepared take, slow-levelled if self.level_out > 0 (see leveled_take)."""
        if self.level_out <= 0:
            return prepare(L.prep)
        start, a, b, stop, _ = roll_geometry(L.prep, L.rel is None)
        return leveled_take(L.prep, self.level_out, start, stop if stop is not None else b, self.level_win)

    def geometry(self, L: RollLayer):
        start, a, b, stop, lu = roll_geometry(L.prep, L.rel is None)
        if L.body:
            a, b = L.body
        return start, a, b, (L.stop if L.stop is not None else stop), lu

    def norm(self, L: RollLayer) -> float:
        return 10.0 ** ((REF_LUFS - self.geometry(L)[4]) / 20.0)

    def texture(self, L: RollLayer, n_need: int, rng) -> np.ndarray:
        """n_need samples of roll: from the settled start point on through the take's body, then random-length
        segments from random positions of the body joined by equal-power crossfades (never a fixed loop)."""
        x = self.take(L)
        start, a, b, stop, _ = self.geometry(L)
        i0, ia, ib = int(start * SR), int(a * SR), int(b * SR)
        xf = int(self.xfade * SR)
        fin = np.sqrt(raised_cosine(xf, True))[:, None]
        fout = np.sqrt(raised_cosine(xf, False))[:, None]
        parts = [x[i0: min(ib, i0 + n_need + xf)].astype(np.float64)]
        have = len(parts[0])
        last_s = ib
        while have < n_need:
            Ls = min(int(rng.uniform(*self.seg) * SR), ib - ia - 1)
            for _ in range(8):     # do not re-use the stretch just played
                s = int(rng.integers(ia, ib - Ls))
                if abs(s - last_s) > Ls // 2:
                    break
            piece = x[s: s + Ls].astype(np.float64)
            prev = parts[-1]
            prev[-xf:] = prev[-xf:] * fout + piece[:xf] * fin
            parts.append(piece[xf:].copy())
            have += Ls - xf
            last_s = s + Ls
        out = np.concatenate(parts)[:n_need]
        k = min(len(out), int(self.start_fade * SR))
        out[:k] *= raised_cosine(k, True)[:, None]
        return out

    def ending(self, L: RollLayer) -> np.ndarray:
        """The roll's release at the take's recorded level (normalised later like the body). Natural: from
        end_xfade before the recorded stop, faded to silence within max_end. Separate release take: the whole
        take (it starts where the roll stops)."""
        if L.rel is not None:
            return prepare(L.rel).astype(np.float64)
        x = self.take(L)
        stop = self.geometry(L)[3]
        i0 = max(0, int(stop * SR) - int(self.end_xfade * SR))
        seg = x[i0: i0 + int(self.max_end * SR)].astype(np.float64)
        seg = fade_tail(seg, -40.0, -62.0)
        k = min(len(seg), int(0.05 * SR))
        seg[len(seg) - k:] *= raised_cosine(k, False)[:, None]
        return seg

    def render(self, e: NoteEvent, rng, gain_db_fn, state: dict | None = None) -> np.ndarray:
        D = e.duration
        nD = max(1, int(round(D * SR)))
        xe = int(self.end_xfade * SR)
        nb = nD // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        dyn = np.clip(np.asarray(e.dynamic_at(np.minimum(tb, D)), dtype=float), 0.0, 1.0)
        v_eq = np.maximum(127.0 * dyn, 1.0)
        vs = np.array([L.vel for L in self.layers])
        weights = _nearest_layer_weights(v_eq, vs, int(self.layer_xfade * SR / CTRL))
        lev = 10.0 ** ((gain_db_fn(v_eq) + self.level_db) / 20.0)
        ends = [self.ending(L) for L in self.layers]
        out = np.zeros((nD + max(len(en) for en in ends), 2))
        fin = np.sqrt(raised_cosine(xe, True))[:, None]
        fout = np.sqrt(raised_cosine(xe, False))[:, None]
        for L, w, en in zip(self.layers, weights, ends):
            if w.max() < 1e-3:
                continue
            g = np.interp(np.arange(nD), tb * SR, w * lev * self.norm(L))
            body = self.texture(L, nD, rng) * g[:, None]
            j0 = max(0, nD - xe)
            body[j0:] *= fout[xe - (nD - j0):]
            out[:nD] += body
            en = en * g[-1]
            k = min(xe, len(en))
            en[:k] *= fin[:k]
            mix_into(out, en, nD - xe)
        if self.start_shot is not None:
            v0 = float(v_eq[0])
            y = self.start_shot.render(v0, rng, state if state is not None else {})
            mix_into(out, y * 10.0 ** ((float(gain_db_fn(v0)) + self.start_db) / 20.0), 0)
        return out


@lru_cache(maxsize=64)
def leveled_take(p: Prep, amount: float, t0: float, t1: float, win: float = 0.25, trend: float = 4.0) -> np.ndarray:
    """Even out slow level wander of a recorded roll (player dynamics, two-head beating of a bass drum) the
    way a slow compressor would: gain = (4 s trend power / 0.25 s power) ** (amount / 2), clipped to +-6 dB,
    applied between t0 and t1 (faded in/out over 0.2 s). Stroke-rate detail (> ~4 Hz) is untouched."""
    y = prepare(p).astype(np.float64)
    m = y.mean(axis=1) ** 2
    def smooth(v, sec):
        k = max(3, int(sec * SR) | 1)
        return signal.oaconvolve(v, np.hanning(k) / np.hanning(k).sum(), mode="same")
    ps, pt = smooth(m, win) + 1e-14, smooth(m, trend) + 1e-14
    gdb = np.clip(amount * 10.0 * np.log10(pt / ps), -6.0, 6.0)
    w = np.zeros(len(y))
    i0, i1 = int(t0 * SR), min(len(y), int(t1 * SR))
    r = int(0.2 * SR)
    if i1 - i0 > 2 * r:
        w[i0:i1] = 1.0
        w[i0: i0 + r] = raised_cosine(r, True)
        w[i1 - r: i1] = raised_cosine(r, False)
    g = 10.0 ** (gdb * w / 20.0)
    out = np.ascontiguousarray((y * g[:, None]).astype(np.float32))
    out.flags.writeable = False
    return out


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


def bus_limit(y: np.ndarray, thr_db: float = -1.8, look: float = 0.003, release: float = 0.08) -> tuple[np.ndarray, float]:
    """Safety peak limiter on an instrument's summed output: acts only where several strokes coincide at ff
    (single strokes are calibrated below -3 dBFS). Look-ahead (min filter + Hann ramp, so the gain is a
    smooth curve) and exponential release. Returns (audio, deepest gain reduction in dB)."""
    a = np.abs(y).max(axis=1)
    thr = 10.0 ** (thr_db / 20.0)
    if a.max() <= thr:
        return y, 0.0
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    L = int(look * SR)
    g = minimum_filter1d(g, size=2 * L + 1, mode="nearest")
    h = np.hanning(L + 1)
    g = signal.oaconvolve(np.pad(g, L, mode="edge"), h / h.sum(), mode="same")[L:-L]   # edge-padded ramp
    g = np.minimum(g, 1.0)
    g = _release_follow(np.ascontiguousarray(g), float(np.exp(-1.0 / (release * SR))))
    return y * g[:, None], float(20 * np.log10(g.min()))


def cap_crest(y: np.ndarray, cap_db: float) -> np.ndarray:
    """Limit the peak to (momentary-max loudness + cap_db) of the stroke itself (headroom at ff)."""
    lu = lufs_momentary_max(y)
    thr = 10.0 ** ((lu + cap_db) / 20.0)
    return limit_peaks(y, thr) if np.abs(y).max() > thr else y


def _nearest_layer_weights(v: np.ndarray, vs: np.ndarray, k_blocks: int) -> list[np.ndarray]:
    """Roll layer weights: the take nearest the current dynamic plays alone; when the dynamic crosses the
    midpoint between two takes they crossfade (equal power) over ~k_blocks control blocks. Holding a 50/50
    mix of two takes would sound like two drummers rolling at slightly different rates: their strokes drift
    in and out of phase and the roll 'flams' at the rate difference (measured: slow wander 0.6/1.3 dB alone,
    2.2 dB mixed, snares-off takes)."""
    k = len(vs)
    if k == 1:
        return [np.ones_like(v)]
    idx = np.argmin(np.abs(v[:, None] - vs[None, :]), axis=1)
    onehot = np.zeros((len(v), k))
    onehot[np.arange(len(v)), idx] = 1.0
    if k_blocks > 2:
        h = np.hanning(k_blocks)
        h /= h.sum()
        pad = k_blocks
        sm = np.stack([np.convolve(np.pad(onehot[:, j], pad, mode="edge"), h, mode="same")[pad:-pad]
                       for j in range(k)], axis=1)
        onehot = sm / np.maximum(sm.sum(axis=1, keepdims=True), 1e-12)
    return [np.sqrt(onehot[:, j]) for j in range(k)]


# ============================================================================================ stroke rolls
def stroke_times(D: float, rate: float, rng, jitter_ms: float = 3.0) -> np.ndarray:
    """Grid-locked strokes (k / rate) with Gaussian scatter (clipped at 2 sigma); first stroke exactly at 0."""
    n = max(1, int(np.floor(D * rate - 0.35)) + 1)
    t = np.arange(n) / rate
    j = np.clip(rng.normal(0, jitter_ms / 1000.0, n), -2 * jitter_ms / 1000.0, 2 * jitter_ms / 1000.0)
    j[0] = 0.0
    return np.maximum(t + j, 0.0)


def pan_gains(pan: float) -> tuple[float, float]:
    th = (np.clip(pan, -1, 1) + 1.0) * np.pi / 4.0
    return float(np.cos(th) * np.sqrt(2.0)), float(np.sin(th) * np.sqrt(2.0))


# ============================================================================================ instrument
class KeyedDrum(Instrument):
    """Key-mapped percussion. Subclasses define KEYMAP {key: {"name": str, "arts": [..]}} and
    render_event(e, rng, state) -> (buffer (n, 2), offset_samples)."""
    unpitched = True
    family = "percussion"
    KEYMAP: dict = {}

    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            k = int(round(e.pitch))
            if abs(e.pitch - k) > 1e-9 or k not in self.KEYMAP:
                out.append(f"{self.id}: key {e.pitch} is not mapped (keys {sorted(self.KEYMAP)}) at t={e.start:.2f}")
            elif e.articulation not in self.KEYMAP[k]["arts"]:
                out.append(f"{self.id}: key {k} ({self.KEYMAP[k]['name']}) has no '{e.articulation}' "
                           f"(has {self.KEYMAP[k]['arts']}) at t={e.start:.2f}")
        return out

    BUS_LIMIT_DB = -1.8

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        state: dict = {}
        for e in notes:
            buf, off = self.render_event(e, rng, state)
            mix_into(out, buf, int(round(e.start * SR)) + off)
        out, self.last_gain_reduction_db = bus_limit(out, self.BUS_LIMIT_DB)
        return out

    def render_event(self, e: NoteEvent, rng, state: dict):
        raise NotImplementedError
