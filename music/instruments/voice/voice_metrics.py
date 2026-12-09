"""Measurements the voice tests and auditions share (all on rendered audio, (n, 2) at 48 kHz)."""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.analysis import click_score, loudness_curve
from core.theory import midi_to_hz
from voice_track import track, track_near


def pitch(y: np.ndarray, midi: float, t0: float, t1: float, semis: float = 3.5) -> dict:
    """Mean pitch between t0 and t1 in cents from `midi` (voice_track.track_near on the periodic, sounding frames),
    its standard deviation, and the vibrato: rate (Hz) and width (cents, the strongest sinusoid between 3.5 and
    9 Hz in the pitch curve)."""
    f0 = midi_to_hz(midi)
    a = max(0, int((t0 - 0.05) * SR))
    f, ap, rms, t = track_near(y[a:int((t1 + 0.05) * SR)].mean(axis=1).astype(np.float64), SR, f0, semis, 0.005)
    t = t + a / SR
    ok = (t >= t0) & (t <= t1) & (ap < 0.35) & (rms > rms.max(initial=1e-12) * 10 ** (-30 / 20))
    if ok.sum() < 3:
        return {"cents": float("nan"), "sd": float("nan"), "vib_hz": 0.0, "vib_cents": 0.0, "frames": int(ok.sum())}
    c = 1200 * np.log2(f[ok] / f0)
    out = {"cents": float(np.mean(c)), "sd": float(np.std(c)), "vib_hz": 0.0, "vib_cents": 0.0, "frames": int(ok.sum())}
    if len(c) >= 60:
        d = c - np.polyval(np.polyfit(np.arange(len(c)), c, 1), np.arange(len(c)))
        w = np.hanning(len(d))
        sp = np.abs(np.fft.rfft(d * w, 8192)) / (w.sum() / 2)
        fr = np.fft.rfftfreq(8192, 0.005)
        band = (fr >= 3.5) & (fr <= 9.0)
        k = int(np.argmax(sp * band))
        out["vib_hz"], out["vib_cents"] = float(fr[k]), float(sp[k])
    return out


def level(y: np.ndarray, t0: float, t1: float) -> float:
    """Mean loudness between t0 and t1 (K-weighted, both channels: what a loudness meter reads), LUFS."""
    tt, lk = loudness_curve(y, 0.1, 0.02)
    sel = (tt >= t0 + 0.05) & (tt <= t1 - 0.05)
    return float(10 * np.log10(np.mean(10 ** (lk[sel] / 10)))) if sel.any() else -120.0


def level_range(y: np.ndarray, t0: float, t1: float, win: float = 0.4) -> float:
    """Highest less lowest loudness of `win`-second windows between t0 and t1, dB."""
    tt, lk = loudness_curve(y, win, 0.05)
    sel = (tt >= t0 + win / 2) & (tt <= t1 - win / 2)
    return float(lk[sel].max() - lk[sel].min()) if sel.sum() > 1 else 0.0


def thirds(y: np.ndarray, t0: float, t1: float) -> np.ndarray:
    """Third-octave spectrum 200 Hz to 8 kHz of [t0, t1], dB, its mean taken out (a vowel's shape)."""
    m = y[int(t0 * SR):int(t1 * SR)].mean(axis=1)
    f, p = signal.welch(m, SR, nperseg=min(4096, len(m)))
    v = np.array([10 * np.log10(p[(f >= c * 2 ** (-1 / 6)) & (f < c * 2 ** (1 / 6))].sum() + 1e-20)
                  for c in (200 * 2 ** (k / 3) for k in range(17))])
    return v - v.mean()


def upper_db(y: np.ndarray, t0: float, t1: float, hz: float = 2000.0) -> float:
    """Energy above `hz` relative to all of it, dB: how bright."""
    m = y[int(t0 * SR):int(t1 * SR)].mean(axis=1)
    f, p = signal.welch(m, SR, nperseg=min(4096, len(m)))
    return float(10 * np.log10(p[f >= hz].sum() / (p.sum() + 1e-30) + 1e-20))


def junction(y: np.ndarray, t: float, before: float = 0.25, after: float = 0.35) -> dict:
    """A slur at time t: the worst click score from 120 ms before to 250 ms after, and how far the loudness
    (50 ms windows) falls under the quieter of the two notes around it."""
    tt, lk = loudness_curve(y, 0.05, 0.01)
    a = np.median(lk[(tt > t - before - 0.15) & (tt < t - before + 0.05)])
    b = np.median(lk[(tt > t + after) & (tt < t + after + 0.2)])
    sel = (tt > t - 0.15) & (tt < t + 0.30)
    return {"click": float(max(click_score(y, x) for x in np.arange(t - 0.12, t + 0.25, 0.01))),
            "dip": float(min(a, b) - lk[sel].min()), "bump": float(lk[sel].max() - max(a, b))}


def glide(y: np.ndarray, a: float, b: float, t: float) -> dict:
    """A slur from pitch a to pitch b near time t: when the pitch is halfway (seconds after t) and how long it
    takes from 10 % to 90 % of the way. The pitch is tracked over both notes at once (YIN's rule: the shortest
    period under the threshold, so that a note an octave above the other is not read as the lower one)."""
    lo, hi = midi_to_hz(min(a, b) - 3.0), midi_to_hz(max(a, b) + 3.0)
    f, ap, rms, tt = track(y[int((t - 0.2) * SR):int((t + 0.4) * SR)].mean(axis=1).astype(np.float64), SR, lo, hi,
                           hop=0.005, thresh=0.15)
    m = 69 + 12 * np.log2(np.maximum(f, 1e-6) / 440.0)
    m = signal.medfilt(m, 7)                          # single frames off the line are not the glide
    prog = (m - a) / (b - a)
    tt = tt + t - 0.2

    def first(x):
        i = np.nonzero(prog >= x)[0]
        return float(tt[i[0]]) if len(i) else float("nan")
    return {"mid": first(0.5) - t, "t10_90": first(0.9) - first(0.1)}
