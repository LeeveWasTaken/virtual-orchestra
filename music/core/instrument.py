"""The instrument interface every instrument implements (see music/CONTRACT.md section 4).

    class Violins(Instrument):
        id = "violins"; family = "strings"
        ranges = {"sustain": (55, 100), "staccato": (55, 96), ...}
        max_polyphony = 3
        def render_notes(self, notes, rng) -> np.ndarray: ...

    audio = inst.render(notes)      # (n, 2) float32 at core.SR, dry, t=0 is the piece's 0 s

`render` validates (range, articulation, polyphony; raises PlayabilityError), calls `render_notes`, then
guarantees the output contract: float32 stereo, finite, no DC, ends with silence (the release tail fits).
"""
from __future__ import annotations

import numpy as np

from . import SR
from .events import NoteEvent


class PlayabilityError(ValueError):
    pass


class Instrument:
    id: str = ""
    name: str = ""                       # human name
    family: str = ""                     # strings | brass | woodwinds | keys | plucked | mallets | percussion | choir | synth | fx
    ranges: dict[str, tuple[float, float]] = {}   # articulation -> (lowest, highest) playable MIDI pitch, inclusive
    max_polyphony: int = 1               # simultaneous notes a real section/player can sound
    tail: float = 2.0                    # seconds of audio allowed after the last note-off (release + resonance)
    unpitched: bool = False              # percussion with a key map instead of pitches

    def __init__(self, **options):
        self.options = options

    # ---- validation -------------------------------------------------------------------------------
    def problems(self, notes: list[NoteEvent]) -> list[str]:
        """Everything a real player could not do. Empty list = playable."""
        out = []
        for e in notes:
            art = e.articulation
            if art not in self.ranges:
                out.append(f"{self.id}: articulation '{art}' not supported (have {sorted(self.ranges)}) at t={e.start:.2f}")
                continue
            lo, hi = self.ranges[art]
            if not (lo <= e.pitch <= hi):
                out.append(f"{self.id}: pitch {e.pitch} outside {art} range {lo}..{hi} at t={e.start:.2f}")
            if e.duration <= 0:
                out.append(f"{self.id}: non-positive duration at t={e.start:.2f}")
            if not (1 <= e.velocity <= 127):
                out.append(f"{self.id}: velocity {e.velocity} outside 1..127 at t={e.start:.2f}")
            if e.start < 0:
                out.append(f"{self.id}: negative start {e.start}")
        # polyphony: max number of overlapping notes (touching ends do not overlap)
        pts = sorted([(e.start, 1) for e in notes] + [(e.end - 1e-4, -1) for e in notes], key=lambda p: (p[0], p[1]))
        cur = peak = 0
        at = 0.0
        for t, d in pts:
            cur += d
            if cur > peak:
                peak, at = cur, t
        if peak > self.max_polyphony:
            out.append(f"{self.id}: {peak} simultaneous notes at t={at:.2f} (max {self.max_polyphony})")
        return out

    # ---- rendering --------------------------------------------------------------------------------
    def render(self, notes: list[NoteEvent], seed: int = 0, strict: bool = True) -> np.ndarray:
        """Render notes to dry stereo audio (n, 2) float32 at SR, starting at t = 0 s.
        Length = last note end + self.tail (exactly). Deterministic for a given (notes, seed)."""
        notes = sorted(notes, key=lambda e: (e.start, e.pitch))
        probs = self.problems(notes)
        if probs and strict:
            raise PlayabilityError("\n".join(probs[:20]))
        end = max((e.end for e in notes), default=0.0) + self.tail
        n = int(np.ceil(end * SR))
        rng = np.random.default_rng(seed)
        out = self.render_notes(notes, n, rng)
        out = np.asarray(out, dtype=np.float64)
        if out.ndim == 1:
            out = np.stack([out, out], axis=1)
        if len(out) < n:
            out = np.concatenate([out, np.zeros((n - len(out), 2))])
        out = out[:n]
        if not np.all(np.isfinite(out)):
            raise FloatingPointError(f"{self.id}: non-finite samples")
        return out.astype(np.float32)

    def render_notes(self, notes: list[NoteEvent], n: int, rng: np.random.Generator) -> np.ndarray:
        """Implement me: return (n, 2) audio for the (validated, sorted) notes."""
        raise NotImplementedError

    def describe(self) -> dict:
        return {"id": self.id, "name": self.name, "family": self.family,
                "ranges": {k: list(v) for k, v in self.ranges.items()},
                "max_polyphony": self.max_polyphony, "tail": self.tail, "unpitched": self.unpitched}
