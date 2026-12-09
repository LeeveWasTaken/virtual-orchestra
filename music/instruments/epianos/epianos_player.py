"""The four electric pianos (see README.md): rhodes, wurlitzer, electric_grand, pianet.

One note = ONE recording (the prepared sample of the nearest recorded key in one velocity layer, read at the note's
pitch), never two recordings mixed: two takes of one tine played together beat against each other. What makes the
colour continuous across the layers is a spectral morph:

  * every prepared sample has a third-octave band spectrum of its attack (calibration), brought to equal loudness;
  * a strike of dynamic d = velocity / 127 has a TARGET spectrum: the two layers around d, interpolated in dB
    (below the softest and above the loudest layer the trend between the last two layers is continued);
  * the audio is the layer at or above d; a minimum-phase EQ (epianos_dsp.morph_fir) moves its band spectrum onto
    the target, and the loudness the EQ takes or adds (K-weighted band sum) is given back, so the level law alone
    decides how loud the note is: 20 g log10(velocity / 96) dB. What the band sum does not see is measured per key
    and step of d in calibration (the `loud_db` table) and taken out.

Articulations: `sustain` (the key, or the sustain pedal, holds the note for `duration`; then the damper falls) and
`staccato` (the key is let go after half the written length, at most 0.18 s). params: `pedal` (seconds from the
note's start during which the sustain pedal keeps the damper off; not on the Pianet, which has no pedal),
`tremolo` (True, or a depth 0..1), `tremolo_rate` (Hz), `tremolo_depth`, `tremolo_mode` ("pan" | "amp"),
`detune` (cents), and on the Pianet `release` (False, or a gain 0..2 for the recorded release sound). `expr` is a
volume curve (a struck tine cannot swell).

A render ends `tail` after the last damper's fall (EPiano.render): the last written end, or the end of a pedal
that outlasts it.
"""
from __future__ import annotations

import numpy as np

from core import SR
from core.instrument import Instrument, PlayabilityError
from core.resample import resample
from core.theory import midi_to_hz

import epianos_dsp as D
import epianos_lib as L

FLOOR_DB = 65.0            # band levels are floored this far under a spectrum's strongest band before morphing
MORPH_LIMIT = (-36.0, 15.0)   # dB range of the morph EQ per band
D_STEPS = 127              # the morph EQ is designed on a grid of d: one step per velocity
SPEC_SHIFT = 12.0          # semitones a recording's spectrum may be moved to describe a layer at another key


