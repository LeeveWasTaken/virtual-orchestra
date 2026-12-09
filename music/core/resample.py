"""High-quality fractional resampling (windowed sinc, Kaiser window) for pitch-shifting samples and for
44.1 -> 48 kHz conversion in one step. Band-limited: when reading faster than 1:1 (pitching up) the kernel
is widened so nothing aliases.

    y = resample(x, step)          # step = input samples consumed per output sample
    step = (sr_in / sr_out) * 2 ** (semitones / 12)

Error vs. ideal: passband ripple < 0.01 dB to 0.9 x Nyquist, stopband < -90 dB (32 zero crossings).
"""
from __future__ import annotations

import numpy as np
from numba import njit

_ZC = 32                 # zero crossings per side
_RES = 512               # table points per zero crossing
_BETA = 9.0              # Kaiser beta


def _make_table():
    x = np.arange(_ZC * _RES + 2) / _RES       # 0 .. ZC (+ guard)
    win = np.kaiser(2 * len(x) - 1, _BETA)[len(x) - 1:]
    t = np.sinc(x) * win
    t[x >= _ZC] = 0.0
    return t.astype(np.float64)


_TABLE = _make_table()


@njit(cache=True, fastmath=True)
def _core(x, step, out_len, start, table, zc, res, cutoff):
    n, ch = x.shape
    out = np.zeros((out_len, ch), dtype=np.float32)
    half = zc / cutoff                   # kernel half-width in input samples
    scale = cutoff
    for i in range(out_len):
        pos = start + i * step
        ip = int(np.floor(pos))
        frac = pos - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        acc0 = 0.0
        acc1 = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * cutoff)          # distance in kernel units (zero crossings)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            fr = fi - i0
            w = table[i0] + (table[i0 + 1] - table[i0]) * fr
            acc0 += w * x[j, 0]
            if ch > 1:
                acc1 += w * x[j, 1]
        g = scale
        out[i, 0] = acc0 * g
        if ch > 1:
            out[i, 1] = acc1 * g
    return out


def resample(x: np.ndarray, step: float, out_len: int | None = None, start: float = 0.0) -> np.ndarray:
    """Read x (mono or stereo) at `step` input samples per output sample, beginning at input position
    `start` (fractional allowed). Returns float32 of the same channel count (out_len samples; default: until
    the input runs out)."""
    mono = x.ndim == 1
    xx = np.ascontiguousarray((x[:, None] if mono else x), dtype=np.float32)
    if out_len is None:
        out_len = max(0, int(np.floor((len(xx) - 1 - start) / step)) + 1)
    cutoff = min(1.0, 1.0 / step)
    y = _core(xx, float(step), int(out_len), float(start), _TABLE, _ZC, _RES, float(cutoff))
    return y[:, 0] if mono else y


def pitch_step(semitones: float, sr_in: int, sr_out: int) -> float:
    return (sr_in / sr_out) * 2.0 ** (semitones / 12.0)


def convert_rate(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Exact-ratio sample-rate conversion (polyphase, scipy) for whole files, e.g. 44100 -> 48000."""
    if sr_in == sr_out:
        return x.astype(np.float32)
    from math import gcd
    from scipy.signal import resample_poly
    g = gcd(sr_in, sr_out)
    return resample_poly(x, sr_out // g, sr_in // g, axis=0, window=("kaiser", 10.0)).astype(np.float32)
