"""Measurements of the organ_extra folder (used by test_organ_extra.py, make_audition.py and the calibration).

  partial_floor(y, freqs, ...)   the aliasing measure of the synth folder (strongest spectral component that is
                                 NOT one of the expected partials, dB re the strongest partial; Kaiser window with
                                 side lobes far below -140 dB), with the expected partials given as a list: a
                                 tonewheel organ's partials are wheels, not harmonics of the key
  naive_gate / naive_delay       two deliberately wrong signals (a hard-gated sine, a delay line read with linear
                                 interpolation): what the measure must be able to see
  inst_freq_cents(y, f)          pitch of one partial over time (Hilbert), cents from f
  mean_pitch_cents(y, f, ...)    mean pitch of one partial between two instants (its phase advance / time): exact
                                 through any vibrato when the window is a whole number of its turns
  mod_rate(sig, sr)              the rate at which a slow signal wobbles (spectral peak 0.2 .. 15 Hz)
  band_env(y, f)                 level of one partial over time
  mono_compat(y)                 what the mono fold-down loses
  hf_share_db(y, f_split)        energy above f_split re all of it (how band-limited a click is)
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_integrated


def _spectrum(x: np.ndarray, beta: float = 20.0, pad: int = 4):
    w = np.kaiser(len(x), beta)
    nfft = 1 << int(np.ceil(np.log2(len(x) * pad)))
    S = np.abs(np.fft.rfft((x - x.mean()) * w, nfft))
    return np.fft.rfftfreq(nfft, 1.0 / SR), S


def partial_floor(y: np.ndarray, freqs, t0: float, t1: float, guard_hz: float = 0.0, guard_rel: float = 0.0,
                  fmin: float = 25.0, beta: float = 20.0) -> dict:
    """Strongest component of y[t0:t1] that is not within (main lobe + guard_hz + guard_rel * f) of any expected
    partial frequency, relative to the strongest spectral peak, worst of L and R. With guard 0 this is the synth
    folder's alias_floor for a known list of partials; a guard lets modulation side bands (vibrato, the rotary
    speaker's Doppler) count as part of their partial."""
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    seg = y[int(t0 * SR):int(t1 * SR)]
    lobe = 7.0 * SR / len(seg)                    # Kaiser(20) main-lobe half width, Hz (with margin)
    worst = {"floor_db": -400.0, "at_hz": 0.0}
    fr = np.asarray(sorted(freqs), dtype=float)
    for ch in range(seg.shape[1]):
        f, S = _spectrum(seg[:, ch], beta)
        mask = (f < fmin) | (f > SR / 2 - 50)
        for q in fr:
            mask |= np.abs(f - q) < (lobe + guard_hz + guard_rel * q)
        resid = np.where(mask, 0.0, S)
        i = int(np.argmax(resid))
        db = float(20 * np.log10(max(resid[i], 1e-300) / S.max()))
        if db > worst["floor_db"]:
            worst = {"floor_db": db, "at_hz": float(f[i])}
    return worst


def naive_gate(f0: float, secs: float = 1.0, period: float = 0.0131) -> np.ndarray:
    """A sine switched on and off by a hard (not band-limited) gate every `period` s: what a key click without
    band-limiting looks like to hf_share_db and partial_floor."""
    n = int(secs * SR)
    t = np.arange(n) / SR
    g = ((t / period) % 1.0 < 0.5).astype(np.float64)
    x = 0.2 * np.sin(2 * np.pi * f0 * t) * g
    return np.stack([x, x], axis=1)


def naive_delay(x: np.ndarray, rate_hz: float, swing: float) -> np.ndarray:
    """x read through a delay that swings 0..`swing` samples at rate_hz, with LINEAR interpolation: the cheap way
    to build a rotary speaker, and it leaves interpolation images."""
    n = len(x)
    pos = np.arange(n) - 0.5 * swing * (1.0 - np.cos(2 * np.pi * rate_hz * np.arange(n) / SR))
    i = np.clip(np.floor(pos).astype(np.int64), 0, n - 2)
    fr = pos - i
    y = x[i] * (1 - fr) + x[i + 1] * fr
    return np.stack([y, y], axis=1)


def _band(m: np.ndarray, f: float, half: float) -> np.ndarray:
    sos = signal.butter(4, [max(10.0, f - half), min(SR / 2 - 100.0, f + half)], "band", fs=SR, output="sos")
    return signal.sosfiltfilt(sos, m)


