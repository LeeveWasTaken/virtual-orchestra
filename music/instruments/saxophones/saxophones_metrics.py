"""Measurements used by the saxophone tests, the auditions and the README tables (the ears we do not have).

    pitch_mean(y, pitch, t0, t1)     energy-weighted mean of a YIN pitch track (cents vs equal temperament)
    pitch_track(y, pitch, t0, t1)    (times, cents) of the periodic frames
    vibrato(y, pitch, t0, t1)        (depth cents sine amplitude, rate Hz, level modulation dB)
    hlevels(y, pitch, t0, t1)        harmonic levels (dB) of a stretch
    hcentroid(y, pitch, t0, t1)      harmonic centroid (Hz): power-weighted mean frequency of the harmonic peaks
    upper_db(y, pitch, t0, t1)       level of the harmonics above 1.5 kHz against all of them (dB): a brightness
                                     that still moves when one strong low harmonic holds the centroid in place
    onset_time(y, t_note)            s from the note start until the level is within 20 dB of the steady level
    level(y, t0, t1)                 K-weighted level of a stretch (LUFS scale)
    run_level(inst, ...)             momentary-max loudness of a run of repeated notes (perform/response.py's measure)
    junction(y, t, p_old, p_new)     legato transition: level dip (dB), old-pitch residue 60-120 ms later (dB)
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.analysis import _kweight, lufs_momentary_max
from core.events import NoteEvent
from saxophones_calib import harmonics, hz, power_env_db, yin_track


def mono(y) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    return y[:, 0] if y.ndim == 2 else y


def pitch_track(y, pitch: float, t0: float, t1: float, min_w: float = 0.012):
    t, c, ap, pw = yin_track(mono(y)[:, None], hz(pitch), max(0.0, t0), t1, hop=0.005, search=120.0, min_w=min_w)
    if not len(c):
        return t, c
    ok = (ap < 0.35) & (pw > pw.max() * 0.01)
    return t[ok], c[ok]


def pitch_mean(y, pitch: float, t0: float, t1: float, min_w: float = 0.012) -> float:
    t, c, ap, pw = yin_track(mono(y)[:, None], hz(pitch), max(0.0, t0), t1, hop=0.005, search=120.0, min_w=min_w)
    if not len(c):
        return float("nan")
    ok = (ap < 0.35) & (pw > pw.max() * 0.01)
    if ok.sum() < 2:
        ok = pw > pw.max() * 0.01
    return float((c[ok] * pw[ok]).sum() / pw[ok].sum())


def vibrato(y, pitch: float, t0: float, t1: float) -> tuple[float, float, float]:
    """(depth: cents, sine amplitude; rate Hz; level modulation dB, sine amplitude) between t0 and t1."""
    t, c = pitch_track(y, pitch, t0, t1)
    if len(c) < 40:
        return 0.0, 0.0, 0.0
    g = np.arange(t[0], t[-1], 0.005)
    cg = np.interp(g, t, c)
    cg = cg - np.polyval(np.polyfit(g, cg, 1), g)
    w = np.hanning(len(cg))
    sp = np.abs(np.fft.rfft(cg * w, 8192)) / (w.sum() / 2)
    fq = np.fft.rfftfreq(8192, 0.005)
    band = (fq >= 3.0) & (fq <= 9.0)
    i = int(np.argmax(sp[band]))
    e = power_env_db(mono(y)[:, None], hop=0.005, win=0.03)[int(t0 / 0.005):int(t1 / 0.005)]
    am = 0.0
    if len(e) > 120:
        sos = signal.butter(2, [3.0, 9.0], "band", fs=200.0, output="sos")
        am = float(np.sqrt(2) * signal.sosfiltfilt(sos, e - e.mean()).std())
    return float(sp[band][i]), float(fq[band][i]), am


def hlevels(y, pitch: float, t0: float, t1: float, cents: float = 0.0) -> np.ndarray:
    seg = mono(y)[int(t0 * SR):int(t1 * SR)]
    return harmonics(seg, hz(pitch) * 2 ** (cents / 1200))[0][:, 0]


def hcentroid(y, pitch: float, t0: float, t1: float) -> float:
    lv = hlevels(y, pitch, t0, t1)
    pw = 10 ** (lv / 10)
    return float((hz(pitch) * np.arange(1, len(lv) + 1) * pw).sum() / pw.sum())


def upper_db(y, pitch: float, t0: float, t1: float, above: float = 1500.0) -> float:
    lv = hlevels(y, pitch, t0, t1)
    pw = 10 ** (lv / 10)
    f = hz(pitch) * np.arange(1, len(lv) + 1)
    return float(10 * np.log10(pw[f > above].sum() / pw.sum() + 1e-12))


def level(y, t0: float, t1: float) -> float:
    k = _kweight(np.asarray(y, dtype=np.float64)[int(t0 * SR):int(t1 * SR)])
    return float(-0.691 + 10 * np.log10((k ** 2).mean(axis=0).sum() + 1e-20))


def onset_time(y, t_note: float, steady_from: float = 0.5, steady_to: float = 1.5) -> float:
    e = power_env_db(mono(y)[:, None])
    st = float(np.median(e[int((t_note + steady_from) * 100):int((t_note + steady_to) * 100)]))
    k = np.nonzero(e[int(t_note * 100):] > st - 20)[0]
    return float(k[0] * 0.01) if len(k) else float("nan")


def run_level(inst, pitch: float, velocity: float, art: str, length: float, gate: float = 0.88, seconds: float = 1.7,
              seed: int = 1) -> float:
    """Momentary-max loudness (LUFS) of a run of repeated notes that fills the meter's window: notes of `length`
    seconds, onsets length / gate apart (music/perform/response.py measures runs this way)."""
    step = length / gate
    n = max(2, int(np.ceil(seconds / step)))
    ev = [NoteEvent(pitch, 0.1 + i * step, length, velocity, art) for i in range(n)]
    return float(lufs_momentary_max(inst.render(ev, seed=seed)))


def junction(y, t: float, p_old: float, p_new: float) -> dict:
    """A slur at time t: how far the level dips within +-30 ms of it below the tone's own troughs 50-150 ms before
    and after (RMS over 5 ms or two periods), and how much of the OLD pitch is left 60-120 ms after it against
    120-60 ms before it (narrow bands at those harmonics of the old note that a 60 ms window can tell from the
    new note's)."""
    m = mono(y)

    def rms(a, b):
        seg = m[int(a * SR):int(b * SR)]
        return 10 * np.log10(np.mean(seg ** 2) + 1e-20)
    w = max(0.005, 2.0 / hz(min(p_old, p_new)))

    def wmin(a, b):
        return min(rms(u - w / 2, u + w / 2) for u in np.arange(a, b + 1e-9, w / 2))
    ref = min(wmin(t - 0.15, t - 0.05), wmin(t + 0.05, t + 0.15))
    lo = wmin(t - 0.03, t + 0.03)
    f_old, f_new = hz(p_old), hz(p_new)
    ks = [k for k in range(1, 9) if min(abs(k * f_old - j * f_new) for j in range(1, 12)) >= 50.0 and k * f_old < 8000]

    def band_energy(a, b):
        seg = m[int(a * SR):int(b * SR)]
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 15)) ** 2
        fq = np.fft.rfftfreq(1 << 15, 1 / SR)
        e = 0.0
        for k in ks:
            e += sp[(fq > k * f_old - 12.0) & (fq < k * f_old + 12.0)].sum()
        return 10 * np.log10(e + 1e-20)
    residue = band_energy(t + 0.06, t + 0.12) - band_energy(t - 0.12, t - 0.06) if ks else float("nan")
    return {"dip_db": float(ref - lo), "old_residue_db": float(residue)}
