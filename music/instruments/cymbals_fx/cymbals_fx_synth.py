"""Procedural layers of the fx instrument (our own code, no samples):

  riser(D, v, rng)        filtered-noise sweep + a Shepard-style rise built ONLY on D and A partials (every
                          octave; the spectral centre climbs D3 -> D6 so the pitch rises while every partial
                          stays in key) + a tempo-synced tremolo (8ths -> 32nds at 96 BPM) whose crest lands on
                          the event end; peak exactly at D, then a short release
  downlifter(D, v, rng)   the mirror: falling low-pass noise, a falling D/A Shepard and a D5 -> D3 glide; ends at D
  sub_boom(v, rng)        pitch-dropping sine D2 -> D1 (energy 45..65 Hz), gently saturated
  noise_crack(v, rng)     short band-passed noise burst + air tail (the "crack" and "air" of an impact)
  iron_ring(v, rng)       the reliquary bell: modal partials on a D minor bell series (hum D3, prime D4,
                          tierce F4, quint A4, nominal D5, A5, D6, F6, A6), each with a slightly detuned twin
                          (iron shimmer), brighter with velocity
"""
from __future__ import annotations

import numpy as np

from core import SR, SEC_PER_BEAT
from core.dsp import butter, raised_cosine

from cymbals_fx_dsp import svf

D1, A1 = 36.7081, 55.0
D3, D4, F4, A4, D5, A5, D6, F6, A6 = 146.8324, 293.6648, 349.2282, 440.0, 587.3295, 880.0, 1174.659, 1396.913, 1760.0
SHEPARD = [D1 * 2 ** k for k in range(9)] + [A1 * 2 ** k for k in range(8)]
SHEPARD_W = [1.0] * 9 + [0.55] * 8


def _db(x):
    return 10 ** (np.asarray(x) / 20.0)


def shepard(n: int, centre_log2: np.ndarray, rng, sigma: float = 0.75, detune_cents: float = 2.5) -> np.ndarray:
    """Stereo sum of the fixed D/A partials weighted by a Gaussian (in octaves) around centre_log2(t).
    Left and right voices are detuned -/+ detune_cents (a slow, in-tune chorus)."""
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    for f, w in zip(SHEPARD, SHEPARD_W):
        if f > 0.42 * SR:
            continue
        a = w * np.exp(-0.5 * ((np.log2(f) - centre_log2) / sigma) ** 2)
        if a.max() < 1e-3:
            continue
        ph = rng.uniform(0, 2 * np.pi, 2)
        for c, s in enumerate((-1.0, 1.0)):
            fc = f * 2 ** (s * detune_cents / 1200.0)
            out[:, c] += a * np.sin(2 * np.pi * fc * t + ph[c])
    return out


def _aligned_phase(rate_hz: np.ndarray, d_n: int) -> np.ndarray:
    ph = 2 * np.pi * np.cumsum(rate_hz) / SR
    return ph - ph[min(d_n, len(ph) - 1)]          # cos(phase) = 1 exactly at the event end


def riser(D: float, v: float, rng, release: float = 0.9) -> np.ndarray:
    d_n = int(round(D * SR))
    n = d_n + int(release * SR)
    t = np.arange(n) / SR
    x = np.clip(t / D, 0.0, 1.0)
    bright = 0.55 + 0.45 * (v / 127.0)
    # noise: resonant band-pass sweeping up, plus air above it
    w = rng.standard_normal((n, 2))
    fc = 220.0 * ((9500.0 * bright) / 220.0) ** (x ** 1.5)
    q = 0.8 + 1.6 * x ** 2
    noise = np.stack([svf(w[:, c], fc, q, "band") for c in range(2)], axis=1)
    air = np.stack([svf(w[:, c], np.minimum(fc * 1.6, 15000.0), 0.7, "high") for c in range(2)], axis=1)
    noise = noise + 0.35 * air * x[:, None] ** 2
    noise_env = _db(-40.0 * (1.0 - x ** 1.6))
    # tonal: Shepard rise on D and A
    centre = np.log2(D3) + 3.0 * x ** 1.3
    ton = shepard(n, centre, rng)
    rate = (2.0 / SEC_PER_BEAT) * 4.0 ** (x ** 1.3)          # 8th notes -> 32nd notes at 96 BPM
    depth = 0.10 + 0.55 * x ** 1.5
    am = 1.0 - depth * (1.0 - np.cos(_aligned_phase(rate, d_n))) / 2.0
    ton_env = _db(-34.0 * (1.0 - x ** 1.4)) * am
    # release after D: fast, continuous (no step)
    r = np.ones(n)
    tr = t[d_n:] - D
    rn, rt = np.exp(-tr / 0.03), np.exp(-tr / 0.08)
    noise_env = noise_env * np.concatenate([r[:d_n], rn])
    ton_env = ton_env * np.concatenate([r[:d_n], rt])
    y = 0.9 * noise * noise_env[:, None] + 0.16 * ton * ton_env[:, None]
    fin = min(n, int(0.02 * SR))
    y[:fin] *= raised_cosine(fin, True)[:, None]
    tail = int(0.03 * SR)
    y[-tail:] *= raised_cosine(tail, False)[:, None]
    return y


