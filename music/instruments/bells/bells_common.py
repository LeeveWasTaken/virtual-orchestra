"""Shared building blocks for the bells folder (celesta, glockenspiel, music box, coins).

  modal_bank(...)      sum of exponentially decaying sinusoids (numba, double precision recursion)
  bar_rng(*keys)       deterministic per-bar / per-key random generator (the instrument's fixed "character")
  smooth_damp(...)     click-free gain curve for a damper that falls at a given sample
  rise(n)              raised-cosine attack ramp
  pan_gains(pan)       constant-power left/right gains
  load_calibration()   calibration.json of this folder (read once)

Everything here is our own code (procedural); no third-party material.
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
LN1000 = 6.907755278982137        # ln(1000): T60 -> time constant (tau = T60 / LN1000)


# ------------------------------------------------------------------------------------------ modal synthesis
@njit(cache=True, fastmath=False)
def _modal_kernel(out, freqs, amp_l, amp_r, phase_l, phase_r, t60, sr):
    n = out.shape[0]
    for k in range(freqs.shape[0]):
        f = freqs[k]
        if f <= 0.0 or f >= 0.5 * sr:
            continue
        w = 2.0 * np.pi * f / sr
        r = np.exp(-LN1000 / (t60[k] * sr))
        cr = r * np.cos(w)
        ci = r * np.sin(w)
        # two rotating phasors (left / right may differ in phase: microphone positions)
        zr_l = np.cos(phase_l[k]); zi_l = np.sin(phase_l[k])
        zr_r = np.cos(phase_r[k]); zi_r = np.sin(phase_r[k])
        al = amp_l[k]; ar = amp_r[k]
        # stop once the mode is ~100 dB down
        nk = min(n, int(t60[k] * 1.7 * sr) + 16)
        for i in range(nk):
            out[i, 0] += al * zi_l
            out[i, 1] += ar * zi_r
            t = zr_l * cr - zi_l * ci
            zi_l = zr_l * ci + zi_l * cr
            zr_l = t
            t = zr_r * cr - zi_r * ci
            zi_r = zr_r * ci + zi_r * cr
            zr_r = t


def modal_bank(n: int, freqs, amp_l, amp_r, t60, phase_l=None, phase_r=None) -> np.ndarray:
    """(n, 2) float64: sum_k amp_k * exp(-t * ln1000 / T60_k) * sin(2 pi f_k t + phase_k).
    Modes at or above Nyquist are skipped (callers taper amplitudes well below it)."""
    freqs = np.ascontiguousarray(freqs, dtype=np.float64)
    k = len(freqs)
    pl = np.zeros(k) if phase_l is None else np.ascontiguousarray(phase_l, dtype=np.float64)
    pr = pl if phase_r is None else np.ascontiguousarray(phase_r, dtype=np.float64)
    out = np.zeros((int(n), 2), dtype=np.float64)
    _modal_kernel(out, freqs, np.ascontiguousarray(amp_l, dtype=np.float64),
                  np.ascontiguousarray(amp_r, dtype=np.float64), pl, pr,
                  np.maximum(np.ascontiguousarray(t60, dtype=np.float64), 1e-3), float(SR))
    return out


def hf_taper(freqs: np.ndarray, start: float = 15000.0, stop: float = 19500.0) -> np.ndarray:
    """Smooth 1 -> 0 weight for partials approaching the top of the audible band (band-limited synthesis:
    nothing near Nyquist, and no sudden timbre jump when a partial crosses the limit between notes)."""
    x = np.clip((np.asarray(freqs) - start) / (stop - start), 0.0, 1.0)
    return 0.5 + 0.5 * np.cos(np.pi * x)


# ------------------------------------------------------------------------------------------ helpers
def bar_rng(*keys) -> np.random.Generator:
    """A generator that depends only on `keys` (ints/floats/strings): the fixed character of one bar/tine/
    coin. Uses crc32, not Python's salted hash(), so it is stable across processes."""
    s = "|".join(str(k) for k in keys).encode()
    return np.random.default_rng(zlib.crc32(s))