def inst_freq_cents(y: np.ndarray, f: float, half: float | None = None, smooth: float = 0.004) -> np.ndarray:
    """Pitch of the partial at f over time (one channel or mono), in cents from f, per sample."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    b = _band(m, f, half or 0.12 * f)
    ph = np.unwrap(np.angle(signal.hilbert(b)))
    fi = np.diff(ph) * SR / (2 * np.pi)
    k = max(1, int(smooth * SR))
    fi = np.convolve(fi, np.ones(k) / k, mode="same")
    return 1200.0 * np.log2(np.maximum(fi, 1.0) / f)


def mean_pitch_cents(y: np.ndarray, f: float, t0: float, t1: float, half: float | None = None) -> float:
    """Mean frequency of the partial near f between t0 and t1 (phase advance of its analytic signal divided by
    the time), in cents from f. A spectral peak cannot do this for a tone under the rotary speaker: its Doppler
    turns the partial into side bands (modulation index 7 at any rotor speed), and the carrier nearly vanishes."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    ph = np.unwrap(np.angle(signal.hilbert(_band(m, f, half or 0.12 * f))))
    i0, i1 = int(t0 * SR), int(t1 * SR)
    fm = (ph[i1] - ph[i0]) / (2 * np.pi * (i1 - i0) / SR)
    return float(1200.0 * np.log2(fm / f))


def band_env(y: np.ndarray, f: float, half: float | None = None, smooth: float = 0.004) -> np.ndarray:
    """Amplitude of the partial at f over time, linear, per sample."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    a = np.abs(signal.hilbert(_band(m, f, half or 0.12 * f)))
    k = max(1, int(smooth * SR))
    return np.convolve(a, np.ones(k) / k, mode="same")


def mod_rate(sig: np.ndarray, sr: float = SR, lo: float = 0.2, hi: float = 15.0) -> float:
    """Rate (Hz) of the strongest wobble of a slow signal between lo and hi (Hann window, zero-padded FFT,
    parabolic interpolation)."""
    x = np.asarray(sig, dtype=np.float64)
    x = signal.detrend(x - x.mean())
    n = 1 << int(np.ceil(np.log2(len(x) * 8)))
    S = np.abs(np.fft.rfft(x * np.hanning(len(x)), n))
    f = np.fft.rfftfreq(n, 1.0 / sr)
    sel = np.nonzero((f >= lo) & (f <= hi))[0]
    i = sel[int(np.argmax(S[sel]))]
    a, b, c = S[i - 1], S[i], S[i + 1]
    den = a - 2 * b + c
    d = 0.5 * (a - c) / den if den != 0 else 0.0
    return float((i + d) * sr / n)


def hf_share_db(y: np.ndarray, f_split: float, t0: float = 0.0, t1: float | None = None) -> float:
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    m = m[int(t0 * SR): None if t1 is None else int(t1 * SR)]
    f, p = signal.periodogram(m * np.kaiser(len(m), 20.0), SR)
    return float(10 * np.log10(p[f >= f_split].sum() / (p.sum() + 1e-300) + 1e-300))


def mono_compat(y: np.ndarray) -> dict:
    """Stereo loudness against the mono fold-down (L+R)/2 on both channels, overall and per octave band
    (63 Hz .. 8 kHz). A positive drop is what summing to mono loses. corr = L/R correlation coefficient."""
    y = np.asarray(y, dtype=np.float64)
    m = 0.5 * (y[:, 0] + y[:, 1])
    mono = np.stack([m, m], axis=1)
    drop = lufs_integrated(y) - lufs_integrated(mono)
    bands = {}
    for fc in (63, 125, 250, 500, 1000, 2000, 4000, 8000):
        sos = signal.butter(3, [fc / np.sqrt(2), min(fc * np.sqrt(2), SR / 2 * 0.95)], "band", fs=SR, output="sos")
        es = np.sum(signal.sosfilt(sos, y, axis=0) ** 2)
        em = 2 * np.sum(signal.sosfilt(sos, m) ** 2)
        if es > 1e-9 * np.sum(y ** 2):
            bands[fc] = float(10 * np.log10(es / max(em, 1e-30)))
    corr = float(np.corrcoef(y[:, 0], y[:, 1])[0, 1])
    return {"drop_db": float(drop), "band_drop_db": bands, "worst_band_drop_db": max(bands.values()) if bands else 0.0,
            "corr": corr}
