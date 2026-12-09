"""The recordings behind the three guitars: inventory, loading, preprocessing and per-take measurements.

Sources (see README.md for what each really holds):
  electric   `black_green_guitars` (Karoryfer, CC0), the GREEN guitar (a Gretsch Anniversary, pickup signal, mono):
             Samples/green/ord/twang_<note>_<p|mf|f>_rr<n>.wav     47 notes E2..D6, p x2, mf and f x4 (x2 from C5)
             Samples/green/stac/staccato_<note>_rr<1-4>.wav        short stopped notes, one dynamic (measured, not used)
             Samples/green/hammer/hammer_<note>_rr<1-2>.wav        hammer-ons, one dynamic
             Samples/green/rel/release_<note>_rr<1-4>.wav          the sound of stopping the string
             The file names are WRITTEN pitch: "e3" sounds E2 (measured; the library's SFZ maps it to key 40).
  acoustic   `shinyguitar` (Karoryfer, CC0), an archtop, the MICROPHONE signal (Samples/acoustic/, mono):
             <note>_vl<1-4>_rr<1-4>_1.wav      17 notes C#2 E2 F#2 A2 C3 ... C6 (minor thirds), sounding pitch
             <note>_release_rr<1-5>_1.wav      the sound of stopping the string
             mute_string<1-6>_rr<1-5>_1.wav    one dead (left-hand muted) string, 1 = low E
  classical  `iowa_guitar` (University of Iowa MIS, free for any use): runs on one string, cut into notes by
             guitars_iowa.py; pp, mf and ff, every fret of every string (one take each).

`load(take)` returns the take as mono float32 at 48 kHz, prepared: high-passed (zero phase) at HP_RATIO x its
fundamental (the Iowa files carry infrasound at -40..-50 dBFS, the others hum and handling noise), cut from
PRE before the pluck to where the decay meets the take's own noise, the end faded, and the band above 5 kHz
turned down by up to HISS_CUT dB wherever it holds nothing but the recording's hiss (`dehiss`: the green
guitar's pickup hisses at -78 dBFS above 5 kHz, 20-35 dB under its soft takes). Nothing is cached on disk
(a take costs 10-30 ms to prepare); an in-memory cache holds the prepared takes of one process.

Colour: `tilt_sos(pitch, g)` is an equaliser of three first-order shelves that adds g dB along a ramp rising (a
straight line in dB per octave) from f1 = 2 x the fundamental to f2 = 4 x f1. Calibration measures, per pitch,
the tilt that turns the average take of one recorded layer into the average take of the next (from the seven
colour bands, `band_levels`); the player applies the matching share of it, so the colour is a continuous
function of velocity across the layers. `brightness` (energy under the ramp against the rest) is the number
the tests and the README quote.
"""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

from core import SR
from core.paths import library
from core.resample import convert_rate
from core.theory import midi_to_hz, name_to_midi

HP_RATIO = 0.7             # high-pass corner / fundamental of the take
PRE = 0.002                # s kept before the pluck
ONSET_THR = 0.03           # the pluck: first sample above this share of the take's peak
HISS_HZ = 5000.0           # dehiss: the band above this ...
HISS_CUT = 18.0            # ... is turned down by up to this many dB ...
HISS_LO, HISS_HI = 3.0, 12.0   # ... where its level is within HISS_LO dB of the take's hiss (full cut) .. HISS_HI dB above (none)
PROC_VERSION = "g7"        # bump when load() changes: calibration.json is only valid for the version it names

# dynamic position of each recorded layer on the d = velocity/127 axis
LAYER_POS = {
    "electric": {"p": 0.28, "mf": 0.58, "f": 0.88},
    "acoustic": {"vl1": 0.22, "vl2": 0.46, "vl3": 0.68, "vl4": 0.90},
    "classical": {"pp": 0.25, "mf": 0.58, "ff": 0.90},
}
OPEN_STRINGS = {6: 40, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64}     # guitar string number -> open pitch (standard tuning)


