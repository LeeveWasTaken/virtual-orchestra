"""Lemon Street: a bright tune for a small band (tenor saxophone, vibraphone, nylon guitar, Rhodes, upright bass,
one drummer with brushes and sticks). The first piece written with the composition kit (music/compose).

    python music/pieces/lemon-street/score.py        (or: python music/vo.py score lemon-street)

Writes events.json (Contract v2) and score.mid next to this file. The form, the key plan and what each instrument
does are in README.md; the music itself is written out below, phrase by phrase, in the kit's phrase notation
(music/compose/phrase.py, which grew out of this score):

    "C4:1 A4:3s G4:1. -:2 F4+A4:2^ |"     pitch(es) : length in eighth notes, then flags
        s  slurred from the note before (saxophone: legato; guitar: hammer-on or pull-off)
        .  short        >  accented        ,  ghosted (soft)        ^  left to ring (vibraphone, guitar)
        -  a rest       |  a bar line (checked: the phrase must stand on a bar line there)
        2/3 is a triplet eighth, 1/2 a sixteenth

Everything is deterministic: no random numbers here, and the kit's humanization is seeded by the track names.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/

from compose import Changes, Score, cresc, dim, ex, straight, swell, swing, taper  # noqa: E402
from core.timemap import MetreMap, TempoMap  # noqa: E402

PIECE_ID, TITLE = "lemon-street", "Lemon Street"

# ---------------------------------------------------------------------------------------------- time
T_INTRO, T_BOSSA, T_SWING, T_LAST, T_END = 72.0, 124.0, 132.0, 126.0, 76.0   # quarter notes per minute
BARS = 99
SWING = 0.64                     # where the off-beat eighth falls inside the beat (0.5 = straight, 0.667 = triplet)


def bar_qn(bar: int) -> float:
    """Quarter notes before a bar: 4/4 throughout, except bar 75, which is 2/4."""
    return 4.0 * (bar - 1) if bar <= 75 else 298.0 + 4.0 * (bar - 76)


def make_maps() -> tuple[TempoMap, MetreMap]:
    metre = MetreMap([(1, 4, 4), (75, 2, 4), (76, 4, 4)])
    tempo = TempoMap.constant(T_INTRO)                                  # the intro is free: guitar and vibraphone
    tempo.stretch(bar_qn(4), bar_qn(4) + 2.0, 1.15)                     # a breath before the held chord
    tempo.fermata(bar_qn(4) + 2.0, 2.0, factor=1.7, pause=0.45)         # the held chord, then air
    tempo.tempo(bar_qn(5), T_BOSSA)                                     # a tempo: the bossa
    tempo.tempo(bar_qn(40), T_BOSSA, ramp=True).tempo(bar_qn(41), T_SWING)   # one bar pushes into the swing
    tempo.tempo(bar_qn(76), T_LAST)                                     # the last head sits back a little
    tempo.tempo(bar_qn(96), T_LAST, ramp=True).tempo(bar_qn(99), T_END)      # ritardando through the tag's end
    tempo.fermata(bar_qn(99), 4.0, factor=1.5, pause=0.0)               # the last chord
    return tempo, metre


swung = swing(SWING)             # the kit's feel: the off-beat eighth is late, sixteenths follow it, triplets stay even


# ---------------------------------------------------------------------------------------------- harmony
OPEN = {6: 40, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64}             # the guitar's open strings (string 1 = high E)

# symbol: (guitar frets on strings 4 3 2 1, Rhodes voicing): this piece's own grips. The guitar grips have no open
# string, so a grip moved up two frets is the same chord a whole tone higher: the last head is in G. The bass needs
# no table: the kit reads the roots and fifths out of the symbols (compose.harmony).
CHORDS = {
    "Fmaj9": ((2, 2, 1, 3), (57, 60, 64, 67)),
    "F69": ((3, 2, 3, 3), (57, 60, 62, 67)),
    "F9": ((1, 2, 1, 3), (57, 60, 63, 67)),
    "Dm9": ((3, 5, 5, 5), (53, 57, 60, 64)),
    "Dm7": ((3, 2, 1, 1), (53, 57, 60, 65)),
    "Gm9": ((3, 3, 3, 5), (53, 57, 58, 62)),
    "Gm7": ((3, 3, 3, 3), (53, 58, 62, 65)),
    "C13": ((2, 3, 3, 5), (52, 57, 58, 62)),
    "C7sus": ((3, 3, 3, 3), (55, 58, 62, 65)),
    "Am7": ((5, 5, 5, 5), (55, 57, 60, 64)),
    "D7b9": ((4, 5, 4, 5), (54, 57, 60, 63)),
    "Bbmaj7": ((3, 2, 3, 1), (57, 60, 62, 65)),
    "Eb9": ((5, 6, 6, 6), (55, 58, 61, 65)),
    "Bbm6": ((5, 6, 6, 6), (55, 58, 61, 65)),
}
UP_A_TONE = {"Gmaj9": "Fmaj9", "G69": "F69", "Em9": "Dm9", "Am9": "Gm9", "D13": "C13", "D7sus": "C7sus",
             "Bm7": "Am7", "E7b9": "D7b9"}
for _g, _f in UP_A_TONE.items():
    _fr, _v = CHORDS[_f]
    CHORDS[_g] = (tuple(x + 2 for x in _fr), tuple(x + 2 for x in _v))

A1 = ["Fmaj9", "Dm9", "Gm9", "C13", "Am7", "D7b9", ("Gm9", "C13"), ("Fmaj9", "C7sus")]
A2 = A1[:7] + [("F69", "F9")]                                 # F9 turns the corner into the bridge
BR = ["Bbmaj7", "Eb9", "Am7", "D7b9", "Gm9", "Bbm6", ("Am7", "Dm7"), ("Gm7", "C13")]
A3 = A1[:7] + ["F69"]
G1 = ["Gmaj9", "Em9", "Am9", "D13", "Bm7", "E7b9", ("Am9", "D13"), ("Gmaj9", "D7sus")]
G2 = G1[:7] + ["G69"]
TAG = [("Am9", "D13"), ("Bm7", "E7b9"), ("Am9", "D13"), ("Bm7", "E7b9"), "Am9", "D13", "Gmaj9", "Gmaj9"]

# the form: (first bar, one entry per bar); two symbols in a tuple share their bar
FORM = ((1, ["Fmaj9", "Dm9", "Gm9", ("C7sus", "C13"), "Fmaj9", "Dm9", "Gm9", "C13"]),
        (9, A1), (17, A2), (25, BR), (33, A3), (41, A1), (49, A2), (57, BR), (65, A3),
        (73, ["F69", ("Am7", "D7b9"), "D7b9"]), (76, G1), (84, G2), (92, TAG))


def grip(sym: str) -> list[tuple[int, int]]:
    return [(st, OPEN[st] + f) for st, f in zip((4, 3, 2, 1), CHORDS[sym][0])]


def grips(sym: str) -> list[tuple[int, dict]]:
    """A grip as the kit's comping wants it: each pitch with the string it is plucked on."""
    return [(pitch, {"string": st}) for st, pitch in grip(sym)]


