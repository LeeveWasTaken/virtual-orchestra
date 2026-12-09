"""Harmony for the kit: chord symbols, one chord table for the whole piece, and what follows from it.

    ch = Changes(s)                                     # s: the Score
    ch.rows(1, ["Fmaj9", "Dm9", "Gm9", "C13", "Am7", "D7b9", ("Gm9", "C13"), ("Fmaj9", "C7sus")])
    ch.write()                                          # every chord into the score's harmony (what the app shows)

    ch.bass(bass, bar, BOSSA, vel=64, low="G1", art="pizzicato")          # a bass line from a pattern
    ch.comp(rhodes, bar, [(3, 2.5), (7, 1.5, "next")], vel=70, voicing=voices, feel=swing(0.64))
    ch.pad(rhodes, bar, vel=60, voicing=voices)         # the bar's chords held for their length

One entry of rows() is one bar: a symbol, a tuple of symbols that share the bar equally, or {position: symbol} with
positions in the score's units from the bar line. Positions and lengths everywhere here are in those units (eighth
notes unless the score says otherwise), as in a phrase.

chord("D7b9") reads a symbol: its root, its bass, and its tones by degree (1 3 5 7 9 11 13, 6, 4 or 2 for sus).
voicing() chooses notes for a symbol by a stated rule, and voicings() remembers the last chord so the next one
moves as little as it can. A piece that wants its own grips passes its own function instead: `voicing` is anything
that turns a symbol into pitches. NOBODY HAS HEARD WHAT THESE RULES CHOOSE: they are checked for what can be
checked (the third and the seventh are there, the range holds, the voices move by step), not for taste.

Walking lines, fills and drum patterns are not here: they are composing, and a phrase writes them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import product

from core.theory import name_to_midi

_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_SYMBOL = re.compile(r"^([A-G][#b]?)(.*?)(?:/([A-G][#b]?))?$")
_ALTER = {"b5": ("5", 6), "#5": ("5", 8), "b9": ("9", 13), "#9": ("9", 15), "#11": ("11", 18), "b13": ("13", 20),
          "add9": ("9", 14), "add2": ("9", 14), "add11": ("11", 17), "add4": ("11", 17), "add13": ("13", 21),
          "add6": ("6", 9)}
ORDER = ("1", "2", "3", "4", "5", "6", "7", "9", "11", "13")


def _pc(name: str) -> int:
    return (_PC[name[0]] + name.count("#") - name.count("b")) % 12


@dataclass(frozen=True)
class Chord:
    symbol: str
    root_name: str
    bass_name: str                 # the note after a slash, else the root
    tones: tuple                   # ((degree, semitones above the root), ...): ("3", 4), ("7", 10), ("9", 14) ...

    @property
    def root(self) -> int:
        return _pc(self.root_name)

    @property
    def bass(self) -> int:
        return _pc(self.bass_name)

    def degree(self, name: str) -> int:
        """The pitch class of a degree ("1", "3", "5", "7", "9" ...; "b" is the bass). A chord without a third
        (sus) answers "3" with its fourth or second; one without a seventh answers "7" with its sixth or root."""
        if name == "b":
            return self.bass
        d = dict(self.tones)
        for alt in {"3": ("3", "4", "2"), "7": ("7", "6", "1"), "5": ("5", "1")}.get(name, (name,)):
            if alt in d:
                return (self.root + d[alt]) % 12
        raise KeyError(f"{self.symbol} has no {name}")

    def pcs(self) -> list[int]:
        """Its pitch classes, the root first, each once."""
        out = []
        for _, st in self.tones:
            pc = (self.root + st) % 12
            if pc not in out:
                out.append(pc)
        return out


@lru_cache(maxsize=None)
def chord(symbol: str) -> Chord:
    """Read a chord symbol: F, Dm, Gm9, C13, C7sus, D7b9, Bbm6, F69 (or F6/9), Fmaj9, Am7b5, Bdim7, Caug, G5,
    Cadd9, D7#9b13, C/E. Raises ValueError on what it cannot read."""
    m = _SYMBOL.match(symbol.strip())
    if not m:
        raise ValueError(f"cannot read the chord symbol {symbol!r}")
    root, rest, bass = m.group(1), m.group(2).replace("(", "").replace(")", ""), m.group(3)
    t = {"1": 0, "3": 4, "5": 7}
    major7 = dim = False

    def take(*words) -> str:
        nonlocal rest
        for w in sorted(words, key=len, reverse=True):
            if rest.startswith(w):
                rest = rest[len(w):]
                return w
        return ""

    if take("maj", "ma", "M", "Δ"):
        major7 = True
    elif take("min", "mi", "m", "-"):
        t["3"] = 3
    elif take("dim", "o", "°"):
        t["3"], t["5"], dim = 3, 6, True
    elif take("ø"):
        t["3"], t["5"], t["7"] = 3, 6, 10
    elif take("aug", "+"):
        t["5"] = 8
    number = take("69", "6/9", "13", "11", "9", "7", "6", "5")
    if number in ("69", "6/9"):
        t["6"], t["9"] = 9, 14
    elif number == "6":
        t["6"] = 9
    elif number == "5":
        del t["3"]
    elif number:
        t["7"] = 9 if dim else (11 if major7 else 10)
        if number in ("9", "11", "13"):
            t["9"] = 14
        if number == "11":
            t["11"] = 17
        if number == "13":
            t["13"] = 21
    while rest:
        w = take(*_ALTER, "sus2", "sus4", "sus")
        if not w:
            raise ValueError(f"cannot read {rest!r} in the chord symbol {symbol!r}")
        if w.startswith("sus"):
            t.pop("3", None)
            t["2" if w == "sus2" else "4"] = 2 if w == "sus2" else 5
        else:
            t[_ALTER[w][0]] = _ALTER[w][1]
    return Chord(symbol, root, bass or root, tuple((k, t[k]) for k in ORDER if k in t))


