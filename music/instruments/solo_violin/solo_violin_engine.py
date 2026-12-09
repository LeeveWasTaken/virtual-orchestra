"""Solo violin: DSP helpers (variable-rate resampling, pitch tracking, band morph, envelopes).

Copied from elsewhere (core is read-only and instrument folders import nothing from each other; README
"Copied functions"):
  _vcore / vresample   core.resample._core with one read position per output sample (as the violins folder
                       does it), so pitch, glides and the vibrato correction are one resampling pass. Uses
                       core.resample._TABLE (Kaiser-windowed sinc, 32 zero crossings).
  yin_track            core.analysis.pitch_track_yin, but it returns every frame with its centre time and
                       energy (the core version drops quiet frames, which loses the time axis the vibrato
                       curves need).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.resample import _RES, _TABLE, _ZC

CTRL = 64          # control-rate block (samples): dynamics, pitch and vibrato curves


# ------------------------------------------------------------------------------------------ resampling
@njit(cache=True, fastmath=True)
def _vcore(x, pos, table, zc, res):
    n, ch = x.shape
    m = len(pos)
    out = np.zeros((m, 2), dtype=np.float32)
    for i in range(m):
        p = pos[i]
        if i + 1 < m:
            step = pos[i + 1] - p
        elif i > 0:
            step = p - pos[i - 1]
        else:
            step = 1.0
        cutoff = 1.0
        if step > 1.0:
            cutoff = 1.0 / step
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
            acc1 += w * x[j, 1 if ch > 1 else 0]
        out[i, 0] = acc0 * cutoff
        out[i, 1] = acc1 * cutoff
    return out


def vresample(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read stereo x at fractional input positions `pos` (one per output sample). Band-limited."""
    return _vcore(np.ascontiguousarray(x, dtype=np.float32), np.ascontiguousarray(pos, dtype=np.float64),
                  _TABLE, _ZC, _RES)


def positions(step: np.ndarray, start: float) -> np.ndarray:
    """Read positions from a per-sample step curve: pos[0] = start, pos[i] = start + sum(step[:i])."""
    pos = np.empty(len(step))
    pos[0] = 0.0
    np.cumsum(step[:-1], out=pos[1:])
    return pos + start


# ------------------------------------------------------------------------------------------ shapes
def smoothstep(u):
    u = np.clip(u, 0.0, 1.0)
    return u * u * (3 - 2 * u)


