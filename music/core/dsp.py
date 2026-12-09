"""Small DSP building blocks. Audio is numpy float arrays: mono (n,) or stereo (n, 2), at core.SR."""
from __future__ import annotations

import numpy as np
from scipy import signal

from . import SR


def db_to_amp(db):
    return 10.0 ** (np.asarray(db, dtype=float) / 20.0)


def amp_to_db(a, floor=1e-12):
    return 20.0 * np.log10(np.maximum(np.abs(np.asarray(a, dtype=float)), floor))


def to_stereo(x: np.ndarray) -> np.ndarray:
    if x.ndim == 1:
        return np.stack([x, x], axis=1)
    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x


def to_mono(x: np.ndarray) -> np.ndarray:
    return x if x.ndim == 1 else x.mean(axis=1)


def secs(n: float, sr: int = SR) -> int:
    """seconds -> samples (rounded)."""
    return int(round(n * sr))


def raised_cosine(n: int, rising: bool = True) -> np.ndarray:
    """A smooth 0->1 (or 1->0) ramp of n samples with zero slope at both ends (no click)."""
    if n <= 0:
        return np.zeros(0)
    r = 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)
    return r if rising else r[::-1]


def fade(x: np.ndarray, fade_in: int = 0, fade_out: int = 0) -> np.ndarray:
    """Raised-cosine fades in samples, applied in place-safe copy."""
    y = np.array(x, dtype=np.float64 if x.dtype == np.float64 else np.float32, copy=True)
    if fade_in > 0:
        k = min(fade_in, len(y))
        r = raised_cosine(k, True)
        y[:k] *= r[:, None] if y.ndim == 2 else r
    if fade_out > 0:
        k = min(fade_out, len(y))
        r = raised_cosine(k, False)
        y[len(y) - k:] *= r[:, None] if y.ndim == 2 else r
    return y


def adsr(n: int, attack: float, decay: float, sustain: float, release: float, gate: int, sr: int = SR,
         curve: float = 4.0) -> np.ndarray:
    """Amplitude envelope of n samples. gate = note-off sample index. Attack is a raised cosine; decay and
    release are exponential-ish (curve = steepness). Ends exactly at 0 if n covers the release."""
    env = np.zeros(n)
    a = max(1, secs(attack, sr))
    d = max(1, secs(decay, sr))
    r = max(1, secs(release, sr))
    t = np.arange(n)
    # attack + decay + sustain until gate
    seg = np.where(t < a, raised_cosine(a, True)[np.minimum(t, a - 1)], 0.0)
    dec_t = np.clip((t - a) / d, 0, 1)
    dec = sustain + (1 - sustain) * (np.exp(-curve * dec_t) - np.exp(-curve)) / (1 - np.exp(-curve))
    env = np.where(t < a, seg, dec)
    level_at_gate = env[min(gate, n - 1)] if gate < n else env[-1]
    rel_t = np.clip((t - gate) / r, 0, 1)
    rel = level_at_gate * (np.exp(-curve * rel_t) - np.exp(-curve)) / (1 - np.exp(-curve))
    env = np.where(t >= gate, rel, env)
    return env


def release_curve(n: int, curve: float = 5.0) -> np.ndarray:
    """1 -> 0 over n samples, exponential shape that lands exactly on 0 (natural decay, no click)."""
    if n <= 0:
        return np.zeros(0)
    t = np.linspace(0, 1, n, endpoint=False) + 0.5 / n
    return (np.exp(-curve * t) - np.exp(-curve)) / (1 - np.exp(-curve))


def butter(x: np.ndarray, kind: str, freq, order: int = 2, sr: int = SR) -> np.ndarray:
    """Zero-phase-free (causal) Butterworth filter via SOS. kind: 'low', 'high', 'band', 'stop'."""
    sos = signal.butter(order, freq, btype=kind, fs=sr, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def biquad(kind: str, f0: float, q: float = 0.707, gain_db: float = 0.0, sr: int = SR):
    """RBJ cookbook biquad as SOS row. kind: lowpass highpass bandpass notch peak lowshelf highshelf."""
    A = 10 ** (gain_db / 40.0)
    w0 = 2 * np.pi * f0 / sr
    cw, sw = np.cos(w0), np.sin(w0)
    alpha = sw / (2 * q)
    if kind == "lowpass":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]; a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "highpass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]; a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "bandpass":
        b = [alpha, 0, -alpha]; a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "notch":
        b = [1, -2 * cw, 1]; a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "peak":
        b = [1 + alpha * A, -2 * cw, 1 - alpha * A]; a = [1 + alpha / A, -2 * cw, 1 - alpha / A]
    elif kind in ("lowshelf", "highshelf"):
        sq = 2 * np.sqrt(A) * alpha
        if kind == "lowshelf":
            b = [A * ((A + 1) - (A - 1) * cw + sq), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - sq)]
            a = [(A + 1) + (A - 1) * cw + sq, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - sq]
        else:
            b = [A * ((A + 1) + (A - 1) * cw + sq), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - sq)]
            a = [(A + 1) - (A - 1) * cw + sq, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - sq]
    else:
        raise ValueError(kind)
    b = np.array(b) / a[0]
    a = np.array(a) / a[0]
    return np.concatenate([b, a])[None, :]