def keys(sym: str) -> tuple:
    """The Rhodes voicing of a chord."""
    return CHORDS[sym][1]


# ============================================================================================== the piece
def build() -> Score:
    tempo, metre = make_maps()
    s = Score(PIECE_ID, TITLE, tempo, metre, key="F major", length_bars=BARS)
    for b in range(1, BARS + 1):
        assert abs(s.at(b) - bar_qn(b)) < 1e-9, b
    ch = Changes(s)                                           # the chord table: every helper below reads it
    for start, rows in FORM:
        ch.rows(start, rows)
    assert not ch.missing(), ch.missing()

    sax = s.part("sax", "tenor_sax", stem="lead", timing_ms=9, vel_sd=3.0, mono=True)
    vib = s.part("vibes", "vibraphone", stem="vibes", timing_ms=7, vel_sd=3.5,
                 phrase={"ghost": 12, "short": 0.4, "under": 3, "ring": {"art": "hit"}})     # ^ = the bar rings on
    gtr = s.part("guitar", "guitar_classical", stem="chords", timing_ms=6, vel_sd=3.5,
                 phrase={"detach": (1.0, 0.04), "under": 7, "ring": {"ring": True}})         # ^ = the string rings on
    rho = s.part("rhodes", "rhodes", stem="chords", timing_ms=8, vel_sd=3.0)
    bas = s.part("bass", "bass_upright", stem="bass", timing_ms=5, vel_sd=3.0, mono=True)
    brs = s.part("brushes", "drumkit_brushes", stem="drums", timing_ms=4, vel_sd=4.0)
    stk = s.part("sticks", "drumkit", stem="drums", timing_ms=4, vel_sd=4.0)

    # ------------------------------------------------------------------------------------------ writers
    def sax_line(bar: int, text: str, vel, feel=straight, tr: int = 0, vib_amt: float = 0.85, breath: float = 0.0,
                 accent: float = 8.0) -> None:
        """A saxophone phrase from a bar line (the kit's Part.phrase: tongued notes are separated a little,
        slurred ones joined, higher notes a little louder). Long notes swell into a slur and taper at its end, and
        carry a late vibrato."""
        def shape(n, d):
            if d < 1.4 or n.short:
                return None
            return swell(d, a=0.82, peak=1.0, end=0.9) if n.joined else taper(d)

        def each(n, kw):
            if kw["expr"]:
                kw["params"]["vib_delay"] = 0.3                # jazz players save the vibrato for the end of a note
            if n.index == 0 and breath:
                kw["params"]["attack"] = breath                # a breath entry, no tongue

        sax.phrase(text, s.at(bar), vel, feel, tr, accent=accent, contour=0.45, shape=shape, each=each, vib=vib_amt)

    def vib_line(bar: int, text: str, vel, feel=straight, tr: int = 0, mallet: str = "soft", motor: float = 0.0,
                 accent: float = 9.0) -> None:
        """A vibraphone phrase: the pedal follows the notation (sustain), ^ leaves a bar ringing (hit)."""
        prm = {"mallet": mallet}
        if motor:
            prm["motor"] = motor
        vib.phrase(text, s.at(bar), vel, feel, tr, accent=accent, **prm)

    def gtr_line(bar: int, text: str, vel, feel=straight, tr: int = 0) -> None:
        """A guitar melody (the fingering is the instrument's): the top note sings, a note under it is softer."""
        gtr.phrase(text, s.at(bar), vel, feel, tr)

    def gtr_chord(bar: int, pos8: float, held8: float, vel: float, feel=straight, sym: str | None = None,
                  **prm) -> None:
        """One grip plucked by the fingers on strings 4 to 1 (the strings are named, so the grip is the one meant)."""
        at, held = s.grid(s.at(bar), feel).span(pos8, held8)
        for k, (string, pitch) in enumerate(grip(sym or ch.chord(bar, pos8))):
            gtr.add(pitch, at, held, vel, "sustain", voice=k, string=string, **prm)

    def gtr_comp(bar: int, hits, vel: float, feel=straight) -> None:
        """hits: [(eighth, held eighths[, 'next'])]; 'next' plays the coming bar's chord early (an anticipation)."""
        ch.comp(gtr, bar, hits, vel, grips, feel, first=4)

    def rho_chord(bar: int, pos8: float, held8: float, vel: float, feel=straight, sym: str | None = None,
                  drop: int = 0, **prm) -> None:
        at, held = s.grid(s.at(bar), feel).span(pos8, held8)
        for k, p in enumerate(keys(sym or ch.chord(bar, pos8))[drop:]):
            rho.add(p, at, held, vel, "sustain", voice=k, **prm)

    def rho_pad(bar: int, vel: float, **prm) -> None:
        """The bar's chords held for their length."""
        ch.pad(rho, bar, vel, keys, **prm)

    def rho_comp(bar: int, hits, vel: float, feel=straight) -> None:
        ch.comp(rho, bar, hits, vel, keys, feel, first=5)

    def rho_line(bar: int, text: str, vel, feel=straight, tr: int = 0) -> None:
        """A right-hand figure high on the Rhodes, struck firmly enough for the tine to speak (its bell)."""
        rho.phrase(text, s.at(bar), vel, feel, tr, voice=10, pedal=1.2)

    def bass_bossa(bar: int, vel: float, two_feel: bool = False) -> None:
        """Root, fifth and the pick-up into the next root: the bossa line (the kit's Changes.bass: every note in
        the octave from G1, a tone higher in G major). On beat three the fifth, or the root of a chord that begins
        there. Notes are written at full length, so each takes the string over from the one before (the
        instrument's own legato)."""
        if two_feel:
            line = [(0, 4, "1", 0), (4, 3, "1|5", -3), (7, 1, "next", -8)]
        else:
            mid = "1" if (bar % 2 == 0 or len(ch.at(bar)) > 1) else "5"
            line = [(0, 3, "1", 0), (3, 1, mid, -7), (4, 3, "1|5", -2), (7, 1, "next", -8)]
        ch.bass(bas, bar, line, vel, low="G1" if bar < 76 else "A1", art="pizzicato")

    def bass_walk(bar: int, names: str, vel: float, ghost: bool = False) -> None:
        """Four to the bar. ghost: a dead note on the swung off-beat before the next bar (the skip of a walking line)."""
        at = s.at(bar)
        for k, name in enumerate(names.split()):
            end = swung(k + 0.5) if (ghost and k == 3) else float(k + 1)      # quarter notes from the bar line
            bas.add(name, at + k, end - k, vel + (3 if k in (1, 3) else 0), "pizzicato")
            if ghost and k == 3:
                bas.add(name, at + end, 4.0 - end, vel + 6, "ghost")

    def drum(part, bar: int, key: int, hits, vel: float, feel=straight, art: str = "hit", dur: float = 0.05) -> None:
        """hits: eighths of the bar, or (eighth, velocity offset)."""
        part.hits(key, s.at(bar), hits, vel, feel, art=art, dur=dur)

    def brush_bossa(bar: int, lv: float = 0.0, taps: bool = True, clave: bool = False, hats: bool = False,
                    kick: bool = True, hands: int = 8) -> None:
        """Brushes: a sweep on every beat with a tap after it, the feet under it, the clave on the rim when asked.
        hands: the eighth of the bar at which the hands stop (the drummer is changing sticks; the feet go on)."""
        at = s.at(bar)
        for beat in range(hands // 2):
            brs.add(38, at + beat, 0.96, 84 + lv + (4 if beat in (1, 3) else 0), "swish")
        if taps:
            drum(brs, bar, 38, [h for h in [(1, 0), (3, 6), (5, 0), (7, 6)] if h[0] < hands], 41 + lv)
        if clave:
            drum(brs, bar, 37, [p for p in ([0, 3, 6] if bar % 2 else [2, 5]) if p < hands], 60 + lv)
        if hats:
            drum(brs, bar, 42, [h for h in [(0, 5), (1, 0), (2, 0), (3, 0), (4, 5), (5, 0), (6, 0), (7, 0)] if h[0] < hands],
                 30 + lv)
        drum(brs, bar, 44, [2, 6], 35 + lv)
        if kick:
            drum(brs, bar, 36, [(0, 4), (3, -6), (4, 2), (7, -6)], 44 + lv)

    COMP = [[(3, 38)], [(7, 42)], [(3, 34), (5, 40)], [(1, 34), (7, 46)]]          # the left hand, bar by bar

    def stick_swing(bar: int, lv: float = 0.0, crash: bool = False, bombs=()) -> None:
        """Sticks: the ride's ding, ding-a-ding, the hat on two and four, a feathered kick, the snare talking back."""
        drum(stk, bar, 51, [(0, 0), (2, 8), (3, -12), (4, 0), (6, 8), (7, -12)], 96 + lv * 0.5, swung)
        drum(stk, bar, 44, [2, 6], 78 + lv * 0.5, swung)
        drum(stk, bar, 36, [0, 2, 4, 6], 26, swung)
        for pos, v in COMP[bar % 4]:
            drum(stk, bar, 38, [pos], v + lv, swung)
        for pos in bombs:
            drum(stk, bar, 36, [pos], 60 + lv, swung)
        if crash:
            drum(stk, bar, 49, [0], 98 + lv * 0.5, swung)
            drum(stk, bar, 36, [0], 64 + lv, swung)

    def stick_bossa(bar: int, crash: bool = False, open_hat: bool = False) -> None:
        """The last head: the bossa again, with sticks. Closed hat in eighths, the clave on the rim, a firm kick."""
        drum(stk, bar, 42, [(0, 5), (1, -14), (2, 0), (3, -14), (4, 5), (5, -14), (6, 0)], 84)
        drum(stk, bar, 46 if open_hat else 42, [7], 72 if open_hat else 78)
        drum(stk, bar, 37, [0, 3, 6] if bar % 2 == 0 else [2, 5], 96)
        drum(stk, bar, 36, [(0, 6), (3, -14), (4, 2), (7, -14)], 60)
        if crash:
            drum(stk, bar, 49, [0], 100)

    # ------------------------------------------------------------------------------------------ the tune
    HEAD_1 = ("-:1 C4:1 A4:3 G4:1s E4:1s D4:5s "              # the lemon motif: up a sixth, down by step
              "-:1 F4:1 A4:1s C5:4s "
              "Bb4:1 A4:2s G4:1s E4:6s "
              "-:1 C4:1 E4:1s | "
              "G4:3 E4:1s C5:2 A4:1s F#4:4s "
              "A4:1 C5:2s Bb4:1s A4:3s "
              "G4:1 F4:1s E4:2s D4:1 A4:6 "                   # open: it ends on the third
              "-:3 |")
    HEAD_2 = ("-:1 C4:1 A4:3 G4:1s E4:1s D4:5s "
              "-:1 F4:1 A4:1s C5:4s "
              "D5:1 C5:2s A4:1s G4:6s "                       # the answer climbs instead
              "-:1 E4:1 F4:1s | "
              "G4:3 E4:1s C5:2 A4:1s F#4:4s "
              "A4:1 C5:2s Bb4:1s A4:3s "
              "G4:1 F4:1s E4:2s D4:1 F4:6 "                   # closed: home
              "-:3 |")
    HEAD_3 = ("-:1 C4:1 A4:2 C5:1s G4:1s E4:1s D4:5s "
              "-:1 F4:1 A4:1s C5:4s "
              "D5:1 C5:2s A4:1s G4:4s -:2 "
              "E4:1 F4:1s F#4:1s | "
              "G4:3 E4:1s C5:2 A4:1s F#4:4s "
              "A4:1 C5:2s Bb4:1s A4:3s "
              "G4:1 F4:1s E4:2s D4:1 F4:9 |")                 # held over the bar that pushes into the swing
    # the last head, written in F and played a tone higher: harder tongue, accents on the syncopations
    LAST_1 = ("-:1 C4:1 A4:3> G4:1 E4:1s D4:5> "
              "-:1 F4:1 A4:1s C5:4> "
              "Bb4:1 A4:2s G4:1s E4:6> "
              "-:1 C4:1 E4:1s | "
              "G4:3> E4:1 C5:2> A4:1 F#4:4> "
              "A4:1 C5:2> Bb4:1s A4:3s "
              "G4:1 F4:1s E4:2s D4:1 A4:6> "
              "-:3 |")
    LAST_2 = ("-:1 C4:1 A4:2> C5:1 G4:1s E4:1s D4:5> "
              "-:1 F4:1 A4:1s C5:4> "
              "D5:1> C5:2s A4:1s G4:4 -:2 "
              "E4:1 F4:1s F#4:1s | "
              "G4:3> E4:1 C5:2> A4:1 F#4:4> "
              "A4:1 C5:2> D5:1> A4:3s "                       # the top of the piece: E5 in G
              "G4:1 F4:1s E4:2s D4:1 F4:6> "
              "-:3 |")

    # ========================================================================================== A  Intro (1-4)
    # The guitar alone, freely: one grip to a bar, spread upwards and back and left to ring.
    for bar, strings in ((1, [(6, 1), (4, 2), (3, 2), (2, 1), (1, 3), (2, 1), (3, 2), (4, 2)]),          # Fmaj9
                         (2, [(5, 5), (4, 3), (3, 5), (2, 5), (1, 5), (2, 5), (3, 5), (4, 3)]),          # Dm9
                         (3, [(6, 3), (4, 3), (3, 3), (2, 3), (1, 5), (2, 3), (3, 3), (4, 3)]),          # Gm9
                         (4, [(5, 3), (4, 3), (3, 3), (2, 3)])):                                         # C7sus
        for k, (string, fret) in enumerate(strings):
            gtr.add(OPEN[string] + fret, s.at(bar) + k / 2.0, 0.5, 64 + (5 if k in (0, 4) else 0) - (3 if k > 4 else 0),
                    "sustain", voice=k, string=string, ring=True)
    for k, (string, fret) in enumerate([(5, 3), (4, 2), (3, 3), (2, 3), (1, 5)]):                        # C13, held
        gtr.add(OPEN[string] + fret, s.at(4, 2), 2.0, 68, "sustain", voice=k, string=string, ring=True,
                strum="down", strum_ms=42)
    vib_line(2, "-:4 A5:1^ G5:1^ E5:2^ | -:4 D5:1^ F5:1^ A5:2^ | -:2 Bb4:1^ D5:1^ A5:4^ |", (54, 62), motor=3.5)

    # ========================================================================================== B  Vamp (5-8)
    for bar in range(5, 9):
        gtr_comp(bar, [(0, 1.7), (3, 1.7), (6, 1.5)] if bar % 2 else [(2, 1.7), (5, 1.7)], 55)
        bass_bossa(bar, 62)
        brush_bossa(bar, lv=-2, taps=bar > 5)
    rho_pad(7, 58)
    rho_pad(8, 60)

    # ========================================================================================== C D F  the heads
    def head(start: int, melody: str, sax_vel, gtr_vel: float, rho_vel: float, bass_vel: float, lv: float,
             clave: bool, hats: bool, last_hands: int = 8) -> None:
        sax_line(start, melody, sax_vel, breath=0.05 if start == 9 else 0.0)
        for bar in range(start, start + 8):
            gtr_comp(bar, [(0, 1.7), (3, 1.7), (6, 1.5)] if bar % 2 else [(2, 1.7), (5, 1.7)], gtr_vel)
            rho_pad(bar, rho_vel)
            bass_bossa(bar, bass_vel)
            brush_bossa(bar, lv=lv, clave=clave, hats=hats, hands=last_hands if bar == start + 7 else 8)

    head(9, HEAD_1, 66, 54, 62, 64, 0, clave=False, hats=False)
    rho_line(12, "-:2 E5+A5:2 D5+G5:2 -:2 |", 66)             # the Rhodes answers where the melody waits
    rho_line(16, "-:5 C6:1 A5:1 G5:1 |", 64)

    head(17, HEAD_2, 70, 56, 66, 66, 2, clave=True, hats=False)
    vib_line(18, "-:1 A5:1 F5:1 E5:1 -:4 |", 62)              # now the vibraphone answers
    vib_line(20, "-:1 D5:1 E5:1 G5:1 A5:2 -:2 |", 64)
    vib_line(24, "-:2 C5:1 D5:1 F5:1 G5:1 Eb5:2 |", (62, 68))  # E-flat: the F9 that opens the door to B-flat
    drum(brs, 24, 45, [(6, 0), (7, 6)], 56)                   # two taps on a tom into the bridge

    # ========================================================================================== E  Bridge (25-32)
    # Thinner and softer: the guitar sings, the Rhodes turns its tremolo on, the vibraphone hangs single bars above.
    gtr_line(25, "F4+D5:3 C5:1 A4:2 F4:2 | "                  # Bbmaj7
                 "Bb3+G4:4 F4:1 G4:1 Bb4:1 Db5:1 | "          # Eb9
                 "E4+C5:3 A4:1 G4:2 E4:2 | "                  # Am7
                 "C4+F#4:4 A4:1 C5:1 Eb5:2 | "                # D7b9
                 "Bb4+D5:3 Bb4:1 A4:2 G4:2 | "                # Gm9
                 "Db4+F4:3 G4:1 Bb4:2 Db5:2 | "               # Bbm6
                 "E4+C5:3 A4:1 F4:2 D4:2 | "                  # Am7 Dm7
                 "D4+F4:2 G4:1 Bb4:1 A4:4 |", (76, 82))       # Gm7 C13
    vib_line(25, "-:4 A5:4^ | -:2 G5:6^ | -:4 E5:4^ | -:2 F#5:6^ | -:4 F5:4^ | -:2 G5:6^ | -:2 E5:4^ F5:2^ | "
                 "-:2 D5:2^ E5:2^ A5:2^ |", (52, 60), motor=4.0)
    sax_line(29, "Bb3:16 | C4:4 D4:4s | F4:4s E4:4s |", (48, 64), breath=0.12, vib_amt=0.6)   # a long line under it
    for bar in range(25, 33):
        rho_pad(bar, 60, tremolo=True)
        bass_bossa(bar, 56, two_feel=True)
        brush_bossa(bar, lv=-4, taps=False, kick=bar % 2 == 1)
    drum(brs, 32, 38, [(4, 0), (5, 3), (6, 6), (7, 10)], 44)  # taps that grow into the last A

    head(33, HEAD_3, 78, 60, 70, 70, 5, clave=True, hats=True, last_hands=3)
    vib_line(33, HEAD_3, 58)                                  # tenor and vibraphone in unison
    drum(brs, 40, 36, [(5, 0), (6, 6), (7, 12)], 48)          # bar 40: the brushes go down after the second beat, the
    #                                                           kick alone leans into the new tempo, the sticks come up

    # ========================================================================================== G  Vibraphone solo (41-56)
    # Swing: sticks on the ride, the bass walks, the guitar comps lightly, the Rhodes rests.
    vib_line(41, "-:2 A4:1 C5:1 E5:2> D5:1 C5:1 | "           # Fmaj9
                 "A4:3 -:1 F4:1 A4:1 C5:1 E5:1 | "            # Dm9
                 "D5:2> Bb4:1 A4:1 G4:2 F4:1 D4:1 | "         # Gm9
                 "E4:4 -:4 | "                                # C13
                 "-:1 E5:1 G5:1> E5:1 C5:1 A4:1 G4:1 E4:1 | "  # Am7
                 "F#4:1 A4:1 C5:1 Eb5:1> D5:2 C5:1 Bb4:1 | "  # D7b9
                 "A4:3 G4:1 E4:1 G4:1 Bb4:1 D5:1 | "          # Gm9 C13
                 "C5:4 -:4 |", (78, 82), swung, mallet="hard")  # Fmaj9 C7sus
    vib_line(49, "-:1 C5:1 E5:1 G5:1 A5:2> G5:1 E5:1 | "      # Fmaj9
                 "F5:2 E5:1 D5:1 C5:1 A4:1 C5:1 D5:1 | "      # Dm9
                 "F5:1> D5:1 Bb4:1 A4:1 G4:1 Bb4:1 D5:1 F5:1 | "   # Gm9
                 "E5:2> -:1 E5:1 D5:1 Bb4:1 G4:1 E4:1 | "     # C13
                 "C5+E5:3> C5+E5:1 -:1 A4+C5:1 -:1 G4+C5:1 | "     # Am7: two mallets, a riff
                 "F#4+C5:3> F#4+C5:1 -:1 A4+Eb5:1 -:1 C5+F#5:1 | "  # D7b9: tritones
                 "Bb4+D5:2 A4:1 G4:1 E4:1 G4:1 Bb4:1 D5:1 | "  # Gm9 C13
                 "C5:1 A4:1 F4:3 -:3 |", (84, 90), swung, mallet="hard")   # Fmaj9 F9
    WALK = {41: "F2 A2 C3 C#3", 42: "D3 C3 A2 Ab2", 43: "G2 Bb2 D3 Db3", 44: "C3 Bb2 G2 Ab2",
            45: "A2 G2 E2 Eb2", 46: "D2 F#2 A2 Ab2", 47: "G2 Bb2 C3 E2", 48: "F2 A2 C2 E2",
            49: "F2 G2 A2 C3", 50: "D2 F2 A2 Ab2", 51: "G2 F2 D2 Db2", 52: "C2 E2 G2 Bb2",
            53: "A2 C3 E3 Eb3", 54: "D3 C3 A2 Ab2", 55: "G2 D2 C2 E2", 56: "F2 A2 C3 B2",
            57: "Bb2 D3 F3 E3", 58: "Eb3 Db3 C3 Bb2", 59: "A2 C3 E3 Eb3", 60: "D3 C3 A2 F#2",
            61: "G2 Bb2 D3 B2", 62: "Bb2 Db3 F2 Ab2", 63: "A2 E2 D2 F2", 64: "G2 Bb2 C3 E2",
            65: "F2 A2 C3 Eb3", 66: "D3 C3 A2 Ab2", 67: "G2 Bb2 D3 F3", 68: "E3 D3 C3 Bb2",
            69: "A2 B2 C3 E3", 70: "D3 A2 F#2 Ab2", 71: "G2 Bb2 C3 E3", 72: "F3 E3 D3 C3"}
    SWING_GTR = [[(0, 1.0), (3, 2.0)], [(2, 1.0), (5, 1.0)], [(3, 2.0), (7, 0.9, "next")], [(4, 1.0), (7, 0.9, "next")]]
    for bar in range(41, 57):
        bass_walk(bar, WALK[bar], 76 if bar < 49 else 79, ghost=bar in (44, 48, 52, 56))
        gtr_comp(bar, SWING_GTR[(bar - 41) % 4], 57, swung)
        stick_swing(bar, lv=0 if bar < 49 else 3, crash=bar == 41, bombs=(7,) if bar in (48, 56) else ())

    # ========================================================================================== H  Saxophone solo (57-72)
    # The bridge's changes, then the A's: it starts where the vibraphone left the room and builds to the break.
    sax_line(56, "-:6 F4:1 A4:1s |", 74, swung)
    sax_line(57, "D5:3 C5:1s A4:1 F4:1s D4:1s F4:1s | "       # Bbmaj7
                 "G4:2 F4:1 G4:1s Bb4:1s Db5:1s C5:1s Bb4:1s | "   # Eb9
                 "A4:3 -:2 E4:1 G4:1s A4:1s | "               # Am7 (a breath)
                 "C5:1 Bb4:1s A4:1s F#4:1s Eb4:1s D4:1s C4:1s A3:1s | "   # D7b9: down the scale
                 "Bb3:3 -:2 D4:1 F4:1s A4:1s | "              # Gm9 (and another)
                 "Bb4:1 Db5:1s C5:1s Bb4:1s G4:2 F4:1 G4:1s | "    # Bbm6
                 "A4:1 C5:1s E5:2s D5:1 C5:1s A4:1s F4:1s | "  # Am7 Dm7
                 "G4:1 Bb4:1s D5:2s C5:1 A4:2s -:1 |", (76, 84), swung)   # Gm7 C13
    sax_line(65, "F4:1. -:1 A4:1 C5:1s E5:2> D5:1 C5:1s | "   # Fmaj9
                 "D5:2> A4:1 F4:1s D4:2s -:2 | "              # Dm9
                 "D5:1> Bb4:1s G4:1s D5:1> Bb4:1s G4:1s D5:1> Bb4:1s | "   # Gm9: three against four
                 "E5:1> D5:1s Bb4:1s E5:1> D5:1s Bb4:1s A4:1 -:1 | "   # C13: and once more, a step higher
                 "C5:2> A4:1 G4:1s E4:1s G4:1s A4:1s C5:1s | "  # Am7
                 "Eb5:2> D5:1 C5:1s A4:1s F#4:1s A4:1s C5:1s | "   # D7b9
                 "D5:2> Bb4:1 G4:1s E5:3> D5:1s | "           # Gm9 C13
                 "C5:2 A4:1 F4:1s D4:2s -:2 |", (86, 94), swung, accent=6)   # F69: a breath before the break
    SWING_RHO = [[(3, 2.5), (7, 1.5, "next")], [(2, 0.9), (5, 1.2)], [(0, 2.6), (5, 0.9)], [(3, 1.2), (6, 1.5)]]
    for bar in range(57, 73):
        late = bar >= 65
        bass_walk(bar, WALK[bar], 80 if not late else 84, ghost=bar in (60, 64, 68))
        rho_comp(bar, SWING_RHO[(bar - 57) % 4], 78 + 0.7 * (bar - 57), swung)
        if late:                                              # the guitar joins: four to the bar, leaning on two and four
            for pos in (0, 2, 4, 6):
                gtr_chord(bar, pos, 0.9, 58 + (6 if pos in (2, 6) else 0), swung)
        stick_swing(bar, lv=4 if not late else 8, crash=bar in (57, 65), bombs=(3,) if bar % 4 == 3 else ())
    # bar 72: the snare rolls the solo into the break (triplets, growing)
    for k in range(6):
        stk.add(38, s.at(72) + 2.0 + k / 3.0, 0.05, 50 + 6 * k, "hit")

    # ========================================================================================== I  Break (73-75)
    # Stop time: two hits and the saxophone alone, then D7 and a bar of two beats that lifts everything a tone.
    sax_line(73, "-:1 C4:1 D4:1s F4:1s A4:1s C5:1s D5:1s C5:1s | "
                 "A4:1 G4:1s E4:1s C4:1s D4:1 F#4:1s A4:1s C5:1s |", (96, 100), swung)
    sax.add("D5", s.at(75), 1.9, 102, "marcato", expr=cresc(1.9, 0.8, 1.0), vib=1.0, vib_delay=0.25)
    for bar, pos, held, sym in ((73, 0, 1.4, "F69"), (74, 0, 1.4, "Am7"), (74, 4, 3.6, "D7b9"), (75, 0, 1.8, "D7b9"),
                                (75, 2, 1.8, "D7b9")):
        gtr_chord(bar, pos, held, 84 + (4 if bar == 75 else 0), sym=sym, strum="down", strum_ms=9)
    rho_chord(73, 0, 1.4, 92)
    rho_chord(74, 0, 1.4, 92)
    rho_chord(74, 4, 7.6, 88)                      # D7b9 held through the two-beat bar
    vib_line(73, "A4+D5+G5:2. -:6 | G4+C5+E5:2. -:2 F#4+C5+Eb5:4 |", 88, mallet="hard")
    vib_line(75, "F#4:1/2 A4:1/2 C5:1/2 Eb5:1/2 F#5:1/2 A5:1/2 C6:1/2 Eb6:1/2", (72, 90), mallet="hard")
    bas.add("F2", s.at(73), 1.0, 96, "pizzicato")
    bas.add("A2", s.at(74), 1.0, 94, "pizzicato")
    bas.add("D2", s.at(74, 2), 2.0, 94, "pizzicato")
    bas.add("D2", s.at(75), 1.0, 92, "pizzicato")
    bas.add("D2", s.at(75, 1), 1.0, 96, "pizzicato")
    for bar, crash in ((73, 49), (74, 57)):                   # kick and a choked cymbal with each hit
        stk.add(36, s.at(bar), 0.05, 84, "hit")
        stk.add(38, s.at(bar), 0.05, 74, "hit")
        stk.add(crash, s.at(bar), 1.2, 100, "choke")
        drum(stk, bar, 44, [2, 6], 84, swung)                 # the foot keeps the time through the silence
    stk.add(36, s.at(74, 2), 0.05, 80, "hit")
    stk.add(38, s.at(74, 2), 0.05, 70, "hit")
    for k, key in enumerate((38, 38, 50, 50, 47, 47, 43, 41)):   # down the toms in sixteenths
        stk.add(key, s.at(75) + k / 4.0, 0.05, 56 + 4 * k, "hit")

    # ========================================================================================== J  Last head, in G (76-91)
    for start, melody, v in ((76, LAST_1, 93), (84, LAST_2, (94, 98))):
        sax_line(start, melody, v, tr=2, vib_amt=1.0, accent=5)
        vib_line(start, melody, 90, tr=14, mallet="hard")     # the vibraphone an octave above the tenor
    for bar in range(76, 92):
        gtr_comp(bar, [(0, 1.7), (3, 1.7), (6, 1.5)] if bar % 2 == 0 else [(2, 1.7), (5, 1.7)], 80)
        rho_pad(bar, 90)
        bass_bossa(bar, 86)
        stick_bossa(bar, crash=bar in (76, 84), open_hat=bar % 4 == 3)
    drum(stk, 83, 47, [6], 70)
    drum(stk, 83, 43, [7], 76)

    # ========================================================================================== K  Tag (92-99)
    # The turnaround three times, softer each time; the drummer puts the sticks down in bar 92 (feet only) and
    # comes back with the brushes; a ritardando from bar 96 and one last chord left to ring.
    sax_line(92, "-:2 A4:1 G4:1s F#4:2s E4:1 F#4:5s "
                 "-:1 E4:1 G#4:1s B4:1s | "
                 "C5:2 A4:1s G4:1s F#4:2s E4:1 D4:5s "
                 "-:4 |", (82, 66))
    sax_line(96, "-:2 A4:2 G4:2s F#4:2s | E4:4 D4:2s E4:2s | G4:6 -:2 |", (62, 50), vib_amt=0.7)
    sax.add("A4", s.at(99), 3.6, 42, "sustain", expr=dim(3.6, 1.0, 0.3, hold=0.25), vib=0.6, vib_delay=0.5,
            attack=0.12)
    stk.add(59, s.at(92), 0.05, 84, "hit")                    # the ride, crashed once and left alone
    stk.add(36, s.at(92), 0.05, 56, "hit")
    drum(brs, 92, 44, [2, 6], 38)
    drum(brs, 92, 36, [(0, 0), (4, -4)], 42)
    for bar in range(92, 96):
        gtr_comp(bar, [(0, 1.7), (3, 1.7), (6, 1.5)] if bar % 2 == 0 else [(2, 1.7), (5, 1.7)], 60 - 2 * (bar - 92))
        rho_pad(bar, 64 - (bar - 92), tremolo=bar >= 94)
        bass_bossa(bar, 70 - 3 * (bar - 92))
        if bar > 92:
            brush_bossa(bar, lv=-(bar - 93) * 2, clave=bar == 93)
    vib_line(95, "-:4 D5:1 F5:1 G#5:1 B5:1 | C6:8^ | B5:4^ F#5:4^ | -:2 D5:2^ B4:2^ G4:2^ |", (60, 46), motor=3.5)
    for bar in range(96, 99):                                 # slower and thinner: broken chords, half notes
        for k, (string, pitch) in enumerate(grip(ch.chord(bar))):
            gtr.add(pitch, s.at(bar) + k, 1.0, 50 - 3 * (bar - 96), "sustain", voice=k, string=string, ring=True)
        rho_pad(bar, 58 - 2 * (bar - 96), tremolo=True)
        bass_bossa(bar, 58 - 3 * (bar - 96), two_feel=True)
        brush_bossa(bar, lv=-6 - 3 * (bar - 96), taps=False, kick=False)
    # the last chord: G major with its ninth, everything ringing
    last = s.at(99)
    for k, (string, fret) in enumerate([(6, 3), (4, 4), (3, 4), (2, 3), (1, 5)]):
        gtr.add(OPEN[string] + fret, last, 4.0, 50, "sustain", voice=k, string=string, ring=True, strum="down",
                strum_ms=48)
    for k, p in enumerate((43, 59, 62, 66, 69)):
        rho.add(p, last, 7.0, 58, "sustain", voice=k, tremolo=True)
    vib_line(99, "G4:1^ B4:1^ D5:1^ F#5:1^ A5:4^", (54, 48), motor=3.5)
    bas.add("G1", last, 4.0, 60, "sustain", expr=ex((0, 0.75), (0.8, 1.0), (4.0, 0.3)))   # the bow, once
    brs.add(65, last, 0.05, 72, "hit")                        # a brush on the ride with rivets
    brs.add(38, last + 0.5, 2.5, 62, "swish", expr=dim(2.5, 0.9, 0.2, hold=0.0))

    # ------------------------------------------------------------------------------------------ what the app shows
    for letter, title, b0, b1, role in (("A", "Intro", 1, 4, "intro"), ("B", "Vamp", 5, 8, "vamp"),
                                        ("C", "Head A1", 9, 16, "head"), ("D", "Head A2", 17, 24, "head"),
                                        ("E", "Bridge", 25, 32, "bridge"), ("F", "Head A3", 33, 40, "head"),
                                        ("G", "Vibraphone solo", 41, 56, "solo"),
                                        ("H", "Saxophone solo", 57, 72, "solo"), ("I", "Break", 73, 75, "break"),
                                        ("J", "Last head in G", 76, 91, "climax"), ("K", "Tag", 92, 99, "outro")):
        s.section(letter, title, b0, b1, role)
    ch.write(pcs=False)                                       # every chord into the events' harmony
    s.key_change(1, "F major")
    s.key_change(76, "G major")
    s.motif(9, ["sax"], "the lemon motif (a sixth up, then down by step), the head's first A")
    s.motif(17, ["sax", "vibes"], "the head again; the vibraphone answers")
    s.motif(33, ["sax", "vibes"], "the head, tenor and vibraphone in unison")
    s.motif(76, ["sax", "vibes"], "the last head, a tone higher, the vibraphone an octave above", key="G major")
    s.motif(92, ["sax"], "the tag: the head's last cell, three times", key="G major")
    return s


if __name__ == "__main__":
    print(build().write(HERE))
