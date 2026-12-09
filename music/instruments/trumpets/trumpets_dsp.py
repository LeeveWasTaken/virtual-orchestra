"""DSP for the trumpet section: things core does not offer (core stays read-only).

  vread(x, pos)             windowed-sinc reader at an arbitrary, time-varying source position: the
                            per-player pitch path (detune, slow drift, legato scoop, optional vibrato).
                            A copy of core.resample._core with a position ARRAY instead of a fixed step;
                            same Kaiser table (32 zero crossings), kernel widened wherever the local
                            step is > 1, so pitching up never aliases.
  svf_lowpass(x, fc, q)     time-varying 2-pole lowpass (Zavalishin TPT state-variable filter, stable
                            under fast modulation): the soft "veil" that tracks the dynamic.
  svf_highshelf(x, fc, g)   time-varying high shelf (same SVF): the timbre morph between recorded layers.
  steepen(x, amount)        ff brassiness: one Burgers step, y = x + a * d(x^2)/dt. Nonlinear steepening of
                            a large-amplitude wave travelling down the bore adds harmonics whose level
                            grows with amplitude and with frequency (+6 dB/oct tilt from the derivative).
                            Band-limited: the input to the square is low-passed (8th order) at 11 x f0
                            (1.8..6 kHz), so every product lies below 12 kHz < Nyquist (no aliasing, and
                            x^2 of a harmonic tone only contains harmonics: no inharmonic fizz); the added
                            part is then band-passed 0.7..5.5 kHz (the 'brass band'). Before the square
                            a pitch-synchronous comb keeps only the harmonics, so breath and room noise
                            are not intermodulated into grit.
  extend_loop(x, need, a, b)  sustain extension with calibrated loop points (equal-power crossfades).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import maximum_filter1d, uniform_filter1d

from core import SR
from core.dsp import raised_cosine
from core.resample import _RES, _TABLE, _ZC


@njit(cache=True, fastmath=True)
def _vcore(x, pos, table, zc, res):
    n, ch = x.shape
    m = len(pos)
    out = np.zeros((m, ch), dtype=np.float32)
    for i in range(m):
        p = pos[i]
        if i + 1 < m:
            step = pos[i + 1] - p
        elif m > 1:
            step = p - pos[i - 1]
        else:
            step = 1.0
        cutoff = 1.0 if step <= 1.0 else 1.0 / step
        half = zc / cutoff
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
            fr = fi - i0
            w = table[i0] + (table[i0 + 1] - table[i0]) * fr
            acc0 += w * x[j, 0]
            if ch > 1:
                acc1 += w * x[j, 1]
        out[i, 0] = acc0 * cutoff
        if ch > 1:
            out[i, 1] = acc1 * cutoff
    return out


def vread(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read stereo x (n, 2) at fractional source positions pos (monotone, samples). float32 (len(pos), 2)."""
    xx = np.ascontiguousarray(x, dtype=np.float32)
    return _vcore(xx, np.ascontiguousarray(pos, dtype=np.float64), _TABLE, _ZC, _RES)


@njit(cache=True, fastmath=True)
def _svf_lp(x, g, k):
    n, ch = x.shape
    out = np.empty_like(x)
    for c in range(ch):
        ic1 = 0.0
        ic2 = 0.0
        for i in range(n):
            gi = g[i]
            a1 = 1.0 / (1.0 + gi * (gi + k))
            a2 = gi * a1
            a3 = gi * a2
            v3 = x[i, c] - ic2
            v1 = a1 * ic1 + a2 * v3
            v2 = ic2 + a2 * ic1 + a3 * v3
            ic1 = 2.0 * v1 - ic1
            ic2 = 2.0 * v2 - ic2
            out[i, c] = v2
    return out


def svf_lowpass(x: np.ndarray, fc: np.ndarray, q: float = 0.6) -> np.ndarray:
    """Time-varying 2-pole lowpass. fc: per-sample cutoff in Hz (same length as x)."""
    g = np.tan(np.pi * np.clip(fc, 20.0, 0.45 * SR) / SR)
    return _svf_lp(np.ascontiguousarray(x, dtype=np.float64), g.astype(np.float64), 1.0 / q)


F_REF = 1000.0   # the derivative is scaled to unity gain at this frequency


@njit(cache=True, fastmath=True)
def _svf_hs(x, g, A, k):
    n, ch = x.shape
    out = np.empty_like(x)
    for c in range(ch):
        ic1 = 0.0
        ic2 = 0.0
        for i in range(n):
            gi = g[i]
            a = A[i]
            a1 = 1.0 / (1.0 + gi * (gi + k))
            a2 = gi * a1
            a3 = gi * a2
            v0 = x[i, c]
            v3 = v0 - ic2
            v1 = a1 * ic1 + a2 * v3
            v2 = ic2 + a2 * ic1 + a3 * v3
            ic1 = 2.0 * v1 - ic1
            ic2 = 2.0 * v2 - ic2
            out[i, c] = a * a * v0 + k * (1.0 - a) * a * v1 + (1.0 - a * a) * v2
    return out


