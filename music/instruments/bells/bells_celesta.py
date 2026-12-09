"""Celesta: procedural (our own code). A felt hammer strikes a steel bar that sits over a tuned wooden
resonator box; a felt damper falls on the bar when the key is released.

Model per note (all deterministic for a given (notes, seed)):
  * modes of a free-free steel bar: 1 : ~2.9 : ~5.5 : ~8.9 : ~13.3 plus one weak torsional mode (~3.9); each
    bar gets its own fixed small deviations (bar_rng), so the instrument has a character, not a formula
  * the resonator: the bar and its box form two coupled modes near f1 (a slow, gentle beat 0.3-1.2 Hz) and
    the box radiates the fundamental strongly, so the fundamental dominates
  * felt hammer: contact time shortens and the felt stiffens with velocity -> upper modes rise with
    velocity (timbre, not only level); a short band-limited contact noise and a soft action thump
  * decay: fundamental T60 ~3.4 s at C4 down to ~0.9 s at C8; upper modes decay much faster
  * damper: at note-off the damper settles (rate fades in over 12 ms) and the bar dies within ~0.25-0.45 s
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.dsp import mix_into
from core.events import NoteEvent
from core.instrument import Instrument
from core.theory import midi_to_hz

from bells_common import (LN1000, bar_rng, early_reflections, end_fade, hf_taper, interp_gain,
                          load_calibration, modal_bank, pan_gains, rise, safety_limiter, smooth_damp)

LOW, HIGH = 60, 108
NOISE_DB = -30.0      # felt contact noise re the fundamental (at d = 0; +8 dB at d = 1)
THUMP_DB = -38.0      # action "tock" (wooden key/hammer mechanism) re the fundamental (at d = 0; +8 dB at d = 1)
THUMP_HZ = 165.0      # its body: ~165 Hz + ~400 Hz, 4-8 ms (v1/v2: 95 + 230 Hz, 8-18 ms -> a low wash in the hall)
STEREO_UPPER_DB = 3.0     # sd of the left/right level difference of the upper modes (v1/v2: 0.8)
STEREO_UPPER_RAD = 1.2    # sd of their left/right phase difference (v1/v2: uniform +-0.5)
BOX_Q = 16.0              # resonator box quality factor: build-up tau = Q / (pi f) (19 ms at C4, 1.2 ms at C8)
BLOOM_RES = 0.65          # share of the fundamental radiated by the box (the rest: the bar directly)
FUND_DB = 0.8             # the same for the fundamental (kept smaller: the mono sum must keep it;
FUND_RAD = 0.35           #  0.35 rad sd costs the mono sum ~0.13 dB)
# the cabinet and the floor under it: a few early reflections, different for each microphone
# (gains kept low: in-phase reflections raise the crest of chords; v3 first try at 1.67x these added 0.75 dB)
CASE_TAPS = {0: [(0.0011, 0.13), (0.0029, -0.10), (0.0047, 0.08), (0.0071, 0.06)],
             1: [(0.0016, 0.12), (0.0034, 0.09), (0.0058, -0.07), (0.0083, 0.05)]}

# bar mode table: name, nominal ratio, per-bar ratio spread (sd), base level dB (hard strike), T60 exponent
_MODES = [
    ("m2", 2.88, 0.030, -7.0),
    ("tors", 3.90, 0.150, -23.0),
    ("m3", 5.55, 0.060, -15.0),
    ("m4", 8.90, 0.100, -22.0),
    ("m5", 13.30, 0.150, -30.0),
]


def level_db(d: float) -> float:
    """Velocity -> level. Felt compresses at high force: most of the extra energy of a hard strike goes into
    the upper modes (brightness), so the level curve flattens at the top."""
    return -25.0 * (1.0 - d) ** 1.9


def fundamental_t60(p: float) -> float:
    return 3.4 * 0.72 ** ((p - 60.0) / 12.0)


def damper_t60(p: float) -> float:
    return 0.42 * 0.86 ** ((p - 60.0) / 12.0)


def celesta_voice(p: float, vel: float, gate: float | None, rng: np.random.Generator, gain_db: float = 0.0,
                  brightness: float = 0.0, max_len: float | None = None) -> np.ndarray:
    """One struck bar. gate = seconds until the damper falls (None = let ring). Returns (n, 2) float64."""
    f1 = midi_to_hz(p)
    octv = (p - 60.0) / 12.0
    br = bar_rng("celesta-bar", int(round(p * 100)))
    d = float(np.clip(vel / 127.0, 0.0, 1.0))

    # --- the bar's fixed character
    t60_1 = fundamental_t60(p) * float(np.exp(br.normal(0, 0.06)))
    beat_hz = (0.3 + 0.9 * np.clip(octv / 4.0, 0, 1)) * float(np.exp(br.normal(0, 0.2)))
    partner_db = -14.0 + br.normal(0, 1.5)
    ratios = [1.0, 1.0 + beat_hz / f1, 2.0]
    base_db = [0.0, partner_db, -34.0 + 14.0 * d]       # 2nd harmonic: nonlinear, grows with amplitude
    t60s = [t60_1, 0.75 * t60_1, 0.5 * t60_1]
    upper = [False, False, False]
    for (_, r0, sd, lv) in _MODES:
        r = r0 + br.normal(0, sd)
        ratios.append(r)
        base_db.append(lv + br.normal(0, 1.0))
        t60s.append(t60_1 * r ** -0.9 * float(np.exp(br.normal(0, 0.1))))
        upper.append(True)
    ratios = np.array(ratios)
    freqs = f1 * ratios
    base_db = np.array(base_db)
    t60s = np.array(t60s)
    upper = np.array(upper)

    # --- this strike: hammer hardness, strike-position variation (round-robin-like, from the seed rng)
    hard = float(np.exp(rng.normal(0, 0.05))) * 2.0 ** (0.6 * brightness)
    fc = 600.0 * 2.0 ** (3.6 * d) * hard
    hammer = 1.0 / np.sqrt(1.0 + (freqs / fc) ** 4)
    hammer = hammer / hammer[0]
    tilt = ratios ** (-1.2 * (1.0 - d))
    strike_var = np.where(upper, rng.normal(0, 1.2, len(freqs)), 0.0)
    amp_db = base_db + strike_var + 20 * np.log10(hammer * tilt + 1e-12)
    amps = 10 ** (amp_db / 20.0) * hf_taper(freqs)
    a1 = 10 ** ((gain_db + level_db(d) + rng.normal(0, 0.3)) / 20.0)

    # stereo: bars laid out low-left / high-right, mode-dependent radiation differences between the mics
    pl, pr = pan_gains(0.18 * np.clip((p - 84.0) / 24.0, -1, 1))
    # (each mode radiates with its own lobe pattern: the two microphones see different levels and phases;
    # the fundamental, radiated by the resonator mouth, stays nearly coherent so the mono sum keeps it)
    jit = np.where(upper, br.normal(0, STEREO_UPPER_DB, len(freqs)), br.normal(0, FUND_DB, len(freqs)))
    amp_l = a1 * amps * pl * 10 ** (jit / 20)
    amp_r = a1 * amps * pr * 10 ** (-jit / 20)
    ph_l = rng.uniform(0, 2 * np.pi, len(freqs))
    # strongest modes (fundamental pair, 2nd harmonic, m2) stay near-coherent so mono keeps the brightness
    rad = np.array([FUND_RAD, FUND_RAD, 0.5, 0.5] + [STEREO_UPPER_RAD] * (len(freqs) - 4))
    ph_r = ph_l + br.normal(0, 1.0, len(freqs)) * rad

    # --- resonator bloom: the box-radiated part of the fundamental (and of its coupled partner) builds up
    # as (1 - exp(-t / tau_b)) with tau_b = Q / (pi f); written modally as an extra mode of negative amplitude
    # at the same frequency and phase that decays at 1/T60 + 1/T60_b. The bar's direct sound starts at once.
    if BLOOM_RES > 0:
        tb60 = LN1000 * BOX_Q / (np.pi * freqs[:2])
        share = BLOOM_RES
        freqs = np.concatenate([freqs, freqs[:2]])
        amp_l = np.concatenate([amp_l, -share * amp_l[:2]])
        amp_r = np.concatenate([amp_r, -share * amp_r[:2]])
        ph_l = np.concatenate([ph_l, ph_l[:2]])
        ph_r = np.concatenate([ph_r, ph_r[:2]])
        t60s = np.concatenate([t60s, 1.0 / (1.0 / t60s[:2] + 1.0 / tb60)])

    # --- length: natural ring or damper
    natural = 1.7 * float(t60s.max()) + 0.05
    if gate is not None:
        tdamp = damper_t60(p)
        length = min(natural, gate + 1.6 * tdamp + 0.02)
    else:
        length = natural
    if max_len is not None:
        length = min(length, max_len)
    n = max(int(length * SR), 64)
    buf = modal_bank(n, freqs, amp_l, amp_r, t60s, ph_l, ph_r)

    # --- felt contact noise (very short, band-limited, brighter when harder) and the action thump
    nn = min(n, int(0.03 * SR))
    tt = np.arange(nn) / SR
    noise = rng.standard_normal((nn, 2))
    noise[:, 1] = 0.7 * noise[:, 0] + 0.714 * noise[:, 1]
    fcn = min(1800.0 * 2 ** (1.3 * d) * hard, 9000.0)
    sos = signal.butter(2, [fcn / 1.8, min(fcn * 1.8, 20000.0)], "band", fs=SR, output="sos")
    noise = signal.sosfilt(sos, noise, axis=0)
    nenv = (1 - np.exp(-tt / 0.0002)) * np.exp(-tt / (0.0012 + 0.0015 * (1 - d)))
    buf[:nn] += noise * nenv[:, None] * a1 * 10 ** ((NOISE_DB + 8 * d) / 20.0)
    ft = THUMP_HZ * float(np.exp(rng.normal(0, 0.08)))
    thump = (np.sin(2 * np.pi * ft * tt) * np.exp(-tt / 0.008) + 0.7 * np.sin(2 * np.pi * 2.4 * ft * tt + 1.0) * np.exp(-tt / 0.004))
    thump *= (1 - np.exp(-tt / 0.0008))
    buf[:nn] += thump[:, None] * a1 * 10 ** ((THUMP_DB + 8 * d) / 20.0)

    # --- hammer contact: soft attack ramp (longer for soft strokes)
    na = max(8, int((0.0006 + 0.0016 * (1 - d)) * SR))
    buf[:na] *= rise(na)[:, None]

    # --- damper
    if gate is not None:
        g = int(gate * SR)
        if g < n:
            buf *= smooth_damp(n, g, damper_t60(p))[:, None]
            # the damper felt landing + key return: a tiny, low "thud"
            m = min(n - g, int(0.04 * SR))
            t2 = np.arange(m) / SR
            thud = np.sin(2 * np.pi * 120.0 * t2) * np.exp(-t2 / 0.012) * (1 - np.exp(-t2 / 0.003))
            buf[g:g + m] += thud[:, None] * a1 * 10 ** (-50.0 / 20.0)
    end_fade(buf, min(n // 4, int(0.05 * SR)))
    return buf


class Celesta(Instrument):
    id = "celesta"
    name = "Celesta (procedural: felt-hammered steel bars over wooden resonators)"
    family = "keys"
    ranges = {"sustain": (LOW, HIGH), "staccato": (LOW, HIGH), "hit": (LOW, HIGH)}
    max_polyphony = 8
    tail = 3.5
    STACCATO_GATE = 0.14

    def __init__(self, calibrated: bool = True, **options):
        super().__init__(**options)
        self.calibrated = calibrated
        self.last_gr_db = 0.0          # gain reduction of the safety limiter in the last render (dB)

    def pitch_gain_db(self, p: float) -> float:
        if not self.calibrated:
            return 0.0
        return interp_gain(load_calibration().get("celesta_gain_db", {}), p)

    def render_notes(self, notes: list[NoteEvent], n: int, rng: np.random.Generator) -> np.ndarray:
        out = np.zeros((n, 2), dtype=np.float64)
        for i, e in enumerate(notes):
            pedal = e.articulation == "hit" or bool(e.params.get("pedal"))
            if pedal:
                gate = None
            else:
                gate = e.duration if e.articulation == "sustain" else min(e.duration, self.STACCATO_GATE)
                # the same key struck again: its damper touches the bar at the new stroke
                for f in notes[i + 1:]:
                    if f.start >= e.start + gate:
                        break
                    if abs(f.pitch - e.pitch) < 0.01:
                        gate = max(0.01, f.start - e.start)
                        break
            s0 = int(round(e.start * SR))
            max_len = (n - s0) / SR
            y = celesta_voice(float(e.pitch) + float(e.params.get("detune", 0.0)) / 100.0, float(e.velocity), gate,
                              rng, self.pitch_gain_db(e.pitch), float(e.params.get("brightness", 0.0)), max_len)
            if pedal and len(y) >= (n - s0) - 1:   # cut by the end of the buffer: fade gracefully
                end_fade(y, min(len(y) // 3, int(0.6 * SR)))
            mix_into(out, y, s0)
        out = early_reflections(out, CASE_TAPS)
        if self.options.get("limiter", True):
            out, self.last_gr_db = safety_limiter(out)
        return out
