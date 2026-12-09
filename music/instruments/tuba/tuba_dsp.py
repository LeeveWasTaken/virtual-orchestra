"""DSP building blocks for the tuba (our own code).

  flatten_pitch(x, t0, hop, c)    a take with its measured slow pitch drift removed (read_var with steps).
  read_var(x, pos0, steps)        windowed-sinc reader with a per-sample step (pitch glides for slurs).
                                  Same kernel as core.resample (Kaiser, 32 zero crossings), band-limited
                                  per sample (cutoff = min(1, 1/step)), so nothing aliases.
  extend_loop(x, need, a, b, r)   sustain extension: loop [a, b) with a crossfade whose gain law keeps the
                                  power constant for the measured correlation r of the two joined segments.
  svf_chain(x, sections, gains)   TPT state-variable filters (Simper): bell / low shelf / high shelf with
                                  gains that change every control block without zipper noise or blow-ups.
  phase_rotate(x)                 allpass cascade: lower crest factor at the same spectrum (headroom).
  exciter(x, drive)               band-limited brass "brassiness": the 90-1400 Hz band is normalised by its
                                  envelope, shaped by a smooth even+odd nonlinearity at 2x oversampling,
                                  high-passed at 250 Hz and added with a time-varying drive.
"""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.dsp import raised_cosine
from core.resample import _RES, _TABLE, _ZC

CTRL = 64


@njit(cache=True, fastmath=True)
def _read_var(x, pos0, steps, table, zc, res):
    n = x.shape[0]
    m = steps.shape[0]
    out = np.zeros((m, 2), dtype=np.float32)
    pos = pos0
    for i in range(m):
        st = steps[i]
        cutoff = 1.0 if st <= 1.0 else 1.0 / st
        half = zc / cutoff
        ip = int(np.floor(pos))
        frac = pos - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        a0 = 0.0
        a1 = 0.0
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
            a0 += w * x[j, 0]
            a1 += w * x[j, 1]
        out[i, 0] = a0 * cutoff
        out[i, 1] = a1 * cutoff
        pos += st
    return out


def read_var(x: np.ndarray, pos0: float, steps: np.ndarray) -> np.ndarray:
    """Read stereo x from fractional position pos0, advancing steps[i] input samples per output sample."""
    xx = np.ascontiguousarray(x, dtype=np.float32)
    return _read_var(xx, float(pos0), np.ascontiguousarray(steps, dtype=np.float64), _TABLE, _ZC, _RES, )


def flatten_pitch(x: np.ndarray, t0: float, hop: float, cents: np.ndarray) -> np.ndarray:
    """x with a measured pitch track removed (track: cents at t0 + hop*k, held flat outside), float64."""
    tt = t0 + hop * np.arange(len(cents))
    corr = np.interp(np.arange(len(x)) / SR, tt, cents)
    return read_var(x.astype(np.float32), 0.0, 2.0 ** (-corr / 1200.0)).astype(np.float64)


