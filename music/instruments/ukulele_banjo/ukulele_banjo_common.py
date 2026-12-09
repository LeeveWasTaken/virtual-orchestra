"""Shared building blocks of the ukulele_banjo folder.

  calibration I/O         calibration.json of this folder
  tilt_sos / tilt_db      the force filter: a spectral tilt above the fundamental (softer pluck = duller)
  band_spectrum           a take's K-weighted power in log-spaced bands (to keep filters loudness-neutral)
  end_fit                 smooth extra decay so a ringing note ends inside the buffer
  safety_limiter          transparent look-ahead peak limiter (idle on single notes and ordinary chords)

Everything here is our own code. end_fit and safety_limiter are copied from music/instruments/mallets/
mallets_common.py (folders never import each other).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.dsp import biquad

HERE = Path(__file__).resolve().parent
CALIBRATION = HERE / "calibration.json"
LN1000 = 6.907755278982137        # ln(1000): T60 -> decay rate (amplitude ~ exp(-LN1000 t / T60))


# ------------------------------------------------------------------------------------------ calibration
@lru_cache(maxsize=4)
def _calib_cached(mtime: float) -> dict:
    return json.loads(CALIBRATION.read_text(encoding="utf-8"))


def load_calibration() -> dict:
    if not CALIBRATION.exists():
        return {}
    return _calib_cached(CALIBRATION.stat().st_mtime)


def save_calibration_section(name: str, data) -> None:
    cur = json.loads(CALIBRATION.read_text(encoding="utf-8")) if CALIBRATION.exists() else {}
    cur[name] = data
    with open(CALIBRATION, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(cur, indent=1, sort_keys=True) + "\n")
    _calib_cached.cache_clear()


# ------------------------------------------------------------------------------------------ force filter
def tilt_sos(f0_hz: float, slope_db_oct: float, pivot: float, octaves: float) -> np.ndarray:
    """The force filter: flat up to pivot x the fundamental, then `slope_db_oct` dB per octave for `octaves`
    octaves, flat above. Built from wide high shelves two octaves apart (each carries the slope of its two
    octaves); shelves that would lie above 0.4 x the sample rate are left out. Minimum phase: no pre-ringing."""
    rows = []
    j = 0
    left = float(octaves)
    while left > 1e-9:
        span = min(2.0, left)
        fc = pivot * f0_hz * 2.0 ** (2.0 * j + 0.5 * span)
        if fc >= 0.4 * SR:
            break
        rows.append(biquad("highshelf", fc, 0.5, slope_db_oct * span))
        left -= span
        j += 1
    return np.concatenate(rows) if rows else np.zeros((0, 6))


def tilt_db(freqs: np.ndarray, f0_hz: float, slope_db_oct: float, pivot: float, octaves: float) -> np.ndarray:
    """Magnitude response of tilt_sos at `freqs`, dB."""
    sos = tilt_sos(f0_hz, slope_db_oct, pivot, octaves)
    if not len(sos):
        return np.zeros(len(np.atleast_1d(freqs)))
    _, h = signal.sosfreqz(sos, worN=np.asarray(freqs, dtype=float), fs=SR)
    return 20 * np.log10(np.abs(h) + 1e-12)


# K-weighting (BS.1770) as a magnitude curve, for loudness sums over spectra
_K_SOS = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])
BAND_EDGES = np.geomspace(40.0, 0.49 * SR, 241)
BAND_F = np.sqrt(BAND_EDGES[:-1] * BAND_EDGES[1:])


def k_power(freqs: np.ndarray) -> np.ndarray:
    _, h = signal.sosfreqz(_K_SOS, worN=np.asarray(freqs, dtype=float), fs=SR)
    return np.abs(h) ** 2


def band_spectrum(x: np.ndarray, n0: int, seconds: float = 0.4) -> np.ndarray:
    """Power of x[n0 : n0 + seconds] (mono sum of both channels' power) in the BAND_EDGES bands."""
    seg = np.asarray(x[n0: n0 + int(seconds * SR)], dtype=np.float64)
    if seg.ndim == 1:
        seg = seg[:, None]
    nfft = 1 << int(np.ceil(np.log2(max(len(seg), 1024))))
    P = (np.abs(np.fft.rfft(seg, nfft, axis=0)) ** 2).sum(axis=1)
    f = np.fft.rfftfreq(nfft, 1 / SR)
    idx = np.searchsorted(BAND_EDGES, f) - 1
    ok = (idx >= 0) & (idx < len(BAND_F))
    return np.bincount(idx[ok], weights=P[ok], minlength=len(BAND_F))


def loudness_change_db(bands: np.ndarray, step: float, gain_db_at) -> float:
    """K-weighted loudness change (dB) of a take with band powers `bands`, played at `step` (its frequencies
    multiplied by step), through a filter whose gain in dB at the OUTPUT frequencies is gain_db_at(f)."""
    fo = BAND_F * step
    ok = fo < 0.49 * SR
    k = k_power(fo[ok])
    g = 10.0 ** (np.asarray(gain_db_at(fo[ok])) / 10.0)
    den = float(np.sum(bands[ok] * k))
    if den <= 0:
        return 0.0
    return float(10.0 * np.log10(np.sum(bands[ok] * k * g) / den))


# ------------------------------------------------------------------------------------------ envelopes
def rise(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def end_fit(n: int, n_avail: int, fade: float = 1.0) -> np.ndarray:
    """Gain that is 1 until `fade` seconds before n_avail, then falls smoothly (an accelerating exponential,
    -100 dB at n_avail) and stays 0 after it: a ringing note always ends inside the time it is allowed."""
    g = np.ones(n)
    nf = max(16, min(int(fade * SR), n_avail))
    a = max(0, n_avail - nf)
    if a >= n:
        return g
    u = np.clip((np.arange(a, n) - a) / nf, 0.0, 1.0)
    g[a:] = np.where(u < 1.0, 10 ** (-100.0 * u ** 2 / 20.0), 0.0)
    return g


@njit(cache=True)
def _release_smooth(g, coef):
    out = np.empty_like(g)
    cur = 1.0
    for i in range(g.shape[0]):
        v = g[i]
        if v < cur:
            cur = v
        else:
            cur = coef * cur + (1.0 - coef) * v
        out[i] = cur
    return out


def safety_limiter(x: np.ndarray, threshold_db: float = -1.5, knee_db: float = 1.0, lookahead: float = 0.004,
                   release: float = 0.08) -> tuple[np.ndarray, float]:
    """Transparent look-ahead peak limiter (stereo-linked). Silent below threshold - knee; it only catches
    dense fff chords. Returns (y, max gain reduction dB)."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    pk = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    lo = 10 ** ((threshold_db - knee_db) / 20.0)
    if len(pk) == 0 or pk.max() <= lo:
        return x, 0.0
    thr = 10 ** (threshold_db / 20.0)
    lvl = 20 * np.log10(np.maximum(pk, 1e-12))
    over = lvl - threshold_db
    gr = np.where(over <= -knee_db, 0.0, np.where(over >= knee_db, over, (over + knee_db) ** 2 / (4 * knee_db)))
    g = 10 ** (-gr / 20.0)
    g = np.minimum(g, np.where(pk > thr, thr / np.maximum(pk, 1e-12), 1.0))
    la = max(2, int(lookahead * SR))
    g = minimum_filter1d(g, size=2 * la + 1, mode="nearest")
    g = _release_smooth(g, float(np.exp(-1.0 / (release * SR))))
    g = uniform_filter1d(g, size=la, mode="nearest")
    g = np.minimum(g, 1.0)
    y = x * (g[:, None] if x.ndim == 2 else g)
    return y, float(-20 * np.log10(max(g.min(), 1e-12)))
