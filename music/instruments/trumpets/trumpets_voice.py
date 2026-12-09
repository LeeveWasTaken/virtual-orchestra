"""One brass player, note by note: the engine behind the one-player ids (trumpets_solo.py).

It knows nothing about a particular instrument. A `Colour` is one set of sustained recordings (an open horn, a
horn with one mute) with what the calibration measured; a `VoiceSpec` holds the playing constants; `Voice` renders.

How a note is made
  recording     ONE sustained recording per note (never two mixed: two takes of one pitch beat). It is prepared
                once (`prepare`): trimmed to its onset, read along its measured pitch curve so that every stretch
                of it sounds exactly at its key, levelled after the attack (the player's own swell and sag are
                taken out; an overshooting soft attack is capped), balanced between the channels, brought to one
                loudness, and given a PHASE CLOCK: the unwrapped phase of its fundamental, sample by sample.
  time          The reader has two heads and may JUMP in the recording by whole cycles of the fundamental (the
                phase clock says where), crossfading one head into the other. Three things are jumps:
                  * a firm attack: these recordings bloom for 60 to 450 ms; a tongued note does it in 15 to
                    30 ms. The bloom is played faster, cycle-synchronously (the same trajectory of level and
                    brightness, no gain is applied to a signal that is not there yet);
                  * a loop, for a note that outlasts the recording;
                  * nothing else: pitch (detune, drift, vibrato, slur glides) is the reading RATE.
  timbre        Dynamics change the spectrum, not the level alone. The target spectrum at a dynamic d and pitch
                p is a model:  O(d, p)[k] + M(k f0) + keep * R(d, p)[k]
                  O  the open instrument recorded at three dynamics on every semitone (harmonic levels, smoothed
                     over neighbouring semitones, interpolated in dB between the dynamics),
                  M  the mute as a linear filter (one curve per mute, fitted on all its recordings; 0 if open),
                  R  what each recording has beyond that model, interpolated between the recordings.
                The recording is moved onto the target by a zero-phase FIR whose gain is given at its partials:
                gain[k] = target(d, p)[k] - levels(recording)[k]. A recording played at its own key and dynamic
                gets (1 - keep) of its deviation from the model removed and nothing else. A transposed recording
                gets its partials put where the mute's resonances are at the new pitch. A dynamic the recordings
                do not have is the nearest recording plus the open instrument's measured change.
                A dynamic that moves inside a note (expr) blends FIR outputs of the same recording at dynamics
                0.1 apart: all zero-phase, so they add in phase.
  level         The FIR is normalised to keep the K-weighted loudness of the partials; then the level curve of
                the spec and a measured trim per pitch and dynamic (closed loop: render, measure, correct) set
                the loudness. Loudness therefore follows the curve at every semitone.
  slur          The old note glides to the new pitch and the new recording enters past its attack, with its
                fundamental in phase with the old one (phase clocks), over a short crossfade.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import uniform_filter1d

from core import SR
from core.analysis import _kweight
from core.dsp import raised_cosine, release_curve, smooth_noise
from core.resample import _RES, _TABLE, _ZC
from core.samples import load_sample
from core.theory import midi_to_hz

CTRL = 64                  # control-rate block (samples)
PREROLL = 0.003            # s kept before the measured onset
REF_LK = -26.0             # K-weighted loudness every prepared recording's body is brought to
K_MAX = 64
F_TOP = 15000.0
GAIN_LIMIT = (-48.0, 15.0)  # dB, per-partial gain of the timbre FIR
LIFT_TOP = (7000.0, 11000.0)  # Hz: lifts fade out over this band (cuts do not)
NODE_STEP = 0.1            # dynamics this far apart are blended when the dynamic moves inside a note
DEV_STEP = 0.005           # s, step of the level-deviation curve kept with a prepared recording
ATT_STEP = 0.005           # s, step of the attack-level curve kept with a timbre filter
ATT_FULL, ATT_FADE = 0.15, 0.30   # s after the bloom: the attack leveller acts fully, then fades out over this long
ATT_CUT, ATT_LIFT = 10.0, 6.0     # dB it may take off / add
TRACK_WIN, TRACK_STEP = 0.2, 0.05 # s: every partial's level along a prepared recording (window, step)
BODY_MAX = 6.0                    # dB the body leveller may take off or add


# ------------------------------------------------------------------------------------------------ reader
@njit(cache=True, fastmath=True)
def _read(x, pos, rate, w, table, zc, res):
    """Windowed-sinc read of x (n, 2) at positions pos with local step `rate` (the kernel widens where the step
    is above 1, so pitching up never aliases). Samples whose weight w is 0 are skipped (left 0). A copy of
    core.resample._core with a position array and an explicit step, so a head may jump while it is silent."""
    n = x.shape[0]
    m = len(pos)
    out = np.zeros((m, 2), dtype=np.float64)
    for i in range(m):
        if w[i] == 0.0:
            continue
        p = pos[i]
        step = rate[i]
        cutoff = 1.0 if step <= 1.0 else 1.0 / step
        half = zc / cutoff
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        a0 = 0.0
        a1 = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * cutoff)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            fr = fi - i0
            ww = table[i0] + (table[i0 + 1] - table[i0]) * fr
            a0 += ww * x[j, 0]
            a1 += ww * x[j, 1]
        out[i, 0] = a0 * cutoff * w[i]
        out[i, 1] = a1 * cutoff * w[i]
    return out


def read(x: np.ndarray, pos: np.ndarray, rate: np.ndarray, w: np.ndarray) -> np.ndarray:
    return _read(x, np.ascontiguousarray(pos, dtype=np.float64), np.ascontiguousarray(rate, dtype=np.float64),
                 np.ascontiguousarray(w, dtype=np.float64), _TABLE, _ZC, _RES)


# ------------------------------------------------------------------------------------------------ recordings
@dataclass(eq=False)
class Take:
    path: Path
    key: int                 # the note the recording plays
    layer: str
    s: float                 # effort: where it sits on the open instrument's dynamic scale (0..1)
    onset: float
    hold_end: float
    bloom: float             # s from the onset until the level is within 2 dB of the held level
    cents: float
    pitch_curve: tuple       # ((t from file start, cents), ...)
    lr_corr: float
    balance_db: float
    rel: np.ndarray          # harmonic levels, dB re the sum of the trusted ones
    valid: np.ndarray
    lk: float
    idx: int = 0
    res: np.ndarray = field(default_factory=lambda: np.zeros(K_MAX))   # deviation from the model (set by Colour)


@dataclass(eq=False)
class Prepared:
    x: np.ndarray            # (n, 2) float32: flattened in pitch and level, normalised
    dphi: np.ndarray         # float32: phase of the fundamental in cycles minus f_key * t
    f_key: float
    t5: int                  # samples from the start until the level is within 5 dB of the held level
    loop_b: int
    loop_len: int            # samples (whole cycles); 0 = must not loop
    loop_corr: float
    end: int                 # last usable sample (the held part ends)
    dev: np.ndarray = None   # float32, every DEV_STEP s: dB the recording was above its held level (the leveller
    #                          took it out of the LEVEL; the player takes it out of the TIMBRE)
    track: np.ndarray = None  # float32 (frames, partials): power of every partial every TRACK_STEP s (both channels)

    def dev_at(self, q):
        """dB above the held level at sample position(s) q (0 during the bloom)."""
        return np.interp(np.asarray(q, dtype=float) / SR, np.arange(len(self.dev)) * DEV_STEP + 0.010, self.dev)

    def phase(self, q):
        """Fundamental phase (cycles) at fractional sample position(s) q."""
        q = np.asarray(q, dtype=float)
        i = np.clip(q, 0, len(self.dphi) - 1.001)
        i0 = np.floor(i).astype(int)
        fr = i - i0
        return self.f_key * q / SR + self.dphi[i0] * (1 - fr) + self.dphi[i0 + 1] * fr

    def jump(self, q: float, want: float) -> float:
        """A jump of about `want` samples from position q that lands a whole number of cycles away."""
        T = SR / self.f_key
        m = np.round(want / T)
        if m == 0:
            return 0.0
        j = m * T
        for _ in range(2):
            err = float(self.phase(q + j) - self.phase(q)) - m
            j -= err * T
        return float(j)


@dataclass
class PrepCfg:
    """How recordings are prepared (one per Colour)."""
    side_floor: float = 0.5          # channels less correlated than this are narrowed to it
    cut_max: float = 12.0            # dB the leveller may take off (overshooting attacks, swells)
    lift_max: float = 6.0            # dB it may add (sagging notes)
    hp_ratio: float = 0.6            # zero-phase high-pass at this share of the fundamental


@lru_cache(maxsize=72)
def _prepare(take: Take, cfg_key: tuple) -> Prepared:
    cfg = PrepCfg(*cfg_key)
    x = load_sample(take.path).astype(np.float64)
    s0 = max(0, int(round((take.onset - PREROLL) * SR)))
    x = x[s0:]
    f_key = midi_to_hz(take.key)
    # ---- channels: equal power, and no wider than the correlation floor (a narrowing mixer seat would otherwise
    #      take a different amount from every recording)
    if abs(take.balance_db) > 0.05:
        g = 10 ** (np.clip(take.balance_db, -8, 8) / 40.0)
        x = x * np.array([g, 1.0 / g])[None, :]
    if take.lr_corr < cfg.side_floor:
        mid, side = 0.5 * (x[:, 0] + x[:, 1]), 0.5 * (x[:, 0] - x[:, 1])
        pm, ps = float(np.mean(mid ** 2)), float(np.mean(side ** 2)) + 1e-20
        r = cfg.side_floor
        g = np.sqrt(min(1.0, pm * (1 - r) / (ps * (1 + r))))
        x = np.stack([mid + g * side, mid - g * side], axis=1)
    # ---- pitch: read along the measured curve, so every stretch sounds at the key
    pc = np.asarray(take.pitch_curve, dtype=float)
    tt = np.arange(len(x)) / SR + s0 / SR
    c = np.interp(tt, pc[:, 0], pc[:, 1])
    step = 2.0 ** (-c / 1200.0)
    pos = np.concatenate([[0.0], np.cumsum(step[:-1])])
    n_ok = int(np.searchsorted(pos, len(x) - 40))
    x = read(x, pos[:n_ok], step[:n_ok], np.ones(n_ok))
    def new_time(t_file: float) -> float:            # file time -> time in the flattened recording
        return float(np.searchsorted(pos, (t_file - s0 / SR) * SR)) / SR
    hold_end = new_time(take.hold_end)
    # ---- rumble and DC below the fundamental
    x = signal.sosfiltfilt(signal.butter(4, cfg.hp_ratio * f_key, "high", fs=SR, output="sos"), x, axis=0)
    # ---- level: the held part is made level (0.15 s smoothing: these recordings wander by 2 dB twice a second);
    #      an attack that overshoots is capped
    m = x.mean(axis=1)
    w20, h5 = int(0.02 * SR), int(0.005 * SR)
    cs = np.concatenate([[0.0], np.cumsum(m ** 2)])
    st = np.arange(0, max(1, len(m) - w20), h5)
    env = 10 * np.log10((cs[st + w20] - cs[st]) / w20 + 1e-20)
    te = st / SR + 0.010
    body = (te > PREROLL + 0.4) & (te < hold_end - 0.2)
    steady = float(np.median(env[body])) if body.sum() > 8 else float(np.median(env))
    fast = uniform_filter1d(env, 7, mode="nearest")                    # 35 ms
    # the bloom ends when the level has come within 5 dB of the held level FOR GOOD (some attacks reach it, sag for
    # 100 ms and only then arrive): the last such moment in the first half second
    below = np.nonzero((fast < steady - 5.0) & (te < PREROLL + 0.5))[0]
    t5 = float(te[min(below[-1] + 1, len(te) - 1)]) if len(below) else PREROLL + 0.004
    t5 = float(np.clip(t5, PREROLL + 0.004, PREROLL + 0.45))
    i5 = int(np.searchsorted(te, t5))
    held = env.copy()
    held[:i5] = fast[min(i5, len(fast) - 1)]                           # the slow envelope must not see the bloom
    slow = uniform_filter1d(held, 31, mode="nearest")                  # 0.15 s: what moves faster is the tone's own life
    # after the bloom: follow the fast envelope where it is ABOVE the held level (accent), the slow one otherwise
    dev = np.where(fast > steady + 1.0, np.maximum(fast, slow), slow) - steady
    gdb = np.clip(-dev, -cfg.cut_max, cfg.lift_max)
    ramp = np.clip((te - t5) / 0.03, 0.0, 1.0)                         # nothing is lifted during the bloom ...
    gdb = np.where(gdb > 0, gdb * ramp, gdb * np.clip((te - PREROLL) / 0.02, 0.0, 1.0))   # ... but it may be cut
    gdb = uniform_filter1d(gdb, 5, mode="nearest")
    last = int(np.searchsorted(te, hold_end - 0.15))
    if 0 < last < len(gdb):
        gdb[last:] = gdb[last - 1]
    g = 10 ** (np.interp(np.arange(len(x)) / SR, te, gdb) / 20.0)
    x = x * g[:, None]
    dev_keep = (-gdb).astype(np.float32)          # what was taken out (lifts are negative), 0 during the bloom
    # ---- one loudness for all recordings
    b0 = int((PREROLL + max(0.35, take.bloom + 0.10)) * SR)
    b1 = int(max(b0 / SR + 0.5, min(hold_end - 0.15, b0 / SR + 2.6)) * SR)
    kw = _kweight(x[b0:b1])
    lk = -0.691 + 10 * np.log10(np.mean((kw ** 2).sum(axis=1)) + 1e-20)
    x = x * 10 ** ((REF_LK - lk) / 20.0)
    # ---- phase clock of the fundamental
    bp = signal.butter(2, [0.7 * f_key, 1.4 * f_key], "band", fs=SR, output="sos")
    an = signal.hilbert(signal.sosfiltfilt(bp, x.mean(axis=1)))
    phi = np.unwrap(np.angle(an)) / (2 * np.pi)
    dphi = (phi - f_key * np.arange(len(phi)) / SR).astype(np.float32)
    # ---- every partial's level along the recording (the pitch is flat now: partial k sits at k * f_key). A timbre
    #      filter changes the balance of the partials, and where a recording's upper partials come and go its
    #      loudness THROUGH the filter moves although its level does not: the player levels that (Voice.note)
    w, hop, nfft = int(TRACK_WIN * SR), int(TRACK_STEP * SR), 16384
    K = int(min(K_MAX, F_TOP // f_key))
    df = SR / nfft
    lo_b = np.maximum(1, np.floor(np.arange(1, K + 1) * f_key * 0.97 / df).astype(int))
    hi_b = np.ceil(np.arange(1, K + 1) * f_key * 1.03 / df).astype(int) + 1
    starts = np.arange(0, max(1, len(x) - w), hop)
    track = np.zeros((len(starts), K_MAX), dtype=np.float32)
    hw = np.hanning(w)
    for fi, a in enumerate(starts):
        S = (np.abs(np.fft.rfft(x[a:a + w] * hw[:, None], nfft, axis=0)) ** 2).sum(axis=1)
        track[fi, :K] = [S[lo_b[k]:hi_b[k]].max() for k in range(K)]
    prep = Prepared(x=x.astype(np.float32), dphi=dphi, f_key=f_key, t5=int(t5 * SR), loop_b=0, loop_len=0,
                    loop_corr=0.0, end=int((hold_end - 0.05) * SR), dev=dev_keep, track=track)
    # ---- loop: from 0.25 s before the end of the held part back to after the bloom, whole cycles
    b = int((hold_end - 0.25) * SR)
    a = int((max(t5 + 0.30, PREROLL + 0.55)) * SR)
    if b - a >= int(0.7 * SR):
        j = prep.jump(float(b), float(a - b))
        xf = int(0.03 * SR)
        mm = x.mean(axis=1)
        qa = int(round(b + j))
        s1, s2 = mm[qa - xf: qa + xf], mm[b - xf: b + xf]
        prep.loop_b, prep.loop_len = b, int(round(-j))
        prep.loop_corr = float(np.dot(s1, s2) / (np.linalg.norm(s1) * np.linalg.norm(s2) + 1e-12))
    return prep


# ------------------------------------------------------------------------------------------------ model
class OpenModel:
    """O(s, pitch): harmonic levels of the open instrument at effort s (dB re the harmonic sum, K_MAX long), from
    the calibration's table. Between the recorded dynamics the levels are interpolated in dB; below the softest
    and above the loudest they continue the neighbouring slope (EXT_LO, EXT_HI of it)."""
    EXT_LO, EXT_HI = 1.0, 0.6

    def __init__(self, d: dict):
        self.s = np.asarray(d["layers"], dtype=float)
        self.lo, self.hi = int(d["lo"]), int(d["hi"])
        self.tab = np.asarray(d["tab"], dtype=float)
        self.lk = np.asarray(d["lk"], dtype=float)

    def _row(self, li: int, pitch: float) -> np.ndarray:
        x = float(np.clip(pitch, self.lo, self.hi)) - self.lo
        i = int(min(np.floor(x), self.tab.shape[1] - 2))
        f = x - i
        return self.tab[li, i] * (1 - f) + self.tab[li, i + 1] * f

    def db_per_d(self, pitch: float) -> float:
        """How many dB louder the open instrument was recorded per unit of dynamic at this pitch (softest to
        loudest layer, smoothed over +-3 semitones): what a level difference means in dynamic."""
        x = int(round(float(np.clip(pitch, self.lo, self.hi)))) - self.lo
        a, b = max(0, x - 3), min(self.lk.shape[1], x + 4)
        return float(max(12.0, np.mean(self.lk[-1, a:b] - self.lk[0, a:b]) / (self.s[-1] - self.s[0])))

    def levels(self, s: float, pitch: float) -> np.ndarray:
        s = float(np.clip(s, 0.0, 1.0))
        S = self.s
        if s <= S[0]:
            a, b = self._row(0, pitch), self._row(1, pitch)
            out = a + self.EXT_LO * (s - S[0]) / (S[1] - S[0]) * (b - a)
        elif s >= S[-1]:
            a, b = self._row(len(S) - 2, pitch), self._row(len(S) - 1, pitch)
            out = b + self.EXT_HI * (s - S[-1]) / (S[-1] - S[-2]) * (b - a)
        else:
            i = int(np.searchsorted(S, s, side="right") - 1)
            f = (s - S[i]) / (S[i + 1] - S[i])
            out = self._row(i, pitch) * (1 - f) + self._row(i + 1, pitch) * f
        out = np.maximum(out, -120.0)
        return out - 10 * np.log10(np.sum(10 ** (out / 10)))


_KW_SOS = None


def kweight_db(f: np.ndarray) -> np.ndarray:
    global _KW_SOS
    if _KW_SOS is None:
        from core.dsp import biquad
        _KW_SOS = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])
    _, h = signal.sosfreqz(_KW_SOS, worN=np.maximum(np.asarray(f, dtype=float), 1.0), fs=SR)
    return 20 * np.log10(np.abs(h) + 1e-12)


class Colour:
    """One set of sustained recordings and its timbre model."""

    def __init__(self, name: str, lib: Path, takes: list[dict], model: dict, transfer: dict | None = None,
                 keep: float = 0.5, prep: PrepCfg | None = None, layer_s: dict | None = None,
                 max_shift: float = 3.0, dev_scale: float = 1.0):
        self.name = name
        self.model = OpenModel(model)
        self.keep = float(keep)
        self.dev_scale = float(dev_scale)       # how much of a level deviation inside a recording is timbre too
        self.prep_key = tuple(vars(prep or PrepCfg()).values())
        self.max_shift = float(max_shift)
        if transfer:
            self.tg = np.log2(np.asarray(transfer["grid_hz"], dtype=float))
            self.tm = np.asarray(transfer["transfer_db"], dtype=float)
        else:
            self.tg, self.tm = None, None
        self.takes: list[Take] = []
        for i, t in enumerate(takes):
            lev = np.asarray(t["harm"], dtype=float)
            valid = np.array([ch == "1" for ch in t["valid"]], dtype=bool)
            rel = lev - 10 * np.log10(np.sum(10 ** (lev[valid] / 10)) + 1e-30)
            s = float(t["s"]) if "s" in t else float(layer_s[t["layer"]])
            self.takes.append(Take(path=lib / t["file"], key=int(t["key"]), layer=t["layer"], s=s, onset=t["onset"],
                                   hold_end=t["hold_end"], bloom=t["bloom"], cents=t["cents"],
                                   pitch_curve=tuple(map(tuple, t["pitch_curve"])), lr_corr=t["lr_corr"],
                                   balance_db=t["balance_db"], rel=rel, valid=valid, lk=t["lk"], idx=i))
        self.roots = sorted({t.key for t in self.takes})
        self.by_root = {r: sorted([t for t in self.takes if t.key == r], key=lambda t: t.s) for r in self.roots}
        for t in self.takes:                      # what the recording has beyond the model, its mean removed
            e = t.rel - self.base(t.s, t.key)
            use = t.valid & (t.rel > t.rel[t.valid].max() - 50.0)
            t.res = np.where(use, e - e[use].mean(), 0.0)

    # ---- the model
    def transfer(self, f: np.ndarray) -> np.ndarray:
        if self.tg is None:
            return np.zeros(len(f))
        return np.interp(np.log2(np.clip(f, 2 ** self.tg[0], 2 ** self.tg[-1])), self.tg, self.tm)

    def base(self, d: float, pitch: float) -> np.ndarray:
        """O(d, p)[k] + M(k f0): the model without the recordings' own deviations."""
        k = np.arange(1, K_MAX + 1)
        return self.model.levels(d, pitch) + self.transfer(k * midi_to_hz(pitch))

    def _res_root(self, root: int, d: float) -> np.ndarray:
        ts = self.by_root[root]
        if len(ts) == 1 or d <= ts[0].s:
            return ts[0].res
        if d >= ts[-1].s:
            return ts[-1].res
        ss = [t.s for t in ts]
        i = int(np.searchsorted(ss, d, side="right") - 1)
        f = (d - ss[i]) / (ss[i + 1] - ss[i])
        return ts[i].res * (1 - f) + ts[i + 1].res * f

    def residual(self, d: float, pitch: float) -> np.ndarray:
        """R(d, p): the recordings' deviations from the model, interpolated between the recordings."""
        rs = self.roots
        lo = max([r for r in rs if r <= pitch], default=None)
        hi = min([r for r in rs if r >= pitch], default=None)
        if lo is None:
            return self._res_root(hi, d)
        if hi is None or hi == lo:
            return self._res_root(lo, d)
        f = (pitch - lo) / (hi - lo)
        return self._res_root(lo, d) * (1 - f) + self._res_root(hi, d) * f

    def target(self, d: float, pitch: float) -> np.ndarray:
        return self.base(d, pitch) + self.keep * self.residual(d, pitch)

    # ---- choosing a recording
    def pool(self, pitch: float) -> list[int]:
        """Roots that may play this pitch: the nearest, then others within max_shift, nearest first."""
        rs = sorted(self.roots, key=lambda r: (abs(r - pitch), r))
        return [rs[0]] + [r for r in rs[1:] if abs(r - pitch) <= self.max_shift]

    SWITCH = 0.35     # between two recorded dynamics the louder recording plays from this share of the way up

    def roots_for(self, pitch: float, spread: int = 1) -> list[int]:
        """The roots a note of this pitch alternates between (round robin): the nearest and those no more than
        `spread` semitones further away, three at most."""
        pool = self.pool(pitch)
        return [r for r in pool if abs(r - pitch) <= abs(pool[0] - pitch) + spread + 1e-9][:3]

    def choose(self, pitch: float, d_peak: float, variant: int = 0, spread: int = 1) -> Take:
        """The recording for a note. Root: `variant` picks among roots_for(); a root that was not recorded as loud
        as the note gives way to a neighbour that was (one semitone of transposition weighs like 0.05 of missing
        dynamic). Dynamic: between two recordings the louder one plays from SWITCH of the way up (a bright
        recording is cut rather than a dark one lifted far)."""
        near = self.roots_for(pitch, spread)
        root = near[variant % len(near)]
        top = self.by_root[root][-1].s
        if top < d_peak - 0.12:
            best = min(self.pool(pitch), key=lambda r: (0.05 * abs(r - pitch) + max(0.0, d_peak - self.by_root[r][-1].s),
                                                        abs(r - pitch), r))
            if self.by_root[best][-1].s > top + 0.1 and self._by_dynamic(best, d_peak).s > top:
                root = best
        return self._by_dynamic(root, d_peak)

    def _by_dynamic(self, root: int, d_peak: float) -> Take:
        ts = self.by_root[root]
        for lo_t, hi_t in zip(ts, ts[1:]):
            if d_peak < lo_t.s + self.SWITCH * (hi_t.s - lo_t.s):
                return lo_t
        return ts[-1]

    def usable(self, pitch: float, variants=(0,), spread: int = 1) -> dict:
        """{recording index: (lowest, highest note dynamic at which `choose` returns it)} for this pitch."""
        out: dict = {}
        for v in variants:
            for d in np.arange(0.0, 1.0001, 0.01):
                t = self.choose(pitch, float(d), v, spread)
                lo, hi = out.get(t.idx, (9.0, -9.0))
                out[t.idx] = (min(lo, float(d)), max(hi, float(d)))
        return out

    def prepared(self, take: Take) -> Prepared:
        return _prepare(take, self.prep_key)

    # ---- the timbre filter
    def gains(self, take: Take, pitch: float, d: float) -> np.ndarray:
        """dB per partial that move `take`, played at `pitch`, onto the target at dynamic d."""
        g = self.target(d, pitch) - (self.base(take.s, take.key) + take.res)
        k_top = int(min(K_MAX, F_TOP // midi_to_hz(pitch)))
        kk = np.arange(K_MAX)
        ok = take.valid & (kk < k_top)
        if ok.sum() >= 2:      # partials lost in the recording's floor take their neighbours' gain, never a lift
            gi = np.interp(kk, kk[ok], g[ok])
            g = np.where(ok, g, np.minimum(gi, 3.0))
        # above LIFT_TOP the recordings are mostly breath and hiss: a partial may be cut there, not lifted
        f = (kk + 1) * midi_to_hz(pitch)
        taper = np.clip((LIFT_TOP[1] - f) / (LIFT_TOP[1] - LIFT_TOP[0]), 0.0, 1.0)
        g = np.where(g > 0, g * taper, g)
        return np.clip(g, *GAIN_LIMIT)

    def fir(self, take: Take, pitch: float, d: float) -> tuple:
        """(filter, K-weighted amplitudes of the partials after it, level of the attack through it, loudness of the
        body through it): see _fir."""
        return _fir(self, take.idx, round(float(pitch), 2), round(float(d), 3))


@lru_cache(maxsize=2048)
def _fir(col: Colour, take_idx: int, pitch: float, d: float) -> tuple:
    """Zero-phase FIR (odd length, centred) with the gains at the partials of `pitch`, linear in dB between them,
    scaled so that the K-weighted loudness of the recording's partials does not change. Also returns the
    K-weighted amplitudes of the partials after the filter (their squares sum to the same value for every dynamic
    of one recording and pitch): a blend of two filters' outputs is quieter than either, by an amount these give.
    And the level of the recording's attack through this filter, every ATT_STEP of source time, and the loudness
    of its body through it, every TRACK_STEP (see below)."""
    take = col.takes[take_idx]
    f0 = midi_to_hz(pitch)
    k_top = int(min(K_MAX, F_TOP // f0))
    g = col.gains(take, pitch, d)[:k_top]
    fk = np.arange(1, k_top + 1) * f0
    nfft = 8192
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    D = np.interp(fr, fk, g)                                # flat below the fundamental and above the last partial
    h = np.fft.irfft(10 ** (D / 20.0), nfft)
    L = 2049 if f0 < 330.0 else 1025
    h = np.roll(h, L // 2)[:L] * np.hanning(L + 2)[1:-1]
    # the response the truncated filter really has at the partials -> loudness of the partials before and after
    H = np.abs(np.fft.rfft(np.roll(np.concatenate([h, np.zeros(nfft - L)]), -(L // 2))))
    ga = 20 * np.log10(np.interp(fk, fr, H) + 1e-12)
    a = take.rel[:k_top]
    fr_key = np.arange(1, k_top + 1) * midi_to_hz(take.key)
    before = np.sum(10 ** ((a + kweight_db(fr_key)) / 10))
    pw = 10 ** ((a + ga + kweight_db(fk)) / 10)
    after = np.sum(pw)
    amp = np.zeros(K_MAX)
    amp[:k_top] = np.sqrt(pw * before / after)
    h = h * np.sqrt(before / after)
    # ---- what this filter does to the LEVEL of the recording's first moments. A recording's attack is brighter than
    # its body; a filter that lifts the upper partials by 10 dB makes that attack several dB louder than the body
    # (measured: +6 to +8 dB on low muted notes at ff). So: the recording is played at this pitch
    # through this filter, and its K-weighted level (30 ms) over the first moments is kept, in dB re its held part.
    P = col.prepared(take)
    rate = 2.0 ** ((pitch - take.key) / 12.0)
    span = P.t5 + int((ATT_FULL + ATT_FADE + 0.35) * SR)
    n_out = int(min(P.end, span) / rate)
    z = _kweight(apply_fir(read(P.x, np.arange(n_out) * rate, np.full(n_out, rate), np.ones(n_out)), h))
    lev = 10 * np.log10(uniform_filter1d((z * z).sum(axis=1), max(8, int(0.03 * SR)), mode="nearest") + 1e-20)
    t_src = np.arange(0, int(n_out * rate), int(ATT_STEP * SR))                 # source samples
    lv = lev[np.minimum((t_src / rate).astype(int), n_out - 1)]
    held = t_src >= P.t5 + (ATT_FULL + ATT_FADE) * SR
    ref = float(np.median(lv[held])) if held.sum() >= 8 else float(np.median(lv[len(lv) // 2:]))
    # ---- and to the loudness of its BODY: the partials' tracks through this filter (gain and K-weighting at the
    #      partials of this pitch), every TRACK_STEP, in dB re the median of the held part
    wk = 10 ** ((ga + kweight_db(fk)) / 10)
    lb = 10 * np.log10(P.track[:, :k_top] @ wk + 1e-30)
    tc = np.arange(len(lb)) * TRACK_STEP * SR + 0.5 * TRACK_WIN * SR
    sel = (tc >= P.t5 + 0.25 * SR) & (tc <= P.end - 0.1 * SR)
    body = lb - (float(np.median(lb[sel])) if sel.sum() >= 4 else float(np.median(lb)))
    return h, amp, (lv - ref).astype(np.float32), body.astype(np.float32)


def apply_fir(y: np.ndarray, h: np.ndarray) -> np.ndarray:
    return signal.oaconvolve(y, h[:, None], mode="same", axes=0)


def _allpass(fc: float, q: float) -> np.ndarray:
    """Second-order all-pass (RBJ) as an SOS row: unit gain, the phase turns by 360 degrees around fc."""
    w0 = 2 * np.pi * fc / SR
    al, c = np.sin(w0) / (2 * q), np.cos(w0)
    return np.array([[(1 - al) / (1 + al), -2 * c / (1 + al), 1.0, 1.0, -2 * c / (1 + al), (1 - al) / (1 + al)]])


# ------------------------------------------------------------------------------------------------ playing
@dataclass
class VoiceSpec:
    level_d: tuple = (0.0, 0.236, 0.5, 0.756, 0.945, 1.0)       # dynamic d = velocity / 127 * expr ...
    level_db: tuple = (-27.0, -17.4, -8.3, 0.0, 3.1, 3.7)       # ... -> loudness re velocity 96 (dB)
    ref_db: float = 6.0             # gain that puts velocity 96 at the reference level (set by the calibration)
    t5_firm: float = 0.014          # s: a tongued attack is within 5 dB of its level this soon ...
    t5_soft: float = 0.060          # ... and the softest attack this late
    t5_stac: float = 0.011
    firm_d: tuple = (0.30, 0.62)    # the attack firms up between these dynamics ...
    firm_len: tuple = (0.16, 0.40)  # ... and for notes shorter than this (fully firm below the first)
    release: float = 0.16
    release_shape: float = 4.5
    stac_fill: float = 0.65         # a staccato sounds this share of its written length ...
    stac_min: float = 0.060         # ... at least this long, at most stac_max, then stops in stac_release
    stac_max: float = 1.0
    stac_release: float = 0.045
    stac_bright: float = 0.05       # a tongued short note is this much brighter (in d) than a held one
    marc_acc_db: float = 4.0        # marcato: accent over the body, held marc_hold, decaying with marc_tau
    marc_hold: float = 0.05
    marc_tau: float = 0.12
    marc_body_db: float = -1.5
    marc_bright: float = 0.10       # ... and brighter at the attack (in d), same decay
    slur_xf: float = 0.024          # s, crossfade of a slur
    dev_max: float = 0.2            # most that the recording's own level deviation may shift the timbre (in d)
    att_soft: float = 0.020         # s the softest attack fades in (on top of 2 ms)
    tongue_jit: float = 0.18        # the attack's length varies by this share from note to note
    timbre_jit: float = 0.012       # ... and the colour by this much dynamic
    rotator: tuple = ()             # all-pass sections (Hz, Q) that spread the phases of a dry recording
    slur_law: float = 1.0           # its shape: 1 = linear (the two notes add in phase), 0.5 = equal power
    slur_glide: float = 0.030       # s, the old note's glide to the new pitch before it
    slur_skip: float = 0.05         # s past the bloom where a slurred note enters its recording
    drift_cents: float = 1.2        # slow wander of the pitch (+-)
    breath_db: float = 0.4          # slow wander of the level (+-)
    vib_cents: float = 20.0         # vibrato depth at params.vibrato = 1 (+-)
    vib_rate: float = 5.3
    vib_delay: float = 0.25
    vib_ramp: float = 0.35
    vib_am_db: float = 0.5
    rr_spread: int = 1              # repeated notes alternate between recordings this many semitones away
    seats: tuple = (0.0,)           # pan of each desk (one per simultaneous note)
    lag: tuple = (0.0,)             # s, each desk's lateness
    detune: tuple = (0.0,)          # cents, each desk


class Voice:
    """Renders the notes of one instrument made of `desks` single players (one per simultaneous note)."""

    def __init__(self, spec: VoiceSpec, trims: dict | None = None):
        self.spec = spec
        self.trims = trims or {}      # {trim key: {pitch: {recording index: [[d, ...], [dB, ...]]}}}
        self.rot = np.concatenate([_allpass(f, q) for f, q in spec.rotator]) if spec.rotator else None

    # ---- small curves
    def level_db(self, d):
        return np.interp(d, self.spec.level_d, self.spec.level_db)

    def trim(self, key: str, pitch: float, take: Take, d) -> np.ndarray:
        """Measured level correction (dB) for this recording at this pitch, along the dynamic d."""
        row = self.trims.get(key, {}).get(str(int(round(pitch))), {}).get(str(take.idx))
        if not row:
            return np.zeros(np.shape(d))
        return np.interp(d, row[0], row[1])

    def firm(self, d0: float, dur: float, art: str) -> float:
        if art in ("staccato", "marcato"):
            return 1.0
        sp = self.spec
        a = np.clip((d0 - sp.firm_d[0]) / (sp.firm_d[1] - sp.firm_d[0]), 0.0, 1.0)
        b = np.clip((sp.firm_len[1] - dur) / (sp.firm_len[1] - sp.firm_len[0]), 0.0, 1.0)
        x = float(max(a, b))
        return x * x * (3 - 2 * x)

    # ---- one note
    def note(self, col: Colour, e, d: np.ndarray, *, t_on: float, gate: float, rel: float, art: str, variant: int,
             seed: int, cents0: float, connected: dict | None, followed: dict | None, vib: tuple, db: float,
             trim_key: str, desk: int = 0, take: Take | None = None) -> tuple[np.ndarray, int, dict]:
        """Render one note. d: the dynamic per control block over gate + rel. connected: {"phase": cycles of the
        old note's fundamental at the junction, "n": the junction in samples from t_on} for a slurred note.
        followed: {"n": junction (samples from t_on), "interval": semitones to the next note}. Returns (audio,
        start sample, {"phase": the fundamental's phase at the junction, if followed})."""
        sp = self.spec
        n = int(np.ceil((gate + rel) * SR))
        gate_s = int(round(gate * SR))
        nb = len(d)
        tb = np.arange(nb) * CTRL / SR
        idx = np.arange(n)
        # ---- recording
        if take is None:
            take = col.choose(e.pitch, float(d.max()), variant, sp.rr_spread)
        P = col.prepared(take)
        T = SR / P.f_key
        # ---- pitch path (cents re the note)
        cents = np.full(nb, cents0)
        cents += sp.drift_cents * smooth_noise(nb, 0.7 * CTRL, np.random.default_rng(seed), sr=SR)
        v_depth, v_rate, v_delay = vib
        vsig = np.zeros(nb)
        if v_depth > 0 and art != "staccato":
            ramp = np.ones(nb) if connected else np.clip((tb - v_delay) / sp.vib_ramp, 0.0, 1.0)
            vsig = v_depth * ramp * np.sin(2 * np.pi * v_rate * (t_on + tb))        # phase runs on through a slur
            cents += sp.vib_cents * vsig
        if followed:                       # glide to the next pitch, done before the crossfade begins
            t1 = followed["n"] / SR - 0.5 * sp.slur_xf
            x = np.clip((tb - (t1 - sp.slur_glide)) / sp.slur_glide, 0.0, 1.0)
            cents += 100.0 * followed["interval"] * x * x * (3 - 2 * x)
        cents_s = np.interp(idx, np.arange(nb) * CTRL, cents)
        rate = 2.0 ** ((e.pitch - take.key) / 12.0 + cents_s / 1200.0)
        B = np.concatenate([[0.0], np.cumsum(rate[:-1])])
        # ---- where the reading starts and where it jumps
        pre = int(PREROLL * SR)
        jumps = []                         # (output sample, crossfade samples, offset after the jump)
        firm = self.firm(float(d[0]), e.duration, art)
        tj = np.random.default_rng(seed + 2).uniform(-1.0, 1.0, 2)      # this note's tongue and colour
        if connected:
            q0 = float(P.t5 + sp.slur_skip * SR)
            nj = int(np.clip(connected["n"], 0, n - 1))
            dph = (connected["phase"] - float(P.phase(q0 + B[nj]))) % 1.0
            off = q0 + dph * T
        else:
            off = 0.0
            t5_nat = P.t5 / SR - PREROLL
            want = sp.t5_stac if art == "staccato" else min(t5_nat, sp.t5_soft) * (1 - firm) + sp.t5_firm * firm
            want *= 1.0 + sp.tongue_jit * tj[0]                     # no two tongues are alike
            keep_s = 0.006                                          # the first 6 ms are played as recorded
            if t5_nat > want + 0.004 and t5_nat > keep_s + 0.004:
                a = pre + int(keep_s * SR)                          # output sample where the fast reading begins
                out_len = max(want - keep_s, 0.004) * SR            # output samples in which the bloom must pass
                g = max(int(round(T / float(rate[0]))), int(0.003 * SR))        # one jump per cycle (at least 3 ms)
                nj = max(1, int(round(out_len / g)))
                g = int(max(8, round(out_len / nj)))
                src0 = float(B[min(a, n - 1)])
                for j in range(1, nj + 1):
                    nn = a + j * g
                    if nn >= n - 8:
                        break
                    ideal = src0 + (P.t5 - src0) * j / nj           # source position the bloom should have reached
                    cur = off + B[nn]
                    jmp = P.jump(cur, ideal - cur)
                    if jmp > 0:
                        off += jmp
                        jumps.append((nn - g // 2, g, off))
        # loops: whenever the reading would pass the end of the held part
        if P.loop_len > 0:
            xf = int(0.05 * SR)
            start_off = jumps[-1][2] if jumps else off
            cur_off = start_off
            first = jumps[-1][0] + jumps[-1][1] if jumps else 0
            while True:
                over = np.nonzero(cur_off + B[first:] > P.loop_b)[0]
                if not len(over):
                    break
                nn = first + int(over[0])
                if nn + xf >= n:
                    break
                cur_off -= P.loop_len
                jumps.append((nn - xf // 2, xf, cur_off))
                first = nn + xf
        off0 = off if connected else 0.0
        y = self._read_jumps(P, B, rate, off0, jumps, n)
        if P.loop_len == 0:                 # a recording that cannot loop simply ends: fade before its end
            pos_end = off0 + B + (jumps[-1][2] - off0 if jumps else 0.0)
            late = np.nonzero(pos_end > P.end - 0.04 * SR)[0]
            if len(late):
                y[late[0]:] *= np.clip(1.0 - (np.arange(n - late[0]) / (0.04 * SR)), 0.0, 1.0)[:, None]
        # ---- timbre: FIR outputs at dynamics NODE_STEP apart, blended along d (all in phase)
        # where the recording was played louder than its held level it is brighter too: the leveller took the
        # level out, here the same deviation is taken out of the timbre (as a shift of the dynamic)
        off_s = np.full(n, off0)
        for (c0, xfl, o) in jumps:
            off_s[min(n, max(0, c0 + xfl // 2)):] = o
        src = (off_s + B)[np.minimum(np.arange(nb) * CTRL, n - 1)]
        d_t = d - np.clip(col.dev_scale * P.dev_at(src) / col.model.db_per_d(e.pitch), -sp.dev_max, sp.dev_max)
        d_t = np.clip(d_t + sp.timbre_jit * tj[1], 0.0, 1.0)
        if art == "staccato":
            d_t = np.clip(d_t + sp.stac_bright, 0.0, 1.0)
        if art == "marcato":
            d_t = np.clip(d_t + sp.marc_bright * np.exp(-np.maximum(tb - sp.marc_hold, 0.0) / sp.marc_tau), 0.0, 1.0)
        lo, hi = float(d_t.min()), float(d_t.max())
        pk = round(float(e.pitch), 2)
        n0, n1 = int(np.floor(lo / NODE_STEP + 1e-9)), int(np.ceil(hi / NODE_STEP - 1e-9))
        nodes = np.unique(np.round(np.clip(np.arange(n0, n1 + 1) * NODE_STEP, 0.0, 1.0), 3))
        firs = [col.fir(take, pk, float(dn)) for dn in nodes]
        eye = np.eye(len(nodes))
        wc = np.stack([np.interp(d_t, nodes, eye[i]) for i in range(len(nodes))])       # hats, flat beyond the ends
        # the blend of two filters' outputs is a little quieter than either (their spectra differ): the loss is
        # known from the partials' amplitudes and given back, so the level does not sag between two nodes
        A = np.stack([f[1] for f in firs])
        G = A @ A.T
        loss = np.sqrt(G[0, 0] / np.maximum(np.einsum("ic,ij,jc->c", wc, G, wc), 1e-30))
        out = np.zeros_like(y)
        for i in range(len(nodes)):
            if wc[i].max() > 0:
                w = np.interp(idx, np.arange(nb) * CTRL, wc[i] * loss)
                out += apply_fir(y, firs[i][0]) * w[:, None]
        # ---- the attack's level through these filters is brought to the held level (cut from the first sample; lifted
        #      only once the bloom is over); it acts fully for ATT_FULL after the bloom and fades out over ATT_FADE
        att = np.zeros(nb)
        for i in range(len(nodes)):
            c = firs[i][2]
            att += wc[i] * np.interp(src, np.arange(len(c)) * ATT_STEP * SR, c, right=0.0)
        fix = np.clip(np.where(src < P.t5, np.minimum(-att, 0.0), -att), -ATT_CUT, ATT_LIFT)
        early = np.clip(1.0 - (src - (P.t5 + ATT_FULL * SR)) / (ATT_FADE * SR), 0.0, 1.0)
        # ---- after that, the loudness of the body through these filters is levelled (0.2 s; the recording's level is
        #      level already, but its upper partials come and go, and a filter that lifts them makes that loudness)
        bod = np.zeros(nb)
        tc = np.arange(P.track.shape[0]) * TRACK_STEP * SR + 0.5 * TRACK_WIN * SR
        for i in range(len(nodes)):
            bod += wc[i] * np.interp(src, tc, firs[i][3])
        fix = fix * early + np.clip(-bod, -BODY_MAX, BODY_MAX) * (1.0 - early)
        # ---- level
        lvl = self.level_db(d) + sp.ref_db + db + self.trim(trim_key, e.pitch, take, d) + fix
        if art != "staccato":
            lvl = lvl + sp.breath_db * smooth_noise(nb, 0.35 * CTRL, np.random.default_rng(seed + 1), sr=SR)
            lvl = lvl + sp.vib_am_db * vsig
        if art == "marcato":
            lvl = lvl + sp.marc_acc_db * np.exp(-np.maximum(tb - sp.marc_hold, 0.0) / sp.marc_tau) + sp.marc_body_db
        out *= (10.0 ** (np.interp(idx, np.arange(nb) * CTRL, lvl) / 20.0))[:, None]
        if self.rot is not None:      # a dry, close recording is a train of pulses: the phases are spread (same spectrum)
            out = signal.sosfilt(self.rot, out, axis=0)
        # ---- envelope: a slur fades in over the crossfade (linear: the fundamentals are in phase), the release
        env = np.ones(n)
        if connected:
            a0 = int(np.clip(connected["n"] - 0.5 * sp.slur_xf * SR, 0, n))
            a1 = int(np.clip(connected["n"] + 0.5 * sp.slur_xf * SR, 0, n))
            env[:a0] = 0.0
            env[a0:a1] = ((np.arange(a1 - a0) + 0.5) / max(1, a1 - a0)) ** sp.slur_law
        else:                               # the tongue: 2 ms when firm, up to att_soft more when soft
            a = min(n, int((0.002 + sp.att_soft * (1.0 - firm)) * SR))
            env[:a] = raised_cosine(a, True)
        if followed:
            a0 = int(np.clip(followed["n"] - 0.5 * sp.slur_xf * SR, 0, n))
            a1 = int(np.clip(followed["n"] + 0.5 * sp.slur_xf * SR, 0, n))
            env[a0:a1] *= (1.0 - (np.arange(a1 - a0) + 0.5) / max(1, a1 - a0)) ** sp.slur_law
            env[a1:] = 0.0
        elif n > gate_s:
            env[gate_s:] *= release_curve(n - gate_s, sp.release_shape)
        out *= env[:, None]
        # ---- seat
        pan = sp.seats[desk % len(sp.seats)]
        if pan:
            th = (pan + 1.0) * np.pi / 4.0
            out[:, 0] *= np.cos(th) * np.sqrt(2.0)
            out[:, 1] *= np.sin(th) * np.sqrt(2.0)
        info = {}
        if followed:
            nj = int(np.clip(followed["n"], 0, n - 1))
            cur = off0
            for (c0, xf, o) in jumps:
                if c0 + xf // 2 <= nj:
                    cur = o
            info["phase"] = float(P.phase(cur + B[nj]))
        info["take"] = take
        return out, int(round(t_on * SR)), info

    @staticmethod
    def _read_jumps(P: Prepared, B: np.ndarray, rate: np.ndarray, off0: float, jumps: list, n: int) -> np.ndarray:
        """Two heads: segment i (between jump i-1 and jump i) is read by head i % 2 at offset off[i]; around a jump
        the heads crossfade linearly (they are a whole number of cycles apart), or with equal power at a loop
        seam whose two sides do not match."""
        if not jumps:
            return read(P.x, off0 + B, rate, np.ones(n))
        offs = [off0] + [j[2] for j in jumps]
        w = [np.zeros(n), np.zeros(n)]
        po = [np.full(n, off0), np.full(n, off0)]
        bounds = [(-10 ** 9, 0)] + [(j[0], j[1]) for j in jumps] + [(10 ** 9, 0)]
        for i, o in enumerate(offs):
            h = i % 2
            c_in, xf_in = bounds[i]
            c_out, xf_out = bounds[i + 1]
            a = int(np.clip(c_in, 0, n))
            b = int(np.clip(c_out + xf_out, 0, n))
            if b <= a:
                continue
            po[h][a:b] = o
            seg = np.ones(b - a)
            t = np.arange(a, b)
            if xf_in > 0:
                seg *= np.clip((t - c_in + 0.5) / xf_in, 0.0, 1.0)
            if xf_out > 0:
                seg *= np.clip(1.0 - (t - c_out + 0.5) / xf_out, 0.0, 1.0)
            if xf_in >= int(0.04 * SR) and P.loop_corr < 0.8:       # a loop seam that does not match: equal power
                m = t < c_in + xf_in
                seg[m] = np.sqrt(seg[m])
            if xf_out >= int(0.04 * SR) and P.loop_corr < 0.8:
                m = t >= c_out
                seg[m] = np.sqrt(seg[m])
            w[h][a:b] = seg
        return read(P.x, po[0] + B, rate, w[0]) + read(P.x, po[1] + B, rate, w[1])


# ------------------------------------------------------------------------------------------------ note lists
def link_slurs(notes: list, is_legato) -> list[int]:
    """pred[i] = the note a slurred note i continues (-1: none): it ended within 40 ms of i's start, same track
    if tracks are set, nearest in pitch, not staccato, not already continued."""
    pred = [-1] * len(notes)
    taken = set()
    for i, e in enumerate(notes):
        if not is_legato(e) or e.articulation == "staccato":
            continue
        best, bd = -1, 1e9
        for j, f in enumerate(notes):
            if j == i or j in taken or f.start >= e.start or abs(f.end - e.start) >= 0.04:
                continue
            if e.track and f.track and e.track != f.track:
                continue
            if f.articulation == "staccato":
                continue
            dist = abs(f.pitch - e.pitch)
            if dist < bd:
                best, bd = j, dist
        if best >= 0:
            pred[i] = best
            taken.add(best)
    return pred


def assign_desks(notes: list, pred: list[int], desks: int) -> list[int]:
    """Which desk plays each note: a slurred note stays with its player; otherwise the free desk with the lowest
    number (the top note of a chord that starts together goes to desk 0)."""
    out = [0] * len(notes)
    busy_until = [-1.0] * desks
    order = sorted(range(len(notes)), key=lambda i: (round(notes[i].start, 3), -notes[i].pitch, i))
    for i in order:
        e = notes[i]
        if pred[i] >= 0:
            dk = out[pred[i]]
        else:
            free = [k for k in range(desks) if busy_until[k] <= e.start + 0.045]
            dk = free[0] if free else int(np.argmin(busy_until))
        out[i] = dk
        busy_until[dk] = max(busy_until[dk], e.end)
    return out