def svf_highshelf(x: np.ndarray, fc: float, gain_db: np.ndarray, q: float = 0.6) -> np.ndarray:
    """Time-varying high shelf (Simper/Zavalishin SVF form, stable under modulation): gain_db per sample."""
    A = 10.0 ** (np.asarray(gain_db, dtype=np.float64) / 40.0)
    g = np.tan(np.pi * min(fc, 0.45 * SR) / SR) * np.sqrt(A)
    return _svf_hs(np.ascontiguousarray(x, dtype=np.float64), g, A, 1.0 / q)


@lru_cache(maxsize=64)
def _steep_filters(f_pre: float, f_post: float, f_hp: float):
    pre = signal.butter(8, f_pre, "low", fs=SR, output="sos")
    post = np.concatenate([signal.butter(4, f_post, "low", fs=SR, output="sos"),
                           signal.butter(2, f_hp, "high", fs=SR, output="sos")])
    return pre, post


@njit(cache=True, fastmath=True)
def _comb(u, period, k):
    n, ch = u.shape
    out = np.zeros_like(u)
    top = n - 1.000001
    for i in range(n):
        for j in range(-k, k + 1):
            q = i + j * period[i]
            if q < 0.0:
                q = 0.0
            elif q > top:
                q = top
            i0 = int(q)
            fr = q - i0
            for c in range(ch):
                out[i, c] += u[i0, c] * (1.0 - fr) + u[i0 + 1, c] * fr
    return out / (2 * k + 1)


def harmonic_comb(u: np.ndarray, period: np.ndarray, k: int = 2) -> np.ndarray:
    """Symmetric feed-forward comb: mean of u at n + j*T(n), j = -k..k (linear interpolation). Passes the
    harmonics of the tone (in phase: the comb is centred, so it adds no delay), attenuates everything
    between them (breath, room noise) by 10*log10(2k+1) dB."""
    return _comb(np.ascontiguousarray(u, dtype=np.float64), np.ascontiguousarray(period, dtype=np.float64), int(k))


def steepen(x: np.ndarray, amount: np.ndarray, drive: float = 1.0, f0: float = 440.0,
            pre_harm: float = 11.0, f_post: float = 5500.0, f_hp: float = 700.0,
            period: np.ndarray | None = None) -> np.ndarray:
    """x (n, 2) float64; amount (n,) 0..1 (per sample). Returns x + brassy steepening products.
    The wave is low-passed to its first `pre_harm` harmonics (1.8..6 kHz) before the square, normalised by
    its own zero-phase envelope (|u| <= 2 by construction) so the amount, not the sample level, decides the
    brightness, and the products are scaled back by the envelope, band-passed (f_hp .. f_post) and added."""
    if amount.max() < 1e-4:
        return x
    f_pre = float(np.clip(pre_harm * f0, 1800.0, 6000.0))
    pre, post = _steep_filters(round(f_pre, -1), float(f_post), float(f_hp))
    lp = signal.sosfilt(pre, x, axis=0)
    # envelope: centred 20 ms RMS, but never below half the local peak (max over +-6 ms, then a 6 ms mean
    # that always contains the sample itself) -> |u| <= 2 everywhere, also on the attack
    rms = np.sqrt(np.maximum(uniform_filter1d((lp ** 2).mean(axis=1), int(0.02 * SR), mode="nearest"), 0.0))
    pk = uniform_filter1d(maximum_filter1d(np.abs(lp).max(axis=1), int(0.012 * SR), mode="nearest"),
                          int(0.006 * SR), mode="nearest")
    env = np.maximum(np.maximum(rms, 0.5 * pk), 1e-3 * rms.max() + 1e-12)
    u = lp / env[:, None]
    if period is not None:      # square only the harmonic part: no breath-noise x tone intermodulation
        u = harmonic_comb(u, period, 2 if f0 < 400 else (3 if f0 < 800 else 4))
    sq = u * u
    dsq = np.empty_like(sq)
    dsq[1:-1] = 0.5 * (sq[2:] - sq[:-2])          # central difference: zero phase
    dsq[0] = dsq[1]
    dsq[-1] = dsq[-2]
    dsq *= SR / (2 * np.pi * F_REF) * 0.5          # d(u^2)/dt / 2, unity at F_REF
    add = signal.sosfilt(post, dsq, axis=0)
    return x + add * (drive * amount * env)[:, None]


def extend_loop(x: np.ndarray, need: int, a: int, b: int, xf: int) -> np.ndarray:
    """Make x at least `need` samples long by looping [a, b) with equal-power crossfades of xf samples."""
    if len(x) >= need:
        return x
    b = min(b, len(x))
    xf = min(xf, (b - a) // 3)
    if b - a < 4 * xf or xf < 32:
        return np.concatenate([x, np.zeros((need - len(x), x.shape[1]), dtype=np.float32)])
    seg = x[a:b].astype(np.float64)
    fin = np.sqrt(raised_cosine(xf, True))[:, None]
    fout = np.sqrt(raised_cosine(xf, False))[:, None]
    parts = [x[:b].astype(np.float64)]
    total = b
    while total < need:
        prev = parts[-1]
        tail = prev[-xf:] * fout + seg[:xf] * fin
        parts[-1] = prev[:-xf]
        parts.append(tail)
        parts.append(seg[xf:])
        total += len(seg) - xf
    return np.concatenate(parts).astype(np.float32)
