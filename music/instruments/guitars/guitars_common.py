"""Shared building blocks of the guitars folder.

  rise(n)                 raised-cosine 0 -> 1 ramp
  stop_gain(...)          click-free gain curve of a string being stopped (finger or palm coming down)
  end_fit(...)            smooth extra decay so a ringing note ends inside the time it is allowed
  safety_limiter(...)     transparent look-ahead peak limiter (idle on single notes; catches fff strums)
  calibration I/O         calibration.json of this folder (one take per line, so diffs stay readable)

Everything here is our own code. stop_gain (there: damper_gain), end_fit and safety_limiter are copied from
music/instruments/mallets/mallets_common.py: folders never import each other, so they are copied.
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


def stop_gain(n: int, gate: int, t60: float, onset: float = 0.012) -> np.ndarray:
    """Gain: 1 until `gate`, then an exponential decay with the given T60 whose rate fades in over `onset`
    seconds (the finger settling on the string: no step in the slope, so no click)."""
    g = np.ones(n)
    if gate >= n:
        return g
    gate = max(0, gate)
    t = np.arange(n - gate) / SR
    on = max(onset, 1e-4)
    u = np.clip(t / on, 0.0, 1.0)
    ramp_int = np.where(t < on, on * (u ** 3 - 0.5 * u ** 4), on * 0.5 + (t - on))
    g[gate:] = np.exp(-(LN1000 / t60) * ramp_int)
    return g


def end_fit(n: int, n_avail: int, fade: float = 1.5) -> np.ndarray:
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
                   release: float = 0.10) -> tuple[np.ndarray, float]:
    """Transparent look-ahead peak limiter. Silent below threshold - knee; it only catches dense fff strums.
    Returns (y, max gain reduction dB)."""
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


def _dump(obj, depth: int = 0) -> str:
    """JSON with the two outer levels on their own lines and everything below compact: one take per line."""
    if isinstance(obj, dict) and depth < 2 and obj:
        pad = " " * (depth + 1)
        inner = ",\n".join(f"{pad}{json.dumps(str(k))}: {_dump(v, depth + 1)}" for k, v in sorted(obj.items(), key=lambda kv: str(kv[0])))
        return "{\n" + inner + "\n" + " " * depth + "}"
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def save_calibration_section(name: str, data) -> None:
    cur = json.loads(CALIBRATION.read_text(encoding="utf-8")) if CALIBRATION.exists() else {}
    cur[name] = data
    with open(CALIBRATION, "w", encoding="utf-8", newline="\n") as f:
        f.write(_dump(cur) + "\n")
    _calib_cached.cache_clear()