def rise(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def smooth_damp(n: int, gate: int, t60: float, onset: float = 0.012) -> np.ndarray:
    """Gain curve: 1 until `gate`, then an exponential decay with the given T60 whose rate fades in over
    `onset` seconds (a felt damper settling on the bar: no step in the slope, so no click)."""
    g = np.ones(n)
    if gate >= n:
        return g
    m = n - gate
    t = np.arange(m) / SR
    on = max(onset, 1e-4)
    # integral of rate(s) = (LN1000/t60) * smoothstep(s/on)
    u = np.clip(t / on, 0.0, 1.0)
    ramp_int = np.where(t < on, on * (u ** 3 - 0.5 * u ** 4), on * 0.5 + (t - on))
    g[gate:] = np.exp(-(LN1000 / t60) * ramp_int)
    return g


def pan_gains(pan: float) -> tuple[float, float]:
    """Constant-power gains, unity per channel at centre (as core.dsp.pan_stereo)."""
    th = (float(np.clip(pan, -1, 1)) + 1.0) * np.pi / 4.0
    return float(np.cos(th) * np.sqrt(2.0)), float(np.sin(th) * np.sqrt(2.0))


def end_fade(x: np.ndarray, n_fade: int) -> np.ndarray:
    n_fade = min(n_fade, len(x))
    if n_fade > 0:
        x[len(x) - n_fade:] *= rise(n_fade)[::-1][:, None] if x.ndim == 2 else rise(n_fade)[::-1]
    return x


def early_reflections(x: np.ndarray, taps: dict) -> np.ndarray:
    """Direct sound + a few sparse early reflections per channel ({channel: [(delay_s, gain), ...]}): the
    instrument's own cabinet/table and the floor as two microphones hear them differently - the natural width
    of a close stereo recording. The hall itself is added by the mixer."""
    y = x.copy()
    for ch, tl in taps.items():
        for dt, g in tl:
            k = int(round(dt * SR))
            if 0 < k < len(x):
                y[k:, ch] += g * x[:-k, ch]
    return y


@njit(cache=True)
def _release_smooth(g, coef):
    out = np.empty_like(g)
    cur = 1.0
    for i in range(g.shape[0]):
        v = g[i]
        if v < cur:
            cur = v                      # attack is handled by the look-ahead minimum + FIR below
        else:
            cur = coef * cur + (1.0 - coef) * v
        out[i] = cur
    return out


def safety_limiter(x: np.ndarray, threshold_db: float = -1.3, knee_db: float = 1.0, lookahead: float = 0.004,
                   release: float = 0.10) -> tuple[np.ndarray, float]:
    """Transparent look-ahead peak limiter for the instrument output (stereo-linked). It is silent below
    threshold - knee (single notes and ordinary chords never reach it); it only catches dense fff clusters of
    many harmonically related notes, whose peaks add almost coherently. Returns (y, max gain reduction dB)."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    pk = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    lo = 10 ** ((threshold_db - knee_db) / 20.0)
    if pk.max() <= lo:
        return x, 0.0
    thr = 10 ** (threshold_db / 20.0)
    lvl = 20 * np.log10(np.maximum(pk, 1e-12))
    over = lvl - threshold_db
    # soft knee (quadratic) over [-knee, +knee], hard limiting above
    gr = np.where(over <= -knee_db, 0.0, np.where(over >= knee_db, over, (over + knee_db) ** 2 / (4 * knee_db)))
    g = 10 ** (-gr / 20.0)
    # guarantee: g * pk <= thr where pk > thr
    g = np.minimum(g, np.where(pk > thr, thr / np.maximum(pk, 1e-12), 1.0))
    la = max(2, int(lookahead * SR))
    g = minimum_filter1d(g, size=2 * la + 1, mode="nearest")          # see the peak coming
    g = _release_smooth(g, float(np.exp(-1.0 / (release * SR))))
    g = uniform_filter1d(g, size=la, mode="nearest")                     # smooth the attack (no click)
    g = np.minimum(g, 1.0)
    y = x * (g[:, None] if x.ndim == 2 else g)
    return y, float(-20 * np.log10(max(g.min(), 1e-12)))


@lru_cache(maxsize=1)
def _calib_cached(mtime: float) -> dict:
    return json.loads(CALIBRATION.read_text(encoding="utf-8"))


def load_calibration() -> dict:
    if not CALIBRATION.exists():
        return {}
    return _calib_cached(CALIBRATION.stat().st_mtime)


def save_calibration_section(name: str, data) -> None:
    cur = json.loads(CALIBRATION.read_text(encoding="utf-8")) if CALIBRATION.exists() else {}
    cur[name] = data
    CALIBRATION.write_text(json.dumps(cur, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    _calib_cached.cache_clear()


def interp_gain(table: dict, pitch: float) -> float:
    """Linear interpolation in a {str(midi): gain_db} table (clamped at the ends)."""
    if not table:
        return 0.0
    ks = np.array(sorted(float(k) for k in table))
    vs = np.array([table[k] for k in sorted(table, key=float)], dtype=float)
    return float(np.interp(pitch, ks, vs))
