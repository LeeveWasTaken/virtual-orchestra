"""The Far Shore: a symphonic poem for orchestra, two soloists and wordless choir.

    python music/pieces/the-far-shore/score.py        (or: python music/vo.py score the-far-shore)

Writes events.json (Contract v2) and score.mid next to this file. README.md has the form, the key plan and what each
instrument does; the music itself is written out below, section by section, in the kit's phrase notation
(music/compose/phrase.py: "A4:4 F#4:2s | ..." = pitch : length in eighth notes, then flags; s slurred, . short,
> accented, | a checked bar line).

Everything grows from two ideas:
  the call    A D E A: up a fourth, up a step, up a fourth (5 1 2 5). Open, with no third: it is the same in
              major and in minor. It opens the piece (harp, then a horn), it is the theme's own pick-up, the storm
              hammers it out, the turn before the landfall climbs on it three times (on F, on G, on A), and the last
              thing heard is a solo violin leaving it open on the high A.
  the theme   sixteen bars (a a' b a''), in D major. It is sung by a solo cello, then by the violins, danced as a
              gigue in 6/8 (D, F, A-flat: a minor third higher each time), darkened to D minor and stretched to twice
              its length in the storm, sung very high by a solo violin over the choir in B-flat, and at last played
              by everyone, in D major again.

Dynamics are written as marks (pp .. fff). A mark is a loudness; the velocity that gives that loudness on each
instrument, articulation and register comes from the measured tables (perform.dynamics.LoudnessModel over
music/tools/dynamic_tables.json), so "mf" means the same on a flute and on the violins.

Deterministic: no random numbers here; the kit's humanization is seeded by the track names.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/

from compose import Changes, P, Score, cresc, dim, ex, swell, taper  # noqa: E402
from compose.phrase import tokens  # noqa: E402
from core.timemap import MetreMap, TempoMap  # noqa: E402
from perform.dynamics import LoudnessModel  # noqa: E402

PIECE_ID, TITLE = "the-far-shore", "The Far Shore"
BARS = 134
# first bars of the sections: Dawn, First Light (the cello), Setting Out (the violins), Under Sail (6/8), The Storm,
# its collapse, Stillness, the turn, Landfall, The Far Shore (coda)
A0, B0, C0, D0, E0, X0, F0, T0, G0, H0 = 1, 9, 17, 33, 65, 89, 93, 103, 107, 127


# ---------------------------------------------------------------------------------------------- dynamics
MARK = {"ppp": -21.0, "pp": -17.0, "p": -13.0, "mp": -9.5, "mf": -6.5, "f": -3.0, "ff": 0.5, "fff": 3.0}
MODEL = LoudnessModel()
BAL: dict[str, float] = {}       # dB added to every mark of a track (none: the balance is the mix's and the marks')
# a tremolo against a sustained note at the same velocity, dB (measured at velocity 96 and 118, two or three pitches):
# the tables have no tremolo, so a marked tremolo is corrected by this
TREMOLO_DB = {"violins": -1.5, "violas": 0.8, "cellos": 0.0, "basses": -1.2}
_MARK = re.compile(r"^([pmf]+)([+-]\d+(?:\.\d+)?)?$")


def level(mark) -> float:
    """A mark as dB relative to the reference loudness: "mf", "p-2", "ff+1.5", or a number of dB."""
    if isinstance(mark, (int, float)):
        return float(mark)
    m = _MARK.match(mark)
    if not m or m.group(1) not in MARK:
        raise ValueError(f"no such dynamic: {mark!r}")
    return MARK[m.group(1)] + float(m.group(2) or 0.0)


def vel(part, mark, pitch, art: str = "sustain", n: int = 1):
    """The velocity that gives a mark's loudness on this part's instrument (a hairpin: a tuple of two marks).
    n: notes sounding together in the part; each is played softer so that the chord has the mark's loudness."""
    if isinstance(mark, tuple):
        return tuple(vel(part, m, pitch, art, n) for m in mark)
    lv = level(mark) + BAL.get(part.track, 0.0) - (10.0 * math.log10(n) if n > 1 else 0.0)
    if art == "tremolo":
        lv -= TREMOLO_DB.get(part.inst, 0.0)
    v, db = MODEL.curve(part.inst, art, P(pitch))
    if lv <= db[0]:                  # softer than the softest measured velocity: follow the table's first slope down
        slope = max((db[1] - db[0]) / (v[1] - v[0]), 0.05)
        return float(max(6.0, v[0] + (lv - db[0]) / slope))
    return float(MODEL.velocity(part.inst, art, P(pitch), lv)[0])


# ---------------------------------------------------------------------------------------------- time
def bq(bar: int) -> float:
    """Quarter notes before a bar: 4/4 to bar 32, 6/8 from 33 to 92, 4/4 from 93."""
    if bar <= 33:
        return 4.0 * (bar - 1)
    if bar <= 93:
        return 128.0 + 3.0 * (bar - 33)
    return 308.0 + 4.0 * (bar - 93)


def make_maps() -> tuple[TempoMap, MetreMap]:
    metre = MetreMap([(1, 4, 4), (D0, 6, 8), (F0, 4, 4)])
    t = TempoMap.constant(54)                                          # Dawn: very slow
    t.stretch(bq(8) + 2.0, bq(9), 1.15)                                # a breath before the cello
    t.tempo(bq(B0), 63)                                                # the theme, flowing
    t.tempo(bq(C0), 66)
    t.stretch(bq(31) + 2.0, bq(32), 1.12)                              # the cadence broadens
    t.tempo(bq(D0), 96, unit=1.5)                                      # Under Sail: dotted quarter = 96
    t.tempo(bq(57), 96, unit=1.5, ramp=True)                           # ... pressing on from A-flat
    t.tempo(bq(E0), 108, unit=1.5)                                     # The Storm
    t.tempo(bq(85), 108, unit=1.5, ramp=True)                          # the hammer blows broaden
    t.tempo(bq(88), 66, unit=1.5, ramp=True)                           # ... and what is left slows on
    t.tempo(bq(92), 44, unit=1.5)
    t.stretch(bq(88), bq(89), 1.25)                                    # the last chord of the storm, held
    t.tempo(bq(F0), 50)                                                # Stillness
    t.tempo(bq(T0), 54)                                                # the turn
    t.stretch(bq(106) + 1.0, bq(107), 1.3)                             # the three notes of the call, broad
    t.tempo(bq(G0), 60)                                                # Landfall
    t.tempo(bq(119), 56)                                               # the summit, broader
    t.tempo(bq(122), 54)
    t.tempo(bq(124), 52)
    t.stretch(bq(125) + 2.0, bq(126), 1.3)                             # the last chord of the tutti, held
    t.tempo(bq(H0), 50)
    t.tempo(bq(131), 50, ramp=True)
    t.tempo(bq(134), 40)
    t.stretch(bq(134), bq(135), 1.35)                                  # the last bar, held
    return t, metre


# ---------------------------------------------------------------------------------------------- the two ideas
PICK = "A3:1 D4:1s E4:1s"                                              # the call, as the theme's pick-up
TH_A = "A4:4 F#4:2s G4:1s A4:1s | B4:3 A4:1s F#4:2s D4:2s | E4:3 F#4:1s G4:2s B4:2s | A4:5s"
TH_A2 = "A4:4 F#4:2s A4:1s B4:1s | D5:3 C#5:1s B4:2s G4:2s | B4:3 A4:1s F#4:2s E4:2s | D4:8s |"
TH_B = "G4:3 A4:1s B4:2s D5:2s | C#5:3 B4:1s A4:4s | B4:3 C#5:1s D5:2s F#5:2s | E5:3 D5:1s C#5:1s"
PICK_UP = "A4:1 D5:1s E5:1s"                                           # the call an octave higher: into the summit
TH_A3 = "A5:4 F#5:2s G5:1s A5:1s | B5:3 A5:1s F#5:2s E5:2s | D5:3 E5:1s F#5:2s E5:2s | D5:8s |"
# the theme as a gigue (6/8, one bar for each bar of the theme), written where the flute plays it
DPICK = "A4:1 D5:1 E5:1"
DANCE_A = "A5:3 F#5:1. G5:1. A5:1. | B5:2 A5:1s F#5:2 D5:1s | E5:2 F#5:1s G5:2 B5:1s | A5:3"
DANCE_A2 = "A5:3 F#5:1. A5:1. B5:1. | D6:2 C#6:1s B5:2 G5:1s | B5:2 A5:1s F#5:2 E5:1s | D5:3 -:3 |"
DANCE = f"{DPICK} | {DANCE_A} {DPICK} | {DANCE_A2}"
DANCE_HEAD = f"{DPICK} | A5:3 F#5:1. G5:1. A5:1. | B5:2 A5:1s F#5:2 D5:1s | E5:2 F#5:1s G5:2 B5:1s | A5:6 |"
# the theme in D minor at half speed (two bars of 6/8 for each bar): the storm
STORM = ("A3:6> | F3:3 G3:2s A3:1s | Bb3:4> A3:2s | F3:3 D3:3s | "
         "Eb3:4> F3:2s | G3:3 Bb3:3s | A3:6> | A3:6> |")
# ... and at speed, torn apart: two bars in G minor, two in D minor, then the call climbing through four chords
TEAR = ("D5:3> Bb4:1 C5:1 D5:1 | Eb5:2> D5:1s Bb4:2 G4:1 | A5:3> E5:1 G5:1 A5:1 | Bb5:2> A5:1s F5:2 D5:1 | "
        "F4:1 Bb4:1 C5:1 F5:3> | Ab4:1 B4:1 D5:1 F5:3> | A4:1 C5:1 F5:1 A5:3> | Bb4:1 C#5:1 E5:1 G5:1 Bb5:2> |")


