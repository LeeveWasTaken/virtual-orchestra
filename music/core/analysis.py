"""Measurements: the ears we do not have. All functions take audio at core.SR (mono (n,) or stereo (n, 2)).

  lufs_integrated(x)            BS.1770-4 integrated loudness (gated), LUFS
  loudness_curve(x, win, hop)   momentary (win=0.4) / short-term (win=3.0) loudness over time, LUFS
  lufs_momentary_max(x)         loudest 400 ms window
  true_peak_db(x)               4x oversampled peak, dBTP
  peak_db(x), rms_db(x), dc_offset(x)
  measure_f0(x, expected_hz)    fundamental frequency, Hz, and error in cents
  click_score(x, t)             how much a 2 ms window at t sticks out above its neighbourhood in the HF band, dB
  find_clicks(x)                scan a whole signal for isolated HF spikes (for sustained material / loop seams)
  release_report(x, t_off)      how a note decays after note-off (monotone, reaches silence, no truncation)
  band_balance(x)               share of energy in low / low-mid / mid / high bands, dB
  spectrogram_png(x, path)      log-frequency spectrogram picture
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from . import SR
from .dsp import biquad, to_mono


# ------------------------------------------------------------------------------------------ loudness
def _kweight(x: np.ndarray, sr: int = SR) -> np.ndarray:
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, sr), biquad("highpass", 38.0, 0.5, 0.0, sr)])
    return signal.sosfilt(sos, x, axis=0)


def lufs_integrated(x: np.ndarray, sr: int = SR) -> float:
    import pyloudnorm as pyln
    x = np.asarray(x, dtype=np.float64)
    if len(x) < int(0.4 * sr):
        x = np.concatenate([x, np.zeros((int(0.4 * sr) - len(x),) + x.shape[1:])])
    v = pyln.Meter(sr).integrated_loudness(x)
    return float(v) if np.isfinite(v) else -120.0


def loudness_curve(x: np.ndarray, win: float = 0.4, hop: float = 0.1, sr: int = SR) -> tuple[np.ndarray, np.ndarray]:
    """(times of window centres, loudness LUFS) - ungated, K-weighted, channels summed per BS.1770."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    z = _kweight(x, sr) ** 2
    zs = z.sum(axis=1)
    w = int(win * sr)
    h = int(hop * sr)
    if len(zs) < w:
        zs = np.concatenate([zs, np.zeros(w - len(zs))])
    c = np.concatenate([[0.0], np.cumsum(zs)])
    starts = np.arange(0, len(zs) - w + 1, h)
    ms = (c[starts + w] - c[starts]) / w
    lk = -0.691 + 10 * np.log10(np.maximum(ms, 1e-20))
    return (starts + w / 2) / sr, lk


def lufs_momentary_max(x: np.ndarray, sr: int = SR) -> float:
    return float(loudness_curve(x, 0.4, 0.05, sr)[1].max())


def lufs_short_term_max(x: np.ndarray, sr: int = SR) -> float:
    return float(loudness_curve(x, 3.0, 0.1, sr)[1].max())


# ------------------------------------------------------------------------------------------ levels
def peak_db(x: np.ndarray) -> float:
    return float(20 * np.log10(max(np.abs(x).max(), 1e-12)))


def true_peak_db(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=np.float64)
    up = signal.resample_poly(x, 4, 1, axis=0)
    return float(20 * np.log10(max(np.abs(up).max(), np.abs(x).max(), 1e-12)))


def rms_db(x: np.ndarray) -> float:
    return float(10 * np.log10(max(np.mean(np.asarray(x, dtype=np.float64) ** 2), 1e-24)))


