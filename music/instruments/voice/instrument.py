"""Sung voices: wordless solo singers and a chamber choir of real voices.

    from core.registry import create
    s = create("voice_soprano")        # VocalSet singer f3; also voice_mezzo (f5), voice_tenor (m3), voice_bass (m8)
    audio = s.render(notes, seed=0)    # (n, 2) float32, dry; both channels alike (the recordings are mono)

Articulations sustain, legato, staccato; params: vowel a e i o u (default a), tone "vibrato" (as recorded, the
default) or "straight". README.md has the ranges, the measurements and what no measurement can tell.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
import voice_choir  # noqa: E402
import voice_legato  # noqa: E402
from voice_engine import VOWELS, Line, covered, norm_vowel, reach  # noqa: E402


class SoloVoice(Instrument):
    """One VocalSet singer. One note at a time."""
    family = "choir"
    max_polyphony = 1
    tail = 0.5
    singer = ""
    level_db = 0.0                      # set so that velocity 96 reads -20 LUFS (test_voice.py measures it)

    top_trim = 0                        # semitones left off the top of what the takes reach (argued in the class)

    def __init__(self, **options):
        super().__init__(**options)
        lo, hi = covered(self.singer, ("f", "p"))
        hi -= self.top_trim
        self.ranges = {"sustain": (lo, hi), "legato": (lo, hi), "staccato": (lo, hi)}
        slo, shi = covered(self.singer, ("s",))
        self.straight_range = (slo, min(shi, hi))
        self.last_report: list[dict] = []

    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            try:
                norm_vowel(e.params.get("vowel"), e.articulation)
            except ValueError as ex:
                out.append(f"{self.id}: {ex} at t={e.start:.2f}")
            if str(e.params.get("tone", "vibrato")).lower() == "straight":
                lo, hi = self.straight_range
                if not (lo <= e.pitch <= hi):
                    out.append(f"{self.id}: straight tone only {lo}..{hi}, pitch {e.pitch} at t={e.start:.2f}")
        return out

    def render_notes(self, notes, n, rng):
        line = Line(self.singer, gain_db_offset=self.level_db)
        y = line.render(notes, n, rng)
        self.last_report = line.report
        return np.stack([y, y], axis=1)

    def describe(self) -> dict:
        d = super().describe()
        d["params"] = {"vowel": list(VOWELS), "tone": ["vibrato", "straight"]}
        d["straight_range"] = list(self.straight_range)
        return d

    def shift_table(self, tone: str = "vibrato") -> dict:
        """For every semitone of the range and every vowel: how far the nearest recorded note is."""
        layers = ("s",) if tone == "straight" else ("f", "p")
        lo, hi = self.straight_range if tone == "straight" else self.ranges["sustain"]
        return {p: {v: reach(self.singer, layers, p, v) for v in VOWELS} for p in range(int(lo), int(hi) + 1)}


class Soprano(SoloVoice):
    id = "voice_soprano"
    name = "Soprano (VocalSet, singer f3)"
    singer = "f3"
    level_db = -0.45
    top_trim = 2                        # A5 and A#5 would be her G#5 raised: scale notes of 0.2 s with a vibrato of
                                        # 90 cents, the only notes of the four voices whose short notes measured
                                        # more than 5 cents off (no straight-tone take is within reach up there)


class Mezzo(SoloVoice):
    id = "voice_mezzo"
    name = "Mezzo-soprano (VocalSet, singer f5)"
    singer = "f5"
    level_db = -0.35


class Tenor(SoloVoice):
    id = "voice_tenor"
    name = "Tenor (VocalSet, singer m3)"
    singer = "m3"
    level_db = -0.1


class Bass(SoloVoice):
    id = "voice_bass"
    name = "Bass (VocalSet, singer m8)"
    singer = "m8"
    level_db = -0.19


class LegatoVoice(Instrument):
    """Karoryfer's legato vocal: a low man's voice on "a" whose slurs are recordings (voice_legato.py)."""
    id = "voice_legato"
    name = "Low voice with recorded slurs (Karoryfer legato vocal)"
    family = "choir"
    max_polyphony = 1
    tail = 0.5
    ranges = {"sustain": (voice_legato.LOW, voice_legato.HIGH), "legato": (voice_legato.LOW, voice_legato.HIGH),
              "staccato": (voice_legato.LOW, voice_legato.HIGH)}
    level_db = -1.70

    def __init__(self, **options):
        super().__init__(**options)
        self.last_report: list[dict] = []

    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            v = e.params.get("vowel")
            if v is not None and norm_vowel(v) != "a":
                out.append(f"{self.id}: only the vowel a was recorded, not '{v}' at t={e.start:.2f}")
        return out

    def render_notes(self, notes, n, rng):
        self.last_report = []
        return voice_legato.render(notes, n, rng, self.level_db, self.last_report)

    def describe(self) -> dict:
        d = super().describe()
        d["params"] = {"vowel": ["a"]}
        return d


class ChamberChoir(Instrument):
    """VocalSet's twenty singers as a chamber choir (voice_choir.py): straight tone, several to a part."""
    id = "chamber_choir"
    name = "Chamber choir of real voices (VocalSet, 20 singers)"
    family = "choir"
    max_polyphony = 8
    tail = 0.6
    level_db = -0.90

    def __init__(self, **options):
        super().__init__(**options)
        self.part_ranges = {p: voice_choir.part_range(p) for p in voice_choir.PARTS}
        lo = min(r[0] for r in self.part_ranges.values())
        hi = max(r[1] for r in self.part_ranges.values())
        self.ranges = {"aah": (lo, hi), "ooh": (lo, hi), "sustain": (lo, hi), "legato": (lo, hi)}
        self.last_report: list[dict] = []

    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            try:
                norm_vowel(e.params.get("vowel"), e.articulation)
            except ValueError as ex:
                out.append(f"{self.id}: {ex} at t={e.start:.2f}")
            part = str(e.params.get("part", "")).upper()[:1]
            if part:
                if part not in voice_choir.PARTS:
                    out.append(f"{self.id}: part '{e.params.get('part')}' is not S, A, T or B at t={e.start:.2f}")
                else:
                    lo, hi = self.part_ranges[part]
                    if not (lo <= e.pitch <= hi):
                        out.append(f"{self.id}: pitch {e.pitch} outside part {part} ({lo}..{hi}) at t={e.start:.2f}")
        return out

    def render_notes(self, notes, n, rng):
        self.last_report = []
        return voice_choir.render(notes, n, rng, self.part_ranges, self.level_db, self.last_report)

    def describe(self) -> dict:
        d = super().describe()
        d["params"] = {"vowel": list(VOWELS), "part": list(voice_choir.PARTS)}
        d["part_ranges"] = {p: list(r) for p, r in self.part_ranges.items()}
        return d


INSTRUMENTS = {"voice_soprano": lambda **kw: Soprano(**kw), "voice_mezzo": lambda **kw: Mezzo(**kw),
               "voice_tenor": lambda **kw: Tenor(**kw), "voice_bass": lambda **kw: Bass(**kw),
               "voice_legato": lambda **kw: LegatoVoice(**kw), "chamber_choir": lambda **kw: ChamberChoir(**kw)}
