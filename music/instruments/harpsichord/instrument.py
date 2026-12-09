"""Harpsichord (see README.md): a plucked keyboard from the CC0 VCSL recordings.

  harpsichord    five octaves F1 (29) .. F6 (89), every key its own recorded string, its own release recording.

The note speaks at once and decays on its own; at the key's release the damper stops the string and the recorded
release (jack and key falling back) sounds. One articulation, `sustain`: the key is held for `duration`. A
harpsichord has no other touch: a short note is a short duration. Velocity is a FADER, not a finger: level only
(20 log10(velocity / 96) dB), the colour of the pluck does not change, as on the instrument.

params (per note; the same keys can be given once as options to the factory):
  model      "main" (default) | "flemish"       which harpsichord
  register   "8" (default) | "4" | "8+4"        main has one 8'; flemish has 8', 4' and both coupled. The pitch
                                                always names the KEY: register "4" sounds an octave above it.
  release    True (default) | False | gain      the recorded release sound; False (or 0) leaves it out
  detune     cents (default 0)
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))          # music/ (core)
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.resample import resample  # noqa: E402

import harpsichord_cache as HC  # noqa: E402
import harpsichord_dsp as HD  # noqa: E402
import harpsichord_lib as HL  # noqa: E402

LOW, HIGH = 29, 89            # F1 .. F6: the main instrument's 61 keys, each recorded
REF_VELOCITY = 96.0
# damper: seconds for the sound to fall 60 dB once the cloth has landed, by SOUNDING pitch: the decay measured in
# the main instrument's 61 release recordings (calibration.json "damper_fit": medians per octave 0.52, 0.61, 0.49,
# 0.52, 0.43 s from F1 up, 0.34 s at F6; string, soundboard and room together).
T60_DAMP = [(29, 0.55), (41, 0.60), (53, 0.50), (65, 0.50), (77, 0.43), (89, 0.34), (101, 0.30)]
REL_LEN, REL_FADE = 0.35, 0.20   # seconds of the release recording used (97 % of its energy), and its fade-out
REL_FOLLOW_DB = -12.0         # the release sound is at most this much softer after a long-held note
CHOKE = 0.008                  # a key plucked again: the plectrum stops what is left of the string in 8 ms
END_FADE = 0.03
LIMIT_DB = -1.5                # output safety limiter threshold (sample peak), README "Headroom"
STAGGER_4 = (0.006, 0.002)     # coupled 8'+4': the 4' jack plucks 6 ms (+-2, seeded) after the 8'


class Harpsichord(Instrument):
    id = "harpsichord"
    name = "Harpsichord (five octaves; a Flemish 8' + 4' through params)"
    family = "keys"
    ranges = {"sustain": (LOW, HIGH)}
    max_polyphony = 10                 # ten fingers: full chords in both hands
    tail = 1.0

    # per-pluck variation (deterministic per seed and note): the plectrum never leaves the string twice alike
    level_jitter_db = 0.3              # +- dB
    pluck_eq_db = 1.0                  # two peaking filters at random frequencies, +- dB each
    pluck_phase = True                 # two random 2nd-order allpasses: the waveform differs, the spectrum does not

    def __init__(self, calibrating: bool = False, cal: dict | None = None, **options):
        super().__init__(**options)
        self.cal = cal if cal is not None else HL.calibration()
        self.samples = self.cal["samples"]
        self.keys = {ch: {int(k): v for k, v in tab.items()} for ch, tab in self.cal.get("keys", {}).items()}
        self.model_range = {m: tuple(r) for m, r in self.cal.get("ranges", {}).items()}
        self.calibrating = calibrating
        if calibrating:                # measurements of the mean voice: no per-pluck variation, no limiter
            self.level_jitter_db, self.pluck_eq_db, self.pluck_phase = 0.0, 0.0, False
        self.last_gain_reduction_db = 0.0

    # ---- maps ---------------------------------------------------------------------------------------------
    @staticmethod
    def level_db(velocity: float) -> float:
        """Velocity is a fader: amplitude proportional to velocity, 0 dB at 96 (the contract's reference)."""
        return 20.0 * float(np.log10(max(float(velocity), 1.0) / REF_VELOCITY))

    @staticmethod
    def t60_damper(sounding: float) -> float:
        ks, ts = zip(*T60_DAMP)
        return float(np.interp(sounding, ks, ts))

    def describe(self) -> dict:
        d = super().describe()
        d["params"] = {"model": {m: {"registers": list(HL.MODELS[m]["registers"]), "range": list(self.model_range.get(m, (LOW, HIGH)))}
                                 for m in HL.MODELS},
                       "release": "True | False | gain", "detune": "cents"}
        return d

    # ---- validation ---------------------------------------------------------------------------------------
    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            if e.articulation not in self.ranges:
                continue
            model, reg = HL.resolve(e.params, self.options)
            if model not in HL.MODELS:
                out.append(f"{self.id}: params.model '{model}' not available (have {list(HL.MODELS)}) at t={e.start:.2f}")
                continue
            if reg not in HL.MODELS[model]["registers"]:
                out.append(f"{self.id}: model '{model}' has no register '{reg}' (it has {list(HL.MODELS[model]['registers'])}) "
                           f"at t={e.start:.2f}")
                continue
            lo, hi = self.model_range.get(model, (LOW, HIGH))
            if not (lo <= int(round(e.pitch)) <= hi) and (LOW <= e.pitch <= HIGH):
                out.append(f"{self.id}: key {e.pitch} outside the '{model}' model's keyboard {lo}..{hi} at t={e.start:.2f}")
            rel = (e.params or {}).get("release", self.options.get("release", True))
            if not isinstance(rel, (bool, int, float)) or not (0.0 <= float(rel) <= 4.0):
                out.append(f"{self.id}: params.release {rel!r} is not True, False or a gain 0..4 at t={e.start:.2f}")
        return out

    # ---- audio --------------------------------------------------------------------------------------------
    def read(self, sid: str, shift: float, n: int) -> np.ndarray:
        """n samples of a cached recording, played `shift` semitones higher (zeros after its end)."""
        x = HC.load(sid, self.samples)
        step = 2.0 ** (shift / 12.0)
        y = np.zeros((n, 2))
        if abs(step - 1.0) < 1e-9:
            seg = np.asarray(x[:n], dtype=np.float64)
            y[:len(seg)] = seg
            return y
        m = int(min(n, np.floor((len(x) - 1) / step)))
        if m > 0:
            y[:m] = resample(np.asarray(x[: min(len(x), int(m * step) + 80)]), step, out_len=m, start=0.0)
        return y

    def voice(self, e, choir: str, model: str, jit: np.ndarray, choke_t: float | None, late: float = 0.0,
              key_release: bool = True) -> np.ndarray:
        """One string: the pluck, its natural decay while the key is held, the damper and the release sound.
        `late` (s) delays the pluck inside the note (the 4' jack of a coupled registration); `key_release` is
        False for that second jack: one key comes back, so one release recording sounds."""
        k = int(round(e.pitch))
        ent = self.keys[f"{model}/{choir}"][k]
        sounding = k + HL.MODELS[model]["choirs"][choir]["transpose"]
        prm = e.params or {}
        cents = 100.0 * (e.pitch - k) + float(prm.get("detune", self.options.get("detune", 0.0))) + ent.get("fine_cents", 0.0)
        shift = ent["shift"] + cents / 100.0
        gate = max(0.004, float(e.duration) - late)
        t60 = self.t60_damper(sounding)
        n_gate = int(round(gate * SR))
        n = n_gate + int(min(self.tail - late - 0.01, max(1.4 * t60, REL_LEN)) * SR)
        choked = choke_t is not None and choke_t * SR < n
        if choked:
            n = min(n, max(8, int(choke_t * SR) + int(CHOKE * SR)))
        y = self.read(ent["sus"], shift, n)
        if n > n_gate:
            y[n_gate:] *= HD.damper(n - n_gate, t60)[:, None]
        y *= 10 ** ((ent["gain_db"] + self.level_jitter_db * jit[0]) / 20.0)
        rel = prm.get("release", self.options.get("release", True))
        g_rel = (float(rel) if not isinstance(rel, bool) else (1.0 if rel else 0.0)) if key_release else 0.0
        if g_rel > 0.0 and ent.get("rel") and n > n_gate and (not choked or choke_t * SR > n_gate + 0.03 * SR):
            # the key comes back: the recorded release of this string (jack, cloth, key), tuned like its note
            nr = min(n - n_gate, int(REL_LEN * SR))
            ry = self.read(ent["rel"], ent.get("rel_shift", 0.0) + cents / 100.0, nr)
            # ... its level follows, by half (in dB) and by REL_FOLLOW_DB at most, how far the string had died away:
            # part of the sound is the cloth stopping a moving string, part is wood and does not care
            w = max(1, min(n_gate, int(0.05 * SR)))
            ref = np.sqrt(np.mean(y[: min(n_gate, int(0.3 * SR))] ** 2) + 1e-20)
            at_off = np.sqrt(np.mean(y[n_gate - w:n_gate] ** 2) + 1e-20)
            rho = float(np.clip((at_off / ref) ** 0.5, 10 ** (REL_FOLLOW_DB / 20.0), 1.0))
            renv = np.full(nr, g_rel * rho * 10 ** (ent.get("rel_gain_db", 0.0) / 20.0))
            nf = min(nr, int(REL_FADE * SR))
            renv[nr - nf:] *= HD.cos_out(nf)
            y[n_gate:n_gate + nr] += ry * renv[:, None]
        sos = self.pluck_sos(jit, 440.0 * 2.0 ** ((sounding - 69.0) / 12.0))
        if sos is not None:
            y = HD.apply_sos(y, sos)
        nf = min(n, int((CHOKE if choked else END_FADE) * SR))
        y[n - nf:] *= HD.cos_out(nf)[:, None]         # after the filters: the voice ends on exactly zero
        if e.expr:                          # a volume curve only: a plucked string cannot swell
            pts = np.asarray(e.expr, dtype=float)
            tb = np.arange(0, n + 256, 256) / SR
            gx = np.interp(np.minimum(tb + late, e.duration), pts[:, 0], pts[:, 1])
            y *= np.interp(np.arange(n), tb * SR, gx)[:, None]
        return y * 10 ** (self.level_db(e.velocity) / 20.0)

    def pluck_sos(self, jit: np.ndarray, f0: float):
        """Pluck-to-pluck variation: where the quill leaves the string changes the balance of the partials a
        little (two peaking filters, 150 Hz..6 kHz) and their phases (two allpasses: one placed among the string's
        own low partials, 0.6..4 x f0, one between 150 Hz and 3 kHz). The waveform of every pluck differs, the
        string's spectrum, its voice, stays."""
        out = []
        for j in (1, 3):
            g = self.pluck_eq_db * float(jit[j + 1])
            if abs(g) > 0.02:
                out.append(HD.peak(float(np.exp(np.log(150.0) + np.log(40.0) * (0.5 + 0.5 * jit[j]))), 1.0, g))
        if self.pluck_phase:
            out.append(HD.allpass2(float(0.6 * f0 * np.exp(np.log(4.0 / 0.6) * (0.5 + 0.5 * jit[5]))), 0.75 + 0.25 * jit[6]))
            out.append(HD.allpass2(float(np.exp(np.log(150.0) + np.log(20.0) * (0.5 + 0.5 * jit[8]))), 0.75 + 0.25 * jit[9]))
        return np.concatenate(out, axis=0) if out else None

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        base = int(rng.integers(0, 2 ** 62))             # one draw: every note then has its own random stream
        plan = []                                        # (note, model, choir, index of the choir, key)
        for e in notes:
            model, reg = HL.resolve(e.params, self.options)
            for ci, choir in enumerate(HL.MODELS[model]["registers"][reg]):
                plan.append((e, model, choir, ci, int(round(e.pitch))))
        nxt: dict = {}                                   # string -> start of its next pluck (walking backwards)
        chokes = [None] * len(plan)
        for i in range(len(plan) - 1, -1, -1):
            e, model, choir, ci, k = plan[i]
            chokes[i] = nxt.get((model, choir, k))
            nxt[(model, choir, k)] = e.start
        for i, (e, model, choir, ci, k) in enumerate(plan):
            choke = None if chokes[i] is None else chokes[i] - e.start
            if choke is not None and choke <= 0.0:
                continue                                 # the same string at the same instant: one pluck
            jit = np.random.default_rng([base, k, int(round(e.start * SR)), sum(map(ord, model + choir))]).uniform(-1.0, 1.0, 10)
            late = (STAGGER_4[0] + STAGGER_4[1] * jit[7]) if ci > 0 else 0.0
            y = self.voice(e, choir, model, jit, None if choke is None else choke - late, late, key_release=ci == 0)
            s0 = int(round((e.start + late) * SR))
            m = min(len(y), n - s0)
            if m > 0:
                out[s0:s0 + m] += y[:m]
        if self.calibrating:
            self.last_gain_reduction_db = 0.0
            return out
        out, self.last_gain_reduction_db = HD.safety_limiter(out, thr_db=LIMIT_DB)
        return out


INSTRUMENTS = {
    "harpsichord": lambda **kw: Harpsichord(**kw),
}