def downlifter(D: float, v: float, rng) -> np.ndarray:
    d_n = int(round(D * SR))
    n = d_n + int(0.01 * SR)
    t = np.arange(n) / SR
    x = np.clip(t / D, 0.0, 1.0)
    bright = 0.55 + 0.45 * (v / 127.0)
    w = rng.standard_normal((n, 2))
    fc = (9000.0 * bright) * (110.0 / (9000.0 * bright)) ** (x ** 0.7)
    q = 0.9 + 0.9 * (1.0 - x)
    noise = np.stack([svf(w[:, c], fc, q, "low") for c in range(2)], axis=1)
    centre = np.log2(D6) - 3.0 * x ** 0.8
    ton = shepard(n, centre, rng)
    fg = D5 * 4.0 ** (-(x ** 0.85))                           # D5 -> D3 glide
    ph = 2 * np.pi * np.cumsum(fg) / SR + rng.uniform(0, 2 * np.pi)
    glide = np.sin(ph) + 0.3 * np.sin(2 * ph)
    env = _db(-30.0 * x ** 1.4)
    a = int(min(0.012, 0.1 * D) * SR)
    env[:a] *= raised_cosine(a, True)
    f = int(0.12 * d_n)
    env[d_n - f: d_n] *= raised_cosine(f, False)
    env[d_n:] = 0.0
    y = noise * 0.9 + 0.11 * ton + 0.03 * glide[:, None] * np.array([0.9, 1.0])
    return y * env[:, None]


def sub_boom(v: float, rng, length: float = 3.0) -> np.ndarray:
    n = int(length * SR)
    t = np.arange(n) / SR
    f = D1 + (2 * D1 - D1) * np.exp(-t / 0.30)               # D2 -> D1
    ph = 2 * np.pi * np.cumsum(f) / SR
    a = np.exp(-t / (0.5 + 0.25 * v / 127.0))
    k = int(0.003 * SR)
    a[:k] *= raised_cosine(k, True)
    tf = t >= length - 1.0
    a[tf] *= raised_cosine(int(tf.sum()), False)
    drive = 1.2 + 0.8 * v / 127.0
    s = np.tanh(drive * np.sin(ph) * a) / np.tanh(drive)
    return s


def noise_crack(v: float, rng, length: float = 1.5) -> np.ndarray:
    n = int(length * SR)
    t = np.arange(n) / SR
    w = rng.standard_normal((n, 2))
    lp = 3000.0 + 9000.0 * (v / 127.0) ** 1.5
    crack = butter(butter(w, "high", 700.0, 2), "low", lp, 2) * np.exp(-t / 0.045)[:, None]
    air = butter(w[::-1].copy(), "high", 2500.0, 2) * (0.16 * np.exp(-t / 0.35))[:, None]
    y = crack + air
    k = int(0.0008 * SR)
    y[:k] *= raised_cosine(k, True)[:, None]
    tf = int(0.3 * SR)
    y[-tf:] *= raised_cosine(tf, False)[:, None]
    return y


IRON_MODES = [  # (Hz, amplitude, T60 s): a minor-third bell series on D
    (D3, 0.50, 4.6), (D4, 1.00, 3.6), (F4, 0.34, 2.6), (A4, 0.42, 2.8), (D5, 0.55, 2.0),
    (A5, 0.22, 1.3), (D6, 0.30, 1.0), (F6, 0.10, 0.7), (A6, 0.08, 0.5),
]


def iron_ring(v: float, rng, length: float = 5.5) -> np.ndarray:
    n = int(length * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    vb = v / 127.0
    for f, a, t60 in IRON_MODES:
        amp = a * rng.uniform(0.85, 1.15)
        if f > D4:
            amp *= vb ** (0.7 * np.log2(f / D4))                 # harder strokes excite the upper modes
        dec = np.exp(-6.9078 * t / t60)
        att = np.ones(n)
        k = int((0.0015 if f < 1000 else 0.0006) * SR)
        att[:k] = raised_cosine(k, True)
        ph0 = rng.uniform(0, 2 * np.pi)                           # the mode itself: same phase in both channels (mono-safe)
        main = np.sin(2 * np.pi * f * t + ph0)
        for c in range(2):                                        # the twin mode, 5..12 cents sharp, differs per side:
            dt = rng.uniform(5.0, 12.0) / 1200.0                  # slow beating = iron shimmer + width
            out[:, c] += amp * dec * att * (main + 0.22 * np.sin(2 * np.pi * f * 2 ** dt * t + rng.uniform(0, 2 * np.pi)))
    tf = int(0.5 * SR)
    out[-tf:] *= raised_cosine(tf, False)[:, None]
    return out
