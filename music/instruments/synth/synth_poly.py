"""synth_poly.py - the polyphonic synths: synth_keys and synth_strings. Procedural, our own code.

synth_keys      one voice per note; three sounds:
                  pluck   analog: a saw/square oscillator with a detuned pair into a resonant 24 dB low-pass
                          with a fast, velocity-scaled envelope; decays like a struck string
                  epiano  FM electric piano: a 1:1 pair (the body; its index, and so its brightness, falls after
                          the attack and rises with velocity) and a 1:14 pair (the tine's "tick")
                  bell    FM bell: one pair in the ratio 1 : 3.5 (partials at 1, 2.5, 4.5, 6, 8 ... x the note)
                The FM is computed as its partials (synth_kernels.fm_partials) and summed as sines, so there is
                nothing above 19.5 kHz to fold back.
synth_strings   string machine: per note a saw, a mirrored detuned pair, and three copies of the saw whose phase
                is modulated like the three delay lines of an ensemble chorus (two LFOs, 0.63 and 6.1 Hz, three
                phases 120 degrees apart, the same for every note); 24 dB low-pass that opens with the dynamic;
                slow attack and release.
The oscillator voices (pluck, strings) are synth_kernels.osc_voice: the dark pad's voice structure on
longer tables, so the low notes are as clean as the high ones.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import signal

from core import SR
from core.events import NoteEvent
from core.theory import midi_to_hz

import synth_dsp as D
import synth_kernels as K
from synth_common import SongSynth, bend, cents_for_beat, curve, expr, param

_E5 = math.exp(-5.0)


def _release(tc: np.ndarray, t_off: float, rel: float) -> np.ndarray:
    """1 until t_off, then an exponential that lands exactly on 0 after `rel` seconds."""
    x = np.clip((tc - t_off) / rel, 0.0, 1.0)
    return (np.exp(-5.0 * x) - _E5) / (1.0 - _E5)


def _round_off(g: np.ndarray, tc: np.ndarray, t_off: float, csr: float, tau: float = 0.0015) -> np.ndarray:
    """Round the corner where the release begins: two one-poles from the last control point BEFORE the
    note-off on (starting on the corner itself leaves one step at the full release slope: a tick that
    measured 28 dB on a low electric-piano note). Continuous slope, no tick."""
    i0 = int(np.searchsorted(tc, t_off)) - 1
    if 0 <= i0 < len(g) - 1:
        c = D.coef(tau, csr)
        g = g.copy()
        g[i0:] = D.smooth1(D.smooth1(g[i0:], c, float(g[i0])), c, float(g[i0]))
    return g


# ========================================================================================== KEYS
class SynthKeys(SongSynth):
    """Polyphonic keys. Velocity sets level and brightness; the sound decays while the key is held and is
    damped when it is released; `expr` scales level (and a little brightness) of a held note."""
    id = "synth_keys"
    name = "Synth keys (pluck, FM electric piano, FM bell)"
    ranges = {"sustain": (36, 96)}
    max_polyphony = 10
    tail = 1.5
    gamma = 1.4
    gamma_hi = 0.9            # above velocity 96 a harder touch is mostly brighter: struck chords keep their headroom
    base = 0.1
    default_sound = "pluck"
    SOUNDS = {
        "pluck": dict(kind="analog", pair=0.38, square=0.35, detune=9.0, beat=1.8, reso=1.5,
                      cut_lo=1.5, cut_vel=2.2, env_lo=1.5, env_vel=10.0, env_tau=0.085,
                      w1=0.5, tau1=0.22, tau2=1.5, release=0.35),
        "epiano": dict(kind="fm", base=1, release=0.25, beat_amt=0.06, beat_cents=0.8, tremolo=0.25,
                       w1=0.3, tau1=0.45, tau2=3.0,
                       ops=[  # (carrier, modulator, modulator phase, level, index at attack lo/vel, held lo/vel, index tau, level tau)
                           dict(c=1, m=1, phase=math.pi / 2, level=1.0, ia=(0.7, 2.3), isus=(0.3, 0.8), itau=0.32, ltau=0.0),
                           dict(c=1, m=14, phase=0.0, level=0.55, ia=(0.25, 0.95), isus=(0.2, 0.5), itau=0.2, ltau=0.16),
                       ]),
        "bell": dict(kind="fm", base=2, release=0.9, beat_amt=0.12, beat_cents=1.3, tremolo=0.0,
                     w1=0.3, tau1=0.55, tau2=3.6,
                     ops=[dict(c=2, m=7, phase=0.0, level=1.0, ia=(0.6, 1.5), isus=(0.22, 0.3), itau=0.9, ltau=0.0)]),
    }
    WIDEN_TAPS = [(0.0061, 0.30), (0.0127, -0.20)]      # bus M/S widener (synth_dsp.ms_widen): mono fold-down unchanged
    WIDEN_HP = 300.0
    TREM_HZ = 4.6

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        trem_phase = 2 * np.pi * rng.random()            # one tremolo for the whole part
        for e in notes:
            u = rng.random(16)                           # fixed draw count per note
            S = self.SOUNDS[self.sound_name(e)]
            if S["kind"] == "analog":
                self._analog(e, u, S, out, n)
            else:
                self._fm(e, u, S, out, n, trem_phase)
        out = D.ms_widen(out, self.WIDEN_TAPS, 0.6 * float(self.options.get("width", 1.0)), self.WIDEN_HP)
        return self._finish(out)

    # ---- shared ------------------------------------------------------------------------------------
    def _span(self, e: NoteEvent, S: dict, n: int):
        s = int(round(e.start * SR))
        rel = param(e, "release", S["release"], 0.03, self.tail - 0.1)
        dur_n = max(1, int(round(e.duration * SR)))
        nv = min(n - s, dur_n + int(round(rel * SR)))
        return s, rel, dur_n, nv

    @staticmethod
    def _decay(tc, pitch, S, u, scale):
        """Natural two-rate decay; lower notes ring longer (the time constants halve every 2.5 octaves up)."""
        ks = 2.0 ** (-(pitch - 60.0) / 30.0) * scale * (0.95 + 0.1 * u)
        return S["w1"] * np.exp(-tc / (S["tau1"] * ks)) + (1.0 - S["w1"]) * np.exp(-tc / (S["tau2"] * ks))

    # ---- analog pluck --------------------------------------------------------------------------------
    def _analog(self, e, u, S, out, n):
        s, rel, dur_n, nv = self._span(e, S, n)
        if nv <= 0:
            return
        hop = 8
        csr = SR / hop
        nc = nv // hop + 2
        tc = np.arange(nc) / csr
        t_off = dur_n / SR
        f0 = midi_to_hz(e.pitch)
        vn = float(np.clip((e.velocity - 1.0) / 126.0, 0.0, 1.0))
        width = param(e, "width", 1.0, 0.0, 1.0)
        ex = expr(e, tc)
        # centre + a mirrored, weaker pair: the detune beats and thickens but cannot pull the pitch
        det = min(S["detune"], cents_for_beat(f0, S["beat"])) * (0.9 + 0.2 * u[2]) * param(e, "detune", 1.0, 0.0, 3.0)
        cents = (u[1] - 0.5) * 1.6 + 100.0 * bend(e, tc)
        freqs = f0 * 2.0 ** (np.array([cents, cents - det / 2, cents + det / 2]) / 1200.0)
        fmax = float(freqs.max())
        ph_c, ph_d = u[3], 0.04 * (u[4] - 0.5)           # the pair starts (almost) in phase: even, firm attacks
        phases = np.array([ph_c, ph_c - ph_d, ph_c + ph_d])
        amps = np.array([1.0, S["pair"], S["pair"]])
        wl = np.array([0.5, 0.5 + 0.3 * width, 0.5 - 0.3 * width])
        # filter: key-tracked, velocity opens it and deepens its fast envelope; expression closes it a little
        fc = (f0 * (S["cut_lo"] + S["cut_vel"] * vn) * (0.97 + 0.06 * u[5]) * curve(e, "cutoff", tc, 1.0, 0.05, 16.0)
              * (1.0 + (S["env_lo"] + S["env_vel"] * vn ** 1.3) * param(e, "env", 1.0, 0.0, 3.0) * (0.96 + 0.08 * u[6])
                 * np.exp(-tc / (S["env_tau"] * (0.96 + 0.08 * u[7]))))
              * (0.55 + 0.45 * ex))
        # amplitude: 2 ms attack, natural decay while held, release from note-off
        env = self._decay(tc, e.pitch, S, u[0], param(e, "decay", 1.0, 0.1, 8.0))
        env *= 0.5 - 0.5 * np.cos(np.pi * np.clip(tc / 0.002, 0.0, 1.0))
        env *= ex
        env = np.where(tc < t_off, env, np.interp(t_off, tc, env) * _release(tc, t_off, rel))
        g = _round_off(env, tc, t_off, csr) * (self.level(e.velocity / 127.0) * self.cal_gain(self.sound_name(e), e.pitch) * self.base
                                           * (1.0 + 0.06 * (u[9] - 0.5)))
        yl, yr = K.osc_voice(K.note_table("saw", fmax), np.ascontiguousarray(freqs), amps, wl, phases, S["square"],
                             np.ones(nc), fc, g, param(e, "reso", S["reso"], 0.5, 8.0), 0.707, hop, nv, SR)
        out[s:s + nv, 0] += yl
        out[s:s + nv, 1] += yr

    # ---- FM electric piano and bell --------------------------------------------------------------------
    def _fm(self, e, u, S, out, n, trem_phase):
        s, rel, dur_n, nv = self._span(e, S, n)
        if nv <= 0:
            return
        hop = 16
        csr = SR / hop
        nc = nv // hop + 2
        tc = np.arange(nc) / csr
        t_off = dur_n / SR
        vn = float(np.clip((e.velocity - 1.0) / 126.0, 0.0, 1.0))
        ex = expr(e, tc)
        fb = midi_to_hz(e.pitch) * 2.0 ** ((u[1] - 0.5) * 1.6 / 1200.0) / S["base"]    # the frequency all partials are multiples of
        k_max = int(D.F_LIMIT // fb)
        bright = param(e, "bright", 1.0, 0.0, 2.0) * (0.97 + 0.06 * u[5])
        # less index high up (as FM pianos are scaled): the top octaves stay round, the low ones growl
        ksc = float(np.clip(1.12 - (e.pitch - 60.0) / 70.0, 0.5, 1.3))
        dec = param(e, "decay", 1.0, 0.1, 8.0)
        acc: dict = {}
        for op in S["ops"]:
            ia = (op["ia"][0] + op["ia"][1] * vn ** 1.2) * ksc * bright
            isus = (op["isus"][0] + op["isus"][1] * vn) * ksc * bright
            index = (isus + (ia - isus) * np.exp(-tc / (op["itau"] * dec))) * (0.6 + 0.4 * ex)
            lvl = op["level"] * (0.35 + 0.65 * vn if op["ltau"] else 1.0)
            if op["ltau"]:
                lvl = lvl * np.exp(-tc / op["ltau"])
            for k, (a, b) in K.fm_partials(op["c"], op["m"], index, k_max, op["phase"]).items():
                if k not in acc:
                    acc[k] = [np.zeros(nc), np.zeros(nc)]
                acc[k][0] += a * lvl
                acc[k][1] += b * lvl
        ks = np.array(sorted(acc), dtype=np.int64)
        # each partial beats as if a weaker mirrored pair of the whole sound ran +-beat_cents beside it: a slow
        # shimmer that is faster on higher partials and never moves the pitch. Every note starts the beat at
        # its maximum, as two modes struck together do: with a random start phase a low note, whose beat takes
        # many seconds, was simply up to 3 dB louder or 6 dB softer than the same note before it (10 repeats of
        # a D2 bell spread over 5.6 dB). The beat is never slower than 0.1 Hz per partial number, so low notes
        # move too.
        df = max(fb * (2.0 ** (S["beat_cents"] / 1200.0) - 1.0), 0.1) * (0.85 + 0.3 * u[2])
        b2 = 2.0 * S["beat_amt"]
        tap = K.partial_taper(ks * fb)
        A = np.empty((len(ks), nc))
        B = np.empty((len(ks), nc))
        for j, k in enumerate(ks):
            m = tap[j] * (1.0 + b2 * np.cos(2 * np.pi * k * df * tc)) / (1.0 + b2)
            A[j] = acc[int(k)][0] * m
            B[j] = acc[int(k)][1] * m
        # amplitude: 2 ms attack, natural decay while held, damped from note-off
        env = self._decay(tc, e.pitch, S, u[0], dec)
        env *= 0.5 - 0.5 * np.cos(np.pi * np.clip(tc / 0.002, 0.0, 1.0))
        env *= ex
        env = np.where(tc < t_off, env, np.interp(t_off, tc, env) * _release(tc, t_off, rel))
        g = _round_off(env, tc, t_off, csr) * (self.level(e.velocity / 127.0) * self.cal_gain(self.sound_name(e), e.pitch)
                                           * self.base * (1.0 + 0.06 * (u[9] - 0.5)))
        # place: low notes a little left, high ones right; the electric piano's tremolo moves it between the
        # speakers. Left = g (1 + p), right = g (1 - p): the mono sum is g, whatever p does.
        width = param(e, "width", 1.0, 0.0, 1.0)
        pan = -0.22 * float(np.clip((e.pitch - 66.0) / 30.0, -1.0, 1.0)) * width
        trem = param(e, "tremolo", S["tremolo"], 0.0, 0.9)
        p = pan + trem * np.sin(2 * np.pi * self.TREM_HZ * (s / SR + tc) + trem_phase)
        yl, yr = K.additive_voice(fb, ks, np.ascontiguousarray(A), np.ascontiguousarray(B), g * (1.0 + p), g * (1.0 - p),
                                  hop, nv, float(u[8]), SR)
        out[s:s + nv, 0] += yl
        out[s:s + nv, 1] += yr


# ========================================================================================== STRINGS
class SynthStrings(SongSynth):
    """Polyphonic string machine, one voice per note; the ensemble moves all notes together."""
    id = "synth_strings"
    name = "Synth strings (string machine with ensemble)"
    ranges = {"sustain": (36, 96), "pad": (36, 96)}
    max_polyphony = 8
    tail = 1.8
    gamma = 1.0               # like the dark pad: velocity is mostly colour, 8-note chords keep their headroom
    base = 0.1
    default_sound = "strings"
    SOUNDS = {"strings": dict(pair=0.13, tap=0.24, detune=9.0, beat=1.8)}
    ATTACK = 0.32             # s, a long note; a short one gets 40 % of its length
    RELEASE = 1.2
    PAIR_REL = 0.2            # s: the detuned and modulated copies fade first after note-off (no re-swell)
    HOP = 32
    ENS = ((0.63, 6.0), (6.1, 7.0))                      # ensemble LFOs: (Hz, peak detune of a copy in cents)
    PAN = np.array([0.0, 0.4, -0.4, 0.5, 0.0, -0.5])     # centre, the pair, the three ensemble copies
    WIDEN_TAPS = [(0.0089, 0.36), (0.0197, -0.26), (0.0311, 0.16)]   # bus M/S widener: mono fold-down unchanged
    WIDEN_HP = 200.0
    _HP = signal.butter(2, 40.0, "high", fs=SR, output="sos")

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        lfo_ph = 2 * np.pi * rng.random(2)               # the ensemble is one machine: the same for every note
        for e in notes:
            self._voice(e, rng.random(16), lfo_ph, out, n)
        out = signal.sosfilt(self._HP, out, axis=0)
        out = D.ms_widen(out, self.WIDEN_TAPS, 0.7 * float(self.options.get("width", 1.0)), self.WIDEN_HP,
                         wobble=(0.05, 0.3))
        return self._finish(out)

    def _voice(self, e, u, lfo_ph, out, n):
        S = self.SOUNDS[self.sound_name(e)]
        s = int(round(e.start * SR))
        att = param(e, "attack", min(self.ATTACK, max(0.04, 0.4 * e.duration)), 0.01, 6.0) * (0.94 + 0.12 * u[0])
        rel = param(e, "release", self.RELEASE, 0.1, self.tail - 0.1)
        ens = param(e, "ensemble", 1.0, 0.0, 2.0)
        width = param(e, "width", 1.0, 0.0, 1.0)
        dur_n = max(1, int(round(e.duration * SR)))
        nv = min(n - s, dur_n + int(round(rel * SR)))
        if nv <= 0:
            return
        hop = self.HOP
        csr = SR / hop
        nc = nv // hop + 2
        tc = np.arange(nc) / csr
        t_abs = s / SR + tc
        t_off = dur_n / SR
        f0 = midi_to_hz(e.pitch)
        cents = (u[8] - 0.5) * 0.8 + 100.0 * bend(e, tc)
        fcen = f0 * 2.0 ** (cents / 1200.0)
        spread = min(S["detune"], cents_for_beat(f0, S["beat"])) * (0.9 + 0.2 * u[1]) * param(e, "detune", 1.0, 0.0, 3.0)
        freqs = [fcen, fcen * 2.0 ** (-spread / 2400.0), fcen * 2.0 ** (spread / 2400.0)]
        ph_c = u[2]
        ph_d = 0.125 + 0.03 * (u[3] - 0.5)               # the pair starts in quadrature: the beat starts at its mean
        phases = [ph_c, ph_c - ph_d, ph_c + ph_d]
        # the ensemble: three copies of the centre saw, each delayed by d_i(t) = sum_j A_j sin(w_j t + phi_j +
        # i 120 deg). A delayed oscillator is the oscillator at frequency f (1 - d_i'(t)); its mean frequency is
        # exactly f, and the table is chosen for the highest frequency a copy reaches
        for i in range(3):
            dev = np.zeros(nc)
            d0 = 0.0
            for j, (hz, peak_cents) in enumerate(self.ENS):
                w = 2 * np.pi * hz
                amp = ens * (2.0 ** (peak_cents / 1200.0) - 1.0)          # A_j w_j
                arg = w * t_abs + lfo_ph[j] + i * 2 * np.pi / 3
                dev += amp * np.cos(arg)
                d0 += amp / w * math.sin(arg[0])
            freqs.append(fcen * (1.0 - dev))
            phases.append(ph_c - f0 * d0)
        freqs = np.ascontiguousarray(np.array(freqs))
        fmax = float(freqs.max())
        amps = np.array([1.0, S["pair"], S["pair"], S["tap"] * min(ens, 1.2), S["tap"] * min(ens, 1.2), S["tap"] * min(ens, 1.2)])
        wl = 0.5 + self.PAN * width
        # dynamics (velocity x expression), smoothed: level and cutoff
        dyn = D.smooth1(np.asarray(e.dynamic_at(tc), dtype=float), D.coef(0.04, csr), float(e.dynamic_at(0.0)))
        x_rel = np.clip((tc - t_off) / rel, 0.0, 1.0)
        open_ = (0.7 + 0.3 * (0.5 - 0.5 * np.cos(np.pi * np.clip(tc / (att * 1.5), 0.0, 1.0)))) * (1.0 - 0.2 * x_rel)
        fc = ((200.0 + f0 * (1.6 + 9.0 * dyn ** 1.5)) * curve(e, "cutoff", tc, 1.0, 0.05, 16.0) * open_
              * (0.95 + 0.1 * u[6]))
        env = 0.5 - 0.5 * np.cos(np.pi * np.clip(tc / att, 0.0, 1.0))
        at_off = 0.5 - 0.5 * math.cos(math.pi * min(t_off / att, 1.0))
        env = _round_off(np.where(tc < t_off, env, at_off * _release(tc, t_off, rel)), tc, t_off, csr, 0.004)
        g = self.level(dyn) * env * self.cal_gain(self.sound_name(e), e.pitch) * self.base * (1.0 + 0.06 * (u[7] - 0.5))
        pairw = np.where(tc < t_off, 1.0, np.exp(-np.maximum(tc - t_off, 0.0) / self.PAIR_REL))
        yl, yr = K.osc_voice(K.note_table("saw", fmax), freqs, amps, wl, np.array(phases), 0.0, pairw, fc, g,
                             1.1, 0.707, hop, nv, SR)
        out[s:s + nv, 0] += yl
        out[s:s + nv, 1] += yr
