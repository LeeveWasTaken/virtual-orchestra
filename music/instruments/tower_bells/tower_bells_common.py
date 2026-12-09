"""Shared building blocks of the tower_bells folder (tubular_bells, church_bell).

  modal_bank(...)       sum of exponentially decaying sinusoids, each stopped once ~100 dB down (numba)
  stable_rng(*keys)     deterministic generator from keys (crc32, stable across processes): fixed "character"
  damper_gain(...)      click-free gain curve for a damper that falls at a given sample
  end_fit(...)          smooth extra decay so a let-ring note reaches silence inside the allowed time
  safety_limiter(...)   transparent look-ahead peak limiter (idle on single notes; catches fff clusters)
  calibration I/O       calibration.json of this folder

Everything here is our own code. `safety_limiter` and the idea of `modal_bank` follow
music/instruments/bells/bells_common.py (copied and adapted, not imported: folders never import each other).
"""
from __future__ import annotations

import json
import zlib
from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit

from core import SR

HERE = Path(__file__).resolve().parent
CALIBRATION = HERE / "calibration.json"
LN1000 = 6.907755278982137        # ln(1000): T60 -> decay rate (amplitude ~ exp(-LN1000 t / T60))


# ------------------------------------------------------------------------------------------ modal synthesis
@njit(cache=True, fastmath=False)
def _modal_kernel(out, freqs, amp_l, amp_r, phase_l, phase_r, t60, start, sr):
    n = out.shape[0]
    for k in range(freqs.shape[0]):
        f = freqs[k]
        if f <= 0.0 or f >= 0.45 * sr:
            continue
        w = 2.0 * np.pi * f / sr
        r = np.exp(-LN1000 / (t60[k] * sr))
        cr = r * np.cos(w)
        ci = r * np.sin(w)
        zr_l = np.cos(phase_l[k]); zi_l = np.sin(phase_l[k])
        zr_r = np.cos(phase_r[k]); zi_r = np.sin(phase_r[k])
        al = amp_l[k]; ar = amp_r[k]
        s0 = start[k]
        nk = min(n, s0 + int(t60[k] * 1.75 * sr) + 16)      # ~105 dB down: stop
        for i in range(s0, nk):
            out[i, 0] += al * zi_l
            out[i, 1] += ar * zi_r
            t = zr_l * cr - zi_l * ci
            zi_l = zr_l * ci + zi_l * cr
            zr_l = t
            t = zr_r * cr - zi_r * ci
            zi_r = zr_r * ci + zi_r * cr
            zr_r = t


def modal_bank(n: int, freqs, amp_l, amp_r, t60, phase_l=None, phase_r=None, start=None) -> np.ndarray:
    """(n, 2) float64: sum_k amp_k * exp(-(t - t0_k) ln1000 / T60_k) * sin(2 pi f_k (t - t0_k) + phase_k), each mode
    starting at sample start_k (default 0). Modes at or above 0.45 x SR are skipped."""
    freqs = np.ascontiguousarray(freqs, dtype=np.float64)
    k = len(freqs)
    pl = np.zeros(k) if phase_l is None else np.ascontiguousarray(phase_l, dtype=np.float64)
    pr = pl if phase_r is None else np.ascontiguousarray(phase_r, dtype=np.float64)
    st = np.zeros(k, dtype=np.int64) if start is None else np.ascontiguousarray(start, dtype=np.int64)
    out = np.zeros((int(n), 2), dtype=np.float64)
    _modal_kernel(out, freqs, np.ascontiguousarray(amp_l, dtype=np.float64),
                  np.ascontiguousarray(amp_r, dtype=np.float64), pl, pr,
                  np.maximum(np.ascontiguousarray(t60, dtype=np.float64), 1e-3), st, float(SR))
    return out


# ------------------------------------------------------------------------------------------ helpers
def stable_rng(*keys) -> np.random.Generator:
    """A generator that depends only on `keys`: the fixed character of one tube / one bell (crc32, not the
    salted hash(), so it is the same in every process)."""
    return np.random.default_rng(zlib.crc32("|".join(str(k) for k in keys).encode()))


def rise(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def damper_gain(n: int, gate: int, t60: float, onset: float = 0.02) -> np.ndarray:
    """Gain: 1 until `gate`, then an exponential decay with the given T60 whose rate fades in over `onset`
    seconds (felt settling on the tube: no step in the slope, so no click)."""
    g = np.ones(n)
    if gate >= n:
        return g
    t = np.arange(n - gate) / SR
    on = max(onset, 1e-4)
    u = np.clip(t / on, 0.0, 1.0)
    ramp_int = np.where(t < on, on * (u ** 3 - 0.5 * u ** 4), on * 0.5 + (t - on))
    g[gate:] = np.exp(-(LN1000 / t60) * ramp_int)
    return g


def end_fit(n: int, n_avail: int, fade: float = 2.5) -> np.ndarray:
    """Gain that is 1 until `fade` seconds before n_avail, then falls smoothly (an accelerating exponential,
    -100 dB at n_avail) and stays 0 after it: a let-ring note always ends inside the time it is allowed."""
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
                   release: float = 0.12) -> tuple[np.ndarray, float]:
    """Transparent look-ahead peak limiter (stereo-linked). Silent below threshold - knee; it only catches
    dense fff clusters. Returns (y, max gain reduction dB). Adapted from bells/bells_common.safety_limiter."""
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


def interp_table(table: dict, x: float) -> float:
    """Linear interpolation in a {str(number): value} table (clamped at the ends)."""
    if not table:
        return 0.0
    ks = sorted(table, key=float)
    return float(np.interp(x, [float(k) for k in ks], [float(table[k]) for k in ks]))
