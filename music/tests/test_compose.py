"""Tests for the composition kit (music/compose) and the piece format v2 validator (core.schema). Exits 1 on failure.

    python music/tests/test_compose.py        (or: python music/vo.py test engine)
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import traceback
from fractions import Fraction
from pathlib import Path

MUSIC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MUSIC))

from compose import BOSSA, Changes, Grid, Score, chord, ex, held, lay, level, swing, voicing, voicings  # noqa: E402
from compose.checks import Check  # noqa: E402
from core.events import load_events  # noqa: E402
from core.schema import load_schema, validate  # noqa: E402
from core.timemap import MetreMap, TempoMap  # noqa: E402

results: list[tuple[str, bool, str]] = []


def test(fn):
    try:
        fn()
        results.append((fn.__name__, True, ""))
        print(f"  ok   {fn.__name__}")
    except Exception as e:  # noqa: BLE001
        results.append((fn.__name__, False, f"{type(e).__name__}: {e}"))
        print(f"  FAIL {fn.__name__}: {type(e).__name__}: {e}")
        traceback.print_exc(limit=3)
    return fn


def close(a, b, tol=1e-9):
    assert abs(a - b) <= tol, f"{a} != {b} (tol {tol})"


def sketch() -> Score:
    """8 bars of 3/4 at 66, a fermata on the downbeat of bar 4, a ritardando into bar 8."""
    tempo = TempoMap.constant(66).fermata(9.0, 3.0, factor=2.0, pause=0.3)
    tempo.tempo(18.0, 66, ramp=True).tempo(21.0, 44)
    s = Score("sketch", "Sketch", tempo, MetreMap.common(3, 4), key="C minor", length_bars=8)
    vc = s.part("cellos", "cellos", stem="low", timing_ms=0, vel_sd=0)
    vc.line([("C3", 3), ("Eb3", 1.5), ("D3", 1.5), ("C3", 3), ("G2", 3)], at=s.at(1), vel=60)
    hn = s.part("horns", "horns", stem="low", timing_ms=0, vel_sd=0)
    hn.chord(["C3", "G3"], at=s.at(4), dur=3.0, vel=70, expr=ex((0, 0.6), (3, 1.0)))
    bell = s.part("church_bell", "church_bell", stem="synth", timing_ms=0, vel_sd=0)
    bell.add("C3", s.at(8), 3.0, 80, "hit")
    s.section("A", "Sketch", 1, 8, role="intro")
    s.chord(1, 0, 3, "Cm", bass="C2")
    s.chord(4, 0, 3, "C5", bass="C2")
    s.key_change(1, "C minor")
    return s


@test
def bars_and_positions():
    s = sketch()
    assert s.at(1) == 0.0 and s.at(4) == 9.0 and s.at(4, 1) == 10.0 and s.at(8, 2) == 23.0
    close(s.length_qn(), 24.0)


@test
def fermata_and_ritardando_reach_the_events():
    s = sketch()
    ev = {(e.track, round(e.pitch)): e for e in s.events()}
    q = 60 / 66
    hn = ev[("horns", 55)]                                  # G3 on the fermata
    close(hn.start, 9 * q, 1e-6)
    close(hn.duration, 6 * q, 1e-6)                         # held twice as long
    close(hn.expr[-1][0], 6 * q, 1e-4)                      # the swell follows the fermata
    bell = ev[("church_bell", 48)]
    assert bell.start > 21 * q + 0.3 + 3 * q, "the ritardando and the fermata delay the last bar"


@test
def slurred_line_stays_joined():
    s = sketch()
    vc = sorted([e for e in s.events() if e.track == "cellos"], key=lambda e: e.start)
    for a, b in zip(vc, vc[1:]):
        close(a.end, b.start, 1e-6)
    assert [e.articulation for e in vc] == ["sustain", "legato", "legato", "legato", "legato"]


@test
def playable():
    rep = sketch().check()
    assert rep["ok"], rep["problems"]
    assert rep["notes"] == 8 and rep["tracks"] == 3


@test
def write_is_deterministic_and_carries_contract_v2_meta():
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        sketch().write(a)
        sketch().write(b)
        ea, eb = (Path(d) / "events.json" for d in (a, b))
        assert ea.read_bytes() == eb.read_bytes(), "same code, same events"
        assert (Path(a) / "score.mid").read_bytes() == (Path(b) / "score.mid").read_bytes()
        meta = json.loads(ea.read_text(encoding="utf-8"))["meta"]
        assert meta["format"] == "contract-v2" and meta["length_qn"] == 24.0 and meta["bars"] == 8
        assert TempoMap.from_dict(meta["tempo_map"]).seconds(24.0) > 0
        assert meta["metre"]["changes"] == [[1, 3, 4]]
        assert len(meta["timeline"]["bars"]["t"]) == 8 and meta["timeline"]["bars"]["sig"][0] == "3/4"
        sec = meta["sections"][0]
        assert sec["start_s"] == 0.0 and abs(sec["end_s"] - meta["length_seconds"]) < 1e-6
        assert meta["harmony"][1]["start_s"] > meta["harmony"][0]["end_s"], "chords placed through the tempo map"


@test
def schema_validator_catches_errors():
    sch = load_schema("piece-v2")
    assert validate({"format": 2}, sch), "a document missing everything must fail"
    bad = {"format": 3}
    assert any("expected 2" in e for e in validate(bad, sch))
    tiny = {"type": "object", "required": ["a"], "additionalProperties": False,
            "properties": {"a": {"type": "array", "items": {"type": "number"}}, "b": {"anyOf": [{"type": "null"}, {"type": "string"}]}}}
    assert validate({"a": [1, 2.5]}, tiny) == []
    assert validate({"a": [1, "x"]}, tiny) == ["$.a[1]: expected number, got str"]
    assert validate({"a": [], "c": 1}, tiny) == ["$: unexpected property 'c'"]
    assert validate({"a": [], "b": None}, tiny) == [] and validate({"a": [], "b": 3}, tiny) == ["$.b: matches none of anyOf"]


@test
def exported_v2_piece_is_valid():
    """Every exported piece.v2.json against the schema; bars rise, note ids are their places."""
    found = sorted((MUSIC.parent / "app" / "public" / "data").glob("*/piece.v2.json"))
    if not found:
        print("       (no exported piece.v2.json yet: skipped)")
        return
    sch = load_schema("piece-v2")
    for p in found:
        doc = json.loads(p.read_text(encoding="utf-8"))
        errs = validate(doc, sch)
        assert not errs, (p.parent.name, errs[:5])
        for u in doc["units"]:
            bars = u["timeline"]["bars"]["t"]
            assert bars and all(a < b for a, b in zip(bars, bars[1:])), p.parent.name
            assert u["notes"]["id"] == list(range(len(u["notes"]["start"]))), p.parent.name
        assert all(t["visual"] for t in doc["tracks"]), p.parent.name


# ============================================================================================ the phrase notation
def raises(fn, *needles):
    try:
        fn()
    except ValueError as e:
        for n in needles:
            assert n in str(e), f"{n!r} not in the message: {e}"
        return
    raise AssertionError("no ValueError")


@test
def phrase_notation_reads_pitches_lengths_and_flags():
    ph = lay("C4:1 A4:3s G4:1. -:1 F4+A4:2^ | 38:1, 36:2> Bb3:2/3 Bb3:2/3 Bb3:2/3 -:3 |", 8.0, MetreMap.common(4, 4))
    assert [n.pitches for n in ph] == [[60], [69], [67], [65, 69], [38], [36], [58], [58], [58]]
    assert [n.flags for n in ph] == ["", "s", ".", "^", ",", ">", "", "", ""]
    want = [0, 0.5, 2.0, 3.0, 4.0, 4.5, 5.5, 5.5 + 1 / 3, 5.5 + 2 / 3]          # quarter notes: a 1 is an eighth
    for n, q in zip(ph, want):
        close(n.q0, 8.0 + q, 1e-12)
    close(ph[1].length, 1.5)
    close(ph[6].length, 1 / 3, 1e-12)
    assert ph[0].joined and not ph[1].joined, "C4 goes on into the slurred A4; a rest follows nothing"
    assert (ph[1].slur, ph[2].short, ph[3].ring, ph[4].ghost, ph[5].accent) == (True,) * 5
    assert ph.length == Fraction(16) and ph.end == 16.0 and ph.start == 8.0
    assert ph[1].pos == Fraction(1) and ph[1].dur == Fraction(3) and ph[1].frac == 1 / 16 and ph[8].index == 8
    assert lay("C4:1 D4:1", 0.0, tr=2)[1].pitches == [64.0], "transposed"
    assert lay("C4:1 D4:3/2", 0.0, unit=1)[1].q1 == 2.5, "unit=1 counts quarters"
    assert len(lay("", 0.0)) == 0


@test
def bar_lines_are_checked_against_the_metre_map():
    metre = MetreMap([(1, 4, 4), (3, 2, 4), (4, 3, 4)])                 # bars at 0, 4, 8 (2/4), 10 (3/4), 13
    lay("C4:8 | D4:4 | E4:6 |", 4.0, metre)                              # bars 2, 3, 4: each as long as its metre
    raises(lambda: lay("C4:8 | D4:8 |", 4.0, metre), "bar line after 16 units", "into bar 4 (3/4)")
    raises(lambda: lay("C4:7 | D4:1", 0.0, metre), "3.5 of 4 quarter notes into bar 1")
    lay("C4:4 | D4:8 |", 2.0, metre)                                     # a phrase may start inside a bar
    raises(lambda: lay("C4:3 |", 2.0, metre), "into bar 1")
    lay("G3:2 | C4:8 |", 0.0, MetreMap.common(4, 4, pickup_qn=1.0))      # a pickup of one quarter is bar 0
    lay("C4:3 | D4:3 |", 0.0, MetreMap.common(3, 4), unit=1)
    raises(lambda: lay("C4:8 |", 0.0), "needs a metre map")
    for bad in ("C4:1.5", "H4:1", "-:2s", "C4:0", "C4", "C4:1x"):
        raises(lambda bad=bad: lay(bad, 0.0))
    s = sketch()                                                         # 3/4: a bar is six eighths
    s.lay("C3:6 | D3:6 |", s.at(2))
    raises(lambda: s.lay("C3:8 |", s.at(2)), "into bar 3")


@test
def swing_moves_the_off_beat_and_keeps_triplets_even():
    f = swing(0.64)
    for q, want in ((0, 0), (0.5, 0.64), (1.0, 1.0), (1.5, 1.64), (0.25, 0.32), (0.75, 0.82), (3.5, 3.64),
                    (1 / 3, 1 / 3), (2 / 3, 2 / 3), (1 / 6, 1 / 6), (2 + 5 / 6, 2 + 5 / 6)):
        close(f(q), want, 1e-12)
    close(swing()(0.5), 2 / 3, 1e-12)
    close(swing(0.5)(1.75), 1.75)                                        # 0.5 is straight
    close(swing(0.6, beat=0.5)(0.25), 0.3, 1e-12)                        # sixteenths swung
    for g in ([k / 16 for k in range(0, 65)], [k / 6 for k in range(0, 25)]):   # sixteenths and finer; triplets
        assert all(f(a) < f(b) for a, b in zip(g, g[1:])), "a feel never turns two notes of one grid round"
    raises(lambda: swing(0.4))
    raises(lambda: swing(1.0))
    metre = MetreMap.common(4, 4)
    ph = lay("C4:1 D4:1 E4:1 F4:3 G4:2 |", 0.0, metre, feel=swing(2 / 3))
    for n, q in zip(ph, (0, 2 / 3, 1, 1 + 2 / 3, 3)):
        close(n.q0, q, 1e-12)
    close(ph[0].length, 2 / 3, 1e-12)
    close(ph[1].length, 1 / 3, 1e-12)
    # a feel counts from the bar line, wherever the phrase starts: the 'and' of one is late, beat two is not
    ph = lay("D4:1 E4:1", 0.5, metre, feel=f)
    close(ph[0].q0, 0.64)
    close(ph[1].q0, 1.0)
    # in 7/8 a bar is not a whole number of beats: the feel starts again at the bar line
    ph = lay("C4:7 | D4:1 E4:1", 0.0, MetreMap.common(7, 8), feel=f)
    close(ph[1].q0, 3.5)
    close(ph[2].q0, 3.5 + 0.64, 1e-12)
    # a pickup of one eighth is the off-beat before bar 1: late, and as short as a swung off-beat is
    ph = lay("G3:1 | C4:1 D4:1", 0.0, MetreMap.common(4, 4, pickup_qn=0.5), feel=f)
    for n, q in zip(ph, (0.14, 0.5, 1.14)):
        close(n.q0, q, 1e-12)
    g = Grid(4.0, metre, feel=f)
    close(g(3), 5.64, 1e-12)
    q, d = g.span(3, 2)
    close(q, 5.64, 1e-12)
    close(d, 1.0, 1e-12)
    assert level(70, 0.3) == 70.0 and level((60, 80), 0.25) == 65.0 and level(lambda x: 50 + 10 * x, 0.5) == 55.0


def band() -> Score:
    """Four bars of 4/4 at 60 (a quarter note is a second), nothing scattered."""
    s = Score("band", "Band", TempoMap.constant(60), MetreMap.common(4, 4), key="C major", length_bars=4)
    for track, inst in (("sax", "tenor_sax"), ("vibes", "vibraphone"), ("harp", "harp"), ("cellos", "cellos"),
                        ("bass", "bass_upright"), ("rhodes", "rhodes"), ("snare", "snare")):
        s.part(track, inst, timing_ms=0, vel_sd=0)
    return s


def written(part) -> list:
    return [e for e, _, _ in part.notes]


@test
def phrase_writes_what_the_instrument_can_play():
    s = band()
    sax = s.parts["sax"]
    ph = sax.phrase("C4:2 D4:2s E4:1. F4:3> | G4:8, |", s.at(1), vel=(60, 80))
    ev = written(sax)
    assert [e.articulation for e in ev] == ["sustain", "legato", "staccato", "marcato", "sustain"]
    assert [e.velocity for e in ev] == [60.0, 62.0, 65.0, 74.0, 56.0], [e.velocity for e in ev]   # hairpin, > +8, , -14
    for e, d in zip(ev, (1.0, 0.88, 0.3, 1.38, 3.88)):          # joined: full; tongued: a gap; short: 0.3
        close(e.duration, d, 1e-12)
    assert [bool(e.expr) for e in ev] == [False, False, False, False, True], "the long last note is shaped"
    assert ev[4].expr[0][1] == 0.84 and ev[4].expr[-1][1] == 0.58, "it ends a phrase: a taper"
    assert ph.end == 8.0 and sax.phrase("", ph.end, 60).notes == []
    sax.phrase("A4:8 Bb4:8s |", s.at(3), 70)
    assert written(sax)[5].expr[0][1] == 0.78 and written(sax)[6].expr[0][1] == 0.84, "into a slur: a swell"

    vib = s.parts["vibes"]                                       # struck: no gap, no curve; ^ is the part's own
    vib.phrase("C5+E5:2^ G5:2. A5:4s |", s.at(1), 70, under=3, short=0.4, ring={"art": "hit"}, mallet="hard")
    ev = written(vib)
    assert [(e.pitch, e.velocity, e.articulation) for e in ev] == [(72, 67, "hit"), (76, 70, "hit"),
                                                                   (79, 70, "sustain"), (81, 70, "sustain")]
    assert [e.duration for e in ev] == [1.0, 1.0, 0.4, 2.0] and not any(e.expr for e in ev)
    assert all(e.params == {"mallet": "hard"} for e in ev) and [v for _, v, _ in vib.notes] == [0, 1, 0, 0]

    harp = s.parts["harp"]                                       # no legato, no marcato: the plain articulation
    harp.phrase("C4:8> | D4:8s |", s.at(1), 70)
    assert [(e.articulation, e.duration, e.expr, e.velocity) for e in written(harp)] == [("sustain", 4.0, None, 78.0)] \
        + [("sustain", 4.0, None, 70.0)]

    bass = s.parts["bass"]                                       # an articulation of the piece's choosing
    bass.phrase("C2:4 G2:4 |", s.at(1), 80, art="pizzicato")
    bass.phrase("C2:8 |", s.at(2), 60)                           # bowed: held, so it is shaped and detached
    ev = written(bass)
    assert [e.articulation for e in ev] == ["pizzicato", "pizzicato", "sustain"]
    assert ev[0].duration == 2.0 and ev[0].expr is None and ev[2].expr and ev[2].duration == 3.88

    # the hooks: a part's own defaults, a shape of the piece's own, a callback for what only the piece knows
    s2 = band()
    sx = s2.part("sx", "tenor_sax", timing_ms=0, vel_sd=0, phrase={"accent": 20, "detach": (0.5, 0.25)})
    seen = []

    def each(n, kw):
        seen.append(n.index)
        if n.index == 0:
            kw["params"]["attack"] = 0.1

    sx.phrase("C4:4> D4:4 |", s2.at(1), 60, shape=lambda n, d: ex((0, 1), (d, 0.5)) if d > 1 else None, each=each,
              contour=1.0, vib=0.8)
    ev = written(sx)
    assert seen == [0, 1] and ev[0].params == {"vib": 0.8, "attack": 0.1} and ev[1].params == {"vib": 0.8}
    assert [e.velocity for e in ev] == [78.0, 60.0], "accent 20, and C4 two semitones under the middle note"
    assert ev[0].duration == 1.75 and ev[0].expr == [[0.0, 1.0], [1.75, 0.5]]
    assert s.check()["ok"], s.check()["problems"]


@test
def hits_place_a_figure_with_a_feel():
    s = band()
    sn = s.parts["snare"]
    sn.hits(38, s.at(2), [0, (3, -12), 4, 7], vel=90, feel=swing(0.64))
    ev = written(sn)
    for e, q in zip(ev, (4.0, 5.64, 6.0, 7.64)):
        close(e.start, q, 1e-12)
    assert [e.velocity for e in ev] == [90.0, 78.0, 90.0, 90.0] and {e.articulation for e in ev} == {"hit"}
    sn.hits(38, s.at(3), [0, 1.5], vel=60, unit=1, art="roll", dur=0.5)
    assert [(e.start, e.duration, e.articulation) for e in written(sn)[4:]] == [(8.0, 0.5, "roll"), (9.5, 0.5, "roll")]


# ============================================================================================ harmony
@test
def chord_symbols_are_read():
    for sym, pcs in (("F", [5, 9, 0]), ("Dm", [2, 5, 9]), ("Fmaj9", [5, 9, 0, 4, 7]), ("C13", [0, 4, 7, 10, 2, 9]),
                     ("C7sus", [0, 5, 7, 10]), ("D7b9", [2, 6, 9, 0, 3]), ("Bbm6", [10, 1, 5, 7]),
                     ("F69", [5, 9, 0, 2, 7]), ("F6/9", [5, 9, 0, 2, 7]), ("Am7b5", [9, 0, 3, 7]),
                     ("Bdim7", [11, 2, 5, 8]), ("Caug", [0, 4, 8]), ("G5", [7, 2]), ("Cadd9", [0, 4, 7, 2]),
                     ("E7#9b13", [4, 8, 11, 2, 7, 0]), ("Ebmaj7#11", [3, 7, 10, 2, 9]), ("C#m7", [1, 4, 8, 11]),
                     ("Gsus2", [7, 9, 2]), ("AM7", [9, 1, 4, 8]), ("D-7", [2, 5, 9, 0]), ("Eb9", [3, 7, 10, 1, 5])):
        assert chord(sym).pcs() == pcs, f"{sym}: {chord(sym).pcs()} != {pcs}"
    c = chord("Dm7/G")
    assert (c.root_name, c.bass_name, c.root, c.bass) == ("D", "G", 2, 7) and chord("Bbm6").bass_name == "Bb"
    assert chord("C6/E").bass == 4 and chord("C6/E").pcs() == [0, 4, 7, 9]
    assert chord("C13").degree("3") == 4 and chord("C13").degree("7") == 10 and chord("C13").degree("13") == 9
    assert chord("C7sus").degree("3") == 5 and chord("F69").degree("7") == 2, "a sus fourth, a sixth: what stands there"
    assert chord("Dm7/G").degree("b") == 7
    for bad in ("H7", "Cfoo", "", "C7b6", "Dm(maj7)"):
        raises(lambda bad=bad: chord(bad))


@test
def voicings_keep_third_and_seventh_and_move_little():
    low, high = 52, 67                                                   # E3 to G4: where a pianist's left hand sits
    for sym in ("Fmaj9", "F69", "F9", "Dm9", "Dm7", "Gm9", "C13", "C7sus", "Am7", "D7b9", "Bbmaj7", "Eb9", "Bbm6"):
        v = voicing(sym, low, high)
        c = chord(sym)
        assert len(v) == 4 and v == sorted(set(v)) and low <= v[0] and v[-1] <= high, (sym, v)
        got = {p % 12 for p in v}
        assert {c.degree("3"), c.degree("7")} <= got, f"{sym}: {v} lacks its third or seventh"
        assert got <= set(c.pcs()), f"{sym}: {v} has a note that is not in the chord"
        assert v[0] % 12 in (c.degree("3"), c.degree("7")) and v[-1] - v[0] <= 14, (sym, v)
        if len(c.pcs()) > 4:
            assert c.root not in got, f"{sym}: with four notes a ninth chord leaves its root to the bass"
    # the rule chooses the very notes Lemon Street's composer wrote by hand for these chords
    for sym, hand in (("F69", [57, 60, 62, 67]), ("F9", [57, 60, 63, 67]), ("Dm9", [53, 57, 60, 64]),
                      ("Gm9", [53, 57, 58, 62]), ("C13", [52, 57, 58, 62]), ("Am7", [55, 57, 60, 64]),
                      ("D7b9", [54, 57, 60, 63]), ("Eb9", [55, 58, 61, 65]), ("Bbm6", [55, 58, 61, 65])):
        assert voicing(sym, low, high) == hand, (sym, voicing(sym, low, high))
    assert voicing("Fmaj9", low, high) == [52, 55, 57, 60], "E G A C: the other form of A C E G, which was written"
    # from chord to chord the hand hardly moves: a turnaround twice, then home
    voice, last, moves = voicings("E3", "G4"), None, []
    for sym in ("Gm9", "C13", "Fmaj9", "Dm9", "Gm9", "C13", "Am7", "D7b9", "Gm9", "C13", "Fmaj9"):
        v = voice(sym)
        if last:
            moves.append(sum(abs(a - b) for a, b in zip(v, last)))
        last = v
    assert max(moves) <= 10 and sum(moves) / len(moves) <= 5, moves
    assert voice("C13") == [52, 57, 58, 62] and voicings("E3", "G4")("Gm9") == [53, 57, 58, 62], "E A Bb D; F A Bb D"
    assert voicing("C13", low, high) == voicing("C13", low, high), "the same every time"
    assert voicing("F", "C3", "C5") == [53, 57, 60, 65], "a triad with four notes doubles its root"
    assert len(voicing("C7", "C3", "C4", n=6)) == 5, "six notes do not fit an octave: five come back"
    assert voicing("Dm7/G", low, high) == voicing("Dm7", low, high), "the bass is the bass player's"
    raises(lambda: voicing("C7", 60, 66))


def changes() -> tuple:
    """4/4, bar 3 in 2/4: C | Dm7 G7 | Em7 A7 | Dm7/G ... and the table for it."""
    s = Score("x", "X", TempoMap.constant(60), MetreMap([(1, 4, 4), (3, 2, 4), (4, 4, 4)]), length_bars=5)
    for track, inst in (("bass", "bass_upright"), ("rhodes", "rhodes"), ("guitar", "harp")):
        s.part(track, inst, timing_ms=0, vel_sd=0)
    ch = Changes(s)
    assert ch.rows(1, ["Fmaj9", ("Gm9", "C13"), ("Em7", "A7"), {0: "Dm7/G", 6: "Db7"}, "C69"]) == 6
    return s, ch


@test
def chord_table_knows_what_sounds_where():
    s, ch = changes()
    assert ch.units(1) == 8 and ch.units(3) == 4 and ch.missing() == []
    assert ch.at(2) == [(0, "Gm9"), (4, "C13")] and ch.at(3) == [(0, "Em7"), (2, "A7")], "a tuple shares its bar"
    assert ch.spans(4) == [(0, 6, "Dm7/G"), (6, 8, "Db7")] and ch.spans(1) == [(0, 8, "Fmaj9")]
    assert (ch.chord(2), ch.chord(2, 3.9), ch.chord(2, 4), ch.chord(4, 7)) == ("Gm9", "Gm9", "C13", "Db7")
    assert (ch.next(1), ch.next(2, 0), ch.next(2, 5), ch.next(4, 6), ch.next(5)) == ("Gm9", "C13", "Em7", "C69", "C69")
    raises(lambda: ch.set(5, "Cfoo"), "Cfoo")                             # a typo fails where it is written
    raises(lambda: ch.set(5, {2: "C"}), "bar line")
    raises(lambda: ch.set(3, {0: "C", 4: "G"}), "bar 3 is 4 units long")
    ch.write()
    h = s.harmony
    assert len(h) == 8 and h[0] == {"bar": 1, "beat": 0.0, "beats": 4.0, "chord": "Fmaj9", "bass": "F",
                                    "pcs": [5, 9, 0, 4, 7]}
    assert [(x["bar"], x["beat"], x["beats"], x["bass"]) for x in h[3:7]] == [(3, 0.0, 1.0, "E"), (3, 1.0, 1.0, "A"),
                                                                              (4, 0.0, 3.0, "G"), (4, 3.0, 1.0, "Db")]
    m = s.meta()["harmony"]
    assert m[4]["start_s"] == 9.0 and m[4]["end_s"] == 10.0, "A7 on the second beat of the 2/4 bar"
    s2 = Score("y", "Y", TempoMap.constant(60), MetreMap.common(3, 4), length_bars=2, unit=1)
    c2 = Changes(s2)
    c2.rows(1, ["Am", ("Dm", "E7", "Am")])
    assert c2.units(1) == 3 and c2.at(2) == [(0, "Dm"), (1, "E7"), (2, "Am")] and c2.missing() == []
    c2.write(pcs=False)
    assert s2.harmony[2] == {"bar": 2, "beat": 1.0, "beats": 1.0, "chord": "E7", "bass": "E", "pcs": []}


@test
def bass_and_comping_follow_the_chord_table():
    s, ch = changes()
    bass, rho, gtr = s.parts["bass"], s.parts["rhodes"], s.parts["guitar"]
    for bar in (1, 2):
        ch.bass(bass, bar, BOSSA, 70, low="G1", art="pizzicato")
    ev = written(bass)
    # F2, its fifth C2 twice (no new chord on beat three), the pick-up into G; then G1 D2, the new root C2, E
    assert [e.pitch for e in ev] == [41, 36, 36, 31, 31, 38, 36, 40], [e.pitch for e in ev]
    assert [e.start for e in ev] == [0, 1.5, 2, 3.5, 4, 5.5, 6, 7.5]
    assert [e.duration for e in ev[:4]] == [1.5, 0.5, 1.5, 0.5]
    assert [e.velocity for e in ev[:4]] == [70, 63, 68, 62] and {e.articulation for e in ev} == {"pizzicato"}
    assert all(31 <= e.pitch <= 42 for e in ev), "every note in the octave from G1"
    ch.bass(bass, 4, [(0, 6, "1"), (6, 2, "3", -4)], 70, low="E1")
    assert [(e.pitch, e.articulation) for e in written(bass)[8:]] == [(31, "sustain"), (29, "sustain")], \
        "Dm7/G: the bass plays the G; the third of Db7 is F"

    keys = {"Fmaj9": [57, 60, 64], "Gm9": [58, 62, 65], "C13": [58, 62, 64], "Em7": [55, 59, 62]}.__getitem__
    ch.comp(rho, 1, [(0, 2), (3, 1.5), (7, 1, "next")], 60, keys, first=5, tremolo=True)
    ev = written(rho)
    assert [e.pitch for e in ev] == [57, 60, 64, 57, 60, 64, 58, 62, 65], "the last hit is the next bar's chord, early"
    assert [e.start for e in ev[::3]] == [0.0, 1.5, 3.5] and [e.velocity for e in ev[::3]] == [65, 60, 60]
    assert [v for _, v, _ in rho.notes] == [0, 1, 2] * 3 and all(e.params == {"tremolo": True} for e in ev)
    ch.comp(rho, 2, [(3, 2), (7, 1, "next")], 60, keys, feel=swing(0.64))
    ev = written(rho)[9:]
    close(ev[0].start, 4 + 1.64, 1e-12)
    close(ev[0].duration, 2.64 - 1.64, 1e-12)
    assert [e.pitch for e in ev] == [58, 62, 65, 55, 59, 62], "Gm9 on the swung 'and' of two, then Em7 early"
    strings = lambda sym: [(p, {"string": 4 - k}) for k, p in enumerate(keys(sym))]      # noqa: E731
    ch.pad(gtr, 2, 50, strings, gap=0.5, ring=True)
    ev = written(gtr)
    assert [(e.start, e.duration) for e in ev[::3]] == [(4.0, 1.75), (6.0, 1.75)], "to the next chord, less the gap"
    assert ev[0].params == {"string": 4, "ring": True} and ev[5].params == {"string": 2, "ring": True}
    auto = voicings("E3", "G4")                                          # the kit's own voicings instead of a table
    ch.comp(rho, 4, [(0, 4), (6, 2)], 60, auto)
    ev = written(rho)[15:]
    assert len(ev) == 8 and {p % 12 for p in (e.pitch for e in ev[:4])} == {5, 0, 9, 2}, "Dm7: F C A D"


# ============================================================================================ held notes
@test
def line_swells_only_notes_a_player_holds():
    s = band()
    long = [("C3", 3), ("D3", 3)]
    s.parts["cellos"].line(long, 0.0, 60)
    assert all(e.expr and e.expr[0][1] == 0.78 for e in written(s.parts["cellos"])), "a bowed note swells"
    s.parts["harp"].line(long, 0.0, 60, rest="sustain")
    s.parts["rhodes"].line(long, 0.0, 60, rest="sustain")
    s.parts["bass"].line(long, 0.0, 60, first="pizzicato", rest="pizzicato")
    for name in ("harp", "rhodes", "bass"):
        assert not any(e.expr for e in written(s.parts[name])), f"{name}: a struck or plucked note is left alone"
    s.parts["bass"].line(long, 8.0, 60)                                  # with the bow
    assert all(e.expr for e in written(s.parts["bass"])[2:])
    s.parts["harp"].line(long, 8.0, 60, rest="sustain", shape=True)      # asked for: given
    s.parts["cellos"].line(long, 8.0, 60, shape=False)
    assert all(e.expr for e in written(s.parts["harp"])[2:]) and not any(e.expr for e in written(s.parts["cellos"])[2:])
    assert held("vibraphone", "bowed") and not held("vibraphone", "sustain") and not held("vibraphone", "hit")
    assert held("organ") and not held("piano_concert") and held("timpani", "roll") and not held("timpani", "hit")
    assert not held("cellos", "pizzicato") and not held("cellos", "staccato") and not held("no_such_instrument")


@test
def held_table_covers_every_instrument():
    from compose.held import missing
    assert missing() == [], missing()[:5] + ["python music/compose/held.py --update --only <ids>"]


@test
def held_table_is_what_the_instruments_do():
    from compose.held import measure, table
    for inst in ("cellos", "harp", "vibraphone"):                        # bowed, plucked, struck and bowed
        assert measure(inst) == table()[inst], f"{inst}: held.json is stale (python music/compose/held.py --update)"


# ============================================================================================ lean and velocity range
def scattered(**kw) -> Score:
    s = Score("x", "X", TempoMap.constant(120), MetreMap.common(4, 4), length_bars=50)
    p = s.part("rhodes", "rhodes", vel_sd=6.0, **kw)
    for k in range(200):
        p.add(60 + k % 12, k, 0.5, 100 if k % 2 else 56)
    return s


@test
def velocities_never_leave_a_parts_range():
    free = [e.velocity for e in scattered().events()]
    assert max(free) > 102 and min(free) < 53, "without a cap the scatter goes 2 sigma beyond what is written"
    s = scattered(vel_min=53, vel_max=102)
    got = [e.velocity for e in s.events()]
    assert max(got) == 102.0 and min(got) == 53.0 and s.parts["rhodes"].capped == 0
    inside = [(a, b) for a, b in zip(free, got) if 53 <= a <= 102]
    assert len(inside) > 100 and all(a == b for a, b in inside), "inside the range nothing changes"
    p = scattered(vel_max=90).parts["rhodes"]
    assert max(e.velocity for e in written(p)) == 90.0 and p.capped == 100, "written above the cap: brought inside"
    raises(lambda: scattered(vel_min=80, vel_max=60))


@test
def a_part_can_sit_behind_or_ahead_of_the_beat():
    def piece(lean):
        s = Score("x", "X", TempoMap.constant(96), MetreMap.common(4, 4), length_bars=4)
        a = s.part("cellos", "cellos", lean_ms=lean)
        a.line([("C3", 2), ("D3", 2), ("E3", 4)], 0.0, 60)
        s.part("horns", "horns").add("C4", 4.0, 2.0, 70)
        return {t: sorted([e for e in s.events() if e.track == t], key=lambda e: e.start) for t in ("cellos", "horns")}
    on, late, early = piece(0), piece(15), piece(-10)
    for a, b in zip(on["cellos"][1:], late["cellos"][1:]):
        close(b.start - a.start, 0.015, 1e-9)
        close(b.duration, a.duration, 1e-9)
    for a, b in zip(on["cellos"][1:], early["cellos"][1:]):
        close(b.start - a.start, -0.010, 1e-9)
    assert early["cellos"][0].start == 0.0, "nothing starts before the piece"
    for a, b in zip(late["cellos"], late["cellos"][1:]):
        close(a.end, b.start, 1e-6)                                       # the slurred line stays joined
    assert [e.start for e in late["horns"]] == [e.start for e in on["horns"]], "the others stay where they were"


# ============================================================================================ the general check
def little(folder: Path, changed: bool = False):
    """A piece of eight bars in a folder (events.json, piece.toml) and the function that builds its score."""
    count = [0]

    def build() -> Score:
        s = Score("little", "Little", TempoMap.constant(120), MetreMap.common(4, 4), key="C major", length_bars=8)
        vc = s.part("cellos", "cellos", stem="low")
        hn = s.part("horns", "horns", stem="low")
        vc.phrase("C3:8 | G2:8s | A2:8s | F2:4s G2:4s | C3:8 | G2:8s | A2:8s | G2:8s |", s.at(1), 60)
        hn.phrase("E4:4 D4:4s | D4:8 | C4:6 -:2 | D4:8 |", s.at(5), (62, 72))
        if changed == "chord":
            hn.add("G4", s.at(8), 2.0, 60)
        if changed == "unsteady":
            count[0] += 1
            hn.add("G3", s.at(6), 1.0, 60 + count[0])
        s.section("A", "Alone", 1, 4, role="intro")
        s.section("B", "Together", 5, 8, role="outro")
        for bar, sym in enumerate(("C", "G", "Am", "F", "C", "G", "Am", "G"), start=1):
            s.chord(bar, 0, 4, sym)
        s.key_change(1, "C major")
        return s

    return build


def run_check(folder: Path, build, **kw):
    """(the check, what it printed): general() with what is given, nothing written to this test's output."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        c = Check(folder, build)
        c.general(**kw)
    return c, out