def dc_offset(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    return x.mean(axis=0)


# ------------------------------------------------------------------------------------------ pitch
def measure_f0(x: np.ndarray, expected_hz: float, t0: float = 0.15, t1: float | None = None,
               search_cents: float = 120.0, sr: int = SR, method: str = "spectral") -> dict:
    """Fundamental near `expected_hz`, measured on the steady part [t0, t1] of a note.
    Method: Hann window, 16x zero-padded FFT, parabolic interpolation of the log-magnitude peak inside
    +-search_cents of the expectation. If the fundamental is weak (>30 dB under the strongest partial in the
    first 4 harmonics), it is also estimated from harmonics 2..4 (h_k / k, magnitude-weighted) and that
    estimate is reported as well. Returns {"hz", "cents", "method", "hz_harmonic", "cents_harmonic"}."""
    if method == "yin":    # vibrato / sections / voices: FM sidebands can out-weigh the carrier in a spectrum
        return measure_f0_yin(x, expected_hz, t0, t1, max(search_cents, 150.0), sr)

    m = to_mono(np.asarray(x, dtype=np.float64))
    if t1 is None:
        t1 = min(len(m) / sr, t0 + 1.5)
    seg = m[int(t0 * sr):int(t1 * sr)]
    if len(seg) < 2048:
        seg = m[: max(2048, len(m))]
    seg = seg - seg.mean()
    win = np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 16)))
    nfft = min(nfft, 1 << 23)
    spec = np.abs(np.fft.rfft(seg * win, nfft))
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    logs = 20 * np.log10(spec + 1e-20)

    def peak_near(f: float, cents: float):
        lo, hi = f * 2 ** (-cents / 1200), f * 2 ** (cents / 1200)
        i0, i1 = np.searchsorted(freqs, lo), np.searchsorted(freqs, hi)
        if i1 - i0 < 3:
            return f, -400.0
        i = i0 + int(np.argmax(logs[i0:i1]))
        if 0 < i < len(logs) - 1:
            a, b, c = logs[i - 1], logs[i], logs[i + 1]
            p = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
        else:
            p = 0.0
        return (i + p) * sr / nfft, logs[i]

    f1, m1 = peak_near(expected_hz, search_cents)
    harms = [peak_near(expected_hz * k, search_cents) for k in (2, 3, 4)]
    strongest = max([m1] + [h[1] for h in harms])
    est = [(h[0] / k, 10 ** (h[1] / 20)) for k, h in zip((2, 3, 4), harms) if h[1] > strongest - 30]
    hz_h = float(sum(f * w for f, w in est) / sum(w for _, w in est)) if est else float("nan")
    method = "fundamental" if m1 > strongest - 30 else "harmonics"
    hz = f1 if method == "fundamental" else hz_h
    return {"hz": float(hz), "cents": float(1200 * np.log2(hz / expected_hz)), "method": method,
            "hz_harmonic": hz_h, "cents_harmonic": float(1200 * np.log2(hz_h / expected_hz)) if est else float("nan"),
            "fundamental_rel_db": float(m1 - strongest)}


def pitch_track_yin(x: np.ndarray, expected_hz: float, t0: float = 0.15, t1: float | None = None,
                    search_cents: float = 150.0, hop: float = 0.005, sr: int = SR) -> tuple[np.ndarray, np.ndarray]:
    """Frame-by-frame pitch (YIN: cumulative-mean-normalised difference function, minimum searched only within
    +-search_cents of the expectation, parabolic interpolation). Returns (frequencies Hz, aperiodicity 0..1)
    for frames in [t0, t1]. Good for vibrato, sections and voices; not for inharmonic bells or drums."""
    m = to_mono(np.asarray(x, dtype=np.float64))
    if t1 is None:
        t1 = min(len(m) / sr, t0 + 1.5)
    tau_lo = int(np.floor(sr / (expected_hz * 2 ** (search_cents / 1200))))
    tau_hi = int(np.ceil(sr / (expected_hz * 2 ** (-search_cents / 1200)))) + 1
    W = max(2 * tau_hi, int(0.025 * sr))
    starts = np.arange(int(t0 * sr), max(int(t0 * sr) + 1, int(t1 * sr) - W - tau_hi), int(hop * sr))
    fs, ap, en = [], [], []
    for s0 in starts:
        fr = m[s0: s0 + W + tau_hi + 1]
        if len(fr) < W + tau_hi + 1:
            break
        a = fr[:W]
        en.append(float(np.mean(a ** 2)))
        # difference function d(tau) = sum (a[j] - fr[j+tau])^2, via cumulative energies and FFT correlation
        n = 1 << int(np.ceil(np.log2(W + tau_hi + 1 + W)))
        corr = np.fft.irfft(np.fft.rfft(fr, n) * np.conj(np.fft.rfft(a, n)), n)[: tau_hi + 1]
        e = np.concatenate([[0.0], np.cumsum(fr ** 2)])
        taus = np.arange(tau_hi + 1)
        d = (e[W] - e[0]) + (e[taus + W] - e[taus]) - 2 * corr
        d[0] = 0.0
        cm = d[1:] * np.arange(1, tau_hi + 1) / np.maximum(np.cumsum(d[1:]), 1e-20)
        cmnd = np.concatenate([[1.0], cm])
        lo = max(2, tau_lo)
        i = lo + int(np.argmin(cmnd[lo:tau_hi]))
        if 1 <= i < tau_hi:
            y0, y1, y2 = cmnd[i - 1], cmnd[i], cmnd[i + 1]
            den = y0 - 2 * y1 + y2
            p = 0.5 * (y0 - y2) / den if den != 0 else 0.0
        else:
            p = 0.0
        fs.append(sr / (i + p))
        ap.append(float(cmnd[i]))
    fs, ap, en = np.array(fs), np.array(ap), np.array(en)
    if len(en):
        # silence and near-silence are NOT periodic (an all-zero frame would score aperiodicity 0):
        # keep frames within 40 dB of the loudest one and above -90 dBFS (fix after the woodwinds report)
        keep = (en > en.max() * 1e-4) & (en > 1e-9)
        fs, ap = fs[keep], ap[keep]
    return fs, ap