# ---------------------------------------------------------------------------------------------- harmony
FORM = (
    # A Dawn: over the low D; the E major chord over it is the light on the water (the Lydian fourth)
    (A0, ["D5", "Dsus2", "Dadd9", "G/D", "E/D", "E/D", "A7sus", "A7sus"]),
    # B First Light: the theme's first half (a a')
    (B0, ["D", "Bm7", "Em7", "A7sus", "D/F#", "Gmaj7", {0: "D/A", 6: "A7"}, "D"]),
    # C Setting Out: the whole theme (a a' b a'')
    (C0, ["D", "Bm7", "Em7", "A7sus", "D/F#", "Gmaj7", {0: "D/A", 6: "A7"}, "D",
          "G", "A", "Bm", ("E7/G#", "A7"), "D", ("Bm7", "E9/G#"), {0: "D/A", 6: "A7"}, "D"]),
    # D Under Sail (6/8): casting off; the gigue in D, in F, its head in A-flat; then the bass falls a tritone
    (D0, ["D", "D", "D", "D", "G/D", "D", "Em7", "A7sus",
          "D", "Bm", "Em", "A7sus", "D/F#", "G", ("D/A", "A7"), ("D", "C7sus"),
          "F", "Dm", "Gm", "C7sus", "F/A", "Bb", ("F/C", "C7"), "Eb9",
          "Ab", "Fm", "Bbm", "Eb7sus", "A7b9", "A7b9", "A7b9", "A7b9"]),
    # E The Storm: D minor, the Neapolitan (E-flat), a rising bass, the augmented sixth, and no resolution
    (E0, ["Dm", "Dm", "Bb", "Bb", "Eb", "Eb", "A7b9", "A7b9",
          "Gm", "Gm", "A7/C#", "Dm", "Bb", "Bdim7", "F/C", "C#dim7",
          "Dm", "Dm", "Bb", "Gm6", "Dm/A", "Bb7", "A7b9", "A7b9",
          "A7b9", "A7", "A5", "A5"]),
    # F Stillness: the dominant resolves deceptively, to B-flat; the cello's cadence is deceived again (G minor)
    (F0, ["Bbmaj7", "Bbmaj7", "Bb", "Gm7", "Cm7", "F7sus", "Bb/D", "Ebmaj7", {0: "Bb/F", 6: "F7"}, "Gm"]),
    # the turn: B-flat, C, and the dominant: the call on F, on G, on A
    (T0, ["Bb", "C", "A7sus", "A7sus"]),
    # G Landfall: the theme by everyone; its last bar is deceived to B-flat, and B-flat, C, D close it
    (G0, ["D", "Bm7", "Em7", "A7sus", "D/F#", "Gmaj7", {0: "D/A", 6: "A7"}, ("D", "D7"),
          "G", "A", "Bm", ("E7/G#", "A"), "D", ("Bm7", "E9/G#"), {0: "D/A", 6: "A7"}, "Bb",
          "C", "D", "D", "D"]),
    # H The Far Shore: the opening again, the theme's last four bars, a minor plagal close
    (H0, ["D", "D", "D/F#", "Gmaj7", {0: "D/A", 6: "A7"}, "D", "Gm6/D", "D"]),
)
# the 6/8 accompaniment, by chord: (cello on the first beat, cello on the second, viola dyad, the basses' note)
OST = {
    "D": ("D3", "A2", ("F#3", "A3"), "D2"), "G/D": ("D3", "G2", ("G3", "B3"), "D2"),
    "Em7": ("E3", "B2", ("G3", "D4"), "E2"), "A7sus": ("A2", "E3", ("G3", "D4"), "A1"),
    "Bm": ("B2", "F#3", ("B3", "D4"), "B1"), "Em": ("E3", "B2", ("G3", "B3"), "E2"),
    "D/F#": ("F#2", "D3", ("A3", "D4"), "F#2"), "G": ("G2", "D3", ("G3", "B3"), "G2"),
    "D/A": ("A2", "D3", ("F#3", "D4"), "A1"), "A7": ("A2", "E3", ("G3", "C#4"), "A1"),
    "C7sus": ("C3", "G2", ("F3", "Bb3"), "C2"), "F": ("F2", "C3", ("A3", "C4"), "F2"),
    "Dm": ("D3", "A2", ("F3", "A3"), "D2"), "Gm": ("G2", "D3", ("G3", "Bb3"), "G2"),
    "F/A": ("A2", "C3", ("A3", "C4"), "A1"), "Bb": ("Bb2", "F3", ("Bb3", "D4"), "Bb1"),
    "F/C": ("C3", "F2", ("A3", "C4"), "C2"), "C7": ("C3", "G2", ("E3", "Bb3"), "C2"),
    "Eb9": ("Eb3", "Bb2", ("G3", "Db4"), "Eb2"), "Ab": ("Ab2", "Eb3", ("Ab3", "C4"), "Ab1"),
    "Fm": ("F2", "C3", ("Ab3", "C4"), "F2"), "Bbm": ("Bb2", "F3", ("Bb3", "Db4"), "Bb1"),
    "Eb7sus": ("Eb3", "Bb2", ("Ab3", "Db4"), "Eb2"),
}
# the harp's sweep up the scale of D (two octaves in half a bar), into a phrase of the theme
SWEEP = "A3 B3 C#4 D4 E4 F#4 G4 A4 B4 C#5 D5 E5 F#5 G5 A5 B5".split()
# the storm's waves: one bar of eighths for cellos and bassoons, by chord; and the bass note under them
WAVE = {
    "Dm": "D2 A2 D3 F3 D3 A2", "Bb": "Bb2 D3 F3 Bb3 F3 D3", "Eb": "Eb2 Bb2 Eb3 G3 Eb3 Bb2",
    "A7b9": "A2 C#3 E3 G3 E3 C#3", "Gm": "G2 D3 G3 Bb3 G3 D3", "A7/C#": "C#3 E3 G3 A3 G3 E3",
    "Bdim7": "B2 D3 F3 Ab3 F3 D3", "F/C": "C3 F3 A3 C4 A3 F3", "C#dim7": "C#3 E3 G3 Bb3 G3 E3",
    "Gm6": "G2 D3 E3 Bb3 E3 D3",
}
DEEP = {"Dm": "D2", "Bb": "Bb1", "Eb": "Eb2", "A7b9": "A1", "Gm": "G2", "A7/C#": "C#2", "Bdim7": "B1", "F/C": "C2",
        "C#dim7": "C#2", "Gm6": "G2", "Dm/A": "A1", "Bb7": "Bb1"}


