"""synth_mono.py - the monophonic synths: synth_lead and synth_bass. Procedural, our own code.

One voice plays the whole line (synth_kernels.mono_voice): two oscillators (saw, pulse and triangle in any
mix; the second one is a mirrored detuned pair, so detune never moves the pitch), a sine at the fundamental and
one an octave below that bypass the filter (the bass's bottom), a linear four-pole resonant low-pass with its
own envelope, an amplitude envelope. A note that is not slurred starts new envelopes from the level of the
moment; a `legato` note slurred onto the previous one glides to its pitch and keeps both envelopes running.
Everything a note sets (its sound, cutoff, resonance, ...) is a number that moves smoothly to the next note's
value, so a line may change sound from note to note without a click.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import signal

from core import SR
from core.dsp import raised_cosine

import synth_dsp as D
import synth_kernels as K
from synth_common import LEGATO_GAP, REF_DYN, SongSynth, bend, cents_for_beat, curve, param, smoothstep

_BASE = dict(
    saw1=0.0, pul1=0.0, tri1=0.0,         # oscillator 1: levels of its saw, pulse and triangle
    saw2=0.0, pul2=0.0, tri2=0.0,         # oscillator 2 (the mirrored pair): levels, both copies together
    semi2=0.0,                            # oscillator 2 transposition, semitones
    detune=8.0, beat=2.2,                 # spread of the pair: cents, but never a faster beat than `beat` Hz
    pw=0.5, pwm=0.0, pwm_rate=0.7,        # pulse width, depth and rate of its slow modulation
    cut=2000.0, track=0.5,                # cutoff (Hz) at the reference pitch, key tracking (0..1)
    reso=0.2,                             # resonance 0..1 (1 would self-oscillate; capped at 0.97)
    f_att=0.004, f_dec=0.25, f_sus=0.3, f_rel=0.12,   # filter envelope
    f_amt=1.5, f_vel=0.6,                 # its depth in octaves at velocity 127; how much velocity scales it
    dyn_oct=1.2,                          # octaves the cutoff moves per unit of dynamic (velocity x expression)
    a_att=0.005, a_dec=0.3, a_sus=0.8, a_rel=0.12,    # amplitude envelope
    fund=0.0, subo=0.0,                   # sine at the fundamental / an octave below, past the filter
    glide=0.07,                           # seconds a slurred note takes to reach its pitch
    vib=0.0, vib_rate=5.6, vib_delay=0.3, vib_fade=0.35,   # vibrato: cents, Hz, seconds before it starts, fade-in
    accent=0.0,                           # how strongly velocities above 96 open and sharpen the filter
)


def _sound(**kw) -> dict:
    d = dict(_BASE)
    d.update(kw)
    return d


def _k(tau_s: float, csr: float) -> float:
    return 1.0 - math.exp(-1.0 / max(tau_s * csr, 1e-9))


class _MonoSynth(SongSynth):
    max_polyphony = 1
    HOP = 16                  # control rate 3 kHz
    PRE = 0.02                # s: a note after silence gets its phases and settings this long before it starts
    F_REF = 261.6256          # Hz: the pitch at which `cut` is the cutoff
    COMP = 0.5                # resonance gain compensation of the ladder
    SMOOTH = 0.0012           # s: each of the two one-poles on the amplitude
    LEAD = 0.012              # s: a connected, re-struck note gets its settings this long before it starts
    MORPH = 0.04              # s: a slurred note's settings travel this long
    HP_HZ = 0.0               # Hz: high-pass on the output (0 = none)
    BEND = 12.0

    def render_notes(self, notes, n, rng):
        m = len(notes)
        if m == 0:
            return np.zeros((n, 2))
        hop = self.HOP
        csr = SR / hop
        nc = n // hop + 2
        tc = np.arange(nc) / csr
        u = rng.random((m, 8))                     # per note: phase, pair jitter, tune, level, spread, cutoff, 2 spare
        ul = rng.random(6)                         # per line: LFO and drift phases
        S = [self.SOUNDS[self.sound_name(e)] for e in notes]

        def pv(key, lo, hi, user=None, mult=False):
            """Per-note value of sound setting `key`; a note param `user` replaces it (or scales it)."""
            out = np.empty(m)
            for i, e in enumerate(notes):
                v = float(S[i][key])
                if user is not None and user in (e.params or {}):
                    v = v * param(e, user, 1.0, 0.0, 16.0) if mult else param(e, user, v, lo, hi)
                out[i] = min(max(v, lo), hi)
            return out

        start = np.array([e.start for e in notes])
        end = np.array([e.end for e in notes])
        vel = np.array([float(e.velocity) for e in notes])
        pitch = np.array([float(e.pitch) for e in notes])
        vn = np.clip((vel - 1.0) / 126.0, 0.0, 1.0)
        a_rel = pv("a_rel", 0.02, self.tail - 0.05, "release")
        # ---- how the notes join: slurred (no new attack), connected, or after silence ("fresh")
        slur = np.zeros(m, dtype=np.bool_)
        fresh = np.ones(m, dtype=np.bool_)
        for i in range(1, m):
            gap = start[i] - end[i - 1]
            leg = notes[i].articulation == "legato" or bool((notes[i].params or {}).get("legato", False))
            slur[i] = leg and gap < LEGATO_GAP
            fresh[i] = gap >= a_rel[i - 1] + 0.03
        on_s = np.minimum(n - 1, np.round(start * SR).astype(np.int64))
        on_t = on_s // hop
        pre_t = int(round(self.PRE * csr))
        chg_t = np.where(fresh, np.maximum(on_t - pre_t, 0), on_t)
        off_t = np.round(end * csr).astype(np.int64)
        for i in range(m - 1):
            if slur[i + 1]:
                off_t[i] = on_t[i + 1]
        idx = np.clip(np.searchsorted(chg_t, np.arange(nc), side="right") - 1, 0, m - 1)
        # The SETTINGS of a re-struck note that follows without silence are in place LEAD before it starts (the
        # last milliseconds of the previous note move toward them), so its new envelopes never run through the
        # old sound: an acid note followed by a sub note used to chirp (click score 24.5 dB). Pitch, dynamic
        # and level change at the note itself.
        lead_t = int(round(self.LEAD * csr))
        set_t = chg_t.copy()
        for i in range(1, m):
            if not fresh[i] and not slur[i]:
                set_t[i] = min(on_t[i], max(on_t[i] - lead_t, on_t[i - 1] + 1))
        idx_p = np.clip(np.searchsorted(set_t, np.arange(nc), side="right") - 1, 0, m - 1)

        def sm(x, tau):
            return D.smooth1(np.ascontiguousarray(x, dtype=np.float64), D.coef(tau, csr), float(x[0]))

        slurred = np.nonzero(slur)[0]
        ramp_t = int(round(self.MORPH * csr))

        def held(vals, tau=0.003):
            """A setting over the line: each note's value from its set point on. A slurred note has no attack
            to hide a change behind, so there the value travels over MORPH (a slurred change of sound used to
            score 21 dB as a click)."""
            x = vals[idx_p]
            for i in slurred:
                if vals[i] != vals[i - 1]:
                    a = int(on_t[i])
                    b = min(a + ramp_t, int(set_t[i + 1]) if i + 1 < m else nc)
                    if b > a > 0:
                        x[a:b] = x[a - 1] + (vals[i] - x[a - 1]) * raised_cosine(b - a)
            return sm(x, tau)

        # ---- dynamics, cutoff curve, pitch, vibrato depth: one segment per note
        det = (u[:, 2] - 0.5) * 1.6                                   # cents, +-0.8 per note
        semis = np.empty(nc)
        dyn = np.empty(nc)
        cutm = np.empty(nc)
        vdep = np.zeros(nc)
        vib = pv("vib", 0.0, 100.0, "vibrato", mult=True)
        vdel = pv("vib_delay", 0.0, 5.0, "vib_delay")
        vfade = pv("vib_fade", 0.02, 5.0)
        semis[: chg_t[0]] = pitch[0] + det[0] / 100.0
        dyn[: chg_t[0]] = vel[0] / 127.0
        cutm[: chg_t[0]] = 1.0
        for i, e in enumerate(notes):
            a = int(chg_t[i])
            b = int(chg_t[i + 1]) if i + 1 < m else nc
            if b <= a:
                continue
            t = tc[a:b] - e.start
            pk = e.pitch + det[i] / 100.0 + bend(e, t)
            if i > 0 and not fresh[i]:
                g = param(e, "glide", S[i]["glide"] if slur[i] else 0.0, 0.0, 2.0)
                if g > 0.0:
                    G = min(max(1, int(round(g * csr))), b - a)
                    prev = semis[a - 1]
                    pk[:G] = prev + (pk[:G] - prev) * raised_cosine(G)
            semis[a:b] = pk
            dyn[a:b] = e.dynamic_at(t)
            cutm[a:b] = curve(e, "cutoff", t, 1.0, 0.05, 16.0)
            vdep[a:b] = vib[i] * smoothstep((t - vdel[i]) / vfade[i])
        dyn = sm(dyn, 0.012)
        cutm = sm(cutm, 0.004)
        vdep = sm(vdep, 0.012)
        lfo = np.sin(2 * np.pi * np.cumsum(held(pv("vib_rate", 0.5, 12.0, "vib_rate"), 0.05)) / csr + 2 * np.pi * ul[0])
        wander = 0.45 * np.sin(2 * np.pi * 0.13 * tc + 2 * np.pi * ul[1]) + 0.25 * np.sin(2 * np.pi * 0.31 * tc + 2 * np.pi * ul[2])
        semis1 = semis + (vdep * lfo + wander) / 100.0
        semi2 = pv("semi2", -12.0, 12.0)
        semis2 = semis1 + held(semi2)
        f1 = 440.0 * 2.0 ** ((semis1 - 69.0) / 12.0)
        f2 = 440.0 * 2.0 ** ((semis2 - 69.0) / 12.0)
        f_osc2 = 440.0 * 2.0 ** ((pitch + semi2 - 69.0) / 12.0)
        beat = pv("beat", 0.05, 20.0)
        cents = np.minimum(pv("detune", 0.0, 60.0, "detune", mult=True),
                           np.array([cents_for_beat(f_osc2[i], beat[i]) for i in range(m)])) * (0.9 + 0.2 * u[:, 4])
        lo = min(r[0] for r in self.ranges.values())
        hi = max(r[1] for r in self.ranges.values())
        s_lo = int(math.floor(lo)) - 3       # a note bent below this reads the lowest table: safe, a little duller
        s_hi = int(math.ceil(hi)) + 12 + int(self.BEND) + 3
        saw, saw_o, saw_n = K.mip_stack("saw", s_lo, s_hi)
        tri, tri_o, tri_n = K.mip_stack("tri", s_lo, s_hi)

        C = np.empty((K.N_ROWS, nc))
        C[K.R_F1] = f1
        C[K.R_F2] = f2
        C[K.R_MIP1] = semis1 + 0.3 - s_lo
        C[K.R_MIP2] = semis2 + 0.6 - s_lo
        C[K.R_SPREAD] = held(2.0 ** (cents / 2400.0) - 1.0)
        pw = held(pv("pw", 0.05, 0.95, "pw"))
        pwm = held(pv("pwm", 0.0, 0.4))
        C[K.R_PW] = np.clip(pw + pwm * np.sin(2 * np.pi * held(pv("pwm_rate", 0.05, 8.0), 0.05) * tc + 2 * np.pi * ul[3]), 0.05, 0.95)
        for row, key in ((K.R_SAW1, "saw1"), (K.R_PUL1, "pul1"), (K.R_TRI1, "tri1")):
            C[row] = held(pv(key, 0.0, 2.0))
        for row, key in ((K.R_SAW2, "saw2"), (K.R_PUL2, "pul2"), (K.R_TRI2, "tri2")):
            C[row] = held(0.5 * pv(key, 0.0, 2.0))
        # ---- envelopes (a slurred note keeps them running)
        retrig = ~slur
        acc = smoothstep((vel - 96.0) / 28.0) * pv("accent", 0.0, 2.0)          # 0 below vel 96, full at 124
        a_att = pv("a_att", 0.001, 4.0, "attack")
        enva = K.env_line(nc, on_t, off_t, retrig,
                          np.array([_k(x / 1.61, csr) for x in a_att]),
                          np.array([_k(x / 3.0, csr) for x in pv("a_dec", 0.01, 20.0)]),
                          pv("a_sus", 0.0, 1.0),
                          np.array([_k(x / 6.2, csr) for x in a_rel]))
        f_dec = pv("f_dec", 0.01, 20.0, "decay") * (1.0 - 0.3 * acc) * (0.96 + 0.08 * u[:, 6])
        envf = K.env_line(nc, on_t, off_t, retrig,
                          np.array([_k(x / 1.61, csr) for x in pv("f_att", 0.001, 4.0)]),
                          np.array([_k(x / 3.0, csr) for x in f_dec]),
                          pv("f_sus", 0.0, 1.0),
                          np.array([_k(x / 6.2, csr) for x in pv("f_rel", 0.02, 4.0)]))
        # ---- filter: key-tracked cutoff, its envelope (deeper with velocity), opened by the dynamic
        f_vel = pv("f_vel", 0.0, 1.0)
        amt = pv("f_amt", 0.0, 8.0, "env", mult=True) * (1.0 - f_vel * (1.0 - vn)) + 1.1 * acc
        fc = (held(pv("cut", 20.0, 20000.0) * (0.98 + 0.04 * u[:, 5])) * (f1 / self.F_REF) ** held(pv("track", 0.0, 1.0))
              * 2.0 ** (held(amt) * envf + held(pv("dyn_oct", 0.0, 4.0)) * (dyn - REF_DYN)) * cutm)
        C[K.R_G] = np.tan(np.pi * np.clip(fc, 16.0, 0.40 * SR) / SR)
        C[K.R_K] = np.clip(4.0 * held(pv("reso", 0.0, 0.97, "reso") + 0.07 * acc), 0.0, 3.88)
        # ---- level
        calg = np.array([self.cal_gain(self.sound_name(e), e.pitch) for e in notes]) * (1.0 + 0.06 * (u[:, 3] - 0.5))
        C[K.R_AMP] = enva * self.level(dyn) * sm(calg[idx], 0.012) * self.base
        f_sub = 0.5 * 440.0 * 2.0 ** ((pitch - 69.0) / 12.0)
        w = smoothstep((f_sub - 27.0) / 14.0)            # the octave-below sine fades out under ~40 Hz ...
        subo = pv("subo", 0.0, 2.0, "sub", mult=True)
        C[K.R_SUBO] = held(subo * w)
        C[K.R_FUND] = held(pv("fund", 0.0, 2.0, "sub", mult=True) + 0.7 * subo * (1.0 - w))   # ... into the fundamental
        # ---- phases are set only in silence, PRE before a note that follows silence
        fi = np.nonzero(fresh)[0]
        rs_idx = np.maximum(on_s[fi] - int(self.PRE * SR), 0).astype(np.int64)
        rs_ph = np.empty((len(fi), 4))
        for j, i in enumerate(fi):
            p1 = u[i, 0]
            p2 = p1 * 2.0 ** (semi2[i] / 12.0)
            d = 0.125 + 0.03 * (u[i, 1] - 0.5)           # the pair starts in quadrature: the beat starts at its mean
            rs_ph[j] = (p1, (p2 - d) % 1.0, (p2 + d) % 1.0, 0.5 * p1)
        y = K.mono_voice(saw, saw_o, saw_n, tri, tri_o, tri_n, np.ascontiguousarray(C), hop, n, rs_idx, rs_ph,
                         self.COMP, D.coef(self.SMOOTH), SR)
        if self.HP_HZ > 0.0:
            y = signal.sosfilt(signal.butter(2, self.HP_HZ, "high", fs=SR, output="sos"), y)
        return self._finish(np.stack([y, y], axis=1))


# ========================================================================================== LEAD
class SynthLead(_MonoSynth):
    """Monophonic lead. `sustain` starts a new attack; `legato` slurs (glide, no new attack) when the note
    follows the previous one within 40 ms. Vibrato comes in on held notes."""
    id = "synth_lead"
    name = "Synth lead (saw, square, soft)"
    ranges = {"sustain": (36, 96), "legato": (36, 96)}
    tail = 0.8
    gamma = 1.2
    base = 0.1
    default_sound = "saw"
    SOUNDS = {
        # bright saw lead: two saws (the second a detuned pair), an open filter with a short bite
        "saw": _sound(saw1=1.0, saw2=0.62, detune=10.0, beat=2.4, cut=2600.0, track=0.55, reso=0.22,
                      f_att=0.004, f_dec=0.28, f_sus=0.35, f_rel=0.12, f_amt=1.7, f_vel=0.6, dyn_oct=1.3,
                      a_att=0.005, a_dec=0.35, a_sus=0.82, a_rel=0.11, glide=0.07,
                      vib=13.0, vib_rate=5.6, vib_delay=0.32, vib_fade=0.35),
        # hollow square lead: pulses at half width (odd harmonics only), a little more resonance
        "square": _sound(pul1=1.0, pul2=0.5, detune=7.0, beat=1.8, pw=0.5, cut=2100.0, track=0.6, reso=0.32,
                         f_att=0.005, f_dec=0.32, f_sus=0.4, f_rel=0.12, f_amt=1.4, f_vel=0.6, dyn_oct=1.2,
                         a_att=0.006, a_dec=0.4, a_sus=0.85, a_rel=0.11, glide=0.07,
                         vib=11.0, vib_rate=5.4, vib_delay=0.34, vib_fade=0.35),
        # soft, sine-like lead: triangles, a low cutoff that follows the keyboard, slower attack, wider vibrato
        "soft": _sound(tri1=1.0, saw1=0.22, tri2=0.4, detune=6.0, beat=1.5, cut=820.0, track=0.85, reso=0.08,
                       f_att=0.012, f_dec=0.4, f_sus=0.5, f_rel=0.16, f_amt=1.0, f_vel=0.5, dyn_oct=1.5,
                       a_att=0.018, a_dec=0.5, a_sus=0.9, a_rel=0.16, glide=0.09,
                       vib=16.0, vib_rate=5.2, vib_delay=0.28, vib_fade=0.4),
    }


# ========================================================================================== BASS
class SynthBass(_MonoSynth):
    """Monophonic analog-style bass. The filter envelope makes the pluck; a sine at the fundamental (and one
    an octave below, from about E2 up) bypasses the filter and holds the bottom; velocities above 96 are
    accents (deeper, shorter filter envelope, a little more resonance). `legato` = slide."""
    id = "synth_bass"
    name = "Synth bass (round, acid, sub)"
    ranges = {"sustain": (24, 72), "legato": (24, 72)}
    tail = 0.5
    gamma = 1.1
    base = 0.1
    default_sound = "round"
    F_REF = 65.4064           # C2
    HP_HZ = 20.0              # the attack of a 33 Hz note throws energy below 20 Hz: -34.6 dB re total without this
    SOUNDS = {
        # round bass: saw + square, a filter pluck that closes onto the low harmonics, a solid fundamental
        "round": _sound(saw1=0.7, pul1=0.45, pul2=0.3, detune=6.0, beat=1.0, cut=250.0, track=0.5, reso=0.16,
                        f_att=0.003, f_dec=0.2, f_sus=0.12, f_rel=0.08, f_amt=2.6, f_vel=0.6, dyn_oct=1.0,
                        a_att=0.003, a_dec=0.6, a_sus=0.75, a_rel=0.08, fund=0.5, subo=0.3, glide=0.06,
                        accent=0.6),
        # resonant "acid" bass: one saw into the ladder near self-oscillation, a deep fast envelope, slides
        # The resting cutoff follows the keyboard at 1.45 x the note (between the first two harmonics) and is NOT
        # moved by velocity or expression: with this much resonance a cutoff that velocity moves lands on a
        # harmonic at one dynamic and beside it at the next, and a louder note measured 3.8 dB quieter than a
        # softer one. Velocity deepens the envelope and raises the level; sweep it with params["cutoff"].
        "acid": _sound(saw1=1.0, cut=94.8, track=1.0, reso=0.82, f_att=0.003, f_dec=0.22, f_sus=0.0,
                       f_rel=0.06, f_amt=3.4, f_vel=0.5, dyn_oct=0.0, a_att=0.003, a_dec=0.8, a_sus=0.6,
                       a_rel=0.06, fund=0.2, glide=0.06, accent=1.0),
        # deep, sub-heavy bass: the fundamental sine carries it, a soft triangle and a trace of saw on top
        "sub": _sound(tri1=0.45, saw1=0.12, cut=150.0, track=0.7, reso=0.05, f_att=0.008, f_dec=0.14,
                      f_sus=0.2, f_rel=0.1, f_amt=1.6, f_vel=0.5, dyn_oct=0.8, a_att=0.010, a_dec=1.2,
                      a_sus=0.85, a_rel=0.12, fund=1.0, glide=0.07, accent=0.4),
    }
