"""DSP for the organ: time-varying state-variable low-pass (the swell box), correlation-aware crossfades and the
output safety leveller."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from numba import njit
from scipy.ndimage import minimum_filter1d, uniform_filter1d

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402


# ------------------------------------------------------------------------------------------ swell box filter
@njit(cache=True, fastmath=True)
def _svf_lp(x, g, k):
    """TPT (Zavalishin) state-variable low-pass, 12 dB/oct, per-sample coefficient g = tan(pi fc / SR).
    Stable under fast modulation (no zipper, no blow-up). x: (n, ch) float64."""
    n, ch = x.shape
    y = np.empty_like(x)
    for c in range(ch):
        s1 = 0.0
        s2 = 0.0
        for i in range(n):
            gi = g[i]
            a1 = 1.0 / (1.0 + gi * (gi + k))
            v3 = x[i, c] - s2
            v1 = a1 * s1 + gi * a1 * v3
            v2 = s2 + gi * v1
            s1 = 2.0 * v1 - s1
            s2 = 2.0 * v2 - s2
            y[i, c] = v2
    return y


def lowpass_tv(x: np.ndarray, fc: np.ndarray, q: float = 0.62) -> np.ndarray:
    """Time-varying 2nd-order low-pass; fc: per-sample cutoff in Hz (clamped below 0.45 SR)."""
    fcc = np.clip(fc, 10.0, 0.45 * SR)
    g = np.tan(np.pi * fcc / SR)
    return _svf_lp(np.ascontiguousarray(x, dtype=np.float64), g.astype(np.float64), 1.0 / q)


def lowpass_static(x: np.ndarray, fc: float, q: float = 0.707) -> np.ndarray:
    return lowpass_tv(x, np.full(len(x), float(fc)), q)


# ------------------------------------------------------------------------------------------ crossfades
def xfade_gains(n: int, rho: float) -> tuple[np.ndarray, np.ndarray]:
    """Fade-out / fade-in gains of n samples for two signals with correlation rho: shape 1-t / t (raised cosine),
    normalised so a*a + b*b + 2*rho*a*b = 1 throughout (no dip for uncorrelated, no bump for identical)."""
    t = 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)
    a, b = 1.0 - t, t
    rho = float(np.clip(rho, 0.0, 1.0))
    norm = np.sqrt(a * a + b * b + 2 * rho * a * b)
    return a / norm, b / norm


# ------------------------------------------------------------------------------------------ safety leveller
@njit(cache=True)
def _release_smooth(g, coef):
    out = np.empty_like(g)
    s = g[0]
    for i in range(len(g)):
        v = g[i]
        if v < s:
            s = v
        else:
            s = s + coef * (v - s)
        out[i] = s
    return out


def safety_leveller(x: np.ndarray, thr_db: float = -1.5, look: float = 0.03, release: float = 1.5
                    ) -> tuple[np.ndarray, float]:
    """Look-ahead peak leveller for the organ's output (offline, zero latency). The gain never exceeds
    thr/|x| at any sample (centred minimum filter + box average of the same width = a 2*look-s ramp that starts
    before the peak), and recovers slowly (one-pole, `release` s) so a held chord gets a steady gain instead of a
    gain that follows the beating of its partials. Untouched unless a sample exceeds thr_db: in practice only
    fortissimo full-organ chords of many notes. Returns (y, max gain reduction dB)."""
    a = np.abs(x).max(axis=1)
    thr = 10 ** (thr_db / 20)
    if a.max() <= thr:
        return x, 0.0
    g = np.minimum(1.0, thr / np.maximum(a, 1e-12))
    w = max(1, int(look * SR))
    gm = minimum_filter1d(g, size=2 * w + 1, mode="nearest")
    gs = uniform_filter1d(gm, size=2 * w + 1, mode="nearest")
    gs = np.minimum(gs, g)
    gr = _release_smooth(gs, 1.0 - np.exp(-1.0 / (release * SR)))
    return x * gr[:, None], float(-20 * np.log10(gr.min()))


# ------------------------------------------------------------------------------------------ release band match
def _band_powers(seg: np.ndarray, edges: list[float]) -> np.ndarray:
    m = seg.mean(axis=1) if seg.ndim == 2 else seg
    m = (m - m.mean()) * np.hanning(len(m))
    p = np.abs(np.fft.rfft(m)) ** 2
    f = np.fft.rfftfreq(len(m), 1 / SR)
    b = [0.0] + list(edges) + [SR / 2 + 1]
    return np.array([p[(f >= b[i]) & (f < b[i + 1])].sum() + 1e-20 for i in range(len(b) - 1)])


def band_gain_curve(f: np.ndarray, edges: list[float], gains: np.ndarray, width: float = 1.25) -> np.ndarray:
    """Piecewise-constant gains per band with raised-cosine transitions (in log frequency) over
    [edge / width, edge * width]."""
    g = np.full(len(f), gains[0], dtype=np.float64)
    lf = np.log(np.maximum(f, 1e-3))
    for i, e in enumerate(edges):
        lo, hi = np.log(e / width), np.log(e * width)
        t = np.clip((lf - lo) / (hi - lo), 0.0, 1.0)
        t = 0.5 - 0.5 * np.cos(np.pi * t)
        g = g + (gains[i + 1] - gains[i]) * t
    return g


def release_band_match(held: np.ndarray, ref: np.ndarray, tail: np.ndarray, f0: float, pad: int,
                       lo_db: float = -30.0, hi_db: float = 6.0) -> tuple[np.ndarray, np.ndarray]:
    """Zero-phase 3-band EQ of a recorded release so that it starts from the held sound's level in each band
    (edges 1.5 f0 and 6 f0; low band = the fundamental). held, ref: equal-length windows just before the note-off
    and just before the release source point. tail: the release source INCLUDING `pad` samples before the source
    point (so the EQ has no edge at the point itself); returns (tail[pad:] equalised, gains dB per band)."""
    edges = [1.5 * f0, 6.0 * f0]
    gains_db = 10 * np.log10(_band_powers(held, edges) / _band_powers(ref, edges))
    gains_db = np.clip(gains_db, lo_db, hi_db)
    n = len(tail)
    nfft = 1 << int(np.ceil(np.log2(n + pad)))
    f = np.fft.rfftfreq(nfft, 1 / SR)
    G = band_gain_curve(f, edges, 10 ** (gains_db / 20))
    y = np.fft.irfft(np.fft.rfft(tail, nfft, axis=0) * G[:, None], nfft, axis=0)[:n]
    return y[pad:], gains_db


# ------------------------------------------------------------------------------------------ release beats
def monotone_release(y: np.ndarray, t0: int, allow_db: float = 2.0, win: float = 0.05, hop: float = 0.005,
                     smooth: float = 0.03) -> tuple[np.ndarray, float]:
    """Tame beats in a recorded room decay: after sample t0 (the note-off), wherever the 50 ms level rises more
    than `allow_db` above its running minimum, turn it down to that line (gain <= 1, never boosts; smoothed over
    `smooth` s). Low partials of neighbouring ranks decay with slow beats of 5-7 dB in these recordings; exposed
    by the foundation-only pedal registration they read as re-swells. Returns (y, max cut dB)."""
    n = len(y)
    if t0 >= n - int(win * SR):
        return y, 0.0
    m = y[t0:].mean(axis=1) if y.ndim == 2 else y[t0:]
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(m * m)])
    st = np.arange(0, max(1, len(m) - w + 1), h)
    e = 10 * np.log10((c[np.minimum(st + w, len(m))] - c[st]) / w + 1e-24)
    rm = np.minimum.accumulate(e)
    cut = np.maximum(0.0, e - (rm + allow_db))
    if cut.max() <= 0.0:
        return y, 0.0
    # a cut applies to the whole window it was measured on: take the max over the windows covering each hop
    k = max(1, w // h)
    cut_c = np.array([cut[max(0, i - k + 1): i + 1].max() for i in range(len(cut))])
    tc = st + w / 2
    g_db = -np.interp(np.arange(len(m)), tc, cut_c, left=0.0, right=cut_c[-1])
    s = max(1, int(smooth * SR))
    g_db = np.minimum(uniform_filter1d(g_db, size=s, mode="nearest"), 0.0)
    out = y.copy()
    g = 10 ** (g_db / 20)
    out[t0:] *= g[:, None] if y.ndim == 2 else g
    return out, float(-g_db.min())


# ------------------------------------------------------------------------------------------ steadying (pedal)
def steadying_gain_db(y: np.ndarray, target_db: float, gate: int, depth: float = 0.8, win: float = 0.4,
                      ramp: tuple = (0.3, 1.5), max_db: float = 8.0, smooth: float = 0.3) -> np.ndarray:
    """Per-sample gain (dB) that pulls the slow level of a held sound toward target_db (by `depth`): the level is
    the `win`-s RMS (dB) of the mono sum; the correction fades in over `ramp` (s from the note start: the pipe's
    own speech and bloom stay), is limited to +-max_db, smoothed over `smooth` s, and held at its note-off value
    from `gate` on (the release keeps the level it starts from)."""
    n = len(y)
    m = y.mean(axis=1) if y.ndim == 2 else y
    w = max(1, int(win * SR))
    p = uniform_filter1d(m * m, size=w, mode="nearest")
    lev = 10 * np.log10(p + 1e-24)
    corr = np.clip(depth * (target_db - lev), -max_db, max_db)
    t = np.arange(n) / SR
    r = np.clip((t - ramp[0]) / (ramp[1] - ramp[0]), 0.0, 1.0)
    r = 0.5 - 0.5 * np.cos(np.pi * r)
    g = corr * r
    g = uniform_filter1d(g, size=max(1, int(smooth * SR)), mode="nearest")
    if 0 < gate < n:
        g[gate:] = g[gate - 1]
    return g
