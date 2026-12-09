"""Mixer DSP: loop-aware (periodic) filtering, circular convolution, compressor and true-peak limiter.

Every function that has state takes `periodic=True` for loop material: the result is then exactly what the
processor would output in the steady state of an endlessly repeated loop, so the seam is seamless.
  * linear IIR filters run on [last P s of the loop, loop] (the start-up transient has died long before the
    loop starts; P = 3 s is many time constants of every filter used here);
  * convolution (hall, stage) is circular: an FFT of exactly the loop length;
  * dynamics (compressor, limiter) run their state machines on [loop, loop, loop] and keep the middle copy;
    their detectors are local (filters, 4x oversampling) and computed on the periodic signal.
Non-periodic material (stingers) uses the same code with zero history and silence after the end.
Audio arrays are float64 (n, 2) at core.SR.
"""
from __future__ import annotations

import numpy as np
import scipy.fft as sfft
from numba import njit
from scipy import ndimage, signal

from core import SR
from core.dsp import biquad

# ------------------------------------------------------------------------------------------ loops
def fold(x: np.ndarray, n: int) -> np.ndarray:
    """Fold everything past sample n back onto the start (as often as needed): an n-periodic loop."""
    y = np.zeros((n,) + x.shape[1:], dtype=np.float64)
    for k in range(0, len(x), n):
        seg = x[k:k + n]
        y[:len(seg)] += seg
    return y


def tile3(v: np.ndarray) -> np.ndarray:
    return np.concatenate([v, v, v], axis=0)


def mid3(v: np.ndarray, n: int) -> np.ndarray:
    return v[n:2 * n]


# ------------------------------------------------------------------------------------------ linear filters
def make_sos(hpf: list | None = None, bands: list | None = None, lpf: list | None = None, sr: int = SR) -> np.ndarray | None:
    """hpf = [hz, order] (Butterworth), lpf = [hz, order], bands = [[kind, f0, q, gain_db], ...] (RBJ)."""
    parts = []
    if hpf and hpf[0] > 0:
        parts.append(signal.butter(int(hpf[1]) if len(hpf) > 1 else 2, hpf[0], "high", fs=sr, output="sos"))
    if lpf and lpf[0] > 0:
        parts.append(signal.butter(int(lpf[1]) if len(lpf) > 1 else 2, lpf[0], "low", fs=sr, output="sos"))
    for b in bands or []:
        kind, f0, q, g = b
        if kind in ("peak", "lowshelf", "highshelf") and abs(g) < 1e-9:
            continue
        parts.append(biquad(kind, f0, q, g, sr))
    return np.concatenate(parts, axis=0) if parts else None


def sosfilt_periodic(sos: np.ndarray | None, x: np.ndarray, periodic: bool = True, pre_s: float = 3.0, sr: int = SR) -> np.ndarray:
    if sos is None:
        return x
    if not periodic:
        return signal.sosfilt(sos, x, axis=0)
    n = len(x)
    p = min(n, int(pre_s * sr))
    y = signal.sosfilt(sos, np.concatenate([x[n - p:], x], axis=0), axis=0)
    return y[p:]


def kweight_power(x: np.ndarray, periodic: bool = True, sr: int = SR) -> np.ndarray:
    """BS.1770 K-weighted power summed over channels, per sample (the loudness meter's z)."""
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, sr), biquad("highpass", 38.0, 0.5, 0.0, sr)])
    z = sosfilt_periodic(sos, x, periodic, sr=sr)
    return (z ** 2).sum(axis=1)