def eq(x: np.ndarray, bands: list[tuple], sr: int = SR) -> np.ndarray:
    """Apply a chain of biquads: bands = [(kind, f0, q, gain_db), ...]."""
    if not bands:
        return x
    sos = np.concatenate([biquad(k, f, q, g, sr) for (k, f, q, g) in bands], axis=0)
    return signal.sosfilt(sos, x, axis=0)


def dc_block(x: np.ndarray, hz: float = 8.0, sr: int = SR) -> np.ndarray:
    """Remove DC / sub-sonic drift with a 2nd-order high-pass."""
    return butter(x, "high", hz, order=2, sr=sr)


def pan_stereo(x: np.ndarray, pan: float, width: float = 1.0) -> np.ndarray:
    """Place a source. pan -1 (left) .. +1 (right), constant-power. For stereo input, `width` scales the
    side signal (0 = mono, 1 = as recorded) and the result is then balanced toward `pan`."""
    x = to_stereo(np.asarray(x))
    pan = float(np.clip(pan, -1.0, 1.0))
    mid = 0.5 * (x[:, 0] + x[:, 1])
    side = 0.5 * (x[:, 0] - x[:, 1]) * width * (1.0 - 0.5 * abs(pan))
    th = (pan + 1.0) * np.pi / 4.0            # constant-power law on the mid signal; centre = unity per channel
    gl, gr = np.cos(th) * np.sqrt(2.0), np.sin(th) * np.sqrt(2.0)
    return np.stack([mid * gl + side, mid * gr - side], axis=1)


def mix_into(out: np.ndarray, buf: np.ndarray, start: int) -> None:
    """Add buf into out at sample `start` (clipped to out's length; negative start is allowed)."""
    if start >= len(out) or start + len(buf) <= 0:
        return
    s0 = max(0, start)
    b0 = s0 - start
    n = min(len(buf) - b0, len(out) - s0)
    if out.ndim == 2 and buf.ndim == 1:
        out[s0:s0 + n] += buf[b0:b0 + n, None]
    else:
        out[s0:s0 + n] += buf[b0:b0 + n]


def envelope_follower(x: np.ndarray, attack: float = 0.005, release: float = 0.05, sr: int = SR) -> np.ndarray:
    """Peak envelope (mono) with one-pole attack/release smoothing."""
    from numba import njit
    m = np.abs(to_mono(x)).astype(np.float64)
    return _env(m, np.exp(-1.0 / (attack * sr)), np.exp(-1.0 / (release * sr)))


def _env_py(m, ca, cr):
    out = np.empty_like(m)
    e = 0.0
    for i in range(len(m)):
        v = m[i]
        c = ca if v > e else cr
        e = c * e + (1 - c) * v
        out[i] = e
    return out


try:
    from numba import njit as _njit
    _env = _njit(cache=True)(_env_py)
except Exception:  # pragma: no cover
    _env = _env_py


def lfo(n: int, rate_hz: float, sr: int = SR, phase: float = 0.0) -> np.ndarray:
    return np.sin(2 * np.pi * rate_hz * np.arange(n) / sr + phase)


def smooth_noise(n: int, rate_hz: float, rng: np.random.Generator, sr: int = SR) -> np.ndarray:
    """Band-limited random wander in -1..1 (for vibrato drift, bow pressure, pitch jitter)."""
    k = max(4, int(n * rate_hz / sr) + 4)
    pts = rng.uniform(-1, 1, k)
    xp = np.linspace(0, n, k)
    from scipy.interpolate import CubicSpline
    return np.clip(CubicSpline(xp, pts)(np.arange(n)), -1.5, 1.5) / 1.5
