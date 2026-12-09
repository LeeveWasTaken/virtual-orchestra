"""Measurements used by the woodwind test and the README tables (the ears we do not have).

    pitch_mean(y, pitch, t0, t1)        energy-weighted mean of a 10 ms pitch track (cents vs ET): robust to
                                        vibrato, unlike a single long FFT whose carrier can lose to sidebands
    vibrato(y, pitch, t0, t1)           (depth cents sine amplitude, rate Hz, AM depth dB)
    brightness(y, pitch, t0, t1)        (spectral centroid Hz, harmonic brightness dB = harmonics>=3.5 f0 vs below)
    hcentroid(y, pitch, t0, t1)         harmonic centroid Hz (peaks only)
    onset_time(y, t_note)               s from the note start until the level is within 20 dB of the steady level
    junction(y, t, p_old, p_new)        legato transition: level dip (dB), old-pitch residue 60-120 ms later (dB)
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.theory import midi_to_hz
from woodwinds_calib import env_db, harmonic_brightness, harmonic_levels, mono, pitch_track, vibrato_stats


def pitch_mean(y, pitch: float, t0: float, t1: float, nfr: int = 4096, force_nfr: int | None = None) -> float:
    """force_nfr: the frame length whatever the span (the contrabassoon's low notes need 8192-16384 samples to
    resolve harmonics 29 Hz apart; a piccolo sixteenth of 89 ms needs 1024)."""
    m = mono(np.asarray(y, dtype=np.float64))
    if t1 - t0 < 0.4:
        nfr = 2048
    if force_nfr:
        nfr = force_nfr
    t1f = max(t0 + 0.011, t1 - nfr / SR)         # every analysis frame lies inside [t0, t1]
    t, c, lv = pitch_track(m, midi_to_hz(pitch), t0, t1f, hop=0.005, nfr=nfr, search_cents=100)
    if not len(c):
        return float("nan")
    ok = np.isfinite(c) & (lv > lv.max() - 20)
    w = 10 ** (lv[ok] / 10)
    return float((c[ok] * w).sum() / w.sum())


def vibrato(y, pitch: float, t0: float, t1: float, nfr: int = 2048) -> tuple[float, float, float]:
    m = mono(np.asarray(y, dtype=np.float64))
    t, c, lv = pitch_track(m, midi_to_hz(pitch), t0, t1, hop=0.01, nfr=nfr, search_cents=100)
    depth, rate = vibrato_stats(t, c)
    e = env_db(m)[int(t0 * 100):int(t1 * 100)]
    am = 0.0
    if len(e) > 60:
        sos = signal.butter(2, [2.5, 12.0], "band", fs=100.0, output="sos")
        am = float(np.sqrt(2) * signal.sosfiltfilt(sos, e - e.mean()).std())
    return depth, rate, am


def brightness(y, pitch: float, t0: float, t1: float) -> tuple[float, float]:
    m = mono(np.asarray(y, dtype=np.float64))[int(t0 * SR):int(t1 * SR)]
    f, p = signal.welch(m, SR, nperseg=8192)
    cen = float((f * p).sum() / (p.sum() + 1e-30))
    return cen, harmonic_brightness(m, midi_to_hz(pitch))


def hcentroid(y, pitch: float, t0: float, t1: float) -> float:
    """Harmonic centroid (Hz): power-weighted mean frequency of the harmonic peaks (noise excluded)."""
    m = mono(np.asarray(y, dtype=np.float64))[int(t0 * SR):int(t1 * SR)]
    h = 10 ** (np.asarray(harmonic_levels(m, midi_to_hz(pitch))) / 10)
    f = midi_to_hz(pitch) * np.arange(1, len(h) + 1)
    return float((f * h).sum() / h.sum())


def onset_time(y, t_note: float, steady_from: float = 0.5, steady_to: float = 1.5) -> float:
    e = env_db(mono(np.asarray(y, dtype=np.float64)))
    st = float(np.median(e[int((t_note + steady_from) * 100):int((t_note + steady_to) * 100)]))
    i0 = int(t_note * 100)
    k = np.nonzero(e[i0:] > st - 20)[0]
    return float(k[0] * 0.01) if len(k) else float("nan")


def junction(y, t: float, p_old: float, p_new: float) -> dict:
    """Level dip across a legato junction: minimum short-window RMS (5 ms or 2 periods) within +-30 ms of
    it vs the lowest such window 50-150 ms before and after (the tone's own troughs) and how much of the OLD pitch is left 60-120 ms after the junction,
    relative to 120-60 ms before it (narrow-band at the old fundamental and its 2nd harmonic)."""
    m = mono(np.asarray(y, dtype=np.float64))

    def rms(a, b):
        seg = m[int(a * SR):int(b * SR)]
        return 10 * np.log10(np.mean(seg ** 2) + 1e-20)
    # RMS window: 5 ms, but at least two periods of the lower note (a shorter window on a 150 Hz reed
    # waveform swings +-3 dB with the phase alone). A hole = the junction (+-30 ms) dips below the normal
    # troughs of the tone (vibrato AM included) 50-150 ms before and after it.
    w = max(0.005, 2.0 / midi_to_hz(min(p_old, p_new)))

    def wmin(a, b):
        return min(rms(u - w / 2, u + w / 2) for u in np.arange(a, b + 1e-9, w / 2))
    ref = min(wmin(t - 0.15, t - 0.05), wmin(t + 0.05, t + 0.15))
    lo = wmin(t - 0.03, t + 0.03)
    f_old, f_new = midi_to_hz(p_old), midi_to_hz(p_new)
    # harmonics of the old note far enough (>= 50 Hz) from every harmonic of the new note to be resolved
    # by a 60 ms window
    ks = [k for k in range(1, 9) if min(abs(k * f_old - j * f_new) for j in range(1, 12)) >= 50.0 and k * f_old < 8000]

    def band_energy(a, b):
        seg = m[int(a * SR):int(b * SR)]
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 15)) ** 2
        fq = np.fft.rfftfreq(1 << 15, 1 / SR)
        e = 0.0
        for k in ks:
            sel = (fq > k * f_old - 12.0) & (fq < k * f_old + 12.0)
            e += sp[sel].sum()
        return 10 * np.log10(e + 1e-20)
    residue = band_energy(t + 0.06, t + 0.12) - band_energy(t - 0.12, t - 0.06) if ks else float("nan")
    return {"dip_db": float(ref - lo), "old_residue_db": float(residue)}
