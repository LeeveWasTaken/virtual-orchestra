"""Concert (pedal) harp for the GRAVELUCK orchestra.

    from core.registry import create
    harp = create("harp")
    audio = harp.render([NoteEvent(50, 0.0, 4.0, 90, "sustain"), ...])

Note semantics (CONTRACT 4 + harp brief): a plucked string rings by itself. `duration` is the moment the
harpist DAMPS the string (then a short natural damping, 0.12..0.45 s depending on the string), so a note left
to ring is written long. A note re-plucked on the same string chokes the previous vibration (the finger stops
the string as it plucks) - fast repeated notes stay clean and never pile up.

Articulations
  sustain    normal pluck (pres de la table is not modelled). C1..G7 (24..103)
  staccato   etouffe: plucked and immediately damped by the palm, short and darker. G1..C6 (31..84)
             (top octave: the strings barely ring anyway; below G1 a 0.3 s damped bass string is a nearly
             pitchless thud - write a short `sustain` there)
  harmonic   harmonique (derived, see README): the string an octave below is touched at its half and
             sounds an octave higher, nearly pure; `pitch` is the SOUNDING pitch. G3..G6 (55..91, strings
             G2..G5; the re-pluck choke follows the real string). Soft by nature: ~5 dB under a sustain pluck
             at the same velocity; timbre varies little with velocity.
params
  detune     cents (float) added to this note
  bright     dB (float), extra brightness shelf for this note (+ brighter, - darker), default 0
  _zone      (internal, calibration/tests only) force one recorded take by id
expr: a pluck cannot swell; only expr at t=0 scales the pluck's dynamic.

Per note: take choice (velocity layer with a randomised crossover + round robin over takes), retune by sinc
resampling to the measured pitch of the take, loudness-neutral brightness shelf (velocity sets the level,
the shelf the timbre), per-pluck variation (pluck-point comb + finger strength, loudness-compensated),
damping that darkens (zero-phase low-pass crossfade) and fades, re-pluck choke. See README.md.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parents[1]), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad, mix_into, raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument
from core.resample import resample
from core.theory import midi_to_hz

from harp_zones import LAYER_POS, SERVE, HarpZone, load_calibration, zone_audio, zone_spectrum, zones

# ---- dynamics -------------------------------------------------------------------------------------------
GLOBAL_DB = -2.4            # zones sit at zone_lufs (-14 LUFS M); this + the dynamic curve -> -20 LUFS at vel 96
DYN_EXP = 1.6               # amplitude ~ d ** 1.6 up to the knee (vel 30 -> vel 96: 16 dB of level, plus timbre)
DYN_KNEE = 96.0 / 127.0     # above velocity 96 ...
DYN_EXP_TOP = 1.0           # ... amplitude ~ d ** 1.0 (vel 96 -> 127: +2.4 dB): see dyn_db
DITHER = 0.08               # width of the randomised crossover between recorded layers (in d units)
TILT_MAX, TILT_MIN = 5.0, -16.0
LEVEL_JITTER_DB = 0.3       # per-pluck variation (sigma), clipped at 2 sigma
TILT_JITTER_DB = 0.7
STRING_DETUNE_CENTS = 1.0   # fixed per-string tuning scatter (a real harp is never perfectly in tune)
CHOKE_PRE, CHOKE_LEN = 0.010, 0.022   # re-plucked string: fade starts 10 ms before the new pluck, lasts 22 ms
ETOUFFE_TILT = -6.0         # etouffe: the palm kills the upper partials first
PLUCK_DELTA = (0.04, 0.22)  # per-pluck variation: comb delay as a fraction of the period ...
PLUCK_A = (0.08, 0.20)      # ... and its depth (sign random)
ATTACK_VAR = 0.08           # finger: first 25 ms scaled by 1 +- 0.08 (about +-0.7 dB)
ATTACK_T = 0.025
DAMP_LP_MULT = 3.0          # damping: low-pass at 3 x f0 ...
DAMP_DARK_T = 0.06          # ... faded in over the first 60 ms of the damping
HARM_DB = -5.0              # harmonics are softer than ordinary plucks at the same velocity
HARM_D0, HARM_D1 = 0.30, 0.30   # harmonic timbre dynamic: 0.30..0.60 (always a gentle pluck)
HARM_LP_MULT = 1.8          # 4th-order Butterworth low-pass at 1.8 x the sounding f0
HARM_ATTACK = 0.006         # s, softened onset


def dyn_db(d: float) -> float:
    """Level from the dynamic d = velocity/127: amplitude ~ d ** 1.6 up to velocity 96, then ~ d ** 1.0: a
    harp hardly gets louder from f to ff (the strings start to buzz), it gets brighter (tilt keeps rising)."""
    if d <= DYN_KNEE:
        return 20.0 * DYN_EXP * float(np.log10(d))
    return 20.0 * DYN_EXP * float(np.log10(DYN_KNEE)) + 20.0 * DYN_EXP_TOP * float(np.log10(d / DYN_KNEE))


def tilt_slope(p: float) -> float:
    """dB of high-shelf per unit of dynamic d (measured: f vs mf = +8..+15 dB above ~2 f0 in the middle
    register, less at the extremes)."""
    return float(np.interp(p, [24, 45, 62, 80, 95, 103], [20, 25, 32, 32, 20, 15]))


def shelf_hz(p: float) -> float:
    return float(np.clip(2.0 * midi_to_hz(p), 350.0, 6000.0))


def damp_time(p: float) -> float:
    """Seconds the palm needs to stop a string (long wound bass strings take longest)."""
    return float(np.interp(p, [24, 40, 60, 84, 103], [0.45, 0.36, 0.26, 0.17, 0.12]))


def etouffe_gate(p: float) -> float:
    return float(np.interp(p, [24, 60, 84], [0.10, 0.07, 0.05]))


def etouffe_damp(p: float) -> float:
    return float(np.interp(p, [24, 60, 84], [0.22, 0.15, 0.10]))


_K_SOS = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])


def shelf_loudness_db(z: HarpZone, step: float, fc: float, gain_db: float, alpha: float) -> float:
    """K-weighted loudness change (dB) the brightness shelf causes on this zone played at `step`, weighted
    like the zone normalisation: alpha x (first 400 ms) + (1 - alpha) x (first 100 ms, the attack)."""
    f, p400, p100 = zone_spectrum(z)
    fo = f * step
    ok = fo < 0.49 * SR
    fo = fo[ok]
    _, hk = signal.sosfreqz(_K_SOS, worN=fo, fs=SR)
    _, hs = signal.sosfreqz(biquad("highshelf", fc, 0.6, gain_db), worN=fo, fs=SR)
    k2, s2 = np.abs(hk) ** 2, np.abs(hs) ** 2
    c = [10.0 * np.log10(np.sum(pw[ok] * k2 * s2) / np.sum(pw[ok] * k2)) for pw in (p400, p100)]
    return float(alpha * c[0] + (1.0 - alpha) * c[1])


def comb_loudness_db(z: HarpZone, step: float, dsh: int, a: float, alpha: float) -> float:
    """K-weighted loudness change of y + a * y(t - dsh) on this zone at `step` (same weighting as the shelf)."""
    f, p400, p100 = zone_spectrum(z)
    fo = f * step
    ok = fo < 0.49 * SR
    fo = fo[ok]
    _, hk = signal.sosfreqz(_K_SOS, worN=fo, fs=SR)
    k2 = np.abs(hk) ** 2
    c2 = 1.0 + a * a + 2.0 * a * np.cos(2.0 * np.pi * fo * dsh / SR)
    c = [10.0 * np.log10(np.sum(pw[ok] * k2 * c2) / np.sum(pw[ok] * k2)) for pw in (p400, p100)]
    return float(alpha * c[0] + (1.0 - alpha) * c[1])


def string_of(e: NoteEvent) -> float:
    """MIDI pitch of the string that is plucked (a harmonic sounds an octave above its string)."""
    return float(e.pitch) - (12.0 if e.articulation == "harmonic" else 0.0)


def string_cents(p: float) -> float:
    """Deterministic per-string tuning scatter in [-1, 1] * STRING_DETUNE_CENTS."""
    v = np.sin(float(p) * 12.9898 + 78.233) * 43758.5453
    return float((v - np.floor(v)) * 2.0 - 1.0) * STRING_DETUNE_CENTS


class Harp(Instrument):
    id = "harp"
    name = "Concert harp"
    family = "plucked"
    ranges = {"sustain": (24, 103), "staccato": (31, 84), "harmonic": (55, 91)}
    max_polyphony = 8
    tail = 0.6
    unpitched = False

    def __init__(self, **options):
        super().__init__(**options)
        self.zones: tuple[HarpZone, ...] = zones()
        trims = {} if options.get("no_trims") else load_calibration().get("trims_db", {})
        self.trims = {art: {int(k): float(v) for k, v in t.items()} for art, t in trims.items()}
        self.alpha = float(load_calibration().get("alpha", 0.25))
        self._rs_cache: dict = {}
        self._rs_bytes = 0

    # ---- zone choice --------------------------------------------------------------------------------
    def candidates(self, pitch: float) -> list[HarpZone]:
        cands = [z for z in self.zones if abs(z.root - pitch) <= SERVE]
        if not cands:
            dmin = min(abs(z.root - pitch) for z in self.zones)
            cands = [z for z in self.zones if abs(z.root - pitch) <= dmin + 0.6]
        return cands

    def choose_layer(self, cands: list[HarpZone], d: float, rng) -> str:
        levels = sorted({z.layer for z in cands}, key=lambda l: LAYER_POS[l])
        layer = levels[0]
        for a, b in zip(levels, levels[1:]):
            mid = 0.5 * (LAYER_POS[a] + LAYER_POS[b])
            p_up = float(np.clip((d - mid) / DITHER + 0.5, 0.0, 1.0))
            if rng.random() < p_up:
                layer = b
            else:
                break
        return layer

    def pool(self, cands: list[HarpZone], layer: str, pitch: float) -> list[HarpZone]:
        """Round-robin pool: the nearest recording(s) of the chosen layer (all takes), the next string's
        recording of that layer if it is within reach, and - if that still leaves a single sample - the
        nearest recording of the neighbouring layer (bridged by the brightness shelf)."""
        own = sorted([z for z in cands if z.layer == layer], key=lambda z: (abs(z.root - pitch), z.rr))
        noms = []
        for z in own:
            if z.nominal not in noms:
                noms.append(z.nominal)
        out = [z for z in own if z.nominal in noms[:2]]
        if len(out) < 2:
            others = [z for z in cands if z.layer != layer]
            if others:
                others.sort(key=lambda z: (abs(LAYER_POS[z.layer] - LAYER_POS[layer]), abs(z.root - pitch), z.rr))
                out.append(others[0])
        return out

    # ---- audio --------------------------------------------------------------------------------------
    def resampled(self, z: HarpZone, step: float, need: int) -> np.ndarray:
        """Zone audio read at `step` (windowed sinc), first `need` output samples. Cached per (zone, step);
        output samples do not depend on how many are computed, so the cache cannot change the result."""
        key = (z.zid, float(step))
        y = self._rs_cache.get(key)
        x = zone_audio(z)
        n_full = max(1, int((len(x) - 1) / step))
        need = min(need, n_full)
        if y is None or len(y) < need:
            m = min(n_full, max(need, 2 * (len(y) if y is not None else 0), int(1.0 * SR)))
            if self._rs_bytes > 700e6:
                self._rs_cache.clear()
                self._rs_bytes = 0
            y = resample(x, step, out_len=m)
            y.flags.writeable = False
            self._rs_cache[key] = y
            self._rs_bytes += y.nbytes
        return y[:need]

    def render_notes(self, notes: list[NoteEvent], n: int, rng: np.random.Generator) -> np.ndarray:
        out = np.zeros((n, 2), dtype=np.float64)
        rr_counter: dict = {}
        # the next pluck on the same string (same pitch) chokes this one
        next_same = [np.inf] * len(notes)
        last_by_pitch: dict = {}
        for i in range(len(notes) - 1, -1, -1):
            k = round(string_of(notes[i]), 2)
            if k in last_by_pitch:
                next_same[i] = notes[last_by_pitch[k]].start
            last_by_pitch[k] = i
        for i, e in enumerate(notes):
            self._render_one(out, e, next_same[i], rng, rr_counter)
        return out

    def _render_one(self, out, e: NoteEvent, t_next: float, rng, rr_counter) -> None:
        art = e.articulation
        p = float(e.pitch)                    # sounding pitch
        ps = string_of(e)                     # the string that is plucked
        expr0 = 1.0
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            expr0 = float(np.interp(0.0, pts[:, 0], pts[:, 1]))
        d = float(np.clip(e.velocity / 127.0 * expr0, 0.005, 1.0))
        dt = HARM_D0 + HARM_D1 * d if art == "harmonic" else d      # dynamic that sets the timbre
        cands = self.candidates(p)
        layer = self.choose_layer(cands, dt, rng)
        pool = self.pool(cands, layer, p)
        if "_zone" in e.params:               # calibration/test hook: force one take
            pool = [z for z in self.zones if z.zid == e.params["_zone"]]
        key = (round(p, 2), art == "harmonic")
        c = rr_counter.get(key)
        if c is None:
            c = int(rng.integers(0, 1 << 16))
        rr_counter[key] = c + 1
        z = pool[c % len(pool)]
        lvl_j = float(np.clip(rng.normal(0.0, LEVEL_JITTER_DB), -2 * LEVEL_JITTER_DB, 2 * LEVEL_JITTER_DB))
        tilt_j = float(np.clip(rng.normal(0.0, TILT_JITTER_DB), -2 * TILT_JITTER_DB, 2 * TILT_JITTER_DB))

        cents = string_cents(ps) + float(e.params.get("detune", 0.0)) - (z.et_cents if art == "staccato" else 0.0)
        step = 2.0 ** ((p - z.root + cents / 100.0) / 12.0)
        lead = z.lead / step                                  # pluck onset inside the output buffer (s)
        if art == "staccato":
            gate = min(e.duration, etouffe_gate(p))
            rel = etouffe_damp(p)
            extra_tilt = ETOUFFE_TILT
        else:
            gate = e.duration
            rel = damp_time(ps)
            extra_tilt = 0.0
        # re-pluck of the same string
        choke_at = None
        if np.isfinite(t_next):
            tk = t_next - e.start - CHOKE_PRE
            if tk < gate + rel:
                choke_at = max(tk, 0.0)
        end_t = gate + rel if choke_at is None else min(gate + rel, choke_at + CHOKE_LEN)
        need = int(np.ceil((lead + end_t) * SR)) + 1
        y = self.resampled(z, step, need).astype(np.float64)
        m = len(y)
        # per-pluck variation (a virtual round robin on top of the takes): the finger never lands on exactly
        # the same point of the string, nor releases it with exactly the same force.
        #  - pluck point: y + a * y(t - delta T0), a small comb in harmonic-number space like a real change of
        #    pluck position (partials move by up to ~+-2 dB); its K-weighted loudness change is compensated
        #  - finger: the first 25 ms (the release transient) scaled by up to +-1 dB
        delta = float(rng.uniform(*PLUCK_DELTA))
        a = float(rng.uniform(*PLUCK_A)) * (1.0 if rng.random() < 0.5 else -1.0)
        att = float(rng.uniform(-ATTACK_VAR, ATTACK_VAR))
        f0 = midi_to_hz(p)
        dsh = int(round(delta / f0 * SR))
        comb_db = 0.0
        if dsh >= 1 and m > dsh:
            ys = np.zeros_like(y)
            ys[dsh:] = y[:-dsh]
            y = y + a * ys
            comb_db = comb_loudness_db(z, step, dsh, a, self.alpha)    # colour only, never level
        a0 = int(lead * SR)
        ka = int(ATTACK_T * SR)
        if att != 0.0 and a0 < m:
            gatt = np.ones(m)
            gatt[:a0] = 1.0 + att
            k = min(ka, m - a0)
            gatt[a0:a0 + k] = 1.0 + att * raised_cosine(ka, False)[:k]
            y *= gatt[:, None]

        tilt = tilt_slope(p) * (dt - z.pos) + tilt_j + extra_tilt + float(e.params.get("bright", 0.0))
        tilt = float(np.clip(tilt, TILT_MIN, TILT_MAX))
        level_db = (GLOBAL_DB + z.gain_db + dyn_db(d) + lvl_j - comb_db
                    + self.trims.get(art, {}).get(int(round(p)), 0.0) + (z.et_db if art == "staccato" else 0.0))
        if abs(tilt) > 0.05:      # brightness shelf, loudness-neutral: velocity alone sets the level
            fc = shelf_hz(p)
            level_db -= shelf_loudness_db(z, step, fc, tilt, self.alpha)
            y = signal.sosfilt(biquad("highshelf", fc, 0.6, tilt), y, axis=0)
        if art == "harmonic":
            # A harmonic is nearly a pure tone (mode 2 of the string an octave below) with a soft onset.
            # Derived from the pluck of the sounding-pitch string: 4th-order low-pass at 1.8 f0 keeps the
            # fundamental and a trace of the 2nd partial; the onset is rounded over a few ms.
            fl = float(np.clip(HARM_LP_MULT * midi_to_hz(p), 300.0, 9000.0))
            sos = np.concatenate([biquad("lowpass", fl, 0.54), biquad("lowpass", fl, 1.31)])
            y = signal.sosfilt(sos, y, axis=0)
            a0 = int(lead * SR)
            ka = int(HARM_ATTACK * SR)
            if a0 + ka < m:
                y[:a0] = 0.0
                y[a0:a0 + ka] *= raised_cosine(ka, True)[:, None]
            level_db += HARM_DB
        y *= 10.0 ** (level_db / 20.0)

        env = np.ones(m)
        g0 = int(round((lead + gate) * SR))
        if g0 < m:
            # the palm stops the upper partials first: crossfade into a low-passed copy (3 f0) during damping.
            # Zero-phase (forward-backward) so the crossfade cannot bend the pitch (a causal low-pass would
            # rotate the fundamental's phase by ~28 degrees during the 60 ms fade: a glide of up to -20 cents).
            a0 = max(0, g0 - int(0.02 * SR))
            sos_d = signal.butter(2, float(np.clip(DAMP_LP_MULT * midi_to_hz(p), 250.0, 5000.0)), "low", fs=SR, output="sos")
            lp = signal.sosfiltfilt(sos_d, y[a0:], axis=0) if m - a0 > 64 else y[a0:]
            mix = np.ones(m - a0)
            k0 = g0 - a0
            kd = min(int(DAMP_DARK_T * SR), len(mix) - k0)
            mix[:k0] = 0.0
            mix[k0:k0 + kd] = raised_cosine(int(DAMP_DARK_T * SR), True)[:kd]
            y[a0:] = y[a0:] * (1.0 - mix)[:, None] + lp * mix[:, None]
            r = int(round(rel * SR))
            seg = release_curve(r, 4.0)
            k = min(r, m - g0)
            env[g0:g0 + k] = seg[:k]
            env[g0 + k:] = 0.0
        if choke_at is not None:
            c0 = int(round((lead + choke_at) * SR))
            if c0 < m:
                cl = int(round(CHOKE_LEN * SR))
                k = min(cl, m - c0)
                env[c0:c0 + k] *= raised_cosine(cl, False)[:k]
                env[c0 + k:] = 0.0
        y *= env[:, None]
        start = int(round((e.start - lead) * SR))
        if start < 0:                                         # note at t=0: drop the silent lead, soft edge
            y = y[-start:]
            f = min(len(y), int(0.0005 * SR))
            y[:f] *= raised_cosine(f, True)[:, None]
            start = 0
        mix_into(out, y, start)


INSTRUMENTS = {"harp": lambda **kw: Harp(**kw)}
