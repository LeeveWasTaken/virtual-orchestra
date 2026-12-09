"""Procedural parts of the taiko (our own code): membrane modes with the strike pitch glide, a continuous
membrane ring for rolls, and a wooden-body "knock" resonator bank for the rim click (ka).

Physics in one paragraph: a struck membrane's lowest mode (0,1) dominates a big drum's boom. At large
amplitudes the head's tension rises with displacement, so the pitch starts high and falls back within
~0.1 s while the amplitude decays (the taiko "doon" glide). Higher modes (1,1) ~1.59 f0, (2,1) ~2.14 f0 ...
are excited more by hard strokes and decay faster. A wooden shell or rim struck by a stick rings in a few
short, damped plate/bar modes between ~0.5 and 3 kHz.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.dsp import raised_cosine


def membrane_mode(n: int, f0: float, t60: float, glide: float = 0.0, glide_tau: float = 0.08,
                  attack: float = 0.003, bloom: float = 0.0) -> np.ndarray:
    """One decaying mode, mono float64, peak amplitude ~1. Starts at phase 0 (sin), so there is no step.
    glide: relative pitch excess at the strike (0.1 = +10 %) falling back with glide_tau.
    bloom > 0: the mode builds up with time constant `bloom` (sympathetic shell/air ring) instead of a hit."""
    t = np.arange(n) / SR
    f = f0 * (1.0 + glide * np.exp(-t / glide_tau))
    ph = 2.0 * np.pi * (np.cumsum(f) - f[0]) / SR
    env = np.exp(-6.9078 * t / t60)
    if bloom > 0:
        env = env * (1.0 - np.exp(-t / bloom))
    else:
        a = max(2, int(attack * SR))
        env[:a] *= raised_cosine(a, True)
    k = min(n, int(0.05 * SR))                       # land on zero at the end of the buffer
    env[n - k:] *= raised_cosine(k, False)
    return env * np.sin(ph)


def ring_roll(n: int, times: np.ndarray, amps: np.ndarray, f0: float, tau: float, kappa: float = 0.03,
              rise: float = 0.012) -> np.ndarray:
    """A membrane mode kept ringing by a roll: ONE oscillator (constant phase continuity, so successive
    strokes do not add with random phases and make the boom wobble), amplitude = sum of the strokes'
    exponentially decaying contributions (time constant tau, each rising over `rise` s), pitch raised a
    little with amplitude (kappa: tension modulation)."""
    nb = n // 64 + 2
    tb = np.arange(nb) * 64 / SR
    A = np.zeros(nb)
    for t0, a in zip(times, amps):
        m = tb >= t0
        dt = tb[m] - t0
        A[m] += a * np.exp(-dt / tau) * (1.0 - np.exp(-dt / rise))
    Aref = max(A.max(), 1e-9)
    env = np.interp(np.arange(n), tb * SR, A)
    f = f0 * (1.0 + kappa * np.interp(np.arange(n), tb * SR, A / Aref))
    ph = 2.0 * np.pi * (np.cumsum(f) - f[0]) / SR
    k = min(n, int(0.05 * SR))
    env[n - k:] *= raised_cosine(k, False)
    return env * np.sin(ph)


def resonator_bank(excitation: np.ndarray, modes: list[tuple[float, float, float]], n: int) -> np.ndarray:
    """Excite two-pole resonators (freq Hz, decay time constant s, gain) with a mono excitation; mono out
    of length n, normalised so the strongest mode's impulse response peaks at its gain."""
    x = np.zeros(n)
    m = min(n, len(excitation))
    x[:m] = excitation[:m]
    y = np.zeros(n)
    for f, tau, g in modes:
        r = np.exp(-1.0 / (tau * SR))
        w = 2 * np.pi * f / SR
        b = [(1 - r * r) * np.sin(w)]
        a = [1.0, -2 * r * np.cos(w), r * r]
        y += g * signal.lfilter(b, a, x)
    return y