@test
def general_check_passes_a_sound_piece_and_writes_its_report():
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        build = little(folder)
        build().write(folder)
        (folder / "piece.toml").write_text('id = "little"\nlength_seconds = 16.0   # typed\n', encoding="utf-8")
        c, out = run_check(folder, build, bars=8, seconds=(15, 17), plays={"cellos": "AB", "horns": "B"})
        with contextlib.redirect_stdout(out):
            c.pitch_range("horns", "C4", "E4")
            c.lowest("cellos", "F2")
            c.highest("cellos", "C3")
            c.loudest("horns", 90)
            c.softest("horns", 40)
            c.one_at_a_time("horns")
            c.polyphony("cellos", 1)
            c.breath("horns", 6.5)
            c.changeover("cellos", "horns", 0.0)
            c.keys(["C major"])
            c.metre([[1, 4, 4]])
            c.tempi([120])
            code = c.finish()
        assert code == 0, c.bad
        raw = (folder / "check_report.json").read_bytes()
        assert b"\r" not in raw, "LF only"
        rep = json.loads(raw)
        assert rep["ok"] and rep["problems"] == [] and len(rep["checks"]) == 22
        assert all(x["pass"] for x in rep["checks"])
        assert rep["notes_per_section"] == {"cellos": {"A": 5, "B": 4}, "horns": {"A": 0, "B": 5}}
        assert rep["bars"] == 8 and rep["notes"] == 14 and rep["length_seconds"] == 16.0 and len(rep["sections"]) == 2
        assert set(rep["humanization_mean_ms"]) == {"cellos", "horns"} and len(rep["events_sha256"]) == 64
        assert c.count("horns", "A") == 0 and c.mean_velocity("cellos", "A") is not None
        assert c.mean_velocity("horns", "A") is None and 60 < c.mean_velocity(["horns"], "B") < 75
        assert "check: ok" in out.getvalue()


