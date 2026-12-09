"""Shared helpers of the organ_extra folder (both organs): correlation-aware crossfades, the look-ahead output
leveller, template matching. The crossfade and leveller follow the same ideas as the cathedral organ's
(`music/instruments/organ/organ_dsp.py`); they are written again here because an instrument folder imports nothing
from another one (CONTRACT section 1)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402

REF_DYN = 96.0 / 127.0        # velocity 96 = the calibration point (CONTRACT section 5)


def xfade_gains(n: int, rho: float) -> tuple[np.ndarray, np.ndarray]:
    """Fade-out / fade-in gains of n samples for two signals with correlation rho (raised cosine shape),
    normalised so a*a + b*b + 2*rho*a*b = 1 throughout: no dip for uncorrelated, no bump for identical signals."""
    t = 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)
    a, b = 1.0 - t, t
    rho = float(np.clip(rho, 0.0, 1.0))
    norm = np.sqrt(a * a + b * b + 2 * rho * a * b)
    return a / norm, b / norm


def match_curve(tmpl: np.ndarray, xm: np.ndarray, lo: int, hi: int) -> tuple[int, np.ndarray]:
    """Normalised correlation of `tmpl` with every window of the mono signal xm that ENDS at an index in
    [lo, hi]. Returns (first end index, correlations)."""
    w = len(tmpl)
    lo = max(lo, w)
    hi = min(hi, len(xm))
    if hi <= lo:
        return lo, np.zeros(1)
    seg = xm[lo - w: hi].astype(np.float64)
    t = tmpl.astype(np.float64)
    num = signal.correlate(seg, t, mode="valid")                     # index k: window seg[k: k + w]
    c2 = np.concatenate([[0.0], np.cumsum(seg * seg)])
    den = np.sqrt((c2[w:] - c2[:-w]) * float(np.dot(t, t))) + 1e-20
    return lo, num / den


def best_match(tmpl: np.ndarray, xm: np.ndarray, lo: int, hi: int) -> tuple[int, float]:
    """Where in xm does a window END that looks most like `tmpl`? Returns (end index, correlation -1..1)."""
    lo, rho = match_curve(tmpl, xm, lo, hi)
    k = int(np.argmax(rho))
    return lo + k, float(rho[k])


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
    """Look-ahead peak leveller on the instrument output (offline, zero latency). The gain never exceeds
    thr/|x| at any sample (centred minimum filter + box average of the same width: a ramp of 2*look s that begins
    before the peak) and recovers slowly (one pole, `release` s), so a held chord gets one steady gain instead of
    a gain that follows the beating of its partials. It multiplies by a slow gain and never shapes the waveform,
    so it adds no harmonics. Untouched unless a sample exceeds thr_db. Returns (y, largest gain reduction in dB)."""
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


def monotone_release(y: np.ndarray, t0: int, allow_db: float = 1.5, win: float = 0.05, hop: float = 0.005,
                     passes: int = 4) -> tuple[np.ndarray, float]:
    """Keeps a recorded release falling: after sample t0 (the note-off), wherever the 50 ms level rises more than
    `allow_db` above its running minimum it is turned down to that line (gain <= 1, never a boost; the gain is
    set at the window centres and interpolated between them). Windows overlap, so one pass leaves a remainder:
    repeated until less than 0.5 dB is left (at most `passes` times). In the chamber organ's recordings this is
    the thump of the key coming back up and room noise at the end of a file, 40-70 dB under the note.
    Returns (y, largest cut in dB)."""
    n = len(y)
    w, h = int(win * SR), int(hop * SR)
    if t0 >= n - w:
        return y, 0.0
    out = None
    total = 0.0
    for _ in range(passes):
        src = y if out is None else out
        m = src[t0:].mean(axis=1) if src.ndim == 2 else src[t0:]
        c = np.concatenate([[0.0], np.cumsum(m * m)])
        st = np.arange(0, max(1, len(m) - w + 1), h)
        e = 10 * np.log10((c[st + w] - c[st]) / w + 1e-30)
        cut = np.maximum(0.0, e - (np.minimum.accumulate(e) + allow_db))
        if cut.max() < 0.5:
            break
        g_db = -np.interp(np.arange(len(m)), st + w / 2, cut, left=0.0, right=cut[-1])
        g = 10 ** (g_db / 20)
        if out is None:
            out = y.copy()
        out[t0:] *= g[:, None] if y.ndim == 2 else g
        total += float(cut.max())
    return (y, 0.0) if out is None else (out, total)


def is_legato(e) -> bool:
    return e.articulation == "legato" or bool((e.params or {}).get("legato"))


def legato_links(notes) -> tuple[np.ndarray, np.ndarray]:
    """Organ legato is key overlap. connected[i]: note i is slurred onto an earlier note (it is marked legato and
    another note of this instance ends within 40 ms of its start). extend[j]: note j is such an earlier note (its
    key is held a little longer, under the next one)."""
    m = len(notes)
    ends = np.array([e.end for e in notes]) if m else np.zeros(0)
    connected = np.zeros(m, dtype=bool)
    extend = np.zeros(m, dtype=bool)
    idx = np.arange(m)
    for i, e in enumerate(notes):
        if is_legato(e):
            near = np.nonzero((np.abs(ends - e.start) < 0.04) & (idx != i))[0]
            if len(near):
                connected[i] = True
                extend[near] = True
    return connected, extend
