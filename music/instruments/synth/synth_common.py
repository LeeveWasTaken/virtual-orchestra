"""synth_common.py - what the songwriter synths (synth_lead, synth_bass, synth_keys, synth_strings) share:
the base class with named sounds and a loudness calibration per sound, and the reading of note params.

instrument.py (the dark layer: synth_sub, synth_arp, synth_pad) does not use this module and is not changed
by it; the few lines that repeat its helpers do so on purpose, so those three ids keep rendering exactly as
they did.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parents[1]), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402

import synth_dsp as D  # noqa: E402

CAL_PATH = _HERE / "calibration.json"
REF_DYN = 96.0 / 127.0        # velocity 96 = the calibration point (CONTRACT section 5)
LEGATO_GAP = 0.04             # s: a note starting this close to the previous end is "connected"


def load_cal() -> dict:
    try:
        return json.loads(CAL_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def param(e: NoteEvent, key: str, default: float, lo: float, hi: float) -> float:
    """A numeric note param, clipped to lo..hi; the default if it is missing or not a number."""
    try:
        v = float((e.params or {}).get(key, default))
    except (TypeError, ValueError):
        v = default
    if not math.isfinite(v):
        v = default
    return float(np.clip(v, lo, hi))


def curve(e: NoteEvent, key: str, t_rel: np.ndarray, default: float, lo: float, hi: float) -> np.ndarray:
    """A note param that is a number or a curve [[t_seconds_from_note_start, value], ...] (linear, held flat
    outside), evaluated at t_rel and clipped."""
    v = (e.params or {}).get(key, default)
    try:
        if isinstance(v, (list, tuple)):
            pts = np.asarray(v, dtype=float)
            out = np.interp(t_rel, pts[:, 0], pts[:, 1])
        else:
            out = np.full(len(t_rel), float(v))
    except (TypeError, ValueError, IndexError):
        out = np.full(len(t_rel), float(default))
    return np.clip(np.where(np.isfinite(out), out, default), lo, hi)


def bend(e: NoteEvent, t_rel: np.ndarray) -> np.ndarray:
    """params["bend"] = [[t_seconds_from_note_start, semitones], ...] (linear, held flat outside), +-12."""
    if not (e.params or {}).get("bend"):
        return np.zeros(len(t_rel))
    return curve(e, "bend", t_rel, 0.0, -12.0, 12.0)


def expr(e: NoteEvent, t_rel: np.ndarray) -> np.ndarray:
    """The expression curve alone (0..1), 1 if none."""
    if not e.expr:
        return np.ones(len(t_rel))
    pts = np.asarray(e.expr, dtype=float)
    return np.interp(t_rel, pts[:, 0], pts[:, 1])


def cents_for_beat(f0: float, beat_hz: float) -> float:
    """Detune in cents that makes two partials at f0 beat at beat_hz."""
    return 1200.0 * math.log2(1.0 + beat_hz / f0)


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


class SongSynth(Instrument):
    """A synth with named sounds. `create("<id>", sound="...")` sets the sound of the whole part,
    `NoteEvent.params["sound"]` of one note. Each sound is calibrated on its own (calibration.json)."""
    family = "synth"
    gamma = 1.2               # level = (dynamic / dynamic@vel96) ** gamma
    gamma_hi = None           # the exponent above velocity 96, if it is not the same
    base = 0.1                # raw output scale before calibration
    SOUNDS: dict[str, dict] = {}
    default_sound = ""

    def __init__(self, calibrated: bool = True, limiter: bool = True, sound: str | None = None, **options):
        super().__init__(**options)
        if sound is not None and sound not in self.SOUNDS:
            raise ValueError(f"{self.id}: no sound '{sound}' (have {sorted(self.SOUNDS)})")
        self.sound = sound or self.default_sound
        self.calibrated = calibrated
        self.limiter = limiter
        cal = load_cal().get(self.id, {}).get("sounds", {}) if calibrated else {}
        self._cal = {s: (np.asarray(c["pitch"], dtype=float), np.asarray(c["gain_db"], dtype=float))
                     for s, c in cal.items()}
        self.last_limiter_gr_db = 0.0

    # ---- sounds --------------------------------------------------------------------------------------
    def sound_name(self, e: NoteEvent) -> str:
        return str((e.params or {}).get("sound", self.sound))

    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            s = self.sound_name(e)
            if s not in self.SOUNDS:
                out.append(f"{self.id}: no sound '{s}' (have {sorted(self.SOUNDS)}) at t={e.start:.2f}")
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["sounds"] = list(self.SOUNDS)
        d["default_sound"] = self.default_sound
        return d

    # ---- level ---------------------------------------------------------------------------------------
    def cal_gain(self, sound: str, pitch: float) -> float:
        c = self._cal.get(sound)
        if c is None:
            return 1.0
        return float(10 ** (np.interp(pitch, c[0], c[1]) / 20))

    def level(self, dyn):
        r = np.maximum(dyn, 1e-4) / REF_DYN
        if self.gamma_hi is None:
            return r ** self.gamma
        return np.where(r <= 1.0, r ** self.gamma, r ** self.gamma_hi)

    def _finish(self, out: np.ndarray) -> np.ndarray:
        self.last_limiter_gr_db = 0.0
        if self.limiter:
            out, self.last_limiter_gr_db = D.safety_limit(out, -2.0)
        return out