@test
def general_check_catches_what_is_wrong():
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        little(folder)().write(folder)
        (folder / "piece.toml").write_text('length_seconds = 21.5\n', encoding="utf-8")

        def failed(c) -> str:
            return " / ".join(x["check"] for x in c.rep["checks"] if not x["pass"])

        # the score has changed since events.json was written, and piece.toml's length was typed wrong
        c, out = run_check(folder, little(folder, "chord"), bars=9, seconds=(30, 40),
                           plays={"cellos": "A", "horns": "AB"})
        with contextlib.redirect_stdout(out):
            c.one_at_a_time("horns")
            c.polyphony("horns", 1)
            c.pitch_range("cellos", "C3", "C4")
            c.loudest("horns", 60)
            c.breath("horns", 1.0)
            c.changeover("cellos", "horns", 5.0)
            c.keys(["D minor"])
            assert c.finish() == 1
        f = failed(c)
        for needle in ("events.json is what score.py writes", "bars", "length of the music is 30 to 40 s",
                       "piece.toml length_seconds", "every track plays in its sections", "horns: one note at a time",
                       "horns: 1 notes at once at most", "cellos stays within C3-C4", "horns under velocity 60",
                       "without a breath", "to change between cellos and horns", "keys"):
            assert needle in f, f"{needle!r} did not fail: {f}"
        assert "the score written twice" not in f and "playability" not in f
        assert [16.0] == [x["value"][1] for x in c.rep["checks"] if x["check"].startswith("piece.toml")], "what to type"
        assert any("cellos in section B: 4 notes, meant to rest" in b for b in c.bad)
        assert any("horns in section A: 0 notes, meant to play" in b for b in c.bad)
        assert json.loads((folder / "check_report.json").read_text(encoding="utf-8"))["ok"] is False
        # a score that is not the same twice
        c, out = run_check(folder, little(folder, "unsteady"))
        assert "the score written twice gives the same events" in failed(c)
        # no events.json at all
        (folder / "events.json").unlink()
        c, out = run_check(folder, little(folder))
        assert "events.json is what score.py writes" in failed(c) and "run the score step first" in str(c.bad)


