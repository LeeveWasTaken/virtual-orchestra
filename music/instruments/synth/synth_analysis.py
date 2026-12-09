"""synth_analysis.py - measurements specific to the synth folder (used by test_synth.py and make_audition.py).

  alias_floor(y, f0, ...)   strongest NON-harmonic component of a held note, dB re the fundamental
  naive_saw(f0, secs)       a deliberately aliasing saw (negative control for alias_floor)
  mono_compat(y)            how much the mono fold-down (L+R)/2 loses against the stereo signal
  sub_bands(y)              energy in 20-60 / 60-120 / 120-250 Hz (and below 20 Hz), dB re total
  harmonic_levels(y, f0)    level of harmonics 2..n relative to the fundamental, dB
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_integrated, loudness_curve


def _spectrum(x: np.ndarray, beta: float = 20.0, pad: int = 4):
    w = np.kaiser(len(x), beta)
    nfft = 1 << int(np.ceil(np.log2(len(x) * pad)))
    S = np.abs(np.fft.rfft((x - x.mean()) * w, nfft))
    f = np.fft.rfftfreq(nfft, 1.0 / SR)
    return f, S


def alias_floor(y: np.ndarray, f0: float, t0: float, t1: float, spread_cents: float = 12.0,
                fmin: float = 25.0, beta: float = 20.0, base_hz: float | None = None, guard_hz: float = 0.0) -> dict:
    """Strongest spectral component that is NOT within a harmonic window of f0, relative to the fundamental
    peak, worst of L and R. Kaiser window (beta 20: side lobes far below -140 dB), so leakage cannot mask or
    fake anything; the harmonic windows are +-(main lobe + k * f0 * spread) to allow for detune and drift.
    A correctly band-limited synth shows only numerical noise here; an aliasing one shows folded partials.
    base_hz: the partials are whole multiples of this instead of f0 (f0 / 2 for a sound with an octave-below
    oscillator or an FM pair in the ratio 2 : 7); the reference stays the peak at f0. guard_hz widens every
    window by a fixed amount (the sidebands of a modulation at a fixed rate: a tremolo, an ensemble)."""
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    seg_all = y[int(t0 * SR):int(t1 * SR)]
    L = len(seg_all)
    lobe = 7.0 * SR / L                         # Kaiser(20) main-lobe half width, Hz (with margin)
    worst = {"floor_db": -400.0, "at_hz": 0.0}
    for ch in range(seg_all.shape[1]):
        f, S = _spectrum(seg_all[:, ch], beta)
        sel = (f > f0 * 2 ** (-0.6 / 12)) & (f < f0 * 2 ** (0.6 / 12))
        ref = S[sel].max()
        mask = (f < fmin) | (f > SR / 2 - 50)
        fb = f0 if base_hz is None else base_hz
        mask |= _partial_windows(f, fb, lobe + guard_hz, 2 ** (spread_cents / 1200) - 1)
        resid = np.where(mask, 0.0, S)
        i = int(np.argmax(resid))
        db = float(20 * np.log10(max(resid[i], 1e-300) / ref))
        if db > worst["floor_db"]:
            worst = {"floor_db": db, "at_hz": float(f[i])}
    return worst


def _partial_windows(f: np.ndarray, fb: float, fixed: float, rel: float) -> np.ndarray:
    """True where a frequency lies within fixed + k fb rel of a partial k fb (k = 1, 2, ... up to the first
    partial past Nyquist + fb). Each frequency is tested against the partial below and the one above it, which
    is every window that can reach it while the windows are narrower than the partial spacing; where they are
    wider, the windows of the partials further away are tested too (in a loop over those partials only).
    (A loop over all partials took a second per call for a 33 Hz note.)"""
    kmax = int(np.ceil((SR / 2 + fb) / fb)) - 1
    while (kmax + 1) * fb < SR / 2 + fb:
        kmax += 1
    while kmax * fb >= SR / 2 + fb:
        kmax -= 1
    k0 = np.floor(f / fb)
    out = np.zeros(len(f), dtype=bool)
    for k in (k0, k0 + 1.0):
        ok = (k >= 1) & (k <= kmax)
        out |= ok & (np.abs(f - k * fb) < fixed + k * fb * rel)
    # windows wider than the spacing: from that partial on, a window can reach past its neighbours
    wide = fixed + np.arange(1, kmax + 1) * fb * rel >= fb
    for k in (np.nonzero(wide)[0] + 1):
        out |= np.abs(f - k * fb) < fixed + k * fb * rel
    return out


def naive_saw(f0: float, secs: float = 1.0) -> np.ndarray:
    """Trivial (non-band-limited) saw: what aliasing looks like to alias_floor."""
    ph = (np.arange(int(secs * SR)) * f0 / SR) % 1.0
    x = 0.2 * (2 * ph - 1)
    return np.stack([x, x], axis=1)


def mono_compat(y: np.ndarray) -> dict:
    """Stereo loudness vs the mono fold-down (L+R)/2 on both channels, overall and per octave band
    (63 Hz .. 8 kHz). A positive drop is the loss when summed to mono; anti-phase content would show as
    a large drop. side_db = energy of (L-R)/2 relative to (L+R)/2; corr = L/R correlation coefficient."""
    y = np.asarray(y, dtype=np.float64)
    m = 0.5 * (y[:, 0] + y[:, 1])
    s = 0.5 * (y[:, 0] - y[:, 1])
    mono = np.stack([m, m], axis=1)
    drop = lufs_integrated(y) - lufs_integrated(mono)
    bands = {}
    for fc in (63, 125, 250, 500, 1000, 2000, 4000, 8000):
        sos = signal.butter(3, [fc / np.sqrt(2), min(fc * np.sqrt(2), SR / 2 * 0.95)], "band", fs=SR, output="sos")
        yb = signal.sosfilt(sos, y, axis=0)
        mb = signal.sosfilt(sos, m)
        es, em = np.sum(yb ** 2), 2 * np.sum(mb ** 2)
        if es > 1e-9 * np.sum(y ** 2):
            bands[fc] = float(10 * np.log10(es / max(em, 1e-30)))
    corr = float(np.corrcoef(y[:, 0], y[:, 1])[0, 1])
    side = float(10 * np.log10(np.sum(s ** 2) / max(np.sum(m ** 2), 1e-30)))
    return {"drop_db": float(drop), "band_drop_db": bands, "worst_band_drop_db": max(bands.values()) if bands else 0.0,
            "side_db": side, "corr": corr}


def sub_bands(y: np.ndarray) -> dict:
    """Energy share (dB re total) in the bands the sub must keep under control."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    f, p = signal.welch(m, SR, nperseg=1 << 15)
    tot = p.sum() + 1e-30
    out = {}
    for name, (a, b) in {"below_20": (0, 20), "20_60": (20, 60), "60_120": (60, 120), "120_250": (120, 250),
                         "above_250": (250, SR / 2)}.items():
        out[name] = float(10 * np.log10(p[(f >= a) & (f < b)].sum() / tot + 1e-30))
    return out


