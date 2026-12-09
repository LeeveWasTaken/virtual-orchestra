"""Sample inventory, tuning measurement and the pre-tuned sample cache for the piano folder.

Source: VCSL "Chordophones/Zithers/Grand Piano, Steinway B" (CC0), close mics, 24-bit 44.1 kHz stereo.
  Sus/     JHPiano_Sus_Close_<note>_vl<2..4>_rr1.wav       key + sustain pedal down (sympathetic resonance)
  NoSus/   JHPiano_NoSus_Close_<note>_vl<2..4>_rr1.wav     key held, pedal up
  Rel/     JHPiano_NoSusRel_Close_<note>_vl<2..4>_rr1.wav  key-release noise (damper + action + residual)
Notes every 2 semitones (C D E F# G# A#), A#0 (22) .. G#7 (104); Rel only up to D6 (86). Names are standard
MIDI octaves (C4 = 60, verified by f0 measurement).

The cache (music/.cache/piano/, git-ignored) holds every sample converted 44.1 -> 48 kHz AND re-tuned to equal
temperament at its fundamental in ONE windowed-sinc pass (core.resample), trimmed to a maximum length with a
natural fade, DC removed. Arrays are memory-mapped at render time, so only the part a note needs is read.
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

import sys
_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core import SR  # noqa: E402
from core.paths import cache_dir, library  # noqa: E402
from core.resample import resample  # noqa: E402
from core.theory import name_to_midi  # noqa: E402

HERE = Path(__file__).resolve().parent
CALIB_PATH = HERE / "calibration.json"
LIB_SUBDIR = ("Chordophones", "Zithers", "Grand Piano, Steinway B")
SRC_SR = 44100
CACHE_VERSION = "p3"

# maximum kept length per articulation folder (s). Sus notes are recorded to the noise floor (5..40 s); a piano
# note held past ~12 s (5 bars at 96 BPM) is rare and far down; the cache keeps 16 s with an extra fade from 12 s.
CAP = {"Sus": 16.0, "NoSus": 2.5, "Rel": 2.0}
END_FADE = {"Sus": 4.0, "NoSus": 0.4, "Rel": 0.25}

_PAT = re.compile(r"JHPiano_(Sus|NoSus|NoSusRel)_Close_([A-G]#?-?\d)_vl(\d)_rr(\d)\.wav$")
_FOLDER = {"Sus": "Sus", "NoSus": "NoSus", "NoSusRel": "Rel"}


def lib_root() -> Path:
    return library("vcsl").joinpath(*LIB_SUBDIR)


def inventory() -> list[dict]:
    """Every usable sample: {"set": Sus|NoSus|Rel, "key": midi, "vl": 2..4, "file": relative path}."""
    root = lib_root()
    out = []
    for sub in ("Sus", "NoSus", "Rel"):
        for f in sorted((root / sub).glob("*.wav")):
            m = _PAT.match(f.name)
            if not m:
                continue
            out.append({"set": _FOLDER[m.group(1)], "key": name_to_midi(m.group(2)), "vl": int(m.group(3)),
                        "file": f"{sub}/{f.name}"})
    return out


def sample_id(s: dict) -> str:
    return f"{s['set']}/{s['key']}/vl{s['vl']}"


# ------------------------------------------------------------------------------------------------ measurement
def _spectrum(m: np.ndarray, sr: int, t0: float, t1: float):
    seg = m[int(t0 * sr):int(t1 * sr)]
    seg = seg - seg.mean()
    w = np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 8)))
    S = np.abs(np.fft.rfft(seg * w, nfft))
    return np.fft.rfftfreq(nfft, 1 / sr), 20 * np.log10(S + 1e-20)


def _local_peaks(f, S, floor):
    i = np.nonzero((S[1:-1] > S[:-2]) & (S[1:-1] >= S[2:]) & (S[1:-1] > floor))[0] + 1
    a, b, c = S[i - 1], S[i], S[i + 1]
    den = a - 2 * b + c
    p = np.where(den != 0, 0.5 * (a - c) / np.where(den != 0, den, 1), 0.0)
    return (i + p) * (f[1] - f[0]), b


def partial_fit(x: np.ndarray, nominal_hz: float, sr: int, t0: float = 0.12, t1: float = 2.0) -> dict:
    """Fundamental and inharmonicity of a piano tone from its partial series f_k = k f0 sqrt(1 + B k^2).
    1) comb search over (f0 within +-45 cents, B on a log grid): the candidate whose predicted partials land on
       the most spectral peak energy wins (robust to a weak, split or displaced fundamental);
    2) weighted least squares of (f_k / k)^2 = f0^2 + f0^2 B k^2 over the matched partials, outliers rejected."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    t1 = min(t1, len(m) / sr)
    f, S = _spectrum(m, sr, t0, t1)
    top = S.max()
    floor = top - 60
    pf, pm = _local_peaks(f, S, floor)
    if len(pf) < 2:
        return {"f0": float("nan"), "B": float("nan"), "n": 0}
    kmax = int(np.clip(8000.0 / nominal_hz, 3, 40))
    ks = np.arange(1, kmax + 1, dtype=float)
    c_grid = np.arange(-45, 45.5, 0.5)
    b_grid = np.concatenate([[0.0], np.geomspace(1e-5, 3e-2, 48)])
    F0 = nominal_hz * 2 ** (c_grid / 1200)                                     # (nc,)
    best = (-1.0, nominal_hz, 0.0)
    for B in b_grid:
        fk = F0[:, None] * ks[None, :] * np.sqrt(1 + B * ks[None, :] ** 2)     # (nc, K)
        j = np.clip(np.searchsorted(pf, fk), 1, len(pf) - 1)
        jl = np.where(np.abs(pf[j - 1] - fk) < np.abs(pf[j] - fk), j - 1, j)
        dc = np.abs(1200 * np.log2(pf[jl] / fk))
        w = np.where((dc < 6.0) & (fk < 0.45 * sr), pm[jl] - floor, 0.0)
        sc = w.sum(axis=1)
        i = int(np.argmax(sc))
        if sc[i] > best[0]:
            best = (float(sc[i]), float(F0[i]), float(B))
    _, f0, B = best
    # refine on the matched partials
    pts = []
    for k in ks:
        fk = k * f0 * np.sqrt(1 + B * k * k)
        if fk > 0.45 * sr:
            break
        j = int(np.argmin(np.abs(pf - fk)))
        if abs(1200 * np.log2(pf[j] / fk)) < 8.0:
            pts.append((k, pf[j], pm[j]))
    if len(pts) < 2:
        return {"f0": f0, "B": B, "n": len(pts), "rms_res_cents": float("nan")}
    k = np.array([p[0] for p in pts], float)
    y = (np.array([p[1] for p in pts]) / k) ** 2
    w = 10 ** ((np.array([p[2] for p in pts]) - top) / 40)          # sqrt of amplitude: favour strong partials
    keep = np.ones(len(k), bool)
    a, b = f0 ** 2, f0 ** 2 * B
    res = np.zeros(len(k))
    for _ in range(4):
        if keep.sum() >= 3:
            A = np.stack([np.ones(keep.sum()), k[keep] ** 2], axis=1)
            sol, *_ = np.linalg.lstsq(A * w[keep, None], y[keep] * w[keep], rcond=None)
            a, b = float(sol[0]), float(max(sol[1], 0.0))
        pred = a + b * k ** 2
        res = 1200 * np.log2(np.sqrt(y) / np.sqrt(pred))
        new = np.abs(res) < max(2.5, 2.5 * np.median(np.abs(res[keep])))
        if new.sum() < 2 or np.array_equal(new, keep):
            break
        keep = new
    f0 = float(np.sqrt(a))
    B = float(np.clip(b / a, 0.0, 0.05))
    return {"f0": f0, "B": B, "n": int(keep.sum()), "rms_res_cents": float(np.sqrt(np.mean(res[keep] ** 2)))}