def zero_phase_side_highpass(x: np.ndarray, fc: float, periodic: bool = True, order: int = 4, sr: int = SR) -> np.ndarray:
    """Mono the lows: remove the side (L-R) content below fc with a zero-phase filter whose low-pass part has the
    magnitude of a Linkwitz-Riley crossover (|H_lp| = 1 / (1 + (f/fc)^order)); the mid signal is untouched, so
    L+R is bit-identical. Circular (exact) for loops; stingers are zero-padded first."""
    if fc <= 0:
        return x
    n = len(x)
    pad = 0 if periodic else int(0.5 * sr)
    side = 0.5 * (x[:, 0] - x[:, 1])
    if pad:
        side = np.concatenate([side, np.zeros(pad)])
    m = len(side)
    S = sfft.rfft(side, workers=-1)
    f = np.fft.rfftfreq(m, 1 / sr)
    hlp = 1.0 / (1.0 + (f / fc) ** order)
    low = sfft.irfft(S * hlp, m, workers=-1)[:n]
    y = x.copy()
    y[:, 0] -= low
    y[:, 1] += low
    return y


# ------------------------------------------------------------------------------------------ convolution
def _fold_ir(ir: np.ndarray, n: int) -> np.ndarray:
    return fold(ir.astype(np.float64), n) if len(ir) > n else np.concatenate([ir.astype(np.float64), np.zeros((n - len(ir),) + ir.shape[1:])])


class CircularConvolver:
    """True-stereo circular convolution with a fixed IR (n, 2, 2) for loops of length n."""

    def __init__(self, ir: np.ndarray, n: int):
        self.n = n
        h = _fold_ir(ir, n)
        self.H = [[sfft.rfft(h[:, i, o], workers=-1) for o in range(2)] for i in range(2)]

    def __call__(self, x: np.ndarray) -> np.ndarray:
        out = np.zeros((self.n, 2))
        for i in range(2):
            if not np.any(x[:, i]):
                continue
            X = sfft.rfft(x[:, i], workers=-1)
            for o in range(2):
                out[:, o] += sfft.irfft(X * self.H[i][o], self.n, workers=-1)
        return out