class EPiano(Instrument):
    family = "keys"
    INST = ""
    LOW, HIGH = 21, 108
    max_polyphony = 10
    tail = 1.5
    gamma = (1.5, 1.2)                 # level exponent below / above velocity 96: dB = 20 g log10(v / 96)
    MAX_SHIFT = 5.5                    # semitones a recording may be moved to serve as a key's audio
    T60_DAMP: list = [(21, 0.4), (108, 0.2)]    # damper: T60 (s) by key
    DAMPER_TOP: int | None = None      # highest key with a damper (None: every key)
    T60_UNDAMPED_EXTRA = 1.2           # undamped keys: extra decay after note-off so the ring fits the tail
    HAS_PEDAL = True
    TREMOLO = {"mode": "pan", "rate": 5.0, "depth": 0.6}
    CHOKE = 0.06                       # s: a new strike on a sounding key fades the old voice out
    PP_EXTRA, FF_EXTRA = 1.0, 1.0      # how far the layer trend is continued below / above the recorded layers
    level_jitter_db = 0.25             # per-strike variation (deterministic per seed)
    bright_jitter = 0.015
    RESTRIKE = (1.0, 2.0)              # a key struck again within 1 s: the tine still swings, the variation doubles
    strike_eq_db = 1.2                 # two peaking filters at random frequencies, +- this many dB
    strike_phase = True                # a random allpass per strike: the waveform differs, the spectrum does not
    LIMIT_DB = -1.4

    def __init__(self, calibrating: bool | str = False, humanize: bool = True, **options):
        """humanize=False renders the mean voice: no per-strike variation (tests of the level law use it)."""
        super().__init__(**options)
        self.ranges = {"sustain": (self.LOW, self.HIGH), "staccato": (self.LOW, self.HIGH)}
        self.calibrating = calibrating
        cal = L.calibration()
        self.pos = dict(L.LAYERS[self.INST])
        self.order = sorted(self.pos, key=self.pos.get)                 # softest .. loudest
        self.keys: dict[str, list[int]] = {ly: [] for ly in self.order}
        self.norm: dict[str, float] = {}
        self.bands: dict[str, np.ndarray] = {}
        self.rel_keys: list[int] = []
        for sid, c in cal["samples"].items():
            if not sid.startswith(self.INST + "/") or c.get("excluded"):
                continue
            if c["kind"] == "release":
                self.rel_keys.append(c["key"])
                continue
            self.keys[c["layer"]].append(c["key"])
            self.norm[sid] = float(c.get("norm_db", 0.0))
            if "bands" in c:
                self.bands[sid] = np.asarray(c["bands"], dtype=float)
        for v in self.keys.values():
            v.sort()
        self.rel_keys.sort()
        # calibration stage "fine" (tuning) renders without its own corrections, stage "loud" (the measured
        # loudness of every key at every step of the dynamic axis) with the tuning but without its own table
        self.fine = {} if calibrating == "fine" else cal.get("fine_cents", {})
        self.loud = {} if calibrating else {int(k): np.asarray(v, dtype=float)
                                             for k, v in cal.get("loud_db", {}).get(self.INST, {}).items()}
        if calibrating or not humanize:       # the mean voice: no per-strike variation
            self.strike_eq_db, self.strike_phase = 0.0, False
            self.level_jitter_db = self.bright_jitter = 0.0
        self._kw: dict = {}
        self._spec_cache: dict = {}
        self._fir_cache: dict = {}
        self.last_gain_reduction_db = 0.0

    # ---- validation ---------------------------------------------------------------------------------------
    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            p = e.params or {}
            if p.get("pedal") is not None:
                if not self.HAS_PEDAL:
                    out.append(f"{self.id}: no sustain pedal on this instrument (params.pedal) at t={e.start:.2f}")
                elif float(p["pedal"]) < 0:
                    out.append(f"{self.id}: params.pedal {p['pedal']} is negative at t={e.start:.2f}")
            if p.get("tremolo_rate") is not None and not (0.5 <= float(p["tremolo_rate"]) <= 12.0):
                out.append(f"{self.id}: tremolo_rate {p['tremolo_rate']} outside 0.5..12 Hz at t={e.start:.2f}")
            for key in ("tremolo", "tremolo_depth"):
                v = p.get(key)
                if v is not None and not isinstance(v, bool) and not (0.0 <= float(v) <= 1.0):
                    out.append(f"{self.id}: {key} {v} outside 0..1 at t={e.start:.2f}")
            if p.get("tremolo_mode") is not None and p["tremolo_mode"] not in ("pan", "amp"):
                out.append(f"{self.id}: tremolo_mode '{p['tremolo_mode']}' is not 'pan' or 'amp' at t={e.start:.2f}")
            if abs(float(p.get("detune", 0.0))) > 100.0:
                out.append(f"{self.id}: detune {p['detune']} outside +-100 cents at t={e.start:.2f}")
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["params"] = {"pedal": self.HAS_PEDAL, "tremolo": dict(self.TREMOLO), "detune": "cents"}
        return d

    # ---- rendering ----------------------------------------------------------------------------------------
    def render(self, notes, seed: int = 0, strict: bool = True) -> np.ndarray:
        """core's `render`, step for step, with one difference: the output ends `tail` after the last DAMPER
        falls, not after the last written end. The pedal may hold a note beyond its written end (`gate_of`);
        core knows nothing of pedals and ends at the last written end plus the tail, which cut such a note off
        while it rang (Lemon Street's last chord: from -31 dBFS to digital silence). Where no pedal outlasts the
        last written end the length, and every sample, is core's (the test compares the two)."""
        notes = sorted(notes, key=lambda e: (e.start, e.pitch))
        probs = self.problems(notes)
        if probs and strict:
            raise PlayabilityError("\n".join(probs[:20]))
        end = max((max(e.end, e.start + self.gate_of(e)) for e in notes), default=0.0) + self.tail
        n = int(np.ceil(end * SR))
        rng = np.random.default_rng(seed)
        out = np.asarray(self.render_notes(notes, n, rng), dtype=np.float64)
        if not np.all(np.isfinite(out)):
            raise FloatingPointError(f"{self.id}: non-finite samples")
        return out.astype(np.float32)

    # ---- maps ---------------------------------------------------------------------------------------------
    def level_db(self, velocity: float) -> float:
        g = self.gamma[0] if velocity <= 96 else self.gamma[1]
        return 20.0 * g * np.log10(max(velocity, 1.0) / 96.0)

    def t60_damper(self, k: float) -> float:
        ks, ts = zip(*self.T60_DAMP)
        return float(np.interp(k, ks, ts))

    def nearest(self, layer: str, k: float) -> int:
        """The recorded key of a layer nearest to k (between two: the lower one, read upward)."""
        return min(self.keys[layer], key=lambda r: (abs(r - k), r))

    def audible(self, k: float) -> list[str]:
        """The layers that have a recording within MAX_SHIFT of key k, softest first."""
        return [ly for ly in self.order if self.keys[ly] and abs(self.nearest(ly, k) - k) <= self.MAX_SHIFT]

    def audio_layer(self, k: float, d: float) -> tuple[str, int]:
        """(layer, recorded key) that sounds for a strike of dynamic d on key k: the softest layer at or above d
        that has a recording within MAX_SHIFT; else the loudest one that has; else the nearest recording."""
        ok = self.audible(k)
        if not ok:
            ly = min((ly for ly in self.order if self.keys[ly]), key=lambda q: abs(self.nearest(q, k) - k))
            return ly, self.nearest(ly, k)
        for ly in ok:
            if self.pos[ly] >= d - 1e-9:
                return ly, self.nearest(ly, k)
        return ok[-1], self.nearest(ok[-1], k)

    def loud_db(self, k: int, d: float) -> float:
        """What is left between the loudness the morph predicts and the loudness it has (calibration stage loud:
        every key rendered at every step of the dynamic axis and measured). With it a note is as loud as the
        level law says at every velocity: no step where the audio changes layer, no key louder than its
        neighbour."""
        row = self.loud.get(k)
        return 0.0 if row is None else float(row[int(round(d * D_STEPS))])

    def spectrum(self, layer: str, k: int) -> np.ndarray:
        """Band spectrum (dB, at equal loudness, floored) of a layer at key k: that of its nearest recording. The
        bands are relative to the fundamental, so a recording read at another pitch keeps its spectrum."""
        key = (layer, k)
        s = self._spec_cache.get(key)
        if s is None:
            sid = f"{self.INST}/{self.nearest(layer, k)}/{layer}"
            s = self.bands[sid] + self.norm[sid]
            s = np.maximum(s, s.max() - FLOOR_DB)
            self._spec_cache[key] = s
        return s

    def target(self, k: int, d: float) -> np.ndarray:
        """Target band spectrum of a strike of dynamic d on key k. A layer takes part where it has a recording
        within SPEC_SHIFT of the key (a spectrum moved further says more about the register than the dynamic)."""
        ls = [ly for ly in self.order if self.keys[ly] and abs(self.nearest(ly, k) - k) <= SPEC_SHIFT]
        if not ls:
            ls = [ly for ly in self.order if self.keys[ly]]
        ps = [self.pos[ly] for ly in ls]
        if len(ls) == 1:
            return self.spectrum(ls[0], k)
        if d <= ps[0]:
            s0, s1 = self.spectrum(ls[0], k), self.spectrum(ls[1], k)
            ext = np.clip((s0 - s1) / (ps[1] - ps[0]) * (ps[0] - d) * self.PP_EXTRA, -18.0, 18.0)
            return s0 + ext
        if d >= ps[-1]:
            s0, s1 = self.spectrum(ls[-2], k), self.spectrum(ls[-1], k)
            ext = np.clip((s1 - s0) / (ps[-1] - ps[-2]) * (d - ps[-1]) * self.FF_EXTRA, -8.0, 8.0)
            return s1 + ext
        i = int(np.searchsorted(ps, d, side="right") - 1)
        i = min(i, len(ls) - 2)
        f = (d - ps[i]) / (ps[i + 1] - ps[i])
        return (1.0 - f) * self.spectrum(ls[i], k) + f * self.spectrum(ls[i + 1], k)

    def morph(self, k: int, d: float, layer: str) -> tuple[np.ndarray | None, float]:
        """(FIR or None, make-up gain dB) that turns the audio layer at key k into a strike of dynamic d."""
        dq = round(d * D_STEPS) / D_STEPS
        key = (k, dq, layer)
        hit = self._fir_cache.get(key)
        if hit is None:
            s = self.spectrum(layer, k)
            g = np.clip(self.target(k, dq) - s, *MORPH_LIMIT)
            if np.max(np.abs(g)) < 0.05:
                hit = (None, 0.0)
            else:
                hz = L.band_hz(midi_to_hz(k))
                ok = hz < 0.45 * SR
                kw = self._kw.get(k)
                if kw is None:
                    kw = self._kw[k] = D.k_weight_db(hz[ok])
                w = 10 ** ((s[ok] + kw) / 10.0)
                dl = 10 * np.log10(np.sum(w * 10 ** (g[ok] / 10.0)) / np.sum(w))
                hit = (D.morph_fir(hz[ok], g[ok]), float(-dl))
            if len(self._fir_cache) > 4096:
                self._fir_cache.clear()
            self._fir_cache[key] = hit
        return hit

    def strike_eq(self, jit: np.ndarray) -> list[np.ndarray]:
        """Per-strike variation (where and how the hammer meets a tine that is never at rest in the same way):
        two gentle peaking filters at random frequencies (120 Hz..5 kHz) change the partial balance a little, a
        random 2nd-order allpass (150 Hz..3 kHz) changes the partials' relative phases: every strike has another
        waveform, the key keeps its voice. Deterministic per seed."""
        out = []
        for j in (2, 4):
            f = float(np.exp(np.log(120.0) + (np.log(5000.0) - np.log(120.0)) * jit[j]))
            g = self.strike_eq_db * float(jit[j + 1])
            if abs(g) > 0.02:
                out.append(D.biquad("peak", f, 1.0, g))
        if self.strike_phase:
            f = float(np.exp(np.log(150.0) + (np.log(3000.0) - np.log(150.0)) * jit[6]))
            out.append(D.allpass2(f, 0.5 + 0.5 * jit[7]))
        return out

    # ---- audio --------------------------------------------------------------------------------------------
    @staticmethod
    def read(sid: str, shift: float, n: int) -> np.ndarray:
        """n samples of a prepared note read `shift` semitones above its recorded pitch (zeros past its end)."""
        x = L.load(sid)
        step = 2.0 ** (shift / 12.0)
        y = np.zeros(n)
        if abs(step - 1.0) < 1e-9:
            seg = np.asarray(x[:n], dtype=np.float64)
            y[:len(seg)] = seg
            return y
        m = int(min(n, np.floor((len(x) - 1) / step)))
        if m > 0:
            need = min(len(x), int(m * step) + 80)
            y[:m] = resample(np.asarray(x[:need]), step, out_len=m, start=0.0)
        return y

    def gate_of(self, e) -> float:
        g = float(np.clip(0.5 * e.duration, 0.06, 0.18)) if e.articulation == "staccato" else float(e.duration)
        ped = (e.params or {}).get("pedal")
        if ped is not None and self.HAS_PEDAL:
            g = max(g, float(ped))
        return g

    def release_sound(self, e, k: int, n: int, n_gate: int, at_off: float, held: float) -> np.ndarray | None:
        return None

    def voice(self, e, jit: np.ndarray, choke_t: float | None) -> np.ndarray:
        k = int(round(e.pitch))
        d = float(np.clip(e.velocity / 127.0 + self.bright_jitter * jit[0], 0.005, 1.0))
        layer, r = self.audio_layer(e.pitch, d)
        sid = f"{self.INST}/{r}/{layer}"
        p = e.params or {}
        shift = e.pitch - r + (float(p.get("detune", 0.0)) + self.fine.get(f"{sid}@{k}", 0.0)) / 100.0
        gate = self.gate_of(e)
        damped = self.DAMPER_TOP is None or k <= self.DAMPER_TOP
        t60 = self.t60_damper(k) if damped else self.T60_UNDAMPED_EXTRA
        rel = min(self.tail - 0.02, max(1.75 * t60 + 0.05, 0.25))
        n_gate = int(round(gate * SR))
        n = n_gate + int(rel * SR)
        n_choke = None
        if choke_t is not None and choke_t * SR < n:
            n_choke = int(choke_t * SR)
            n = min(n, n_choke + int(self.CHOKE * SR))
        y = self.read(sid, shift, n)
        env = D.damper_gain(n, n_gate, t60)
        nf = min(n, int(0.03 * SR))
        env[n - nf:] *= D.cos_out(nf)
        if n_choke is not None and n_choke < n:
            env[n_choke:] *= D.cos_out(n - n_choke)
        if n_gate < n and (n_choke is None or n_choke > n_gate):
            w = max(1, min(n_gate, int(0.05 * SR)))
            at_off = float(np.sqrt(np.mean(y[n_gate - w:n_gate] ** 2) + 1e-20))
        else:
            at_off = 0.0
        y *= env
        if at_off > 0.0:
            rs = self.release_sound(e, k, n, n_gate, at_off, gate)
            if rs is not None:
                y[n_gate:n_gate + len(rs)] += rs
        fir, makeup = self.morph(k, d, layer)
        if fir is not None:
            y = D.convolve_head(y, fir)
        sos = self.strike_eq(jit)
        if sos:
            y = D.signal.sosfilt(np.concatenate(sos, axis=0), y)
        if e.expr:                           # expression = volume curve (held after the note-off)
            pts = np.asarray(e.expr, dtype=float)
            tb = np.arange(0, n + 256, 256) / SR
            gx = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
            y *= np.interp(np.arange(n), tb * SR, gx)
        level = (self.level_db(e.velocity) + self.norm[sid] + makeup + self.loud_db(k, d)
                 + self.level_jitter_db * jit[1])
        return y * 10 ** (level / 20.0)

    def tremolo_of(self, e) -> tuple[str, float, float] | None:
        p = e.params or {}
        t = p.get("tremolo")
        if not t and not p.get("tremolo_depth"):
            return None
        depth = self.TREMOLO["depth"]
        if t is not None and not isinstance(t, bool):
            depth = float(t)
        if p.get("tremolo_depth") is not None:
            depth = float(p["tremolo_depth"])
        if depth <= 0.0:
            return None
        return (p.get("tremolo_mode", self.TREMOLO["mode"]), float(p.get("tremolo_rate", self.TREMOLO["rate"])),
                float(np.clip(depth, 0.0, 1.0)))

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        keys = [int(round(e.pitch)) for e in notes]
        jits = rng.uniform(-1.0, 1.0, size=(len(notes), 8))   # brightness, level, (f, g) x 2 EQ, allpass (f, q)
        for c in (2, 4, 6, 7):
            jits[:, c] = rng.uniform(0.0, 1.0, size=len(notes))
        last: dict = {}
        for i, e in enumerate(notes):
            choke = None
            for j in range(i + 1, len(notes)):
                if keys[j] == keys[i] and notes[j].start >= e.start:
                    choke = notes[j].start - e.start
                    break
            if choke is not None and choke <= 0.0:
                continue                      # an identical strike at the same instant: one tine, one note
            jit = jits[i]
            if keys[i] in last and e.start - last[keys[i]] < self.RESTRIKE[0]:
                jit = jit.copy()              # the hammer meets a tine that is still swinging
                jit[:2] *= self.RESTRIKE[1]
            last[keys[i]] = e.start
            y = self.voice(e, jit, choke)
            s0 = int(round(e.start * SR))
            m = min(len(y), n - s0)
            if m <= 0:
                continue
            trem = self.tremolo_of(e)
            if trem is None:
                out[s0:s0 + m] += y[:m, None]
            else:
                out[s0:s0 + m] += y[:m, None] * D.tremolo_gains(s0, m, trem[1], trem[2], trem[0])
        self.last_gain_reduction_db = 0.0
        if not self.calibrating:
            out, self.last_gain_reduction_db = D.safety_limiter(out, thr_db=self.LIMIT_DB)
        return out


