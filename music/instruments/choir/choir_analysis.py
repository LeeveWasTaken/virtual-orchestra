"""Measurements specific to the choir (used by test_choir.py, the README tables and the iteration notes).

  mean_pitch(x, f_exp, t0, t1)      ensemble mean pitch through the vibrato: power-weighted spectral centroid
                                    of harmonics 1..3 inside +-150 cents (the power-weighted mean frequency
                                    of an FM tone equals its carrier), cents re f_exp
  f0_track(x, f_exp)                instantaneous f0 (Hilbert phase of the band-passed fundamental), cents
  vibrato(track, t, t0, t1)         rate (Hz) and depth (peak deviation, cents) of a pitch track
  lpc_formants(x, ...)              formant frequencies/bandwidths from frame-wise LPC (median over frames)
  ltas_db(x)                        long-term average spectrum
  alpha_ratio(x)                    energy 1-5 kHz re 50 Hz-1 kHz, dB (spectral tilt / "brightness")
  singer_formant_db(x)              LTAS peak 2.2-3.6 kHz re LTAS max, dB
  h1_h2(x, f0)                      level difference of the first two harmonics, dB
  hnr_db(x, f0, fmin, fmax)         harmonic-to-noise ratio in a band (vibrato-free single singer), dB
  icc(x)                            inter-channel correlation (zero lag), whole signal and per band
"""
from __future__ import annotations

import numpy as np
from scipy import signal

SR = 48000


def _mono(x):
    x = np.asarray(x, dtype=np.float64)
    return x if x.ndim == 1 else x.mean(axis=1)


def mean_pitch(x, f_exp: float, t0: float = 0.15, t1: float | None = None, cents_band: float = 150.0,
               harmonics=(1, 2, 3)) -> float:
    m = _mono(x)
    if t1 is None:
        t1 = len(m) / SR
    seg = m[int(t0 * SR):int(t1 * SR)]
    seg = seg - seg.mean()
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 4)))
    P = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) ** 2
    f = np.fft.rfftfreq(nfft, 1 / SR)
    num = den = 0.0
    for k in harmonics:
        lo, hi = k * f_exp * 2 ** (-cents_band / 1200), k * f_exp * 2 ** (cents_band / 1200)
        sel = (f >= lo) & (f <= hi)
        p = P[sel]
        if p.size == 0 or p.max() <= 0:
            continue
        p = np.where(p > p.max() * 10 ** (-35 / 10), p, 0.0)        # ignore the noise floor in the band
        fk = (f[sel] * p).sum() / p.sum() / k
        num += fk * p.sum()
        den += p.sum()
    return float(1200 * np.log2((num / den) / f_exp))


