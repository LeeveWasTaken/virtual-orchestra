"""Variable-rate resampling for the timpani's 'de-glide' (copied from core.resample._core and changed to read
at a per-sample position instead of a constant step; core is read-only, see README).

The instrument uses a smoothstep from 0.2 to 0.8 s (zone time): it moves the 0.03-0.6 s calibration reading by only
~0.1 x the correction but the settled ring (0.6-1.6 s) by ~1.0 x. A first attempt (0.02 -> 0.45 s) recovered only
~35 % of the settling because the calibration window then absorbed 65 % of it; a per-zone curve from short-window
pitch tracks was tried and dropped (the tracks of the low drums are too noisy: neighbouring lines take over).

A loud timpani stroke starts sharp and settles flat of its early pitch (tension modulation): on the low drums
the ring of a ff stroke sits 15-30 cents below the pitch of its first half second. deglide_positions() builds a
read-position curve that raises the pitch of the ring by `cents` (smoothstep between t_a = 0.02 and t_b = 0.45 s of
output), so the drum settles where it was calibrated while the attack keeps its natural downward bend
(measured glide of 1C ff: +9, -9, -22, -36, -29 c at 0.05, 0.15, 0.3, 0.5, 0.8 s).
"""
from __future__ import annotations

import numpy as np
from numba import njit

from core.resample import _RES, _TABLE, _ZC


@njit(cache=True, fastmath=True)
def _core_var(x, pos_arr, table, zc, res, cutoff):
    n, ch = x.shape
    out_len = len(pos_arr)
    out = np.zeros((out_len, ch), dtype=np.float32)
    half = zc / cutoff
    for i in range(out_len):
        pos = pos_arr[i]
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
            d = abs((k - frac) * cutoff)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            fr = fi - i0
            w = table[i0] + (table[i0 + 1] - table[i0]) * fr
            acc0 += w * x[j, 0]
            if ch > 1:
                acc1 += w * x[j, 1]
        out[i, 0] = acc0 * cutoff
        if ch > 1:
            out[i, 1] = acc1 * cutoff
    return out


def resample_var(x: np.ndarray, positions: np.ndarray, max_step: float) -> np.ndarray:
    """Read stereo/mono x at fractional input positions (one per output sample). max_step sets the
    anti-alias cutoff (as core.resample does for a constant step)."""
    mono = x.ndim == 1
    xx = np.ascontiguousarray((x[:, None] if mono else x), dtype=np.float32)
    y = _core_var(xx, np.ascontiguousarray(positions, dtype=np.float64), _TABLE, _ZC, _RES, float(min(1.0, 1.0 / max_step)))
    return y[:, 0] if mono else y


def deglide_positions(n_out: int, start: float, step: float, cents: float, sr: int,
                      t_a: float = 0.02, t_b: float = 0.45) -> tuple[np.ndarray, float]:
    """Input read positions for n_out output samples: constant `step` until t_a, then the step rises smoothly
    (smoothstep) to step * 2^(cents/1200) at t_b and stays there. Returns (positions, max step)."""
    t = np.arange(n_out) / sr
    u = np.clip((t - t_a) / (t_b - t_a), 0.0, 1.0)
    st = step * 2.0 ** (cents * (3 * u * u - 2 * u ** 3) / 1200.0)
    pos = start + np.concatenate([[0.0], np.cumsum(st[:-1])])
    return pos, float(st.max())
