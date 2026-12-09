"""Timpani-specific measurements shared by test_timpani.py and make_audition.py."""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.analysis import loudness_curve, measure_f0
from core.dsp import to_mono


def roll_texture(x: np.ndarray, t0: float, t1: float, sr: int = SR) -> dict:
    """Statistics of a steady roll between t0 and t1 (s):
      onsets_per_s   stroke onsets found in the 600-4000 Hz envelope (mallet contacts)
      hf_env_std_db  spread of the 2 ms HF envelope (smoothed at 60 Hz), dB: how 'grainy' the strokes are
      lf_env_std_db  spread of the 5 ms envelope below 400 Hz, dB: how much the drum's body pulses
      iv_cv          coefficient of variation of the inter-onset intervals (0 = machine-regular)
      slow_std_db    spread of the 1 s loudness (hop 0.25 s), dB: level drift / loop pulsing
      mod_peak_db    largest peak of the 0.2..6 Hz modulation spectrum of the 50 ms envelope above its median
                     (a periodic pulse - e.g. a loop seam or a regular accent pattern - shows up here)"""
    m = to_mono(np.asarray(x, dtype=np.float64))[int(t0 * sr):int(t1 * sr)]
    h = signal.sosfilt(signal.butter(4, [600, 4000], "band", fs=sr, output="sos"), m)
    w = int(0.002 * sr)
    n = len(h) // w
    env = np.sqrt((h[: n * w].reshape(n, w) ** 2).mean(1) + 1e-20)
    envs = signal.sosfiltfilt(signal.butter(2, 60, fs=500, output="sos"), env)
    envs = np.maximum(envs, 1e-12)
    pk, _ = signal.find_peaks(envs, distance=int(0.03 / 0.002), prominence=0.3 * np.std(envs))
    iv = np.diff(pk) * 0.002
    lo = signal.sosfilt(signal.butter(2, 400, fs=sr, output="sos"), m)
    w2 = int(0.005 * sr)
    n2 = len(lo) // w2
    le = 20 * np.log10(np.sqrt((lo[: n2 * w2].reshape(n2, w2) ** 2).mean(1)) + 1e-12)
    _, st = loudness_curve(m, 1.0, 0.25, sr)
    w3 = int(0.05 * sr)
    n3 = len(m) // w3
    e3 = np.sqrt((m[: n3 * w3].reshape(n3, w3) ** 2).mean(1))
    e3 = e3 / (e3.mean() + 1e-20) - 1
    S = np.abs(np.fft.rfft(e3 * np.hanning(len(e3)), 4096))
    fr = np.fft.rfftfreq(4096, 0.05)
    band = (fr >= 0.2) & (fr <= 6.0)
    Sdb = 20 * np.log10(S[band] + 1e-12)
    return {"onsets_per_s": float(len(pk) / (t1 - t0)),
            "hf_env_std_db": float(np.std(20 * np.log10(envs))),
            "lf_env_std_db": float(np.std(le)),
            "iv_cv": float(np.std(iv) / np.mean(iv)) if len(iv) > 2 else float("nan"),
            "slow_std_db": float(np.std(st)),
            "mod_peak_db": float(Sdb.max() - np.median(Sdb))}


def ringout_pitch(x: np.ndarray, t_end: float, expected_hz: float, sr: int = SR) -> dict:
    """Pitch of the drum as it rings on after a roll stops: measure_f0 on [t_end + 0.03, t_end + 0.6] s."""
    return measure_f0(x, expected_hz, t0=t_end + 0.03, t1=t_end + 0.6, sr=sr)


def principal_track(x: np.ndarray, f1: float, times=(0.05, 0.15, 0.3, 0.5, 0.8, 1.2), win: float = 0.4,
                    sr: int = SR) -> list[float]:
    """Frequency of the strongest line within +-4 % of f1 in 0.4 s windows starting at `times`, in cents re f1
    (shows the downward pitch glide of loud strokes)."""
    m = to_mono(np.asarray(x, dtype=np.float64))
    out = []
    for t in times:
        seg = m[int(t * sr):int((t + win) * sr)]
        if len(seg) < 256:
            out.append(float("nan"))
            continue
        S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 19))
        f = np.fft.rfftfreq(1 << 19, 1 / sr)
        i0, i1 = np.searchsorted(f, f1 * 0.96), np.searchsorted(f, f1 * 1.04)
        i = i0 + int(np.argmax(S[i0:i1]))
        out.append(float(1200 * np.log2(f[i] / f1)))
    return out
