"""Tubular bells (orchestral chimes), sampled: VCSL "Idiophones/Struck Idiophones/Tubular Bells 1", "Tubular
Bells 2" and "Tubular Bells 3 - Legacy" (CC0). Measurement shows the three folders are ONE instrument, 18 tubes
C4-F5, recorded in three sessions: the mode frequencies of a tube agree across folders to 1-2 cents.

  folder                     file names                    sounding     takes used
  Tubular Bells 2  (TB2)     TB_hit_<note>_v2/v4_<n>.wav   as named     22: C D E F G A B C D E F, soft (v2) + loud (v4)
  Tubular Bells 1  (TB1)     chimes_<note>_<dyn>_rr<n>     name + 12    9 loud (f/ff/fff): C D E F# G# A# C D E
                                                                          (the 9 pp/p takes are NOT used: noise floor
                                                                          only 38-54 dB under the strike, 120 Hz hum)
  Tubular Bells 3 - Legacy   chimes_<note>.ogg             name + 36    17 medium: chromatic C4-F5 except C#5
                                                                          (C#5: noise 44 dB under the strike)
  VSCO 2 CE Percussion/TB_hit_*: C4/G4/F5 are byte-identical to TB2, C5 a trimmed copy -> nothing new, unused.

PITCH. A tube's partials are the bending modes of a free bar (ratios ~ 0.63 : 1.22 : 2.00 : 2.95 : 4.05 : 5.3 :
6.7 ... relative to the strike note here). There is no partial AT the strike note: it is a virtual pitch,
implied by modes 4, 5, 6 (nearly 2 : 3 : 4). Definition used here (Rossing / Fletcher & Rossing: "an octave
below the 4th mode"): strike note = f(mode 4) / 2. The library's own note names follow it (every tube's mode 4
sits 2-13 cents above the named note x 2: an instrument tuned near A = 442). Each take's mode-4 frequency is
measured (tower_bells_calibrate.py) and the take is resampled so that mode 4 lands on 2 x the equal-tempered
strike note at A4 = 440 (worst 0.7 cents measured over every semitone and velocity). A fit of modes 4-6 to
harmonics 2-4 (what core.analysis.measure_f0 reports when the fundamental is missing) lands +24..-37 cents off,
depending on the take: mode 5 is flat (2.94-2.97) and mode 6 sits anywhere from 4.0 to 4.09, so that estimate is
ill-defined for tubes; it is reported in the tests, not tuned to.

Playing a note
  * session colouration: the legacy session (TB3) was recorded with a much heavier low end and duller top than
    TB2; a zero-phase EQ measured on the 11 tubes both sessions recorded (TB2 minus TB3, 1/3-octave, smoothed,
    +-12 dB) brings it to TB2's balance (leave-one-out distance 9.41 -> 6.72 dB RMS over bands). TB1 is left as
    recorded (its differences are tube-specific: an EQ made it worse, 6.70 -> 7.04 dB).
  * every pitch has its own tube in 1-5 takes (C#4 D#4 D#5 only one, C#5 none of its own): the pool is the
    note's own takes plus the neighbouring tubes' takes shifted by one semitone (a shifted tube is the next
    tube: every mode scales together), the latter at lower priority.
  * velocity d = v/127 picks among takes by their dynamic layer (soft 0.35 / medium 0.6 / loud 0.88): scores
    exp(-((layer - d)/0.2)^2) x priority x reach (exp(-(x/3 dB)^2) if the take's brightness would need x dB more
    shelf than calibrated); every take within half of the best score is a candidate; round robin
    (least recently used for this pitch, ties by the seeded rng), so repeated notes alternate real strikes.
  * level: each take is normalised to the same momentary-max loudness AT THE SHELF GAIN IT IS PLAYED WITH
    (calibration measures every take at 9 shelf gains), then a velocity law (26 dB per unit d below velocity 96,
    12 dB above; 0 dB at 96) and a global trim (-20 LUFS at velocity 96).
  * brightness: a high shelf at 3 x the strike note steers every take to one smooth target per pitch: the
    spectral centroid (first 0.25 s) of the loud takes, half-way (log) between their register trend (log-linear
    fit over the tubes) and the tube's own value, x 2^(0.45 (d - 0.88)). Calibration measures each take's centroid
    at 9 shelf gains (-14..+6 dB); the renderer inverts that curve (a neighbour tube played a semitone away has
    its centroid scaled by the pitch ratio). So brightness rises smoothly with velocity and does not jump when
    the choice moves to another take, layer or session.
  * damper (the pedal): params.damp True (default) = the damper falls at note-off (T60 0.6 s, its decay rate
    fades in over 20 ms: no click); False = let ring (no damper; the natural decay, fitted smoothly into the
    note's duration + `tail`); a number = the damper's T60 in seconds (e.g. 2.5 = a light touch).
  * chords: notes starting together are spread over 0-20 ms (one or two hammers; no coherent onset spike).
  * per strike: level +-0.25 dB, shelf +-0.5 dB (no two strokes identical). A transparent safety limiter
    (-1.5 dBFS) at the end, idle for single notes.
  * params.detune (cents), params.brightness (-1..1: -6..+6 dB on the shelf), params.take (force one take by its
    key, e.g. "TB2/TB_hit_D4_v4_2": tests and calibration).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad, mix_into
from core.instrument import Instrument
from core.paths import library
from core.resample import resample
from core.samples import load_sample
from core.theory import midi_to_hz, name_to_midi

from tower_bells_common import damper_gain, end_fit, load_calibration, rise, safety_limiter

LOW, HIGH = 60, 77
DIR = ("Idiophones", "Struck Idiophones")
SOFT, MEDIUM, LOUD = 0.35, 0.60, 0.88
D_REF = 96.0 / 127.0
DYN_BELOW, DYN_ABOVE = 26.0, 12.0     # dB per unit of d below / above velocity 96
KAPPA = 0.45                          # brightness target: octaves of spectral centroid per unit d
SHELF_RATIO = 3.0                     # shelf corner = 3 x strike note (between modes 5 and 6)
SHELF_MIN, SHELF_MAX = -14.0, 6.0
SHELF_GRID = (-14.0, -10.0, -7.0, -4.0, -2.0, 0.0, 2.0, 4.0, 6.0)   # calibration grid (loudness, centroid)
CENTROID_S = 0.25                     # brightness = spectral centroid of the first 0.25 s
DAMP_T60 = 0.6
LAYER_WIDTH = 0.2
NEIGHBOUR_PRIORITY = 0.45
HP_RATIO = 0.5                        # zero-phase high-pass at 0.5 x the strike note (rumble, mains hum)
CHORD_SPREAD = 0.020


@dataclass(frozen=True)
class Take:
    key: str          # "TB2/TB_hit_C4_v4_1"
    path: str
    tube: int         # sounding MIDI note of the tube (strike note)
    session: str
    layer: float


def inventory() -> list[Take]:
    root = library("vcsl").joinpath(*DIR)
    out: list[Take] = []
    for p in sorted((root / "Tubular Bells 2").glob("TB_hit_*.wav")):
        _, _, note, v, _ = p.stem.split("_")
        out.append(Take(f"TB2/{p.stem}", str(p), name_to_midi(note), "TB2", SOFT if v == "v2" else LOUD))
    for p in sorted((root / "Tubular Bells 1").glob("chimes_*.wav")):
        _, note, dyn, _ = p.stem.split("_")
        if dyn in ("pp", "p"):
            continue
        out.append(Take(f"TB1/{p.stem}", str(p), name_to_midi(note) + 12, "TB1", LOUD))
    for p in sorted((root / "Tubular Bells 3 - Legacy").glob("chimes_*.ogg")):
        _, note = p.stem.split("_")
        tube = name_to_midi(note) + 36
        if tube == 73:          # C#5: noise floor only 44 dB under the strike; C5/D5 shifted serve instead
            continue
        out.append(Take(f"TB3/{p.stem}", str(p), tube, "TB3", MEDIUM))
    return out


# ------------------------------------------------------------------------------------------ preprocessing
def _envelope_db(m: np.ndarray, win: float = 0.05, hop: float = 0.01) -> np.ndarray:
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    starts = np.arange(0, max(1, len(m) - w), h)
    return 10 * np.log10((c[starts + w] - c[starts]) / w + 1e-30)


BANDS = 1000.0 * 2.0 ** (np.arange(-9, 12) / 3.0)          # 1/3-octave centres 125 Hz .. 10 kHz


def third_octave_profile(x: np.ndarray, tube: int, seconds: float = 1.5) -> np.ndarray:
    """Spectral envelope of a take: band power (1/3 octave, first `seconds`) re the total, dB. Bands below
    1.2 x the high-pass corner are NaN (nothing of the tube there)."""
    m = np.asarray(x[: int(seconds * SR)], dtype=np.float64).mean(axis=1)
    f, P = signal.welch(m, SR, nperseg=8192)
    lo_ok = 1.2 * HP_RATIO * midi_to_hz(tube)
    out = np.full(len(BANDS), np.nan)
    for i, fc in enumerate(BANDS):
        a, b = fc * 2 ** (-1 / 6), fc * 2 ** (1 / 6)
        if a < lo_ok:
            continue
        out[i] = P[(f >= a) & (f < b)].sum()
    tot = np.nansum(out)
    return 10 * np.log10(out / tot + 1e-30)


def session_eq_curve(takes, prof: dict, session: str, exclude: int | None = None) -> np.ndarray:
    """Microphone/room colouration of `session` relative to TB2, measured on the tubes both recorded: mean over
    shared tubes of (TB2 profile - session profile) per band (TB1 loud takes against TB2 loud takes; TB3 against
    the mean of TB2's two layers), smoothed over 3 bands, clipped to +-12 dB, NaN-free (edges held)."""
    diffs = []
    for t in takes:
        if t.session != session or t.tube == exclude:
            continue
        ref = [prof[r.key] for r in takes if r.session == "TB2" and r.tube == t.tube
               and (session != "TB1" or r.layer == LOUD)]
        if ref:
            diffs.append(np.nanmean(ref, axis=0) - prof[t.key])
    if not diffs:
        return np.zeros(len(BANDS))
    d = np.nanmean(np.array(diffs), axis=0)
    ok = np.isfinite(d)
    d = np.interp(np.arange(len(d)), np.nonzero(ok)[0], d[ok])
    d = np.convolve(np.pad(d, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    return np.clip(d - np.mean(d), -12.0, 12.0)


def apply_eq(x: np.ndarray, eq: tuple) -> np.ndarray:
    """Zero-phase EQ: gain (dB) interpolated linearly over log frequency between the 1/3-octave centres."""
    if not eq:
        return x
    n = 1 << int(np.ceil(np.log2(len(x) + 4096)))
    X = np.fft.rfft(x, n, axis=0)
    f = np.fft.rfftfreq(n, 1 / SR)
    g = np.interp(np.log2(np.maximum(f, 1.0)), np.log2(BANDS), np.asarray(eq, dtype=float))
    return np.fft.irfft(X * (10 ** (g / 20.0))[:, None], n, axis=0)[: len(x)]


@lru_cache(maxsize=128)
def processed(path: str, tube: int, eq: tuple = ()) -> tuple[np.ndarray, float]:
    """(audio (n, 2) float32, usable seconds). High-pass at HP_RATIO x strike note (zero-phase), the session's
    colouration EQ (zero-phase; calibration), leading silence trimmed to 1.5 ms before the onset (with a fade-in:
    this also removes any EQ pre-echo), and the tail faded where the decaying tone meets the recording's noise
    floor (+12 dB) or the file ends."""
    x = np.asarray(load_sample(path), dtype=np.float64)
    sos = signal.butter(4, HP_RATIO * midi_to_hz(tube), "high", fs=SR, output="sos")
    x = signal.sosfiltfilt(sos, x, axis=0)
    x = apply_eq(x, eq)
    a = np.abs(x).max(axis=1)
    on = int(np.argmax(a > 0.05 * a.max()))
    s0 = max(0, on - int(0.0015 * SR))
    x = x[s0:]
    nf = max(8, min(int(0.0015 * SR), on - s0))
    x[:nf] *= rise(nf)[:, None]
    # tail: where does the tone sink into the noise floor?
    env = _envelope_db(x.mean(axis=1))
    floor = float(np.percentile(env[int(len(env) * 0.7):], 10)) if len(env) > 20 else -200.0
    above = np.nonzero(env > floor + 12.0)[0]
    end = len(x)
    if len(above) and above[-1] < len(env) - 10:
        end = min(len(x), int((above[-1] * 0.01 + 0.05) * SR))
    fo = min(int(1.0 * SR), end // 3)
    y = x[:end].copy()
    y[end - fo:] *= rise(fo)[::-1][:, None]
    return np.ascontiguousarray(y, dtype=np.float32), end / SR


def shelf(y: np.ndarray, pitch: float, gain_db: float) -> np.ndarray:
    """The brightness control: a high shelf at SHELF_RATIO x the strike note (between modes 5 and 6)."""
    if abs(gain_db) < 0.05:
        return y
    fc = min(SHELF_RATIO * midi_to_hz(pitch), 0.4 * SR)
    return signal.sosfilt(biquad("highshelf", fc, 0.6, gain_db), y, axis=0)


# ------------------------------------------------------------------------------------------ instrument
class TubularBells(Instrument):
    id = "tubular_bells"
    name = "Tubular bells (orchestral chimes)"
    family = "percussion"
    ranges = {"hit": (LOW, HIGH)}
    max_polyphony = 4
    tail = 10.0

    def __init__(self, **options):
        super().__init__(**options)
        cal = load_calibration().get("tubular_bells")
        if not cal:
            raise RuntimeError("tower_bells/calibration.json has no 'tubular_bells' section: "
                               "run python music/instruments/tower_bells/tower_bells_calibrate.py")
        self.cal = cal
        self.takes = [t for t in inventory() if t.key in cal["takes"]]
        self.trim_db = float(cal.get("trim_db", 0.0))
        self.eq = {k: tuple(v) for k, v in cal.get("session_eq", {}).items()}
        self.limiter = bool(options.get("limiter", True))
        self.last_gr_db = 0.0
        self.last_choice: list[str] = []

    # ---- choice ---------------------------------------------------------------------------------
    def pool(self, pitch: float) -> list[tuple[Take, float]]:
        p = int(round(pitch))
        out = []
        for t in self.takes:
            if t.tube == p:
                out.append((t, 1.0))
            elif abs(t.tube - p) == 1:
                out.append((t, NEIGHBOUR_PRIORITY))
        return out

    def choose(self, pitch: float, d: float, need_s: float, rng, lru: dict) -> Take:
        cands = []
        for t, prio in self.pool(pitch):
            usable = self.cal["takes"][t.key]["usable_s"]
            fit = float(np.clip(usable / max(need_s, 1e-3), 0.3, 1.0)) ** 2
            _, ex = self.shelf_for(self.cal["takes"][t.key], pitch, d, excess=True)
            reach = np.exp(-(ex / 3.0) ** 2)     # a take that cannot reach the brightness target is avoided
            s = np.exp(-((t.layer - d) / LAYER_WIDTH) ** 2) * prio * fit * reach
            cands.append((s, t))
        best = max(s for s, _ in cands)
        cands = [(s, t) for s, t in cands if s >= 0.5 * best]
        key = int(round(pitch))
        used = lru.setdefault(key, {})
        tie = rng.random(len(cands))
        # least recently used first; then higher score; then the seeded tie-break
        order = sorted(range(len(cands)), key=lambda i: (used.get(cands[i][1].key, -1), -cands[i][0], tie[i]))
        t = cands[order[0]][1]
        used[t.key] = lru.setdefault("_n", 0)
        lru["_n"] += 1
        return t

    def target_centroid(self, pitch: float, d: float) -> float:
        """Brightness target: the register trend of the loud takes' natural centroid (calibration c_target), x
        2^(KAPPA (d - LOUD))."""
        ref = self.cal["c_target"]
        ks = sorted(ref, key=float)
        c = np.exp(np.interp(pitch, [float(k) for k in ks], [np.log(ref[k]) for k in ks]))
        return float(c * 2 ** (KAPPA * (d - LOUD)))

    def shelf_for(self, tc: dict, pitch: float, d: float, excess: bool = False):
        """Shelf gain (dB) that brings this take to the target centroid; with excess=True also how many dB beyond
        the calibrated range it would need (0 if reachable). A take played away from its own tube (a neighbour,
        resampled) has every frequency, so its centroid, scaled by the pitch ratio."""
        cs = np.array(tc["c_shelf"])          # [gain, centroid] rising with gain
        lt = np.log(self.target_centroid(pitch, d)) - (pitch - tc["root"]) / 12.0 * np.log(2.0)
        lc = np.log(cs[:, 1])
        g = float(np.interp(lt, lc, cs[:, 0]))
        if not excess:
            return g
        ex = 0.0
        if lt > lc[-1]:
            ex = (lt - lc[-1]) / max((lc[-1] - lc[-2]) / (cs[-1, 0] - cs[-2, 0]), 1e-4)
        elif lt < lc[0]:
            ex = (lc[0] - lt) / max((lc[1] - lc[0]) / (cs[1, 0] - cs[0, 0]), 1e-4)
        return g, float(ex)

    @staticmethod
    def dyn_db(d: float) -> float:
        return (DYN_BELOW if d < D_REF else DYN_ABOVE) * (d - D_REF)

    # ---- render ---------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        lru: dict = {}
        self.last_choice = []
        # chord spread: notes starting within 1 ms of each other are struck one after another
        offsets = np.zeros(len(notes))
        i = 0
        while i < len(notes):
            j = i
            while j + 1 < len(notes) and abs(notes[j + 1].start - notes[i].start) < 0.001:
                j += 1
            if j > i:
                k = j - i + 1
                gaps = rng.uniform(0.35, 0.65, k - 1) * CHORD_SPREAD / max(k - 1, 1)
                o = np.concatenate([[0.0], np.cumsum(gaps)])
                offsets[i:j + 1] = o[rng.permutation(k)]
            i = j + 1
        for idx, e in enumerate(notes):
            d = float(np.clip(e.velocity / 127.0, 0.0, 1.0))
            damp = e.params.get("damp", True)
            let_ring = damp is False or (not isinstance(damp, bool) and float(damp) <= 0.0)
            t60 = DAMP_T60 if damp is True else (None if let_ring else float(damp))
            avail = e.duration + self.tail - 0.02 - offsets[idx]          # seconds this note may sound
            if let_ring:
                n_note = int(avail * SR)
                need = avail
            else:
                n_note = int(min(avail, e.duration + 1.75 * t60 + 0.05) * SR)
                need = e.duration
            forced = e.params.get("take")
            take = next(t for t in self.takes if t.key == forced) if forced else self.choose(e.pitch, d, need, rng, lru)
            self.last_choice.append(take.key)
            tc = self.cal["takes"][take.key]
            x, _ = processed(take.path, take.tube, self.eq.get(take.session, ()))
            step = 2.0 ** ((e.pitch - tc["root"] + float(e.params.get("detune", 0.0)) / 100.0) / 12.0)
            n_out = min(n_note, int((len(x) - 2) / step))
            y = resample(x, step, out_len=n_out).astype(np.float64)
            # brightness: shelf by (d - layer), +-0.5 dB per strike, + params.brightness
            # brightness: the shelf gain that brings THIS take to the pitch's target centroid for d (calibrated
            # per take), +-0.5 dB per strike, + params.brightness
            g_sh = self.shelf_for(tc, e.pitch, d) + float(np.clip(rng.normal(0, 0.25), -0.5, 0.5))
            g_sh += 6.0 * float(np.clip(e.params.get("brightness", 0.0), -1, 1))
            g_sh = float(np.clip(g_sh, SHELF_MIN, SHELF_MAX))
            y = shelf(y, e.pitch, g_sh)
            # loudness normalisation measured WITH this shelf gain (calibration): only velocity sets loudness
            gs = np.array(tc["m_shelf"])
            m_take = float(np.interp(g_sh, gs[:, 0], gs[:, 1]))
            level = self.cal["ref_lufs"] - m_take + self.dyn_db(d) + self.trim_db + float(np.clip(rng.normal(0, 0.15), -0.25, 0.25))
            env = np.ones(n_out)
            if let_ring:
                env *= end_fit(n_out, int(avail * SR))
            else:
                env *= damper_gain(n_out, int(round(e.duration * SR)), t60)
            y *= (env * 10 ** (level / 20.0))[:, None]
            mix_into(out, y, int(round((e.start + offsets[idx]) * SR)))
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out)
        return out
