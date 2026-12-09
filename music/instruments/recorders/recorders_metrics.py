"""Measurements used by the recorder tests, the auditions and the README tables (the ears we do not have).

    pitch_mean(y, pitch, t0, t1)     energy-weighted mean pitch (cents vs equal temperament at 440): heterodyne phase
                                     track of the strongest of harmonics 1-3, so it works on a 60 ms note
    k_level(y, t0, t1)               K-weighted level of a stretch on the LUFS scale (no gating, no 400 ms window)
    body_level(y, t0, t1, win)       the loudest `win` seconds (100 ms) inside [t0, t1], same scale: what a short
                                     note weighs, whatever its length
    onset_time(y, t_note, ref)       s from the note start until the 5 ms level is within 20 dB of `ref` (dB RMS)
    junction(y, t, p_old, p_new)     a slur: level dip at the join (dB) and how much of the old pitch is left
    hcentroid(y, pitch, t0, t1)      harmonic centroid (Hz): power-weighted mean frequency of the harmonic peaks
    harmonics(y, pitch, t0, t1)      levels of harmonics 1-8 (dB)
    vibrato(y, pitch, t0, t1)        (depth cents peak, rate Hz, level modulation dB peak)
    similarity(a, b, pitch)          largest normalised cross-correlation (+-20 ms) of two notes above 2.5 f0
    attack_difference(a, b)          rms difference (dB) of the level envelopes of two note starts (100 ms)
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.theory import midi_to_hz
from recorders_engine import KSOS

HOP = 0.0025


def mono(y) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    return y if y.ndim == 1 else y.mean(axis=1)


def _het(m: np.ndarray, f: float, win: float, s0: int, s1: int) -> tuple[np.ndarray, np.ndarray]:
    """(level dB, frequency deviation Hz) of the partial near f, every HOP, for frames centred in [s0, s1)."""
    pad = int(win * SR)
    a, b = max(0, s0 - pad), min(len(m), s1 + pad)
    seg = m[a:b]
    w = max(8, int(win * SR))
    k = np.hanning(w)
    k /= k.sum()
    z = signal.fftconvolve(seg * np.exp(-2j * np.pi * f * (np.arange(a, b)) / SR), k, mode="same")
    h = max(1, int(HOP * SR))
    z = z[(s0 - a): (s1 - a): h]
    if len(z) < 3:
        return np.zeros(0), np.zeros(0)
    ph = np.unwrap(np.angle(z))
    return 20 * np.log10(2 * np.abs(z) + 1e-12), np.gradient(ph, h / SR) / (2 * np.pi)


def pitch_track(y, pitch: float, t0: float, t1: float) -> tuple[np.ndarray, np.ndarray]:
    """(cents against `pitch`, level dB) every 2.5 ms in [t0, t1], frames within 25 dB of the loudest; at every
    frame the pitch is read from the strongest of harmonics 1-3 there."""
    m = mono(y)
    f0 = midi_to_hz(pitch)
    win = float(np.clip(0.5 * (t1 - t0), max(0.012, 4.0 / f0), 0.03))
    s0, s1 = int(t0 * SR), min(len(m), int(t1 * SR))
    centre = f0
    best = (np.zeros(0), np.zeros(0))
    for _ in range(2):
        tr = [_het(m, k * centre, win, s0, s1) for k in (1, 2, 3)]
        if not len(tr[0][0]):
            return best
        amps = np.stack([a for a, _ in tr])
        top = np.argmax(amps, axis=0)
        amp = amps.max(axis=0)
        dev = np.stack([d / (j + 1) for j, (_, d) in enumerate(tr)])[top, np.arange(len(top))]
        ok = amp > amp.max() - 25.0
        cents = 1200 * np.log2(np.maximum(1 + dev[ok] / centre, 1e-3)) + 1200 * np.log2(centre / f0)
        w = 10 ** (amp[ok] / 10)
        centre = f0 * 2 ** (float((cents * w).sum() / w.sum()) / 1200)
        best = (cents, amp[ok])
    return best


def pitch_mean(y, pitch: float, t0: float, t1: float) -> float:
    c, a = pitch_track(y, pitch, t0, t1)
    if not len(c):
        return float("nan")
    w = 10 ** (a / 10)
    return float((c * w).sum() / w.sum())


def _k2(y) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    return (signal.sosfilt(KSOS, y, axis=0) ** 2).sum(axis=1)


def k_level(y, t0: float, t1: float) -> float:
    z = _k2(y)[int(t0 * SR):int(t1 * SR)]
    return float(-0.691 + 10 * np.log10(z.mean() + 1e-30))


def body_level(y, t0: float, t1: float, win: float = 0.1) -> float:
    z = _k2(y)
    a, b = int(t0 * SR), min(len(z), int(t1 * SR))
    w = int(win * SR)
    if b - a <= w:
        return float(-0.691 + 10 * np.log10(z[a:b].mean() + 1e-30))
    c = np.concatenate([[0.0], np.cumsum(z[a:b])])
    return float(-0.691 + 10 * np.log10((c[w:] - c[:-w]).max() / w + 1e-30))


def env_db(y, win: float = 0.005, hop: float = 0.001) -> tuple[np.ndarray, np.ndarray]:
    m = mono(y)
    w, h = max(8, int(win * SR)), max(1, int(hop * SR))
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    idx = np.arange(0, max(1, len(m) - w), h)
    return (idx + w / 2) / SR, 10 * np.log10((c[idx + w] - c[idx]) / w + 1e-20)


def onset_time(y, t_note: float, steady_from: float = 0.5, steady_to: float = 1.5) -> float:
    """s from t_note until the 5 ms level comes within 20 dB of the level between steady_from and steady_to."""
    t, e = env_db(y)
    st = float(np.median(e[(t >= t_note + steady_from) & (t <= t_note + steady_to)]))
    k = np.nonzero((t >= t_note) & (e > st - 20.0))[0]
    return float(t[k[0]] - t_note) if len(k) else float("nan")


def rise_time(y, t_note: float, steady_from: float = 0.5, steady_to: float = 1.5) -> float:
    """s from t_note until the 5 ms level comes within 3 dB of the steady level."""
    t, e = env_db(y)
    st = float(np.median(e[(t >= t_note + steady_from) & (t <= t_note + steady_to)]))
    k = np.nonzero((t >= t_note) & (e > st - 3.0))[0]
    return float(t[k[0]] - t_note) if len(k) else float("nan")


def junction(y, t: float, p_old: float, p_new: float) -> dict:
    """A slur at time t. dip_db: the lowest short-window level (5 ms or two periods of the lower note) within
    +-30 ms of the join, against the lowest such window 50-150 ms before and after (the tone's own troughs).
    old_residue_db: energy at the old note's harmonics 60-120 ms after the join against 120-60 ms before it. Only
    harmonics at least 50 Hz from every harmonic of the new note (a 60 ms window cannot tell closer ones apart) and
    within 25 dB of the old note's strongest (a harmonic the old note hardly has would only measure the new note's
    noise); nan when there is none."""
    m = mono(y)
    w = max(0.005, 2.0 / midi_to_hz(min(p_old, p_new)))

    def rms(a, b):
        seg = m[max(0, int(a * SR)):int(b * SR)]
        return 10 * np.log10(np.mean(seg ** 2) + 1e-20)

    def wmin(a, b):
        return min(rms(u - w / 2, u + w / 2) for u in np.arange(a, b + 1e-9, w / 2))
    ref = min(wmin(t - 0.15, t - 0.05), wmin(t + 0.05, t + 0.15))
    lo = wmin(t - 0.03, t + 0.03)
    f_old, f_new = midi_to_hz(p_old), midi_to_hz(p_new)
    fq = np.fft.rfftfreq(1 << 15, 1 / SR)

    def spec(a, b):
        seg = m[max(0, int(a * SR)):int(b * SR)]
        return np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 15)) ** 2

    def band(sp, k):
        return sp[(fq > k * f_old - 12.0) & (fq < k * f_old + 12.0)].sum()
    before, after = spec(t - 0.12, t - 0.06), spec(t + 0.06, t + 0.12)
    lv = {k: band(before, k) for k in range(1, 9) if k * f_old < 8000}
    top = max(lv.values())
    ks = [k for k in lv if lv[k] > top * 10 ** -2.5
          and min(abs(k * f_old - j * f_new) for j in range(1, 12)) >= 50.0]
    residue = 10 * np.log10((sum(band(after, k) for k in ks) + 1e-20) / (sum(lv[k] for k in ks) + 1e-20)) if ks else float("nan")
    return {"dip_db": float(ref - lo), "old_residue_db": float(residue)}


def harmonics(y, pitch: float, t0: float, t1: float, n: int = 8) -> np.ndarray:
    m = mono(y)[int(t0 * SR):int(t1 * SR)]
    nfft = 1 << 16
    m = m[:nfft]
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / SR)
    f0 = midi_to_hz(pitch)
    out = []
    for k in range(1, n + 1):
        if k * f0 > 20000:
            break
        out.append(10 * np.log10(S[np.abs(fq - k * f0) < max(0.03 * k * f0, 3 * SR / len(m))].sum() + 1e-30))
    return np.array(out)


def hcentroid(y, pitch: float, t0: float, t1: float) -> float:
    h = 10 ** (harmonics(y, pitch, t0, t1) / 10)
    f = midi_to_hz(pitch) * np.arange(1, len(h) + 1)
    return float((f * h).sum() / h.sum())


def vibrato(y, pitch: float, t0: float, t1: float) -> tuple[float, float, float]:
    """(depth cents peak, rate Hz, level modulation dB peak) between t0 and t1: the 3-9 Hz part of the tracks."""
    m = mono(y)
    f0 = midi_to_hz(pitch)
    amp, dev = _het(m, f0, 0.03, int(t0 * SR), int(t1 * SR))
    if len(amp) < 200:
        return 0.0, 0.0, 0.0
    c = 1200 * np.log2(np.maximum(1 + dev / f0, 1e-3))
    bp = signal.butter(2, [3.0, 9.0], "band", fs=1.0 / HOP, output="sos")
    cb, ab = signal.sosfiltfilt(bp, c - c.mean()), signal.sosfiltfilt(bp, amp - amp.mean())
    S = np.abs(np.fft.rfft(cb * np.hanning(len(cb)), 1 << 15))
    fr = np.fft.rfftfreq(1 << 15, HOP)
    bd = (fr > 3) & (fr < 9)
    return float(np.sqrt(2) * cb.std()), float(fr[bd][np.argmax(S[bd])]), float(np.sqrt(2) * ab.std())


def similarity(a: np.ndarray, b: np.ndarray, pitch: float, lag: int = 960) -> float:
    """Largest normalised cross-correlation (+-20 ms) of two notes ABOVE 2.5 x their fundamental: the upper harmonics,
    the breath and the tongue. (The fundamentals of two different recordings of one pitch correlate at 0.99: a
    recorder's tone is nearly a sine. What tells two takes apart lies above it.)"""
    sos = signal.butter(8, min(2.5 * midi_to_hz(pitch), 0.45 * SR), "high", fs=SR, output="sos")
    a, b = signal.sosfilt(sos, a), signal.sosfilt(sos, b)
    best = 0.0
    for g in range(-lag, lag + 1, 2):
        x, z = (a[g:], b[:len(b) - g]) if g >= 0 else (a[:g], b[-g:])
        n = min(len(x), len(z))
        best = max(best, float(np.dot(x[:n], z[:n]) / (np.linalg.norm(x[:n]) * np.linalg.norm(z[:n]) + 1e-12)))
    return best


def attack_difference(a: np.ndarray, b: np.ndarray) -> float:
    """How differently two notes start: rms difference (dB) of their 2 ms level envelopes over the first 100 ms
    after each one's -20 dB point, each against its own loudest frame there. One take replayed reads under 0.3."""
    def shape(x):
        t, e = env_db(x, 0.002, 0.0005)
        i = int(np.nonzero(e > e.max() - 20.0)[0][0])
        seg = e[i:i + 200]
        return seg - seg.max()
    ea, eb = shape(a), shape(b)
    n = min(len(ea), len(eb))
    return float(np.sqrt(np.mean((ea[:n] - eb[:n]) ** 2)))