class Rhodes(EPiano):
    """1977 Rhodes Mark I Stage 73 (jRhodes3d): E1 .. E7, five layers from bell-like to the bark; dampers on
    every key (times from the library's own mapping: 0.5 s in the bass to 0.2 s at the top); the Suitcase
    model's stereo panning tremolo as an option."""
    id = "rhodes"
    name = "Rhodes Mark I Stage 73 (jRhodes3d, Jeff Learman)"
    INST = "rhodes"
    LOW, HIGH = 28, 100
    tail = 1.5
    gamma = (1.5, 1.2)
    T60_DAMP = [(28, 0.50), (43, 0.50), (55, 0.40), (64, 0.30), (84, 0.30), (100, 0.20)]
    TREMOLO = {"mode": "pan", "rate": 5.0, "depth": 0.6}


class Wurlitzer(EPiano):
    """Wurlitzer EP200 (Greg Sullivan): A1 .. C7, four dynamics from a round pp to the bite of the reed driven
    hard; every recording is continued past its cut by the reed model (epianos_tail); the 200's amplitude tremolo
    as an option. The top keys have no dampers."""
    id = "wurlitzer"
    name = "Wurlitzer EP200 (Greg Sullivan's E-Pianos)"
    INST = "wurlitzer"
    LOW, HIGH = 33, 96
    tail = 2.0
    gamma = (1.6, 1.2)
    T60_DAMP = [(33, 0.25), (57, 0.16), (82, 0.12)]
    DAMPER_TOP = 82                    # A#5: the 50th of the 64 reeds
    T60_UNDAMPED_EXTRA = 1.0
    TREMOLO = {"mode": "amp", "rate": 5.6, "depth": 0.5}


