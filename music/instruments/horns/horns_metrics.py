"""Measurements specific to the horn section (used by the test, the audition and the iteration notes)."""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_momentary_max
from core.dsp import to_mono


def psd(y: np.ndarray, t0: float, t1: float):
    m = to_mono(np.asarray(y, dtype=np.float64))[int(t0 * SR):int(t1 * SR)]
    f, p = signal.welch(m, SR, nperseg=8192)
    return f, p


def timbre(y: np.ndarray, f0: float, t0: float = 0.3, t1: float = 1.8) -> dict:
    """Steady-part timbre: centroid (Hz and in harmonics), share of the 1-4 kHz 'brass' band and of >8 kHz
    (fizz), harmonic levels h1..h16 (dB re strongest) and the brass index BI = mean level of h4..h12."""
    f, p = psd(y, t0, t1)
    tot = p.sum() + 1e-30
    cen = float((f * p).sum() / tot)
    band = float(10 * np.log10(p[(f >= 1000) & (f < 4000)].sum() / tot + 1e-30))
    hi = float(10 * np.log10(p[f >= 8000].sum() / tot + 1e-30))
    h = harmonics(y, f0, t0, t1)
    return {"centroid_hz": cen, "centroid_h": cen / f0, "band_1_4k_db": band, "above_8k_db": hi,
            "harm_db": h, "bi_db": float(np.mean(h[3:12])), "lufs": lufs_momentary_max(y)}


def harmonics(y: np.ndarray, f0: float, t0: float, t1: float, K: int = 16) -> np.ndarray:
    m = to_mono(np.asarray(y, dtype=np.float64))[int(t0 * SR):int(t1 * SR)]
    m = m - m.mean()
    w = np.hanning(len(m))
    nfft = 1 << int(np.ceil(np.log2(len(m) * 4)))
    S = np.abs(np.fft.rfft(m * w, nfft)) ** 2
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    out = []
    for k in range(1, K + 1):
        fk = k * f0
        if fk > SR / 2 - 200:
            out.append(-120.0)
            continue
        i0, i1 = np.searchsorted(fr, fk * 0.985), np.searchsorted(fr, fk * 1.015)
        out.append(10 * np.log10(S[i0:i1].sum() + 1e-30))   # band power: robust to a detuned section
    out = np.array(out)
    return out - out.max()


def rms_env_db(y: np.ndarray, win: float = 0.02) -> tuple[np.ndarray, np.ndarray]:
    m = to_mono(np.asarray(y, dtype=np.float64))
    w = int(win * SR)
    nf = len(m) // w
    e = 10 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    return (np.arange(nf) + 0.5) * win, e


def junction(y: np.ndarray, t: float, win: float = 0.02) -> dict:
    """Level continuity across a slur at time t: dip and bump of the `win` RMS in [t-0.03, t+0.15]
    relative to the line joining the levels just before and after (dB)."""
    tt, e = rms_env_db(y, win)
    pre = float(np.median(e[(tt > t - 0.25) & (tt < t - 0.05)]))
    post = float(np.median(e[(tt > t + 0.2) & (tt < t + 0.4)]))
    sel = (tt > t - 0.03) & (tt < t + 0.15)
    ref = np.interp(tt[sel], [t - 0.03, t + 0.15], [pre, post])
    dev = e[sel] - ref
    return {"dip_db": float(-dev.min()), "bump_db": float(dev.max()), "step_db": post - pre}


def comb_check(unison: np.ndarray, solos: list[np.ndarray], f0: float, t0: float = 0.3, t1: float = 1.8) -> dict:
    """Comb filtering of the thickened unison: harmonic band powers of the unison vs the power sum of the
    individual players. Decorrelated players: ~0 dB everywhere. A static comb (copies of one signal with a
    delay) shows deep deficits at some harmonics."""
    def bands(y):
        m = to_mono(np.asarray(y, dtype=np.float64))[int(t0 * SR):int(t1 * SR)]
        m = m - m.mean()
        nfft = 1 << int(np.ceil(np.log2(len(m) * 2)))
        S = np.abs(np.fft.rfft(m * np.hanning(len(m)), nfft)) ** 2
        fr = np.fft.rfftfreq(nfft, 1 / SR)
        return np.array([S[(fr > k * f0 * 0.985) & (fr < k * f0 * 1.015)].sum() for k in range(1, 13)])
    u = bands(unison)
    s = sum(bands(x) for x in solos)
    dev = 10 * np.log10((u + 1e-30) / (s + 1e-30))
    return {"dev_db": dev, "worst_deficit_db": float(-dev.min()), "mean_abs_db": float(np.mean(np.abs(dev)))}


def brass_index(y: np.ndarray, f0: float, t0: float = 0.3, t1: float = 1.8) -> float:
    """BI: mean level (dB) of the harmonics k >= 3 that fall in 0.7..5 kHz (the brass 'cuivre' region),
    relative to the total harmonic power. Works at every pitch (low notes: h8..h50, high notes: h3..h8);
    rises steeply from pp (few upper harmonics) to ff (wave steepening)."""
    m = to_mono(np.asarray(y, dtype=np.float64))[int(t0 * SR):int(t1 * SR)]
    m = m - m.mean()
    nfft = 1 << int(np.ceil(np.log2(len(m) * 2)))
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)), nfft)) ** 2
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    K = int(min(60, 9000 // f0))
    # band power +-0.45 f0 around each harmonic: independent of window length (staccato 0.17 s vs sustain)
    hp = np.array([S[(fr > (k - 0.45) * f0) & (fr < (k + 0.45) * f0)].sum() for k in range(1, K + 1)]) + 1e-30
    tot = hp.sum()
    ks = [k for k in range(3, K + 1) if 700 <= k * f0 <= 5000]
    if not ks:
        ks = [3]
    return float(np.mean(10 * np.log10(hp[np.array(ks) - 1] / tot)))
