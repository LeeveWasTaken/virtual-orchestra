"""GRAVELUCK synth layer: the dark neon casino identity inside the gothic orchestra.
Procedural, our own code (no samples). See README.md for ranges, params and measurements.

    synth_sub   sine sub bass with a small, velocity-controlled 2nd/3rd harmonic; mono; optional glide
    synth_arp   "arcane" pluck: two detuned band-limited saws -> resonant 24 dB low-pass with a fast,
                velocity-scaled envelope, plus a harmonic glass shimmer; mono-safe stereo
    synth_pad   dark evolving pad: five detuned saws + a hollow square that morphs, slowly moving filter,
                slow attack, long release; wide but mono-safe

All three are tuned to equal temperament (A4 = 440 Hz); every oscillator is band-limited (synth_dsp.py).

The songwriter synths are registered at the end of this file and live in their own modules:
    synth_lead, synth_bass      synth_mono.py   (one monophonic voice for a whole line)
    synth_keys, synth_strings   synth_poly.py   (one voice per note)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import signal

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parents[1]), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR  # noqa: E402
from core.dsp import raised_cosine, release_curve, smooth_noise  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

import synth_dsp as D  # noqa: E402

CAL_PATH = _HERE / "calibration.json"
REF_DYN = 96.0 / 127.0        # velocity 96 = the calibration point (CONTRACT section 5)
LEGATO_GAP = 0.04             # s: a note starting this close to the previous end is "connected"


def _load_cal() -> dict:
    try:
        return json.loads(CAL_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _bend(e: NoteEvent, t_rel: np.ndarray) -> np.ndarray:
    """params["bend"] = [[t_seconds_from_note_start, semitones], ...] (linear, held flat outside)."""
    b = (e.params or {}).get("bend")
    if not b:
        return np.zeros(len(t_rel))
    pts = np.asarray(b, dtype=float)
    return np.interp(t_rel, pts[:, 0], pts[:, 1])


def _expr(e: NoteEvent, t_rel: np.ndarray) -> np.ndarray:
    """The expression curve alone (0..1), 1 if none."""
    if not e.expr:
        return np.ones(len(t_rel))
    pts = np.asarray(e.expr, dtype=float)
    return np.interp(t_rel, pts[:, 0], pts[:, 1])


def _param(e: NoteEvent, key: str, default: float, lo: float, hi: float) -> float:
    try:
        v = float((e.params or {}).get(key, default))
    except (TypeError, ValueError):
        v = default
    return float(np.clip(v, lo, hi))


def _cents_for_beat(f0: float, beat_hz: float) -> float:
    """Detune in cents that makes two partials at f0 beat at beat_hz."""
    return 1200.0 * math.log2(1.0 + beat_hz / f0)


class _Synth(Instrument):
    family = "synth"
    gamma = 1.5               # level = (dynamic / dynamic@vel96) ** gamma
    base = 0.1                # raw output scale before calibration

    def __init__(self, calibrated: bool = True, limiter: bool = True, **options):
        super().__init__(**options)
        self.calibrated = calibrated
        self.limiter = limiter
        cal = _load_cal().get(self.id) if calibrated else None
        self._cal_p = np.asarray(cal["pitch"], dtype=float) if cal else None
        self._cal_g = np.asarray(cal["gain_db"], dtype=float) if cal else None
        self.last_limiter_gr_db = 0.0

    def cal_gain(self, pitch: float) -> float:
        if self._cal_p is None:
            return 1.0
        return float(10 ** (np.interp(pitch, self._cal_p, self._cal_g) / 20))

    def level(self, dyn):
        return (np.maximum(dyn, 1e-4) / REF_DYN) ** self.gamma

    def _finish(self, out: np.ndarray) -> np.ndarray:
        self.last_limiter_gr_db = 0.0
        if self.limiter:
            out, self.last_limiter_gr_db = D.safety_limit(out, -2.0)
        return out


# =========================================================================================== SUB
class SynthSub(_Synth):
    """Mono sub bass. One continuous oscillator for the whole line (phase never resets), so connected
    notes and glides are seamless. Envelope = two cascaded one-pole smoothers on a gate/level target:
    soft attack (~28 ms 10-90 %), ~0.3 s release to -60 dB, continuous slope (no clicks, no overshoot)."""
    id = "synth_sub"
    name = "Synth sub bass"
    ranges = {"sub": (24, 55), "sustain": (24, 55), "legato": (24, 55)}
    max_polyphony = 1
    tail = 0.6
    gamma = 1.5
    base = 0.11
    ATT_TAU = 0.010
    REL_TAU = 0.034
    SNAP = 0.012              # s: pitch change without glide is still smoothed this much (no splash)

    @staticmethod
    def harmonics(tone: np.ndarray, semis: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """2nd/3rd harmonic amplitudes (relative to the fundamental) from the dynamic 0..1: velocity opens
        the tone like a filter. Slightly more below E2 so the lowest notes still read on small speakers."""
        lb = 1.0 + 0.5 * np.clip((40.0 - semis) / 16.0, 0.0, 1.0)
        t2 = tone * tone
        return (0.07 + 0.25 * t2) * lb, (0.025 + 0.11 * t2) * lb

    def render_notes(self, notes, n, rng):
        m = len(notes)
        if m == 0:
            return np.zeros((n, 2))
        t = np.arange(n) / SR
        det = np.clip(rng.normal(0.0, 0.5, m), -1.2, 1.2)          # per-note static detune, cents
        wander = smooth_noise(n, 0.25, rng) * 0.7                     # slow analog drift, cents
        tv = 1.0 + 0.08 * (rng.random(m) - 0.5)                        # per-note tone variation +-4 %
        starts = [min(n - 1, int(round(e.start * SR))) for e in notes]
        ends = [min(n, int(round(e.end * SR))) for e in notes]
        semis = np.empty(n)
        target = np.zeros(n)
        tone = np.empty(n)
        semis[: starts[0]] = notes[0].pitch + det[0] / 100.0
        tone[: starts[0]] = notes[0].velocity / 127.0
        prev_p = None
        for k, e in enumerate(notes):
            s = starts[k]
            nxt = starts[k + 1] if k + 1 < m else n
            nxt = max(nxt, s + 1)
            leg = (e.articulation == "legato" or bool((e.params or {}).get("legato", False))
                   or _param(e, "glide", 0.0, 0.0, 2.0) > 0.0)          # a written glide is a slur
            connected_next = k + 1 < m and notes[k + 1].start - e.end < LEGATO_GAP
            hold = nxt if connected_next else max(ends[k], s + 1)
            pk = e.pitch + det[k] / 100.0 + _bend(e, t[s:nxt] - e.start)
            if prev_p is not None:
                glide = _param(e, "glide", 0.05 if leg else 0.0, 0.0, 2.0)
                if glide <= 0.0 or e.start - notes[k - 1].end > 0.5:
                    glide = self.SNAP
                G = min(max(1, int(round(glide * SR))), nxt - s)
                pk[:G] = prev_p + (pk[:G] - prev_p) * raised_cosine(G)
            semis[s:nxt] = pk
            prev_p = pk[-1]
            dyn = e.dynamic_at(t[s:hold] - e.start)
            target[s:hold] = self.level(dyn) * self.cal_gain(e.pitch) * self.base
            tone[s:hold] = dyn * tv[k]
            tone[hold:nxt] = dyn[-1] * tv[k]
            if k > 0 and not leg and e.start - notes[k - 1].end < LEGATO_GAP:
                dd = min(int(0.03 * SR), hold - s)                   # re-articulation: a soft dip
                target[s:s + dd] *= 0.45
        amp = D.smooth2(target, D.coef(self.ATT_TAU), D.coef(self.REL_TAU), 0.0)
        tone_s = D.smooth1(tone, D.coef(0.03), float(tone[0]))
        h2, h3 = self.harmonics(tone_s, semis)
        freq = 440.0 * 2.0 ** ((semis + wander / 100.0 - 69.0) / 12.0)
        y = amp * D.osc_sub(freq, h2, h3, 0.0, SR)
        return self._finish(np.stack([y, y], axis=1))


# =========================================================================================== ARP
class SynthArp(_Synth):
    """Arcane pluck, one voice per note (the composer writes every 16th)."""
    id = "synth_arp"
    name = "Synth arcane arp"
    ranges = {"arp": (48, 96)}
    max_polyphony = 4
    tail = 0.6
    gamma = 1.3
    base = 0.11
    SUSTAIN = 0.15
    PAIR = 0.42                # each detuned saw relative to the centre saw
    SHIM_RATIOS = np.array([3.0, 5.0, 8.0, 11.0, 15.0])  # glass shimmer: harmonic partials (x f0)
    SHIM_AMPS = np.array([0.16, 0.12, 0.09, 0.06, 0.045])
    WIDEN_TAPS = [(0.0071, 0.38), (0.0137, -0.25)]      # bus M/S widener (synth_dsp.ms_widen): (delay s, gain)
    WIDEN_HP = 250.0                                    # Hz: the widener leaves everything below centred

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        for e in notes:
            self._voice(e, rng, out, n)
        out = D.ms_widen(out, self.WIDEN_TAPS, float(self.options.get("width", 1.0)), self.WIDEN_HP)
        return self._finish(out)

    def _voice(self, e: NoteEvent, rng, out, n):
        u = rng.random(16)                      # fixed draw count per note: deterministic per position
        s = int(round(e.start * SR))
        rel = _param(e, "release", 0.22, 0.03, self.tail - 0.05)
        dec = _param(e, "decay", 0.35, 0.05, 3.0) * (0.96 + 0.08 * u[0])
        cut = _param(e, "cutoff", 1.0, 0.1, 8.0)
        reso = _param(e, "reso", 2.2, 0.5, 8.0)
        shim = _param(e, "shimmer", 1.0, 0.0, 3.0)
        width = _param(e, "width", 1.0, 0.0, 1.0)
        dur_n = max(1, int(round(e.duration * SR)))
        nv = min(n - s, dur_n + int(round(rel * SR)))
        if nv <= 0:
            return
        t = np.arange(nv) / SR
        f0 = midi_to_hz(e.pitch)
        vn = float(np.clip((e.velocity - 1.0) / 126.0, 0.0, 1.0))
        # pitch: centre saw + a symmetric detuned pair (mirrored detune and start phases). The pair is then
        # an amplitude-modulated copy of the centre at exactly the note frequency, and because the pair is
        # weaker than the centre (2 x PAIR < 1) the summed envelope never changes sign: the detune beats and
        # thickens but cannot pull the measured or perceived pitch.
        off = (u[1] - 0.5) * 1.6                                         # +-0.8 cents per note
        det = min(9.0, _cents_for_beat(f0, 1.6)) * (0.9 + 0.2 * u[2])     # full spread of the pair
        cents = off + 100.0 * _bend(e, t)
        fc_ = f0 * 2.0 ** (cents / 1200.0)
        fa = f0 * 2.0 ** ((cents - det / 2) / 1200.0)
        fb = f0 * 2.0 ** ((cents + det / 2) / 1200.0)
        tab = D.table_for("saw", fb.max())
        ph_c, ph_d = u[3], 0.04 * (u[4] - 0.5)          # pair starts (almost) in phase: even, punchy attacks
        c = D.osc_table(tab, fc_, ph_c, SR)
        a = D.osc_table(tab, fa, ph_c - ph_d, SR) * self.PAIR
        b = D.osc_table(tab, fb, ph_c + ph_d, SR) * self.PAIR
        # filter: key-tracked base cutoff (stays near the 2nd-3rd harmonic, so the sweep barely moves the
        # fundamental's phase), fast decaying envelope; velocity mostly scales the envelope (the 'pop')
        fc_base = f0 * (1.8 + 1.4 * vn) * cut * (0.97 + 0.06 * u[5])
        env_amt = (2.0 + 14.0 * vn ** 1.3) * (0.96 + 0.08 * u[6])
        tau_f = 0.065 * (0.96 + 0.08 * u[7])
        fc = fc_base * (1.0 + env_amt * np.exp(-t / tau_f))
        wl = 0.5 + 0.3 * width                                           # pair: A leans left, B right
        yl, yr = D.svf_lp4_stereo(c + 2 * wl * a + 2 * (1 - wl) * b, c + 2 * (1 - wl) * a + 2 * wl * b,
                                  fc, reso, 0.707, SR)
        # glass shimmer: harmonic partials, higher ones decay faster; quadrature side for width
        fmax = fc_.max()
        r = self.SHIM_RATIOS
        ph_all = rng.random(len(r))                      # always drawn: params never shift later notes' drift
        keep = r * fmax < 17000.0
        if shim > 0 and np.any(keep):
            rr = r[keep]
            fr = rr * f0
            taper = np.where(fr < 12000.0, 1.0, 0.5 + 0.5 * np.cos(np.pi * np.clip((fr - 12000.0) / 5000.0, 0, 1)))
            amps = self.SHIM_AMPS[keep] * shim * (0.35 + 0.65 * vn) * taper
            taus = 0.20 * (3.0 / rr) ** 0.7 * (0.9 + 0.2 * u[8])
            sm, ss = D.shimmer(fc_, rr, amps, taus, ph_all[keep], 0.7 * width, SR)
            yl = yl + sm + ss
            yr = yr + sm - ss
        # amplitude: 2.5 ms attack, decay to a low sustain, exponential release from note-off
        env = self.SUSTAIN + (1.0 - self.SUSTAIN) * np.exp(-t / dec)
        na = min(nv, int(0.0025 * SR))
        env[:na] *= raised_cosine(na)
        env *= _expr(e, t)
        if dur_n < nv:
            env[dur_n:] = env[dur_n - 1] * release_curve(nv - dur_n)
        g = self.level(e.velocity / 127.0) * self.cal_gain(e.pitch) * self.base * (1.0 + 0.06 * (u[9] - 0.5))
        env *= g
        out[s:s + nv, 0] += yl * env
        out[s:s + nv, 1] += yr * env


# =========================================================================================== PAD
class SynthPad(_Synth):
    """Dark evolving pad, one voice per note."""
    id = "synth_pad"
    name = "Synth dark pad"
    ranges = {"pad": (36, 84)}
    max_polyphony = 8
    tail = 3.2
    gamma = 1.1               # velocity is mostly colour (cutoff) on the pad; level moves less: headroom in 8-note chords
    base = 0.1
    DET = np.array([0.0, -0.45, 0.45, -1.0, 1.0])          # detune pattern (x spread)
    AMPS = np.array([1.0, 0.2, 0.2, 0.15, 0.15])           # 2*(0.2+0.15) < 1: positive beat envelope
    PANL = np.array([0.5, 0.82, 0.18, 0.25, 0.75])         # share of each saw in the LEFT channel
    WIDEN_TAPS = [(0.0093, 0.42), (0.0211, -0.3), (0.0337, 0.18)]
    WIDEN_HP = 180.0
    _HP = signal.butter(2, 38.0, "high", fs=SR, output="sos")

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        for e in notes:
            self._voice(e, rng, out, n)
        out = signal.sosfilt(self._HP, out, axis=0)
        out = D.ms_widen(out, self.WIDEN_TAPS, float(self.options.get("width", 1.0)), self.WIDEN_HP,
                         wobble=(0.045, 0.35))
        return self._finish(out)

    ATTACK = 1.2              # default attack (s) of a long note
    PAIR_REL = 0.25           # s: time constant of the detuned pairs after note-off
    HOP = 32                  # control rate: every 32 samples (1.5 kHz), linearly interpolated per sample

    def _voice(self, e: NoteEvent, rng, out, n):
        u = rng.random(16)
        s = int(round(e.start * SR))
        # slow 1.2 s attack by default, but a short written note gets an attack of half its length (>= 60 ms)
        # so it still speaks; params["attack"] overrides both
        att_default = min(self.ATTACK, max(0.06, 0.5 * e.duration))
        att = _param(e, "attack", att_default, 0.02, 6.0) * (0.92 + 0.16 * u[0])
        rel = _param(e, "release", 2.6, 0.2, self.tail - 0.1)
        cut = _param(e, "cutoff", 1.0, 0.1, 8.0)
        motion = _param(e, "motion", 1.0, 0.0, 3.0)
        width = _param(e, "width", 1.0, 0.0, 1.0)
        detune = _param(e, "detune", 1.0, 0.0, 3.0)
        dur_n = max(1, int(round(e.duration * SR)))
        nv = min(n - s, dur_n + int(round(rel * SR)))
        if nv <= 0:
            return
        hop = self.HOP
        csr = SR / hop
        nc = nv // hop + 2
        tc = np.arange(nc) / csr                          # control-point times (s from note start)
        t_off = dur_n / SR
        f0 = midi_to_hz(e.pitch)
        bend_c = 100.0 * _bend(e, tc)
        spread = min(11.0, _cents_for_beat(f0, 2.6)) * (0.85 + 0.3 * u[1]) * detune
        # centre saw + two symmetric pairs. Each pair shares one drift curve and mirrored start phases, so
        # the pair is an amplitude-modulated copy of the centre: it thickens and beats but cannot pull the
        # pitch; the centre itself only drifts by +-0.8 cents
        centre_c = (u[8] - 0.5) * 0.8 + smooth_noise(nc, 0.15, rng, sr=csr) * 0.4 + bend_c
        cents = [centre_c]
        for pair in range(2):
            d = (self.DET[1 + 2 * pair + 1] * spread) * (1.0 + 0.12 * smooth_noise(nc, 0.15, rng, sr=csr))
            cents += [centre_c - d, centre_c + d]
        freqs_c = f0 * 2.0 ** (np.array(cents) / 1200.0)
        # pairs start in quadrature (+-1/8 cycle around the centre, small jitter): every note begins its beat
        # cycle at the average level, so the slow low-register beats do not make some notes 3 dB louder
        ph_c = rng.random()
        ph_d = 0.125 + 0.03 * (rng.random(2) - 0.5)
        phases = np.array([ph_c, ph_c - ph_d[0], ph_c + ph_d[0], ph_c - ph_d[1], ph_c + ph_d[1]])
        fmax = float(freqs_c.max())
        tab = D.table_for("saw", fmax)
        sq = D.table_for("square", fmax)
        wl = 0.5 + (self.PANL - 0.5) * width
        # the centre oscillator slowly morphs saw <-> square: the timbre breathes between buzzy and hollow
        # (even harmonics come and go; the fundamental and odd partials, hence the loudness, stay put)
        morph = np.clip(0.3 + 0.25 * motion * np.sin(2 * np.pi * (0.05 + 0.05 * u[2]) * tc + 2 * np.pi * u[3]), 0.0, 0.9)
        # dynamics (velocity x expression), smoothed: drives level AND cutoff
        dyn = D.smooth1(np.asarray(e.dynamic_at(tc), dtype=float), D.coef(0.05, csr), float(e.dynamic_at(0.0)))
        # filter: key-tracked, opens with the dynamic (strongly: velocity is timbre), opens slowly over the
        # attack, closes a little in the release, slow LFO + random wander ("evolving")
        x_att = np.clip(tc / (att * 1.6), 0.0, 1.0)
        open_ = 0.6 + 0.4 * (0.5 - 0.5 * np.cos(np.pi * x_att))
        x_rel = np.clip((tc - t_off) / rel, 0.0, 1.0)
        open_ *= 1.0 - 0.25 * x_rel
        lfo = np.sin(2 * np.pi * (0.07 + 0.06 * u[4]) * tc + 2 * np.pi * u[5])
        wand = smooth_noise(nc, 0.2, rng, sr=csr)
        mod = 2.0 ** (motion * (0.12 * lfo + 0.07 * wand))
        fc = (120.0 + f0 * (1.0 + 4.2 * dyn * dyn)) * cut * open_ * mod * (0.92 + 0.16 * u[6])
        # amplitude: slow raised-cosine attack, sustain, long exponential release from note-off
        env = 0.5 - 0.5 * np.cos(np.pi * np.clip(tc / att, 0.0, 1.0))
        at_off = 0.5 - 0.5 * np.cos(np.pi * min(t_off / att, 1.0))
        rc = (np.exp(-5.0 * x_rel) - math.exp(-5.0)) / (1.0 - math.exp(-5.0))
        env = np.where(tc < t_off, env, at_off * rc)
        # mod ** -0.4: the filter motion is heard as colour, not as level (a darker moment is not quieter)
        g = self.level(dyn) * env * mod ** -0.4 * self.cal_gain(e.pitch) * self.base * (1.0 + 0.06 * (u[7] - 0.5))
        # in the release the detuned pairs fade first (tau PAIR_REL): the tail collapses onto the centre
        # oscillator, so slow beats cannot make a dying note swell up again
        pairw = np.where(tc < t_off, 1.0, np.exp(-np.maximum(tc - t_off, 0.0) / self.PAIR_REL))
        yl, yr = D.pad_voice(tab, np.ascontiguousarray(freqs_c), self.AMPS, wl, phases, sq, morph, pairw, fc, g,
                             1.5, 0.707, hop, nv, SR)
        out[s:s + nv, 0] += yl
        out[s:s + nv, 1] += yr


# The songwriter synths live in their own modules (synth_mono.py, synth_poly.py, synth_kernels.py,
# synth_common.py); nothing above this line uses them, so the three dark-layer ids render as before.
from synth_mono import SynthBass, SynthLead  # noqa: E402
from synth_poly import SynthKeys, SynthStrings  # noqa: E402

INSTRUMENTS = {
    "synth_sub": lambda **kw: SynthSub(**kw),
    "synth_arp": lambda **kw: SynthArp(**kw),
    "synth_pad": lambda **kw: SynthPad(**kw),
    "synth_lead": lambda **kw: SynthLead(**kw),
    "synth_bass": lambda **kw: SynthBass(**kw),
    "synth_keys": lambda **kw: SynthKeys(**kw),
    "synth_strings": lambda **kw: SynthStrings(**kw),
}