class ElectricGrand(EPiano):
    """Yamaha CP80 electric grand (Greg Sullivan): A0 .. C8, real strings with pickups, four dynamics; 57 of the
    81 recordings are continued past their cut (2.5 .. 22.8 s in) by their partials; dampers as on a grand (none
    above F6), times of a shorter scale than the concert grand's."""
    id = "electric_grand"
    name = "Electric grand, Yamaha CP80 (Greg Sullivan's E-Pianos)"
    INST = "electric_grand"
    LOW, HIGH = 21, 108
    tail = 2.5
    gamma = (1.7, 1.25)
    MAX_SHIFT = 6.5                    # A0 .. D1 are the D#1 string read lower
    T60_DAMP = [(21, 1.1), (33, 0.75), (45, 0.45), (57, 0.30), (69, 0.22), (81, 0.18), (89, 0.20)]
    DAMPER_TOP = 89
    T60_UNDAMPED_EXTRA = 1.4
    TREMOLO = {"mode": "pan", "rate": 4.5, "depth": 0.45}


class Pianet(EPiano):
    """Hohner Pianet T (Greg Sullivan): F1 .. E6, two dynamics; a sticky pad plucks the reed when the key goes
    down and lands on it again when the key comes up: the recorded release sound. No sustain pedal exists."""
    id = "pianet"
    name = "Hohner Pianet T (Greg Sullivan's E-Pianos)"
    INST = "pianet"
    LOW, HIGH = 29, 88
    tail = 1.0
    gamma = (1.5, 1.2)
    T60_DAMP = [(29, 0.22), (60, 0.14), (88, 0.10)]
    HAS_PEDAL = False
    TREMOLO = {"mode": "amp", "rate": 5.0, "depth": 0.4}     # an amplifier's tremolo: the Pianet T has none
    REL_DECAY_DB_S = 6.0               # the release sound fades with the time the key was held (library mapping)

    def release_sound(self, e, k, n, n_gate, at_off, held):
        """The pad landing on the reed: the recorded release of the nearest key, read at the note's pitch, at the
        level the library's mapping gives it relative to the note, lowered 6 dB per second the key was held."""
        rel = (e.params or {}).get("release", True)
        if rel is False or rel == 0:
            return None
        rk = min(self.rel_keys, key=lambda r: (abs(r - k), r))
        nr = min(n - n_gate, int(0.3 * SR))
        if nr <= 0:
            return None
        ry = self.read(f"pianet/{rk}/release", e.pitch - rk, nr)
        ry[nr - min(nr, 240):] *= D.cos_out(min(nr, 240))
        gain = 1.0 if rel is True else float(rel)
        return ry * gain * 10 ** ((L.PIANET_REL_DB[rk] + 2.0 - self.REL_DECAY_DB_S * min(held, 6.0)) / 20.0)

    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            r = (e.params or {}).get("release")
            if r is not None and not isinstance(r, bool) and not (0.0 <= float(r) <= 2.0):
                out.append(f"{self.id}: params.release {r} outside 0..2 at t={e.start:.2f}")
        return out