# ============================================================================================ the documentation
@test
def the_example_in_composing_md_builds_and_checks():
    """COMPOSING.md's score, check and piece.toml, written into a folder and run as the build would run them."""
    text = (MUSIC / "compose" / "COMPOSING.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```(python|toml)\n(.*?)```", text, re.S)
    files = {"score.py": next(b for k, b in blocks if k == "python" and b.startswith('"""Morning Bus:')),
             "check.py": next(b for k, b in blocks if k == "python" and "Check(HERE" in b),
             "piece.toml": next(b for k, b in blocks if k == "toml")}
    with tempfile.TemporaryDirectory() as d:
        for name, body in files.items():
            (Path(d) / name).write_text(body, encoding="utf-8", newline="\n")
        env = dict(os.environ, PYTHONPATH=str(MUSIC), PYTHONIOENCODING="utf-8")
        for script in ("score.py", "check.py"):
            r = subprocess.run([sys.executable, script], cwd=d, env=env, capture_output=True, text=True)
            assert r.returncode == 0, f"{script}: {r.stdout[-1500:]} {r.stderr[-1500:]}"
        assert "check: ok" in r.stdout
        rep = json.loads((Path(d) / "check_report.json").read_text(encoding="utf-8"))
        assert rep["ok"] and rep["bars"] == 8 and len(rep["checks"]) == 15 and rep["notes"] > 80
        meta = json.loads((Path(d) / "events.json").read_text(encoding="utf-8"))["meta"]
        assert len(meta["harmony"]) == 9 and meta["harmony"][0]["pcs"] == [5, 9, 0, 4, 7]
        assert meta["stems"]["sax"] == "lead"


