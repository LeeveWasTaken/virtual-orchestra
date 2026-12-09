"""Pitch tracking for the voice survey: YIN over a wide range, frame by frame, at the file's own rate.

    f0, ap, rms = track(x, sr, fmin, fmax)        # one value every HOP seconds

`f0` in Hz, `ap` the aperiodicity (YIN's normalised difference at the chosen
period: 0 = perfectly periodic, about 0.1 to 0.3 = breathy voice, 1 = noise), `rms` the frame's level (linear).
The frame at index i covers [i * hop, i * hop + W + tau_max) samples; its time is taken as the middle of that span.
"""
from __future__ import annotations

import numpy as np
from numba import njit

HOP = 0.010


@njit(cache=True, fastmath=True)
def _yin(x, hop, W, tau_min, tau_max, thresh):
    nfr = (len(x) - W - tau_max - 2) // hop
    if nfr < 1:
        nfr = 0
    f = np.zeros(nfr)
    ap = np.ones(nfr)
    en = np.zeros(nfr)
    d = np.zeros(tau_max + 2)
    c = np.ones(tau_max + 2)
    for i in range(nfr):
        s = i * hop
        e = 0.0
        for j in range(W):
            e += x[s + j] * x[s + j]
        en[i] = e / W
        if e / W < 1e-10:
            continue
        for tau in range(1, tau_max + 2):
            acc = 0.0
            for j in range(W):
                t = x[s + j] - x[s + j + tau]
                acc += t * t
            d[tau] = acc
        run = 0.0
        for tau in range(1, tau_max + 2):
            run += d[tau]
            c[tau] = d[tau] * tau / run if run > 0 else 1.0
        best = -1
        tau = tau_min
        while thresh > 0 and tau <= tau_max:
            if c[tau] < thresh:
                while tau + 1 <= tau_max and c[tau + 1] < c[tau]:
                    tau += 1
                best = tau
                break
            tau += 1
        if best < 0:
            best = tau_min
            for tau in range(tau_min, tau_max + 1):
                if c[tau] < c[best]:
                    best = tau
        y0, y1, y2 = c[best - 1], c[best], c[best + 1]
        den = y0 - 2 * y1 + y2
        p = 0.0
        if den > 0 and best > tau_min and best < tau_max:
            p = 0.5 * (y0 - y2) / den
            if p > 1.0:
                p = 1.0
            if p < -1.0:
                p = -1.0
        f[i] = 1.0 / (best + p)
        ap[i] = y1
    return f, ap, en


def track(x: np.ndarray, sr: int, fmin: float, fmax: float, hop: float = HOP, thresh: float = 0.15):
    """(f0 Hz, aperiodicity, rms, frame times in seconds) of a mono signal.
    thresh > 0 (a wide range, the pitch unknown): the shortest period whose normalised difference falls under the
    threshold, as YIN does. thresh = 0 (a narrow range around a known note): the deepest minimum in the range. A
    nearly sinusoidal voice (a soprano's "i" or "u", whose first formant sits on the fundamental) falls under any
    threshold well before its period, and the first method then reads up to 140 cents sharp."""
    x = np.ascontiguousarray(x, dtype=np.float64)
    tau_min = max(2, int(np.floor(sr / fmax)))
    tau_max = int(np.ceil(sr / fmin))
    W = int(max(2 * tau_max, 0.025 * sr))
    h = int(round(hop * sr))
    f, ap, en = _yin(x, h, W, tau_min, tau_max, thresh)
    t = (np.arange(len(f)) * h + (W + tau_max) / 2) / sr
    return f * sr, ap, np.sqrt(en), t


@njit(cache=True, fastmath=True)
def _near(x, hop, W, tau_min, tau_max):
    nfr = (len(x) - W - tau_max - 2) // hop + 1
    if nfr < 1:
        nfr = 0
    f = np.zeros(nfr)
    ap = np.ones(nfr)
    en = np.zeros(nfr)
    nt = tau_max - tau_min + 3
    c = np.ones(nt)
    for i in range(nfr):
        s = i * hop
        e0 = 0.0
        for j in range(W):
            e0 += x[s + j] * x[s + j]
        en[i] = e0 / W
        if e0 / W < 1e-12:
            continue
        best = 1
        for k in range(nt):
            tau = tau_min - 1 + k
            acc = 0.0
            e1 = 0.0
            for j in range(W):
                b = x[s + j + tau]
                t = x[s + j] - b
                acc += t * t
                e1 += b * b
            c[k] = acc / (e0 + e1 + 1e-30)
        for k in range(1, nt - 1):
            if c[k] < c[best]:
                best = k
        y0, y1, y2 = c[best - 1], c[best], c[best + 1]
        den = y0 - 2 * y1 + y2
        p = 0.0
        if den > 0:
            p = 0.5 * (y0 - y2) / den
            if p > 1.0:
                p = 1.0
            if p < -1.0:
                p = -1.0
        f[i] = 1.0 / (tau_min - 1 + best + p)
        ap[i] = y1
    return f, ap, en


def track_near(x: np.ndarray, sr: int, f0: float, semis: float = 3.5, hop: float = 0.005):
    """Pitch of a note whose semitone is known: for every frame the period within `semis` semitones of f0 at which
    the signal lies best on itself (the deepest minimum of the difference, normalised by the two windows' energy:
    0 = periodic, 1 = noise). Returns (f0 Hz, aperiodicity, rms, frame times: the middle of the two windows)."""
    x = np.ascontiguousarray(x, dtype=np.float64)
    tau_min = max(3, int(np.floor(sr / (f0 * 2 ** (semis / 12)))))
    tau_max = int(np.ceil(sr / (f0 * 2 ** (-semis / 12))))
    W = int(max(3.0 * sr / f0, 0.020 * sr))
    h = int(round(hop * sr))
    f, ap, en = _near(x, h, W, tau_min, tau_max)
    t = (np.arange(len(f)) * h + (W + sr / f0) / 2) / sr
    return f * sr, ap, np.sqrt(en), t