# ---------------------------------------------------------------------------------------------- voicings
def _midi(p) -> int:
    return name_to_midi(p) if isinstance(p, str) else int(p)


def voicing(symbol: str, low, high, n: int = 4, near: list | None = None) -> list[int]:
    """`n` notes of a chord between `low` and `high` (names or numbers), bottom to top.

    Which notes: the third and the seventh first (they say what the chord is; a sus chord's fourth, a sixth chord's
    sixth), then its extensions from the top (13, 11, 9), then the fifth, the root last: with four notes a ninth
    chord is rootless, as a pianist plays it over a bass. A chord with fewer tones than `n` doubles its root, then
    its fifth. Where: every placement in the range is tried; the one that moves least from `near` (the chord
    before) wins, or, with no chord before, the closest one (its span in semitones, and half its distance from
    the middle of the range). Counted against a placement: a minor second between neighbours (6), a gap of more
    than a fifth (3), a bottom note that is neither third nor seventh (4), each semitone of span beyond a ninth
    (2). Fewer notes come back only where `n` do not fit the range."""
    c = chord(symbol)
    low, high = _midi(low), _midi(high)
    if high - low < 11:
        raise ValueError(f"voicing: {low}..{high} is less than an octave")
    d = dict(c.tones)
    first = [k for k in ("3", "4", "2") if k in d][:1] + [k for k in ("7", "6") if k in d][:1]
    pcs = []
    for k in first + [k for k in ("13", "11", "9", "5", "1") if k in d and k not in first]:
        pc = (c.root + d[k]) % 12
        if pc not in pcs:
            pcs.append(pc)
    guides = set(pcs[:len(first)])
    fill = [(c.root + d[k]) % 12 for k in ("1", "5") if k in d]
    for i in range(max(0, n - len(pcs))):
        pcs.append(fill[i % len(fill)])
    for m in range(n, 0, -1):
        best = None
        for combo in product(*[[p for p in range(low, high + 1) if p % 12 == pc] for pc in pcs[:m]]):
            notes = sorted(combo)
            if len(set(notes)) < len(notes):
                continue
            gaps = [b - a for a, b in zip(notes, notes[1:])]
            cost = (6.0 * sum(1 for g in gaps if g == 1) + 3.0 * sum(1 for g in gaps if g > 7)
                    + 2.0 * max(0, notes[-1] - notes[0] - 14) + (0.0 if notes[0] % 12 in guides else 4.0))
            if near and len(near) == len(notes):
                cost += sum(abs(a - b) for a, b in zip(notes, sorted(near)))
            else:
                cost += (notes[-1] - notes[0]) + 0.5 * abs(sum(notes) / len(notes) - (low + high) / 2.0)
            if best is None or (cost, notes) < best:
                best = (cost, notes)
        if best is not None:
            return best[1]
    raise ValueError(f"voicing: no place for {symbol} between {low} and {high}")


