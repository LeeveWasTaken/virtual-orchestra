"""Tests of the performance engine (music/perform). Exits 1 on failure.

    python music/perform/test_perform.py        (or: python music/vo.py test perform, or ... test engine)

Most tests use testdata/mini.ly: twelve bars holding one of everything the interpreter reads, compiled once with
LilyPond into testdata/mini.events.tsv and mini.midi (committed). So nothing here needs LilyPond; when it is
installed, one test recompiles the fixture and compares the log byte for byte. Tests that render audio or load
instruments are skipped (and say so) when the sample libraries are missing.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import traceback
from fractions import Fraction as F
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = HERE.parent
sys.path.insert(0, str(MUSIC))

import numpy as np  # noqa: E402

from core.events import save_events  # noqa: E402
from perform import checks, settings, timing, verify  # noqa: E402
from perform.dynamics import LoudnessModel, build_line, isotonic  # noqa: E402
from perform.importers import lilypond, musicxml  # noqa: E402
from perform.instruments import describe  # noqa: E402
from perform.interpret import interpret  # noqa: E402
from perform.score import Pitch, Score, upper_neighbour  # noqa: E402

DATA = HERE / "testdata"
B5 = MUSIC / "pieces" / "beethoven-5"
MINI_PARTS = {"one": {"id": "clarinets", "name": "Clarinets in B flat", "players": 2, "octave_shift": 0},
              "two": {"id": "cellos", "name": "Cellos", "players": None, "octave_shift": 0}}
ORCHESTRA = ["flute", "oboe", "clarinet", "bassoon", "horns", "trumpets", "timpani", "violins", "violas", "cellos",
             "basses"]

results: list[tuple[str, str, str]] = []


class Skip(Exception):
    pass


def test(fn):
    try:
        fn()
        results.append((fn.__name__, "ok", ""))
        print(f"  ok   {fn.__name__}", flush=True)
    except Skip as e:
        results.append((fn.__name__, "skip", str(e)))
        print(f"  skip {fn.__name__}: {e}", flush=True)
    except Exception as e:  # noqa: BLE001
        results.append((fn.__name__, "FAIL", f"{type(e).__name__}: {e}"))
        print(f"  FAIL {fn.__name__}: {type(e).__name__}: {e}", flush=True)
        traceback.print_exc(limit=4)
    return fn


def close(a, b, tol=3e-6):
    assert abs(a - b) <= tol, f"{a} != {b} (tol {tol})"


def mini() -> Score:
    return lilypond.read_log(DATA / "mini.events.tsv", MINI_PARTS, ())


def mini_settings(**over) -> dict:
    base = {"parts": {"clarinets": {"instrument": "clarinet"}, "cellos": {"instrument": "cellos"}},
            "humanize": {"timing_ms": 0, "level_db": 0, "by_family": {"woodwinds": {"timing_ms": 0},
                                                                     "percussion": {"timing_ms": 0}}},
            "units": {"mini": {"tempo": [{"bar": 1, "bpm": 60, "unit": "quarter"}]}}}
    return settings.load(None, settings.merge(base, over))


def play(**over):
    perf = interpret(mini(), mini_settings(**over), "mini")
    return perf, list(zip(perf.rows, perf.events))


def of(pairs, part, bar=None, role=None):
    return [(r, e) for r, e in pairs if r["part"] == part and (bar is None or r["bar"] == bar)
            and (role is None or r["role"] == role)]


def libraries() -> bool:
    try:
        from core.registry import create
        create("violins"), create("oboe"), create("timpani")
        return True
    except FileNotFoundError:
        return False


# ---------------------------------------------------------------------------------------------- score and importer
@test
def event_log_becomes_a_score():
    s = mini()
    assert len(s.parts) == 2 and s.length == 36 and s.unfolded
    assert [(b.number, b.source_bar, b.rep) for b in s.bars][:7] == [
        (1, 1, 1), (2, 2, 1), (3, 3, 1), (4, 1, 2), (5, 2, 2), (6, 3, 2), (7, 4, None)]
    assert s.repeats[0]["start"] == 0 and s.repeats[0]["length"] == 9 and s.repeats[0]["bars"] == 3
    cl, vc = s.part("clarinets"), s.part("cellos")
    assert cl.transposition == -2 and cl.players == 2 and (cl.keys[0].fifths, cl.keys[0].mode) == (-1, "minor")
    first = cl.notes[0]
    assert first.written == Pitch("D", 0, 5, 74) and first.sounding == 72 and first.onset == 0 and first.duration == 1
    assert first.id == "clarinets:mini.ly:14:4/p1" and cl.notes[7].id == "clarinets:mini.ly:14:4/p2"
    ids = [n.id for p in s.parts for n in p.notes]
    assert len(ids) == len(set(ids)) == 55
    kinds = sorted((x.kind, x.direction) for x in cl.spanners)
    assert kinds == [("hairpin", "cresc")] * 2 + [("slur", "")] * 3, kinds
    assert [x.text for x in vc.spanners if x.kind == "text_hairpin"] == ["cresc.", "cresc."]
    tied = [n for n in cl.notes if n.tie_to]
    assert len(tied) == 1 and cl.by_id()[tied[0].tie_to].tie_from == tied[0].id
    grace = [n for n in cl.notes if n.grace]
    assert len(grace) == 1 and grace[0].grace == F(-1, 4) and grace[0].onset == 24
    assert len(s.fermatas) == 1 and (s.fermatas[0].start, s.fermatas[0].end) == (21, 24)
    assert s.fermatas[0].parts == ["cellos", "clarinets"]
    assert s.tempo_marks[0]["per_minute"] == 60 and s.tempo_marks[0]["text"] == "Andante"
    assert [(t["text"], t["scope"], t["source_bar"]) for t in s.tempo_texts] == [("rit.", "cellos", 7),
                                                                                  ("a tempo", "cellos", 8)]
    assert [n.tremolo for n in cl.notes if n.tremolo] == [8] and [n.tremolo for n in vc.notes if n.tremolo] == [32]
    assert s.diagnostics["unhandled_event_classes"] == []


@test
def score_json_round_trip():
    s = mini()
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "score.json"
        s.save(f)
        assert b"\r\n" not in f.read_bytes()
        again = Score.load(f)
        assert again.to_json() == s.to_json()
    for u in ("mvt1", "mvt2"):                       # the committed scores load and write back identically
        f = B5 / "units" / u / "score.json"
        assert Score.load(f).to_json() == json.loads(f.read_text(encoding="utf-8")), u


@test
def fixture_matches_its_midi():
    v = verify.score_vs_midi(mini(), DATA / "mini.midi", unfold=False)["total"]
    assert v["ok"] and v["matched"] == v["midi_notes"] == 54 and v["unexplained"] == 0, v


@test
def beethoven_scores_match_the_source_midi():
    want = {"mvt1": 10135, "mvt2": 6619}
    for u, n in want.items():
        v = verify.score_vs_midi(Score.load(B5 / "units" / u / "score.json"), B5 / "source" / f"Symphony5_{u[-1]}.mid")
        t = v["total"]
        assert t["ok"] and t["matched"] == t["midi_notes"] == n, (u, t)
        assert t["only_score"] == t["only_midi"] == t["unexplained"] == 0, (u, t)
        assert set(t["durations"]) <= {"equal", "unison_ended_by_shorter_voice", "shortened_before_grace",
                                       "principal_after_grace_shortened"}, t["durations"]


@test
def a_missing_lilypond_is_explained():
    old_env, old_which, old_music = os.environ.pop("VO_LILYPOND", None), lilypond.shutil.which, lilypond.MUSIC
    try:
        lilypond.shutil.which = lambda _name: None
        lilypond.MUSIC = Path(tempfile.gettempdir()) / "no-such-music-folder"
        try:
            lilypond.find_lilypond(Path("nowhere") / "lilypond.exe")
            raise AssertionError("found a LilyPond that does not exist")
        except lilypond.LilyPondMissing as e:
            msg = str(e)
            assert "VO_LILYPOND" in msg and lilypond.PINNED_VERSION in msg and "nowhere" in msg and "sha256" in msg
            assert "only to import" in msg
    finally:
        lilypond.shutil.which, lilypond.MUSIC = old_which, old_music
        if old_env is not None:
            os.environ["VO_LILYPOND"] = old_env


@test
def lilypond_writes_the_same_log_again():
    try:
        lp = lilypond.find_lilypond()
    except lilypond.LilyPondMissing:
        raise Skip("LilyPond is not installed (the committed log is used)") from None
    with tempfile.TemporaryDirectory() as d:
        r = lilypond.compile_one(lp, DATA, Path(d), "mini.ly", say=lambda *_: None)
        assert not r["warnings"], r["warnings"]
        # LilyPond writes each note's origin with the folder it was compiled in; the committed log keeps only the
        # file name (all the importer reads of it), so the comparison leaves the folder out
        fresh = re.sub(rb"\t[^\t]*[/\\](mini\.ly:)", rb"\t\1", (Path(d) / "mini.events.tsv").read_bytes())
        assert fresh == (DATA / "mini.events.tsv").read_bytes()


# ---------------------------------------------------------------------------------------------- dynamics
@test
def loudness_inverse_is_monotonic():
    assert list(isotonic(np.array([1.0, 3.0, 2.0, 2.0, 5.0]))) == [1.0, 7 / 3, 7 / 3, 7 / 3, 5.0]
    m = LoudnessModel()
    marks = settings.DEFAULTS["levels_db"]
    for inst in ORCHESTRA:
        d = describe(inst)
        ref = "hit" if "hit" in d["ranges"] else "sustain"
        for art in d["ranges"]:
            lo, hi = d["ranges"][art]
            for pitch in (lo, (lo + hi) // 2, hi):
                grid = np.linspace(-30, 12, 85)
                vs = [m.velocity(inst, art, pitch, x)[0] for x in grid]
                assert all(b >= a - 1e-9 for a, b in zip(vs, vs[1:])), (inst, art, pitch)
                assert 20 <= min(vs) and max(vs) <= 127
                a, b = m.span(inst, art, pitch)
                for x in np.linspace(a + 0.1, b - 0.1, 9):          # inside the range: exact both ways
                    v, clamp = m.velocity(inst, art, pitch, float(x))
                    assert clamp == 0.0 and abs(m.level(inst, art, pitch, v) - x) < 0.05, (inst, art, pitch, x)
                v_lo, c_lo = m.velocity(inst, art, pitch, a - 5)    # outside: clamped, and it says by how much
                assert v_lo == 20 and abs(c_lo + 5) < 1e-6
        mid = sum(d["ranges"][ref]) // 2
        order = [m.velocity(inst, ref, mid, marks[k])[0] for k in ("pp", "p", "mf", "f")]
        assert all(b > a for a, b in zip(order, order[1:])), (inst, order)


@test
def dynamic_line_steps_and_ramps():
    cfg = {"default_level_db": -5.0, "hairpin_step_db": 3.0, "text_step_db": 4.0, "lookahead_qn": F(2),
           "open_max_qn": F(32), "open_default_qn": F(8)}
    p, f, ff = -11.0, -1.0, 3.0
    line = build_line([(F(0), p), (F(8), f), (F(40), p)],
                      [{"start": F(4), "end": F(8), "direction": 1, "kind": "hairpin"},     # to the f at 8
                       {"start": F(12), "end": F(14), "direction": 1, "kind": "hairpin"},   # no mark: one step
                       {"start": F(20), "end": F(22), "direction": -1, "kind": "text"},     # dim. runs on to the p
                       {"start": F(44), "end": None, "direction": 1, "kind": "text"}],      # open, nothing follows
                      F(60), cfg, str, relative=[(F(42), 2.0)])
    close(line.level(F(2)), p)
    close(line.level(F(6)), (p + f) / 2)
    close(line.level(F(8)), f)
    close(line.level(F(13)), f + 1.5)
    close(line.level(F(16)), f + 3.0)                      # stays where the hairpin left it
    close(line.level(F(30)), f + 3.0 + (p - f - 3.0) * 0.5)   # the dim. is still running at 30, half way to 40
    close(line.level(F(40)), p)
    close(line.level(F(43)), p + 2.0)                      # "più f"
    close(line.level(F(52)), p + 2.0 + 4.0)                # the open cresc.: one text step over 8 qn
    assert line.is_flat(F(0), F(4)) and not line.is_flat(F(4), F(8))
    # a part with no mark before its first note takes its first mark
    assert build_line([(F(10), ff)], [], F(20), cfg).level(F(0)) == ff


@test
def trill_auxiliary_follows_the_key():
    assert upper_neighbour(Pitch.spelled("D", 0, 5), -1).name == "E5"        # D minor: E natural
    assert upper_neighbour(Pitch.spelled("A", 0, 4), -1).name == "Bb4"       # ... and B flat
    assert upper_neighbour(Pitch.spelled("B", 0, 3), 0).name == "C4"         # across the octave
    assert upper_neighbour(Pitch.spelled("E", 0, 4), 2).name == "F#4"        # D major
    assert upper_neighbour(Pitch.spelled("G", 0, 4), -3).name == "Ab4"       # C minor


# ---------------------------------------------------------------------------------------------- time
@test
def tempo_fermata_and_ritardando():
    s = mini()
    cfg = mini_settings()
    tm, rep = timing.tempo_map(s, cfg["units"]["mini"], cfg)
    close(tm.seconds(9.0), 9.0)
    close(tm.seconds(24.0, "end") - tm.seconds(21.0), 6.0)            # 3 qn at 60, held twice as long
    close(tm.seconds(24.0, "start") - tm.seconds(24.0, "end"), 0.25)  # the caesura
    assert rep["fermatas"][0]["parts"] == 2 and not rep["unhandled_tempo_texts"]
    close(tm.qpm_at(27.0), 60.0)
    assert 48.0 <= tm.qpm_at(29.9) < 49.0                              # "rit.": down to 0.8 x by the next entry
    close(tm.qpm_at(30.0), 60.0)                                       # "a tempo"
    bar = tm.seconds(30.0) - tm.seconds(27.0)
    assert 3.0 * 1.08 < bar < 3.0 * 1.2, bar
    m = timing.metre_map(s)
    assert [round(b.qn) for b in m.bars(36.0)] == [3 * i for i in range(12)]
    # a tempo word nobody answers is reported, not guessed
    s.tempo_texts.append({"at": F(33), "bar": 12, "source_bar": 9, "rep": None, "text": "Presto", "scope": "cellos"})
    _, rep = timing.tempo_map(s, cfg["units"]["mini"], cfg)
    assert [u["text"] for u in rep["unhandled_tempo_texts"]] == ["Presto"]


@test
def a_fermata_stretches_only_what_every_part_holds():
    # Beethoven 5/I bar 21: violin I holds a half note under the fermata, everyone else a quarter REST. The short
    # chord on the downbeat must stay short; the violin's note still lasts twice its length.
    s = Score.load(B5 / "units" / "mvt1" / "score.json")
    cfg = settings.load(B5 / "interpretation.json")
    tm, rep = timing.tempo_map(s, cfg["units"]["mvt1"], cfg)
    q = 60.0 / 216.0
    close(tm.seconds(41.0) - tm.seconds(40.0), q, 1e-9)
    close(tm.seconds(42.0, "end") - tm.seconds(40.0), 2 * 2 * q, 1e-9)
    f = next(x for x in rep["fermatas"] if x["source_bar"] == 21 and x["pass"] == 1)
    assert f["stretched_from_qn"] == 41.0 and f["stretch"] == 3.0 and f["parts"] == 12
    # the metre map carries the cadenza bar (12 qn in 2/4) and still reproduces every bar
    m = timing.metre_map(s)
    assert (392, 12, 4) in [tuple(c) for c in m.changes]


# ---------------------------------------------------------------------------------------------- the interpreter
@test
def transposition_and_the_two_players():
    perf, pairs = play()
    cl = of(pairs, "clarinets")
    assert all(e.instrument == "clarinet" and e.track == "clarinets" for _, e in cl)
    b1 = of(pairs, "clarinets", 1)                         # one line outside a voice split: a2, two events a note
    assert [int(e.pitch) for _, e in b1] == [72, 72, 74, 74, 75, 75]      # written D E F, a tone lower
    assert sorted(r["key"].endswith("@2") for r, _ in b1) == [False] * 3 + [True] * 3
    b2 = of(pairs, "clarinets", 2)                         # a chord: one note each
    assert sorted(int(e.pitch) for _, e in b2) == [72, 75]
    b7 = of(pairs, "clarinets", 7)                         # two voices: one line each
    assert len(b7) == 6 and len({r["key"] for r, _ in b7}) == 6
    assert perf.report["parts"]["clarinets"]["counts"]["a2_notes"] > 0
    # the same staff played by a brass section: a2 is one event with two players on it
    _, brass = play(parts={"clarinets": {"instrument": "horns"}})
    assert [e.params.get("players") for _, e in of(brass, "clarinets", 1)] == [2, 2, 2]
    assert [e.params.get("players") for _, e in of(brass, "clarinets", 2)] == [1, 1]


@test
def slurs_gates_and_articulations():
    _, pairs = play()
    a, b, c = [e for r, e in of(pairs, "clarinets", 1) if not r["key"].endswith("@2")]
    assert (a.articulation, b.articulation, c.articulation) == ("sustain", "legato", "legato")
    close(a.end, b.start, 1e-6)
    close(b.end, c.start, 1e-6)                            # slurred notes join
    close(c.duration, 0.88, 1e-3)                          # the last one is released: 88 % of a second
    held = of(pairs, "clarinets", 12)[0][1]
    close(held.duration, 3.0 - 0.12, 1e-3)                 # ... but the gap is never longer than 0.12 s
    b9 = [e for r, e in of(pairs, "clarinets", 9, "note") if not r["key"].endswith("@2")]
    stacc, accent, tenuto = b9
    close(stacc.duration, 0.6, 1e-3)                       # a dot on a note slurred from its grace note: portato
    assert accent.velocity > tenuto.velocity + 3           # > : louder than its neighbour
    assert tenuto.duration > 0.99                          # - : the full length
    _, plain = play(grace={"slur_to_main": False})
    assert [e.articulation for r, e in of(plain, "clarinets", 9, "note")][0] in ("staccato", "legato")


@test
def a_trill_is_written_out():
    perf, pairs = play()
    tr = [(r, e) for r, e in of(pairs, "clarinets", 8, "trill") if not r["key"].endswith("@2")]
    pitches = [int(e.pitch) for _, e in tr]
    assert set(pitches) == {72, 74}                        # sounding C and D: written D with E, the key's next step
    assert len(tr) % 2 == 1 and pitches[0] == pitches[-1] == 72 and pitches[1] == 74
    assert all(x != y for x, y in zip(pitches, pitches[1:]))
    assert all(abs(a.end - b.start) < 1e-5 for (_, a), (_, b) in zip(tr, tr[1:]))     # one unbroken line
    assert [e.articulation for _, e in tr][:2] == ["sustain", "legato"]
    close(tr[-1][1].end - tr[0][1].start, 6.0, 0.01)       # under the fermata: twice three beats
    assert 9 <= len(tr) / 6.0 <= 13                        # about eleven notes a second
    assert all(r["q0"] == "21" and r["q1"] == "24" for r, _ in tr)
    # the timpani would roll instead: no extra pitches
    _, timp = play(parts={"cellos": {"instrument": "timpani"}}, units={"mini": {"errata": []}})
    del timp
    assert perf.report["parts"]["clarinets"]["counts"]["trills_written_out"] == 1


@test
def grace_notes_come_before_the_beat():
    perf, pairs = play()
    g = [(r, e) for r, e in of(pairs, "clarinets", role="grace") if not r["key"].endswith("@2")]
    assert len(g) == 1
    main = [e for r, e in of(pairs, "clarinets", 9, "note") if not r["key"].endswith("@2")][0]
    beat = perf.tempo.seconds(24.0)
    close(main.start, beat, 1e-6)                          # the main note is on the beat
    assert 0.03 <= beat - g[0][1].start <= 0.09 + 1e-6     # the grace note just before it
    close(g[0][1].end, main.start, 1e-6)
    assert int(g[0][1].pitch) == 74 and g[0][1].velocity < main.velocity
    # nothing of the same part still sounds when it begins (the trill before it was shortened or had ended)
    prev = [e for r, e in of(pairs, "clarinets", 8, "trill")]
    assert prev and all(e.end <= g[0][1].start + 1e-6 for e in prev)


@test
def stem_tremolo_measured_or_not():
    _, pairs = play()
    cl = [(r, e) for r, e in of(pairs, "clarinets", 10, "stroke") if not r["key"].endswith("@2")]
    assert len(cl) == 6 and [r["q0"] for r, _ in cl] == ["27", "55/2", "28", "57/2", "29", "59/2"]
    vc = of(pairs, "cellos", 11, "stroke")
    assert len(vc) == 24 and all(e.articulation == "staccato" for _, e in vc)      # 8 a second: written out, short
    assert F(vc[0][0]["q1"]) - F(vc[0][0]["q0"]) == F(1, 8)
    _, fast = play(tremolo={"measured_max_hz": 6.0})        # now 8 strokes a second count as unmeasured
    vc = of(fast, "cellos", 11)
    assert len(vc) == 1 and vc[0][1].articulation == "tremolo" and vc[0][0]["role"] == "note"
    assert len([1 for r, _ in of(fast, "clarinets", 10) if not r["key"].endswith("@2")]) == 6   # winds repeat notes


@test
def pizzicato_until_arco():
    _, pairs = play()
    assert [e.articulation for _, e in of(pairs, "cellos", 1)] == ["pizzicato"] * 3
    assert [e.articulation for _, e in of(pairs, "cellos", 2)] == ["sustain"]
    assert [e.articulation for _, e in of(pairs, "cellos", 4)] == ["pizzicato"] * 3     # the repeat says it again


@test
def a_chord_beyond_the_section_is_broken():
    perf, pairs = play()
    chord = of(pairs, "cellos", 7)
    low = [e for r, e in chord if r["role"] == "chord_low"]
    top = [e for r, e in chord if r["role"] == "note"]
    assert sorted(int(e.pitch) for e in low) == [43, 50] and sorted(int(e.pitch) for e in top) == [59, 67]
    beat = perf.tempo.seconds(18.0)
    assert all(abs(e.start - (beat - 0.07)) < 1e-6 and abs(e.end - beat) < 1e-6 for e in low)
    assert all(abs(e.start - beat) < 1e-6 for e in top)
    rep = perf.report["parts"]["cellos"]
    assert rep["max_simultaneous"] <= rep["polyphony"] == 3 and not rep["errors"]
    assert rep["counts"]["chord_broken"] == 1 and all(r["q0"] == "18" and r["q1"] == "19" for r, _ in chord)


@test
def dynamics_hairpins_and_accents():
    perf, pairs = play()
    vel = lambda bar, part="cellos": [e.velocity for _, e in of(pairs, part, bar)]  # noqa: E731
    assert max(vel(12)) < max(vel(3)) < max(vel(7))        # pp < f < ff, by loudness
    marks = {r["mark_db"] for r, _ in of(pairs, "cellos", 12)} | {r["mark_db"] for r, _ in of(pairs, "cellos", 7)}
    assert marks == {-14.5, 3.0}
    held = of(pairs, "cellos", 2)[0][1]                    # cresc. on a held note: its expression curve
    assert held.expr and held.expr[0][1] < 0.6 and held.expr[-1][1] == 1.0
    assert all(b[1] >= a[1] for a, b in zip(held.expr, held.expr[1:]))
    run = [e for _, e in of(pairs, "cellos", 9)]           # a hairpin over a run: rising velocities
    assert len(run) == 6 and all(b.velocity > a.velocity for a, b in zip(run, run[1:]))
    sf, plain = [e for r, e in of(pairs, "clarinets", 7) if r["q0"] == "18"][::-1]
    if sf.velocity < plain.velocity:
        sf, plain = plain, sf
    assert sf.velocity > plain.velocity + 10 and sf.expr and sf.expr[-1][1] < 0.9      # sf: above the level, then back
    fp = [e for r, e in of(pairs, "clarinets", 11) if not r["key"].endswith("@2")][0]
    m = LoudnessModel()
    close(fp.velocity, m.velocity("clarinet", "sustain", 72, -1.0)[0], 0.1)            # the attack at f ...
    want = m.velocity("clarinet", "sustain", 72, -11.0)[0] / fp.velocity
    close(fp.expr[2][1], want, 0.01)                                                   # ... then p
    assert fp.expr[1][0] == 0.1 and fp.expr[-1][1] == fp.expr[2][1]    # the pp at the next bar is not played early
    assert fp.duration > 2.8                               # one note for the tie
    assert not of(pairs, "cellos", 8)[0][1].expr           # the fermata note stays ff: the p after it is not its own
    assert perf.report["parts"]["cellos"]["ramp_targets"][0].endswith("to the next mark")


@test
def an_entry_without_a_mark_takes_the_ensembles_level():
    s = mini()
    cl = s.part("clarinets")
    for m in [m for m in cl.marks if m.at >= 24]:           # the clarinets' last pp is not printed ...
        cl.marks.remove(m)
    last = [n for n in cl.notes if n.onset == 33][0]
    last.dynamic = None
    for n in [n for n in cl.notes if 24 <= n.onset < 33]:   # ... and they rest for three bars before it
        cl.notes.remove(n)
    cl.spanners = [x for x in cl.spanners if x.start is None or x.start < 24]
    cfg = mini_settings(dynamics={"entry": {"rest_qn": 8.0, "tolerance_db": 3.0, "min_parts": 1}})
    perf = interpret(s, cfg, "mini")
    row = [r for r in perf.rows if r["part"] == "clarinets" and r["q0"] == "33"][0]
    assert row["mark_db"] == -14.5, row                    # the cellos' pp, not the clarinets' stale f
    assert perf.report["parts"]["clarinets"]["counts"]["level_from_the_ensemble"] == 1
    cfg = mini_settings(dynamics={"entry": None})
    perf = interpret(s, cfg, "mini")
    assert [r for r in perf.rows if r["part"] == "clarinets" and r["q0"] == "33"][0]["mark_db"] == -1.0


@test
def humanize_is_seeded_and_keeps_lines_whole():
    human = {"humanize": {"timing_ms": 8.0, "level_db": 0.8, "by_family": {"woodwinds": {"timing_ms": 8.0}}}}
    a, pa = play(seed=5, **human)
    b, _ = play(seed=5, **human)
    c, _ = play(seed=6, **human)
    plain, pp_ = play()
    key = lambda p: [(e.start, e.duration, e.velocity, e.pitch) for e in p.events]  # noqa: E731
    assert key(a) == key(b) and key(a) != key(c) and key(a) != key(plain)
    dev = [abs(e1.start - e0.start) for e1, e0 in zip(sorted(a.events, key=lambda e: (e.track, e.pitch, e.start)),
                                                      sorted(plain.events, key=lambda e: (e.track, e.pitch, e.start)))]
    assert 0.001 < max(dev) <= 0.0161, max(dev)            # they wander, by at most two sigma
    for part in ("clarinets", "cellos"):
        rep = a.report["parts"][part]
        assert not rep["errors"] and rep["max_simultaneous"] <= rep["polyphony"]
    one, two, three = [e for r, e in of(pa, "clarinets", 1) if not r["key"].endswith("@2")]
    close(one.end, two.start, 1e-6)
    close(two.end, three.start, 1e-6)                      # slurs still join
    doubled = [e for r, e in of(pa, "clarinets", 1)]
    assert doubled[0].start == doubled[1].start            # the two players stay together
    assert checks.note_match(mini(), a)["ok"]


@test
def nothing_is_changed_silently():
    perf, pairs = play(parts={"cellos": {"instrument": "violins"}})       # a violin section cannot play C3
    rep = perf.report["parts"]["cellos"]
    assert perf.report["playability_errors"] > 0 and any("outside" in e for e in rep["errors"])
    assert min(e.pitch for _, e in of(pairs, "cellos")) == 43              # ... and no note was moved to hide it
    moved, pairs = play(parts={"cellos": {"instrument": "violins", "below_range": "octave_up"}})
    rep = moved.report["parts"]["cellos"]
    assert not rep["errors"] and rep["counts"]["octave_moved"] > 0 and rep["listed"]["octave_moved"]
    assert min(e.pitch for _, e in of(pairs, "cellos")) >= 55
    assert all(r["score_pitch"] <= r["pitch"] and (r["pitch"] - r["score_pitch"]) % 12 == 0
               for r, _ in of(pairs, "cellos"))
    # a part nobody cast is an error, not a default instrument
    try:
        interpret(mini(), settings.load(None, {"units": {"mini": {"tempo": [{"bar": 1, "bpm": 60}]}}}), "mini")
        raise AssertionError("an uncast part was accepted")
    except Exception as e:  # noqa: BLE001
        assert "casts no instrument" in str(e)


@test
def errata_are_applied_and_listed():
    cfg = mini_settings(units={"mini": {"errata": [
        {"note": "cellos:mini.ly:39:2", "pitch": "C3=48", "why": "test"},
        {"ignore_mark": {"part": "cellos", "bar": 1, "value": "pizz."}, "why": "test"}]}})
    s = mini()
    perf = interpret(s, cfg, "mini")
    pairs = list(zip(perf.rows, perf.events))
    assert int(of(pairs, "cellos", 12)[0][1].pitch) == 48
    assert [e.articulation for _, e in of(pairs, "cellos", 1)][0] != "pizzicato"
    assert len(perf.report["errata"]) == 2 and perf.report["errata"][0]["was"] == "C4=60"
    assert perf.report["errata"][1]["removed"] == 2          # both passes of the repeat


@test
def events_say_what_the_score_says():
    perf, _ = play()
    nm = checks.note_match(mini(), perf)
    assert nm["ok"] and nm["matched"] == nm["sounding_notes"] == 54 and nm["unaccounted"] == 0, nm
    tc = checks.tempo_check(mini(), perf)
    assert tc["ok"] and tc["worst_error"] < 0.02, tc
    fc = checks.fermata_check(mini(), perf)
    assert fc["ok"] and fc["count"] == 1 and abs(fc["fermatas"][0]["measured_hold_s"] - 6.0) < 0.02, fc
    # a dropped event is noticed
    perf.rows.pop(3), perf.events.pop(3)
    assert not checks.note_match(mini(), perf)["ok"]


# ---------------------------------------------------------------------------------------------- Beethoven 5
def _unit(u: str):
    cfg = settings.load(B5 / "interpretation.json")
    score = Score.load(B5 / "units" / u / "score.json")
    return score, interpret(score, cfg, u), cfg


@test
def beethoven_units_interpret_clean_and_reproducibly():
    from perform.piece import unit_meta
    import tomllib
    piece = tomllib.loads((B5 / "piece.toml").read_text(encoding="utf-8"))
    for unit in piece["units"]:
        u = unit["id"]
        score, perf, cfg = _unit(u)
        assert perf.report["playability_errors"] == 0, [p["errors"] for p in perf.report["parts"].values()]
        nm = checks.note_match(score, perf)
        assert nm["ok"] and nm["unaccounted"] == 0, nm["problems"]
        tc = checks.tempo_check(score, perf)
        assert tc["ok"] and tc["worst_error"] <= 0.02, tc
        fc = checks.fermata_check(score, perf)
        assert fc["ok"], fc
        assert not perf.report["time"]["unhandled_tempo_texts"]
        want = json.loads((B5 / "units" / u / "score_report.json").read_text(encoding="utf-8"))
        assert want["ok"] and want["events"] == len(perf.events)
        with tempfile.TemporaryDirectory() as d:           # the same bytes as the committed report describes
            f = Path(d) / "events.json"
            save_events(f, perf.events, unit_meta(piece, unit, score, perf, cfg))
            assert hashlib.sha256(f.read_bytes()).hexdigest() == want["events_sha256"], \
                f"{u}: events differ from score_report.json; run python music/vo.py score beethoven-5"


@test
def beethoven_tempi_fermatas_and_the_listed_decisions():
    score, perf, _cfg = _unit("mvt1")
    marks = {m["at"]: m for m in checks.tempo_check(score, perf)["marks"]}
    assert abs(marks["bar 1 (score bar 1, pass 1)"]["measured_qpm"] / 2 - 108) < 108 * 0.02     # half note = 108
    assert len(score.fermatas) == 15 and len(perf.report["time"]["fermatas"]) == 15
    assert perf.report["time"]["skipped"] and len(perf.report["errata"]) == 4
    horns = perf.report["parts"]["horns"]
    assert any("score bar 143" in x for x in horns["listed"]["level_from_the_ensemble"])
    assert horns["counts"]["unison_merged"] > 100
    vn = perf.report["parts"]["violins1"]
    assert vn["counts"]["chord_broken"] == 7 and vn["max_simultaneous"] <= 3
    basses = perf.report["parts"]["basses"]
    assert basses["counts"]["octave_moved"] == 2 and not basses["errors"]
    score2, perf2, _ = _unit("mvt2")
    m2 = checks.tempo_check(score2, perf2)["marks"]
    assert abs(m2[0]["measured_qpm"] * 2 - 92) < 92 * 0.02 and abs(m2[1]["measured_qpm"] * 2 - 116) < 116 * 0.02
    assert abs(m2[2]["measured_qpm"] * 2 - 92) < 92 * 0.02                                      # Tempo I.
    assert [o["note"] for o in perf2.report["parts"]["violas"]["omitted"]] == ["violas:viola.ly:89:31"]
    assert int([e for r, e in zip(perf2.rows, perf2.events) if r["key"] == "timpani:timpani.ly:23:69"][0].pitch) == 48
    assert perf2.report["parts"]["flutes"]["counts"]["grace_notes"] == 1


# ---------------------------------------------------------------------------------------------- MusicXML
XML_PARTS = [{"id": "clarinets", "name": "Clarinets", "players": 2, "from": ["P2", "P3"]},
             {"id": "violins", "name": "Violins", "players": None, "from": ["P4"]}]
XML_MOVEMENTS = [{"id": "A", "title": "First", "key": "C minor", "first": 1}, {"id": "B", "title": "Second", "first": 6}]
MXL = B5 / "source" / "musescore-7878515" / "symphony-no5-op67-ludwig-van-beethoven.mxl"


def xml_mini() -> Score:
    return musicxml.read_score(DATA / "mini.musicxml", XML_PARTS, 1, None, XML_MOVEMENTS)


def xml_settings(**over) -> dict:
    base = {"parts": {"clarinets": {"instrument": "clarinet"}, "violins": {"instrument": "violins"}},
            "humanize": {"timing_ms": 0, "level_db": 0, "by_family": {"woodwinds": {"timing_ms": 0}}},
            "units": {"x": {"tempo": [
                {"movement": "A", "bar": 1, "text": "Allegro", "bpm": 60, "unit": "dotted half"},
                {"movement": "B", "bar": 1, "text": "Presto", "bpm": 60, "unit": "whole"}]}}}
    return settings.load(None, settings.merge(base, over))


@test
def musicxml_is_read():
    s = xml_mini()
    # a pickup, a repeat with two endings unfolded, a second movement whose bar numbers restart
    assert [(b.number, str(b.start), str(b.length), b.source_bar, b.rep, b.movement) for b in s.bars] == [
        (0, "0", "1", 1, None, "A"), (1, "1", "3", 2, 1, "A"), (2, "4", "2", 3, None, "A"), (3, "6", "3", 2, 2, "A"),
        (4, "9", "3", 4, None, "A"), (5, "12", "3", 5, None, "A"), (6, "15", "4", 1, None, "B"),
        (7, "19", "4", 2, None, "B"), (8, "23", "4", 3, None, "B")]
    assert s.bars[0].pickup and s.length == 27 and s.bars[6].time == "4/4"
    d = s.diagnostics
    assert [(x["file_measure"], x["length_qn"]) for x in d["irregular_measures"]] == [(1, "1"), (3, "2")]
    assert d["jumps_not_taken"][0]["text"] == "(optional) D.C. al Fine" and d["source_parts_not_used"] == ["P1 Top"]
    assert [x["text"] for x in d["system_texts_not_tempo"]] == ["attacca", "(optional) D.C. al Fine"]
    assert s.where(F(16)) == "B bar 1 (unit bar 6) +1" and len(s.bars_of_source(2, None, "A")) == 2
    cl, vn = s.part("clarinets"), s.part("violins")
    by = cl.by_id()
    # two source parts are the two players of one staff
    assert [(v.id, v.context) for v in cl.voices] == [("P2.1", "1"), ("P3.1", "2")] and cl.players == 2
    assert [(v.id, v.context) for v in vn.voices] == [("P4.1", ""), ("P4.2", "2")]            # backup / forward
    # transposition: B flat, then what MuseScore writes at an instrument change (and what it does not)
    assert by["clarinets:P2:1:1"].sounding == 72 and by["clarinets:P2:1:1"].written.name == "D5"
    assert by["clarinets:P2:6:1"].sounding == 72 and by["clarinets:P3:6:1"].sounding == 60    # in C; an octave lower
    assert [(c["source_part"], c["semitones"]) for c in cl.transposition_changes] == [
        ("P2", -2), ("P2", 0), ("P3", -2), ("P3", -12)]
    # the tie crosses the repeat sign: first ending the first time, second ending the second
    assert by["clarinets:P2:2:3/p1"].tie_to == "clarinets:P2:3:1" and by["clarinets:P2:2:3/p2"].tie_to == "clarinets:P2:4:1"
    assert not any(n.tie_dangling for n in cl.notes)
    assert by["clarinets:P2:2:3/p1"].articulations == ["marcato"] and by["clarinets:P2:2:3/p1"].texts == ["più f"]
    trip = [by[f"clarinets:P3:3:{i}"] for i in (1, 2, 3)]
    assert [str(n.duration) for n in trip] == ["2/3"] * 3 and [n.articulations for n in trip] == [
        ["staccato"], ["accent"], ["tenuto"]] and trip[0].notated == "4*2/3"
    g = by["clarinets:P3:5:1"]
    assert g.grace == F(-1, 2) and g.onset == 12 and by["clarinets:P2:5:1"].articulations == ["trill"]
    assert by["clarinets:P2:7:1"].tremolo == 12 and by["clarinets:P2:7:2"].tremolo == 16      # six strokes; eight
    spans = sorted((x.kind, str(x.start), str(x.end), x.direction) for x in cl.spanners)
    assert spans == [("hairpin", "1", "4", "cresc"), ("hairpin", "6", "9", "cresc"), ("slur", "0", "2", ""),
                     ("trill", "12", "15", "")], spans
    assert [(x.kind, str(x.start), str(x.end), x.text) for x in vn.spanners] == [("text_hairpin", "1", "4", "cresc.")]
    marks = [(str(m.at), m.kind, m.value) for m in vn.marks]
    assert ("0", "text", "pizz.") in marks and ("1", "text", "arco") in marks and ("12", "clef", "C3") in marks
    assert ("9", "dynamic", "fp") in marks and ("4", "dynamic", "sf") in marks
    assert [m.kinds for m in vn.marks if m.value == "cresc."] == [["spanned"], ["cresc"]]    # its dashes end; they do not
    assert [m.value for m in cl.marks if m.kind == "text"] == ["più f", "più f", "sempre ff"]
    chord = [n for n in vn.notes if n.onset == 15]
    assert sorted(n.sounding for n in chord) == [60, 67, 76, 84] and all(len(n.chord) == 3 for n in chord)
    assert [(k.fifths, k.tonic, k.mode) for k in vn.keys] == [(-3, "C", "minor"), (0, "C", "")]
    # one hold although the notes under the sign end at different moments; it ends with the first of them
    assert [(str(f.start), str(f.end)) for f in s.fermatas] == [("9", "11"), ("23", "27")]
    assert sorted((x["on"], str(x["length"])) for x in s.fermatas[0].signs) == [("note", "2"), ("note", "3"), ("rest", "2")]
    assert [(str(t_["at"]), str(t_["unit"]), t_["per_minute"], t_["text"]) for t_ in s.tempo_marks] == [
        ("0", "3", 60.0, "Allegro"), ("9", "1", 180.0, "a tempo"), ("15", "4", 60.0, "Presto")]
    assert [(str(t_["at"]), t_["text"], str(t_.get("until"))) for t_ in s.tempo_texts] == [
        ("0", "Allegro", "None"), ("4", "poco rit.", "6"), ("9", "a tempo", "None"), ("15", "Presto", "None")]
    assert d["not_understood"] == {"slur stop without a start": 1}       # the slur into the repeated bar, second pass
    with tempfile.TemporaryDirectory() as tmp:                           # the model keeps all of it
        f = Path(tmp) / "s.json"
        s.save(f)
        assert Score.load(f).to_json() == s.to_json()


@test
def musicxml_container_and_refusals():
    import zipfile
    plain = (DATA / "mini.musicxml").read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        mxl = Path(tmp) / "mini.mxl"
        with zipfile.ZipFile(mxl, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
            z.writestr("score.xml", plain)
        a = musicxml.read_score(mxl, XML_PARTS, 1, None, XML_MOVEMENTS)
        ja, jb = a.to_json(), xml_mini().to_json()
        ja["source"] = jb["source"] = None
        assert ja == jb
        part = musicxml.read_score(mxl, XML_PARTS, 6, 8)                 # a range: the state before it is carried in
        assert part.part("clarinets").by_id()["clarinets:P3:6:1"].sounding == 60 and part.length == 12
        bad = Path(tmp) / "entities.musicxml"
        bad.write_bytes(plain.replace(b'"http://www.musicxml.org/dtds/partwise.dtd">',
                                      b'"http://www.musicxml.org/dtds/partwise.dtd" [<!ENTITY a "aaaa">]>'))
        for f, word in ((bad, "entities"),):
            try:
                musicxml.read_score(f, XML_PARTS)
                raise AssertionError("a document with its own entities was read")
            except musicxml.MusicXMLError as e:
                assert word in str(e)
        tw = Path(tmp) / "timewise.musicxml"
        tw.write_text('<?xml version="1.0"?><score-timewise version="4.0"/>', encoding="utf-8")
        try:
            musicxml.read_score(tw, XML_PARTS)
            raise AssertionError("score-timewise was read")
        except musicxml.MusicXMLError as e:
            assert "score-partwise" in str(e)
        try:
            musicxml.read_score(DATA / "mini.musicxml", [{"id": "x", "from": ["P9"]}])
            raise AssertionError("a missing part was accepted")
        except musicxml.MusicXMLError as e:
            assert "P9" in str(e)


@test
def musicxml_score_is_played():
    perf = interpret(xml_mini(), xml_settings(), "x")
    pairs = list(zip(perf.rows, perf.events))
    tm = perf.tempo
    assert perf.report["playability_errors"] == 0 and not perf.report["time"]["unhandled_tempo_texts"]
    close(tm.qpm_at(0.0), 180.0)
    assert 158.0 < tm.qpm_at(5.99) < 159.0                 # "poco rit.": to 0.88 x over its dashes
    close(tm.qpm_at(6.0), 180.0)                           # the rule ends with the dashes
    close(tm.qpm_at(9.0), 180.0)                           # "a tempo": the tempo before the ritardando
    close(tm.qpm_at(15.0), 240.0)                          # whole note = 60
    rit = perf.report["time"]["ritardandi"]
    assert len(rit) == 1 and rit[0]["text"] == "poco rit." and rit[0]["qn"] == 2.0
    f = perf.report["time"]["fermatas"][0]                 # the hold: the two beats every sign shares
    assert (f["held_from_qn"], f["end_qn"], f["written_qn"], f["stretch"]) == (9.0, 11.0, 2.0, 2.0)
    close(tm.seconds(11.0, "end") - tm.seconds(9.0), 2 * 2 / 3.0)
    assert checks.note_match(xml_mini(), perf)["ok"] and checks.tempo_check(xml_mini(), perf)["ok"]
    assert checks.fermata_check(xml_mini(), perf)["ok"]
    vn = of(pairs, "violins")
    assert vn[0][1].articulation == "pizzicato" and vn[1][1].articulation != "pizzicato"
    low = [e for r, e in vn if r["role"] == "chord_low"]
    assert sorted(int(e.pitch) for e in low) == [60, 67]   # the four-note chord, broken
    cl = of(pairs, "clarinets")
    strokes = [r for r, e in cl if r["role"] == "stroke" and r["bar"] == 7]
    assert len(strokes) == 6 + 8                           # six strokes to the first half note, eight to the second
    # "più f": a step (2 dB) above where the hairpin has brought the line (towards the f of the first ending; open
    # the second time, when the hairpin has no mark to arrive at)
    assert [r["mark_db"] for r, e in cl if r["key"] == "clarinets:P2:2:3/p1"] == [round(-11 + 10 * 2 / 3 + 2, 2)]
    assert [r["mark_db"] for r, e in cl if r["key"] == "clarinets:P2:2:3/p2"] == [-7.0]
    assert [r["mark_db"] for r, e in cl if r["key"] == "clarinets:P2:6:1"] == [3.0]             # sempre ff
    assert [int(e.pitch) for r, e in cl if r["key"].startswith("clarinets:P3:6:1")] == [60]


@test
def a_missing_instrument_does_not_fail_the_rest():
    cast = {"violins": {"instrument": "violone", "until_available": {"like": "violas", "range": [48, 60],
                                                                     "max_polyphony": 3}}}
    perf = interpret(xml_mini(), xml_settings(parts=cast), "x")
    rep = perf.report
    assert rep["not_available_yet"] == {"violins": "violone"} and rep["playability_errors"] == 0
    assert rep["playability_errors_of_missing_instruments"] > 0          # its provisional range is still checked
    part = rep["parts"]["violins"]
    assert not part["available"] and "violone" in part["not_available_yet"] and "violas" in part["not_available_yet"]
    assert {e.instrument for e in perf.events if e.track == "violins"} == {"violone"}      # written for the id to come
    assert rep["parts"]["clarinets"]["available"] and checks.note_match(xml_mini(), perf)["ok"]
    try:
        interpret(xml_mini(), xml_settings(parts={"violins": {"instrument": "violone"}}), "x")
        raise AssertionError("an unknown instrument with no stand-in was accepted")
    except Exception as e:  # noqa: BLE001
        assert "no stand-in" in str(e)


@test
def a_hold_over_silence_and_the_tempo_before_a_ritardando():
    s = xml_mini()
    for p in s.parts:                                      # empty the fermata bar: the hold is over rests now
        for n in [n for n in p.notes if 9 <= n.onset < 12]:
            if n.tie_from:
                p.by_id()[n.tie_from].tie_to = None
            p.notes.remove(n)
    f = s.fermatas[0]
    f.signs = [{**x, "on": "rest", "length": F(3) if x["length"] == 3 else F(2)} for x in f.signs]
    perf = interpret(s, xml_settings(), "x")
    rep = perf.report["time"]["fermatas"][0]
    assert rep["written_qn"] == 2.0 and rep["stretch"] == 2.0            # the rest every part shares, twice as long
    fc = checks.fermata_check(s, perf)
    assert fc["ok"] and fc["fermatas"][0].get("silent") and abs(fc["fermatas"][0]["hold_error_s"]) < 0.01, fc


@test
def beethoven_3_4_import_is_reproducible():
    cfg = json.loads((B5 / "import.json").read_text(encoding="utf-8"))["units"]["mvt3-4"]
    s = musicxml.read_score(B5 / cfg["source"], cfg["parts"], *cfg["measures"], cfg["movements"], name=cfg["source"])
    s.source.update({"piece": "beethoven-5", "unit": "mvt3-4"})
    saved = json.loads((B5 / "units" / "mvt3-4" / "score.json").read_text(encoding="utf-8"))
    assert s.to_json() == saved, "units/mvt3-4/score.json is not what the importer reads now: re-import it"
    assert s.note_count() == 34408 and len(s.parts) == 17 and len(s.bars) == 925 and s.length == 3242
    d = s.diagnostics
    assert d["file_measures"] == 1572 and d["measures_read"] == 822
    # every measure is as long as its time signature, but for the pickup and the bar the trio's repeat splits
    assert [(x["file_measure"], x["pass"], x["length_qn"]) for x in d["irregular_measures"]] == [
        (751, 1, "1"), (891, 1, "2"), (892, 1, "1"), (912, 1, "2"), (892, 2, "1")]
    assert [(r["from_measure"], r["to_measure"], r["bars"]) for r in s.repeats] == [(892, 912, 21), (1128, 1212, 85)]
    assert [m["id"] for m in s.movements] == ["III", "IV"] and s.movements[1]["start"] == 1180
    horns = s.part("horns").transposition_changes
    assert [(c["source_part"], c["semitones"], c["file_measure"]) for c in horns] == [
        ("P11", -9, 751), ("P11", -12, 1123), ("P12", -9, 751), ("P12", -12, 1123)]
    assert [(c["semitones"], c["file_measure"]) for c in s.part("clarinets").transposition_changes][:2] == [
        (-2, 751), (0, 1127)]
    assert len(s.fermatas) == 6 and len(s.tempo_marks) == 11 and d["jumps_not_taken"]


@test
def beethoven_3_4_tempi_holds_and_the_instruments_of_the_finale():
    score, perf, _cfg = _unit("mvt3-4")
    rep, tm = perf.report, perf.tempo
    # the five instruments of the finale exist since woodwinds v6 and the solo trombones: every part is played by a
    # real instrument (the stand-in mechanism itself is tested above with a made-up id)
    assert "not_available_yet" not in rep and rep["playability_errors"] == 0
    assert all(r["available"] for r in rep["parts"].values())
    for track, inst in (("piccolo", "piccolo"), ("contrabassoon", "contrabassoon"), ("alto_trombone", "trombone_alto"),
                        ("tenor_trombone", "trombone_tenor"), ("bass_trombone", "trombone_bass")):
        assert {e.instrument for e in perf.events if e.track == track} == {inst}, track
    # Beethoven's marks: dotted half = 96, half = 84, the scherzo's return, half = 84 again, whole = 112
    start4 = float(score.movements[1]["start"])
    for qn, qpm in ((30.0, 288.0), (start4 + 4, 168.0), (2130.0, 288.0), (2292.0, 168.0), (2912.0, 448.0)):
        close(tm.qpm_at(qn), qpm)
    marks = checks.tempo_check(score, perf)["marks"]
    assert len(marks) == 11 and max(abs(m["error"]) for m in marks) < 0.005
    # the six "poco ritard." of the scherzo, each back to tempo, and the accelerando into the Presto
    rit = rep["time"]["ritardandi"]
    assert [r["from"].split(" (")[0] for r in rit] == ["III bar 8", "III bar 18", "III bar 52", "III bar 246",
                                                        "III bar 256", "III bar 268", "IV bar 355"]
    assert all((r["qpm_from"], r["qpm_to"]) == (288.0, 253.44) for r in rit[:6])
    assert (rit[6]["qpm_from"], rit[6]["qpm_to"]) == (168.0, 448.0)
    close(tm.qpm_at(2910.0 - 18.0), (168.0 + 448.0) / 2, 0.5)            # half way through the nine bars
    holds = rep["time"]["fermatas"]
    assert [(h["at"].split(" (")[0], h["written_qn"], h["factor"]) for h in holds] == [
        ("III bar 9", 2.0, 3.0), ("III bar 19", 3.0, 3.0), ("III bar 53", 2.0, 3.0), ("III bar 247", 2.0, 3.0),
        ("III bar 257", 1.0, 3.0), ("IV bar 446", 4.0, 5.0)]
    fc = checks.fermata_check(score, perf)
    assert fc["ok"] and [bool(f.get("silent")) for f in fc["fermatas"]] == [False] * 4 + [True, False]
    # both repeats are played; the finale follows the scherzo without a break
    assert len(score.bars_of_source(142, None, "III")) == 2 and len(score.bars_of_source(84, None, "IV")) == 2
    assert len(score.bars_of_source(162, None, "III")) == 1 and len(score.bars_of_source(86, None, "IV")) == 1   # endings
    assert 252.0 < tm.seconds(start4) < 254.0 and 885.0 < max(e.start + e.duration for e in perf.events) < 895.0
    parts = rep["parts"]
    assert parts["violins1"]["counts"]["octave_moved"] == 4 and parts["basses"]["counts"]["octave_moved"] == 27
    # two slips of the file, corrected by errata and listed: a B sharp in the flute, two grace notes of violin I
    assert [(e["note"], e["was"], e["pitch"]) for e in rep["errata"]] == [
        ("flutes:P2:1169:3/p1", "B#5=84", "C#6=85"), ("flutes:P2:1169:3/p2", "B#5=84", "C#6=85"),
        ("violins1:P19:1008:1", "B#3=60", "B3=59"), ("violins1:P19:1008:2", "C4=60", "D4=62")]
    played = {r["key"]: int(e.pitch) for r, e in zip(perf.rows, perf.events)}
    assert [played[k] for k in ("flutes:P2:1169:3/p1", "flutes:P2:1169:3/p2", "violins1:P19:1008:1",
                                "violins1:P19:1008:2", "violins1:P19:1008:3")] == [85, 85, 59, 62, 67]
    assert not verify.odd_spellings(score)[:-1] and verify.odd_spellings(score)[-1]["written"] == "Cb4"   # after them
    assert parts["horns"]["counts"]["unison_merged"] == 248 and parts["violins1"]["max_simultaneous"] <= 3
    from perform.piece import sections_from_marks
    assert [s_["name"] for s_ in sections_from_marks(score, tm)] == ["III. Scherzo: Allegro", "IV. Allegro"]
    import tomllib
    from perform.piece import unit_meta
    piece = tomllib.loads((B5 / "piece.toml").read_text(encoding="utf-8"))
    metas = {u["id"]: unit_meta(piece, u, *(_unit(u["id"])[:2]), _cfg) for u in piece["units"] if u["id"] != "mvt1"}
    assert "MuseScore" in metas["mvt3-4"]["source"] and "Mutopia" in metas["mvt2"]["source"]    # a unit's own source
    assert set(metas["mvt3-4"]["instruments"]) >= {"piccolo", "tenor_trombone"}


@test
def beethoven_3_4_is_read_as_printed():
    import importlib.util
    spec = importlib.util.spec_from_file_location("b5_compare_sources", B5 / "compare_sources.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    icfg = json.loads((B5 / "import.json").read_text(encoding="utf-8"))
    t = mod.truth_check(icfg["source_check"], icfg["units"]["mvt3-4"]["parts"])
    assert t["ok"] and t["staff_bars"] == 986 and t["note_heads"] == 875 and t["bars"] == [1, 65], t
    # places to proofread, found without a second source: a spelling nobody shares, a line that leaves its double
    # (in the score as the file has it: interpretation.json corrects the first three when it is played)
    score = Score.load(B5 / "units" / "mvt3-4" / "score.json")
    odd = [(d["where"].split(" (")[0], d["part"], d["written"], d["grace"]) for d in verify.odd_spellings(score)]
    assert odd == [("III bar 258", "violins1", "B#3", True), ("IV bar 43, pass 1", "flutes", "B#5", False),
                   ("IV bar 43, pass 2", "flutes", "B#5", False), ("IV bar 118", "violins2", "Cb4", False)], odd
    alone = verify.alone_without(score, "cellos", "basses")
    assert alone["doubled_share"] > 0.7 and max(r["bars"] for r in alone["runs"]) == 78
    assert all({"where", "pitch_by_line", "odd_lines"} <= set(d) for d in verify.doubling_outliers(score))
    # this edition leaves the double basses out of a tutti of movement I: the same measure finds it
    cfg = icfg["source_check"]
    two = [c for c in icfg["units"]["mvt3-4"]["parts"] if c["id"] in ("cellos", "basses")]
    first = musicxml.read_score(B5 / cfg["file"], two, *cfg["units"]["mvt1"]["measures"])
    gap = verify.alone_without(first, "cellos", "basses")
    assert gap["doubled_share"] < 0.65 and any("score bar 32, pass 1" in r["from"] and r["bars"] == 25
                                               for r in gap["runs"]), gap          # the tutti of bars 44-56 is in it


@test
def the_two_editions_of_movements_1_and_2():
    icfg = json.loads((B5 / "import.json").read_text(encoding="utf-8"))
    cfg = icfg["source_check"]
    parts = icfg["units"]["mvt3-4"]["parts"]
    want = {"mvt1": (11006, 10634), "mvt2": (7010, 6748)}
    for u, spec in cfg["units"].items():
        mut = Score.load(B5 / "units" / u / "score.json")
        ids = {p.id for p in mut.parts}
        ms = musicxml.read_score(B5 / cfg["file"], [c for c in parts if c["id"] in ids], *spec["measures"])
        assert len(ms.bars) == len(mut.bars) and not ms.diagnostics["not_understood"]
        r = verify.compare_scores(mut, ms, bar_shift_b=spec["bar_shift"], names=("mutopia", "musescore"))
        assert (r["notes_compared"], r["identical"]) == want[u], (u, r["notes_compared"], r["identical"])
        assert r["parts"]["timpani"]["identical"] >= r["parts"]["timpani"]["notes_compared"] - 5
        verify.judge(mut, ms, r, bar_shift_b=spec["bar_shift"], names=("mutopia", "musescore"))
        assert all(d["right"] in ("mutopia", "musescore", "cannot tell") and d["evidence"] for d in r["listing"])
        if u == "mvt1":                                    # bar 20: A flat in the augmented sixth, not A
            d = [x for x in r["listing"] if x["part"] == "violins1" and x["mutopia"] and x["mutopia"]["bar"] == 20][0]
            assert d["right"] == "musescore" and d["musescore"]["pitch"] == 56
            a2 = verify.a2_rule_check(mut, ms, spec["bar_shift"])
            assert a2["bassoons"]["both players"] == a2["bassoons"]["a2_notes"] == 47


# ---------------------------------------------------------------------------------------------- with the libraries
@test
def instrument_snapshot_is_current():
    if not libraries():
        raise Skip("the sample libraries are missing")
    from perform import instruments
    assert not instruments.differences(), instruments.differences()


@test
def the_instruments_accept_the_events():
    if not libraries():
        raise Skip("the sample libraries are missing")
    from core.registry import create
    perf, _ = play(humanize={"timing_ms": 6.0, "level_db": 0.5})
    for track in ("clarinets", "cellos"):
        evs = sorted([e for e in perf.events if e.track == track], key=lambda e: (e.start, e.pitch))
        assert create(evs[0].instrument).problems(evs) == [], track


@test
def loud_short_strokes_are_played_marcato_where_the_short_samples_end():
    """The violins' spiccato cannot reach ff, the violas' can: only the violins' loud short strokes become marcato,
    the form of the unit names its sections, and the keys the notation hides are shown."""
    from perform import response
    from perform.piece import unit_meta
    import tomllib
    model, ff, f_ = LoudnessModel(), settings.DEFAULTS["levels_db"]["ff"], settings.DEFAULTS["levels_db"]["f"]
    limit = settings.DEFAULTS["dynamics"]["marcato_above_db"]
    assert model.velocity("violins", "staccato", 74, ff)[1] > limit            # short of ff by more than the limit
    assert model.velocity("violins", "marcato", 74, ff - response.marcato_offset("violins"))[1] == 0.0
    assert model.velocity("violins", "staccato", 74, f_)[1] <= limit           # f is within the spiccato's reach
    assert model.velocity("violas", "staccato", 67, ff)[1] == 0.0
    score, perf, cfg = _unit("mvt3-4")
    parts = perf.report["parts"]
    v1, va = (parts[p]["loud_short_strokes_played_marcato"] for p in ("violins1", "violas"))
    assert 1000 < v1["events"] < v1["of_short_strokes"] and va["events"] == 0
    row = {r["key"]: r for r in perf.rows}
    short = [e for r, e in zip(perf.rows, perf.events) if r["part"] == "violins1" and e.duration < 0.2
             and e.articulation in ("marcato", "staccato") and r["role"] in ("note", "stroke")]
    assert {e.articulation for e in short} == {"marcato", "staccato"} and row
    # every short marcato stroke is louder than every level a spiccato can reach, and the other way round
    lv = {a: [r["level_db"] for r, e in zip(perf.rows, perf.events) if r["part"] == "violins1" and e.duration < 0.2
              and e.articulation == a and r["role"] in ("note", "stroke")] for a in ("marcato", "staccato")}
    assert max(lv["staccato"]) < min(lv["marcato"]) + 3.0 and float(np.mean(lv["marcato"])) > float(np.mean(lv["staccato"])) + 3.0
    piece = tomllib.loads((B5 / "piece.toml").read_text(encoding="utf-8"))
    meta = unit_meta(piece, next(u for u in piece["units"] if u["id"] == "mvt3-4"), score, perf, cfg)
    assert [s["letter"] for s in meta["sections"]] == list("STSBEEDSRCP")
    assert meta["sections"][0]["start_s"] == 0.5 and meta["sections"][-1]["title"] == "IV. Presto"
    assert all(a["end_s"] == b["start_s"] for a, b in zip(meta["sections"], meta["sections"][1:]))
    assert [k["key"] for k in meta["key_changes"]] == ["C minor", "C major", "C minor", "C major", "C minor", "C major"]
    assert meta["key_changes"][2]["start_s"] == meta["sections"][2]["start_s"]          # the scherzo's return


@test
def the_instruments_accept_beethoven_3_4():
    if not libraries():
        raise Skip("the sample libraries are missing")
    from core.registry import available, create
    _score, perf, _cfg = _unit("mvt3-4")
    have = available()
    for track in sorted({e.track for e in perf.events}):
        evs = sorted([e for e in perf.events if e.track == track], key=lambda e: (e.start, e.pitch))
        if evs[0].instrument not in have:
            assert track in perf.report["not_available_yet"], track
            continue
        assert create(evs[0].instrument).problems(evs) == [], track


@test
def marked_dynamics_come_out_at_their_loudness():
    if not libraries():
        raise Skip("the sample libraries are missing")
    from core.analysis import lufs_momentary_max
    from core.events import NoteEvent
    from core.registry import create
    m = LoudnessModel()
    marks = settings.DEFAULTS["levels_db"]
    for inst, pitch in (("violins", 67), ("oboe", 74), ("horns", 60)):
        got = []
        for k in ("pp", "p", "f", "ff"):
            v = m.velocity(inst, "sustain", pitch, marks[k])[0]
            audio = create(inst).render([NoteEvent(pitch, 0.1, 2.0, v, "sustain")], seed=1)
            got.append(float(lufs_momentary_max(audio)) - (-20.0 + marks[k]))
        assert all(abs(x) <= 2.5 for x in got), (inst, [round(x, 1) for x in got])     # each mark, on each instrument


if __name__ == "__main__":
    bad = [r for r in results if r[1] == "FAIL"]
    skipped = [r for r in results if r[1] == "skip"]
    print(f"\n{len(results) - len(bad) - len(skipped)} passed, {len(skipped)} skipped, {len(bad)} failed")
    sys.exit(1 if bad else 0)