def raised(u):
    """0 -> 1 raised cosine on u in [0, 1] (clipped)."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(u, 0.0, 1.0))


def release_shape(n: int, curve: float = 5.0) -> np.ndarray:
    """1 -> 0 over n samples, exponential, landing exactly on 0."""
    if n <= 0:
        return np.zeros(0)
    t = (np.arange(n) + 0.5) / n
    return (np.exp(-curve * t) - np.exp(-curve)) / (1 - np.exp(-curve))


# ------------------------------------------------------------------------------------------ pitch tracking
def yin_track(m: np.ndarray, expected_hz: float, t0: float, t1: float, search_cents: float = 150.0,
              hop: float = 0.005) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """YIN pitch track of mono m between t0 and t1: (frame centre times s, cents against expected_hz,
    aperiodicity 0..1, frame energy). One frame per hop; nothing is dropped. The time of a frame is the
    centre of the stretch it compares (window + lag), so a 5 Hz vibrato keeps its phase."""
    m = np.asarray(m, dtype=np.float64)
    tau_lo = int(np.floor(SR / (expected_hz * 2 ** (search_cents / 1200))))
    tau_hi = int(np.ceil(SR / (expected_hz * 2 ** (-search_cents / 1200)))) + 1
    W = max(2 * tau_hi, int(0.020 * SR))
    h = int(round(hop * SR))
    starts = np.arange(int(t0 * SR), max(int(t0 * SR) + 1, int(t1 * SR) - W - tau_hi - 1), h)
    n = 1 << int(np.ceil(np.log2(2 * W + tau_hi + 2)))
    taus = np.arange(tau_hi + 1)
    ts, cs, ap, en = [], [], [], []
    for s0 in starts:
        fr = m[s0: s0 + W + tau_hi + 1]
        if len(fr) < W + tau_hi + 1:
            break
        a = fr[:W]
        corr = np.fft.irfft(np.fft.rfft(fr, n) * np.conj(np.fft.rfft(a, n)), n)[: tau_hi + 1]
        e = np.concatenate([[0.0], np.cumsum(fr ** 2)])
        d = (e[W] - e[0]) + (e[taus + W] - e[taus]) - 2 * corr
        d[0] = 0.0
        cm = d[1:] * np.arange(1, tau_hi + 1) / np.maximum(np.cumsum(d[1:]), 1e-20)
        cmnd = np.concatenate([[1.0], cm])
        lo = max(2, tau_lo)
        i = lo + int(np.argmin(cmnd[lo:tau_hi]))
        y0, y1, y2 = cmnd[i - 1], cmnd[i], cmnd[min(i + 1, tau_hi)]
        den = y0 - 2 * y1 + y2
        p = 0.5 * (y0 - y2) / den if den != 0 else 0.0
        tau = i + float(np.clip(p, -1.0, 1.0))
        ts.append((s0 + 0.5 * (W + tau)) / SR)
        cs.append(1200 * np.log2(SR / tau / expected_hz))
        ap.append(float(cmnd[i]))
        en.append(float(np.mean(a ** 2)))
    return np.array(ts), np.array(cs), np.array(ap), np.array(en)


def gated_pitch(m: np.ndarray, expected_hz: float, t0: float, t1: float, gate_db: float = 30.0) -> float:
    """Mean pitch (cents against expected_hz) over the frames that are periodic (aperiodicity < 0.35) and
    within gate_db of the loudest frame: silence and noise do not count (a one-shot ends in silence)."""
    ts, cs, ap, en = yin_track(m, expected_hz, t0, t1)
    if len(cs) == 0:
        return float("nan")
    edb = 10 * np.log10(en + 1e-30)
    ok = (ap < 0.35) & (edb > edb.max() - gate_db)
    if ok.sum() < 3:
        ok = edb > edb.max() - gate_db
    return float(np.mean(cs[ok]))


# ------------------------------------------------------------------------------------------ colour shelf
def shelf_fc(pitch: float) -> float:
    """Corner of the dynamic shelf: between the 7th and the 8th harmonic, inside 2.2 .. 7 kHz. Measured on
    the sustain recordings: from the soft to the loud take the harmonics 1 to 6 keep their level (+-3 dB, no
    trend), the harmonics from the 8th up gain 5 to 10 dB."""
    return float(np.clip(7.5 * 440.0 * 2 ** ((pitch - 69) / 12), 2200.0, 7000.0))


@lru_cache(maxsize=1024)
def _lr8(fc: float) -> tuple[np.ndarray, np.ndarray]:
    lp = signal.butter(4, fc, "low", fs=SR, output="sos")
    hp = signal.butter(4, fc, "high", fs=SR, output="sos")
    return np.concatenate([lp, lp]), np.concatenate([hp, hp])


def split_hi(x: np.ndarray, pitch: float) -> tuple[np.ndarray, np.ndarray]:
    """(low, high) around shelf_fc(pitch): an 8th-order Linkwitz-Riley pair (48 dB per octave: a violin's
    spectrum falls steeply up there, a gentler split would mostly move the harmonics under the corner). The
    two bands are in phase at every frequency, so low + g x high is a shelf without a dip, and low + high is
    the input (all-passed)."""
    lp, hp = _lr8(round(shelf_fc(pitch), 1))
    x = np.asarray(x, dtype=np.float64)
    return signal.sosfilt(lp, x, axis=0), signal.sosfilt(hp, x, axis=0)


def shelf(x: np.ndarray, pitch: float, gain_db) -> np.ndarray:
    """The band above shelf_fc(pitch) scaled by gain_db (a number, or one value per sample)."""
    low, high = split_hi(x, pitch)
    g = 10 ** (np.asarray(gain_db, dtype=float) / 20)
    return low + high * (g[:, None] if g.ndim else g)


def hi_share(x: np.ndarray, pitch: float, weight=None) -> float:
    """Share (0..1) of the power above shelf_fc(pitch), from the power spectrum (a sharp cut: this is the
    measure of the colour, not the filter that changes it); weight = a filter applied first (K-weighting)."""
    y = np.asarray(x, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    if weight is not None:
        y = weight(y)
    f, P = signal.welch(y, SR, nperseg=min(4096, len(y)), axis=0)
    P = P.sum(axis=1)
    return float(P[f >= shelf_fc(pitch)].sum() / (P[f >= 100.0].sum() + 1e-30))


# ------------------------------------------------------------------------------------------ levels
def frames_power(m: np.ndarray, hop: int) -> np.ndarray:
    nf = len(m) // hop
    return (m[: nf * hop].reshape(nf, hop) ** 2).mean(axis=1) + 1e-14


def env_db(m: np.ndarray, win: float) -> np.ndarray:
    return 10 * np.log10(frames_power(np.asarray(m, dtype=np.float64), max(1, int(win * SR))))


# ------------------------------------------------------------------------------------------ safety limiter
def limit(x: np.ndarray, ceiling_db: float = -1.5, lookahead: float = 0.004, release: float = 0.08) -> tuple[np.ndarray, float]:
    """Look-ahead peak limiter for the rare sum that would clip (four plucked strings ringing at fff). Returns
    (audio, largest gain reduction in dB). If no sample exceeds the ceiling the input is returned untouched
    (0 dB). Otherwise the gain falls to what the next `lookahead` seconds need (minimum over the window, then
    its mean: a smooth ramp that is down before the peak arrives) and recovers with `release`."""
    c = 10 ** (ceiling_db / 20)
    pk = np.abs(x).max(axis=1)
    if pk.max() <= c:
        return x, 0.0
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    n = max(2, int(lookahead * SR))
    need = np.minimum(1.0, c / np.maximum(pk, 1e-12))
    g = minimum_filter1d(need, 2 * n + 1, mode="nearest")
    # release: the gain may rise only slowly (one-pole on the way up, immediate on the way down)
    a = np.exp(-1.0 / (release * SR))
    out = np.empty_like(g)
    _release(g, out, a)
    out = uniform_filter1d(out, n, mode="nearest")
    out = np.minimum(out, need)
    return x * out[:, None], float(-20 * np.log10(out.min()))


@njit(cache=True)
def _release(g, out, a):
    cur = 1.0
    for i in range(len(g)):
        cur = g[i] if g[i] < cur else a * cur + (1.0 - a) * g[i]
        out[i] = cur