def read_src(path: Path) -> np.ndarray:
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    assert sr == SRC_SR, (path, sr)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x[:, :2]


# ------------------------------------------------------------------------------------------------ cache
@lru_cache(maxsize=1)
def calibration() -> dict:
    if not CALIB_PATH.exists():
        raise FileNotFoundError(f"{CALIB_PATH} missing: run python music/instruments/piano/piano_calib.py")
    return json.loads(CALIB_PATH.read_text(encoding="utf-8"))


def _cache_path(s: dict, tune_cents: float) -> Path:
    h = hashlib.sha1(f"{s['file']}|{tune_cents:.3f}|{CAP[s['set']]}|{END_FADE[s['set']]}|{CACHE_VERSION}".encode()).hexdigest()[:16]
    return cache_dir("piano") / f"{s['set']}_{s['key']}_vl{s['vl']}_{h}.npy"


def build_cached(s: dict, tune_cents: float) -> Path:
    """Convert + re-tune (+tune_cents raises the pitch) + trim one sample into the cache. Returns the path."""
    cp = _cache_path(s, tune_cents)
    if cp.exists():
        return cp
    x = read_src(lib_root() / s["file"])
    cap = CAP[s["set"]]
    step = (SRC_SR / SR) * 2.0 ** (tune_cents / 1200.0)
    n_out = int(min(cap * SR, np.floor((len(x) - 1) / step)))
    y = resample(x, step, out_len=n_out, start=0.0).astype(np.float64)
    y -= y.mean(axis=0, keepdims=True) * (np.abs(y.mean(axis=0)) > 1e-5)
    # natural end: an extra exponential fade over the last END_FADE seconds (-30 dB) and a 20 ms cosine to zero
    nf = min(len(y), int(END_FADE[s["set"]] * SR))
    if nf > 0:
        t = np.linspace(0.0, 1.0, nf)
        y[-nf:] *= (10 ** (-30 * t / 20))[:, None]
        z = min(nf, int(0.02 * SR))
        y[-z:] *= (0.5 + 0.5 * np.cos(np.pi * np.arange(z) / z))[:, None]
    tmp = cp.with_suffix(".tmp.npy")
    np.save(tmp, y.astype(np.float32))
    tmp.replace(cp)
    return cp


_MM: dict[str, np.ndarray] = {}


def load(sid: str) -> np.ndarray:
    """Memory-mapped, pre-tuned 48 kHz stereo float32 sample for a sample id (e.g. 'Sus/60/vl3')."""
    a = _MM.get(sid)
    if a is not None:
        return a
    cal = calibration()["samples"][sid]
    s = {"set": cal["set"], "key": cal["key"], "vl": cal["vl"], "file": cal["file"]}
    cp = build_cached(s, cal["tune_cents"])
    a = np.load(cp, mmap_mode="r")
    _MM[sid] = a
    return a
