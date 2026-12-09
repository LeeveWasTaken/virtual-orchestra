"""Piano-specific measurements (used by the test, the audition and the README tables)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy import signal

_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core import SR  # noqa: E402
from core.dsp import to_mono  # noqa: E402


def _seg(y, t0, t1):
    m = to_mono(np.asarray(y, dtype=np.float64))
    return m[int(t0 * SR):int(t1 * SR)]


def centroid(y, t0=0.0, t1=0.5) -> float:
    m = _seg(y, t0, t1)
    f, p = signal.welch(m, SR, nperseg=min(len(m), 4096))
    return float((f * p).sum() / (p.sum() + 1e-30))


def hf_ratio_db(y, f_hz=2000.0, t0=0.0, t1=0.3) -> float:
    """Energy above f_hz relative to the total, dB (brightness of the strike). Welch PSD (Hann, 4096): a sharp
    split, so a strong fundamental just below f_hz does not leak into the reading."""
    m = _seg(y, t0, t1)
    f, p = signal.welch(m, SR, nperseg=min(len(m), 4096))
    return float(10 * np.log10((p[f >= f_hz].sum() + 1e-30) / (p.sum() + 1e-30)))


def attack_rise_ms(y, t0=0.0) -> float:
    """10 % -> 90 % rise time of the 1 ms RMS envelope (amplitude) of the onset, ms."""
    m = _seg(y, t0, t0 + 0.12)
    w = int(0.001 * SR)
    hop = w // 4
    idx = np.arange(0, len(m) - w, hop)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    env = np.sqrt((c[idx + w] - c[idx]) / w)
    pk = env.max()
    i10 = int(np.argmax(env >= 0.1 * pk))
    i90 = int(np.argmax(env >= 0.9 * pk))
    return float((i90 - i10) * hop / SR * 1000.0)


def knock_db(y, f0_hz: float, t0=0.0, dur=0.025) -> float:
    """Hammer 'knock' / attack brightness: energy above max(1.5 kHz, 4 f0) in the first `dur` s relative to the
    total energy of that window, dB. Pitch-relative, so it compares registers fairly."""
    m = _seg(y, t0, t0 + dur)
    fc = min(max(1500.0, 4.0 * f0_hz), 0.45 * SR)
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)), 8192)) ** 2      # sharp split: no leakage of the fundamental
    f = np.fft.rfftfreq(8192, 1 / SR)
    return float(10 * np.log10((S[f >= fc].sum() + 1e-30) / (S.sum() + 1e-30)))


def brightness_db(y, f0_hz: float, t0=0.0, t1=0.3) -> float:
    """Energy above max(3 kHz, 1.5 f0) relative to the total in the strike (first 0.3 s), dB. Above ~3 kHz is
    where the velocity layers and the felt differ (hammer hardness); in the top two octaves, where the
    fundamental itself is above 2 kHz, this is everything from the 2nd partial up."""
    return hf_ratio_db(y, min(max(3000.0, 1.5 * f0_hz), 0.45 * SR), t0, t1)


def rise_ms(y, t0=0.0, lo=0.1, hi=0.5) -> float:
    """Onset rise time from `lo` to `hi` of the envelope maximum (0.25 ms hop, 1 ms RMS), ms."""
    m = _seg(y, t0, t0 + 0.12)
    w = int(0.001 * SR)
    hop = w // 4
    idx = np.arange(0, len(m) - w, hop)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    env = np.sqrt((c[idx + w] - c[idx]) / w)
    pk = env.max()
    return float((np.argmax(env >= hi * pk) - np.argmax(env >= lo * pk)) * hop / SR * 1000.0)


def attack_crest_db(y, t0=0.0) -> float:
    """Peak of the first 30 ms over the RMS of 30..300 ms (how much the hammer 'knock' sticks out), dB."""
    a = _seg(y, t0, t0 + 0.03)
    b = _seg(y, t0 + 0.03, t0 + 0.3)
    return float(20 * np.log10(np.abs(a).max() / (np.sqrt(np.mean(b ** 2)) + 1e-20)))


def decay_t60_after(y, t_off, span_db=30.0) -> float:
    """T60 (s) of the decay after t_off, extrapolated from the first `span_db` dB of the drop (10 ms RMS)."""
    m = _seg(y, t_off, len(y) / SR)
    w = int(0.01 * SR)
    nf = len(m) // w
    e = 20 * np.log10(np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1)) + 1e-20)
    e0 = e[:2].max()
    j = np.nonzero(e < e0 - span_db)[0]
    if not len(j):
        return float("inf")
    t = np.arange(j[0] + 1) * 0.01
    slope = np.polyfit(t, e[: j[0] + 1], 1)[0]      # dB / s
    return float(-60.0 / slope) if slope < 0 else float("inf")


def reswell_db(y, t_off, win=0.05, hop=0.01, below_off_db=40.0, floor_dbfs=-75.0) -> float:
    """Largest rise of the decay after note-off (+50 ms), on a 50 ms RMS envelope (10 ms frames resolve the
    waveform of the lowest notes - A0's period is 36 ms - and read it as 'pumping'), counted only while the
    envelope is within `below_off_db` of the note-off level and above `floor_dbfs` (beats of undamped strings
    60+ dB down are part of the natural ring, not a re-swell)."""
    m = to_mono(np.asarray(y, dtype=np.float64))
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    idx = np.arange(0, len(m) - w, h)
    env = 10 * np.log10((c[idx + w] - c[idx]) / w + 1e-24)
    i_off = int(t_off * SR) // h
    ref = env[max(0, i_off - 5):i_off + 1].max()
    seg = env[i_off + 5:]
    ok = seg > max(ref - below_off_db, floor_dbfs)
    if not ok.any():
        return 0.0
    last = int(np.nonzero(ok)[0][-1]) + 1
    seg = seg[:last]
    return float(np.max(seg - np.minimum.accumulate(seg)))


def cluster_cents(y, f0_hz: float, t0: float, t1: float, span: float = 40.0) -> float:
    """Pitch of a note as the centre of gravity of everything within +-span cents of its first partial (power
    weighted, Hann window, zero padded), in cents from f0_hz. For short notes: a single-peak reading flips
    between two unison strings a few cents apart from one strike to the next."""
    m = _seg(y, t0, t1)
    m = m - m.mean()
    n = 1 << int(np.ceil(np.log2(len(m) * 16)))
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)), n)) ** 2
    f = np.fft.rfftfreq(n, 1 / SR)
    sel = (f > f0_hz * 2 ** (-span / 1200)) & (f < f0_hz * 2 ** (span / 1200))
    c = 1200 * np.log2(f[sel] / f0_hz)
    return float((c * S[sel]).sum() / (S[sel].sum() + 1e-30))