def voicings(low, high, n: int = 4):
    """A function symbol -> notes that remembers the chord before, so each voicing moves as little as it can
    (voicing() with near=the last one). One per part: voices = voicings("F3", "G4")."""
    last: list = []

    def voice(symbol: str) -> list[int]:
        nonlocal last
        last = voicing(symbol, low, high, n, last or None)
        return last

    return voice


# ---------------------------------------------------------------------------------------------- the chord table
class Changes:
    """The chords of a piece, bar by bar (positions in the score's units from each bar line)."""

    def __init__(self, score):
        self.score = score
        self.table: dict[int, list[tuple]] = {}

    # ---- writing the table
    def units(self, bar: int):
        """How many units a bar is long (8 in 4/4 with eighths)."""
        for b in self.score.bars(self.score.at_bar_limit(bar)):
            if b.n == bar:
                return _whole(Fraction(b.length_qn) / Fraction(self.score.unit))
        raise ValueError(f"bar {bar} is beyond the metre map")

    def set(self, bar: int, entry) -> None:
        """One bar: a symbol, a tuple of symbols sharing the bar equally, or {position: symbol}."""
        if isinstance(entry, str):
            entry = (entry,)
        if isinstance(entry, dict):
            row = sorted((_whole(Fraction(k)), v) for k, v in entry.items())
            if not row or row[0][0] != 0:
                raise ValueError(f"bar {bar}: the first chord of a bar stands on its bar line: {entry}")
            if row[-1][0] >= self.units(bar):
                raise ValueError(f"bar {bar} is {self.units(bar)} units long: no chord at {row[-1][0]}: {entry}")
        else:
            n = self.units(bar)
            row = [(_whole(Fraction(n) * k / len(entry)), sym) for k, sym in enumerate(entry)]
        for _, sym in row:
            chord(sym)                                           # read it now: a typo fails here, not in bar 60
        self.table[bar] = row

    def rows(self, bar: int, entries) -> int:
        """Consecutive bars from `bar`, one entry each. Returns the bar after the last."""
        for k, entry in enumerate(entries):
            self.set(bar + k, entry)
        return bar + len(entries)

    # ---- reading it
    def at(self, bar: int) -> list[tuple]:
        """[(position, symbol)] of a bar."""
        if bar not in self.table:
            raise KeyError(f"no chord for bar {bar}")
        return list(self.table[bar])

    def spans(self, bar: int) -> list[tuple]:
        """[(position, end, symbol)] of a bar: each chord to the next one or the bar line."""
        row = self.at(bar) + [(self.units(bar), "")]
        return [(pos, end, sym) for (pos, sym), (end, _) in zip(row, row[1:])]

    def chord(self, bar: int, pos=0) -> str:
        """The symbol sounding at a position of a bar."""
        return [sym for p, sym in self.at(bar) if p <= pos + 1e-9][-1]

    def next(self, bar: int, pos=0) -> str:
        """The symbol that follows the one sounding there (in the bar or opening the next); the last chord of the
        piece is followed by itself."""
        later = [sym for p, sym in self.at(bar) if p > pos + 1e-9]
        if later:
            return later[0]
        return self.table[bar + 1][0][1] if bar + 1 in self.table else self.chord(bar, pos)

    def missing(self) -> list[int]:
        """Bars of the piece without a chord."""
        last = self.score.length_bars or max(self.table, default=0)
        return [b for b in range(1, last + 1) if b not in self.table]

    def write(self, pcs: bool = True) -> None:
        """Every chord into the score's harmony (Score.chord): bar, beat, beats, symbol, its bass note, and its
        pitch classes (pcs=False leaves them out)."""
        for bar in sorted(self.table):
            beat_qn = next(b.beat_qn for b in self.score.bars(self.score.at_bar_limit(bar)) if b.n == bar)
            unit = float(self.score.unit)
            for pos, end, sym in self.spans(bar):
                c = chord(sym)
                self.score.chord(bar, float(pos) * unit / beat_qn, float(end - pos) * unit / beat_qn, sym,
                                 bass=c.bass_name, pcs=c.pcs() if pcs else None)

    # ---- what follows from it
    def _notes(self, voicing, sym: str) -> list[tuple]:
        """[(pitch, params)] from a voicing function's answer: pitches, or (pitch, {params}) pairs."""
        return [(v[0], v[1]) if isinstance(v, tuple) else (v, {}) for v in voicing(sym)]

    def comp(self, part, bar: int, hits, vel: float, voicing, feel=None, first: float = 0.0,
             art: str | None = None, **params) -> None:
        """Chords in a rhythm: hits = [(position, length)] or (position, length, "next"), which plays the chord that
        follows early (an anticipation). `voicing`: symbol -> pitches, or (pitch, {params}) pairs for what each
        note needs (a guitar's string). `first`: velocity added to the first hit of the bar."""
        g = self.score.grid(self.score.at(bar), feel)
        art = art or _plain(part)
        for k, h in enumerate(hits):
            sym = self.next(bar, h[0]) if len(h) > 2 else self.chord(bar, h[0])
            at, d = g.span(h[0], h[1])
            for v, (pitch, extra) in enumerate(self._notes(voicing, sym)):
                part.add(pitch, at, d, vel + (first if k == 0 else 0), art, voice=v, **{**extra, **params})

    def pad(self, part, bar: int, vel: float, voicing, gap: float = 0.35, art: str | None = None, **params) -> None:
        """The bar's chords held for their length, each let go `gap` units before the next."""
        g = self.score.grid(self.score.at(bar))
        art = art or _plain(part)
        for pos, end, sym in self.spans(bar):
            at, d = g.span(pos, end - pos - gap)
            for v, (pitch, extra) in enumerate(self._notes(voicing, sym)):
                part.add(pitch, at, d, vel, art, voice=v, **{**extra, **params})

    def bass(self, part, bar: int, pattern, vel: float, low, feel=None, art: str | None = None, **params) -> None:
        """A bass line from a pattern: [(position, length, degree)] or (position, length, degree, velocity offset).

        degree  "1" the chord's bass note (its root, or the note after a slash), "3" "5" "7" its tones,
                "next" the bass note of the chord that follows (a pick-up into it),
                "A|B" degree A if a chord begins at this very position, else B ("1|5": the new root, or the fifth)
        low     every note is put in the octave from `low` up (low="G1": G1 to F#2), so roots and fifths lie where
                a bass player's hand is and the line never jumps by more than that octave."""
        g = self.score.grid(self.score.at(bar), feel)
        art = art or _plain(part)
        low = _midi(low)
        starts = {p for p, _ in self.at(bar)}
        for step in pattern:
            pos, length, degree = step[0], step[1], step[2]
            if "|" in degree:
                a, b = degree.split("|")
                degree = a if pos in starts else b
            if degree == "next":
                pc = chord(self.next(bar, pos)).bass
            else:
                pc = chord(self.chord(bar, pos)).degree("b" if degree == "1" else degree)
            at, d = g.span(pos, length)
            part.add(low + (pc - low) % 12, at, d, vel + (step[3] if len(step) > 3 else 0), art, **params)


def _whole(x: Fraction):
    """A Fraction as an int where it is one (positions print and compare as the numbers they are)."""
    return int(x) if x.denominator == 1 else x


def _plain(part) -> str:
    from .kit import articulations
    arts = articulations(part.inst)
    return "sustain" if "sustain" in arts else arts[0]


# the two bass figures of a bossa, as Lemon Street plays them (positions in eighths of a 4/4 bar)
BOSSA = [(0, 3, "1"), (3, 1, "5", -7), (4, 3, "1|5", -2), (7, 1, "next", -8)]       # root, fifth, pick-up
TWO_FEEL = [(0, 4, "1"), (4, 3, "1|5", -3), (7, 1, "next", -8)]                     # two notes to the bar
