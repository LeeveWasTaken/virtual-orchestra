"""Shared building blocks of the folk folder (kalimba, mbira, dan tranh, folk harp, psaltery, strumstick, balafon).

  rise(n)                 raised-cosine 0 -> 1 ramp
  damper_gain(...)        click-free gain curve for a finger / palm / hand that stops a string or tine
  end_fit(...)            smooth extra decay so a let-ring note ends inside the time it is allowed
  safety_limiter(...)     transparent look-ahead peak limiter (idle on single notes; catches fff clusters)
  loop_extend(...)        equal-power crossfade loop (the bowed psaltery beyond its recorded stroke)
  resample_var(...)       windowed-sinc resampling along an arbitrary read position (pitch glides, bends, vibrato)
  glide_positions(...)    read positions for a pitch offset that decays exponentially (a plucked string's twang)
  calibration I/O         calibration.json of this folder
  interp_table(...)       linear interpolation in a {pitch: value} table

Everything here is our own code. rise, damper_gain, end_fit, safety_limiter and the calibration helpers are copied
from music/instruments/mallets/mallets_common.py (folders never import each other). resample_var uses the same
kernel as core/resample.py (Kaiser-windowed sinc, 32 zero crossings), read at positions given per output sample.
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
    seconds (a finger settling on the string: no step in the slope, so no click)."""
    g = np.ones(n)
    if gate >= n:
        return g
    gate = max(gate, 0)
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


def loop_extend(x: np.ndarray, a: int, b: int, need: int, xf: int) -> np.ndarray:
    """x[:b], then x[a:b] again and again until `need` samples; every junction is an equal-power crossfade of
    xf samples (at most half the loop): for sustaining a bowed note beyond the recorded stroke."""
    if need <= b:
        return x[:need]
    xf = max(16, min(xf, (b - a) // 2))
    u = (np.arange(xf) + 0.5) / xf
    w_in, w_out = np.sin(0.5 * np.pi * u)[:, None], np.cos(0.5 * np.pi * u)[:, None]
    seg = x[a:b]
    junction = x[b - xf:b] * w_out + seg[:xf] * w_in
    middle = seg[xf:len(seg) - xf]
    out, n = [x[:b - xf]], b - xf
    while n < need:
        out += [junction, middle]
        n += xf + len(middle)
    return np.concatenate(out)[:need]


# ------------------------------------------------------------------------------------------ variable-rate resampling
_ZC, _RES, _BETA = 32, 512, 9.0


def _make_table():
    x = np.arange(_ZC * _RES + 2) / _RES
    win = np.kaiser(2 * len(x) - 1, _BETA)[len(x) - 1:]
    t = np.sinc(x) * win
    t[x >= _ZC] = 0.0
    return t.astype(np.float64)


_TABLE = _make_table()


@njit(cache=True, fastmath=True)
def _var_core(x, pos, table, zc, res, cutoff):
    n, ch = x.shape
    m = pos.shape[0]
    out = np.zeros((m, ch), dtype=np.float32)
    half = zc / cutoff
    for i in range(m):
        p = pos[i]
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        acc0 = 0.0
        acc1 = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * cutoff)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            w = table[i0] + (table[i0 + 1] - table[i0]) * (fi - i0)
            acc0 += w * x[j, 0]
            if ch > 1:
                acc1 += w * x[j, 1]
        out[i, 0] = acc0 * cutoff
        if ch > 1:
            out[i, 1] = acc1 * cutoff
    return out


def resample_var(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read x (n, 2) at the fractional input positions `pos` (one per output sample, increasing). Band-limited
    for the fastest read rate in `pos` (the kernel is widened once for the whole note). Positions beyond the
    input read silence. Returns float32 (len(pos), 2)."""
    xx = np.ascontiguousarray(x, dtype=np.float32)
    pos = np.ascontiguousarray(pos, dtype=np.float64)
    if len(pos) == 0:
        return np.zeros((0, xx.shape[1]), dtype=np.float32)
    step_max = float(np.max(np.diff(pos))) if len(pos) > 1 else 1.0
    return _var_core(xx, pos, _TABLE, _ZC, _RES, float(min(1.0, 1.0 / max(step_max, 1e-6))))


def cents_positions(step: float, cents: np.ndarray) -> np.ndarray:
    """Read positions for a base rate `step` (input samples per output sample) modulated by a pitch offset in
    cents per output sample: position[i] = sum of step * 2 ** (cents / 1200) up to i."""
    rate = step * np.exp2(np.asarray(cents, dtype=np.float64) / 1200.0)
    pos = np.empty(len(rate))
    pos[0] = 0.0
    np.cumsum(rate[:-1], out=pos[1:])
    return pos


def glide_cents(n: int, g0: float, tau: float, t0: float = 0.0) -> np.ndarray:
    """Pitch offset g0 * exp(-(t - t0) / tau) cents over n output samples (flat at g0 before t0)."""
    t = np.maximum(np.arange(n) / SR - t0, 0.0)
    return g0 * np.exp(-t / max(tau, 1e-3))


def glide_window_mean(g0: float, tau: float, t0: float = 0.03, t1: float = 0.6) -> float:
    """Mean of g0 * exp(-t / tau) over [t0, t1] (cents): what a pitch measurement over that window sees."""
    tau = max(tau, 1e-3)
    return float(g0 * tau * (np.exp(-t0 / tau) - np.exp(-t1 / tau)) / (t1 - t0))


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
