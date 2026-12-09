"""Timbre consistency across the keyboard (used by test_basses.py, basses_levels.py and the README).

Two views, both normalised to their own mean (shape only; loudness is calibrated separately):
  partial profile   levels of partials 2..6 (band power +-35 cents): where the body of a bass tone lives
  envelope          third-octave spectrum from 6 f0 up (from there every band holds at least one partial;
                    lower bands hold one partial or none depending on the pitch, so comparing them across
                    keys would measure the band grid, not the instrument)
shape_jumps(inst, art) renders every key at velocity 96 and returns, per adjacent pair, the RMS difference
(dB) of each view."""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.events import NoteEvent
from core.theory import midi_to_hz

from basses_engine import partial_levels

BANDS = np.array([100.0 * 2 ** (k / 3) for k in range(21)])


def third_octaves(y: np.ndarray, t0: float, t1: float) -> np.ndarray:
    m = y[int(t0 * SR):int(t1 * SR)].mean(axis=1)
    f, p = signal.welch(m, SR, nperseg=8192)
    return np.array([10 * np.log10(p[(f >= c * 2 ** (-1 / 6)) & (f < c * 2 ** (1 / 6))].sum() + 1e-20) for c in BANDS])


def views(y: np.ndarray, p: float, short: bool) -> tuple[np.ndarray, np.ndarray]:
    t0, t1 = (0.0, 0.6) if short else (0.3, 1.8)
    pl = partial_levels(y, midi_to_hz(p), t0 + 0.02, t1)[1:6]
    return pl - pl.mean(), third_octaves(y, t0, t1)


def envelope_sel(p: float) -> np.ndarray:
    return BANDS >= 6 * midi_to_hz(p)


def shape_jumps(inst, art: str, keys=None, seed: int = 2) -> tuple[list[int], list[float], list[float]]:
    lo, hi = inst.ranges[art]
    keys = list(keys or range(int(lo), int(hi) + 1))
    short = art in ("staccato", "pizzicato")
    v = {}
    for p in keys:
        y = inst.render([NoteEvent(p, 0.0, 0.5 if short else 2.0, 96, art)], seed=seed)
        v[p] = views(y, p, short)
    jp, je = [], []
    for a, b in zip(keys[:-1], keys[1:]):
        jp.append(float(np.sqrt(np.mean((v[a][0] - v[b][0]) ** 2))))
        sel = envelope_sel(b)
        sa, sb = v[a][1][sel], v[b][1][sel]
        je.append(float(np.sqrt(np.mean(((sa - sa.mean()) - (sb - sb.mean())) ** 2))) if sel.sum() >= 2 else 0.0)
    return keys[1:], jp, je