# ============================================================================================ new pieces (vo new)
@test
def sound_check_spells_its_chords_by_the_key():
    from compose import scaffold
    assert [c for c, _ in scaffold.progression("D minor")] == ["Dm", "Gm", "A", "Dm"]
    assert scaffold.progression("D minor")[2][1] == [9, 1, 4]                  # A major: the raised seventh
    assert scaffold.parse_key("D minor")[2][1] == "C#" and scaffold.parse_key("D minor")[2][10] == "Bb"
    assert [c for c, _ in scaffold.progression("Eb major")] == ["Eb", "Ab", "Bb", "Eb"]
    assert [c for c, _ in scaffold.progression("F# minor")] == ["F#m", "Bm", "C#", "F#m"]
    assert scaffold.key_name("am") == "A minor" and scaffold.key_name("C") == "C major"
    for bad in ("H major", "D dorian", ""):
        try:
            scaffold.parse_key(bad)
            raise AssertionError(f"{bad!r} was read")
        except scaffold.ScaffoldError:
            pass


@test
def every_ensemble_makes_a_piece_that_builds():
    """Each preset (and pieces of one's own) written into a folder: the sound check builds, every part plays,
    every pitch lies in its instrument's range, piece.toml's length is the score's, the app's tracks are the
    parts, and the profile fits the ensemble."""
    from compose import scaffold
    from perform.instruments import describe
    cases = [(e, None, "D minor", "4/4") for e in scaffold.ENSEMBLES]
    cases += [(None, ["cello=cello_solo"], "Eb major", "3/4"),
              (None, ["kal=kalimba", "pan=steel_pan", "drums=drumkit"], "F# minor", "6/8"),
              ("piano-trio", ["glock=glockenspiel"], "Bb major", "2/2")]
    with tempfile.TemporaryDirectory() as d:
        for k, (ens, parts, key, metre) in enumerate(cases):
            pid = f"t{k}-{ens or 'own'}"
            res = scaffold.make(pid, ensemble=ens, parts=parts, key=key, metre=metre, pieces=Path(d))
            folder = Path(d) / pid
            assert res["files"] == ["README.md", "check.py", "events.json", "mix_config.json", "piece.toml",
                                    "score.mid", "score.py", "visual.json"], res["files"]
            events, meta = load_events(folder / "events.json")
            tracks = [p["track"] for p in res["parts"]]
            assert sorted({e.track for e in events}) == sorted(tracks), pid
            assert meta["bars"] == scaffold.BARS and len(meta["harmony"]) == scaffold.BARS, pid
            for e in events:
                desc = describe(e.instrument)
                lo, hi = desc["ranges"][e.articulation]
                assert lo <= e.pitch <= hi, f"{pid} {e.track}: {e.pitch} outside {lo}-{hi} ({e.articulation})"
            toml = tomllib.loads((folder / "piece.toml").read_text(encoding="utf-8"))
            assert abs(toml["length_seconds"] - meta["length_seconds"]) < 0.006, pid
            vis = json.loads((folder / "visual.json").read_text(encoding="utf-8"))
            assert list(vis["tracks"]) == tracks and set(vis["families"]) >= {t["family"] for t in vis["tracks"].values()}
            mix = json.loads((folder / "mix_config.json").read_text(encoding="utf-8"))
            band = res["style"] == "band"
            assert mix["profile"] == ("game" if band else "classical") and toml["scene"] in ("hall", "studio", "nave")
            assert band == (ens in ("jazz-trio", "jazz-combo", "rock-band", "electronic") or "drums=drumkit" in (parts or []))
            assert compile((folder / "check.py").read_text(encoding="utf-8"), "check.py", "exec")
        # the generated check step, run as the build runs it (playability needs the sample libraries)
        env = dict(os.environ, PYTHONPATH=str(MUSIC), PYTHONIOENCODING="utf-8")
        for pid in ("t0-piano", f"t{list(scaffold.ENSEMBLES).index('jazz-trio')}-jazz-trio"):
            r = subprocess.run([sys.executable, "check.py"], cwd=Path(d) / pid, env=env, capture_output=True, text=True)
            assert r.returncode == 0, f"{pid}: {r.stdout[-1500:]} {r.stderr[-800:]}"


