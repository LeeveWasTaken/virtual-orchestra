"""Music box: procedural (our own code). A steel comb tine (a clamped-free cantilever) plucked by a pin on a
turning cylinder, the comb screwed to a small wooden box.

Model per note:
  * cantilever modes 1 : 6.27 : 17.55; the bass tines carry lead tip-weights, which pushes their second mode
    up (to ~8.5 x at C5); each tine has a fixed, slightly different character (bar_rng): decay, level,
    mode tuning, beat rate - an old, slightly imperfect trinket, but every fundamental is exactly in tune
  * nonlinear radiation through the comb base adds weak 2nd/3rd harmonics that die faster than the fundamental
  * the pluck: the pin lifts the tine and lets go (displacement release: modes start at maximum), with a
    tiny bright tick and, ~8 ms earlier, a faint scrape of the pin sliding along the tine
  * re-plucking a tine that still rings: its damper wire touches it 12 ms before the pin arrives
  * the cylinder is not perfect: onsets wander by ~1.5 ms (sd, clipped at +-4 ms)
  * the box: high-pass at 300 Hz and two broad body resonances (~0.8 and ~2.3 kHz) on the output
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.dsp import eq, mix_into
from core.events import NoteEvent
from core.instrument import Instrument
from core.theory import midi_to_hz

from bells_common import (bar_rng, early_reflections, end_fade, hf_taper, interp_gain, load_calibration,
                          modal_bank, pan_gains, rise, safety_limiter, smooth_damp)

LOW, HIGH = 72, 108
BOX_EQ = [("highpass", 300.0, 0.7, 0.0), ("peak", 820.0, 1.0, 3.0), ("peak", 2300.0, 1.4, 2.0)]
# the box lid and the table top under it, as the two microphones hear them
TABLE_TAPS = {0: [(0.0007, 0.12), (0.0019, -0.09), (0.0036, 0.07)],
              1: [(0.0010, 0.11), (0.0024, 0.08), (0.0041, -0.06)]}


def level_db(d: float) -> float:
    return -20.0 * (1.0 - d) ** 1.5


def tine_t60(p: float) -> float:
    return 3.0 * 0.68 ** ((p - 72.0) / 12.0)


def musicbox_voice(p: float, vel: float, rng: np.random.Generator, gain_db: float = 0.0,
                   max_len: float | None = None, damp_at: float | None = None) -> np.ndarray:
    """One plucked tine, starting at index PRE (the scrape happens before the pluck). Returns (n, 2)."""
    f1 = midi_to_hz(p)
    tr = bar_rng("musicbox-tine", int(round(p * 100)))
    d = float(np.clip(vel / 127.0, 0.0, 1.0))
    t60_1 = tine_t60(p) * float(np.exp(tr.normal(0, 0.15)))
    load = 1.0 - np.clip((p - 72.0) / 18.0, 0.0, 1.0)            # lead weight on the bass tines
    r2 = 6.267 + 2.2 * load + tr.normal(0, 0.08)
    r3 = 17.55 + 4.0 * load + tr.normal(0, 0.2)
    beat = (0.25 + 0.6 * tr.random()) * (1.0 if tr.random() < 0.5 else -1.0)
    ratios = np.array([1.0, 1.0 + beat / f1, 2.0, 3.0, r2, r3])
    base_db = np.array([0.0, -20.0 + tr.normal(0, 2.0), -9.0 + tr.normal(0, 1.5), -18.0 + tr.normal(0, 2.0),
                        -8.0 + tr.normal(0, 1.5), -20.0])
    t60s = np.array([t60_1, 0.8 * t60_1, 0.6 * t60_1, 0.4 * t60_1, min(0.45, t60_1 * 0.22), 0.1])
    freqs = f1 * ratios
    # pluck sharpness: a quicker release (higher velocity) excites the upper modes more
    sharp = np.array([0.0, 0.0, 1.0, 1.0, 1.0, 1.0])
    amp_db = base_db - sharp * 18.0 * (1.0 - d) + np.where(sharp > 0, rng.normal(0, 0.8, len(freqs)), 0.0)
    amps = 10 ** (amp_db / 20.0) * hf_taper(freqs)
    a1 = 10 ** ((gain_db + level_db(d) + rng.normal(0, 0.35)) / 20.0)
    gl, gr = pan_gains(0.08 * np.clip((p - 90.0) / 18.0, -1, 1))
    # two microphones: each mode reaches them with its own level/phase (the fundamental and the octave stay
    # near-coherent so the mono sum keeps them); v1: +-0.5 dB, identical phases -> nearly mono (corr 0.996)
    jit = tr.normal(0, 1.0, len(freqs)) * np.array([0.6, 0.6, 1.5, 2.5, 2.5, 3.0])
    # displacement release: modes start near their maximum (cosine phase); the ramp below keeps it click-safe
    ph = np.pi / 2 + rng.normal(0, 0.15, len(freqs))
    ph_r = ph + tr.normal(0, 1.0, len(freqs)) * np.array([0.3, 0.3, 0.5, 0.9, 1.0, 1.2])
    pre = int(0.010 * SR)
    length = 1.7 * float(t60s.max()) + 0.03
    truncated = max_len is not None and max_len < length
    if truncated:
        length = max_len
    n = max(int(length * SR), 256)
    buf = np.zeros((pre + n, 2))
    buf[pre:] = modal_bank(n, freqs, a1 * amps * gl * 10 ** (jit / 20), a1 * amps * gr * 10 ** (-jit / 20), t60s, ph, ph_r)
    na = max(4, int(0.00012 * SR))
    buf[pre:pre + na] *= rise(na)[:, None]
    # the tick: pin slips off the tine tip (very short, bright)
    nt = int(0.004 * SR)
    tt = np.arange(nt) / SR
    tick = rng.standard_normal((nt, 2))
    tick[:, 1] = 0.8 * tick[:, 0] + 0.6 * tick[:, 1]
    tick = signal.sosfilt(signal.butter(2, [2500.0, 9000.0], "band", fs=SR, output="sos"), tick, axis=0)
    tick *= ((1 - np.exp(-tt / 0.00008)) * np.exp(-tt / 0.0006))[:, None]
    buf[pre:pre + nt] += tick * a1 * 10 ** ((-24.0 + 6 * d) / 20.0)
    # the scrape: the pin sliding along the tine before it lets go (faint, ~8 ms)
    ns = int(0.008 * SR)
    ts = np.arange(ns) / SR
    scrape = signal.sosfilt(signal.butter(2, [1500.0, 6000.0], "band", fs=SR, output="sos"), rng.standard_normal(ns))
    scrape *= np.sin(np.pi * ts / ts[-1]) ** 2
    buf[pre - ns:pre] += (scrape * a1 * 10 ** (-44.0 / 20.0))[:, None]
    if damp_at is not None:                    # the damper wire touches the tine before the next pluck
        g = pre + int(damp_at * SR)
        if g < len(buf):
            buf *= smooth_damp(len(buf), g, 0.05, onset=0.006)[:, None]
            buf = buf[: min(len(buf), g + int(0.08 * SR))]
    end_fade(buf, min(len(buf) // 3, int((0.6 if truncated else 0.03) * SR)))
    return buf


class MusicBox(Instrument):
    id = "music_box"
    name = "Music box (procedural: plucked steel comb in a wooden box)"
    family = "mallets"
    ranges = {"hit": (LOW, HIGH)}
    max_polyphony = 6
    tail = 3.5
    PRE = 0.010

    def __init__(self, calibrated: bool = True, jitter_ms: float = 1.5, **options):
        super().__init__(**options)
        self.calibrated = calibrated
        self.jitter_ms = jitter_ms
        self.last_gr_db = 0.0

    def pitch_gain_db(self, p: float) -> float:
        if not self.calibrated:
            return 0.0
        return interp_gain(load_calibration().get("music_box_gain_db", {}), p)

    def render_notes(self, notes: list[NoteEvent], n: int, rng: np.random.Generator) -> np.ndarray:
        out = np.zeros((n, 2), dtype=np.float64)
        jit = float(self.options.get("jitter_ms", self.jitter_ms)) / 1000.0
        starts = []
        for e in notes:
            dt = float(np.clip(rng.normal(0, jit), -2.7 * jit, 2.7 * jit)) if jit > 0 else 0.0
            starts.append(max(0.0, e.start + dt))
        for i, e in enumerate(notes):
            damp_at = None
            for j in range(i + 1, len(notes)):
                if starts[j] > starts[i] + 8.0:          # a tine never rings that long
                    break
                if abs(notes[j].pitch - e.pitch) < 0.01:
                    damp_at = max(0.002, starts[j] - starts[i] - 0.012)
                    break
            s0 = int(round(starts[i] * SR)) - int(self.PRE * SR)
            max_len = (n - (s0 + int(self.PRE * SR))) / SR
            y = musicbox_voice(float(e.pitch) + float(e.params.get("detune", 0.0)) / 100.0, float(e.velocity), rng,
                               self.pitch_gain_db(e.pitch), max_len, damp_at)
            if s0 < 0:                                     # a note at t = 0: no room for the scrape
                y = y[-s0:]
                s0 = 0
            mix_into(out, y, s0)
        out = early_reflections(eq(out, BOX_EQ), TABLE_TAPS)
        end_fade(out, int(0.02 * SR))
        if self.options.get("limiter", True):
            out, self.last_gr_db = safety_limiter(out)
        return out
