"""DSP pieces of the electric pianos: the spectral morph between velocity layers (a minimum-phase EQ designed
from third-octave band differences), the damper envelope, the tremolo, per-strike filters, the output limiter.

allpass2 and safety_limiter are copied from music/instruments/piano/piano_dsp.py, damper_gain from
music/instruments/mallets/mallets_common.py (folders never import each other): all our own code.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core import SR  # noqa: E402
from core.dsp import biquad  # noqa: E402

LN1000 = 6.907755278982137        # ln(1000): T60 -> decay rate (amplitude ~ exp(-LN1000 t / T60))
MORPH_NFFT = 8192                 # 5.9 Hz per bin: resolves the third-octave bands around a 40 Hz fundamental
MORPH_TAPS = 4096


def k_weight_db(freqs: np.ndarray) -> np.ndarray:
    """K-weighting (BS.1770, as core.analysis applies it) in dB at the given frequencies."""
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, SR), biquad("highpass", 38.0, 0.5, 0.0, SR)])
    _, h = signal.sosfreqz(sos, worN=np.asarray(freqs, dtype=float), fs=SR)
    return 20 * np.log10(np.abs(h) + 1e-12)


def morph_fir(band_hz: np.ndarray, gain_db: np.ndarray) -> np.ndarray:
    """Minimum-phase FIR whose magnitude follows gain_db at the band centres (linear in dB over log frequency,
    flat outside). Minimum phase: no pre-ringing in front of an attack. Homomorphic design: the cepstrum of the
    log magnitude, folded onto positive time."""
    f = np.fft.rfftfreq(MORPH_NFFT, 1.0 / SR)
    g = np.interp(np.log2(np.maximum(f, 1.0)), np.log2(band_hz), gain_db)
    L = g * (np.log(10.0) / 20.0)
    c = np.fft.irfft(L, MORPH_NFFT)
    half = MORPH_NFFT // 2
    c[1:half] *= 2.0
    c[half + 1:] = 0.0
    h = np.fft.irfft(np.exp(np.fft.rfft(c, MORPH_NFFT)), MORPH_NFFT)[:MORPH_TAPS].copy()
    nf = MORPH_TAPS // 8
    h[-nf:] *= 0.5 + 0.5 * np.cos(np.pi * (np.arange(nf) + 0.5) / nf)
    return h


def convolve_head(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """x filtered by h, same length as x (h is causal, minimum phase: nothing is lost in front)."""
    return signal.fftconvolve(x, h, mode="full")[: len(x)]


def allpass2(f0: float, q: float) -> np.ndarray:
    """2nd-order allpass (RBJ): flat magnitude, phase turning through -pi at f0 (width ~ f0 / q)."""
    w0 = 2 * np.pi * min(f0, 0.45 * SR) / SR
    alpha = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    b = np.array([1 - alpha, -2 * c, 1 + alpha])
    a = np.array([1 + alpha, -2 * c, 1 - alpha])
    return np.concatenate([b / a[0], a / a[0]])[None, :]


def cos_out(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 + 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def damper_gain(n: int, gate: int, t60: float, onset: float = 0.012) -> np.ndarray:
    """Gain: 1 until `gate`, then an exponential decay with the given T60 whose rate fades in over `onset`
    seconds (felt settling on the tine: no step in the slope, so no click)."""
    g = np.ones(n)
    if gate >= n:
        return g
    t = np.arange(n - gate) / SR
    on = max(onset, 1e-4)
    u = np.clip(t / on, 0.0, 1.0)
    ramp_int = np.where(t < on, on * (u ** 3 - 0.5 * u ** 4), on * 0.5 + (t - on))
    g[gate:] = np.exp(-(LN1000 / t60) * ramp_int)
    return g


def tremolo_gains(start: int, n: int, rate: float, depth: float, mode: str, shape: float = 1.5) -> np.ndarray:
    """(n, 2) channel gains of the tremolo for samples start .. start + n - 1 of the PIECE (one oscillator for the
    whole instrument: every note pulses together).
    pan: the signal moves between the channels with a constant-power law (the sum of the two channel powers
    never changes); the oscillator is a rounded square, tanh(shape sin) / tanh(shape).
    amp: both channels are turned down and up together by a sine, the gain swinging between 1 and 1 - depth,
    scaled so that the mean power stays what it was without tremolo."""
    t = (start + np.arange(n)) / SR
    s = np.sin(2 * np.pi * rate * t)
    if mode == "pan":
        s = np.tanh(shape * s) / np.tanh(shape)
        th = (np.pi / 4.0) * (1.0 + depth * s)
        return np.stack([np.sqrt(2.0) * np.cos(th), np.sqrt(2.0) * np.sin(th)], axis=1)
    g = 1.0 - depth * (0.5 - 0.5 * s)
    g = g / np.sqrt((1.0 - depth / 2.0) ** 2 + depth ** 2 / 8.0)
    return np.stack([g, g], axis=1)


@njit(cache=True)
def _release_smooth(g, coef):
    out = np.empty_like(g)
    prev = 1.0
    for i in range(len(g)):
        v = prev + (1.0 - prev) * coef          # recover toward 1
        if g[i] < v:
            v = g[i]
        out[i] = v
        prev = v
    return out


def safety_limiter(x: np.ndarray, thr_db: float = -1.4, look: float = 0.005, release: float = 0.25
                   ) -> tuple[np.ndarray, float]:
    """Look-ahead peak limiter for the instrument output (offline, zero latency), linked over both channels.
    Gain g[n] <= thr / |x[n]| at every sample: a centred minimum filter followed by a box average of the same
    width can only stay below the required gain; then a one-pole recovery. Returns x untouched unless a sample
    exceeds thr_db: only fortissimo chords of many notes. Returns (y, max gain reduction dB)."""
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
