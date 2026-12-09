"""A generic multi-sample player behind the Instrument interface. Instrument folders configure it (which
files, which articulations, levels, envelopes), calibrate it (tuning and loudness per sample) and override
what they need. You do not have to use it; it is here so that nobody writes the plumbing seventeen times.

Model
  Zone       one sample file: the pitch it sounds (`root`, fractional MIDI), the keys it may serve
             (`lokey..hikey`), its dynamic `layer` (0..1, where it sits between pp and ff), a static trim
             (`gain_db`, from calibration) and a round-robin index.
  ArtSpec    one articulation: its zones plus envelope/level settings.
  Sampler    an Instrument whose `render_notes` plays every note by
               1. dynamic d(t) = (velocity/127) ** vel_curve * expr(t)
               2. equal-power crossfade between the two layers around d(t) (continuous, so crescendos morph
                  timbre as well as level), plus a level curve dyn_gain_db(d)
               3. resampling each zone to the note's pitch (one windowed-sinc pass, no aliasing)
               4. an attack fade (click-safe), legato transitions (skip the sample's attack and crossfade),
                  a release curve after note-off, and sustain extension for notes longer than the sample.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import SR
from .dsp import mix_into, raised_cosine, release_curve
from .events import NoteEvent
from .instrument import Instrument
from .resample import resample
from .samples import load_sample

CTRL = 64  # control-rate block size for dynamics (samples)


@dataclass
class Zone:
    path: Path
    root: float                 # sounding pitch of the file, MIDI (fractional = measured tuning)
    lokey: float = 0
    hikey: float = 127
    layer: float = 0.6          # dynamic position 0..1 of this recording (pp ~0.2, mf ~0.55, ff ~0.9)
    gain_db: float = 0.0        # static trim (loudness normalisation from calibration)
    rr: int = 0                 # round-robin index (0-based) within (key range, layer)
    start: float = 0.0          # seconds to skip at the beginning of the file (leading silence)

    def covers(self, pitch: float) -> bool:
        return self.lokey <= pitch <= self.hikey


@dataclass
class ArtSpec:
    zones: list[Zone]
    attack: float = 0.004               # s, raised-cosine fade-in on a normal note (keeps the sample's own attack)
    release: float = 0.5                # s, release curve after note-off
    release_shape: float = 4.0          # steepness of the release curve (higher = faster initial drop)
    one_shot: bool = False              # ignore note-off: play the sample out (pizz, staccato, hits); capped by max_len
    max_len: float | None = None        # s, hard cap for one-shots (then a `release` fade)
    legato_attack: float = 0.07         # s, fade-in for a legato note
    legato_skip: float = 0.10           # s, how much of the sample's attack a legato note skips
    legato_overlap: float = 0.06        # s, how long the previous note keeps sounding under a legato note
    dyn_range_db: float = 18.0          # level change from d=0 to d=1 on top of the layer timbre change
    vel_curve: float = 1.0              # exponent on velocity/127
    gain_db: float = 0.0                # articulation trim (calibration to the -20 LUFS reference)
    xfade_layers: bool = True           # continuous layer crossfade (False: pick nearest layer once)
    loop_from: float = 0.35             # sustain extension: loop region as fractions of the sample length
    loop_to: float = 0.85
    loop_xfade: float = 0.25            # s


class Sampler(Instrument):
    """Subclass, set id/family/ranges/max_polyphony/tail, and fill `self.arts` (articulation -> ArtSpec)
    in __init__. Articulation aliases may map several names to the same ArtSpec."""

    def __init__(self, **options):
        super().__init__(**options)
        self.arts: dict[str, ArtSpec] = {}
        self._rr_counter: dict = {}

    # ---- levels -----------------------------------------------------------------------------------
    def dyn_gain_db(self, d: np.ndarray, spec: ArtSpec) -> np.ndarray:
        """Extra level from the dynamic d (0..1): 0 dB at d = 1, -dyn_range_db at d = 0 (linear in dB)."""
        return spec.dyn_range_db * (np.clip(d, 0.0, 1.0) - 1.0)

    def note_gain_db(self, e: NoteEvent, spec: ArtSpec) -> float:
        """Per-note static trim hook (e.g. range-dependent balance). Default 0."""
        return 0.0

    # ---- zone choice ------------------------------------------------------------------------------
    def candidates(self, spec: ArtSpec, pitch: float) -> list[Zone]:
        zs = [z for z in spec.zones if z.covers(pitch)]
        if not zs:  # nearest roots
            dmin = min(abs(z.root - pitch) for z in spec.zones)
            zs = [z for z in spec.zones if abs(z.root - pitch) <= dmin + 0.51]
        return zs

    def layers(self, zs: list[Zone]) -> list[float]:
        return sorted({round(z.layer, 4) for z in zs})

    def pick(self, zs: list[Zone], layer: float, pitch: float, rng) -> Zone:
        pool = [z for z in zs if round(z.layer, 4) == layer]
        # prefer the zone whose root is nearest (smallest shift = most natural)
        best = min(abs(z.root - pitch) for z in pool)
        pool = [z for z in pool if abs(z.root - pitch) <= best + 1e-6]
        key = (round(pitch, 2), layer)
        i = self._rr_counter.get(key, int(rng.integers(0, 1 << 16)))
        self._rr_counter[key] = i + 1
        pool.sort(key=lambda z: z.rr)
        return pool[i % len(pool)]

    # ---- audio ------------------------------------------------------------------------------------
    @staticmethod
    def extend(x: np.ndarray, need: int, spec: ArtSpec) -> np.ndarray:
        """Make a sample at least `need` samples long by crossfade-looping its sustained middle."""
        if len(x) >= need:
            return x
        a = int(len(x) * spec.loop_from)
        b = int(len(x) * spec.loop_to)
        xf = min(int(spec.loop_xfade * SR), (b - a) // 3)
        if b - a < 4 * xf or xf < 32:
            pad = np.zeros((need - len(x), x.shape[1]), dtype=np.float32)
            return np.concatenate([x, pad])
        seg = x[a:b].astype(np.float64)
        fin = np.sqrt(raised_cosine(xf, True))[:, None]
        fout = np.sqrt(raised_cosine(xf, False))[:, None]
        out = x[:b].astype(np.float64)
        while len(out) < need:
            tail = out[-xf:] * fout + seg[:xf] * fin
            out = np.concatenate([out[:-xf], tail, seg[xf:]])
        return out.astype(np.float32)

    def play_zone(self, z: Zone, pitch: float, n_out: int, skip: float, spec: ArtSpec, cents: float = 0.0) -> np.ndarray:
        x = load_sample(z.path)
        step = 2.0 ** ((pitch - z.root + cents / 100.0) / 12.0)
        start = (z.start + skip) * SR
        need = int(start + n_out * step) + 64
        if need > len(x):
            if spec.one_shot:   # never loop a one-shot: let it end, pad with silence
                x = np.concatenate([x, np.zeros((need - len(x), x.shape[1]), dtype=np.float32)])
            else:
                x = self.extend(x, need, spec)
        if abs(step - 1.0) < 1e-9 and float(start).is_integer():
            s = int(start)
            y = np.zeros((n_out, 2), dtype=np.float32)
            seg = x[s:s + n_out]
            y[:len(seg)] = seg
            return y
        return resample(x, step, out_len=n_out, start=start)

    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self._rr_counter = {}
        # legato links: a legato note "connects" if some note ended within 40 ms of its start; that earlier
        # note then keeps sounding for legato_overlap under it (a bow change / slur instead of a gap)
        ends = np.array([e.end for e in notes]) if notes else np.zeros(0)
        connected_flags = []
        extend_prev = np.zeros(len(notes), dtype=bool)
        for i, e in enumerate(notes):
            c = False
            if self.is_legato(e):
                near = np.nonzero((np.abs(ends - e.start) < 0.04) & (np.arange(len(notes)) != i))[0]
                if len(near):
                    c = True
                    extend_prev[near] = True
            connected_flags.append(c)
        for i, e in enumerate(notes):
            spec = self.arts[e.articulation]
            connected = connected_flags[i]
            if spec.one_shot:
                gate = float(e.params.get("hold", spec.max_len if spec.max_len else 30.0))
            else:
                gate = e.duration + (spec.legato_overlap if extend_prev[i] else 0.0)
            total = gate + spec.release
            n_note = int(np.ceil(total * SR))
            gate_s = int(round(gate * SR))
            # dynamic curve at control rate: d(t) = (velocity/127) ** vel_curve * expr(t)
            nb = n_note // CTRL + 2
            tb = np.arange(nb) * CTRL / SR
            if e.expr:
                pts = np.asarray(e.expr, dtype=float)
                ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
            else:
                ex = np.ones(nb)
            d = np.clip((float(e.velocity) / 127.0) ** spec.vel_curve * ex, 0.0, 1.0)
            zs = self.candidates(spec, e.pitch)
            levels = self.layers(zs)
            weights = self._layer_weights(d, levels, spec.xfade_layers)
            level_db = self.dyn_gain_db(d, spec) + spec.gain_db + self.note_gain_db(e, spec)
            skip = spec.legato_skip if connected else 0.0
            att = spec.legato_attack if connected else spec.attack
            cents = float(e.params.get("detune", 0.0))
            buf = np.zeros((n_note, 2), dtype=np.float64)
            for li, lv in enumerate(levels):
                w = weights[li]
                if w.max() < 1e-3:
                    continue
                z = self.pick(zs, lv, e.pitch, rng)
                y = self.play_zone(z, e.pitch, n_note, skip, spec, cents).astype(np.float64)
                g = w * 10.0 ** ((level_db + z.gain_db) / 20.0)
                gs = np.interp(np.arange(n_note), tb * SR, g)
                buf += y * gs[:, None]
            # envelope: attack fade, release after gate
            env = np.ones(n_note)
            a = max(1, int(att * SR))
            env[:a] = raised_cosine(min(a, n_note), True)[:min(a, n_note)]
            r = n_note - gate_s
            if r > 0:
                env[gate_s:] *= release_curve(r, spec.release_shape)
            buf *= env[:, None]
            mix_into(out, buf, int(round(e.start * SR)))
        return out

    @staticmethod
    def _layer_weights(d: np.ndarray, levels: list[float], xfade: bool) -> list[np.ndarray]:
        k = len(levels)
        if k == 1:
            return [np.ones_like(d)]
        lv = np.array(levels)
        if not xfade:
            i = int(np.argmin(np.abs(lv - d[0])))
            return [np.ones_like(d) if j == i else np.zeros_like(d) for j in range(k)]
        ws = [np.zeros_like(d) for _ in range(k)]
        dc = np.clip(d, lv[0], lv[-1])
        idx = np.clip(np.searchsorted(lv, dc, side="right") - 1, 0, k - 2)
        frac = (dc - lv[idx]) / (lv[idx + 1] - lv[idx])
        for j in range(k):
            ws[j] = np.where(idx == j, np.cos(frac * np.pi / 2), 0.0) + np.where(idx + 1 == j, np.sin(frac * np.pi / 2), 0.0)
        return ws