@test
def vo_new_refuses_what_it_cannot_make():
    from compose import scaffold
    with tempfile.TemporaryDirectory() as d:
        scaffold.make("taken", ensemble="piano", pieces=Path(d))
        for kw in ({"pid": "taken", "ensemble": "piano"}, {"pid": "Bad_Id", "ensemble": "piano"},
                   {"pid": "x1", "ensemble": "kazoo-band"}, {"pid": "x2", "parts": ["vox=kazoo"]},
                   {"pid": "x3", "parts": ["cello"]}, {"pid": "x4", "parts": ["a=cello_solo", "a=violin_solo"]},
                   {"pid": "x5", "ensemble": "piano", "metre": "7/16"}, {"pid": "x6"}):
            try:
                scaffold.make(pieces=Path(d), **kw)
                raise AssertionError(f"made {kw}")
            except scaffold.ScaffoldError:
                pass
        assert sorted(p.name for p in Path(d).iterdir()) == ["taken"]               # nothing half-written


@test
def libraries_follow_the_instruments():
    sys.path.insert(0, str(MUSIC / "tools"))
    import fetch_libraries as fl
    from core.registry import available
    m = fl.library_map()
    names = set(fl.library_names())
    assert set(m) == set(available())
    assert all(set(row["libraries"]) <= names for row in m.values())
    assert fl.libraries_for(["synth_pad", "synth_bass", "choir"]) == []         # our own synthesis
    assert m["church_bell"]["libraries"] == ["vcsl"]          # synthesis too, but its folder's chimes are VCSL's
    assert "vcsl" in fl.libraries_for(["piano_concert"])
    assert {"bigcat_cello", "vsco2ce"} <= set(fl.libraries_for(["cello_solo", "violin_solo"]))
    assert "vocalset" in fl.libraries_for(["chamber_choir"])
    try:
        fl.libraries_for(["kazoo"])
        raise AssertionError("an unknown instrument passed")
    except KeyError:
        pass


