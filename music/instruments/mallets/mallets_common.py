"""Shared building blocks of the mallets folder (xylophone, marimba, vibraphone).

  rise(n)                 raised-cosine 0 -> 1 ramp
  damper_gain(...)        click-free gain curve for a damper that falls at a given sample (vibraphone pedal)
  end_fit(...)            smooth extra decay so a let-ring note ends inside the time it is allowed
  safety_limiter(...)     transparent look-ahead peak limiter (idle on single notes; catches fff clusters)
  calibration I/O         calibration.json of this folder
  interp_table(...)       linear interpolation in a {pitch: value} table

Everything here is our own code. damper_gain, end_fit and safety_limiter are copied from
music/instruments/tower_bells/tower_bells_common.py (which adapted bells/bells_common.py); folders never import
each other, so they are copied, not imported.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit

from core import SR

HERE = Path(__file__).resolve().parent
CALIBRATION = HERE / "calibration.json"
LN1000 = 6.907755278982137        # ln(1000): T60 -> decay rate (amplitude ~ exp(-LN1000 t / T60))


def rise(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def damper_gain(n: int, gate: int, t60: float, onset: float = 0.02) -> np.ndarray:
    """Gain: 1 until `gate`, then an exponential decay with the given T60 whose rate fades in over `onset`
    seconds (felt settling on the bars: no step in the slope, so no click)."""
    g = np.ones(n)
    if gate >= n:
        return g
    t = np.arange(n - gate) / SR
    on = max(onset, 1e-4)
    u = np.clip(t / on, 0.0, 1.0)
    ramp_int = np.where(t < on, on * (u ** 3 - 0.5 * u ** 4), on * 0.5 + (t - on))
    g[gate:] = np.exp(-(LN1000 / t60) * ramp_int)
    return g


def end_fit(n: int, n_avail: int, fade: float = 1.5) -> np.ndarray:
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
    dense fff clusters. Returns (y, max gain reduction dB)."""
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
    """Linear interpolation in a {str(number): value} table (clamped at the ends). Empty table -> 0."""
    if not table:
        return 0.0
    ks = sorted(table, key=float)
    return float(np.interp(x, [float(k) for k in ks], [float(table[k]) for k in ks]))