# ============================================================================================== the piece
def build() -> Score:
    tempo, metre = make_maps()
    s = Score(PIECE_ID, TITLE, tempo, metre, key="D major", length_bars=BARS)
    for b in range(1, BARS + 2):
        assert abs(s.at(b) - bq(b)) < 1e-9, b
    ch = Changes(s)
    for start, rows in FORM:
        ch.rows(start, rows)
    assert not ch.missing(), ch.missing()
    hold = {"shape": lambda n, d: swell(d, a=0.86, peak=1.0, end=0.92, at=0.5) if d >= 1.4 else None}
    vn1 = s.part("violins1", "violins", stem="strings", timing_ms=7, vel_sd=3.0)
    vn2 = s.part("violins2", "violins", stem="strings", timing_ms=7, vel_sd=3.0)
    vla = s.part("violas", "violas", stem="strings", timing_ms=7, vel_sd=3.0)
    vc = s.part("cellos", "cellos", stem="strings", timing_ms=7, vel_sd=3.0)
    cb = s.part("basses", "basses", stem="strings", timing_ms=6, vel_sd=3.0)
    svn = s.part("solo_violin", "violin_solo", stem="soloists", timing_ms=6, vel_sd=2.5, mono=True)
    svc = s.part("solo_cello", "cello_solo", stem="soloists", timing_ms=6, vel_sd=2.5, mono=True)
    fl = s.part("flutes", "flute", stem="woodwinds", timing_ms=6, vel_sd=3.0)
    ob = s.part("oboes", "oboe", stem="woodwinds", timing_ms=6, vel_sd=3.0)
    cl = s.part("clarinets", "clarinet", stem="woodwinds", timing_ms=6, vel_sd=3.0)
    bn = s.part("bassoons", "bassoon", stem="woodwinds", timing_ms=6, vel_sd=3.0)
    hn = s.part("horns", "horns", stem="brass", timing_ms=7, vel_sd=3.0)
    tp = s.part("trumpets", "trumpets", stem="brass", timing_ms=6, vel_sd=3.0)
    tb = s.part("trombones", "trombones", stem="brass", timing_ms=7, vel_sd=3.0)
    tu = s.part("tuba", "tuba", stem="brass", timing_ms=6, vel_sd=3.0, mono=True)
    tmp = s.part("timpani", "timpani", stem="percussion", timing_ms=4, vel_sd=3.0)
    cym = s.part("cymbals", "cymbals", stem="percussion", timing_ms=4, vel_sd=2.0)
    bd = s.part("bass_drum", "bass_drum", stem="percussion", timing_ms=4, vel_sd=2.0)
    hp = s.part("harp", "harp", stem="colour", timing_ms=5, vel_sd=3.5)
    cel = s.part("celesta", "celesta", stem="colour", timing_ms=5, vel_sd=3.0)
    glk = s.part("glockenspiel", "glockenspiel", stem="colour", timing_ms=4, vel_sd=2.5)
    bel = s.part("bells", "tubular_bells", stem="colour", timing_ms=5, vel_sd=2.0)
    chr_ = s.part("choir", "chamber_choir", stem="choir", timing_ms=8, vel_sd=2.5)

    # ------------------------------------------------------------------------------------------ writers
    def at(bar: int, unit: float = 0.0) -> float:
        """Quarter note of a bar plus so many eighth notes."""
        return s.at(bar) + 0.5 * unit

    def sing(n, d):
        """A melody's long notes: they bloom into a slur and let go at the end of one."""
        if d < 1.4 or n.short:
            return None
        return swell(d, a=0.84, peak=1.0, end=0.9) if n.joined else taper(d, a=0.86, end=0.72)

    def ph(part, bar: int, text: str, mark, pick: float = 0, tr: int = 0, art: str | None = None, n: int = 1, **kw):
        """A phrase from a bar line (pick: eighth notes of pick-up before it), at a marked dynamic."""
        tops = sorted(t[0][-1] + tr for t in tokens(text) if t[0] != "|" and t[0] is not None)
        kw.setdefault("shape", sing)
        return part.phrase(text, at(bar, -pick), vel(part, mark, tops[len(tops) // 2], art or "sustain", n), tr=tr,
                           art=art, **kw)

    def pad(part, bar: int, text: str, mark, n: int = 1, **kw):
        """A held inner line: every long note swells a little and keeps its level."""
        return ph(part, bar, text, mark, n=n, **{**hold, **kw})

    def chord(part, pitches, q: float, dur: float, mark, art: str = "sustain", expr=None, share: bool = True, **prm):
        """Notes struck or bowed together. share: each is softer so that the chord has the mark's loudness (the
        horns and trumpets divide their players themselves)."""
        k = len(pitches) if share and part.inst not in ("horns", "trumpets") else 1
        for i, p in enumerate(pitches):
            part.add(p, q, dur, vel(part, mark, p, art, k), art, expr=expr, voice=20 + i, **prm)

    def trem(part, pitches, bar: int, bars: float, mark, shape=(0.8, 1.0, 0.85), unit: float = 0.0):
        """A tremolo chord over so many bars of 6/8 or 4/4, swelling."""
        d = s.at(bar + int(bars)) - s.at(bar) if float(bars).is_integer() else bars
        d -= 0.5 * unit
        chord(part, pitches, at(bar, unit), d - 0.05, mark, "tremolo",
              expr=ex((0, shape[0]), (d * 0.55, shape[1]), (d, shape[2])))

    def roll(pitches, q: float, ring: float, mark, gap: float = 0.035):
        """The harp: a chord rolled from the bottom, left to ring."""
        for i, p in enumerate(pitches):
            hp.add(p, q + i * gap, ring, vel(hp, mark, p), "sustain", voice=30 + i)

    def run(pitches, q: float, step: float, ring: float, marks, until: float | None = None):
        """The harp: single strings one after another (an arpeggio, a glissando written out), each left to ring
        (until: the hand damps them all there, before the chord that follows)."""
        a, b = (level(m) for m in (marks if isinstance(marks, tuple) else (marks, marks)))
        for i, p in enumerate(pitches):
            r = ring if until is None else max(0.1, min(ring, until - (q + i * step) - 0.03))
            hp.add(p, q + i * step, r, vel(hp, a + (b - a) * i / max(1, len(pitches) - 1), p), "sustain",
                   voice=40 + i % 8)

    def arp(bar: int, five, mark, last=None, until: float | None = None):
        """The harp in 4/4: five strings up and back in eighths; `last`: other strings for the last two."""
        order = [five[0], five[1], five[2], five[3], five[4], five[3]] + list(last or (five[2], five[1]))
        run(order, s.at(bar), 0.5, 1.9, mark, until=until)

    def sung(bar: int, unit: float, units: float, voices: dict, mark, vowel: str = "ooh", expr=None):
        """The choir: one note for each part named (S A T B), held for so many eighths."""
        d = 0.5 * units
        for k, (part_name, pitch) in enumerate(voices.items()):
            chr_.add(pitch, at(bar, unit), d - 0.12, vel(chr_, mark, pitch), vowel, voice=50 + k, part=part_name,
                     expr=expr if expr is not None else ex((0, 0.8), (d * 0.5, 1.0), (d, 0.82)))

    def hit(part, key, q: float, v: float, art: str = "hit", dur: float = 0.05, expr=None):
        part.add(key, q, dur, v, art, expr=expr)

    def drum(bar: int, unit: float, pitch, mark, art: str = "hit", units: float = 2.0, expr=None, **prm):
        tmp.add(pitch, at(bar, unit), 0.5 * units, vel(tmp, mark, pitch, "hit"), art, expr=expr, **prm)

    def sail(bar: int, mark, cellos: bool = True, violas: bool = True, basses: str = "pizzicato", bassoons: bool = False,
             pizz: bool = False):
        """One bar of the 6/8 accompaniment: cellos on the two beats, violas on the eighths between, the basses
        under the first beat (and under a chord that begins on the second)."""
        (p0, sym0), (p1, sym1) = [(pos, ch.chord(bar, pos)) for pos in (0, 3)]
        o0, o1 = OST[sym0], OST[sym1]
        beat2 = o1[0] if sym1 != sym0 else o0[1]
        if cellos:
            vc.add(o0[0], at(bar, 0), 0.4, vel(vc, mark, o0[0], "staccato"), "staccato")
            vc.add(beat2, at(bar, 3), 0.4, vel(vc, level(mark) - 2.0, beat2, "staccato"), "staccato")
        if bassoons:
            bn.add(o0[0], at(bar, 0), 0.4, vel(bn, level(mark) - 3.0, o0[0], "staccato"), "staccato")
            bn.add(beat2, at(bar, 3), 0.4, vel(bn, level(mark) - 5.0, beat2, "staccato"), "staccato")
        if violas:
            for u in (1, 2, 4, 5):
                dy = (o0 if u < 3 else o1)[2]
                for k, p in enumerate(dy):
                    vla.add(p, at(bar, u), 0.3, vel(vla, level(mark) - (3.0 if u in (1, 4) else 4.5), p, "staccato", 2),
                            "staccato", voice=k)
        if basses:
            cb.add(o0[3], at(bar, 0), 1.0 if basses == "pizzicato" else 0.4, vel(cb, mark, o0[3], "staccato"), basses)
            if sym1 != sym0:
                cb.add(o1[3], at(bar, 3), 1.0 if basses == "pizzicato" else 0.4,
                       vel(cb, level(mark) - 2.0, o1[3], "staccato"), basses)
            elif basses == "staccato":
                cb.add(o0[3], at(bar, 3), 0.4, vel(cb, level(mark) - 3.0, o0[3], "staccato"), basses)
        if pizz:                                              # second violins: the chord plucked on each beat
            for u, o in ((0, o0), (3, o1)):
                for k, p in enumerate(o[2]):
                    vn2.add(P(p) + 12, at(bar, u), 0.5, vel(vn2, level(mark) - 2.0, P(p) + 12, "pizzicato", 2),
                            "pizzicato", voice=k)

    def waves(bar: int, mark, bassoons: bool = True):
        """One bar of the storm: cellos (and bassoons) run up and down the chord in eighths, basses on the beats."""
        sym = ch.chord(bar)
        for u, name in enumerate(WAVE[sym].split()):
            v = level(mark) + (1.0 if u == 0 else -1.5)
            vc.add(name, at(bar, u), 0.3, vel(vc, v, name, "staccato"), "staccato")
            if bassoons:
                bn.add(name, at(bar, u), 0.3, vel(bn, v - 3.0, name, "staccato"), "staccato")
        for u in (0, 3):
            cb.add(DEEP[sym], at(bar, u), 0.4, vel(cb, level(mark) - (0 if u == 0 else 2.0), DEEP[sym], "staccato"),
                   "staccato")

    # ========================================================================================== A  Dawn (1-8)
    # The low D from nothing, a line of violins high above it, and between them the call: harp, a horn, a flute.
    cb.add("D2", s.at(1), 24.0, vel(cb, "p-1", "D2"), "sustain", expr=ex((0, 0.25), (6, 0.85), (18, 1.0), (24, 0.8)),
           nv=True)
    cb.add("A1", s.at(7), 7.8, vel(cb, "p-1", "A1"), "sustain", expr=ex((0, 0.8), (4, 1.0), (7.8, 0.75)), nv=True)
    vc.add("A2", s.at(1), 24.0, vel(vc, "p-1", "A2"), "sustain", expr=ex((0, 0.3), (8, 0.9), (18, 1.0), (24, 0.8)))
    chord(vc, ["A2", "E3"], s.at(7), 7.8, "p", expr=ex((0, 0.8), (4, 1.0), (7.8, 0.75)))
    pad(vn1, 1, "A5:24 B5:24s A5:16s", "pp-1")
    pad(vn2, 1, "-:8 D5:8 E5:8s D5:8s E5:16s D5:16s", "pp-1")
    pad(vla, 1, "-:16 F#4:8 G4:8s G#4:16s G4:16s", "pp+1")
    run(["A2", "D3", "E3", "A3"], s.at(1), 1.0, 4.9, "mf+1")                 # the call
    run(["A3", "D4", "E4", "A4"], s.at(2), 1.0, 3.5, "mf")               # ... and its echo
    roll(["D3", "A3", "F#4"], s.at(3), 3.6, "p+1")
    roll(["D3", "G3", "B3", "D4"], s.at(4), 3.6, "p+1")
    ph(hn, 3, "A3:2 D4:2s E4:2s A4:10s", "mf+2", players=1)                 # a horn, far off
    ph(fl, 5, "B4:2 E5:2s F#5:2s B5:10s", "mf+2", attack=0.25)               # a flute answers, a fifth higher
    for k, name in enumerate(["B4", "E5", "F#5", "B5"]):                  # harp harmonics shadow the flute
        hp.add(name, s.at(5) + k, 2.5, vel(hp, "mf+2", name), "harmonic", voice=60 + k)
    ph(cel, 6, "B5:1 E6:1 F#6:1 B6:5", "p", art="hit")                   # ... and the celesta, twice as fast
    roll(["A2", "E3", "A3", "D4", "G4"], s.at(7), 6.0, "mp+1")
    ph(cl, 7, "-:2 A4:2 B4:2s D5:2s | E5:6s -:2 |", "mf+1")                  # the clarinet turns it upwards

    # ========================================================================================== B  First Light (9-16)
    # The theme's first half: a solo cello over the harp, the low strings and a pizzicato bass.
    ph(svc, B0, f"{PICK} | {TH_A} {PICK} | {TH_A2}", ("mp+2", "mf+1"), pick=3, contour=0.4, vib=1.0)
    for bar, five in ((9, ["D3", "A3", "D4", "F#4", "A4"]), (10, ["B2", "F#3", "B3", "D4", "F#4"]),
                      (11, ["E3", "B3", "E4", "G4", "B4"]), (12, ["A2", "E3", "A3", "D4", "G4"]),
                      (13, ["F#2", "D3", "A3", "D4", "F#4"]), (14, ["G2", "D3", "B3", "D4", "G4"])):
        arp(bar, five, "mp-1")
    arp(15, ["A2", "F#3", "A3", "D4", "F#4"], "mp-1", last=("G3", "C#4"), until=s.at(16))
    run(["D3", "A3", "D4", "F#4"], s.at(16), 0.5, 1.6, "mp-1")
    run(SWEEP, s.at(16) + 2.0, 0.125, 0.7, ("p", "mf-1"), until=s.at(17))    # ... and sweeps up into the violins' entry
    pad(vla, B0, "A3:16 B3:8 D4:8 A3:8 B3:8 A3:6 G3:2s F#3:8s", "p-1", n=2)
    pad(vla, B0, "F#3:16 G3:16 F#3:8 G3:8 F#3:6 E3:2s A3:8", "p-1", n=2, voice=10)
    pad(vc, B0, "D3:8 B2:8 E3:16 D3:16 D3:6 C#3:2s D3:8s", "p-1")
    for bar, (n1, n2) in ((9, ("D2", "A2")), (10, ("B1", "F#2")), (11, ("E2", "B2")), (12, ("A1", "A2")),
                          (13, ("F#2", "F#2")), (14, ("G2", "D2")), (15, ("A2", "A1")), (16, ("D2", None))):
        cb.add(n1, s.at(bar), 1.6, vel(cb, "mp+1.5", n1, "pizzicato"), "pizzicato")
        if n2:
            cb.add(n2, s.at(bar) + 2.0, 1.6, vel(cb, "mp-1.5", n2, "pizzicato"), "pizzicato")
    pad(vn1, B0, "A5:16 B5:8s A5:8s A5:8 B5:8s A5:6s G5:2s F#5:8s", "pp-1")       # the line above goes on
    ph(cl, 12, "-:2 E5:3 D5:1s B4:2s |", "mp")                             # the clarinet, where the cello waits

    # ========================================================================================== C  Setting Out (17-32)
    # The whole theme: the violins sing it. Each four bars somebody joins.
    ph(vn1, C0, f"{PICK} | {TH_A}", ("mf+1", "mf+2"), pick=3, contour=0.35)
    ph(vn1, 21, f"{PICK} | {TH_A2}", ("mf+2", "f-1"), pick=3, contour=0.35)
    ph(vn1, 25, TH_B, ("f-1", "f+1"), contour=0.35)
    ph(vn1, 29, f"{PICK_UP} | {TH_A3}", ("f+1", "ff"), pick=3, contour=0.3)
    # second violins: two inner voices, then the theme an octave under the firsts
    pad(vn2, C0, "F#4:16 G4:16 F#4:16 F#4:6 E4:2s F#4:8s | D4:8 E4:8 F#4:8 D4:4 E4:1 -:3 |", "p+1.5", n=2)
    pad(vn2, C0, "D4:32 D4:16 D4:6 C#4:2s D4:8s | B3:8 C#4:8 D4:8 B3:4 A3:1 -:3 |", "p+1.5", n=2, voice=10)
    ph(vn2, 29, "A3:1 D4:1s E4:1s | A4:4 F#4:2s G4:1s A4:1s | B4:3 A4:1s F#4:2s E4:2s | D4:3 E4:1s F#4:2s E4:2s | "
                "D4:8s |", ("f", "ff-1"), pick=3, contour=0.3)
    pad(vla, C0, "A3:16 B3:8 A3:8 A3:8 B3:8 A3:16 | G3:8 A3:8 B3:8 B3:4 A3:4 |", "p+1.5")
    pad(vla, 29, "F#4:16 F#4:6 G4:2s F#4:8s |", "mf-1", n=2)
    pad(vla, 29, "D4:16 D4:6 C#4:2s D4:8s |", "mf-1", n=2, voice=10)
    pad(vc, C0, "D3:8 B2:8 E3:8 A2:8 |", "p")
    ph(vc, 21, "D3:4 E3:4s | F#3:4s G3:4s | A3:6s G3:2s | F#3:8s |", "mp+1")        # a tenor line under the theme
    pad(vc, 25, "G2:8 A2:8 B2:8 G#2:4 A2:4 | D3:8 B2:4 G#2:4 A2:8 D3:8 |", ("mp-1.5", "mf+0.5"))
    pad(cb, C0, "D2:8 B1:8 E2:8 A1:8 | F#2:8 G2:8 A2:8 D2:8 |", "p-1")
    pad(cb, 25, "G1:8 A1:8 B1:8 G#1:4 A1:4 | D2:8 B1:4 G#1:4 A1:8 D2:8 |", ("mp-1.5", "mf+0.5"))
    ph(hn, 21, "D3:4 E3:4s | F#3:4s G3:4s | A3:6s G3:2s | F#3:8s |", "mp+1", players=2)   # ... two horns with it
    pad(hn, 25, "G3+B3+D4:8 A3+C#4+E4:8 B3+D4+F#4:8 B3+D4+E4:4 A3+E4+G4:4 |", ("mp-2", "mf-1.5"))
    pad(hn, 29, "A3+D4+F#4:8 B3+D4+F#4:8 A3+D4+F#4:6 A3+C#4+G4:2 A3+D4+F#4:8 |", "mf")
    ph(fl, 21, f"{PICK} | {TH_A2}", "mp+2", pick=3, tr=12)                   # the flute, an octave above the violins
    ph(fl, 29, f"{PICK_UP} | {TH_A3}", "f-1", pick=3)
    ph(ob, 25, TH_B, ("mf+1", "f"))                                       # the oboe with the violins in the middle
    ph(ob, 29, f"{PICK_UP} | {TH_A3}", "f-1.5", pick=3)
    pad(cl, 21, "F#4:16 F#4:6 E4:2s F#4:8s | D4:8 E4:8 F#4:8 E4:8 |", "p", n=2)
    pad(cl, 21, "D4:16 D4:6 C#4:2s D4:8s | B3:8 C#4:8 D4:8 B3:4 A3:4 |", "p", n=2, voice=10)
    ph(cl, 29, "A4:4 F#4:2s G4:1s A4:1s | B4:3 A4:1s F#4:2s E4:2s | D4:3 E4:1s F#4:2s E4:2s | D4:8s |", "mf+1")
    pad(bn, 25, "G2:8 A2:8 B2:8 G#2:4 A2:4 | D3:8 B2:4 G#2:4 A2:8 D3:8 |", ("mp-1", "mf"))
    for bar, five in ((17, ["D3", "A3", "D4", "F#4", "A4"]), (18, ["B2", "F#3", "B3", "D4", "F#4"]),
                      (19, ["E3", "B3", "E4", "G4", "B4"]), (20, ["A2", "E3", "A3", "D4", "G4"]),
                      (21, ["F#2", "D3", "A3", "D4", "F#4"]), (22, ["G2", "D3", "B3", "D4", "G4"]),
                      (25, ["G2", "D3", "G3", "B3", "D4"]), (26, ["A2", "E3", "A3", "C#4", "E4"]),
                      (27, ["B2", "F#3", "B3", "D4", "F#4"])):
        arp(bar, five, "mp-1" if bar < 25 else "mp")
    arp(23, ["A2", "F#3", "A3", "D4", "F#4"], "mp-1", last=("G3", "C#4"), until=s.at(24))
    run(["D3", "A3", "D4", "F#4", "A4", "F#4", "D4", "A3"], s.at(24), 0.5, 1.9, "mp-1")
    run(["G#2", "E3", "B3", "D4"], s.at(28), 0.5, 1.2, "mp")
    run(SWEEP, s.at(28) + 2.0, 0.125, 0.7, ("mp", "f"), until=s.at(29))
    for bar, low in ((29, ["D2", "A2", "D3", "F#3", "A3", "D4", "F#4"]), (30, ["B1", "B2", "F#3", "B3", "D4", "F#4"]),
                     (31, ["A1", "A2", "F#3", "A3", "D4", "F#4"]), (32, ["D2", "A2", "D3", "F#3", "A3", "D4"])):
        roll(low, s.at(bar), 1.8, "mf-1")
    roll(["G#2", "E3", "B3", "D4", "F#4"], s.at(30) + 2.0, 1.8, "mf-1")
    roll(["A2", "E3", "G3", "C#4", "E4"], s.at(31) + 3.0, 0.9, "mf-1")
    drum(28, 4, "A2", "mp", "roll", 4, expr=cresc(2.0, 0.4, 1.0))
    drum(29, 0, "D2", "mf", units=6)
    drum(31, 0, "A2", "mp", "roll", 8, expr=cresc(4.0, 0.5, 1.0))
    drum(32, 0, "D2", "mf", units=6)

    # ========================================================================================== D  Under Sail (33-64)
    # 6/8. The cellos set the boat rocking; horns call across the water; then the theme dances.
    for bar in range(33, 41):                                             # D1: casting off
        sail(bar, ("mp+0.5", "mp+1.5", "mf-0.5", "mf-0.5", "mf", "mf", "mf+0.5", "mf+0.5")[bar - 33], violas=bar >= 34,
             basses="pizzicato" if bar >= 35 else "")
    ph(hn, 35, "A3:3 D4:3s | E4:3s A4:3s | A4:6s |", "mf+1", players=2)
    ph(ob, 38, "-:3 A4:1. D5:1. E5:1. | A5:3 -:3 |", "mf+2")
    run(["E3", "B3", "E4", "G4", "B4", "E5", "A3", "E4", "A4"], s.at(39), 0.5, 1.2, ("mp", "mf"))
    for bar in range(35, 39):
        o = OST[ch.chord(bar)]
        roll([o[0], o[2][0], o[2][1]], s.at(bar), 1.4, "mp")
    ph(fl, 41, DANCE, "f+1", pick=3, contour=0.3)                         # D2: the gigue, flute and clarinet in octaves
    ph(cl, 41, DANCE, "f-1", pick=3, tr=-12, contour=0.3)
    for bar in range(41, 49):
        sail(bar, "mf-0.5", pizz=True)
        o = OST[ch.chord(bar)]
        roll([o[0], o[2][0], o[2][1]], s.at(bar), 1.4, "mp")
    pad(hn, 41, "F#3+A3:6 F#3+B3:6 G3+B3:6 G3+A3:6 F#3+A3:6 G3+B3:6 F#3+A3:3 G3+A3:3 F#3+A3:3 G3+Bb3:3 |", "p")
    for part, tr_, mark in ((vn1, -9, "f"), (vn2, -9, "f-2"), (ob, -9, "f-1"), (cl, -9, "f-2"), (fl, 3, "f")):
        ph(part, 49, DANCE, mark, pick=3, tr=tr_, contour=0.3)            # D3: in F, the violins
    for bar in range(49, 57):
        sail(bar, "mf+1.5", basses="staccato", bassoons=True)
        o = OST[ch.chord(bar)]
        roll([o[0], o[2][0], o[2][1], P(o[2][0]) + 12], s.at(bar), 1.4, "mp+1")
    pad(hn, 49, "A3+C4+F4:6 A3+D4+F4:6 Bb3+D4+G4:6 Bb3+C4+F4:6 A3+C4+F4:6 Bb3+D4+F4:6 A3+C4+F4:3 Bb3+C4+E4:3 "
                "Bb3+Db4+G4:3 -:3 |", "mp+1")
    ph(tp, 52, "G4:1. C5:1. D5:1. G5:3 |", "mf+1", shape=False)           # the call, on G, from the trumpets
    drum(49, 0, "F2", "mf")
    drum(52, 0, "C3", "mf-1")
    drum(52, 3, "C3", "mf-2")
    drum(53, 0, "F2", "mf")
    drum(55, 3, "C3", "mf")
    drum(56, 0, "Eb3", "mf")
    drum(56, 3, "Eb3", "mf+1")
    for part, tr_, mark in ((tp, -6, "ff-1"), (hn, -18, "ff-1"), (fl, 6, "ff-1"), (ob, -6, "ff-1"), (cl, -6, "ff-2")):
        ph(part, 57, DANCE_HEAD, (mark, level(mark) + 1.0), pick=3, tr=tr_, shape=False)     # D4: in A-flat, the brass
    for bar, (hi, lo, mid, low3) in ((57, (["Eb5", "Ab5", "C6"], ["C5", "Eb5"], None, ["Ab2", "Eb3", "C4"])),
                                     (58, (["F5", "Ab5", "C6"], ["C5", "F5"], None, ["F2", "C3", "Ab3"])),
                                     (59, (["F5", "Bb5", "Db6"], ["Db5", "F5"], None, ["Bb2", "F3", "Db4"])),
                                     (60, (["Eb5", "Ab5", "Db6"], ["Bb4", "Eb5"], None, ["Eb3", "Ab3", "Db4"]))):
        trem(vn1, hi, bar, 1, "f+1")
        trem(vn2, lo, bar, 1, "f")
        sail(bar, "f", basses="staccato", bassoons=True)
        chord(tb, low3, s.at(bar), 2.8, "f-1")
        o = OST[ch.chord(bar)]
        tu.add(o[3] if P(o[3]) >= 33 else P(o[3]) + 12, s.at(bar), 1.3, vel(tu, "f", "Ab2"), "marcato")
        tu.add(o[1] if P(o[1]) <= 52 else P(o[1]) - 12, at(bar, 3), 1.3, vel(tu, "f-2", "Eb2"), "marcato")
    drum(57, 0, "Ab2", "f")
    drum(57, 3, "Eb3", "mf")
    drum(59, 0, "F2", "mf+1")
    drum(60, 0, "Eb3", "f")
    drum(60, 3, "Eb3", "f")
    hit(cym, 49, s.at(57), 96)
    hit(bd, 35, s.at(57), 92)
    # D5: the bass falls a tritone under the same notes (E-flat seven becomes A seven with its flat ninth), the
    # wind drops, and four bars grow from nothing into the storm
    trem(vn1, ["G5", "Bb5"], 61, 2, "ff", shape=(0.3, 0.45, 0.55))
    trem(vn1, ["Bb5", "C#6"], 63, 2, "ff", shape=(0.55, 0.8, 1.0))
    for part, notes_ in ((vn2, ["C#5", "E5"]), (vla, ["E4", "G4"]), (vc, ["A2", "E3"]), (cb, ["A1"])):
        chord(part, notes_, s.at(61), 11.9, "ff", "tremolo", expr=ex((0, 0.3), (6, 0.5), (12, 1.0)))
    drum(61, 0, "A2", "ff", "roll", 24, expr=ex((0, 0.15), (6, 0.35), (12, 1.0)))
    hit(bd, 35, s.at(63), 100, "roll", 5.9, expr=cresc(5.9, 0.2, 1.0))
    hit(cym, 51, s.at(63), 100, "swell", 6.0)
    ph(hn, 61, "A3:3> D4:3> | E4:3> A4:3> |", ("mf", "f"), shape=False)
    ph(tp, 63, "A4:1. D5:1. E5:1. A5:3> | A4:1. D5:1. E5:1. A5:3> |", ("f", "ff"), shape=False)
    ph(tb, 63, "A2:6 | A2:6 |", ("mf", "ff"), shape=False, players=3)
    ph(tu, 63, "A1:6 | A1:6 |", ("mf", "ff"), shape=False)
    scale = ("A4:1/2 Bb4:1/2s C#5:1/2s D5:1/2s E5:1/2s F5:1/2s G5:1/2s A5:1/2s Bb5:1/2s C#6:1/2s D6:1/2s E6:1/2s |")
    for part, tr_ in ((fl, 0), (ob, 0), (cl, -12)):
        ph(part, 64, scale, ("f", "ff+2"), tr=tr_, shape=False)

    # ========================================================================================== E  The Storm (65-88)
    # E1: the theme in D minor at half speed, low brass in unison; waves under it, wind over it.
    ph(tb, E0, STORM, "ff-1.5", shape=False, players=3)
    ph(hn, E0, STORM, "ff-1.5", shape=False)
    ph(tu, E0, "D2:6> | D2:6 | Bb1:6> | Bb1:6 | Eb2:6> | Eb2:6 | A1:6> | A1:6 |", "ff-1.5", shape=False)
    storm_strings = {65: (["D5", "F5", "A5"], ["A4", "D5"], ["F4", "A4"]),
                     67: (["D5", "F5", "Bb5"], ["Bb4", "D5"], ["F4", "Bb4"]),
                     69: (["Eb5", "G5", "Bb5"], ["Bb4", "Eb5"], ["G4", "Bb4"]),
                     71: (["E5", "G5", "Bb5"], ["C#5", "E5"], ["G4", "Bb4"])}
    for bar, (a, b, c) in storm_strings.items():
        trem(vn1, a, bar, 2, "ff+2")
        trem(vn2, b, bar, 2, "ff+1")
        trem(vla, c, bar, 2, "ff-3")
    stab = {"Dm": ["A4", "D5", "F5"], "Bb": ["Bb4", "D5", "F5"], "Eb": ["Bb4", "Eb5", "G5"],
            "A7b9": ["C#5", "E5", "G5"]}
    for bar in range(65, 73):
        waves(bar, "ff-1")
        notes_ = stab[ch.chord(bar)]
        chord(tp, notes_, s.at(bar), 0.9, "ff-1", "marcato")
        for u in (3, 4, 5):
            chord(tp, notes_, at(bar, u), 0.3, "f", "staccato")
    wind = ("A5:1 Bb5:1s C#6:1s D6:1s E6:1s F6:1s | E6:1s D6:1s C#6:1s Bb5:1s A5:1s G5:1s | "
            "F5:1 G5:1s A5:1s Bb5:1s C6:1s D6:1s | F6:1s E6:1s D6:1s C6:1s Bb5:1s A5:1s | "
            "G5:1 A5:1s Bb5:1s C6:1s D6:1s Eb6:1s | G6:1s F6:1s Eb6:1s D6:1s C6:1s Bb5:1s | "
            "A5:1 Bb5:1s C#6:1s D6:1s E6:1s G6:1s | Bb6:1s A6:1s G6:1s E6:1s C#6:1s Bb5:1s |")
    for part, tr_, mark in ((fl, 0, "ff+1"), (ob, -12, "ff"), (cl, -12, "ff")):
        ph(part, E0, wind, mark, tr=tr_, shape=False)
    drum(65, 0, "D2", "ff-1")
    drum(65, 3, "D2", "f")
    drum(67, 0, "Bb2", "f+1")
    drum(69, 0, "Eb3", "f+1")
    drum(71, 0, "A2", "ff", "roll", 12, expr=cresc(6.0, 0.35, 1.0))
    for bar, v in ((65, 102), (67, 88), (69, 96)):
        hit(bd, 35, s.at(bar), v)
    hit(cym, 49, s.at(65), 102)
    hit(cym, 51, s.at(71), 104, "swell", 6.0)
    # E2: the theme at speed, torn apart: trumpets and horns; the bass climbs by semitones under the call
    ph(tp, 73, TEAR, ("ff-2", "ff"), shape=False)
    ph(hn, 73, "D5:3> Bb4:1 C5:1 D5:1 | Eb5:2> D5:1s Bb4:2 G4:1 | A5:3> E5:1 G5:1 A5:1 | Bb5:2> A5:1s F5:2 D5:1 |",
       "ff-2", tr=-12, shape=False)
    ph(hn, 77, "Bb3+D4+F4:6 | B3+D4+F4+Ab4:6 | C4+F4+A4:6 | C#4+E4+G4+Bb4:6 |", ("f-1", "ff-1"), shape=False)
    for part, tr_, mark in ((fl, 12, "ff"), (ob, 0, "ff-1"), (cl, 0, "ff-1")):
        ph(part, 73, TEAR, (mark, level(mark) + 1.5), tr=tr_, shape=False)
    tear = {73: (["G2", "D3", "Bb3"], ["D5", "G5", "Bb5"], ["Bb4", "D5"], ["G4", "Bb4"]),
            74: (["G2", "D3", "Bb3"], ["D5", "G5", "Bb5"], ["Bb4", "D5"], ["G4", "Bb4"]),
            75: (["C#3", "E3", "A3"], ["E5", "A5", "C#6"], ["A4", "C#5"], ["E4", "G4"]),
            76: (["D3", "F3", "A3"], ["F5", "A5", "D6"], ["A4", "D5"], ["F4", "A4"]),
            77: (["Bb2", "D3", "F3"], ["F5", "Bb5", "D6"], ["Bb4", "D5"], ["F4", "Bb4"]),
            78: (["B2", "D3", "F3"], ["F5", "Ab5", "D6"], ["B4", "D5"], ["F4", "Ab4"]),
            79: (["C3", "F3", "A3"], ["F5", "A5", "C6"], ["A4", "C5"], ["F4", "A4"]),
            80: (["C#3", "E3", "G3"], ["G5", "Bb5", "C#6"], ["Bb4", "E5"], ["E4", "G4"])}
    for bar, (low3, a, b, c) in tear.items():
        chord(tb, low3, s.at(bar), 2.8, "ff-2.5", "marcato")
        deep = P(low3[0]) - 12 if P(low3[0]) - 12 >= 33 else low3[0]
        tu.add(deep, s.at(bar), 2.8, vel(tu, "ff-2", "D2"), "marcato")
        trem(vn1, a, bar, 1, "ff+2")
        trem(vn2, b, bar, 1, "ff+1")
        trem(vla, c, bar, 1, "ff-3")
        waves(bar, "ff-1")
    for bar, u, name, mark in ((73, 0, "D2", "ff"), (73, 3, "D2", "f"), (74, 0, "D2", "f"), (75, 0, "A2", "ff"),
                               (75, 3, "A2", "f"), (76, 0, "D2", "ff"), (76, 3, "D2", "f"), (77, 0, "Bb2", "ff"),
                               (77, 3, "Bb2", "f")):
        drum(bar, u, name, mark)
    drum(80, 0, "A2", "ff", "roll", 6, expr=cresc(3.0, 0.4, 1.0))
    hit(bd, 35, s.at(73), 104)
    hit(bd, 35, s.at(77), 100)
    hit(cym, 49, s.at(73), 106)
    # E3: the call in D minor from all the brass; then six hammer blows over A: D minor, the augmented sixth,
    # the dominant with its flat ninth, held. Nothing resolves it.
    for part, tr_, prm in ((tb, -12, {"players": 3}), (tu, -24, {}), (hn, 0, {}), (tp, 12, {}), (fl, 24, {}),
                           (ob, 12, {}), (cl, 12, {})):
        ph(part, 81, "A3:3> D4:3> | E4:3> A4:3> |", "ff" if part in (tb, tu, hn, tp) else "ff+1", tr=tr_,
           shape=False, **prm)
    ph(tp, 83, "Bb5:6> | A5:3 G5:3s |", "ff-1", shape=False)
    ph(fl, 83, "Bb6:6 | A6:3 G6:3s |", "ff+1", shape=False)
    ph(ob, 83, "Bb5:6 | A5:3 G5:3s |", "ff+1", shape=False)
    ph(cl, 83, "D5+F5:6 | E5+G5:6 |", "ff+1", shape=False, n=2)
    ph(hn, 83, "D4+F4+Bb4:6> | D4+E4+G4+Bb4:6> |", "ff-2.5", shape=False)
    ph(tb, 83, "Bb2+F3+D4:6> | G2+E3+Bb3:6> |", "ff-2.5", shape=False, n=3)
    ph(tu, 83, "Bb1:6> | G2:6> |", "ff-2.5", shape=False)
    for bar, a, b, c in ((81, ["F5", "A5", "D6"], ["A4", "D5"], ["F4", "A4"]),
                         (83, ["F5", "Bb5", "D6"], ["Bb4", "D5"], ["F4", "Bb4"])):
        trem(vn1, a, bar, 2 if bar == 81 else 1, "fff-1")
        trem(vn2, b, bar, 2 if bar == 81 else 1, "fff-2")
        trem(vla, c, bar, 2 if bar == 81 else 1, "ff-3")
    trem(vn1, ["G5", "Bb5", "E6"], 84, 1, "fff-1")
    trem(vn2, ["Bb4", "E5"], 84, 1, "fff-2")
    trem(vla, ["G4", "Bb4"], 84, 1, "ff-3")
    for bar in range(81, 85):
        waves(bar, "ff-1.5")
    # bar: trumpets, horns, trombones, the bass; then the tremolo of first violins, second violins, violas
    blows = {85: (["A4", "D5", "F5"], ["D4", "F4", "A4"], ["A2", "D3", "F3"], "A1",
                  ["F5", "A5", "D6"], ["A4", "D5"], ["F4", "A4"]),
             86: (["D5", "F5", "G#5"], ["D4", "F4", "G#4", "Bb4"], ["Bb2", "F3", "G#3"], "Bb1",
                  ["F5", "G#5", "D6"], ["Bb4", "D5"], ["F4", "G#4"]),
             87: (["C#5", "E5", "A5"], ["C#4", "E4", "G4", "Bb4"], ["A2", "E3", "G3"], "A1",
                  ["G5", "Bb5", "C#6"], ["A4", "C#5", "E5"], ["E4", "G4"])}
    for bar, (t3, h4, low3, deep, a, b, c) in blows.items():
        for u in (0, 3):
            chord(tp, t3, at(bar, u), 1.25, "ff-0.5", "marcato")
            chord(hn, h4, at(bar, u), 1.25, "ff-1.5", "marcato")
            chord(tb, low3, at(bar, u), 1.25, "ff-1.5", "marcato")
            tu.add(deep, at(bar, u), 1.25, vel(tu, "ff-0.5", deep), "marcato")
            chord(vc, [P(deep) + 12, P(deep) + 24], at(bar, u), 1.25, "ff-1")
            cb.add(deep, at(bar, u), 1.25, vel(cb, "ff-1", deep), "sustain")
            chord(bn, [P(deep) + 12, P(deep) + 24], at(bar, u), 1.25, "ff-1")
            drum(bar, u, "Bb2" if bar == 86 else "A2", "ff-1")
            hit(bd, 35, at(bar, u), 98 if u == 0 else 88)
        trem(vn1, a, bar, 1, "fff-1")
        trem(vn2, b, bar, 1, "fff-2")
        trem(vla, c, bar, 1, "ff-2.5")
        ph(fl, bar, {85: "F6:3> F6:3> |", 86: "G#6:3> G#6:3> |", 87: "A6:3> A6:3> |"}[bar], "ff+1.5", shape=False)
        ph(ob, bar, {85: "D6:3> D6:3> |", 86: "D6:3> D6:3> |", 87: "E6:3> E6:3> |"}[bar], "ff+1.5", shape=False)
        ph(cl, bar, {85: "A5:3> A5:3> |", 86: "Bb5:3> Bb5:3> |", 87: "C#6:3> C#6:3> |"}[bar], "ff+1.5", shape=False)
    last = ex((0, 0.9), (1.5, 1.0), (2.95, 1.0))                          # bar 88: the last blow, held
    chord(tp, ["C#5", "E5", "A5"], s.at(88), 2.95, "ff+1", "marcato", expr=last)
    chord(hn, ["C#4", "E4", "G4", "Bb4"], s.at(88), 2.95, "ff-0.5", "marcato", expr=last)
    chord(tb, ["A2", "E3", "G3"], s.at(88), 2.95, "ff-0.5", "marcato", expr=last)
    tu.add("A1", s.at(88), 2.95, vel(tu, "ff+1", "A1"), "marcato", expr=last)
    chord(vc, ["A2", "E3"], s.at(88), 2.95, "ff", expr=last)
    cb.add("A1", s.at(88), 2.95, vel(cb, "ff", "A1"), "sustain", expr=last)
    chord(bn, ["A2", "A3"], s.at(88), 2.95, "ff", expr=last)
    trem(vn1, ["G5", "Bb5", "C#6"], 88, 1, "fff-1", shape=(0.9, 1.0, 1.0))
    trem(vn2, ["A4", "C#5", "E5"], 88, 1, "fff-2", shape=(0.9, 1.0, 1.0))
    trem(vla, ["E4", "G4"], 88, 1, "ff-2.5", shape=(0.9, 1.0, 1.0))
    ph(fl, 88, "A6:6 |", "ff+1.5", shape=False)
    ph(ob, 88, "E6:6 |", "ff+1.5", shape=False)
    ph(cl, 88, "C#6:6 |", "ff+1.5", shape=False)
    drum(88, 0, "A2", "ff+1", "roll", 5.9, expr=cresc(2.95, 0.6, 1.0))
    hit(bd, 35, s.at(88), 102)
    for bar, u, name, mark in ((81, 0, "D2", "ff"), (81, 3, "A2", "ff-1"), (82, 0, "D2", "ff-1"), (82, 3, "A2", "ff-1"),
                               (83, 0, "Bb2", "ff-1"), (84, 0, "Bb2", "f+1")):
        drum(bar, u, name, mark)
    hit(bd, 35, s.at(81), 100)
    hit(bd, 35, s.at(83), 92)
    for bar, v in ((81, 104), (85, 98), (87, 100)):
        hit(cym, 49, s.at(bar), v)
    hit(cym, 51, s.at(88), 104, "swell", 3.0)

    # ------------------------------------------------------------------------------------------ the collapse (89-92)
    # A stroke on the tam-tam where the resolution should be. What is left sinks away; one violin stays, on A.
    hit(cym, 52, s.at(89), 104)
    hit(bd, 35, s.at(89), 96)
    hit(bd, 35, s.at(89) + 0.5, 70, "roll", 5.0, expr=dim(5.0, 0.7, 0.1, hold=0.1))
    cb.add("A1", s.at(89), 8.8, vel(cb, "f", "A1"), "tremolo", expr=ex((0, 1.0), (3, 0.5), (8.8, 0.12)))
    chord(vc, ["A2", "E3"], s.at(89), 5.8, "mf", "tremolo", expr=ex((0, 1.0), (2, 0.55), (5.8, 0.15)))
    chord(vla, ["G4", "Bb4"], s.at(89), 2.9, "mf", "tremolo", expr=ex((0, 1.0), (2.9, 0.2)))
    drum(89, 0, "A2", "mf", units=5, damp=1.5)
    drum(90, 0, "A2", "p", units=5, damp=1.5)
    drum(91, 0, "A2", "pp", units=5, damp=2.0)
    ph(bn, 90, "F3:6 | E3:6s |", ("p", "pp"))                             # a bassoon: the flat sixth falls to the fifth
    # the solo violin's A: out of the wreck, through the silence, into the stillness (where it is the major
    # seventh of B-flat); then it steps down to F and begins the theme
    a_len = (s.at(94) + 1.0) - (s.at(89) + 1.5)
    svn.add("A5", s.at(89) + 1.5, a_len, vel(svn, "p+1.5", "A5"), "sustain", attack=1.2, vibrato=0.6,
            expr=ex((0, 0.45), (4, 0.7), (a_len * 0.75, 1.0), (a_len, 0.9)))

    # ========================================================================================== F  Stillness (93-102)
    # B-flat major. The choir hums; the solo violin sings the theme's first phrase two octaves up; the solo cello
    # answers with the second, the violin above it; the cadence is deceived (G minor).
    ph(svn, 95, f"B3:3s A3:1s D4:1s E4:1s | {TH_A}", ("p+1.5", "mp+0.5"), pick=6, tr=20, contour=0.25, vibrato=0.9)
    ph(svn, 99, "F6:8 | G6:4 F6:4s | F6:6s Eb6:2s | D6:8s |", "p", vibrato=0.8)
    ph(svc, 99, f"{PICK} | {TH_A2}", ("mp+1", "mf"), pick=3, tr=-4, contour=0.4, vib=1.0)
    still = {93: (16, {"B": "Bb2", "T": "F3", "A": "Bb3", "S": "D4"}, "Bb2"),
             95: (16, {"B": "Bb2", "T": "F3", "A": "Bb3", "S": "D4"}, None),
             97: (8, {"B": "C3", "T": "G3", "A": "Bb3", "S": "Eb4"}, "C2"),
             98: (8, {"B": "C3", "T": "F3", "A": "Bb3", "S": "Eb4"}, "F2"),
             99: (8, {"B": "D3", "T": "F3", "A": "Bb3", "S": "F4"}, "D2"),
             100: (8, {"B": "Eb3", "T": "G3", "A": "Bb3", "S": "D4"}, "Eb2"),
             102: (8, {"B": "D3", "T": "G3", "A": "Bb3", "S": "D4"}, "G2")}
    for bar, (units, voices, _) in still.items():
        sung(bar, 0, units, voices, "p+1")
    sung(101, 0, 6, {"B": "F3", "T": "Bb3", "A": "D4", "S": "F4"}, "p+1")
    sung(101, 6, 2, {"B": "F3", "T": "A3", "A": "C4", "S": "Eb4"}, "p+1", expr=ex((0, 0.9), (1.0, 1.0)))
    pad(cb, 93, "Bb1:16 Bb1:8 G2:8 C2:8 F2:8 D2:8 Eb2:8 F2:8 G2:8 |", "pp+2")        # the basses: the chords' roots
    pad(vc, 93, "F3:32 G3:8 F3:8 F3:8 G3:8 D3:6 C3:2s G3:8 |", "pp+1", n=2)
    pad(vc, 93, "Bb2:32 C3:8 C3:8 D3:8 Eb3:8 F3:6 Eb3:2s D3:8s |", "pp+1", n=2, voice=10)
    pad(vla, 93, "D4:32 Eb4:16 D4:16 D4:6 C4:2s Bb3:8s |", "pp+1", n=2)
    pad(vla, 93, "Bb3:32 Bb3:16 Bb3:16 Bb3:6 A3:2s G3:8s |", "pp+1", n=2, voice=10)
    for bar, strings in ((93, "Bb2 F3 D4 F4"), (95, "Bb2 F3 D4 F4"), (96, "G2 F3 Bb3 D4"), (97, "C3 G3 Bb3 Eb4"),
                         (98, "F2 C3 Bb3 Eb4"), (99, "D3 F3 Bb3 F4"), (100, "Eb3 G3 Bb3 D4"), (101, "F2 F3 Bb3 D4"),
                         (102, "G2 D3 Bb3 D4")):                          # the harp: one slow arpeggio to a bar
        run(strings.split(), s.at(bar), 0.5, 3.4, "p+2")
    stars = ((93, 5, "A6"), (94, 2, "F6"), (95, 5, "D7"), (96, 3, "Bb6"), (96, 6, "F6"), (97, 4, "G6"), (98, 2, "C7"),
             (98, 6, "F6"), (99, 5, "D7"), (100, 3, "Bb6"), (100, 7, "G6"), (101, 4, "F6"), (102, 3, "D7"),
             (102, 6, "Bb6"))
    for bar, u, name in stars:                                            # the celesta: single stars
        cel.add(name, at(bar, u), 2.0, vel(cel, "p-1", name), "hit")

    # ------------------------------------------------------------------------------------------ the turn (103-106)
    # B-flat, C, the dominant: the call on F (horns), on G (trumpets), on A (everyone): the third one is the
    # theme's own pick-up.
    for bar, a, b, c, mark in ((103, ["D5", "F5"], ["Bb4", "D5"], ["F4", "Bb4"], "p"),
                               (104, ["E5", "G5"], ["C5", "E5"], ["G4", "C5"], "mf")):
        trem(vn1, a, bar, 1, mark, shape=(0.7, 0.9, 1.0))
        trem(vn2, b, bar, 1, mark, shape=(0.7, 0.9, 1.0))
        trem(vla, c, bar, 1, mark, shape=(0.7, 0.9, 1.0))
    trem(vn1, ["E5", "A5"], 105, 4.9, "ff", shape=(0.4, 0.7, 1.0))
    trem(vn2, ["D5", "G5"], 105, 4.9, "ff", shape=(0.4, 0.7, 1.0))
    trem(vla, ["G4", "D5"], 105, 4.9, "ff", shape=(0.4, 0.7, 1.0))
    pad(vc, 103, "Bb2:8 C3:8 A2:10 -:6 |", ("p", "ff"))
    pad(cb, 103, "Bb1:8 C2:8 A1:16 |", ("p", "ff"))
    pad(bn, 103, "Bb2:8 C3:8 A2:16 |", ("p", "f"))
    ph(hn, 103, "F3:2 Bb3:2s C4:2s F4:2s | G4:8s |", ("mp", "mf+1"))
    ph(tp, 104, "G4:2 C5:2s D5:2s G5:2s | G5:8s |", ("mf", "f+1"))
    chord(hn, ["A3", "D4", "E4", "G4"], s.at(105), 4.9, "ff", expr=cresc(4.9, 0.45, 1.0))
    chord(tb, ["A2", "E3", "G3"], s.at(105), 4.9, "ff", expr=cresc(4.9, 0.35, 1.0))
    tu.add("A1", s.at(105), 7.9, vel(tu, "ff", "A1"), "sustain", expr=cresc(7.9, 0.35, 1.0))
    sung(103, 0, 8, {"B": "Bb2", "T": "F3", "A": "Bb3", "S": "D4"}, "p", "ooh", expr=cresc(4.0, 0.7, 1.0))
    sung(104, 0, 8, {"B": "C3", "T": "G3", "A": "C4", "S": "E4"}, "mf", "aah", expr=cresc(4.0, 0.7, 1.0))
    drum(105, 0, "A2", "ff+1", "roll", 15.8, expr=ex((0, 0.12), (4, 0.4), (7.9, 1.0)))
    hit(bd, 35, s.at(106), 104, "roll", 3.9, expr=cresc(3.9, 0.15, 1.0))
    hit(cym, 51, s.at(106), 108, "swell", 4.0)
    for part, tr_, prm in ((tp, 12, {}), (hn, 0, {}), (tb, -12, {"players": 3}), (vc, -12, {}), (ob, 12, {}),
                           (cl, 0, {}), (fl, 12, {}), (vn1, 12, {}), (vn2, 0, {}), (vla, 0, {})):
        ph(part, 106, "-:2 A3:2> D4:2> E4:2> |", ("ff", "fff"), tr=tr_, shape=False, **prm)
    run(["A2", "B2", "C#3", "D3", "E3", "F#3", "G3", "A3", "B3", "C#4", "D4", "E4", "F#4", "G4", "A4", "B4", "C#5",
         "D5", "E5", "F#5", "G5", "A5", "B5", "C#6"], s.at(106) + 1.0, 0.125, 0.8, ("mf", "ff"), until=s.at(107))

    # ========================================================================================== G  Landfall (107-126)
    # The theme, by everyone, in D major.
    # a (107-110): violins in octaves with flutes, oboes and clarinets; brass and timpani carry the harmony
    for part, tr_, mark in ((vn1, 12, "ff+1.5"), (vn2, 0, "ff+0.5")):
        ph(part, 107, f"{TH_A} {PICK} | {TH_A2}", mark, tr=tr_, contour=0.25)
    for part, tr_, mark in ((fl, 12, "ff"), (ob, 12, "ff"), (cl, 0, "ff-1")):     # the winds breathe before the pick-up
        ph(part, 107, TH_A + " -:3 |", mark, tr=tr_, contour=0.25)
        ph(part, 111, f"{PICK} | {TH_A2}", mark, pick=3, tr=tr_, contour=0.25)
    brass_a = {107: (["F#4", "A4", "D5"], ["A3", "D4", "F#4"], ["D3", "F#3", "A3"], "D2", ["A4", "D5"]),
               108: (["F#4", "A4", "D5"], ["B3", "D4", "F#4"], ["B2", "F#3", "A3"], "B1", ["A4", "D5"]),
               109: (["G4", "B4", "D5"], ["B3", "E4", "G4"], ["E3", "G3", "B3"], "E2", ["B4", "D5"]),
               110: (["G4", "A4", "D5"], ["A3", "D4", "E4"], ["A2", "E3", "G3"], "A1", ["A4", "D5"])}
    for bar, (t3, h3, low3, deep, v2) in brass_a.items():
        d = 3.2 if bar == 110 else 3.85                                   # the trumpets leave bar 110 for the pick-up
        chord(tp, t3, s.at(bar), 2.3 if bar == 110 else d, "f+1", "marcato")
        if bar != 110:                                        # in bar 110 the horns have the call instead
            chord(hn, h3, s.at(bar), 3.85, "f+1", "marcato")
        chord(tb, low3, s.at(bar), 3.85, "f+1", "marcato")
        tu.add(deep, s.at(bar), 3.85, vel(tu, "f+1", deep), "marcato")
        cb.add(deep, s.at(bar), 3.85, vel(cb, "f+1", deep), "sustain")
        chord(vc, [P(deep) + 12], s.at(bar), 3.85, "f+1")
        chord(bn, [P(deep) + 12, P(deep) + 24], s.at(bar), 3.85, "f+2")
        trem(vla, v2, bar, 1, "f-1")
    for bar in (110, 114):                                    # the call, where the theme holds its long note
        ph(hn, bar, "A3:2> D4:2> E4:2> A4:2> |", "ff-1", shape=False)
    # a' (111-114): the trumpets take the theme, the choir comes in
    ph(tp, 111, f"{PICK} | {TH_A2}", "ff", pick=3, contour=0.2)
    # bar (and the place in it, as a fraction): eighths, horns, trombones, the bass, violas, the choir
    brass_a2 = {111: (8, ["A3", "D4", "F#4"], ["F#2", "D3", "A3"], "F#2", ["A4", "D5"],
                      {"B": "F#3", "T": "D4", "A": "A4", "S": "F#5"}),
                112: (8, ["B3", "D4", "F#4"], ["G2", "D3", "B3"], "G2", ["B4", "D5"],
                      {"B": "G3", "T": "D4", "A": "B4", "S": "F#5"}),
                113: (6, ["A3", "D4", "F#4"], ["A2", "F#3", "A3"], "A1", ["A4", "D5"],
                      {"B": "A3", "T": "D4", "A": "A4", "S": "F#5"}),
                113.75: (2, ["A3", "C#4", "G4"], ["A2", "E3", "G3"], "A1", ["A4", "C#5"],
                         {"B": "A3", "T": "C#4", "A": "G4", "S": "E5"}),
                114: (4, ["A3", "D4", "F#4"], ["D3", "F#3", "A3"], "D2", ["A4", "D5"],
                      {"B": "D3", "T": "D4", "A": "A4", "S": "F#5"}),
                114.5: (4, ["A3", "C4", "F#4"], ["D3", "F#3", "C4"], "D2", ["A4", "C5"],
                        {"B": "D3", "T": "C4", "A": "A4", "S": "F#5"})}
    for key, (units, h3, low3, deep, v2, voices) in brass_a2.items():
        bar = int(key)
        u = round((key - bar) * 8)
        d = 0.5 * units - 0.15
        if bar != 114:                                        # ... and in bar 114
            chord(hn, h3, at(bar, u), d, "f+1", "marcato" if u == 0 else "sustain")
        chord(tb, low3, at(bar, u), d, "f+1", "marcato" if u == 0 else "sustain")
        if u == 0:                                            # the bass holds the bar
            tu.add(deep, at(bar, u), 3.85, vel(tu, "f+1", deep), "marcato")
            cb.add(deep, at(bar, u), 3.85, vel(cb, "f+1", deep), "sustain")
            chord(vc, [P(deep) + 12], at(bar, u), 3.85, "f+1")
            chord(bn, [P(deep) + 12, P(deep) + 24], at(bar, u), 3.85, "f+2")
        chord(vla, v2, at(bar, u), d, "f-1", "tremolo")
        sung(bar, u, units, voices, "f", "aah")
    # b (115-118): horns and cellos have the tune, an octave down; the violins sing over it; the bass climbs
    ph(hn, 115, TH_B + " -:3 |", ("f", "ff"), tr=-12, contour=0.25)
    ph(vc, 115, TH_B + " -:3 |", ("f", "ff"), tr=-12, contour=0.25)
    ph(cl, 115, TH_B + " -:3 |", ("f", "ff"), tr=-12, contour=0.25)
    ph(vn1, 115, "B5:4 D6:4s | E6:6s C#6:2s | D6:4 B5:2s D6:2s | E6:4s -:1 A4:1 D5:1s E5:1s |", ("mf+1", "ff-1"))
    ph(vn2, 115, "B4:4 D5:4s | E5:6s C#5:2s | D5:4 B4:2s D5:2s | E5:4s -:1 A4:1 D5:1s E5:1s |", ("mf", "ff-1"))
    ph(fl, 115, "B5:4 D6:4s | E6:6s C#6:2s | D6:4 B5:2s D6:2s | E6:4s -:1 A4:1 D5:1s E5:1s |", ("mf", "f+1"))
    ph(ob, 115, "D5:8 | E5:8 | F#5:8 | E5:4 -:1 A4:1 D5:1s E5:1s |", ("mf", "f+1"))
    ph(tp, 118, "-:5 A4:1 D5:1s E5:1s |", "ff")
    climb = {115: (8, ["G2", "D3", "B3"], "G2", "G1", ["G4", "B4"], {"B": "G3", "T": "D4", "A": "B4", "S": "D5"}),
             116: (8, ["A2", "E3", "C#4"], "A2", "A1", ["A4", "C#5"], {"B": "A3", "T": "E4", "A": "C#5", "S": "E5"}),
             117: (8, ["B2", "F#3", "D4"], "B2", "B1", ["B4", "D5"], {"B": "B3", "T": "F#4", "A": "D5", "S": "F#5"}),
             118: (4, ["G#2", "E3", "D4"], "G#2", "G#1", ["B4", "D5"], {"B": "G#3", "T": "E4", "A": "D5", "S": "E5"}),
             118.5: (4, ["A2", "E3", "A3"], "A2", "A1", ["A4", "C#5"], {"B": "A3", "T": "E4", "A": "C#5", "S": "E5"})}
    for k, (key, (units, low3, tuba_, deep, v2, voices)) in enumerate(climb.items()):
        bar = int(key)
        u = round((key - bar) * 8)
        d = 0.5 * units - 0.15
        mark = ("mf", "mf+1", "f-1", "f", "f+1")[k]
        chord(tb, low3, at(bar, u), d, level(mark) - 1.0)
        tu.add(tuba_, at(bar, u), d, vel(tu, mark, tuba_), "sustain")
        cb.add(deep, at(bar, u), d, vel(cb, level(mark) + 1.0, deep), "sustain")
        chord(bn, [tuba_, P(tuba_) + 12], at(bar, u), d, level(mark) + 2.0)
        chord(vla, v2, at(bar, u), d, level(mark) - 3.0, "tremolo")
        sung(bar, u, units, voices, mark, "aah")
    # a'' (119-122): the summit. Violins, trumpets, flutes and oboes on the theme, horns, violas and clarinets
    # an octave under them, the glockenspiel an octave over; the last bar is deceived to B-flat
    for part, mark in ((vn1, "fff"), (vn2, "fff-1"), (tp, "fff-1"), (fl, "ff+2"), (ob, "ff+2")):
        ph(part, 119, TH_A3, mark, contour=0.2)
    for part, mark in ((hn, "fff"), (vla, "ff+1"), (cl, "ff+2")):         # ... with the pick-up of their own
        ph(part, 119, f"{PICK_UP} | {TH_A3}", mark, pick=3, tr=-12, contour=0.2)
    ph(glk, 119, "A6:4 F#6:2 G6:1 A6:1 | B6:3 A6:1 F#6:2 E6:2 | D6:3 E6:1 F#6:2 E6:2 | D6:8 |", "f", art="hit")
    summit = {119: (8, ["D3", "F#3", "A3"], "D2", {"B": "D3", "T": "D4", "A": "A4", "S": "F#5"}),
              120: (4, ["B2", "F#3", "A3"], "B1", {"B": "B2", "T": "D4", "A": "A4", "S": "F#5"}),
              120.5: (4, ["G#2", "D3", "F#3"], "G#1", {"B": "D3", "T": "E4", "A": "B4", "S": "F#5"}),
              121: (6, ["A2", "F#3", "A3"], "A1", {"B": "D3", "T": "D4", "A": "A4", "S": "F#5"}),
              121.75: (2, ["A2", "E3", "G3"], "A1", {"B": "C#3", "T": "C#4", "A": "G4", "S": "E5"}),
              122: (8, ["Bb2", "F3", "Bb3"], "Bb1", {"B": "Bb2", "T": "D4", "A": "Bb4", "S": "F5"})}
    for key, (units, low3, deep, voices) in summit.items():
        bar = int(key)
        u = round((key - bar) * 8)
        d = 0.5 * units - 0.12
        chord(tb, low3, at(bar, u), d, "ff+2", "marcato" if u == 0 else "sustain")
        tu.add(deep if P(deep) >= 33 else P(deep) + 12, at(bar, u), d, vel(tu, "ff+2", "A1"),
               "marcato" if u == 0 else "sustain")
        cb.add(deep, at(bar, u), d, vel(cb, "ff+1", deep), "sustain")
        chord(vc, [P(deep) + 12, P(deep) + 24], at(bar, u), d, "ff+1")
        chord(bn, [P(deep) + 12, P(deep) + 24], at(bar, u), d, "ff+2")
        sung(bar, u, units, voices, "fff", "aah")
    # 123-126: C major, then D: the call once more from the brass, and the last chord
    for part, name, mark in ((vn1, "E5", "fff-1"), (vn2, "E5", "fff-1"), (tp, "E5", "ff+1"), (fl, "E6", "ff"),
                             (ob, "E5", "ff"), (vla, "G4", "ff+1"), (cl, "G4", "ff")):
        part.add(name, s.at(123), 3.85, vel(part, mark, name), "sustain", expr=cresc(3.85, 0.8, 1.0))
    chord(hn, ["G3", "C4", "E4", "G4"], s.at(123), 3.85, "ff+1", expr=cresc(3.85, 0.8, 1.0))
    chord(tb, ["C3", "G3", "C4"], s.at(123), 3.85, "ff+1", expr=cresc(3.85, 0.8, 1.0))
    tu.add("C2", s.at(123), 3.85, vel(tu, "ff+1", "C2"), "sustain", expr=cresc(3.85, 0.8, 1.0))
    cb.add("C2", s.at(123), 3.85, vel(cb, "fff-1", "C2"), "sustain", expr=cresc(3.85, 0.8, 1.0))
    chord(vc, ["C3", "G3"], s.at(123), 3.85, "fff-1", expr=cresc(3.85, 0.8, 1.0))
    chord(bn, ["C3", "C4"], s.at(123), 3.85, "ff", expr=cresc(3.85, 0.8, 1.0))
    sung(123, 0, 8, {"B": "C3", "T": "E4", "A": "C5", "S": "G5"}, "ff+1", "aah", expr=cresc(4.0, 0.8, 1.0))
    glk.add("E6", s.at(123), 2.0, vel(glk, "f", "E6"), "hit")
    end = s.at(126) - s.at(124) - 0.1                                     # the last chord: two bars (bar 126 is the hall's)
    fin = ex((0, 0.92), (4, 0.9), (end * 0.8, 1.0), (end, 1.0))
    for part, names, mark in ((vn1, ["A5", "D6"], "fff"), (vn2, ["F#5", "A5"], "fff"), (vla, ["A4", "D5"], "fff-1"),
                              (vc, ["D3", "A3"], "fff-1"), (cb, ["D2"], "fff-1"), (fl, ["F#6", "A6"], "ff"),
                              (ob, ["A5", "D6"], "ff"), (cl, ["F#5", "A5"], "ff"), (bn, ["D2", "D3"], "ff"),
                              (tb, ["D3", "A3", "F#4"], "fff-1")):
        chord(part, names, s.at(124), end, mark, expr=fin)
    tu.add("D2", s.at(124), end, vel(tu, "fff-1", "D2"), "marcato", expr=fin)
    for part, tr_, prm in ((tp, 12, {}), (hn, 0, {})):                    # the call, and its last note held
        hold_ = end - 3.0
        ph(part, 124, "A3:2> D4:2> E4:2>", "fff-1", tr=tr_, shape=False, **prm)
        part.add(P("A4") + tr_, s.at(124) + 3.0, hold_, vel(part, "fff", P("A4") + tr_), "marcato",
                 expr=ex((0, 0.92), (hold_ * 0.7, 1.0), (hold_, 1.0)))
    sung(124, 0, 2 * end, {"B": "D3", "T": "D4", "A": "A4", "S": "F#5"}, "fff-1", "aah",
         expr=ex((0, 0.85), (end * 0.6, 1.0), (end, 1.0)))
    chord(glk, ["D6", "A6"], s.at(124), 2.0, "f", "hit")
    glk.add("D7", s.at(125), 2.0, vel(glk, "f", "D7"), "hit")
    for q, names, mark in ((s.at(124), ["D4", "A4"], "f"), (s.at(125), ["D5"], "f"), (s.at(126), ["A4"], "mf")):
        chord(bel, names, q, 1.9, mark, "hit", damp=False)                # harbour bells; the last one into the silence
    # timpani, cymbals, bass drum, harp through the landfall
    for bar, u, name, mark in ((107, 0, "D2", "ff+1"), (107, 4, "D2", "f"), (108, 0, "B2", "f+1"), (109, 0, "B2", "f"),
                               (111, 0, "D2", "ff"), (111, 4, "D2", "f"), (112, 0, "G2", "f+1"),
                               (114, 0, "D2", "ff"), (115, 0, "G2", "f"), (117, 0, "B2", "f"),
                               (119, 0, "D2", "fff"), (119, 4, "D2", "ff"), (120, 0, "B2", "ff")):
        drum(bar, u, name, mark, units=3)
    drum(110, 0, "A2", "f+1", "roll", 7.8, expr=cresc(3.9, 0.45, 1.0))
    drum(113, 0, "A2", "f+1", "roll", 7.8, expr=cresc(3.9, 0.5, 1.0))
    drum(118, 0, "A2", "ff", "roll", 7.8, expr=cresc(3.9, 0.3, 1.0))
    drum(121, 0, "A2", "fff-0.5", "roll", 7.8, expr=cresc(3.9, 0.5, 1.0))
    drum(122, 0, "D2", "f", "roll", 7.8, expr=ex((0, 0.6), (3.9, 0.75)))
    drum(123, 0, "G2", "ff", "roll", 7.8, expr=cresc(3.9, 0.6, 1.0))
    drum(124, 0, "D2", "fff", "roll", 2 * end, expr=ex((0, 1.0), (1.0, 0.7), (end * 0.7, 0.85), (end, 1.0)))
    for bar, v in ((107, 110), (111, 100), (119, 112), (124, 112)):
        hit(cym, 49, s.at(bar), v)
    hit(cym, 51, s.at(118), 106, "swell", 4.0)
    hit(cym, 51, s.at(122), 108, "swell", 8.0)
    for bar, v in ((107, 108), (119, 112), (124, 112)):
        hit(bd, 35, s.at(bar), v)
    big = {107: ["D2", "A2", "D3", "F#3", "A3", "D4", "F#4", "A4"], 108: ["B1", "B2", "F#3", "B3", "D4", "F#4", "A4"],
           109: ["E2", "B2", "E3", "G3", "B3", "E4", "G4"], 110: ["A1", "A2", "E3", "G3", "A3", "D4", "G4"],
           111: ["F#2", "D3", "A3", "D4", "F#4", "A4", "D5"], 112: ["G2", "D3", "G3", "B3", "D4", "F#4", "B4"],
           113: ["A1", "A2", "F#3", "A3", "D4", "F#4", "A4"], 114: ["D2", "A2", "D3", "F#3", "A3", "D4", "F#4"],
           119: ["D2", "A2", "D3", "F#3", "A3", "D4", "F#4", "A4"], 120: ["B1", "B2", "F#3", "B3", "D4", "F#4", "A4"],
           121: ["A1", "A2", "F#3", "A3", "D4", "F#4", "A4"], 122: ["Bb1", "Bb2", "F3", "Bb3", "D4", "F4", "Bb4"],
           123: ["C2", "C3", "G3", "C4", "E4", "G4", "C5"], 124: ["D2", "A2", "D3", "F#3", "A3", "D4", "F#4", "A4"]}
    for bar, strings in big.items():
        roll(strings, s.at(bar), 1.7, "f-1", gap=0.03)
        if bar not in (110, 114, 124):
            roll(strings[2:], s.at(bar) + 2.0, 1.7, "mf", gap=0.03)
    sweep_g = "D4 E4 F#4 G4 A4 B4 C5 D5 E5 F#5 G5 A5 B5 C6 D6 E6".split()     # over D7: the C natural, into G
    for bar, names in ((110, SWEEP), (114, sweep_g)):                     # the harp sweeps up between the phrases
        run(names, s.at(bar) + 2.0, 0.125, 0.7, ("mf", "ff"), until=s.at(bar + 1))
    for bar, five in ((115, ["G2", "D3", "G3", "B3", "D4"]), (116, ["A2", "E3", "A3", "C#4", "E4"]),
                      (117, ["B2", "F#3", "B3", "D4", "F#4"])):
        arp(bar, five, "mf+1")
    run(["G#2", "E3", "B3", "D4"], s.at(118), 0.5, 1.2, "mf+1")
    run(SWEEP, s.at(118) + 2.0, 0.125, 0.7, ("f-1", "ff"), until=s.at(119))
    roll(["D3", "A3", "D4", "F#4", "A4", "D5", "F#5", "A5"], s.at(125), 3.0, "f", gap=0.04)

    # ========================================================================================== H  The Far Shore
    # Out of the ring of the last chord: the opening again. The horn calls; the cello sings the theme's last four
    # bars; a minor plagal close; the solo violin climbs the call and leaves it open on the high A.
    cb.add("D2", s.at(127), 8.0, vel(cb, "p-1", "D2"), "sustain", expr=ex((0, 0.5), (3, 1.0), (8, 0.9)), nv=True)
    pad(cb, 129, "F#2:8 G2:8 A2:8 |", "p-1")
    cb.add("D2", s.at(132), 11.6, vel(cb, "p-1", "D2"), "sustain", expr=ex((0, 0.9), (4, 1.0), (8, 0.8), (11.6, 0.3)),
           nv=True)
    pad(vc, 127, "A2:16 D3:8 D3:8 D3:6 C#3:2s D3:8s D3:8 D3:8 |", "p-1")
    pad(vn1, 127, "A5:24 B5:8s A5:6s G5:2s F#5:8s G5:8s F#5:8s |", "pp-1")
    pad(vn2, 127, "D5:32 D5:6 C#5:2s D5:8s E5:8s D5:8s |", "pp-1")
    pad(vla, 127, "F#4:32 F#4:6 E4:2s F#4:8s | G4+Bb4:8 F#4+A4:8s |", "pp+1")
    run(["A2", "D3", "E3", "A3"], s.at(127), 1.0, 4.9, "mf-1")
    run(["A3", "D4", "E4", "A4"], s.at(128), 1.0, 3.5, "mf-2")
    ph(hn, 127, "A3:2 D4:2s E4:2s A4:10s", "mf", players=1)
    ph(svc, 129, f"{PICK} | {TH_A2}", ("mp+2", "p+2"), pick=3, contour=0.4, vib=1.0)
    for bar, five in ((129, ["F#2", "D3", "A3", "D4", "F#4"]), (130, ["G2", "D3", "B3", "D4", "G4"])):
        arp(bar, five, "mp-1")
    arp(131, ["A2", "F#3", "A3", "D4", "F#4"], "mp-1", last=("G3", "C#4"), until=s.at(132))
    roll(["D2", "A2", "D3", "F#3", "A3", "D4"], s.at(132), 3.8, "mp", gap=0.05)
    roll(["D2", "G3", "Bb3", "E4", "G4"], s.at(133), 3.8, "mp-1", gap=0.06)
    roll(["D3", "A3", "D4", "F#4", "A4", "D5"], s.at(134), 6.0, "mp-1", gap=0.07)
    sung(132, 0, 8, {"B": "D3", "T": "A3", "A": "F#4", "S": "D5"}, "p+1")
    sung(133, 0, 8, {"B": "D3", "T": "Bb3", "A": "G4", "S": "D5"}, "p+1")
    sung(134, 0, 8, {"B": "D3", "T": "A3", "A": "F#4", "S": "D5"}, "p+1", expr=ex((0, 0.85), (1.5, 1.0), (4.0, 0.35)))
    ph(svn, 132, "-:2 A5:2 D6:2s E6:2s |", ("p", "p+2"), vibrato=0.8)
    svn.add("A6", s.at(133), 7.9, vel(svn, "p+1", "A6"), "legato", vibrato=0.7,
            expr=ex((0, 0.85), (2.0, 1.0), (4.0, 0.9), (7.9, 0.25)))
    ph(cel, 134, "-:1 A5:1 D6:1 E6:1 A6:4", "p-1", art="hit")
    chord(bel, ["D4"], s.at(132), 3.0, "p-1", "hit", damp=False)
    drum(134, 0, "D2", "pp", units=6, damp=2.0)

    # ------------------------------------------------------------------------------------------ what the app shows
    for letter, title, b0, b1, role in (("A", "Dawn", 1, 8, "intro"), ("B", "First Light", 9, 16, "theme"),
                                        ("C", "Setting Out", 17, 32, "theme"), ("D", "Under Sail", 33, 64, "dance"),
                                        ("E", "The Storm", 65, 92, "development"),
                                        ("F", "Stillness", 93, 102, "interlude"), ("G", "Landfall", 103, 126, "climax"),
                                        ("H", "The Far Shore", 127, 134, "outro")):
        s.section(letter, title, b0, b1, role)
    ch.write(pcs=False)
    for h in s.harmony:                                       # the app writes a chord's bass after its symbol itself:
        h["chord"] = h["chord"].split("/")[0]                 # "E7/G#" with the bass G# would read "E7/G#/G#"
    for bar, key in ((1, "D major"), (49, "F major"), (57, "A-flat major"), (61, "D minor"), (93, "B-flat major"),
                     (107, "D major")):
        s.key_change(bar, key)

    def stated(bar: int, bars: int, tracks: list[str], form: str, key: str = "D major"):
        s.motifs.append({"bar": bar, "bars": bars, "tracks": tracks, "form": form, "key": key})
    stated(9, 8, ["solo_cello"], "the theme's first half, a solo cello")
    stated(17, 16, ["violins1"], "the whole theme: the violins; flute, oboe and horns join phrase by phrase")
    stated(41, 8, ["flutes", "clarinets"], "the theme as a gigue in 6/8")
    stated(49, 8, ["violins1", "violins2", "oboes", "flutes", "clarinets"], "the gigue a minor third higher", "F major")
    stated(57, 4, ["trumpets", "horns"], "the gigue's head from the brass, a minor third higher again", "A-flat major")
    stated(65, 8, ["trombones", "horns"], "the theme in D minor, at half speed", "D minor")
    stated(95, 4, ["solo_violin"], "the first phrase, two octaves up, over the choir", "B-flat major")
    stated(99, 4, ["solo_cello"], "the second phrase: the cello answers", "B-flat major")
    stated(107, 16, ["violins1", "violins2", "trumpets", "horns"], "the whole theme, by everyone")
    stated(129, 4, ["solo_cello"], "the theme's last four bars: the cello, alone again")
    return s


if __name__ == "__main__":
    print(build().write(HERE))
