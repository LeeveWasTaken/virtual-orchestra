"""Church bell: a large, low, tolling cathedral bell (strike notes D2-D4), modal synthesis of cast bronze.
Procedural, our own code. No recording of such a bell exists in the libraries.

THE BELL. A church bell's partials (ratios to the strike note; "true-harmonic" tuning, as modern founders
tune the five lowest partials):
    hum 0.5   prime 1.0   tierce 1.1892 (the MINOR THIRD: F over D - the mournful colour)   quint 1.4983
    nominal 2.0   then the inharmonic upper partials 2.52 (deciem) 2.67 (undeciem) 3.01 (superquint)
    3.32  4.07 (octave nominal)  4.55  5.10 ... up to ~16 x, and a cloud of short "clang" modes higher up.
  Each partial is a degenerate pair of modes (cos / sin of n x azimuth) that the bell's small asymmetries split
  by 0.1-2 Hz: the two components beat slowly (the bell's "warble"). The strike's azimuth relative to the mode
  axes sets the pair's amplitude ratio (cos(m phi) / sin(m phi), m = the partial's circumferential order), so the
  beat depth differs per partial and per stroke. The pair is placed so its power-weighted centre sits exactly on
  the partial's frequency (an unresolved measurement window sees the tuned frequency).
  Decays: the hum rings longest (T60 24 s at D3), prime 17 s, tierce 14 s, nominal 10 s, upper partials
  shorter and shorter (0.36 s at 16 x); everything scales with the bell's size (T60 ~ (f_ref / f)^0.55, at most
  30 s). The last 4 s before the end of the allowed time (duration + tail) fade smoothly (see end_fit).

PITCH (strike note). The perceived strike note of a church bell is a virtual pitch close to an octave below the
nominal; in a true-harmonic bell the prime is tuned to that same note. Here: prime = nominal / 2 = hum x 2 =
the equal-tempered strike note at A4 = 440 (exactly, by construction). Measured on renders: the prime
(core.analysis.measure_f0 at the strike note, unmodified battery) and the nominal (at 2 x the strike note).

THE STRIKE. A bronze clapper: contact time shortens with a harder strike, so the excitation spectrum is a
low-pass W(f) = 1 / sqrt(1 + (f / fc)^4) with fc = 1.2 kHz x 2^(2.2 (d - 96/127)) x (f / D3)^0.35 (d = v/127): a
soft toll is dark (nominal-led, few upper partials), a hard one bright and clangorous. Plus a 1.2-2 ms burst of
band-passed noise (the metal contact), a 0.8 ms rise of the modal sum (finite contact time), and the clang cloud.
Swinging bell: successive strokes of the same pitch alternate handstroke / backstroke (the clapper hits the
opposite side: odd-order pairs flip sign, so the beat pattern differs), and each stroke's azimuth, level
(+-0.4 dB) and contact time (+-6 %) vary a little. Velocity: level (22 dB per unit d below 96, 12 above) and
brightness.

Articulation `hit` only; a church bell has no damper: the bell rings out its natural decay (duration does not
stop it), fitted smoothly into the note's duration + `tail` (15 s). params: `detune` (cents), `brightness`
(-1..1: fc x 2^(+-1)), `stroke` ("hand" / "back": force the side). Option `limiter` (default True).
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from core import SR
from core.dsp import mix_into
from core.instrument import Instrument
from core.theory import midi_to_hz

from tower_bells_common import end_fit, interp_table, load_calibration, modal_bank, rise, safety_limiter, stable_rng

LOW, HIGH = 38, 62
F_REF = midi_to_hz(50)          # D3: the reference bell for the decay / brightness tables
D_REF = 96.0 / 127.0
DYN_BELOW, DYN_ABOVE = 22.0, 12.0
FC0 = 1200.0
FC_SLOPE = 2.2                  # octaves of contact-filter corner per unit d
MINOR_THIRD = 2 ** (300 / 1200)
FIFTH = 2 ** (700 / 1200)

# name, ratio to strike note, level dB (re nominal, at the reference strike), T60 at D3 (s), split Hz at D3, m
PARTIALS = [
    ("hum",            0.5,          -8.0, 24.0, 0.12, 2),
    ("prime",          1.0,          -6.0, 17.0, 0.22, 2),
    ("tierce",         MINOR_THIRD,  -3.0, 14.0, 0.30, 2),
    ("quint",          FIFTH,       -17.0,  6.0, 0.45, 3),
    ("nominal",        2.0,           0.0, 10.0, 0.55, 3),
    ("deciem",         2.52,        -15.0,  4.5, 0.70, 3),
    ("undeciem",       2.67,        -13.0,  4.5, 0.75, 4),
    ("superquint",     3.01,         -5.0,  4.0, 0.85, 4),
    ("p3.32",          3.32,        -17.0,  3.0, 0.95, 4),
    ("octave nominal", 4.07,         -8.0,  3.0, 1.10, 5),
    ("p4.55",          4.55,        -16.0,  2.3, 1.20, 5),
    ("p5.10",          5.10,        -12.0,  2.0, 1.30, 6),
    ("p5.55",          5.55,        -18.0,  1.7, 1.40, 6),
    ("p6.20",          6.20,        -14.0,  1.5, 1.50, 7),
    ("p6.85",          6.85,        -19.0,  1.3, 1.60, 7),
    ("p7.45",          7.45,        -17.0,  1.15, 1.70, 8),
    ("p8.15",          8.15,        -21.0,  1.0, 1.80, 8),
    ("p8.90",          8.90,        -20.0,  0.9, 1.90, 9),
    ("p9.70",          9.70,        -23.0,  0.8, 2.00, 9),
    ("p10.6",          10.6,        -24.0,  0.7, 2.1, 10),
    ("p11.5",          11.5,        -26.0,  0.62, 2.2, 10),
    ("p12.5",          12.5,        -27.0,  0.55, 2.3, 11),
    ("p13.6",          13.6,        -29.0,  0.48, 2.4, 11),
    ("p14.8",          14.8,        -30.0,  0.42, 2.5, 12),
    ("p16.1",          16.1,        -32.0,  0.36, 2.6, 12),
]
TUNED = {"hum", "prime", "tierce", "quint", "nominal"}     # exact ratios (no random mistuning)
N_CLANG = 160
CLANG_LO, CLANG_HI = 4.5, 90.0     # clang modes: ratio range to the strike note
CLANG_DB = (-40.0, -28.0)          # each, re nominal, at the reference strike
RATTLE_AMP = 0.3                   # contact noise amplitude (re nominal amplitude 1) at the reference strike
RATTLE_TAU = 0.007


def strike_filter(f: np.ndarray, fc: float) -> np.ndarray:
    return 1.0 / np.sqrt(1.0 + (np.asarray(f) / fc) ** 4)


class ChurchBell(Instrument):
    id = "church_bell"
    name = "Church bell (large tolling cathedral bell)"
    family = "percussion"
    ranges = {"hit": (LOW, HIGH)}
    max_polyphony = 3
    tail = 15.0

    def __init__(self, **options):
        super().__init__(**options)
        cal = load_calibration().get("church_bell", {})
        self.gain_table = cal.get("gain_db", {})
        self.limiter = bool(options.get("limiter", True))
        self.render_seconds = options.get("render_seconds")       # calibration speed-up: cut each note
        self.last_gr_db = 0.0
        self._bells: dict[int, dict] = {}

    # ---- the bell's fixed character (per strike note) ----------------------------------------------
    def bell(self, key: int) -> dict:
        if key in self._bells:
            return self._bells[key]
        r = stable_rng("church_bell", key)
        k = len(PARTIALS)
        ratio = np.array([p[1] for p in PARTIALS])
        detune = np.array([0.0 if p[0] in TUNED else r.normal(0, 0.004) for p in PARTIALS])
        level = np.array([p[2] for p in PARTIALS]) + np.array([0.0 if p[0] in TUNED else r.normal(0, 1.0) for p in PARTIALS])
        split = np.array([p[4] for p in PARTIALS]) * r.uniform(0.7, 1.3, k)
        # clang cloud: many short inharmonic modes above 4.5 x, log-uniform (the bell's modal density keeps rising
        # with frequency: above a few kHz the strike excites an almost continuous band)
        cr = np.exp(r.uniform(np.log(CLANG_LO), np.log(CLANG_HI), N_CLANG))
        cl = r.uniform(CLANG_DB[0], CLANG_DB[1], N_CLANG)
        # geometry is fixed per bell: the sign of each partial at the listening position (mode shape at the
        # strike point x at the microphone) and the relative phase of each doublet's two components. Both
        # channels share it (v1 drew it independently per channel: L/R correlation 0.42-0.98 from bell to bell);
        # the width comes from small per-partial level and phase differences between the two microphones
        sign = r.choice([0.0, np.pi], k)
        rel_l = r.choice([0.0, np.pi], k)
        rel_r = rel_l
        b = {"ratio": ratio * (1 + detune), "level": level, "split": split,
             "m": np.array([p[5] for p in PARTIALS]), "t60": np.array([p[3] for p in PARTIALS]),
             "azimuth": r.uniform(0.07, 0.2), "pan": np.clip(np.concatenate([r.normal(0, 0.05, 3), r.normal(0, 0.25, k - 3)]), -0.4, 0.4),
             "phase_lr": np.clip(np.concatenate([np.zeros(3), r.normal(0, 0.2, 2), r.normal(0, 0.6, k - 5)]), -0.8, 0.8),
             "sign": sign, "rel_l": rel_l, "rel_r": rel_r,
             "clang_ratio": cr, "clang_level": cl, "clang_pan": r.normal(0, 0.3, N_CLANG)}
        self._bells[key] = b
        return b

    @staticmethod
    def dyn_db(d: float) -> float:
        return (DYN_BELOW if d < D_REF else DYN_ABOVE) * (d - D_REF)

    # ---- one stroke -----------------------------------------------------------------------------
    def stroke(self, pitch: float, d: float, n: int, rng, backstroke: bool, params: dict) -> np.ndarray:
        key = int(round(pitch))
        b = self.bell(key)
        f0 = midi_to_hz(pitch + float(params.get("detune", 0.0)) / 100.0)
        size = F_REF / f0
        fc_ref = FC0 * (1 / size) ** 0.35
        fc = fc_ref * 2 ** (FC_SLOPE * (d - D_REF)) * float(np.clip(rng.normal(1, 0.03), 0.94, 1.06))
        fc *= 2 ** float(np.clip(params.get("brightness", 0.0), -1, 1))
        tscale = size ** 0.55
        # partial amplitudes (relative to the reference strike) and doublets
        f = f0 * b["ratio"]
        amp = 10 ** (b["level"] / 20) * strike_filter(f, fc) / strike_filter(f, fc_ref)
        # the swinging bell's mouth faces the listener differently at hand- and backstroke: upper partials +-1 dB
        amp *= 10 ** ((1.0 if backstroke else -1.0) * np.clip((b["ratio"] - 2.0) / 4.0, 0.0, 1.0) / 20.0)
        az = b["azimuth"] + float(np.clip(rng.normal(0, 0.015), -0.03, 0.03))
        c, s = np.abs(np.cos(b["m"] * az)), np.abs(np.sin(b["m"] * az))
        # hum, prime and tierce: the weaker component at most 0.22 of the stronger (beat depth <= +-1.9 dB: the
        # warble of the long low partials stays gentle, as founders tune it; v3 reached 3.8 dB envelope rises at D2)
        lim = np.where(np.arange(len(c)) < 3, 0.22, 10.0)
        s = np.minimum(s, lim * c)
        nrm = np.sqrt(c ** 2 + s ** 2)
        c, s = c / nrm, s / nrm
        w1, w2 = c ** 2, s ** 2                                  # power fractions of the two components
        sp = b["split"] * (f0 / F_REF) ** 0.5
        f1 = f - sp * w2                                         # power-weighted centre stays on f
        f2 = f + sp * w1
        t60 = b["t60"] * tscale
        t60 = np.minimum(t60, 30.0)
        # backstroke = the clapper hits the opposite side: odd-order partials change sign
        sgn = b["sign"] + np.where((b["m"] % 2 == 1) & backstroke, np.pi, 0.0)
        pan = b["pan"]
        dl = b["phase_lr"] * (1 + 0.2 * rng.normal(0, 1, len(f)))
        freqs = np.concatenate([f1, f2])
        a = np.concatenate([amp * c, amp * s])
        pl = np.concatenate([sgn, sgn + b["rel_l"]])
        pr = np.concatenate([sgn + dl, sgn + b["rel_r"] - dl])
        al = a * np.concatenate([1 + pan, 1 + pan])
        ar = a * np.concatenate([1 - pan, 1 - pan])
        tt = np.concatenate([t60, t60 * rng.uniform(0.92, 1.0, len(t60))])
        # clang cloud: short inharmonic modes, strongly velocity dependent
        cf = f0 * b["clang_ratio"]
        ok = cf < 16000.0
        cf = cf[ok]
        ca = 10 ** (b["clang_level"][ok] / 20) * strike_filter(cf, fc) / strike_filter(cf, fc_ref)
        ca *= rng.uniform(0.7, 1.3, len(cf))
        ct = np.clip(0.35 * (2000.0 / cf) ** 0.6, 0.025, 0.5) * tscale ** 0.3
        cpan = b["clang_pan"][ok]
        cph = rng.uniform(0, 2 * np.pi, len(cf))
        freqs = np.concatenate([freqs, cf])
        al = np.concatenate([al, ca * (1 + cpan)])
        ar = np.concatenate([ar, ca * (1 - cpan)])
        pl = np.concatenate([pl, cph])
        pr = np.concatenate([pr, cph + rng.normal(0, 0.6, len(cf))])
        tt = np.concatenate([tt, ct])
        y = modal_bank(n, freqs, al, ar, tt, pl, pr)
        # finite contact time: the modal sum rises over ~0.8 ms
        nr = min(n, int(0.0008 * SR))
        y[:nr] *= rise(nr)[:, None]
        # metal contact: a short decaying "rattle" of noise (iron on bronze, and the bell's modal continuum far up),
        # band-passed above 3 x the strike note, shaped by the same contact low-pass: louder and brighter at
        # higher velocity; decay ~7 ms x size^0.3
        nb = min(n, int(0.08 * SR))
        tau = RATTLE_TAU * size ** 0.3 * float(rng.uniform(0.85, 1.15))
        tt_ = np.arange(nb) / SR
        envn = np.exp(-tt_ / tau) * np.minimum(1.0, tt_ / 0.0006)
        nz = rng.standard_normal((nb, 2)) * envn[:, None]
        nz[:, 1] = 0.8 * nz[:, 0] + 0.6 * nz[:, 1]
        lo, hi = max(400.0, 3.0 * f0), min(0.42 * SR, 15000.0)
        sos = np.concatenate([signal.butter(2, [lo, hi], "band", fs=SR, output="sos"),
                              signal.butter(2, min(1.5 * fc, 0.4 * SR), "low", fs=SR, output="sos")])
        nz = signal.sosfilt(sos, nz, axis=0)
        g_n = RATTLE_AMP * (strike_filter(3000.0, fc) / strike_filter(3000.0, fc_ref))
        mix_into(y, nz * g_n, 0)
        return y

    # ---- render ---------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        parity: dict[int, int] = {}
        for e in notes:
            key = int(round(e.pitch))
            st = e.params.get("stroke")
            if st in ("hand", "back"):
                back = st == "back"
            else:
                back = bool(parity.get(key, 0) % 2)
            parity[key] = parity.get(key, 0) + 1
            d = float(np.clip(e.velocity / 127.0, 0.0, 1.0))
            avail = e.duration + self.tail - 0.02
            n_note = int(avail * SR)
            if self.render_seconds:
                n_note = min(n_note, int(self.render_seconds * SR))
            y = self.stroke(e.pitch, d, n_note, rng, back, e.params)
            y *= end_fit(n_note, int(avail * SR), fade=4.0)[:, None]
            level = interp_table(self.gain_table, e.pitch) + self.dyn_db(d) + float(np.clip(rng.normal(0, 0.25), -0.4, 0.4))
            mix_into(out, y * 10 ** (level / 20.0), int(round(e.start * SR)))
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out)
        return out
