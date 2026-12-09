"""Convolution reverb with procedurally generated impulse responses (we own them: no third-party IRs).

    ir = hall_ir()                       # (n, 2, 2) true-stereo IR: ir[:, in_ch, out_ch]
    wet = convolve(x, ir)                # stereo wet signal, same length as x + len(ir) - 1

The hall: frequency-dependent exponential decay (octave bands, low end longer, highs shorter, like air and
stone), a gradual build-up of echo density, sparse early reflections (side walls, ceiling) and pre-delay.
Defaults describe a large stone hall ("the drowned cathedral", RT60 ~2.4 s mid).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy import signal

from . import SR

OCTAVES = [63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def _rt_profile(rt60: float) -> dict:
    # multipliers on the mid RT60 per octave band
    mul = {63: 1.35, 125: 1.3, 250: 1.15, 500: 1.05, 1000: 1.0, 2000: 0.88, 4000: 0.7, 8000: 0.5, 16000: 0.32}
    return {f: rt60 * m for f, m in mul.items()}


@lru_cache(maxsize=16)
def hall_ir(rt60: float = 2.4, predelay: float = 0.024, length: float | None = None, seed: int = 7,
            early: bool = True, brightness: float = 1.0, sr: int = SR) -> np.ndarray:
    """True-stereo IR, shape (n, 2, 2): [:, i, o] = from input channel i to output channel o.
    Unit-ish energy: a full-scale signal through it at wet=1.0 comes out at roughly the same loudness."""
    rng = np.random.default_rng(seed)
    if length is None:
        length = min(6.0, rt60 * 1.6 + predelay + 0.2)
    n = int(length * sr)
    t = np.arange(n) / sr
    rts = _rt_profile(rt60)
    ir = np.zeros((n, 2, 2))
    for i in range(2):
        for o in range(2):
            noise = rng.standard_normal(n)
            acc = np.zeros(n)
            for k, fc in enumerate(OCTAVES):
                lo, hi = fc / np.sqrt(2), min(fc * np.sqrt(2), sr / 2 * 0.98)
                if lo >= hi:
                    continue
                sos = signal.butter(2, [lo, hi], "band", fs=sr, output="sos")
                band = signal.sosfilt(sos, noise)
                rt = rts[fc] * (brightness if fc >= 2000 else 1.0)
                decay = np.exp(-6.907755 * t / rt)          # -60 dB at t = rt
                tilt = 1.0 if fc <= 4000 else 0.8 if fc == 8000 else 0.5
                acc += band * decay * tilt
            # density build-up over the first ~80 ms
            build = 1 - np.exp(-t / 0.035)
            acc *= build
            cross = 0.55 if i != o else 1.0                    # less energy across channels
            ir[:, i, o] = acc * cross
    # pre-delay
    pd = int(predelay * sr)
    ir = np.concatenate([np.zeros((pd, 2, 2)), ir[: n - pd]], axis=0)
    if early:
        taps = sorted(rng.uniform(0.006, 0.085, 18))
        for k, tt in enumerate(taps):
            g = 0.55 * np.exp(-tt / 0.05) * rng.uniform(0.6, 1.0)
            idx = int((tt + predelay * 0.4) * sr)
            o = k % 2
            i = (k // 2) % 2
            if idx < n:
                ir[idx, i, o] += g * (1 if rng.random() > 0.3 else -1)
                ir[idx + 1 if idx + 1 < n else idx, i, 1 - o] += 0.4 * g
        # soften the early taps a little (stone is not a mirror)
        sos = signal.butter(1, 6000, "low", fs=sr, output="sos")
        ir[: int(0.12 * sr)] = signal.sosfilt(sos, ir[: int(0.12 * sr)], axis=0)
    # normalise: energy of the direct-path response of one input channel ~= 1
    e = np.sqrt((ir[:, 0, :] ** 2).sum())
    ir /= e
    # fade the very end
    f = int(0.05 * sr)
    ir[-f:] *= np.linspace(1, 0, f)[:, None, None]
    return ir.astype(np.float32)


def convolve(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    """True-stereo convolution. x: (n, 2). Returns (n + len(ir) - 1, 2) float64."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    n = len(x) + len(ir) - 1
    out = np.zeros((n, 2))
    for i in range(2):
        if not np.any(x[:, i]):
            continue
        for o in range(2):
            out[:, o] += signal.oaconvolve(x[:, i], ir[:, i, o].astype(np.float64))
    return out


def add_reverb(x: np.ndarray, wet_db: float = -12.0, ir: np.ndarray | None = None, keep_length: bool = False) -> np.ndarray:
    """dry + wet. wet_db is the send level (wet relative to dry). Returns x extended by the IR tail unless
    keep_length."""
    if ir is None:
        ir = hall_ir()
    wet = convolve(x, ir) * 10 ** (wet_db / 20)
    dry = np.zeros_like(wet)
    dry[: len(x)] = x if x.ndim == 2 else np.stack([x, x], axis=1)
    y = dry + wet
    return y[: len(x)] if keep_length else y