def measure_f0_yin(x: np.ndarray, expected_hz: float, t0: float = 0.15, t1: float | None = None,
                   search_cents: float = 150.0, sr: int = SR) -> dict:
    """Mean pitch through vibrato: the mean (in log frequency) of the YIN track over periodic frames
    (aperiodicity < 0.35; all frames if none qualify). Also reports the vibrato depth (std, cents)."""
    fs, ap = pitch_track_yin(x, expected_hz, t0, t1, search_cents, sr=sr)
    if len(fs) == 0:
        return {"hz": float("nan"), "cents": float("nan"), "method": "yin", "frames": 0}
    ok = ap < 0.35
    sel = fs[ok] if ok.sum() >= 3 else fs
    cents = 1200 * np.log2(sel / expected_hz)
    c = float(np.mean(cents))
    return {"hz": float(expected_hz * 2 ** (c / 1200)), "cents": c, "method": "yin", "frames": int(len(sel)),
            "std_cents": float(np.std(cents)), "periodic_share": float(ok.mean())}


# ------------------------------------------------------------------------------------------ clicks
def _hf(x: np.ndarray, sr: int = SR, hz: float = 3000.0) -> np.ndarray:
    sos = signal.butter(4, hz, "high", fs=sr, output="sos")
    return signal.sosfilt(sos, to_mono(np.asarray(x, dtype=np.float64)))