def extend_loop(x: np.ndarray, need: int, a: int, b: int, corr: float, xf_s: float = 0.2) -> np.ndarray:
    """At least `need` samples: x[:b], then the loop [a, b) repeated. Each seam crossfades the xf samples
    before b with the xf samples from a; gains g_in = t/D, g_out = (1-t)/D with
    D = sqrt(t^2 + (1-t)^2 + 2 r t (1-t)) give constant power for segments of correlation r."""
    if len(x) >= need:
        return x
    xf = int(min(xf_s * SR, (b - a) // 3))
    if xf < 64:
        return np.concatenate([x, np.zeros((need - len(x), 2), dtype=np.float32)])
    r = float(np.clip(corr, 0.0, 1.0))
    t = raised_cosine(xf, True)
    den = np.sqrt(t * t + (1 - t) ** 2 + 2 * r * t * (1 - t))
    gin = (t / den)[:, None]
    gout = ((1 - t) / den)[:, None]
    seg = x[a:b].astype(np.float64)
    period = (b - a) - xf
    reps = int(np.ceil((need - b) / period)) + 1
    out = np.empty((b + reps * period + xf, 2))
    out[:b] = x[:b]
    p = b                                  # write head: out[p - xf:p] is the tail to be crossfaded
    for _ in range(reps):
        out[p - xf:p] = out[p - xf:p] * gout + seg[:xf] * gin
        out[p:p + period] = seg[xf:]
        p += period
    return out[:max(need, b)].astype(np.float32)


# --------------------------------------------------------------------------------------------- filters
BELL, LOWSHELF, HIGHSHELF = 0, 1, 2


@njit(cache=True, fastmath=True)
def _svf_chain(x, kinds, fcs, qs, gains_db, ctrl, sr):
    n = x.shape[0]
    y = x.copy()
    ns = kinds.shape[0]
    for s in range(ns):
        ic1a = 0.0
        ic2a = 0.0
        ic1b = 0.0
        ic2b = 0.0
        nb = gains_db.shape[0]
        for bi in range(nb):
            i0 = bi * ctrl
            if i0 >= n:
                break
            i1 = min(n, i0 + ctrl)
            gdb = gains_db[bi, s]
            A = 10.0 ** (gdb / 40.0)
            q = qs[s]
            base = np.tan(np.pi * fcs[s] / sr)
            if kinds[s] == 0:
                g = base
                k = 1.0 / (q * A)
                m0 = 1.0
                m1 = k * (A * A - 1.0)
                m2 = 0.0
            elif kinds[s] == 1:
                g = base / np.sqrt(A)
                k = 1.0 / q
                m0 = 1.0
                m1 = k * (A - 1.0)
                m2 = A * A - 1.0
            else:
                g = base * np.sqrt(A)
                k = 1.0 / q
                m0 = A * A
                m1 = k * (1.0 - A) * A
                m2 = 1.0 - A * A
            a1 = 1.0 / (1.0 + g * (g + k))
            a2 = g * a1
            a3 = g * a2
            for i in range(i0, i1):
                v0 = y[i, 0]
                v3 = v0 - ic2a
                v1 = a1 * ic1a + a2 * v3
                v2 = ic2a + a2 * ic1a + a3 * v3
                ic1a = 2.0 * v1 - ic1a
                ic2a = 2.0 * v2 - ic2a
                y[i, 0] = m0 * v0 + m1 * v1 + m2 * v2
                v0 = y[i, 1]
                v3 = v0 - ic2b
                v1 = a1 * ic1b + a2 * v3
                v2 = ic2b + a2 * ic1b + a3 * v3
                ic1b = 2.0 * v1 - ic1b
                ic2b = 2.0 * v2 - ic2b
                y[i, 1] = m0 * v0 + m1 * v1 + m2 * v2
    return y


def svf_chain(x: np.ndarray, sections: list[tuple[int, float, float]], gains_db: np.ndarray) -> np.ndarray:
    """x (n, 2); sections [(kind, fc, q), ...]; gains_db (n_blocks, n_sections) at CTRL-sample blocks."""
    kinds = np.array([s[0] for s in sections], dtype=np.int64)
    fcs = np.array([s[1] for s in sections], dtype=np.float64)
    qs = np.array([s[2] for s in sections], dtype=np.float64)
    return _svf_chain(np.ascontiguousarray(x, dtype=np.float64), kinds, fcs, qs,
                      np.ascontiguousarray(gains_db, dtype=np.float64), CTRL, float(SR))


_SOS_BAND = signal.butter(2, [90.0, 1400.0], "bandpass", fs=SR, output="sos")
_SOS_ENV = signal.butter(1, 25.0, "low", fs=SR, output="sos")
_SOS_HP = signal.butter(2, 250.0, "high", fs=SR, output="sos")


def _allpass(fc: float, q: float) -> np.ndarray:
    w0 = 2 * np.pi * fc / SR
    al = np.sin(w0) / (2 * q)
    cw = np.cos(w0)
    b = np.array([1 - al, -2 * cw, 1 + al])
    a = np.array([1 + al, -2 * cw, 1 - al])
    return np.concatenate([b / a[0], a / a[0]])[None, :]


# phase rotator: four 2nd-order allpasses spread over the low-mid band. Leaves the magnitude spectrum (and so
# timbre and loudness) unchanged, but makes the strongly asymmetric, spiky waveform of low brass at ff more
# symmetric: 3-5 dB lower peaks on the pedal / ff takes, i.e. headroom that the loudness calibration can use.
PHASE_ROTATOR = np.concatenate([_allpass(f, 0.6) for f in (80.0, 160.0, 320.0, 640.0)])


def phase_rotate(x: np.ndarray) -> np.ndarray:
    return signal.sosfilt(PHASE_ROTATOR, np.asarray(x, dtype=np.float64), axis=0)


def exciter(x: np.ndarray, drive: np.ndarray) -> np.ndarray:
    """x (n, 2) float64; drive (n,) >= 0. Returns x + drive * brass harmonics (see module doc)."""
    if drive.max() < 1e-3:
        return x
    band = signal.sosfilt(_SOS_BAND, x, axis=0)
    env = signal.sosfilt(_SOS_ENV, np.abs(band), axis=0) * 1.57
    env = np.maximum(env, 1e-9)
    u = band / env                                          # ~unit-peak carrier, slow gain only
    up = signal.resample_poly(u, 2, 1, axis=0)              # shape at 96 kHz: folding needs > 34th harmonic
    us = np.tanh(0.9 * up)
    dist = 0.55 * us * us - 0.45 * us * us * us             # even (2nd) + odd (3rd) partials: steepened wave
    dist = signal.resample_poly(dist, 1, 2, axis=0)[: len(x)]
    dist = signal.sosfilt(_SOS_HP, dist * env, axis=0)      # drop DC / low products, back to signal level
    return x + drive[:, None] * dist
