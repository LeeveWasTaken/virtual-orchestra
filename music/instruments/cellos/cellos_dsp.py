"""DSP helpers for the cellos instrument (envelopes, onset detection, sustain extension, dynamic tone tilt).

Everything is deterministic (randomness comes from an explicit numpy Generator).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import SR  # noqa: E402
from core.dsp import raised_cosine  # noqa: E402


# ------------------------------------------------------------------------------------------- envelopes
def env_db(x: np.ndarray, win: float = 0.002, hop: float = 0.0005, sr: int = SR) -> tuple[np.ndarray, np.ndarray]:
    """Sliding RMS envelope in dB (mono mix). Returns (window-centre times, dB)."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    m = np.asarray(m, dtype=np.float64)
    w = max(1, int(win * sr))
    h = max(1, int(hop * sr))
    c = np.concatenate([[0.0], np.cumsum(m * m)])
    if len(m) < w:
        return np.array([0.0]), np.array([10 * np.log10(np.mean(m * m) + 1e-20)])
    starts = np.arange(0, len(m) - w + 1, h)
    ms = (c[starts + w] - c[starts]) / w
    return (starts + w / 2) / sr, 10 * np.log10(ms + 1e-20)


def smooth_db(e: np.ndarray, n: int) -> np.ndarray:
    """Moving average (in the power domain) of a dB envelope over n frames."""
    if n <= 1:
        return e
    p = 10 ** (e / 10)
    k = np.ones(n) / n
    ps = np.convolve(np.pad(p, (n // 2, n - 1 - n // 2), mode="edge"), k, mode="valid")
    return 10 * np.log10(ps + 1e-20)


def first_crossing(t: np.ndarray, e: np.ndarray, level: float, t_from: float = 0.0) -> float:
    """First time >= t_from where the envelope reaches `level` dB, linearly interpolated between frames."""
    i0 = int(np.searchsorted(t, t_from))
    idx = np.nonzero(e[i0:] >= level)[0]
    if not len(idx):
        return float("nan")
    i = i0 + int(idx[0])
    if i == 0:
        return float(t[0])
    a, b = e[i - 1], e[i]
    f = (level - a) / (b - a) if b != a else 0.0
    return float(t[i - 1] + f * (t[i] - t[i - 1]))


# ------------------------------------------------------------------------------------------- shaping
def gain_curve_from_db(points_t: np.ndarray, points_db: np.ndarray, n: int, sr: int = SR) -> np.ndarray:
    """Linear gain per sample from a dB curve sampled at times points_t (held flat outside)."""
    return 10 ** (np.interp(np.arange(n) / sr, points_t, points_db) / 20)


def tame_accent(x: np.ndarray, sus_db: float, allow_db: float = 2.5, until: float = 0.9, sr: int = SR) -> np.ndarray:
    """Pull an accented start (tremolo 'f' recordings begin ~8 dB above their sustain) down to at most
    `allow_db` above the sustain level. A slow (40 ms) smoothed envelope drives a gain curve, so the bow
    strokes inside the accent keep their shape; only the bump goes. Returns a new array."""
    t, e = env_db(x[: int(until * sr) + int(0.2 * sr)], win=0.04, hop=0.005, sr=sr)
    over = np.maximum(0.0, e - (sus_db + allow_db))
    over[t > until] = 0.0
    # smooth the correction (no sudden gain steps), then apply
    k = 9
    over = np.convolve(np.pad(over, (k // 2, k // 2), mode="edge"), np.ones(k) / k, mode="valid")
    g = gain_curve_from_db(t, -over, len(x), sr)
    return (x * g[:, None]).astype(np.float32)


def flatten_region(x: np.ndarray, a: float, b: float, amount: float = 0.7, smooth_s: float = 0.6, sr: int = SR) -> np.ndarray:
    """Reduce slow level swells inside [a, b] seconds (bow pressure drift, a player's swell) by `amount`
    (0..1) of their deviation from the median, using a `smooth_s` moving envelope. Vibrato-rate amplitude
    modulation (5-6 Hz) is far faster than the smoothing and is untouched. Outside [a, b] the correction
    fades to 0 over 0.3 s. This is what makes spliced sustain extensions free of periodic pulsing."""
    t, e = env_db(x, win=0.05, hop=0.01, sr=sr)
    es = smooth_db(e, max(1, int(smooth_s / 0.01)))
    sel = (t >= a) & (t <= b)
    if sel.sum() < 10:
        return x
    med = float(np.median(es[sel]))
    corr = (med - es) * amount
    w = np.clip(np.minimum((t - (a - 0.3)) / 0.3, ((b + 0.3) - t) / 0.3), 0, 1)
    corr = np.clip(corr * w, -6.0, 6.0)
    g = gain_curve_from_db(t, corr, len(x), sr)
    return (x * g[:, None]).astype(np.float32)


def splice_extend(x: np.ndarray, need: int, a: int, b: int, rng: np.random.Generator,
                  xf: int = int(0.35 * SR), seg_min: int = int(1.2 * SR), seg_max: int = int(2.6 * SR)) -> np.ndarray:
    """Make x at least `need` samples long using only its stable sustain region [a, b) (sample indices).
    The output plays x up to b, then keeps appending randomly chosen segments of [a, b) (random length
    seg_min..seg_max, never the segment just played) joined with equal-power crossfades of `xf` samples.
    Random join points mean there is no loop period to hear (no pulsing); equal power keeps the level of
    two uncorrelated ensemble segments constant through the joins."""
    if need <= b or b - a < 2 * xf + seg_min // 2:
        if need <= len(x):
            return x
        pad = np.zeros((need - len(x), x.shape[1]), dtype=np.float32)
        return np.concatenate([x, pad])
    fin = np.sqrt(raised_cosine(xf, True))[:, None]
    fout = np.sqrt(raised_cosine(xf, False))[:, None]
    pieces = [x[:b].astype(np.float64)]
    total = b
    last = b
    while total < need + xf:
        L = int(rng.integers(seg_min, seg_max + 1))
        L = min(L, b - a - xf)
        # a start that is not adjacent to where we just were (avoid audible re-use of the same material)
        for _ in range(8):
            s = int(rng.integers(a, b - L - xf + 1)) if b - L - xf > a else a
            if abs(s - last) > xf:
                break
        seg = x[s:s + L + xf].astype(np.float64)
        prev = pieces[-1]
        joined = prev[-xf:] * fout + seg[:xf] * fin
        pieces[-1] = prev[:-xf]
        pieces.append(joined)
        pieces.append(seg[xf:])
        total += L
        last = s + L + xf
    out = np.concatenate(pieces)
    return out.astype(np.float32)


# ------------------------------------------------------------------------------------------- tone
def tilt(y: np.ndarray, hf_db: np.ndarray, fc: float = 1800.0, sr: int = SR) -> np.ndarray:
    """Time-varying first-order high-shelf: hf_db (per sample, <= 0) is the attenuation above ~fc.
    Implemented as y_lp + g(t) * (y - y_lp) with a one-pole low-pass, i.e. a mix of two first-order paths,
    which is itself a first-order shelf at every instant (no comb filtering, no zipper noise)."""
    if np.all(np.abs(hf_db) < 0.01):
        return y
    a = np.exp(-2 * np.pi * fc / sr)
    lp = signal.lfilter([1 - a], [1, -a], y, axis=0)
    g = 10 ** (np.minimum(hf_db, 6.0) / 20.0)
    return lp + g[:, None] * (y - lp)


# ------------------------------------------------------------------------------------------- pitch
def f0_comb(x: np.ndarray, f_exp: float, t0: float, t1: float, K: int = 10, search: float = 100.0,
            fmax: float = 6000.0, sr: int = SR) -> float:
    """Robust tuning estimate (cents vs f_exp): harmonic-sum ('comb') over the first K harmonics of a
    Hann-windowed, zero-padded spectrum of [t0, t1]. Unlike a single-peak pick it is not fooled by a weak or
    noisy fundamental (low pizzicato), tremolo sidebands or one strong harmonic. Returns cents."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    seg = np.asarray(m[int(t0 * sr):int(t1 * sr)], dtype=np.float64)
    seg = seg - seg.mean()
    n = len(seg)
    nfft = 1 << int(np.ceil(np.log2(max(n, 2048) * 8)))
    S = np.sqrt(np.abs(np.fft.rfft(seg * np.hanning(n), nfft)))
    f = np.fft.rfftfreq(nfft, 1 / sr)
    cents = np.arange(-search, search + 1e-9, 0.25)
    cand = f_exp * 2 ** (cents / 1200)
    score = np.zeros_like(cand)
    for k in range(1, K + 1):
        if k * cand[-1] > fmax:
            break
        score += np.interp(k * cand, f, S)
    i = int(np.argmax(score))
    if 0 < i < len(score) - 1:
        a, b, c = score[i - 1], score[i], score[i + 1]
        den = a - 2 * b + c
        p = 0.5 * (a - c) / den if den != 0 else 0.0
    else:
        p = 0.0
    return float(cents[i] + p * 0.25)


def yin_track(x: np.ndarray, f_exp: float, t0: float = 0.0, t1: float | None = None, hop: float = 0.01,
              search_cents: float = 150.0, sr: int = SR) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """YIN pitch track (de Cheveigne & Kawahara 2002) restricted to +-search_cents around f_exp (so no octave
    errors). Time-domain periodicity: unlike a spectral peak it is not fooled by the sidebands a tremolo's
    amplitude modulation puts around each partial. Returns (frame-centre times s, cents vs f_exp,
    aperiodicity 0..1 (low = clean), frame energy)."""
    m = np.asarray(x.mean(axis=1) if x.ndim == 2 else x, dtype=np.float64)
    if t1 is None:
        t1 = len(m) / sr
    P = sr / f_exp
    tmin = max(2, int(np.floor(P * 2 ** (-search_cents / 1200))) - 1)
    tmax = int(np.ceil(P * 2 ** (search_cents / 1200))) + 2
    W = int(max(2.2 * tmax, 0.03 * sr))
    L = W + tmax + 1
    h = int(hop * sr)
    s0, s1 = int(t0 * sr), min(len(m) - L, int(t1 * sr) - L)
    if s1 <= s0:
        return np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0)
    starts = np.arange(s0, s1, h)
    idx = starts[:, None] + np.arange(L)[None, :]
    fr = m[idx]
    nfft = 1 << int(np.ceil(np.log2(2 * L)))
    A = np.fft.rfft(fr[:, :W], nfft)
    B = np.fft.rfft(fr, nfft)
    r = np.fft.irfft(np.conj(A) * B, nfft)[:, : tmax + 1]          # r(tau) = sum_j x[j] x[j + tau], j < W
    c2 = np.concatenate([np.zeros((len(starts), 1)), np.cumsum(fr * fr, axis=1)], axis=1)
    taus = np.arange(tmax + 1)
    e0 = c2[:, W][:, None]
    et = c2[:, taus + W] - c2[:, taus]                              # energy of the shifted window
    d = e0 + et - 2 * r
    d[:, 0] = 0.0
    cs = np.cumsum(d[:, 1:], axis=1)
    dn = np.ones_like(d)
    dn[:, 1:] = d[:, 1:] * np.arange(1, tmax + 1)[None, :] / np.maximum(cs, 1e-20)
    seg = dn[:, tmin:tmax]
    k = np.argmin(seg, axis=1)
    k = np.clip(k, 1, seg.shape[1] - 2)
    rows = np.arange(len(k))
    a, b, c = seg[rows, k - 1], seg[rows, k], seg[rows, k + 1]
    den = a - 2 * b + c
    with np.errstate(divide="ignore", invalid="ignore"):
        p = np.where(np.abs(den) > 1e-12, 0.5 * (a - c) / den, 0.0)
    p = np.nan_to_num(p)
    tau = tmin + k + np.clip(p, -1, 1)
    f = sr / tau
    cents = 1200 * np.log2(f / f_exp)
    times = (starts + W / 2 + P / 2) / sr
    return times, cents, np.clip(b, 0, 1), e0[:, 0] / W


def yin_mean(x: np.ndarray, f_exp: float, t0: float, t1: float, sr: int = SR) -> tuple[float, float]:
    """Energy- and periodicity-weighted mean pitch (cents) over [t0, t1], and its weighted spread (cents)."""
    t, c, ap, en = yin_track(x, f_exp, t0, t1, sr=sr)
    if not len(t):
        return float("nan"), float("nan")
    w = en * np.clip(1 - 3 * ap, 0, 1) ** 2
    if w.sum() <= 0:
        w = en
    mu = float((w * c).sum() / w.sum())
    sd = float(np.sqrt((w * (c - mu) ** 2).sum() / w.sum()))
    return mu, sd


# ------------------------------------------------------------------------------------------- attack timing
PAT_LEVELS = (-15.0, -12.0, -9.0)
PAT_MAX_LEAD = 0.045
PAT_PEAK_WINDOW = 0.12      # the reference peak is taken from the first 120 ms (the attack, not a later swell)
_PAT_LP = signal.butter(2, 1500.0, "low", fs=SR, output="sos")


def attack_points(x: np.ndarray, t_from: float = 0.0, t_to: float | None = None, sr: int = SR) -> dict:
    """Timing landmarks of a short note's attack inside x[t_from:t_to] (seconds, relative to x[0]):
      energy_start  first point 40 dB under the 2 ms-RMS peak (the bow catching the string / the pluck)
      pat           perceptual attack time: mean of the crossings 15, 12 and 9 dB under the peak of a 10 ms-RMS
                    envelope of the signal below 1.5 kHz (where the stroke becomes substantial: loudness is
                    carried by the partials below ~1.5 kHz, and this keeps the PAT independent of the dynamic
                    tone shelf; averaging three levels makes it robust to the wiggles of a bowed attack
                    ramp), at most PAT_MAX_LEAD after energy_start
      t_peak        time of the 10 ms-RMS peak inside the first PAT_PEAK_WINDOW"""
    if t_to is None:
        t_to = len(x) / sr
    a, b = int(t_from * sr), int(t_to * sr)
    seg = x[a:b]
    t2, e2 = env_db(seg, 0.002, 0.00025, sr)
    es = first_crossing(t2, e2, e2[t2 < 0.4].max() - 40.0)
    lp = signal.sosfilt(_PAT_LP, np.asarray(seg, dtype=np.float64), axis=0)
    t10, e10 = env_db(lp, 0.010, 0.0005, sr)
    win = (t10 > es) & (t10 < es + PAT_PEAK_WINDOW)
    pk = e10[win].max()
    pat = float(np.mean([first_crossing(t10, e10, pk + k, es - 0.005) for k in PAT_LEVELS]))
    pat = min(pat, es + PAT_MAX_LEAD)
    return {"energy_start": es + t_from, "pat": pat + t_from, "t_peak": float(t10[win][np.argmax(e10[win])]) + t_from}
