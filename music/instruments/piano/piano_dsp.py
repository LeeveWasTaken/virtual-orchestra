"""DSP pieces of the piano instruments: tone filters, damper envelope, output safety limiter."""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

import sys
from pathlib import Path
_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core import SR  # noqa: E402
from core.dsp import biquad  # noqa: E402

LN1000 = np.log(1000.0)      # amplitude ratio of 60 dB


def lp1(fc: float) -> np.ndarray:
    """1st-order low-pass (6 dB/oct): the gentle 'hammer hardness' tilt used to match velocity layers."""
    return signal.butter(1, min(fc, 0.45 * SR), "low", fs=SR, output="sos")


def lp2(fc: float, q: float = 0.707) -> np.ndarray:
    return biquad("lowpass", min(fc, 0.45 * SR), q)


def allpass2(f0: float, q: float) -> np.ndarray:
    """2nd-order allpass (RBJ): flat magnitude, phase turning through -pi at f0 (width ~ f0 / q)."""
    w0 = 2 * np.pi * min(f0, 0.45 * SR) / SR
    alpha = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    b = np.array([1 - alpha, -2 * c, 1 + alpha])
    a = np.array([1 + alpha, -2 * c, 1 - alpha])
    return np.concatenate([b / a[0], a / a[0]])[None, :]


def apply_sos(x: np.ndarray, sos: np.ndarray) -> np.ndarray:
    return signal.sosfilt(sos, x, axis=0)


def decay(n: int, t60: float) -> np.ndarray:
    """Exponential decay 1 -> -60 dB at t60 seconds, n samples."""
    return np.exp(-LN1000 * np.arange(n) / (t60 * SR))


def cos_out(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 + 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def cos_in(n: int) -> np.ndarray:
    return cos_out(n)[::-1]


@njit(cache=True)
def _release_smooth(g, coef):
    out = np.empty_like(g)
    prev = 1.0
    for i in range(len(g)):
        v = prev + (1.0 - prev) * coef          # recover toward 1
        if g[i] < v:
            v = g[i]
        out[i] = v
        prev = v
    return out


def safety_limiter(x: np.ndarray, thr_db: float = -1.4, look: float = 0.005, release: float = 0.25
                   ) -> tuple[np.ndarray, float]:
    """Look-ahead peak limiter for the instrument output (offline, zero latency). Gain g[n] <= thr/|x[n]| at
    every sample: a centred minimum filter followed by a box average of the same width can only stay below the
    required gain; then a one-pole recovery (release). Inactive (returns x untouched) unless a sample exceeds
    thr_db - in practice only for fortissimo chords of 6+ notes. Returns (y, max gain reduction dB)."""
    a = np.abs(x).max(axis=1)
    thr = 10 ** (thr_db / 20)
    if a.max() <= thr:
        return x, 0.0
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    w = max(1, int(look * SR))
    gm = minimum_filter1d(g, size=2 * w + 1, mode="nearest")
    gs = uniform_filter1d(gm, size=2 * w + 1, mode="nearest")
    gs = np.minimum(gs, g)                      # (already true analytically; guards float rounding)
    gr = _release_smooth(gs, 1.0 - np.exp(-1.0 / (release * SR)))
    return x * gr[:, None], float(-20 * np.log10(gr.min()))