@dataclass(frozen=True)
class Take:
    key: str          # "electric/ord/e3_f_rr1", "acoustic/ord/a3_vl2_rr3", "classical/ord/s5_f07_mf_0"
    src: str          # electric | acoustic | classical
    kind: str         # ord | stac | hammer | rel | dead
    layer: str        # recorded dynamic ("-" where there is one only)
    midi: int         # nominal sounding pitch (dead strokes: the open string)
    rr: int           # take number
    path: str
    start: int = 0    # sample range in the file, at the file's rate (Iowa cuts); stop 0 = to the end
    stop: int = 0
    string: int = 0   # guitar string 1..6 where the recording says (Iowa, dead strokes), else 0

    @property
    def pos(self) -> float:
        return LAYER_POS[self.src].get(self.layer, 0.6)

    @property
    def pitched(self) -> bool:
        return self.kind in ("ord", "stac", "hammer")


def _nm(s: str) -> int:
    return name_to_midi(s[0].upper() + s[1:])


@lru_cache(maxsize=1)
def electric_takes() -> tuple[Take, ...]:
    root = library("black_green_guitars") / "Samples" / "green"
    out = []
    for p in sorted((root / "ord").glob("twang_*_*_rr*.wav")):
        _, note, lay, rr = p.stem.split("_")
        out.append(Take(f"electric/ord/{note}_{lay}_{rr}", "electric", "ord", lay, _nm(note) - 12, int(rr[2:]), str(p)))
    for sub, kind, word in (("stac", "stac", "staccato"), ("hammer", "hammer", "hammer"), ("rel", "rel", "release")):
        for p in sorted((root / sub).glob(f"{word}_*_rr*.wav")):
            _, note, rr = p.stem.split("_")
            out.append(Take(f"electric/{kind}/{note}_{rr}", "electric", kind, "-", _nm(note) - 12, int(rr[2:]), str(p)))
    return tuple(out)


@lru_cache(maxsize=1)
def acoustic_takes() -> tuple[Take, ...]:
    root = library("shinyguitar") / "Shinyguitar" / "Samples" / "acoustic"
    out = []
    for p in sorted(root.glob("*_1.wav")):
        a = p.stem.split("_")
        if re.fullmatch(r"[a-g]b?\d", a[0]):
            rr = int(a[2][2:])
            if a[1] == "release":
                out.append(Take(f"acoustic/rel/{a[0]}_{a[2]}", "acoustic", "rel", "-", _nm(a[0]), rr, str(p)))
            else:
                out.append(Take(f"acoustic/ord/{a[0]}_{a[1]}_{a[2]}", "acoustic", "ord", a[1], _nm(a[0]), rr, str(p)))
        elif a[0] == "mute" and re.fullmatch(r"string\d", a[1]):
            s = 7 - int(a[1][6:])                       # the library counts from the low E (measured), we from the high E
            out.append(Take(f"acoustic/dead/s{s}_{a[2]}", "acoustic", "dead", "-", OPEN_STRINGS[s], int(a[2][2:]), str(p), string=s))
    return tuple(out)


def classical_takes(cuts: dict) -> tuple[Take, ...]:
    """From the cut table (calibration.json "iowa": {file: {"dyn", "string", "notes": [[midi, start, stop, take]...]}})."""
    root = library("iowa_guitar") / "1644mono"
    out = []
    for fn in sorted(cuts):
        c = cuts[fn]
        for midi, start, stop, tk in c["notes"]:
            s = int(c["string"])
            out.append(Take(f"classical/ord/s{s}_f{midi - OPEN_STRINGS[s]:02d}_{c['dyn']}_{tk}", "classical", "ord", c["dyn"],
                            int(midi), int(tk), str(root / fn), int(start), int(stop), s))
    return tuple(out)


# ------------------------------------------------------------------------------------------ loading
def rise(n: int) -> np.ndarray:
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / max(n, 1))