@test
def the_skill_and_its_plugin_hold_together():
    """The skill's frontmatter fits every surface (Claude Code, the plugin, an upload), its score example builds
    and plays, and the plugin manifest points at it."""
    root = MUSIC.parent
    skill = (root / ".claude" / "skills" / "orchestra" / "SKILL.md").read_text(encoding="utf-8")
    front = re.match(r"---\n(.*?)\n---\n", skill, re.S).group(1)
    keys = re.findall(r"^([a-z-]+):", front, re.M)
    assert set(keys) <= {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}, keys
    name = re.search(r"^name: (.+)$", front, re.M).group(1)
    desc = re.search(r"^description: (.+)$", front, re.M).group(1)
    assert re.fullmatch(r"[a-z0-9-]{1,64}", name) and "claude" not in name and "anthropic" not in name
    assert 0 < len(desc) <= 1024 and "<" not in desc
    assert len(skill.splitlines()) < 500
    plugin = json.loads((root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads((root / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert (root / plugin["skills"] / name / "SKILL.md").exists()
    assert market["plugins"][0]["name"] == plugin["name"] and market["plugins"][0]["source"] == "./"
    code = re.search(r"## 3\. Writing a score.*?```python\n(.*?)```", skill, re.S).group(1)
    ns = {"Changes": Changes, "Score": Score, "MetreMap": MetreMap, "TempoMap": TempoMap, "voicings": voicings,
          "swing": swing, "ex": ex}
    exec(code, ns)
    r = ns["s"].check()
    assert r["ok"] and r["notes"] > 20, r["problems"]
    for cmd in re.findall(r"python music/vo\.py (new|libraries|build|score|check|measure|instruments)\b", skill):
        assert f'"{cmd}"' in (MUSIC / "vo.py").read_text(encoding="utf-8"), cmd


if __name__ == "__main__":
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} tests pass")
    sys.exit(1 if bad else 0)
