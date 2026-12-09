"""Lemon Street, the check step. Exits 1 on any failure; writes check_report.json next to this file.

    python music/pieces/lemon-street/check.py        (or: python music/vo.py check lemon-street)

Checks (run the score step first):
  1. events.json is what score.py writes now, and writing it twice gives the same events (determinism);
  2. every track passes its instrument's OWN problems() (ranges, articulations, polyphony, the guitar's strings):
     0 playability errors;
  3. the form: 99 bars, 3 to 4 minutes, the sections cover every bar once, two keys, the 2/4 bar is where the
     score says, the tempo map has the intro, the bossa, the swing, the last head and the ritardando;
  4. the rules this piece sets itself from the instruments' READMEs (the weak spots it writes around): the tenor
     stays in its keyed range (no altissimo) and is never louder than one note at a time; the vibraphone stays on
     its own bars (A3 and up); the bass never goes below C1; the Rhodes stays under the velocity where its bark sets
     in; the brush tap stays under the velocity where the kit's limiter starts; every guitar chord names its strings;
     the tenor has room to breathe; the one drummer has time to change between brushes and sticks;
  5. who plays where: each track sounds in the sections it is meant to and rests in the others;
  6. the dynamics as written: the tenor's own dynamics from section to section (the heads rise, the last head
     is the top, the tag falls), the accompaniment's (the bridge is the soft place) and how many of the band play;
  7. humanization is present and small (onsets against the written grid, per track).
The loudness of the finished mix against this arc is measured after the mix: analysis.py.
What holds for any composed piece (1, 2, most of 3, 5, 7, and the helpers behind the breathing and the stick changes)
is the kit's: music/compose/checks.py, which grew out of this file.
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/
sys.path.insert(0, str(HERE))

import score as score_mod  # noqa: E402
from compose.checks import Check  # noqa: E402

# who plays in which section (rehearsal letters, as in score.py and README.md)
PLAYS = {
    "sax": "CDEFHIJK", "vibes": "ADEFGIJK", "guitar": "ABCDEFGHIJK", "rhodes": "BCDEFHIJK", "bass": "BCDEFGHIJK",
    "brushes": "BCDEFK", "sticks": "GHIJK",
}


def main() -> int:
    c = Check(HERE, score_mod.build)                         # the score built now, its events and meta, the report
    check, by, secs = c.check, c.by, c.sections

    # 1. the file on disk and determinism; 2. playability by each instrument's own rules
    c.files()
    c.playable()

    # 3. the form
    c.bars(score_mod.BARS)
    c.length(180.0, 240.0, "length of the music is 3 to 4 minutes")
    c.sections_cover()
    c.keys(["F major", "G major"], "two keys")
    c.metre([[1, 4, 4], [75, 2, 4], [76, 4, 4]], "one bar of 2/4 (bar 75)")
    c.tempi([72, 76, 124, 126, 132], "tempo map: intro, bossa, swing, last head, the end")
    c.harmony_covers()
    c.piece_toml_length()

    # 4. this piece's own rules, from the instruments' READMEs
    c.pitch_range("sax", "Ab2", "E5", "tenor inside its keyed range Ab2-E5 (no altissimo)")
    c.one_at_a_time("sax", "tenor: one note at a time")
    c.lowest("vibes", "A3", "vibraphone on its own bars (A3 and up; F3-G#3 are the A3 bar played down)")
    c.lowest("bass", "C1", "bass at C1 or above (A0 and B0 are a string tuned down)")
    c.loudest("rhodes", 103, "Rhodes under velocity 103 (where its bark sets in with a step)")
    c.loudest("brushes", 88, "brush taps under velocity 88 (where the kit's limiter starts on them)",
              where=lambda e: round(e.pitch) == 38 and e.articulation == "hit")
    # a wind player breathes: the longest stretch of saxophone without a rest of 0.2 s
    c.breath("sax", 9.0, name="tenor: never more than 9 s without a breath (a rest of 0.2 s or more)")
    # one drummer: time to put the brushes down and pick the sticks up (and back); the feet may go on
    c.changeover("brushes", "sticks", 0.6, "one drummer: 0.6 s or more to change between brushes and sticks",
                 ignore=(35, 36, 44, 64))
    chords = defaultdict(list)
    for e in by["guitar"]:
        chords[round(e.start, 4)].append(e)
    unnamed = sum(1 for evs in chords.values() if len(evs) >= 4 and any("string" not in (e.params or {}) for e in evs))
    check("every guitar grip of four or more notes names its strings", unnamed == 0, unnamed)

    # 5. who plays where (up to three notes in a section a track rests in are a pick-up)
    table = c.plays(PLAYS)

    # 6. the dynamics as written. Velocity is not loudness across instruments (and the mix has gains), so the
    # arc is checked where it means something: the tenor's own dynamics from section to section, the
    # accompaniment's inside the head, and how many of the band play.
    sax_arc = {k: c.mean_velocity("sax", k) for k in "CDEFHJK"}
    comp_arc = {k: c.mean_velocity(["rhodes", "bass"], k) for k in "CDEFJK"}
    playing = {sec["letter"]: sum(1 for t in PLAYS if table[t][sec["letter"]] > 3 and t != "sticks"
                                  or (t == "sticks" and table[t][sec["letter"]] > 3 and table["brushes"][sec["letter"]] <= 3))
               for sec in secs}
    c.note("written_dynamics", {"sax_mean_velocity": sax_arc, "rhodes_and_bass_mean_velocity": comp_arc,
                                "players_per_section": playing})
    print("  written dynamics, tenor (mean velocity): " + "  ".join(f"{k} {v:.0f}" for k, v in sax_arc.items()))
    print("  written dynamics, Rhodes and bass:       " + "  ".join(f"{k} {v:.0f}" for k, v in comp_arc.items()))
    print("  players per section:                     " + "  ".join(f"{k} {v}" for k, v in playing.items()))
    check("written arc, tenor: the heads rise (A1 < A2 < A3 < the last head)",
          sax_arc["C"] < sax_arc["D"] < sax_arc["F"] < sax_arc["J"], [sax_arc[k] for k in "CDFJ"])
    check("written arc, tenor: soft under the guitar in the bridge, loud in its solo, falling in the tag",
          sax_arc["E"] < sax_arc["C"] and sax_arc["F"] < sax_arc["H"] < sax_arc["J"] and sax_arc["K"] < sax_arc["F"],
          [sax_arc[k] for k in "EHK"])
    check("written arc, accompaniment: the bridge is the soft place inside the head, the last head the loud one",
          comp_arc["E"] < min(comp_arc["C"], comp_arc["D"], comp_arc["F"]) and comp_arc["J"] > comp_arc["F"]
          and comp_arc["K"] < comp_arc["J"], comp_arc)
    check("orchestration: two players open the piece, the whole band of six plays the last head",
          playing["A"] == 2 and playing["J"] == 6 and playing["G"] == 4, playing)

    # 7. humanization: the kit moves onsets a few milliseconds, never by a wrong note's worth
    c.humanization()

    return c.finish()                                        # writes check_report.json; 1 if anything failed


if __name__ == "__main__":
    sys.exit(main())