def f0_track(x, f_exp: float, hop: float = 0.005, harmonic: int = 1):
    """Instantaneous f0 (cents re f_exp) from the analytic signal of the band-passed harmonic."""
    m = _mono(x)
    fc = harmonic * f_exp
    lo, hi = fc * 2 ** (-250 / 1200), fc * 2 ** (250 / 1200)
    sos = signal.butter(4, [lo, hi], "band", fs=SR, output="sos")
    b = signal.sosfiltfilt(sos, m)
    a = signal.hilbert(b)
    ph = np.unwrap(np.angle(a))
    inst = np.diff(ph) * SR / (2 * np.pi) / harmonic
    k = max(1, int(hop * SR))
    inst = signal.decimate(inst, 8, ftype="fir")
    t = np.arange(len(inst)) * 8 / SR
    sel = np.arange(0, len(inst), max(1, k // 8))
    env = np.abs(a)[::8][: len(inst)]
    return t[sel], 1200 * np.log2(np.maximum(inst[sel], 1.0) / f_exp), env[sel]


def vibrato(t, cents, t0: float, t1: float) -> dict:
    sel = (t >= t0) & (t <= t1)
    c = cents[sel]
    tt = t[sel]
    c = c - np.polyval(np.polyfit(tt, c, 1), tt)
    dt = tt[1] - tt[0]
    nfft = 1 << int(np.ceil(np.log2(len(c) * 16)))
    S = np.abs(np.fft.rfft(c * np.hanning(len(c)), nfft))
    f = np.fft.rfftfreq(nfft, dt)
    band = (f >= 3) & (f <= 9)
    rate = float(f[band][np.argmax(S[band])])
    # depth: peak deviation of the vibrato component (band-pass 3..9 Hz), sqrt(2) * rms
    sos = signal.butter(2, [3.0, 9.0], "band", fs=1 / dt, output="sos")
    v = signal.sosfiltfilt(sos, c)
    return {"rate_hz": rate, "depth_cents": float(np.sqrt(2) * v.std()), "rms_cents": float(c.std())}


def lpc(x, order):
    r = np.correlate(x, x, "full")[len(x) - 1:len(x) + order]
    a = np.zeros(order + 1)
    a[0] = 1.0
    e = r[0] + 1e-12
    for i in range(1, order + 1):
        acc = r[i] + np.dot(a[1:i], r[i - 1:0:-1])
        k = -acc / e
        a[1:i + 1] = a[1:i + 1] + k * a[i - 1::-1][:i]
        e *= 1 - k * k
    return a


def lpc_formants(x, t0=0.3, t1=None, fs=12000, order=14, frame=0.04, nmax=5, preemph=0.9) -> list[tuple[float, float]]:
    m = _mono(x)
    if t1 is None:
        t1 = len(m) / SR
    m = m[int(t0 * SR):int(t1 * SR)]
    y = signal.resample_poly(m, fs, SR)
    y = np.append(y[0], y[1:] - preemph * y[:-1])
    L = int(frame * fs)
    found = []
    for s in range(0, len(y) - L, L // 2):
        fr = y[s:s + L] * np.hamming(L)
        if np.sum(fr ** 2) < 1e-12:
            continue
        a = lpc(fr, order)
        rts = np.roots(a)
        rts = rts[np.imag(rts) > 0]
        fq = np.angle(rts) * fs / (2 * np.pi)
        bw = -np.log(np.abs(rts)) * fs / np.pi
        ok = (fq > 120) & (bw < 450)
        cand = sorted(zip(fq[ok], bw[ok]))[:nmax]
        if len(cand) == nmax:
            found.append(cand)
    if not found:
        return []
    arr = np.array(found)
    return [(float(np.median(arr[:, k, 0])), float(np.median(arr[:, k, 1]))) for k in range(nmax)]


def ltas_db(x, nper=8192):
    f, p = signal.welch(_mono(x), SR, nperseg=nper)
    return f, 10 * np.log10(p + 1e-30)


def alpha_ratio(x) -> float:
    f, p = signal.welch(_mono(x), SR, nperseg=8192)
    hi = p[(f >= 1000) & (f < 5000)].sum()
    lo = p[(f >= 50) & (f < 1000)].sum()
    return float(10 * np.log10(hi / lo))


def singer_formant_db(x) -> float:
    f, L = ltas_db(x, 4096)
    band = (f >= 2200) & (f <= 3600)
    return float(L[band].max() - L[f > 60].max())


def tilt_db_per_oct(x, f_lo=500.0, f_hi=8000.0) -> float:
    """Slope of a line fitted to the LTAS (in octave-spaced points) between f_lo and f_hi."""
    f, L = ltas_db(x, 4096)
    oc = np.arange(np.log2(f_lo), np.log2(f_hi) + 1e-9, 1 / 3)
    lv = []
    for o in oc:
        sel = (f >= 2 ** (o - 1 / 6)) & (f < 2 ** (o + 1 / 6))
        lv.append(10 * np.log10(np.mean(10 ** (L[sel] / 10))))
    return float(np.polyfit(oc, lv, 1)[0])


def h1_h2(x, f0, t0=0.4, t1=None) -> float:
    m = _mono(x)
    t1 = t1 or len(m) / SR
    seg = m[int(t0 * SR):int(t1 * SR)]
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 4)))
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
    f = np.fft.rfftfreq(nfft, 1 / SR)

    def pk(fc):
        sel = (f > fc * 0.94) & (f < fc * 1.06)
        return 20 * np.log10(S[sel].max())
    return float(pk(f0) - pk(2 * f0))


def hnr_db(x, f0, t0=0.4, t1=None, fmax=5000.0, fmin=None) -> float:
    m = _mono(x)
    t1 = t1 or len(m) / SR
    seg = m[int(t0 * SR):int(t1 * SR)]
    nfft = 1 << int(np.ceil(np.log2(len(seg))))
    P = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) ** 2
    f = np.fft.rfftfreq(nfft, 1 / SR)
    sel = (f > (0.5 * f0 if fmin is None else fmin)) & (f < fmax)
    k = f[sel] / f0
    harm = np.abs(k - np.round(k)) < 0.12
    ph, pn = P[sel][harm].sum(), P[sel][~harm].sum()
    # the inter-harmonic part covers 76 % of the bins: scale the noise to the full band
    return float(10 * np.log10(ph / (pn / 0.76 * 1.0)))


def icc(x, bands=((100, 500), (500, 2000), (2000, 8000))) -> dict:
    x = np.asarray(x, dtype=np.float64)
    L, R = x[:, 0], x[:, 1]

    def c(a, b):
        return float(np.sum(a * b) / np.sqrt(np.sum(a * a) * np.sum(b * b) + 1e-30))
    out = {"full": c(L, R)}
    for lo, hi in bands:
        sos = signal.butter(4, [lo, hi], "band", fs=SR, output="sos")
        out[f"{lo}-{hi}"] = c(signal.sosfilt(sos, L), signal.sosfilt(sos, R))
    return out


def release_rise_db(x, t_off: float, win: float = 0.05, skip: float = 0.05) -> float:
    """Largest rise (dB) of the RMS envelope (window `win`, hop win/5) after t_off + skip: like
    core.analysis.release_report's max_rise_db, but with a window long enough to average out the
    choral beating of the sustain (partials of 8 unison singers fluctuate +-4 dB on a 10 ms scale)."""
    m = _mono(x)
    w = int(win * SR)
    h = max(1, w // 5)
    c = np.concatenate([[0.0], np.cumsum(m * m)])
    starts = np.arange(int((t_off + skip) * SR) - w // 2, len(m) - w, h)
    starts = starts[starts >= 0]
    e = 10 * np.log10((c[starts + w] - c[starts]) / w + 1e-20)
    alive = e > e.max() - 60.0                     # ignore the numerical floor at the very end
    e = e[: np.nonzero(alive)[0][-1] + 1] if alive.any() else e
    return float(np.max(e - np.minimum.accumulate(e))) if len(e) > 1 else 0.0
