"""GRAVELUCK pianos (see README.md):

  piano_concert   a full, clear concert grand (VCSL Steinway B, close mics, pedal-down sustains)
  piano_felt      the intimate, dark 'felt piano' derived from the same piano's soft layers: felt-hammer
                  low-pass that tracks the dynamic, softened hammer transient, warm low end, louder action noise

  piano_kawai     a second concert grand (VCSL Kawai, player's seat, pedal-up recordings at their natural level)
  piano_upright   a living-room upright (Knight); params.honky = its unison strings out of tune (honky-tonk)

Articulations (all): sustain (key + implied sustain pedal held for `duration`, then the dampers fall),
staccato (key released after ~half the written length, at most 0.18 s; pedal up). Range A0 (21) .. C8 (108).
`expr` is a volume curve only (a piano cannot swell a struck note); the strike's timbre comes from velocity.
params: {"detune": cents} (optional fine tuning, default 0); piano_kawai and piano_upright also take
{"pedal": 0..1.5, "honky": 0..2, "honky_seed": n} (class ModelPiano below, README "The newer pianos").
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
from core.theory import midi_to_hz  # noqa: E402

import piano_dsp as PD  # noqa: E402
import piano_lib as PL  # noqa: E402
import piano_models as PM  # noqa: E402

LOW, HIGH = 21, 108
DAMPER_TOP = 89          # F6: a grand's strings above this have no dampers - they ring out naturally
REL_TOP = 86             # highest key with a recorded release (damper) noise
OPEN_FC = 25000.0        # a darkening low-pass at/above this is bypassed (zones open up toward FC_TOP)
FC_TOP = 30000.0
# damper decay (T60 after the damper lands, seconds) by key: bass strings are heavy and damp slowly
T60_DAMP = [(21, 1.8), (33, 1.2), (45, 0.7), (57, 0.45), (69, 0.32), (81, 0.25), (89, 0.3)]
T60_UNDAMPED_EXTRA = 1.6  # undamped top strings: extra decay after note-off so the ring fits the tail
LIMIT_DB = -1.4           # output safety limiter threshold (sample peak), see README "Headroom"
REL_LEN, REL_FADE = 0.28, 0.14   # s of the release recording used (damper landing), and its fade-out


class Piano(Instrument):
    family = "keys"
    ranges = {"sustain": (LOW, HIGH), "staccato": (LOW, HIGH)}
    max_polyphony = 10
    tail = 3.0

    # ---- voicing (subclasses override) --------------------------------------------------------------------
    # dynamic d = velocity/127 at which each recorded layer is 'pure', per sample set. The pedal-down (Sus) layers
    # were recorded mp / mf / f; the pedal-up (NoSus) ones span pp / mp / f (measured brightness above 3 kHz:
    # Sus -29 / -22 / -20 dB, NoSus -55 / -35 / -24 dB at C3..D5), so they sit at different velocities. The NoSus
    # pp layer is 20-30 dB darker than its mp layer - too far apart to hand over smoothly - and is not used:
    # staccato below mp is the mp layer darkened (pp_fc), like the sustain below its softest layer.
    layer_pos = {"Sus": {2: 0.32, 3: 0.60, 4: 0.88}, "NoSus": {3: 0.40, 4: 0.82}}
    pp_fc = 900.0                               # darkening low-pass at d = 0 (below the softest layer)
    gamma = (1.8, 1.3)                          # level exponent below / above velocity 96 (dB = 20 g log10(v/96))
    damper_mul = 1.0                            # damper decay time multiplier
    rel_db = 0.0                                # release-noise level relative to the recording
    attack_ms = (0.2, 0.2)                      # onset ramp at d = 1 / d = 0
    level_jitter_db = 0.3                       # per-strike variation (deterministic per seed)
    bright_jitter = 0.02                        # per-strike variation of the timbre dynamic
    strike_eq_db = 1.5                          # per-strike partial-balance variation (two random peaks, +-dB)
    strike_phase = True                         # per-strike random allpass (waveform decorrelation)
    soften, soften_tau = 0.0, 0.03              # onset softening depth (0..1, at d = 0) and its time constant (s)
    ff_shelf_db = 3.5                           # high-shelf boost (3 kHz) reached at velocity 127 (above the top layer)

    def __init__(self, calibrating: bool = False, **options):
        super().__init__(**options)
        self.cal = PL.calibration()
        self.samples = self.cal["samples"]
        trims = {} if calibrating else self.cal.get("trim_db", {}).get(self.id, {})
        self.trims = {int(k): float(v) for k, v in trims.items()}
        self.fc_match = {(3, 4): {int(k): v for k, v in self.cal["layer_match"]["fc43"].items()},
                         (2, 3): {int(k): v for k, v in self.cal["layer_match"]["fc32"].items()}}
        self.matches = self.cal.get("match", {}).get(self.id, {})
        self.force = None              # calibration hook: (layer, fc, gain_db) overrides the timbre map
        self.keys: dict[tuple[str, int], list[int]] = {}
        for r in self.samples.values():
            if not r.get("excluded"):
                self.keys.setdefault((r["set"], r["vl"]), []).append(r["key"])
        for v in self.keys.values():
            v.sort()
        self.calibrating = calibrating
        if calibrating:                       # measurements of the mean voice: no per-strike variation
            self.strike_eq_db, self.strike_phase = 0.0, False
        self.fine = {} if calibrating == "fine" else self.cal.get("fine_cents", {})
        self.last_gain_reduction_db = 0.0

    # ---- maps ---------------------------------------------------------------------------------------------
    def level_db(self, velocity: float) -> float:
        g = self.gamma[0] if velocity <= 96 else self.gamma[1]
        return 20.0 * g * np.log10(max(velocity, 1.0) / 96.0)

    def t60_damper(self, k: int) -> float:
        ks, ts = zip(*T60_DAMP)
        return float(np.interp(k, ks, ts)) * self.damper_mul

    def layer_for(self, d: float, sset: str = "Sus") -> tuple[int, object, float]:
        """(layer used, the layer below it or None / 'ff', position 0..1 inside the zone) for strike dynamic d."""
        pos = self.layer_pos[sset]
        ls = sorted(pos)
        if d <= pos[ls[0]]:
            return ls[0], None, d / pos[ls[0]]
        for lo, hi in zip(ls[:-1], ls[1:]):
            if d <= pos[hi]:
                return hi, lo, (d - pos[lo]) / (pos[hi] - pos[lo])
        return ls[-1], "ff", (d - pos[ls[-1]]) / max(1e-6, 1.0 - pos[ls[-1]])

    def match(self, sset: str, lo: int, hi: int, r: int, k: int) -> tuple[float, float, int]:
        """Low-pass cutoff, gain (dB) and filter order (1: 6 dB/oct, 2: two cascaded 1st-order poles) that make
        layer `hi` of sample key r sound like layer `lo` at the switch point (fit per instrument, set and sample in
        calibration: equal brightness and loudness)."""
        m = self.matches.get(f"{sset}/{lo}{hi}/{r}")
        if m is not None:
            return float(m[0]), float(m[1]), int(m[2]) if len(m) > 2 else 1
        tab = self.fc_match.get((lo, hi))
        return (float(tab[int(np.clip(k, LOW, HIGH))]) if tab else FC_TOP), 0.0, 1

    def timbre(self, sset: str, k: int, r: int, layer: int, lo, frac: float) -> tuple[float, float, float, int]:
        """Darkening low-pass cutoff, gain (dB) and ff shelf (dB) for a strike inside a layer zone. Layers switch at
        their nominal positions; inside a zone the upper layer is darkened toward the lower one (and its loudness
        matched), opening up continuously toward its own position: brightness follows velocity smoothly without
        the phasing of crossfading two recordings of a struck string. Below the softest layer it keeps darkening
        (pp); above the loudest an ff high shelf brightens further."""
        if lo is None:
            return self.pp_fc * (FC_TOP / self.pp_fc) ** frac, 0.0, 0.0, 1
        if lo == "ff":
            # brighter than the loudest recording: a 3 kHz shelf, fading out over the top two octaves, whose
            # strike transients are already the brightest (and would only add peak, not tone)
            return FC_TOP, 0.0, self.ff_shelf_db * frac * float(np.clip((108 - k) / 24.0, 0.0, 1.0)), 1
        fcm, gm, order = self.match(sset, lo, layer, r, k)
        return fcm * (FC_TOP / fcm) ** frac, gm * (1.0 - frac), 0.0, order

    def sample_keys(self, sset: str, layer: int, k: float) -> list[int]:
        ks = self.keys[(sset, layer)]
        dist = [abs(r - k) for r in ks]
        m = min(dist)
        return [r for r, dd in zip(ks, dist) if dd <= m + 1e-6]

    def rel_key(self, layer: int, k: float) -> int:
        ks = self.keys[("Rel", layer)]
        return min(ks, key=lambda r: (abs(r - k), r))

    # ---- tone chain (subclasses extend) -----------------------------------------------------------------
    def tone_sos(self, k: int, d: float, fc_dark: float, shelf_db: float = 0.0, order: int = 1) -> list[np.ndarray]:
        out = [PD.lp1(fc_dark)] * order if fc_dark < OPEN_FC else []
        if shelf_db > 0.05:
            out.append(PD.biquad("highshelf", 3000.0, 0.6, shelf_db))
        return out

    def strike_eq(self, jit: np.ndarray) -> list[np.ndarray]:
        """Per-strike variation (hammer contact point, felt state, the phase at which the unison strings start):
        two gentle peaking filters at random frequencies (120 Hz..5 kHz, +-strike_eq_db) change the partial balance
        a little, and a random 2nd-order allpass (150 Hz..3 kHz) changes the relative phases of the partials - the
        waveform of each strike differs while its spectrum (the key's voice) stays. Deterministic per seed."""
        out = []
        for j in (2, 4):
            f = float(np.exp(np.log(120.0) + (np.log(5000.0) - np.log(120.0)) * jit[j]))
            g = self.strike_eq_db * float(jit[j + 1])
            if abs(g) > 0.02:
                out.append(PD.biquad("peak", f, 1.0, g))
        if self.strike_phase:
            f = float(np.exp(np.log(150.0) + (np.log(3000.0) - np.log(150.0)) * jit[6]))
            out.append(PD.allpass2(f, 0.5 + 0.5 * jit[7]))
        return out

    # ---- audio --------------------------------------------------------------------------------------------
    @staticmethod
    def read(sid: str, shift: float, n: int) -> np.ndarray:
        x = PL.load(sid)
        step = 2.0 ** (shift / 12.0)
        if abs(step - 1.0) < 1e-9:
            y = np.zeros((n, 2))
            seg = np.asarray(x[:n], dtype=np.float64)
            y[:len(seg)] = seg
            return y
        need = min(len(x), int(n * step) + 80)
        return resample(np.asarray(x[:need]), step, out_len=n, start=0.0).astype(np.float64)

    def voice(self, e, rr: dict, jit: np.ndarray, choke_t: float | None) -> np.ndarray:
        k = int(round(e.pitch))
        stacc = e.articulation == "staccato"
        sset = "NoSus" if stacc else "Sus"
        d = float(np.clip(e.velocity / 127.0 + self.bright_jitter * jit[0], 0.005, 1.0))
        layer, lo, frac = self.layer_for(d, sset)
        if self.force is not None:
            layer = self.force[0]
        # one fixed recording per key (between two samples: the lower one, shifted up), so a melody keeps each key's
        # voice; strike-to-strike variation comes from the hammer model below, not from swapping strings
        r = self.sample_keys(sset, layer, e.pitch)[0]
        sid = f"{sset}/{r}/vl{layer}"
        fc_dark, g_match, shelf, order = self.timbre(sset, k, r, layer, lo, frac)
        if self.force is not None:
            fc_dark, g_match, shelf, order = self.force[1], self.force[2], 0.0, (self.force[3] if len(self.force) > 3 else 1)
        cents = float(e.params.get("detune", 0.0)) if e.params else 0.0
        shift = e.pitch - r + (cents + self.fine.get(f"{sid}@{k}", 0.0)) / 100.0
        gate = float(np.clip(0.5 * e.duration, 0.06, 0.18)) if stacc else float(e.duration)
        damped = k <= DAMPER_TOP
        t60 = self.t60_damper(k) if damped else T60_UNDAMPED_EXTRA * self.damper_mul
        rel = min(self.tail - 0.02, max(1.6 * t60, 0.9)) if damped else self.tail - 0.02
        n_gate = int(round(gate * SR))
        n = n_gate + int(rel * SR)
        n_choke = None
        if choke_t is not None and choke_t * SR < n:
            n_choke = int(choke_t * SR)
            n = min(n, n_choke + int(0.09 * SR))
        y = self.read(sid, shift, n)
        # envelope: onset ramp, damper (or the undamped ring-out) after note-off, end fade, same-key choke
        env = np.ones(n)
        a_ms = self.attack_ms[1] + (self.attack_ms[0] - self.attack_ms[1]) * d
        na = min(n, max(1, int(a_ms * 1e-3 * SR)))
        env[:na] *= PD.cos_in(na)
        if self.soften > 0:                # felt: less impact energy at the onset, the tone blooms out of it
            nt = min(n, int(0.15 * SR))
            env[:nt] *= 1.0 - self.soften * (1.0 - 0.5 * d) * np.exp(-np.arange(nt) / (self.soften_tau * SR))
        if n > n_gate:
            env[n_gate:] *= PD.decay(n - n_gate, t60)
        nf = min(n, int(0.03 * SR))
        env[n - nf:] *= PD.cos_out(nf)
        if n_choke is not None and n_choke < n:
            nc = n - n_choke
            env[n_choke:] *= PD.cos_out(nc)
        level = 10 ** ((self.level_db(e.velocity) + self.samples[sid]["norm_db"] + self.trims.get(k, 0.0)
                        + g_match + self.level_jitter_db * jit[1]) / 20.0)
        # the string level at note-off (relative to its attack) scales the residual in the release noise
        ref = np.sqrt(np.mean(y[: min(n, int(0.3 * SR))] ** 2) + 1e-20)
        y *= env[:, None]
        if damped and n_gate < n and (n_choke is None or n_choke > n_gate + int(0.05 * SR)):
            # the damper landing: recorded release noise of the nearest key (same layer), tuned like its note
            rk = self.rel_key(layer, k)
            rsid = f"Rel/{rk}/vl{layer}"
            w = max(1, min(n_gate, int(0.05 * SR)))
            at_off = np.sqrt(np.mean(y[n_gate - w:n_gate] ** 2) + 1e-20) if n_gate > 0 else ref
            rho = float(np.clip(at_off / ref, 0.03, 1.0)) ** 0.5
            # only the landing itself (the first REL_LEN s): after it the recording is room noise and residual
            # that fluctuates instead of decaying; the damped string (envelope above) carries the decay
            nr = min(n - n_gate, int(REL_LEN * SR))
            ry = self.read(rsid, e.pitch - rk, nr)
            renv = np.ones(nr)
            nfr = min(nr, int(REL_FADE * SR))
            renv[nr - nfr:] *= PD.cos_out(nfr)
            if n_choke is not None and n_choke < n:
                c = max(0, n_choke - n_gate)
                renv[c:] *= PD.cos_out(nr - c)
            g_rel = 10 ** ((self.samples[rsid]["norm_db"] - self.samples[sid]["norm_db"] + self.rel_db) / 20.0) * rho
            y[n_gate:n_gate + nr] += ry * (renv * g_rel)[:, None]
        sos = self.tone_sos(k, d, fc_dark, shelf, order) + self.strike_eq(jit)
        if sos:
            y = PD.apply_sos(y, np.concatenate(sos, axis=0))
        # expression = volume curve (held after the note-off)
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            tb = np.arange(0, n + 256, 256) / SR
            gx = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
            y *= np.interp(np.arange(n), tb * SR, gx)[:, None]
        return y * level

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        rr: dict = {}
        keys = [int(round(e.pitch)) for e in notes]
        jits = rng.uniform(-1.0, 1.0, size=(len(notes), 8))   # brightness, level, (f, g) x 2 EQ, allpass (f, q)
        for c in (2, 4, 6, 7):
            jits[:, c] = rng.uniform(0.0, 1.0, size=len(notes))
        for i, e in enumerate(notes):
            choke = None
            for j in range(i + 1, len(notes)):
                if keys[j] == keys[i] and notes[j].start >= e.start:
                    choke = notes[j].start - e.start
                    break
            if choke is not None and choke <= 0.0:
                continue                      # an identical strike at the same instant: one string, one note
            y = self.voice(e, rr, jits[i], choke)
            s0 = int(round(e.start * SR))
            m = min(len(y), n - s0)
            if m > 0:
                out[s0:s0 + m] += y[:m]
        if not self.calibrating:
            out, self.last_gain_reduction_db = PD.safety_limiter(out, thr_db=LIMIT_DB)
        return out


class PianoConcert(Piano):
    id = "piano_concert"
    name = "Concert grand (Steinway B)"


class PianoFelt(Piano):
    """Felt piano: a strip of felt between hammers and strings. Derived from the soft and medium layers:
    - felt low-pass (12 dB/oct + 6 dB/oct) whose cutoff tracks the dynamic and (gently) the register,
    - slower, rounder onset (the felt lengthens the hammer contact): 3..9 ms ramp, and the first ~30 ms held
      back by 2..5 dB so the tone blooms out of a soft impact,
    - +2.5 dB warmth shelf at 220 Hz (close, intimate),
    - louder damper/action noise from the release recordings (close-miked mechanism),
    - dampers 40 % slower (players lean on the pedal; the sound is meant to bloom)."""
    id = "piano_felt"
    name = "Felt piano (Steinway B, felt-dampened)"
    layer_pos = {"Sus": {2: 0.42, 3: 0.82}, "NoSus": {3: 0.62}}
    pp_fc = 1200.0
    gamma = (1.45, 1.1)
    damper_mul = 1.4
    rel_db = 5.0
    attack_ms = (3.0, 9.0)
    ff_shelf_db = 0.0                  # the felt itself opens with velocity (felt_fc); no extra ff shelf
    soften = 0.45                      # onset -5 dB (pp) .. -2.5 dB (ff), recovering with a 30 ms time constant
    felt_hz = (700.0, 1500.0)          # felt cutoff at middle C for d = 0 / d = 1
    felt_tilt = 0.25                   # cutoff ~ (f0 / 262 Hz) ** tilt across the keyboard
    felt_min_f0 = 1.1                  # ... but never below 1.1 f0 (the fundamental stays) ...
    felt_max_hz = 4500.0               # ... and never above 4.5 kHz (the treble is felted too)

    def felt_fc(self, k: int, d: float) -> float:
        f0 = midi_to_hz(k)
        base = self.felt_hz[0] + (self.felt_hz[1] - self.felt_hz[0]) * d
        return float(np.clip(base * (f0 / 261.63) ** self.felt_tilt, self.felt_min_f0 * f0,
                             max(self.felt_max_hz, self.felt_min_f0 * f0)))

    def tone_sos(self, k, d, fc_dark, shelf_db=0.0, order=1):
        fc = self.felt_fc(k, d)
        return super().tone_sos(k, d, fc_dark, shelf_db, order) + [PD.lp2(fc, 0.6), PD.lp1(1.6 * fc),
                                                              PD.biquad("lowshelf", 220.0, 0.7, 2.5)]


ZONE_Q = [0.0, 0.25, 0.5, 0.75, 1.0]     # places inside a dynamic zone at which the make-up gain is calibrated
# The darkening opens up along place ** ZONE_WARP: slowly at first. Along the place itself (the Steinway classes) a
# steep low-pass let go of the 2 kHz octave within the first third of a zone (measured 7.8 dB per 3 velocities).
ZONE_WARP = 2.0


class ModelPiano(Piano):
    """A piano built from one set of recordings made with the pedal UP and kept at their natural level
    (piano_models.MODELS, calibration_<model>.json). Differences from the Steinway classes above:

    - one sustain set for both articulations; `sustain` adds the sympathetic ring of the other strings (the
      recording's strike through a synthetic bank of open strings, cached), `staccato` is dry;
    - every softer recording sits at the dynamic at which the level curve gives back its RECORDED loudness under
      the loud recording of its own key, so the places where one recording hands over to the next differ from key
      to key; the darkening between them (cutoff and slope) and its make-up gain are fit per key, and a hand-over
      that would leave too much colour is not made (calibration: `dropped`);
    - a 2-cent echo of the piano's stretch (bass flat, treble sharp) inside the contract's +-5 cents;
    - `params.honky`: the unison strings of a key out of tune with each other (seeded per key)."""
    model = ""
    top_pos = 0.88                  # dynamic (velocity / 127) at which the loudest layer plays as it is
    min_gap = 0.07                  # two recordings closer than this on a key: the softer one is not used there
    min_pos = 0.13                  # a recording that would sit under velocity 17 is not used on that key either
    pp_order = 2                    # slope of the darkening under the softest recording in use (x 6 dB/oct)
    fixed_pos = None                # {"<layer>": dynamic}: one place per layer on every key (README, iteration 5)
    damper_top = DAMPER_TOP
    t60_damp = T60_DAMP
    ring_db = 0.0                   # sympathetic ring at pedal = 1: dB over the calibrated -30 dB re the strike
    stretch_cents = 2.0             # fundamental at +-this in the outer octaves (0 at E4)
    strings = ((30, 1), (45, 2), (108, 3))    # (up to key, unison strings): what `honky` can put out of tune
    honky_cents = 9.0               # widest unison at honky = 1 (cents either side)
    honky_drift = 0.2               # each key's own drift from pitch at honky = 1, as a share of honky_cents

    def __init__(self, calibrating: bool = False, **options):
        Instrument.__init__(self, **options)
        self.cal = PM.calibration(self.model)
        self.samples = self.cal["samples"]
        self.calibrating = calibrating
        self.trims = {} if calibrating else {int(k): float(v) for k, v in self.cal.get("trim_db", {}).items()}
        self.matches = self.cal.get("match", {})
        self.fine = {} if calibrating == "fine" else self.cal.get("fine_cents", {})
        self.force = None              # calibration hook: (layer, fc, gain_db, order) overrides the timbre map
        self.keys = {}
        for r in self.samples.values():
            if not r.get("excluded"):
                self.keys.setdefault((r["set"], r["vl"]), []).append(r["key"])
        for v in self.keys.values():
            v.sort()
        self.layers = sorted(l for (s, l) in self.keys if s == "sus")
        self.rel_layers = sorted(l for (s, l) in self.keys if s == "rel")
        if calibrating:                       # measurements of the mean voice: no per-strike variation
            self.strike_eq_db, self.strike_phase = 0.0, False
        self.honky = float(options.get("honky", 0.0))
        self.honky_seed = int(options.get("honky_seed", 0))
        self.pedal = float(options.get("pedal", 1.0))
        self.last_gain_reduction_db = 0.0
        # recordings calibration found would not hand over to the next one on a key (piano_calib2, stage match)
        self.dropped = {int(k): set(v) for k, v in self.cal.get("dropped", {}).items()}
        self.pos = self.positions()

    # ---- maps ---------------------------------------------------------------------------------------------
    def t60_damper(self, k: int) -> float:
        ks, ts = zip(*self.t60_damp)
        return float(np.interp(k, ks, ts)) * self.damper_mul

    def velocity_for(self, db: float) -> float:
        """Inverse of level_db."""
        return 96.0 * 10 ** (db / (20.0 * (self.gamma[0] if db <= 0 else self.gamma[1])))

    def stretch(self, k: float) -> float:
        return self.stretch_cents * float(np.tanh((k - 64.0) / 18.0))

    def nearest(self, sset: str, layer: int, k: float) -> int:
        return min(self.keys[(sset, layer)], key=lambda r: (abs(r - k), r))

    def positions(self) -> dict[int, list[tuple[int, float, int]]]:
        """Per key: (layer, dynamic at which that layer's recording is played as it is, sample key), soft to
        loud. The loudest layer sits at top_pos on every key; a softer recording sits where the level curve gives
        back its recorded loudness UNDER THE LOUD RECORDING OF ITS OWN KEY (what the key itself adds to the level,
        a resonance, a weak string, is in both and cancels)."""
        top = self.layers[-1]
        tk = np.array(self.keys[("sus", top)], dtype=float)
        tl = np.array([self.samples[f"sus/{int(r)}/vl{top}"]["raw_lufs"] for r in tk])
        ref = self.level_db(127.0 * self.top_pos)
        out = {}
        for k in range(LOW, HIGH + 1):
            rows = []
            for layer in self.layers:
                r = self.nearest("sus", layer, k)
                if self.fixed_pos:                  # the folder's older way (one place per layer), for comparison
                    rows.append((layer, float(self.fixed_pos[str(layer)]), r))
                elif layer == top:
                    rows.append((layer, self.top_pos, r))
                else:
                    rel = self.samples[f"sus/{r}/vl{layer}"]["raw_lufs"] - float(np.interp(r, tk, tl))
                    rows.append((layer, float(np.clip(self.velocity_for(ref + rel) / 127.0, 0.02, 0.97)), r))
            keep = [rows[-1]]
            for row in rows[-2::-1]:
                if (row[1] <= keep[-1][1] - self.min_gap and (row[1] >= self.min_pos or self.fixed_pos)
                        and row[0] not in self.dropped.get(k, ())):
                    keep.append(row)
            out[k] = keep[::-1]
        return out

    def layer_at(self, d: float, k: int):
        """((layer, position, sample key), the entry below or None / 'ff', place 0..1 inside the zone)."""
        rows = self.pos[int(np.clip(k, LOW, HIGH))]
        if d <= rows[0][1]:
            return rows[0], None, d / rows[0][1]
        for lo, hi in zip(rows[:-1], rows[1:]):
            if d <= hi[1]:
                return hi, lo, (d - lo[1]) / (hi[1] - lo[1])
        return rows[-1], "ff", (d - rows[-1][1]) / max(1e-6, 1.0 - rows[-1][1])

    def timbre_at(self, k: int, layer: int, lo, frac: float) -> tuple[float, float, float, int]:
        if lo is None:
            # under the softest recording in use: darker toward velocity 0, but never through the first partial
            # (from 300 Hz, a C6 at velocity 16 lost 11 dB of its fundamental and of its loudness)
            fc0 = max(self.pp_fc, 1.6 * midi_to_hz(k))
            return fc0 * (FC_TOP / fc0) ** frac, 0.0, 0.0, self.pp_order
        if lo == "ff":
            return FC_TOP, 0.0, self.ff_shelf_db * frac * float(np.clip((108 - k) / 24.0, 0.0, 1.0)), 1
        m = self.matches.get(f"{k}/{lo[0]}{layer}")
        if m is None or len(m) < 6:
            return FC_TOP, 0.0, 0.0, 1
        # calibration: cutoff and order at the hand-over, and the gain that keeps the loudness on the velocity
        # curve at 0, 1/4, 1/2 and 3/4 of the way up the zone (0 at its top, where the recording plays as it is)
        return (float(m[0]) * (FC_TOP / float(m[0])) ** (frac ** ZONE_WARP),
                float(np.interp(frac, ZONE_Q, list(m[2:6]) + [0.0])), 0.0, int(m[1]))

    def release_sample(self, layer: int, k: int) -> str:
        """The recorded release nearest to key k: same layer if one lies within 3 semitones, else any layer."""
        best = None
        for L in self.rel_layers:
            r = self.nearest("rel", L, k)
            cost = abs(r - k) + (0.0 if L == layer else 3.0 + abs(L - layer))
            if best is None or cost < best[0]:
                best = (cost, f"rel/{r}/vl{L}", r)
        return best[1]

    def unison(self, k: int, amount: float, seed: int) -> list[float]:
        """Cents of each unison string of key k at honky-tonk `amount` (seeded per key: a honky-tonk piano has the
        same sour keys every time it is played). Their mean is the key's own small drift from pitch."""
        n = next(c for top, c in self.strings if k <= top)
        rng = np.random.default_rng([int(seed), int(k), 7919])
        u = rng.uniform(-1.0, 1.0, 5)
        drift = self.honky_drift * u[4]
        if n == 1:
            return [amount * self.honky_cents * drift]
        v = u[:n] - u[:n].mean()
        v = v / np.abs(v).max() * (0.35 + 0.65 * abs(u[3]))          # some unisons are nearly true, some far out
        return [amount * self.honky_cents * (float(x) + drift) for x in v]

    # ---- audio --------------------------------------------------------------------------------------------
    def read(self, sid: str, shift: float, n: int) -> np.ndarray:
        x = PM.load(self.model, sid)
        step = 2.0 ** (shift / 12.0)
        if abs(step - 1.0) < 1e-9:
            y = np.zeros((n, 2))
            seg = np.asarray(x[:n], dtype=np.float64)
            y[:len(seg)] = seg
            return y
        need = min(len(x), int(n * step) + 80)
        return resample(np.asarray(x[:need]), step, out_len=n, start=0.0).astype(np.float64)

    def read_ring(self, sid: str, shift: float, n: int) -> np.ndarray:
        """The ring at the note's pitch. Straight-line interpolation is enough: it is stored at 24 kHz with
        nothing above 7 kHz (the images land above 17 kHz, 24 dB or more under a ring that is itself 30 dB down)."""
        x = PM.load_ring(self.model, sid)
        step = 2.0 ** (shift / 12.0) * PM.PC.RING_SR / SR
        m = min(n, int((len(x) - 2) / step))
        y = np.zeros((n, 2))
        if m > 0:
            pos = np.arange(m) * step
            seg = np.asarray(x[: int(pos[-1]) + 2], dtype=np.float64)
            grid = np.arange(len(seg), dtype=np.float64)
            y[:m, 0] = np.interp(pos, grid, seg[:, 0])
            y[:m, 1] = np.interp(pos, grid, seg[:, 1])
        return y

    def voice(self, e, rr: dict, jit: np.ndarray, choke_t: float | None) -> np.ndarray:
        k = int(round(e.pitch))
        stacc = e.articulation == "staccato"
        P = e.params or {}
        d = float(np.clip(e.velocity / 127.0 + self.bright_jitter * jit[0], 0.005, 1.0))
        (layer, _, r), lo, frac = self.layer_at(d, k)
        fc_dark, g_match, shelf, order = self.timbre_at(k, layer, lo, frac)
        if self.force is not None:
            layer = self.force[0]
            r = self.nearest("sus", layer, k)
            fc_dark, g_match, shelf, order = self.force[1], self.force[2], 0.0, self.force[3]
        sid = f"sus/{r}/vl{layer}"
        smp = self.samples[sid]
        cents = (float(P.get("detune", 0.0)) + self.stretch(e.pitch)
                 + self.fine.get(f"{sid}@{k}" + ("/st" if stacc else ""), 0.0))
        shift = e.pitch - r + cents / 100.0
        gate = float(np.clip(0.5 * e.duration, 0.06, 0.18)) if stacc else float(e.duration)
        damped = k <= self.damper_top
        t60 = self.t60_damper(k) if damped else T60_UNDAMPED_EXTRA * self.damper_mul
        rel = min(self.tail - 0.02, max(1.15 * t60, 0.9)) if damped else self.tail - 0.02     # 69 dB down, then faded
        n_gate = int(round(gate * SR))
        n = n_gate + int(rel * SR)
        n_choke = None
        if choke_t is not None and choke_t * SR < n:
            n_choke = int(choke_t * SR)
            n = min(n, n_choke + int(0.09 * SR))
        honky = float(P.get("honky", self.honky))
        if honky > 0.0:
            # the unison strings out of tune with each other: the recording once per string, each at its own pitch.
            # They leave the hammer in phase (the strike keeps its level) and then drift apart and beat.
            dc = self.unison(k, honky, int(P.get("honky_seed", self.honky_seed)))
            # n strings in step add to n times one, out of step to sqrt(n): the gain sits halfway (n ** 0.25 over
            # the mean), so the strike is a little harder and the sustain a little thinner than the true unison
            y = sum(self.read(sid, shift + c / 100.0, n) for c in dc) * len(dc) ** -0.75
        else:
            y = self.read(sid, shift, n)
        pedal = 0.0 if stacc else float(P.get("pedal", self.pedal))
        if pedal > 0.0 and "ring_norm_db" in smp:
            # dampers up: the other strings answer. Added before the envelope and the tone filters, so the damper
            # stops it with the note and a soft strike has a dark ring.
            y += self.read_ring(sid, shift, n) * (pedal * 10 ** ((smp["ring_norm_db"] + self.ring_db) / 20.0))
        env = np.ones(n)
        a_ms = self.attack_ms[1] + (self.attack_ms[0] - self.attack_ms[1]) * d
        na = min(n, max(1, int(a_ms * 1e-3 * SR)))
        env[:na] *= PD.cos_in(na)
        if n > n_gate:
            env[n_gate:] *= PD.decay(n - n_gate, t60)
        nf = min(n, int(0.03 * SR))
        env[n - nf:] *= PD.cos_out(nf)
        if n_choke is not None and n_choke < n:
            env[n_choke:] *= PD.cos_out(n - n_choke)
        level = 10 ** ((self.level_db(e.velocity) + smp["norm_db"] + self.trims.get(k, 0.0)
                        + g_match + self.level_jitter_db * jit[1]) / 20.0)
        ref = np.sqrt(np.mean(y[: min(n, int(0.3 * SR))] ** 2) + 1e-20)
        y *= env[:, None]
        if damped and self.rel_layers and n_gate < n and (n_choke is None or n_choke > n_gate + int(0.05 * SR)):
            # the damper landing: the recorded release of the nearest key, at its recorded level against its note
            rsid = self.release_sample(layer, k)
            rs = self.samples[rsid]
            w = max(1, min(n_gate, int(0.05 * SR)))
            at_off = np.sqrt(np.mean(y[n_gate - w:n_gate] ** 2) + 1e-20) if n_gate > 0 else ref
            rho = float(np.clip(at_off / ref, 0.03, 1.0)) ** 0.5
            nr = min(n - n_gate, int(self.rel_len * SR))
            ry = self.read(rsid, e.pitch - rs["key"], nr)
            renv = np.ones(nr)
            nfr = min(nr, int(self.rel_fade * SR))
            renv[nr - nfr:] *= PD.cos_out(nfr)
            if n_choke is not None and n_choke < n:
                c = max(0, n_choke - n_gate)
                renv[c:] *= PD.cos_out(nr - c)
            g_rel = 10 ** ((rs["norm_db"] - smp["norm_db"] + self.rel_db) / 20.0) * rho
            y[n_gate:n_gate + nr] += ry * (renv * g_rel)[:, None]
        sos = self.tone_sos(k, d, fc_dark, shelf, order) + self.strike_eq(jit)
        if sos:
            y = PD.apply_sos(y, np.concatenate(sos, axis=0))
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            tb = np.arange(0, n + 256, 256) / SR
            gx = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
            y *= np.interp(np.arange(n), tb * SR, gx)[:, None]
        return y * level

    rel_len, rel_fade = REL_LEN, REL_FADE

    def describe(self) -> dict:
        d = super().describe()
        d["params"] = {"detune": "cents", "pedal": "0..1.5 sympathetic ring of a sustain note (default 1)",
                       "honky": "0..2 unison strings out of tune (default 0; 1 = honky-tonk)",
                       "honky_seed": "which strings are how far out (default 0)"}
        return d


class PianoKawai(ModelPiano):
    """A second concert grand: the Kawai, from the player's seat. Rounder and darker than the Steinway B's close
    microphones (5 .. 18 dB less above 1.4 kHz), with a real recorded pp (the Steinway's softest pedal-down layer is
    mp)."""
    id = "piano_kawai"
    name = "Concert grand (Kawai)"
    model = "kawai"
    # damper decay measured on its 84 release recordings (the band 0.7..6 f0, slope between -3 and -23 dB; median
    # per octave from A0: 0.43, 0.41, 0.37, 0.32, 0.33, 0.52 s): quick, even dampers, a little slower at both ends
    t60_damp = [(21, 0.45), (33, 0.43), (45, 0.40), (57, 0.34), (69, 0.32), (81, 0.36), (89, 0.5)]
    ring_db = 0.0
    pp_fc = 300.0


class PianoUpright(ModelPiano):
    """A living-room upright (Knight). Kept as it is: a closed case (most of its energy in 250 Hz..1 kHz, very
    little above 3 kHz) and strings that ring on after the key is let go, in the bass for seconds. Not equalised
    toward the grands. Its sustain with the key held is NOT shorter than the Kawai's (measured: README).
    params.honky puts its unison strings out of tune: the honky-tonk piano."""
    id = "piano_upright"
    name = "Upright piano (Knight)"
    model = "upright"
    top_pos = 0.80                  # its loudest recorded layer is a forte, not a fortissimo
    gamma = (1.6, 1.2)
    ff_shelf_db = 4.0
    # damper decay measured on its 45 release recordings (same method; median per octave from A0: 6.5, 2.9, 1.0,
    # 1.55, 0.36, 0.41 s): the bass and the middle ring on after the key is up, the treble stops at once. The
    # lowest octave is held to 2.4 s: the tail has to fit, and a bass that rings six seconds blurs every bass line.
    t60_damp = [(21, 2.4), (33, 2.2), (45, 1.3), (57, 1.2), (66, 0.8), (72, 0.4), (89, 0.4)]
    ring_db = 2.0
    pp_fc = 300.0


INSTRUMENTS = {
    "piano_concert": lambda **kw: PianoConcert(**kw),
    "piano_felt": lambda **kw: PianoFelt(**kw),
    "piano_kawai": lambda **kw: PianoKawai(**kw),
    "piano_upright": lambda **kw: PianoUpright(**kw),
}
