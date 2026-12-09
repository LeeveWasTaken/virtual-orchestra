"""The samples of the mallets folder: inventory, preprocessing, alignment and per-take measurements.

Sources (CC0, see README): VCSL "Idiophones/Struck Idiophones/" Xylophone, Marimba, Vibraphone.
VSCO 2 CE "Percussion/Xylo" (8 files) and "Percussion/Marimba" (10) are byte-identical (md5) to the VCSL
Medium-ff xylophone and loud marimba takes: they add nothing and are not used.

Every file sounds ONE OCTAVE ABOVE ITS NAME (measured; VSCO's own SFZ maps them the same way):
  xylophone   Xylo_<Hard|Medium|Soft>_<note>_<pp|ff>_01_far.wav       8 bars  G4..C8 sounding (67..108)
  marimba     Marimba_hit_Outrigger_<note>_<soft|med|loud>_01.wav     10 bars F2..C7 sounding (41..96)
              ("Outrigger" is the microphone position in VCSL's naming, not a mallet)
  vibraphone  Vibes_<hard|soft>_<note>_v<1|2|3>_rr<n>_Main.wav        11 bars F3..E6 sounding (53..88)
              Vibes_bowed_<note>_rr1_Main.wav                         6 bars A3 E4 G4 D5 A5 E6

processed(take): zero-phase high-pass at HP_RATIO x the bar's fundamental (rumble, room, sympathetic low bars:
the marimba's upper takes carry 70-160 Hz rumble only 4-20 dB under the note), leading silence trimmed to 1.5 ms
before the onset (bowed: 20 ms before the bow becomes audible), optional alignment shift (layers of one bar are
aligned to its loudest layer so a velocity crossfade sums coherently), and the tail faded where the decay meets
the recording's noise floor.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_momentary_max, measure_f0, peak_db, spectral_centroid
from core.paths import library
from core.samples import load_sample
from core.theory import midi_to_hz, name_to_midi

DIR = ("Idiophones", "Struck Idiophones")
OCTAVE = 12                 # sounding = file name + 12 (measured on every file)
HP_RATIO = 0.6              # high-pass corner / fundamental
PROC_VERSION = "p1"         # bump when processed() changes (keys of anything derived from it)

# dynamic position of each recorded layer on the d = velocity/127 axis (pp ~0.3, mf ~0.58, ff ~0.85)
LAYER_POS = {
    "xylophone": {"pp": 0.30, "ff": 0.85},
    "marimba": {"soft": 0.30, "med": 0.58, "loud": 0.85},
    "vibraphone": {"v1": 0.30, "v2": 0.58, "v3": 0.85, "bowed": 0.60},
}


# Takes left out, with the measurement that excluded them (mallets_calibrate.py prints the numbers again):
EXCLUDE = {
    # named G3 (G4 sounding) but plays F#4 + 13 cents: -86.8 cents from G4, correlation with its ff partner 0.01
    "xylophone/hard/Xylo_Hard_G3_pp_01_far": "misnamed: sounds F#4, not G4",
    # the F3 bar (all four takes): fundamental 14-29 dB UNDER the bar's third mode (1.9 kHz) and decaying
    # 20+ dB per second faster than its neighbours (resonator closed or the bar touched); F3..G#3 are played by
    # the A3 bar shifted down 1-4 semitones instead
    "vibraphone/hard/Vibes_hard_F2_v2_rr1_Main": "F3 bar: fundamental 29 dB under the 3rd mode",
    "vibraphone/hard/Vibes_hard_F2_v3_rr1_Main": "F3 bar: fundamental 28 dB under the 3rd mode",
    "vibraphone/soft/Vibes_soft_F2_v1_rr1_Main": "F3 bar: fundamental 14 dB under the 3rd mode",
    "vibraphone/soft/Vibes_soft_F2_v2_rr1_Main": "F3 bar: fundamental 27 dB under the 3rd mode",
}


@dataclass(frozen=True)
class Take:
    key: str          # "xylophone/hard/Xylo_Hard_C4_ff_01_far"
    path: str
    inst: str         # xylophone | marimba | vibraphone
    mallet: str       # hard|medium|soft (xylophone), soft|hard|bow (vibraphone), default (marimba)
    layer: str        # pp|ff, soft|med|loud, v1|v2|v3|bowed
    bar: int          # nominal sounding MIDI note of the bar (file name + 12)

    @property
    def pos(self) -> float:
        return LAYER_POS[self.inst][self.layer]

    @property
    def bowed(self) -> bool:
        return self.layer == "bowed"


def _note(name: str) -> int:
    return name_to_midi(re.search(r"_([A-G]#?\d)_", name).group(1)) + OCTAVE


@lru_cache(maxsize=1)
def inventory() -> tuple[Take, ...]:
    """The takes the instruments use (EXCLUDE removed)."""
    return tuple(t for t in all_takes() if t.key not in EXCLUDE)


@lru_cache(maxsize=1)
def all_takes() -> tuple[Take, ...]:
    root = library("vcsl").joinpath(*DIR)
    out: list[Take] = []
    for m in ("Hard", "Medium", "Soft"):
        for p in sorted((root / "Xylophone" / f"{m} Mallets").glob(f"Xylo_{m}_*_*_01_far.wav")):
            dyn = p.stem.split("_")[3]
            out.append(Take(f"xylophone/{m.lower()}/{p.stem}", str(p), "xylophone", m.lower(), dyn, _note(p.name)))
    for p in sorted((root / "Marimba").glob("Marimba_hit_Outrigger_*_*_01.wav")):
        dyn = p.stem.split("_")[4]
        out.append(Take(f"marimba/default/{p.stem}", str(p), "marimba", "default", dyn, _note(p.name)))
    for m in ("Hard", "Soft"):
        for p in sorted((root / "Vibraphone" / f"{m} Mallets").glob(f"Vibes_{m.lower()}_*_v*_rr*_Main.wav")):
            v = p.stem.split("_")[3]
            out.append(Take(f"vibraphone/{m.lower()}/{p.stem}", str(p), "vibraphone", m.lower(), v, _note(p.name)))
    for p in sorted((root / "Vibraphone" / "Bowed").glob("Vibes_bowed_*_rr1_Main.wav")):
        out.append(Take(f"vibraphone/bow/{p.stem}", str(p), "vibraphone", "bow", "bowed", _note(p.name)))
    return tuple(out)


def takes_by_key() -> dict[str, Take]:
    return {t.key: t for t in inventory()}


# ------------------------------------------------------------------------------------------ preprocessing
def envelope_db(m: np.ndarray, win: float = 0.05, hop: float = 0.01) -> np.ndarray:
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(m.astype(np.float64) ** 2)])
    starts = np.arange(0, max(1, len(m) - w), h)
    return 10 * np.log10((c[np.minimum(starts + w, len(m))] - c[starts]) / w + 1e-30)


def _tail_end(m: np.ndarray) -> int:
    """End sample: the first point after the peak where the 50 ms envelope comes within 6 dB of the recording's
    noise floor (3rd percentile of the envelope after the peak), + 50 ms."""
    e = envelope_db(m)
    ip = int(np.argmax(e))
    floor = float(np.percentile(e[ip:], 3)) if len(e) > ip + 10 else float(e[-1])
    below = np.nonzero(e[ip:] < floor + 6.0)[0]
    return len(m) if not len(below) else min(len(m), int((ip + below[0]) * 0.01 * SR + 0.05 * SR))


@lru_cache(maxsize=160)
def _trimmed(path: str, bar: int, bowed: bool) -> tuple[np.ndarray, float]:
    """(high-passed audio from just before the onset to the noise floor, signal-to-noise ratio of the file in
    dB: loudest 100 ms against the 2nd percentile of all non-silent 100 ms windows)."""
    x = np.asarray(load_sample(path), dtype=np.float64)
    sos = signal.butter(4, HP_RATIO * midi_to_hz(bar), "high", fs=SR, output="sos")
    x = signal.sosfiltfilt(sos, x, axis=0)
    e = envelope_db(x.mean(axis=1), 0.1, 0.02)
    snr = float(e.max() - np.percentile(e[e > -200], 2))
    a = np.abs(x).max(axis=1)
    thr, pre = (0.01, 0.02) if bowed else (0.05, 0.0015)
    on = int(np.argmax(a > thr * a.max()))
    x = x[max(0, on - int(pre * SR)):]
    return x[:_tail_end(x.mean(axis=1))].copy(), snr


@lru_cache(maxsize=160)
def processed(path: str, bar: int, bowed: bool = False, shift: int = 0) -> np.ndarray:
    """High-passed, onset-trimmed, aligned (shift > 0 delays, < 0 advances), tail-faded: (n, 2) float32."""
    x = _trimmed(path, bar, bowed)[0].copy()
    if shift > 0:
        x = np.concatenate([np.zeros((shift, 2)), x])
    elif shift < 0:
        x = x[-shift:].copy()
    fi = int((0.02 if bowed else 0.0008) * SR)
    x[:fi] *= rise(fi)[:, None]
    fo = int(np.clip(0.3 * len(x), 0.04 * SR, 0.8 * SR))
    x[len(x) - fo:] *= rise(fo)[::-1][:, None]
    return np.ascontiguousarray(x, dtype=np.float32)


def rise(n: int) -> np.ndarray:
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / max(n, 1))


def align_lag(ref: np.ndarray, x: np.ndarray, f0: float) -> int:
    """Lag (samples) that best aligns x to ref around the fundamental, over the first 40 ms (search limited to
    0.6 period and 1.5 ms: the trimmed onsets already agree to a fraction of a period)."""
    sos = signal.butter(2, [f0 / 1.5, min(f0 * 1.5, 0.45 * SR)], "band", fs=SR, output="sos")
    n = int(0.04 * SR)
    a = signal.sosfilt(sos, ref[:n].mean(axis=1))
    b = signal.sosfilt(sos, x[:n].mean(axis=1))
    m = max(1, int(min(0.6 * SR / f0, 0.0015 * SR)))
    lags = np.arange(-m, m + 1)
    cc = [np.dot(a[max(0, L):n + min(0, L)], b[max(0, -L):n - max(0, L)]) for L in lags]
    return int(lags[int(np.argmax(cc))])


def bow_region(x: np.ndarray) -> tuple[float, float, float]:
    """Bowed take: (loop start s, loop end s, bow end s). The bow end is the last time the 200 ms envelope is
    within 4 dB of its maximum; the loop is the steady part from 0.5 s after it first gets there to 0.3 s
    before the bow end."""
    e = envelope_db(x.mean(axis=1), win=0.2, hop=0.01)
    ok = np.nonzero(e >= e.max() - 4.0)[0]
    first, last = ok[0] * 0.01 + 0.1, ok[-1] * 0.01 + 0.1
    return first + 0.5, last - 0.3, last


# ------------------------------------------------------------------------------------------ measurement
def measure_take(t: Take) -> dict:
    x = processed(t.path, t.bar, t.bowed)
    snr = _trimmed(t.path, t.bar, t.bowed)[1]
    f0 = midi_to_hz(t.bar)
    if t.bowed:
        a, b, bow_end = bow_region(x)
        m = measure_f0(x, f0, t0=1.0, t1=min(3.0, b), search_cents=150)
    else:
        m = measure_f0(x, f0, t0=0.03, t1=min(0.6, len(x) / SR), search_cents=150)
    out = {"bar": t.bar, "mallet": t.mallet, "layer": t.layer, "cents": round(m["cents"], 2),
           "root": round(t.bar + m["cents"] / 100.0, 4), "f0_method": m["method"],
           "lufs_mmax": round(lufs_momentary_max(x), 2), "peak_db": round(peak_db(x), 2),
           "centroid_hz": round(spectral_centroid(x[: int(0.25 * SR)]), 1),
           "seconds": round(len(x) / SR, 2), "snr_db": round(snr, 1)}
    if t.bowed:
        out.update({"loop_a": round(a, 3), "loop_b": round(b, 3), "bow_end": round(bow_end, 3)})
    else:
        e = envelope_db(x.mean(axis=1))
        below = np.nonzero(e < e.max() - 40.0)[0]
        out["t40_s"] = round(float(below[0]) * 0.01, 2) if len(below) else None
    return out


def measure_all() -> dict:
    """Per take: pitch, loudness, peak, brightness, length, noise floor; per bar and mallet: alignment of the
    layers to the loudest layer and the correlation of neighbouring (aligned, loudness-normalised) layers."""
    takes = inventory()
    meas = {t.key: measure_take(t) for t in all_takes()}
    for k, why in EXCLUDE.items():
        meas[k]["excluded"] = why
    groups: dict = {}
    for t in takes:
        if not t.bowed:
            groups.setdefault((t.inst, t.mallet, t.bar), []).append(t)
    pairs = {}
    for (inst, mallet, bar), ts in groups.items():
        ts = sorted(ts, key=lambda t: t.pos)
        ref = ts[-1]
        xr = processed(ref.path, ref.bar)
        for t in ts[:-1]:
            meas[t.key]["shift"] = align_lag(xr, processed(t.path, t.bar), midi_to_hz(bar))
        meas[ref.key]["shift"] = 0
        n = int(0.4 * SR)
        for a, b in zip(ts[:-1], ts[1:]):
            xa = processed(a.path, a.bar, False, meas[a.key]["shift"])[:n].mean(axis=1).astype(np.float64)
            xb = processed(b.path, b.bar, False, meas[b.key]["shift"])[:n].mean(axis=1).astype(np.float64)
            k = min(len(xa), len(xb))
            rho = float(np.dot(xa[:k], xb[:k]) / np.sqrt(np.dot(xa[:k], xa[:k]) * np.dot(xb[:k], xb[:k]) + 1e-30))
            pairs[f"{inst}/{mallet}/{bar}:{a.layer}-{b.layer}"] = round(rho, 3)
    return {"takes": meas, "pairs": pairs, "version": PROC_VERSION}
