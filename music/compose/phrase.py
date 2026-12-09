"""The kit's phrase notation and its feels (straight, swing).

A phrase is a line of text, one token per note:

    "C4:1 A4:3s G4:1. -:2 F4+A4:2^ | 38:1, 36:2>"

    pitch(es) : length, then flags
        C4, Bb3, F#5      a pitch by name; F4+A4 a chord (the last one written is the top note); 38 a key number
        -                 a rest
        :3  :1/2  :2/3    the length in units: a unit is an eighth note unless the score says otherwise
                          (unit=1 counts quarters), so 3 is a dotted quarter, 1/2 a sixteenth, 2/3 a triplet eighth
        s   slurred from the note before        .   short        >   accented
        ,   ghosted (soft)                      ^   left to ring
        |   a bar line: the phrase must stand on a bar line of the metre map there, or lay() raises

lay() turns the text into notes with their places in quarter notes; Part.phrase() (kit.py) writes them into a part.
A feel says where a written position is played: straight() leaves it alone, swing(ratio) moves the off-beat eighth to
`ratio` of the beat (0.5 = straight, 2/3 = triplet swing), sixteenths follow it and triplets stay even. A feel counts
from a bar line, so a phrase may start anywhere in a bar.

Grown from Lemon Street's score (music/pieces/lemon-street), which wrote its own before the kit had one.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction

from core.theory import name_to_midi
from core.timemap import MetreMap

EIGHTH = Fraction(1, 2)                  # the default unit of a length, in quarter notes
FLAGS = {"s": "slur", ".": "short", ">": "accent", ",": "ghost", "^": "ring"}
_PITCH = r"(?:[A-Ga-g][#b]{0,2}-?\d|\d{1,3})"
TOKEN = re.compile(rf"^(-|{_PITCH}(?:\+{_PITCH})*):(\d+(?:/\d+)?)([s.>,^]*)$")
EPS = 1e-9


# ---------------------------------------------------------------------------------------------- feels
def straight(q: float) -> float:
    """Quarter notes from a bar line, played where they are written."""
    return q


straight.beat = 1.0


def swing(ratio: float = 2.0 / 3.0, beat: float = 1.0):
    """A swing feel: inside every beat (`beat` quarter notes long) the half-way point is played at `ratio` of the
    beat. Everything on the binary grid follows (the first half of the beat is stretched, the second squeezed), so
    sixteenths lean with the eighths; triplets (thirds, sixths and twelfths of the beat) stay even.
    ratio 0.5 is straight, 0.6 a light swing, 2/3 the triplet, 0.75 a hard dotted shuffle. beat=0.5 swings
    sixteenths instead of eighths. Write a beat in eighths and sixteenths or in triplets, not in both: the two
    grids are placed independently (above 2/3 the swung off-beat lies later than the third triplet)."""
    if not 0.5 <= ratio < 1.0:
        raise ValueError(f"swing ratio {ratio}: the off-beat falls between 0.5 (straight) and 1 (the next beat)")
    if beat <= 0:
        raise ValueError(f"swing beat {beat}")

    def feel(q: float) -> float:
        n, f = divmod(float(q) / beat, 1.0)
        on_triplet = abs(f * 12 - round(f * 12)) < 1e-6 and abs(f * 4 - round(f * 4)) > 1e-6
        if not on_triplet:
            f = f * (ratio / 0.5) if f < 0.5 else ratio + (f - 0.5) * ((1.0 - ratio) / 0.5)
        return (n + f) * beat

    feel.beat, feel.ratio = float(beat), float(ratio)
    return feel


class Grid:
    """Positions counted in units from `at`, played with a feel: grid(pos) is the quarter note of a position,
    grid.span(pos, length) the start and the duration of a note. The feel counts from the bar line at or before
    `at` (and starts again at a later bar line only where a bar is not a whole number of the feel's beats); in a
    pickup it counts back from the first bar line, so an eighth-note pickup is the late off-beat it should be."""

    def __init__(self, at: float, metre: MetreMap | None = None, unit=EIGHTH, feel=None, reach: float = 64.0,
                 bars: list | None = None):
        self.at, self.unit, self.feel = float(at), float(unit), feel or straight
        self.metre = metre
        if bars is None:                     # `bars`: the metre map's bars, when the caller already has them
            bars = metre.bars(self.at + reach + 64.0) if metre is not None else []
        self.bars = bars
        self.anchors = self._anchors()

    def _anchors(self) -> list[float]:
        """The bar lines the feel counts from."""
        if self.feel is straight or not self.bars:
            return [self.at]
        beat = float(getattr(self.feel, "beat", 1.0))
        lines = [b.qn for b in self.bars]
        first = max([q for q in lines if q <= self.at + EPS], default=self.at)
        after = first
        b0 = next((b for b in self.bars if b.qn == first), None)
        if b0 is not None and b0.n == 0:     # a pickup is the END of a bar: its beats are counted back from bar 1
            first = b0.qn + b0.length_qn - math.ceil(b0.length_qn / beat - 1e-9) * beat
        out = [first]
        for q in lines:
            if q > after + EPS:
                k = (q - out[-1]) / beat
                if abs(k - round(k)) > 1e-6:
                    out.append(q)
        return out

    def _split(self, pos) -> tuple[float, float]:
        """(the bar line the feel counts from, quarter notes from it) for a position in units from `at`."""
        off = float(pos) * self.unit
        a = self.anchors[0]
        if len(self.anchors) > 1:
            q = self.at + off
            for x in self.anchors[1:]:
                if x <= q + EPS:
                    a = x
        return a, (self.at - a) + off

    def __call__(self, pos) -> float:
        a, x = self._split(pos)
        return a + self.feel(x)

    def span(self, pos, length) -> tuple[float, float]:
        """(start, duration) in quarter notes of a note at `pos` that is `length` units long as written."""
        a0, x0 = self._split(pos)
        a1, x1 = self._split(pos + length)
        if a0 == a1:
            return a0 + self.feel(x0), self.feel(x1) - self.feel(x0)
        q0 = a0 + self.feel(x0)
        return q0, a1 + self.feel(x1) - q0

    def bar_line(self, pos) -> tuple[bool, str]:
        """Is the written position on a bar line of the metre map? (yes or no, where it is instead)."""
        q = self.at + float(pos) * self.unit
        for b in self.bars:
            if abs(b.qn - q) < 1e-6:
                return True, f"bar {b.n}"
            if b.qn < q < b.qn + b.length_qn - 1e-6:
                return False, (f"{q - b.qn:g} of {b.length_qn:g} quarter notes into bar {b.n} "
                               f"({b.num}/{b.den})")
        return (not self.bars), "beyond the metre map"


# ---------------------------------------------------------------------------------------------- notes
@dataclass
class PNote:
    """One note (or chord) of a phrase. q0 and q1 are quarter notes from the start of the piece, after the feel."""
    pitches: list[float]
    q0: float
    q1: float
    flags: str = ""
    pos: Fraction = Fraction(0)              # units from the start of the phrase, as written
    dur: Fraction = Fraction(0)              # units, as written
    frac: float = 0.0                        # how far into the phrase it starts (0..1): for hairpins
    index: int = 0
    joined: bool = False                     # the next note is slurred onto this one, with no rest between

    @property
    def length(self) -> float:
        return self.q1 - self.q0

    slur = property(lambda self: "s" in self.flags)
    short = property(lambda self: "." in self.flags)
    accent = property(lambda self: ">" in self.flags)
    ghost = property(lambda self: "," in self.flags)
    ring = property(lambda self: "^" in self.flags)


@dataclass
class Phrase:
    notes: list[PNote] = field(default_factory=list)
    length: Fraction = Fraction(0)           # units, rests included
    start: float = 0.0                       # quarter notes
    end: float = 0.0

    def __iter__(self):
        return iter(self.notes)

    def __len__(self) -> int:
        return len(self.notes)

    def __getitem__(self, i):
        return self.notes[i]


def _pitch(tok: str) -> float:
    return float(tok) if tok.isdigit() else float(name_to_midi(tok))


def tokens(text: str) -> list:
    """The text as ("|",) and (pitches or None, length, flags) tuples; raises on anything it cannot read."""
    out = []
    for tok in text.split():
        if tok == "|":
            out.append(("|",))
            continue
        m = TOKEN.match(tok)
        if not m:
            raise ValueError(f"bad token {tok!r} (pitch:length and flags from 's.>,^'; a length is a whole number "
                             f"or a fraction such as 3/2) in: {text.strip()[:60]}...")
        pitch, d, flags = m.group(1), Fraction(m.group(2)), m.group(3)
        if d <= 0:
            raise ValueError(f"{tok!r}: a length of nothing in: {text.strip()[:60]}...")
        if pitch == "-" and flags:
            raise ValueError(f"{tok!r}: a rest takes no flags in: {text.strip()[:60]}...")
        out.append((None if pitch == "-" else [_pitch(x) for x in pitch.split("+")], d, flags))
    return out


def lay(text: str, at: float, metre: MetreMap | None = None, unit=EIGHTH, feel=None, tr: float = 0,
        bars: list | None = None) -> Phrase:
    """A phrase from quarter note `at` -> its notes with their places. `metre`: the map the bar lines are checked
    against (without one a `|` in the text is an error: nothing could check it). `tr` transposes by semitones."""
    toks = tokens(text)
    total = sum((t[1] for t in toks if t[0] != "|"), Fraction(0))
    grid = Grid(at, metre, unit, feel, reach=float(total) * float(unit), bars=bars)
    notes, pos = [], Fraction(0)
    for t in toks:
        if t[0] == "|":
            if not grid.bars:
                raise ValueError(f"a bar line needs a metre map to be checked against: {text.strip()[:60]}...")
            ok, where = grid.bar_line(pos)
            if not ok:
                raise ValueError(f"bar line after {pos} units, but that is {where}: {text.strip()[:60]}...")
            continue
        pitches, d, flags = t
        if pitches is not None:
            notes.append(PNote([p + tr for p in pitches], grid(pos), grid(pos + d), flags, pos, d,
                               float(pos / total), len(notes)))
        pos += d
    for a, b in zip(notes, notes[1:]):
        a.joined = b.slur and abs(b.q0 - a.q1) < 1e-9
    return Phrase(notes, total, grid(Fraction(0)), grid(total))


def level(vel, frac: float) -> float:
    """A dynamic at a place in a phrase (0..1): a velocity, a hairpin (from, to), or a function of the place."""
    if callable(vel):
        return float(vel(frac))
    if isinstance(vel, (tuple, list)):
        return vel[0] + (vel[1] - vel[0]) * frac
    return float(vel)
