"""DSP pieces of the harpsichord: the damper's envelope, the per-pluck variation filters, the output limiter."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core import SR  # noqa: E402
from core.dsp import biquad  # noqa: E402

LN1000 = float(np.log(1000.0))      # amplitude ratio of 60 dB


def peak(f0: float, q: float, gain_db: float) -> np.ndarray:
    return biquad("peak", min(f0, 0.45 * SR), q, gain_db)


def allpass2(f0: float, q: float) -> np.ndarray:
    """2nd-order allpass (RBJ): flat magnitude, phase turning through -pi at f0 (width about f0 / q)."""
    w0 = 2 * np.pi * min(f0, 0.45 * SR) / SR
    alpha = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    b = np.array([1 - alpha, -2 * c, 1 + alpha])
    a = np.array([1 + alpha, -2 * c, 1 - alpha])
    return np.concatenate([b / a[0], a / a[0]])[None, :]


def apply_sos(x: np.ndarray, sos: np.ndarray) -> np.ndarray:
    return signal.sosfilt(sos, x, axis=0)


def cos_out(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 + 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def damper(n: int, t60: float, settle: float = 0.006) -> np.ndarray:
    """Gain of a string after its damper lands, n samples from the key's release: an exponential decay reaching
    -60 dB after about t60 seconds, whose RATE fades in over `settle` seconds (the cloth touches, then grips):
    the envelope and its slope are both continuous at the release, so the note-off cannot click."""
    t = np.arange(n) / SR
    return np.exp(-(LN1000 / t60) * (t - settle * (1.0 - np.exp(-t / settle))))


@njit(cache=True)
def _recover(g, coef):
    out = np.empty_like(g)
    prev = 1.0
    for i in range(len(g)):
        v = prev + (1.0 - prev) * coef
        if g[i] < v:
            v = g[i]
        out[i] = v
        prev = v
    return out


def safety_limiter(x: np.ndarray, thr_db: float = -1.5, look: float = 0.004, release: float = 0.2
                   ) -> tuple[np.ndarray, float]:
    """Look-ahead peak limiter on the instrument's output (offline, so no latency). The gain never exceeds
    thr / |x| at any sample: a centred minimum filter, then a box average of the same width (which can only stay
    under the minimum's requirement), then a one-pole recovery. Returns x untouched and 0.0 unless a sample
    exceeds the threshold: in practice only chords of many notes plucked on the same sample at high velocity.
    Returns (y, largest gain reduction in dB)."""
    a = np.abs(x).max(axis=1)
    thr = 10 ** (thr_db / 20)
    if a.max() <= thr:
        return x, 0.0
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    w = max(1, int(look * SR))
    gm = minimum_filter1d(g, size=2 * w + 1, mode="nearest")
    gs = np.minimum(uniform_filter1d(gm, size=2 * w + 1, mode="nearest"), g)
    gr = _recover(gs, 1.0 - np.exp(-1.0 / (release * SR)))
    return x * gr[:, None], float(-20 * np.log10(gr.min()))
