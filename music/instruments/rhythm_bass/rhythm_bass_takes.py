"""The samples of the rhythm_bass folder: inventory, pitch estimate, per-take measurements.

Sources (both CC0, Karoryfer Samples, see README): `black_blue_basses` and `meatbass`. Every file is mono.

  inst   group  files                                             sounding pitch          layers x takes
  black  reg    darkblack/reg/darkblack_<n>_<p|mp|mf|f>_rr<k>     file name - 12 (B0..E4)  4 x 4, 42 notes, chromatic
  black  stac   darkblack/stac/darkblack_<n>_stac_rr<k>           file name - 12           1 x 4
  black  ghost  darkblack/ghost/darkblack_<n>_ghost_<p|f>_rr<k>   file name - 12           2 x 4
  black  rel    darkblack/rel/darkblack_<n>_rel_rr<k>             file name - 12           1 x 4 (the stop of a note)
  blue   reg    babyblue/reg/babyblue_<n>_<f|ff>_rr<k>            file name - 12 (B0..D#4) f x 4, ff x 8, 41 notes
  meat   pizz   pizz/<n>_vl<1..4>_rr<k>                           as named (A0..C4)        4 x 4, 14 notes (minor thirds)
  meat   arco   arco/<n>_vl<1..5>_<down|up>                       as named (A0..A4)        5 x 2 bows, 17 notes

Not used (README, "held back"): darkblack btb / btb_extra (behind the bridge), babyblue fake_det / fake_ntp
(E0..A#0 from a detuned or digitally lowered B string), meatbass arco_looped (the arco files cut at a loop
point) and meatbass perc1..8 (percussive noises nobody here can identify by ear).

Pitch: `pitch_estimates` wraps core.analysis.measure_f0 and returns the fundamental's error, the error of
partials 2-4 (each divided by its number) and how strong the fundamental is. `tuning_cents` turns them into the
one number a take is tuned by (rule in its docstring; the tests check with the same rule).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import signal

from core import SR
from numba import njit

from core.analysis import lufs_momentary_max, measure_f0, peak_db, pitch_track_yin
from core.paths import library
from core.theory import midi_to_hz

from rhythm_bass_prep import prepared

_NOTE = {"c": 0, "db": 1, "d": 2, "eb": 3, "e": 4, "f": 5, "gb": 6, "g": 7, "ab": 8, "a": 9, "bb": 10, "b": 11}

# dynamic position of each recorded layer on the d = velocity/127 axis
LAYER_POS = {
    ("black", "reg"): {"p": 0.30, "mp": 0.50, "mf": 0.70, "f": 0.92},
    ("black", "ghost"): {"p": 0.40, "f": 0.85},
    ("black", "stac"): {"-": 0.88},
    ("black", "rel"): {"-": 0.70},
    ("blue", "reg"): {"f": 0.62, "ff": 0.92},
    ("meat", "pizz"): {"vl1": 0.28, "vl2": 0.48, "vl3": 0.68, "vl4": 0.90},
    ("meat", "arco"): {"vl1": 0.20, "vl2": 0.38, "vl3": 0.56, "vl4": 0.74, "vl5": 0.92},
}
PREP_KIND = {("black", "reg"): "di", ("black", "stac"): "thump", ("black", "ghost"): "thump", ("black", "rel"): "rel",
             ("blue", "reg"): "di", ("meat", "pizz"): "pizz", ("meat", "arco"): "arco"}

# timbre bands: octaves of partials, anchored at the note (multiples of f0); a band that starts above BAND_TOP is unused
BAND_EDGES = (0.7, 1.5, 3.0, 6.0, 12.0, 24.0, 48.0, 96.0)
BAND_TOP = 9000.0
N_BANDS = len(BAND_EDGES) - 1


@dataclass(frozen=True)
class Take:
    key: str          # "black/reg/23/mf/2"
    path: str
    inst: str         # black | blue | meat
    group: str        # reg | stac | ghost | rel | pizz | arco
    midi: int         # nominal sounding MIDI note
    layer: str        # p mp mf f | f ff | vl1..vl5 | "-"
    rr: int           # take number from 1 (arco: 1 = down bow, 2 = up bow)

    @property
    def pos(self) -> float:
        return LAYER_POS[(self.inst, self.group)][self.layer]

    @property
    def kind(self) -> str:
        return PREP_KIND[(self.inst, self.group)]

    @property
    def f0(self) -> float:
        return float(midi_to_hz(self.midi))


def _midi(tok: str) -> int:
    m = re.fullmatch(r"([a-g]b?)(\d)", tok)
    return 12 * (int(m.group(2)) + 1) + _NOTE[m.group(1)]


@lru_cache(maxsize=1)
def inventory() -> tuple[Take, ...]:
    out: list[Take] = []
    bb = library("black_blue_basses") / "Samples"
    for grp in ("reg", "stac", "ghost", "rel"):
        for p in sorted((bb / "darkblack" / grp).glob("darkblack_*.wav")):
            s = p.stem.split("_")
            midi = _midi(s[1]) - 12
            rr = int(s[-1][2:])
            layer = s[2] if grp == "reg" else (s[3] if grp == "ghost" else "-")
            out.append(Take(f"black/{grp}/{midi}/{layer}/{rr}", str(p), "black", grp, midi, layer, rr))
    for p in sorted((bb / "babyblue" / "reg").glob("babyblue_*.wav")):
        s = p.stem.split("_")
        midi = _midi(s[1]) - 12
        out.append(Take(f"blue/reg/{midi}/{s[2]}/{int(s[3][2:])}", str(p), "blue", "reg", midi, s[2], int(s[3][2:])))
    mb = library("meatbass") / "Meatbass" / "Samples"
    for p in sorted((mb / "pizz").glob("*_vl*_rr*.wav")):
        s = p.stem.split("_")
        midi = _midi(s[0])
        out.append(Take(f"meat/pizz/{midi}/{s[1]}/{int(s[2][2:])}", str(p), "meat", "pizz", midi, s[1], int(s[2][2:])))
    for p in sorted((mb / "arco").glob("*_vl*_*.wav")):
        s = p.stem.split("_")
        midi = _midi(s[0])
        rr = 1 if s[2] == "down" else 2
        out.append(Take(f"meat/arco/{midi}/{s[1]}/{rr}", str(p), "meat", "arco", midi, s[1], rr))
    return tuple(out)


@lru_cache(maxsize=1)
def by_key() -> dict[str, Take]:
    return {t.key: t for t in inventory()}


def audio(t: Take) -> tuple[np.ndarray, int]:
    """(prepared mono float32, samples before the onset)."""
    x, info = prepared(t.path, t.f0, t.kind)
    return x, info["pre"]


# ------------------------------------------------------------------------------------------ pitch
def pitch_estimates(x: np.ndarray, f0_hz: float, t0: float, t1: float) -> dict:
    """{"cf": fundamental error (cents), "ch": error of partials 2-4 (cents, nan if none), "f1": level of the
    fundamental re the strongest of partials 1-4 (dB)} on [t0, t1] seconds of x (mono or stereo)."""
    r = measure_f0(x, f0_hz, t0=t0, t1=t1, search_cents=110.0)
    # measure_f0 reports the harmonic estimate as "cents" when the fundamental is 30 dB down: undo that
    f1 = float(r["fundamental_rel_db"])
    ch = float(r["cents_harmonic"])
    cf = float(r["cents"]) if r["method"] == "fundamental" else float("nan")
    return {"cf": cf, "ch": ch, "f1": f1}


def tuning_cents(est: dict, inst: str, group: str, midi: float) -> float:
    """The one pitch error a note is judged by.

    Electric basses: the fundamental and partials 2-4 agree within a few cents (string stiffness, at most 6);
    the mean of the two when the fundamental is within 12 dB of the strongest low partial, else partials 2-4
    alone (a weak fundamental's peak is not the string's: E1 on the B string reads +22 cents there in every soft
    take while its partials are at -1).
    Upright, plucked: the fundamental mode couples to the body and is pulled 5-30 cents away from the partials
    (C2 soft: fundamental -35 cents, partials -6): partials 2-4 below D3, the fundamental from D3 up, as the
    orchestra's basses folder argues (the ear follows partials 3-5 of a low tone).
    Upright, bowed: a bowed string is periodic, so the fundamental and the partials agree; the mean of the two
    (partials alone when the fundamental is weak).
    Staccato takes are too short for this estimate: see short_estimate."""
    cf, ch, f1 = est["cf"], est["ch"], est["f1"]
    if inst == "meat" and group == "pizz":
        if midi < 50:
            return ch if np.isfinite(ch) else cf
        return cf if np.isfinite(cf) else ch
    if np.isfinite(cf) and np.isfinite(ch) and f1 >= -12.0:
        return 0.5 * (cf + ch)
    return ch if np.isfinite(ch) else cf


SHORT_WINDOW = (0.03, 0.30)       # s after the onset: where a staccato note sounds
SHORT_BAND = (150.0, 1200.0)      # Hz: partials a 0.27 s window resolves to a few cents


def short_estimate(x: np.ndarray, f0_hz: float, t0: float, t1: float, prior_cents: float = 0.0) -> float:
    """Pitch error (cents) of a SHORT note: the magnitude-weighted mean error of its partials between 150 Hz and
    1.2 kHz (at most six, each searched +-70 cents around prior_cents). Partials 2-4 of a 0.2 s note at 31 Hz
    lie at 62-124 Hz, where the note's own spectral width is 80-140 cents: they read anything between +17 and
    +97 cents on the four B0 staccato takes. Stiff strings make the upper partials sharp, so this number is not
    zero for an in-tune note: it is compared with what the RINGING takes of the same fret read (calibration
    "stac_offset")."""
    m = np.asarray(x, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    seg = m[int(t0 * SR): int(t1 * SR)]
    if len(seg) < 1024:
        return float("nan")
    seg = seg - seg.mean()
    nfft = 1 << 19
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
    ks = [k for k in range(1, 40) if SHORT_BAND[0] <= k * f0_hz <= SHORT_BAND[1]][:6]
    if not ks:
        ks = [1]
    cs, ws = [], []
    for k in ks:
        fc = k * f0_hz * 2.0 ** (prior_cents / 1200.0)
        i0 = int(fc * 2.0 ** (-70.0 / 1200.0) * nfft / SR)
        i1 = int(fc * 2.0 ** (70.0 / 1200.0) * nfft / SR) + 2
        i = i0 + int(np.argmax(spec[i0:i1]))
        a, b, c = np.log(spec[i - 1] + 1e-30), np.log(spec[i] + 1e-30), np.log(spec[i + 1] + 1e-30)
        den = a - 2 * b + c
        pk = i + (0.5 * (a - c) / den if den != 0 else 0.0)
        cs.append(1200.0 * np.log2(pk * SR / nfft / (k * f0_hz)))
        ws.append(spec[i])
    cs, ws = np.array(cs), np.array(ws)
    keep = ws >= ws.max() * 10 ** (-25 / 20)
    return float(np.sum(cs[keep] * ws[keep]) / np.sum(ws[keep]))


PITCH_WINDOW = {      # seconds after the onset: (main window), (early window)
    "reg": ((0.12, 2.0), (0.03, 0.6)),
    "pizz": ((0.03, 0.6), None),
    "arco": ((0.5, 2.0), None),
}
GLIDE_SHARE = 0.3     # a hard pluck starts sharp (up to 4.7 cents): the take is tuned 30 % of the way to its early pitch


# ------------------------------------------------------------------------------------------ measurements
def band_levels(x: np.ndarray, pre: int, f0_hz: float, seconds: float = 0.4) -> list[float]:
    """Power (dB) in the timbre bands over the first `seconds` after the onset."""
    seg = np.asarray(x[pre: pre + int(seconds * SR)], dtype=np.float64)
    if len(seg) < 4096:
        seg = np.concatenate([seg, np.zeros(4096 - len(seg))])
    f, P = signal.welch(seg, SR, nperseg=min(len(seg), 8192))
    df = f[1] - f[0]
    out = []
    for a, b in zip(BAND_EDGES[:-1], BAND_EDGES[1:]):
        lo, hi = a * f0_hz, min(b * f0_hz, 0.45 * SR)
        out.append(float(10 * np.log10(P[(f >= lo) & (f < hi)].sum() * df + 1e-20)) if lo < hi else -200.0)
    return out


def envelope_db(x: np.ndarray, win: float = 0.05, hop: float = 0.01) -> np.ndarray:
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(np.asarray(x, dtype=np.float64) ** 2)])
    starts = np.arange(0, max(1, len(x) - w), h)
    return 10 * np.log10((c[np.minimum(starts + w, len(x))] - c[starts]) / w + 1e-30)


def steady_region(x: np.ndarray, pre: int) -> tuple[float, float, float]:
    """Bowed take: (start s, end s, attack s) of the part that can be looped, relative to the onset. The bow is
    'on' while the 200 ms envelope is within 5 dB of its median over the loudest half; the steady part starts
    0.35 s after it gets there and ends 0.25 s before it leaves for good."""
    e = envelope_db(x[pre:], win=0.2, hop=0.01)
    ref = float(np.median(e[e >= np.percentile(e, 50)]))
    ok = np.nonzero(e >= ref - 5.0)[0]
    first, last = ok[0] * 0.01, ok[-1] * 0.01 + 0.2
    a, b = first + 0.35, last - 0.25
    if b - a < 0.8:
        a, b = first + 0.2, max(first + 1.0, last - 0.15)
    return round(float(a), 3), round(float(b), 3), round(float(first + 0.1), 3)


TRACK_HOP = 0.1       # s: grid of a bowed take's intonation track


def intonation_track(x: np.ndarray, pre: int, f0_hz: float, t_end: float) -> tuple[list[float], float]:
    """Bowed take: (cents from the named note every TRACK_HOP seconds from the onset to t_end, their median).
    YIN frames every 10 ms (aperiodic frames dropped), median over 0.4 s then mean over 0.2 s: the player's slow
    drift, not his vibrato."""
    from scipy.ndimage import median_filter, uniform_filter1d
    hop = 0.01
    p0 = pre / SR
    fs, ap = pitch_track_yin(x, f0_hz, t0=p0 + 0.05, t1=p0 + t_end, search_cents=120.0, hop=hop)
    if len(fs) < 20:
        return [0.0], 0.0
    c = 1200.0 * np.log2(fs / f0_hz)
    ok = ap < 0.35
    if ok.sum() < 10:
        ok = np.ones(len(c), dtype=bool)
    idx = np.arange(len(c))
    c = np.interp(idx, idx[ok], c[ok])
    c = uniform_filter1d(median_filter(c, size=41, mode="nearest"), size=21, mode="nearest")
    tt = 0.05 + idx * hop
    grid = np.arange(0.0, t_end + 1e-9, TRACK_HOP)
    tr = np.interp(grid, tt, c)
    return [round(float(v), 1) for v in tr], float(np.median(c))


@njit(cache=True)
def _warp_read(x, pos):
    """x read at fractional positions (4-point Hermite): for the +-1 % speed changes of an intonation track."""
    n = x.shape[0]
    out = np.zeros(pos.shape[0])
    for i in range(pos.shape[0]):
        p = pos[i]
        k = int(np.floor(p))
        if k < 1 or k >= n - 2:
            if 0 <= k < n:
                out[i] = x[k]
            continue
        f = p - k
        xm, x0, x1, x2 = x[k - 1], x[k], x[k + 1], x[k + 2]
        c1 = 0.5 * (x1 - xm)
        c2 = xm - 2.5 * x0 + 2.0 * x1 - 0.5 * x2
        c3 = 0.5 * (x2 - xm) + 1.5 * (x0 - x1)
        out[i] = ((c3 * f + c2) * f + c1) * f + x0
    return out


@lru_cache(maxsize=48)
def _bowed_flat(key: str, track: tuple, cents: float, attack: float, loop_b: float) -> tuple[np.ndarray, int]:
    t = by_key()[key]
    x, pre = audio(t)
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    # intonation: read slower where the take is sharp of its median, faster where it is flat
    grid = pre + np.arange(len(track)) * TRACK_HOP * SR
    dev = np.interp(np.arange(n), grid, np.asarray(track) - cents)
    pos = np.concatenate([[0.0], np.cumsum(2.0 ** (-dev[:-1] / 1200.0))])
    pos = pos[pos < n - 2]
    y = _warp_read(x, pos)
    # level: the slow swell and sag of the bow stroke, 80 % flattened between the attack and the end of the bow
    hop = int(0.05 * SR)
    w = int(0.25 * SR)
    c2 = np.concatenate([[0.0], np.cumsum(y ** 2)])
    centres = np.arange(w // 2, max(w // 2 + 1, len(y) - w // 2), hop)
    env = np.sqrt((c2[centres + w // 2] - c2[centres - w // 2]) / w + 1e-20)
    a, b = pre + int((attack + 0.1) * SR), pre + int(loop_b * SR)
    inside = (centres >= a) & (centres <= b)
    if inside.sum() >= 3:
        ref = float(np.median(env[inside]))
        g = np.clip((ref / env) ** 0.8, 10 ** (-8 / 20), 10 ** (8 / 20))
        g[centres < a] = g[inside][0]
        g[centres > b] = g[inside][-1]
        gain = np.interp(np.arange(len(y)), centres, g)
        ramp = np.clip((np.arange(len(y)) - (pre + int(attack * 0.5 * SR))) / max(1.0, 0.15 * SR), 0.0, 1.0)
        y = y * (1.0 + (gain - 1.0) * ramp)
    y = np.ascontiguousarray(y, dtype=np.float32)
    y.flags.writeable = False
    return y, pre


def playing_audio(t: Take, cal: dict) -> tuple[np.ndarray, int]:
    """What the instrument plays: the prepared take; a bowed take with its intonation and level drift taken out."""
    if t.group == "arco" and "track" in cal:
        return _bowed_flat(t.key, tuple(cal["track"]), float(cal["cents"]), float(cal["attack"]), float(cal["loop_b"]))
    return audio(t)


def measure_take(t: Take) -> dict:
    x, pre = audio(t)
    xs = np.asarray(x, dtype=np.float64)
    st = np.stack([xs, xs], axis=1)
    out = {"midi": t.midi, "layer": t.layer, "rr": t.rr, "lufs": round(lufs_momentary_max(st), 2),
           "peak": round(peak_db(xs), 2), "seconds": round(len(x) / SR, 3)}
    dur = (len(x) - pre) / SR
    p0 = pre / SR
    if t.group in PITCH_WINDOW:
        (a0, a1), early = PITCH_WINDOW[t.group]
        if t.group == "arco":
            sa, sb, att = steady_region(x, pre)
            out.update({"loop_a": sa, "loop_b": sb, "attack": att})
            a0, a1 = sa, sb
            seg = xs[pre + int(sa * SR): pre + int(sb * SR)]
            lv = lufs_momentary_max(np.stack([seg, seg], axis=1)) if len(seg) > int(0.4 * SR) else out["lufs"]
            out["lufs"] = round(float(lv), 2)
            e = envelope_db(seg, 0.2, 0.05)
            out["wobble_db"] = round(float(np.percentile(e, 95) - np.percentile(e, 5)), 2)
        est = pitch_estimates(xs, t.f0, p0 + a0, p0 + min(a1, dur))
        c = tuning_cents(est, t.inst, t.group, t.midi)
        out.update({"cf": round(est["cf"], 2), "ch": round(est["ch"], 2), "f1": round(est["f1"], 1)})
        if t.group == "arco":
            tr, med = intonation_track(xs, pre, t.f0, min(dur - 0.05, out["loop_b"] + 0.3))
            seg = np.array(tr[int(out["loop_a"] / TRACK_HOP): int(out["loop_b"] / TRACK_HOP) + 1])
            if len(seg) >= 3:
                c = float(np.median(seg))
                out["drift"] = round(float(seg.max() - seg.min()), 1)
            out["track"] = tr
        if early is not None:
            est2 = pitch_estimates(xs, t.f0, p0 + early[0], p0 + min(early[1], dur))
            c2 = tuning_cents(est2, t.inst, t.group, t.midi)
            if np.isfinite(c2) and np.isfinite(c):
                out["glide"] = round(c2 - c, 2)
                c = c + GLIDE_SHARE * (c2 - c)
        if np.isfinite(c):
            out["cents"] = round(float(c), 2)
    if t.group in ("reg", "ghost", "pizz", "arco", "stac"):
        if t.group == "arco":
            seg0 = pre + int(out["loop_a"] * SR)
            out["bands"] = [round(v, 1) for v in band_levels(x, seg0, t.f0, seconds=min(1.5, out["loop_b"] - out["loop_a"]))]
        else:
            out["bands"] = [round(v, 1) for v in band_levels(x, pre, t.f0)]
    if t.group == "rel":
        n = int(2.0 * SR / t.f0)
        out["r0"] = round(float(10 * np.log10(np.mean(xs[:n] ** 2) + 1e-30)), 2)      # level of the first two periods
    if t.group in ("reg", "pizz"):
        e = envelope_db(xs[pre:], 0.1, 0.01)
        for name, tt in (("e1", 1.0), ("e2", 2.0), ("e4", 4.0)):
            i = int(tt / 0.01)
            out[name] = round(float(e[i] - e.max()), 1) if i < len(e) else None
    return out
