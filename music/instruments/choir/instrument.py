"""GRAVELUCK choir: a procedural mixed choir (SATB). Our own code, no samples.

    INSTRUMENTS = {"choir": factory}

Articulations: aah (open vowel, a dark classical "ah"), ooh (closed rounded vowel), mmm (hum, lips closed),
legato (slurred line on "ah" unless params.vowel says otherwise). Any of aah/ooh/mmm also slurs with
params {"legato": True}. A slurred note (start within 40 ms of the previous note's end in the same part)
is not re-attacked: the singers glide to the new pitch (70-130 ms) and morph to the new vowel.

params (all optional)
  part    "S" | "A" | "T" | "B"   (else chosen for the whole slurred phrase from its pitches)
  vowel   "a" "e" "i" "o" "u" "m" (or "aah" "ooh" "mmm"), or a morph [[t_rel_s, vowel], ...]
  legato  True: slur to the previous note of the same part (see above)
  singers 2..12 singers on this line (default 8; level stays calibrated, the texture thins/thickens)
  breath  0..2 scale of the aspiration noise (default 1)

Constructor options (analysis / tests only; the score never needs them): calibrate (False = raw level),
singers, groups, vibrato (depth scale), variation (0 = identical singers), voiced (0 = noise only),
breath, width, itd_ms, ring (dB on F3..F7), level_gamma, level_gamma_top, debug (list: receives the
control trajectories of every phrase).

See README.md for ranges, the model and the measurements.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy import signal

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))

from core import SR  # noqa: E402
from core.dsp import mix_into  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402

from choir_data import HUM_TOP, PARTS, VOWELS  # noqa: E402
from choir_voice import PhraseSpec, render_phrase, vowel_weights  # noqa: E402

CAL_PATH = _HERE / "calibration.json"
VOWEL_ALIASES = {"aah": "a", "ah": "a", "ooh": "u", "oo": "u", "mmm": "m", "hum": "m"}
# the choral "ah" is sung tall and slightly rounded for blend
ART_DEFAULT_VOWEL = {"aah": {"a": 0.85, "o": 0.15}, "legato": {"a": 0.85, "o": 0.15}, "ooh": "u", "mmm": "m"}
CAL_CLASS = {"a": "aah", "e": "aah", "i": "aah", "o": "ooh", "u": "ooh", "m": "mmm"}
REGISTER_TILT_DB = 1.0       # top of a part's range sounds this much louder than its bottom (singers push up high)


def _norm_vowel(v):
    if isinstance(v, str):
        v = VOWEL_ALIASES.get(v.lower(), v.lower())
        if v not in VOWELS:
            raise ValueError(f"unknown vowel {v!r}")
        return v
    raise ValueError(f"bad vowel {v!r}")


class Choir(Instrument):
    id = "choir"
    name = "Mixed choir SATB (procedural)"
    family = "choir"
    ranges = {"aah": (40, 83), "ooh": (40, 83), "mmm": (40, 79), "legato": (40, 83)}
    max_polyphony = 8
    tail = 1.6
    unpitched = False

    def __init__(self, **options):
        super().__init__(**options)
        self.use_cal = bool(options.get("calibrate", True))
        self.cal = {}
        if self.use_cal and CAL_PATH.exists():
            self.cal = json.loads(CAL_PATH.read_text(encoding="utf-8")).get("offsets_db", {})

    # ---- validation -------------------------------------------------------------------------------
    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool((e.params or {}).get("legato"))

    @staticmethod
    def explicit_part(e: NoteEvent):
        p = (e.params or {}).get("part")
        return str(p).upper() if p else None

    def vowel_spec(self, e: NoteEvent):
        v = (e.params or {}).get("vowel")
        if v is None:
            return ART_DEFAULT_VOWEL[e.articulation]
        if isinstance(v, str):
            return _norm_vowel(v)
        return [[float(t), _norm_vowel(x)] for t, x in v]

    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            prm = e.params or {}
            p = self.explicit_part(e)
            if p is not None:
                if p not in PARTS:
                    out.append(f"choir: unknown part {p!r} at t={e.start:.2f}")
                    continue
                lo, hi, _ = PARTS[p]
                top = min(hi, HUM_TOP[p]) if self._is_hum(e) else hi
                if not (lo <= e.pitch <= top):
                    out.append(f"choir: pitch {e.pitch} outside part {p} range {lo}..{top} ({e.articulation}) at t={e.start:.2f}")
            if "vowel" in prm:
                try:
                    self.vowel_spec(e)
                except (ValueError, TypeError) as ex:
                    out.append(f"choir: {ex} at t={e.start:.2f}")
            if "singers" in prm and not (2 <= int(prm["singers"]) <= 12):
                out.append(f"choir: singers must be 2..12 at t={e.start:.2f}")
        return out

    def _is_hum(self, e):
        try:
            v = self.vowel_spec(e)
        except (ValueError, TypeError):
            return False
        return v == "m" or (isinstance(v, list) and any(x == "m" for _, x in v))

    # ---- phrases ----------------------------------------------------------------------------------
    def build_phrases(self, notes: list[NoteEvent]) -> list[tuple[list[int], str]]:
        N = len(notes)
        parts = [self.explicit_part(e) for e in notes]
        pred = [-1] * N
        succ = [-1] * N
        for i, e in enumerate(notes):
            if not self.is_legato(e):
                continue
            best = None
            for j in range(N):
                if j == i or succ[j] != -1 or notes[j].start >= e.start - 1e-6:
                    continue
                if abs(notes[j].end - e.start) >= 0.04:
                    continue
                if parts[i] and parts[j] and parts[i] != parts[j]:
                    continue
                cost = abs(notes[j].pitch - e.pitch) + (0 if notes[j].track == e.track else 50)
                if best is None or cost < best[0]:
                    best = (cost, j)
            if best is not None:
                pred[i] = best[1]
                succ[best[1]] = i
        phrases = []
        for i in range(N):
            if pred[i] != -1:
                continue
            chain = [i]
            while succ[chain[-1]] != -1:
                chain.append(succ[chain[-1]])
            part = next((parts[k] for k in chain if parts[k]), None) or self.auto_part([notes[k] for k in chain])
            phrases.append((chain, part))
        return phrases

    def auto_part(self, chain: list[NoteEvent]) -> str:
        ps = np.array([e.pitch for e in chain], float)
        med = float(np.median(ps))
        best = None
        for p, (lo, hi, c) in PARTS.items():
            tops = np.array([min(hi, HUM_TOP[p]) if self._is_hum(e) else hi for e in chain])
            miss = float(np.sum(np.maximum(0, lo - ps) + np.maximum(0, ps - tops)))
            key = (miss, abs(med - c))
            if best is None or key < best[0]:
                best = (key, p)
        return best[1]

    # ---- calibration ------------------------------------------------------------------------------
    def cal_db(self, part: str, cls: str, pitch: float) -> float:
        lo, hi, _ = PARTS[part]
        tilt = REGISTER_TILT_DB * ((np.clip(pitch, lo, hi) - lo) / (hi - lo) - 0.5)
        tab = self.cal.get(cls, {}).get(part)
        if not tab:
            return float(tilt) if self.use_cal else 0.0
        t = np.asarray(tab, float)
        return float(np.interp(pitch, t[:, 0], t[:, 1]) + tilt)

    # ---- rendering --------------------------------------------------------------------------------
    def _curves(self, e: NoteEvent):
        vel = float(e.velocity) / 127.0
        if e.expr:
            pts = np.asarray(e.expr, float)
            dcurve = lambda t, pts=pts, vel=vel: vel * np.interp(t, pts[:, 0], pts[:, 1])
        else:
            dcurve = lambda t, vel=vel: np.full(np.shape(t), vel) if np.ndim(t) else vel
        spec = self.vowel_spec(e)
        if isinstance(spec, list):
            ts = np.array([t for t, _ in spec], float)
            W = np.array([vowel_weights(v) for _, v in spec])
            order = np.argsort(ts, kind="stable")
            ts, W = ts[order], W[order]

            def vcurve(t, ts=ts, W=W):
                t = np.atleast_1d(t)
                return np.stack([np.interp(t, ts, W[:, k]) for k in range(W.shape[1])], axis=1)
            first = spec[0][1]
        else:
            w = vowel_weights(spec)

            def vcurve(t, w=w):
                return np.tile(w, (len(np.atleast_1d(t)), 1))
            first = spec if isinstance(spec, str) else max(spec, key=spec.get)
        return dcurve, vcurve, CAL_CLASS[first]

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        for chain, part in self.build_phrases(notes):
            evs = [notes[k] for k in chain]
            dcs, vcs, cals = [], [], []
            for e in evs:
                dc, vc, cls = self._curves(e)
                dcs.append(dc)
                vcs.append(vc)
                cals.append(self.cal_db(part, cls, e.pitch))
            spec = PhraseSpec(part, [e.pitch for e in evs], [e.start for e in evs], [e.duration for e in evs],
                              dcs, vcs, cals)
            opts = dict(self.options)
            prm = evs[0].params or {}
            for k in ("singers", "breath"):
                if k in prm:
                    opts[k] = prm[k]
            seed = int(rng.integers(0, 2 ** 62))
            st, buf = render_phrase(spec, np.random.default_rng(seed), opts)
            mix_into(out, buf, st)
        return self.output_stage(out)

    def output_stage(self, x: np.ndarray) -> np.ndarray:
        """Distance and safety: sub-sonic high-pass, gentle air absorption above ~7 kHz."""
        sos = np.concatenate([signal.butter(2, 28.0, "high", fs=SR, output="sos"),
                              signal.butter(1, 11000.0, "low", fs=SR, output="sos")])
        return signal.sosfilt(sos, x, axis=0)


INSTRUMENTS = {"choir": lambda **kw: Choir(**kw)}