def harmonic_levels(y: np.ndarray, f0: float, t0: float, t1: float, n: int = 4) -> list[float]:
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    f, S = _spectrum(m[int(t0 * SR):int(t1 * SR)], 12.0)
    def pk(fr):
        sel = (f > fr * 0.97) & (f < fr * 1.03)
        return S[sel].max()
    a1 = pk(f0)
    return [float(20 * np.log10(pk(k * f0) / a1)) for k in range(2, n + 1)]


def onset_overshoot_db(y: np.ndarray, t_on: float, t_off: float, f0: float) -> float:
    """Peak of the RMS envelope (window = 4 periods of f0, so the waveform itself does not ripple it) during
    the note, relative to its settled level (median of the last third)."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    w = int(round(4 * SR / f0))
    seg = m[int(t_on * SR):int(t_off * SR)]
    nf = len(seg) // w
    env = np.sqrt((seg[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    settled = np.median(env[2 * nf // 3:])
    return float(20 * np.log10(env.max() / settled))


def loudness_range_db(y: np.ndarray) -> float:
    t, lk = loudness_curve(y, 0.4, 0.1)
    lk = lk[lk > lk.max() - 40]
    return float(lk.max() - lk.min())


def boundary_click_scores(y: np.ndarray, times, percentile: float | None = None) -> np.ndarray:
    """core.analysis.click_score at many times, with the 3 kHz high-pass computed once (same method:
    2 ms window at t vs the median of 2 ms windows 6..40 ms either side, dB).
    percentile=90 compares with the 90th percentile of those windows instead, as core.analysis.click_score
    does since its fix for bright low tones (one HF burst per period, which a median does not see); the default
    stays the median, which is what the dark layer's audition numbers were measured with."""
    from core.analysis import _hf
    h = _hf(y)
    w = int(0.002 * SR)
    c2 = np.concatenate([[0.0], np.cumsum(h ** 2)])

    def e(a):
        a = max(0, a)
        b = min(len(h), a + w)
        return (c2[b] - c2[a]) / (b - a) if b > a else 0.0
    out = []
    for t in times:
        c = int(t * SR)
        center = max(e(c - w // 2 - w // 4), e(c - w // 2), e(c - w // 2 + w // 4))
        ctx = [e(c + k * w) for k in range(3, 20)] + [e(c - k * w) for k in range(3, 20)]
        ref = np.median(ctx) if percentile is None else np.percentile(ctx, percentile)
        out.append(10 * np.log10((center + 1e-14) / (ref + 1e-14)))
    return np.array(out)


def release_rise_db(y: np.ndarray, t_off: float, f0: float) -> float:
    """core.analysis.release_report's "max_rise_db" (largest rise above the running minimum after
    t_off + 50 ms), but with an RMS window of max(10 ms, 2 periods of f0). With the core's fixed 10 ms
    window a note below ~80 Hz is measured inside one waveform period, and the waveform itself shows up
    as 2..7 dB "re-swells" even on a pure decaying sine (see README)."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    w = max(int(0.01 * SR), int(round(2 * SR / f0)))
    hop = int(0.01 * SR)
    i0 = int((t_off + 0.05) * SR)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    starts = np.arange(i0, len(m) - w, hop)
    if len(starts) < 2:
        return 0.0
    env = 10 * np.log10((c[starts + w] - c[starts]) / w + 1e-20)
    return float(np.max(env - np.minimum.accumulate(env)))