def click_score(x: np.ndarray, t: float, sr: int = SR, hf_hz: float = 3000.0) -> float:
    """dB by which the HF energy (>hf_hz) in a 2 ms window centred on t exceeds the median of 2 ms windows in
    the surrounding 6..40 ms on both sides. A clean boundary scores < 6 dB; an audible click is typically
    > 15 dB. (A genuine percussive attack also scores high - use this on boundaries that should be smooth.)"""
    h = _hf(x, sr, hf_hz)
    c = int(t * sr)
    w = int(0.002 * sr)
    def e(a):
        a = max(0, a); b = min(len(h), a + w)
        return np.mean(h[a:b] ** 2) if b > a else 0.0
    center = max(e(c - w // 2 - w // 4), e(c - w // 2), e(c - w // 2 + w // 4))
    ctx = [e(c + k * w) for k in range(3, 20)] + [e(c - k * w) for k in range(3, 20)]
    # 90th percentile, not the median: a bright LOW tone (saw, bowed string, brass) has one sharp HF burst per
    # period, which a median would ignore and the centre window might catch (core fix after the synth report)
    ref = np.percentile(ctx, 90) + 1e-14
    return float(10 * np.log10((center + 1e-14) / ref))


def find_clicks(x: np.ndarray, sr: int = SR, threshold_db: float = 15.0, floor_db: float = -70.0,
                hf_hz: float = 3000.0) -> list[tuple[float, float]]:
    """Scan for isolated HF spikes: 1 ms frames whose HF energy exceeds the SECOND-loudest frame in the
    surrounding +-60 ms (the centre +-3 ms excluded) by threshold_db and is above floor_db. A bright low tone
    (saw, bowed string, brass, down to ~25 Hz) has a once-per-period HF burst that recurs at least twice more
    in that window, so it never counts; a single click, or a pair of clicks close together, still does.
    Returns [(time_s, dB), ...]."""
    h = _hf(x, sr, hf_hz)
    w = int(0.001 * sr)
    nf = len(h) // w
    if nf < 60:
        return []
    fr = (h[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20
    fp = np.ones(121, dtype=bool)               # +-60 ms
    fp[57:64] = False                           # minus the centre +-3 ms
    pad = np.pad(fr, 60, mode="edge")
    ref = np.empty_like(fr)
    for c0 in range(0, nf, 20000):              # second-loudest neighbour, in chunks (memory)
        win = np.lib.stride_tricks.sliding_window_view(pad[c0: c0 + 20000 + 120], 121)[:, fp]
        ref[c0: c0 + len(win)] = np.partition(win, -2, axis=1)[:, -2]
    ex = 10 * np.log10(fr / (ref + 1e-20))
    lvl = 10 * np.log10(fr)
    hits = np.nonzero((ex > threshold_db) & (lvl > floor_db))[0]
    out = []
    last = -10
    for i in hits:
        if i - last > 5:
            out.append((i * w / sr, float(ex[i])))
        last = i
    return out


# ------------------------------------------------------------------------------------------ release
def release_report(x: np.ndarray, t_off: float, sr: int = SR, win: float = 0.05) -> dict:
    """Envelope after note-off (RMS in `win`-second windows - 50 ms by default, longer than one period down to
    20 Hz, so low notes do not ripple - stepped every 10 ms): drop after 0.5 s / at the end of the buffer (dB
    below the level at note-off), largest rise after t_off+50 ms (should be <= ~3 dB: no re-swell, no pumping),
    level of the last window (dBFS; should be far down: the tail fits), and the time to fall 60 dB (s, or None)."""
    m = to_mono(np.asarray(x, dtype=np.float64))
    hop = int(0.01 * sr)
    w = max(hop, int(win * sr))
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    starts = np.arange(0, max(1, len(m) - w + 1), hop)
    env = np.sqrt((c[np.minimum(starts + w, len(m))] - c[starts]) / w + 1e-20)
    edb = 20 * np.log10(env)
    nf = len(edb)
    # window i covers [i*hop, i*hop + w): the window that ENDS at note-off describes the level at note-off
    i_off = int(np.clip((int(t_off * sr) - w) // hop, 0, nf - 1))
    ref = edb[max(0, i_off - 3): i_off + 1].max()
    after = edb[i_off:]
    i5 = min(len(after) - 1, 5 + w // hop)
    seg = after[i5:]
    max_rise = float(np.max(seg - np.minimum.accumulate(seg))) if len(seg) > 1 else 0.0
    t60 = None
    below = np.nonzero(after < ref - 60)[0]
    if len(below):
        t60 = float((below[0] * hop + w) / sr)
    return {"level_at_off_db": float(ref),
            "drop_0_5s_db": float(ref - after[min(len(after) - 1, 50)]),
            "drop_end_db": float(ref - after[-1]),
            "max_rise_db": max_rise,
            "end_level_dbfs": float(edb[-1]),
            "t60_s": t60}


# ------------------------------------------------------------------------------------------ spectrum
BANDS = {"sub": (20, 60), "low": (60, 250), "low_mid": (250, 800), "mid": (800, 4000), "high": (4000, 20000)}


def band_balance(x: np.ndarray, sr: int = SR) -> dict:
    m = to_mono(np.asarray(x, dtype=np.float64))
    f, p = signal.welch(m, sr, nperseg=8192)
    tot = p.sum() + 1e-30
    return {k: float(10 * np.log10(p[(f >= a) & (f < b)].sum() / tot + 1e-30)) for k, (a, b) in BANDS.items()}


def spectral_centroid(x: np.ndarray, sr: int = SR) -> float:
    m = to_mono(np.asarray(x, dtype=np.float64))
    f, p = signal.welch(m, sr, nperseg=8192)
    return float((f * p).sum() / (p.sum() + 1e-30))


def spectrogram_png(x: np.ndarray, path, title: str = "", sr: int = SR, fmax: float = 16000.0,
                    marks: list[tuple[float, str]] | None = None) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    m = to_mono(np.asarray(x, dtype=np.float64))
    nper = 4096
    f, t, S = signal.spectrogram(m, sr, window="hann", nperseg=nper, noverlap=nper - 512, mode="magnitude")
    S = 20 * np.log10(S + 1e-10)
    vmax = S.max()
    dur = len(m) / sr
    fig, ax = plt.subplots(2, 1, figsize=(max(10, min(28, dur * 0.6)), 7), gridspec_kw={"height_ratios": [4, 1]}, sharex=True)
    ax[0].pcolormesh(t, f, S, shading="auto", cmap="magma", vmin=vmax - 90, vmax=vmax)
    ax[0].set_yscale("symlog", linthresh=200)
    ax[0].set_ylim(30, fmax)
    ax[0].set_ylabel("Hz")
    ax[0].set_title(title)
    tt, lk = loudness_curve(x if np.ndim(x) == 2 else m, 0.4, 0.05, sr)
    ax[1].plot(tt, lk, color="#B08A3C", lw=1)
    ax[1].set_ylim(max(-70, lk.max() - 50), lk.max() + 3)
    ax[1].set_ylabel("LUFS (M)")
    ax[1].set_xlabel("s")
    ax[1].grid(alpha=0.3)
    for tm, label in (marks or []):
        for a in ax:
            a.axvline(tm, color="#6FC7BF", lw=0.8, alpha=0.7)
        ax[0].text(tm, fmax * 0.8, label, color="#E6DCC3", fontsize=8, rotation=90, va="top")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)
