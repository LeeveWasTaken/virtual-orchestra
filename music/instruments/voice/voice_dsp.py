"""DSP for the voices: reading a recording at a varying speed, loops, small filters.

`varispeed` is core.resample's windowed-sinc kernel (Kaiser, 32 zero crossings) with a position per output sample
instead of one constant step: a slur glides, and a recording whose pitch wanders is read against its own pitch
curve. The core is not changed (CONTRACT 1); the kernel is copied here.
"""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy import signal

from core import SR

_ZC = 32
_RES = 512
_BETA = 9.0


def _make_table():
    x = np.arange(_ZC * _RES + 2) / _RES
    win = np.kaiser(2 * len(x) - 1, _BETA)[len(x) - 1:]
    t = np.sinc(x) * win
    t[x >= _ZC] = 0.0
    return t.astype(np.float64)


_TABLE = _make_table()


@njit(cache=True, fastmath=True)
def _vari(x, pos, table, zc, res):
    n = len(x)
    m = len(pos)
    out = np.zeros(m, dtype=np.float64)
    for i in range(m):
        p = pos[i]
        if i + 1 < m:
            step = pos[i + 1] - p
        elif i > 0:
            step = p - pos[i - 1]
        else:
            step = 1.0
        if step < 0:
            step = -step
        cutoff = 1.0 if step <= 1.0 else 1.0 / step
        half = zc / cutoff
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        acc = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * cutoff)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            fr = fi - i0
            acc += (table[i0] + (table[i0 + 1] - table[i0]) * fr) * x[j]
        out[i] = acc * cutoff
    return out


def varispeed(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """x (mono) read at the fractional positions `pos` (one per output sample, increasing). Band-limited: where
    the positions advance by more than one input sample the kernel is widened, so nothing aliases."""
    return _vari(np.ascontiguousarray(x, dtype=np.float64), np.ascontiguousarray(pos, dtype=np.float64),
                 _TABLE, _ZC, _RES)


def read_const(x: np.ndarray, step: float, out_len: int, start: float = 0.0) -> np.ndarray:
    """x read at a constant step (input samples per output sample) from `start`."""
    return varispeed(x, start + step * np.arange(out_len))


def positions(ratio: np.ndarray, start: float = 0.0) -> np.ndarray:
    """Read positions for a speed curve (input samples per output sample at every output sample)."""
    return start + np.concatenate([[0.0], np.cumsum(ratio[:-1])])


def highpass(x: np.ndarray, hz: float, sr: int = SR, order: int = 4) -> np.ndarray:
    """Zero-phase high-pass (rumble and hum under a note's fundamental)."""
    sos = signal.butter(order, hz, "high", fs=sr, output="sos")
    return signal.sosfiltfilt(sos, x)


def kweight(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """The K weighting of loudness meters (BS.1770), as core.analysis applies it."""
    from core.dsp import biquad
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, sr), biquad("highpass", 38.0, 0.5, 0.0, sr)])
    return signal.sosfilt(sos, x)


def k_level(x: np.ndarray, sr: int = SR) -> float:
    """K-weighted mean power in dB (what a loudness meter reads for a steady mono tone on both channels, less
    the meter's constant)."""
    return float(10 * np.log10(np.mean(kweight(x, sr) ** 2) + 1e-20))


def raised(n: int, rising: bool = True) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    r = 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)
    return r if rising else r[::-1]


def shelf_split(x: np.ndarray, hz: float, sr: int = SR) -> np.ndarray:
    """The part of x above `hz` (first-order high-pass): y = x + (g - 1) * shelf_split(x) is a high shelf of
    gain g whose gain may change from sample to sample."""
    b, a = signal.butter(1, hz, "high", fs=sr)
    return signal.lfilter(b, a, x)


def best_lag(a: np.ndarray, b: np.ndarray, max_lag: int) -> tuple[int, float]:
    """The shift k in -max_lag..max_lag for which b[max_lag + k : max_lag + k + len(a)] lies best on a
    (normalised correlation). b must be len(a) + 2 * max_lag long."""
    n = len(a)
    na = np.sqrt(np.sum(a * a)) + 1e-20
    c = np.correlate(b, a, mode="valid")                    # c[j] = sum a * b[j : j + n], j = 0 .. 2 * max_lag
    e = np.concatenate([[0.0], np.cumsum(b * b)])
    nb = np.sqrt(np.maximum(e[n:n + len(c)] - e[:len(c)], 1e-20))
    r = c / (na * nb)
    j = int(np.argmax(r))
    return j - max_lag, float(r[j])