def envelope_db(m: np.ndarray, win: float = 0.05, hop: float = 0.01, sr: int = SR) -> np.ndarray:
    w, h = int(win * sr), int(hop * sr)
    c = np.concatenate([[0.0], np.cumsum(np.asarray(m, dtype=np.float64) ** 2)])
    st = np.arange(0, max(1, len(m) - w), h)
    return 10 * np.log10((c[np.minimum(st + w, len(m))] - c[st]) / w + 1e-30)


def _tail_end(m: np.ndarray) -> int:
    """End sample: the first point after the peak where the 50 ms level comes within 6 dB of the take's floor
    (3rd percentile of the level after the peak), + 50 ms; the whole take if it never gets there."""
    e = envelope_db(m)
    if len(e) < 12:
        return len(m)
    ip = int(np.argmax(e))
    floor = float(np.percentile(e[ip:], 3))
    below = np.nonzero(e[ip:] < floor + 6.0)[0]
    return len(m) if not len(below) else min(len(m), int((ip + below[0]) * 0.01 * SR + 0.05 * SR))


def dehiss(m: np.ndarray) -> np.ndarray:
    """Downward expander on the band above HISS_HZ, keyed by that band's own level against the take's hiss (the
    band's median level over 30..60 % of the take, where the string's upper partials are gone). The pluck's own
    brightness passes untouched; what is left when it has died away is turned down by HISS_CUT dB."""
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    if len(m) < int(0.5 * SR):
        return m
    hf = signal.sosfiltfilt(signal.butter(4, HISS_HZ, "high", fs=SR, output="sos"), m)
    w = int(0.01 * SR)
    env = np.sqrt(uniform_filter1d(hf ** 2, size=w, mode="nearest") + 1e-30)
    a, b = max(int(0.3 * SR), int(0.3 * len(m))), max(int(0.6 * len(m)), int(0.3 * SR) + w)
    floor = float(np.median(env[a:b])) if b - a > w else float(np.median(env[len(m) // 2:]))
    rel = 20 * np.log10(env / max(floor, 1e-9))
    cut = HISS_CUT * np.clip((HISS_HI - rel) / (HISS_HI - HISS_LO), 0.0, 1.0)
    cut = -maximum_filter1d(-cut, size=2 * w + 1, mode="nearest")        # open 10 ms early, close 10 ms late
    cut = uniform_filter1d(cut, size=2 * w, mode="nearest")
    return m - hf * (1.0 - 10 ** (-cut / 20.0))


_CACHE: OrderedDict = OrderedDict()
_CACHE_BYTES = [0]
CACHE_LIMIT = 700 << 20


def load(t: Take) -> np.ndarray:
    """The prepared take: mono float32 at 48 kHz (read-only)."""
    x = _CACHE.get(t.key)
    if x is not None:
        _CACHE.move_to_end(t.key)
        return x
    raw, sr = sf.read(t.path, start=t.start, stop=t.stop or None, dtype="float64", always_2d=True)
    m = convert_rate(raw.mean(axis=1), sr, SR).astype(np.float64)
    hp = HP_RATIO * midi_to_hz(t.midi) if t.pitched else 60.0
    m = signal.sosfiltfilt(signal.butter(4, hp, "high", fs=SR, output="sos"), m)
    a = np.abs(m)
    on = int(np.argmax(a > ONSET_THR * a.max()))
    m = m[max(0, on - int(PRE * SR)):]
    m = m[:_tail_end(m)].copy()
    if t.kind in ("ord", "hammer"):
        m = dehiss(m)
    fi = int(0.001 * SR)
    m[:fi] *= rise(fi)
    fo = int(np.clip(0.25 * len(m), 0.02 * SR, 0.5 * SR))
    m[len(m) - fo:] *= rise(fo)[::-1]
    x = np.ascontiguousarray(m, dtype=np.float32)
    x.flags.writeable = False
    _CACHE[t.key] = x
    _CACHE_BYTES[0] += x.nbytes
    while _CACHE_BYTES[0] > CACHE_LIMIT and len(_CACHE) > 1:
        _CACHE_BYTES[0] -= _CACHE.popitem(last=False)[1].nbytes
    return x


def raw_hiss(t: Take) -> np.ndarray:
    """The take prepared WITHOUT dehiss (for measuring the recording's hiss)."""
    global HISS_CUT
    keep, HISS_CUT = HISS_CUT, 0.0
    cached = _CACHE.pop(t.key, None)
    try:
        return np.array(load(t))
    finally:
        HISS_CUT = keep
        got = _CACHE.pop(t.key, None)
        if got is not None:
            _CACHE_BYTES[0] -= got.nbytes
        if cached is not None:
            _CACHE[t.key] = cached


def source_fingerprint() -> str:
    """Hash of this module and the cutter: calibration.json records it and the tests compare."""
    h = hashlib.sha1()
    for name in ("guitars_takes.py", "guitars_iowa.py"):
        h.update((Path(__file__).resolve().parent / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


# ------------------------------------------------------------------------------------------ measurement
BANDS = (200.0, 400.0, 800.0, 1600.0, 3200.0, 6400.0)      # edges of the colour bands (7 bands)


def band_levels(x: np.ndarray, t1: float = 0.4) -> list[float]:
    """Energy share (dB re the whole) of the 7 colour bands over the first t1 seconds."""
    f, P = signal.welch(np.asarray(x[: int(t1 * SR)], dtype=np.float64), SR, nperseg=min(4096, max(256, len(x))))
    tot = P.sum() + 1e-30
    edges = (0.0,) + BANDS + (SR / 2,)
    return [round(float(10 * np.log10(P[(f >= a) & (f < b)].sum() / tot + 1e-12)), 2) for a, b in zip(edges[:-1], edges[1:])]


def hiss_db(x: np.ndarray) -> float:
    """Level (dBFS) above 5 kHz in the middle of the take (30 % to 60 % of its length, at least 0.3 s in): the
    string's own upper partials are gone by then, what is left is the recording's hiss."""
    a, b = max(int(0.3 * SR), int(0.3 * len(x))), int(0.6 * len(x))
    if b - a < 2048:
        return -140.0
    h = signal.sosfilt(signal.butter(4, 5000.0, "high", fs=SR, output="sos"), np.asarray(x[a:b], dtype=np.float64))
    return float(10 * np.log10(np.mean(h[512:] ** 2) + 1e-30))


def ramp(pitch: float) -> tuple[float, float]:
    """(f1, f2): the colour ramp of a note at `pitch` rises from f1 to f2."""
    f1 = float(np.clip(2.0 * midi_to_hz(pitch), 250.0, 2000.0))
    return f1, float(min(max(4.0 * f1, 5000.0), 12000.0))


def tilt_sos(pitch: float, g_db: float) -> np.ndarray:
    """Three first-order high shelves (g/3 dB each) at 1/6, 3/6 and 5/6 of the way (in octaves) from f1 to f2:
    0 dB below f1, g dB above f2, a straight line in dB per octave between. Unity at DC."""
    f1, f2 = ramp(pitch)
    G = 10 ** (g_db / 3.0 / 40.0)                   # sqrt of one shelf's linear gain
    rows = []
    for u in (1 / 6, 3 / 6, 5 / 6):
        K = np.tan(np.pi * f1 * (f2 / f1) ** u / SR)
        d = 1.0 / G + K
        rows.append([(G + K) / d, (K - G) / d, 0.0, 1.0, (K - 1.0 / G) / d, 0.0])
    return np.array(rows)


MUTE_LP = 2.5              # palm mute: what lies above this x the fundamental is damped away


def mute_sos(pitch: float) -> np.ndarray:
    return signal.butter(2, float(np.clip(MUTE_LP * midi_to_hz(pitch), 250.0, 3000.0)), "low", fs=SR, output="sos")


def brightness(x: np.ndarray, pitch: float) -> float:
    """Energy under the colour ramp against the rest (dB) over the first 0.4 s of a note sounding at `pitch`."""
    f, P = signal.welch(np.asarray(x[: int(0.4 * SR)], dtype=np.float64), SR, nperseg=min(4096, max(256, len(x))))
    f1, f2 = ramp(pitch)
    r = np.clip(np.log(np.maximum(f, 1.0) / f1) / np.log(f2 / f1), 0.0, 1.0)
    return float(10 * np.log10(((P * r).sum() + 1e-30) / ((P * (1 - r)).sum() + 1e-30)))


def band_ramp(pitch: float) -> np.ndarray:
    """The colour ramp (0..1) at the centres of the 7 colour bands, for a note at `pitch`."""
    edges = (100.0,) + BANDS + (12800.0,)
    c = np.sqrt(np.array(edges[:-1]) * np.array(edges[1:]))
    f1, f2 = ramp(pitch)
    return np.clip(np.log(c / f1) / np.log(f2 / f1), 0.0, 1.0)


def measure(t: Take) -> dict:
    from core.analysis import lufs_momentary_max, measure_f0, peak_db
    x = load(t)
    st = np.stack([x, x], axis=1)
    e = envelope_db(x)
    ip = int(np.argmax(e))
    out = {"lufs": round(lufs_momentary_max(st), 2), "peak": round(peak_db(x), 2), "sec": round(len(x) / SR, 2)}
    for drop in (20, 40):
        below = np.nonzero(e[ip:] < e.max() - drop)[0]
        out[f"t{drop}"] = round(float(below[0]) * 0.01, 2) if len(below) else None
    if t.pitched:
        f0 = midi_to_hz(t.midi)
        dur = len(x) / SR

        def yin(t0, t1):
            r = measure_f0(st, f0, t0=t0, t1=min(t1, dur), method="yin", search_cents=170)
            return r["cents"], r.get("std_cents", 0.0)
        # The pitch of a take is the PERIOD of its waveform (YIN), as a tuner reads it: on the low strings of the
        # archtop and of the Iowa guitar the fundamental couples with the body and its spectral peak wanders by
        # 15-30 cents from one window to the next, while the period stays within 2 cents (README).
        if t.kind == "stac":
            out["cents"] = round(yin(0.02, 0.16)[0], 2)
            late = measure_f0(st, f0, t0=0.16, t1=min(0.30, dur), search_cents=170)
            out["cents_late"] = round(late["cents"], 1)        # once the string is stopped (the takes are not used)
        elif t.kind == "hammer":     # the highest hammer-ons die within 0.1 s: measure where the note sounds
            c, sd = yin(0.08, 1.2)
            out["cents"] = round(c, 2)
            if abs(c) > 50.0:
                out["bad"] = f"sounds {c:+.0f} cents from its name"
            elif sd > 30.0:
                out["bad"] = f"no steady pitch (+-{sd:.0f} cents)"
            elif out["t20"] is not None and out["t20"] < 0.6:      # every sound hammer-on rings 1 s or more to -20 dB
                out["bad"] = f"dies away in {out['t20']:.2f} s"
        else:
            out["cents"] = round(yin(0.10, 1.6)[0], 2)
            out["cents_e"] = round(yin(0.02, 0.22)[0], 2)     # a string plucked hard starts sharp: short notes use this
            lp = signal.sosfilt(mute_sos(t.midi), np.asarray(x[: int(0.5 * SR)], dtype=np.float64))
            rm = measure_f0(np.stack([lp, lp], axis=1), f0, t0=0.03, t1=min(0.45, dur), method="yin", search_cents=170)
            out["cents_m"] = round(rm["cents"], 2)            # ... and palm mutes this: the period of what the palm leaves
            flat = -20.0 if t.src == "classical" else 0.0     # the Iowa guitar is 0..55 cents flat: search around -20
            r = measure_f0(st, f0 * 2 ** (flat / 1200.0), t0=0.10, t1=min(1.6, dur), search_cents=70)
            out["cents_fft"] = round(r["cents"] + flat, 2)    # where the fundamental's spectral peak sits
        out["bands"] = band_levels(x)
        out["hiss"] = round(hiss_db(raw_hiss(t)), 1)
        out["b"] = round(brightness(x, t.midi + out["cents"] / 100.0), 2)
    return out
