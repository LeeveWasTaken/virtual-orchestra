"""The 32' extension of the pedal (`params.sub32`, off by default): a procedural stopped pipe an octave under the 16'.

There is no 32' rank in the recordings. A real Subbass/Bourdon 32' is a stopped wooden pipe: almost a sine (its
3rd harmonic ~24 dB down, the even ones absent), slow to speak (~0.3 s for the big pipes) and more felt than heard.
This is that, and only that:
  * fundamental f32 = f(16') / 2 plus the 3rd harmonic at -24 dB; exact equal temperament; MONO (identical
    channels), so the mixer's "mono below 100 Hz" rule holds by construction
  * speech: 1 - exp(-t / 0.12 s) with a 60 ms raised-cosine start; release: exponential, T60 1.6 s from the key-up
    (the church's low-frequency decay, measured on the 16' releases: 1.5-2.0 s)
  * where the true 32' fundamental would be infrasonic (pedal below about F1: C1 -> 16.4 Hz) it fades over to a
    RESULTANT 32' (what organ builders do for the lowest octave of a 32': the 16' plus a quint 10 2/3' at 3 x f32,
    whose difference tone the ear hears as the 32' pitch): weight of the true fundamental
    clip((f32 - 20) / 7, 0, 1), the quint takes the rest. High-passed at 22 Hz (4th order) either way.
  * level: `level` (0..1) x SUB_PEAK at the pre-swell stage; the swell (velocity x expr) then scales it like the
    rest of the note (the low-pass of the swell is far above it).
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.dsp import raised_cosine
from core.theory import midi_to_hz

SUB_PEAK = 0.06            # sine peak at level 1, before the swell (vel 96 -> about -29 dBFS peak)
THIRD_DB = -24.0
RESULTANT_QUINT = 0.5      # quint (10 2/3') amplitude re SUB_PEAK when the 32' is fully resultant
TRUE_FROM_HZ, TRUE_SPAN_HZ = 20.0, 7.0
SPEECH_TAU = 0.12
RELEASE_T60 = 1.6
HP_HZ = 22.0


def sub32(inst, e, gate: float, n: int, z: dict, level: float) -> np.ndarray:
    pitch = e.pitch + float(e.params.get("detune", 0.0)) / 100.0
    f = midi_to_hz(pitch) / 2.0
    t = np.arange(n) / SR
    w_true = float(np.clip((f - TRUE_FROM_HZ) / TRUE_SPAN_HZ, 0.0, 1.0))
    a3 = 10 ** (THIRD_DB / 20) + (1.0 - w_true) * RESULTANT_QUINT
    tone = w_true * np.sin(2 * np.pi * f * t) + a3 * np.sin(2 * np.pi * 3 * f * t)
    env = 1.0 - np.exp(-t / SPEECH_TAU)
    k = min(n, int(0.06 * SR))
    env[:k] *= raised_cosine(k, True)
    g = int(gate * SR)
    if g < n:
        env[g:] = env[g] * np.exp(-6.907755 * (t[g:] - t[g]) / RELEASE_T60)
    y = tone * env * SUB_PEAK * float(np.clip(level, 0.0, 1.0))
    sos = signal.butter(4, HP_HZ, "high", fs=SR, output="sos")
    y = signal.sosfilt(sos, y)
    # the buffer ends with the note's own release: fade the last 0.1 s so it lands on silence
    f_out = min(n, int(0.1 * SR))
    y[n - f_out:] *= raised_cosine(f_out, False)
    return np.stack([y, y], axis=1)