def convolve_linear(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    """True-stereo linear convolution, output length len(x) + len(ir) - 1."""
    n = len(x) + len(ir) - 1
    out = np.zeros((n, 2))
    for i in range(2):
        if not np.any(x[:, i]):
            continue
        for o in range(2):
            out[:, o] += signal.oaconvolve(x[:, i], ir[:, i, o].astype(np.float64))
    return out


def stage_ir(length: float = 0.075, seed: int = 11, taps: int = 14, sr: int = SR) -> np.ndarray:
    """Procedural early reflections of a stage (our own code): sparse taps 4..60 ms per input->output pair,
    exponentially weaker with delay, cross-channel taps weaker, softened by a 7 kHz low-pass. No direct sound.
    Normalised so that the IR's energy per input channel is 1 (send level = ER level re dry)."""
    rng = np.random.default_rng(seed)
    n = int(length * sr)
    ir = np.zeros((n, 2, 2))
    for i in range(2):
        for o in range(2):
            ts = np.sort(rng.uniform(0.004, 0.060, taps))
            g = np.exp(-ts / 0.03) * rng.uniform(0.5, 1.0, taps) * np.where(rng.random(taps) > 0.25, 1.0, -1.0)
            g *= 1.0 if i == o else 0.6
            for t, a in zip(ts, g):
                ir[int(t * sr), i, o] += a
    sos = signal.butter(2, 7000, "low", fs=sr, output="sos")
    ir = signal.sosfilt(sos, ir, axis=0)
    ir /= np.sqrt((ir[:, 0, :] ** 2).sum())
    return ir


# ------------------------------------------------------------------------------------------ compressor
@njit(cache=True)
def _comp_kernel(z, a_rms, thr, ratio, knee, a_att, a_rel):
    n = len(z)
    out = np.empty(n)
    ms = z[0]
    g = 0.0
    slope = 1.0 / ratio - 1.0
    for i in range(n):
        ms = a_rms * ms + (1.0 - a_rms) * z[i]
        lvl = -0.691 + 10.0 * np.log10(ms + 1e-20)
        over = lvl - thr
        if knee > 0.0 and over > -0.5 * knee and over < 0.5 * knee:
            gr = slope * (over + 0.5 * knee) ** 2 / (2.0 * knee)
        elif over >= 0.5 * knee:
            gr = slope * over
        else:
            gr = 0.0
        c = a_att if gr < g else a_rel
        g = c * g + (1.0 - c) * gr
        out[i] = g
    return out


def compressor_gain_db(x: np.ndarray, threshold_lufs: float, ratio: float, knee_db: float = 6.0, attack: float = 0.03,
                       release: float = 0.4, rms_time: float = 0.05, periodic: bool = True, sr: int = SR) -> np.ndarray:
    """Feed-forward compressor on the K-weighted level (LUFS-like units, stereo-linked). Returns the gain in dB
    per sample (<= 0). Periodic: the state machine runs over three copies of the loop, the middle one is kept."""
    n = len(x)
    z = kweight_power(x, periodic, sr)
    if periodic:
        z = tile3(z)
    a = lambda t: float(np.exp(-1.0 / max(1.0, t * sr)))
    g = _comp_kernel(z, a(rms_time), float(threshold_lufs), float(ratio), float(knee_db), a(attack), a(release))
    return mid3(g, n) if periodic else g


# ------------------------------------------------------------------------------------------ true-peak limiter
def true_peak_envelope(x: np.ndarray, periodic: bool = True, chunk: int = 1 << 20) -> np.ndarray:
    """Per-sample true-peak envelope: max |.| over both channels of the 4x oversampled signal in the window
    around each sample (+-3 oversampled points). Periodic: computed on the circularly padded loop."""
    n = len(x)
    K = 256
    if periodic:
        xp = np.concatenate([x[n - K:] if n >= K else fold(np.tile(x, (K // n + 1, 1)), K), x, x[:K]], axis=0)
    else:
        xp = np.concatenate([np.zeros((K, 2)), x, np.zeros((K, 2))], axis=0)
    env = np.empty(n)
    for s0 in range(0, n, chunk):
        s1 = min(n, s0 + chunk)
        seg = xp[s0:s1 + 2 * K]                         # covers [s0 - K, s1 + K) of the loop
        up = signal.resample_poly(seg, 4, 1, axis=0)
        a = np.abs(up).max(axis=1)
        a = ndimage.maximum_filter1d(a, size=7, mode="nearest")
        env[s0:s1] = a[4 * K: 4 * K + 4 * (s1 - s0): 4]
    return np.maximum(env, np.abs(x).max(axis=1))


@njit(cache=True)
def _release_db(gmin_db, a_rel):
    n = len(gmin_db)
    out = np.empty(n)
    e = gmin_db[0]
    for i in range(n):
        t = gmin_db[i]
        if t < e:
            e = t
        else:
            e = t + (e - t) * a_rel
        out[i] = e
    return out


def limiter_gain_db(env: np.ndarray, ceiling_db: float, lookahead: float = 0.004, release: float = 0.12,
                    periodic: bool = True, sr: int = SR) -> np.ndarray:
    """Look-ahead peak limiter on a precomputed (true-peak) envelope. The required gain is min-filtered over the
    look-ahead window ahead of each sample, released exponentially (in dB), then smoothed by a causal Hann
    window of the look-ahead length: because every value in that window is already <= the gain needed at the
    peak, the smoothed curve still reaches it in time (no overshoot) and has no corners (no distortion clicks)."""
    n = len(env)
    L = max(3, int(lookahead * sr))
    req_db = np.minimum(0.0, ceiling_db - 20 * np.log10(np.maximum(env, 1e-12)))
    if periodic:
        req_db = tile3(req_db)
    else:
        req_db = np.concatenate([req_db, np.zeros(L)])
    # forward-looking minimum over [i, i + L - 1]
    gmin = ndimage.minimum_filter1d(req_db, size=L, origin=-(L // 2), mode="wrap" if periodic else "nearest")
    rel = _release_db(gmin, float(np.exp(-1.0 / (release * sr))))
    w = np.hanning(L + 2)[1:-1]
    w /= w.sum()
    sm = signal.oaconvolve(rel, w)[: len(rel)]          # causal: out[i] = sum_k w[k] rel[i-k]
    sm[:L] = np.minimum(sm[:L], rel[:L])
    return mid3(sm, n) if periodic else sm[:n]
