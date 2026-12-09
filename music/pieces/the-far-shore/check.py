"""The Far Shore, the check step. Exits 1 on any failure; writes check_report.json next to this file.

    python music/pieces/the-far-shore/check.py        (or: python music/vo.py check the-far-shore)

Nobody hears the piece while it is written, so what the score intends is written down here as something that can
fail (run the score step first):
  1. what holds for any composed piece (music/compose/checks.py): events.json is what score.py writes, the score
     built twice gives the same events, 0 playability errors by every instrument's own rules, the form, a chord
     for every bar, piece.toml's length, who plays in which section, humanization;
  2. the rules this piece sets itself from the instruments' READMEs (the weak spots it writes around);
  3. the two ideas: the call (up a fourth, a step, a fourth) sounds in every section, and the theme's head is
     stated where the README says it is, in major, in minor and as a gigue;
  4. the orchestration and the dynamics as written: who is there, section by section, and how loud they are asked
     to play (marks, turned back from velocities by the measured tables).
The loudness of the finished mix against this is measured after the mix: analysis.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

import score as score_mod  # noqa: E402
from compose.checks import Check  # noqa: E402

# who plays in which section (rehearsal letters, as in score.py and README.md)
PLAYS = {
    "violins1": "ABCDEGH", "violins2": "ACDEGH", "violas": "ABCDEFGH", "cellos": "ABCDEFGH", "basses": "ABCDEFGH",
    "solo_violin": "FH", "solo_cello": "BFH",
    "flutes": "ACDEG", "oboes": "CDEG", "clarinets": "ABCDEG", "bassoons": "CDEG",
    "horns": "ACDEGH", "trumpets": "DEG", "trombones": "DEG", "tuba": "DEG",
    "timpani": "CDEGH", "cymbals": "DEG", "bass_drum": "DEG",
    "harp": "ABCDFGH", "celesta": "AFH", "glockenspiel": "G", "bells": "GH", "choir": "FGH",
}
CALL = (5, 2, 5)                                              # up a fourth, a step, a fourth
HEAD_MAJOR = (-3, 1, 2, 2, -2, -3, -4)                        # A F# G A B A F# D
HEAD_MAJOR_2 = (-3, 3, 2, 3, -1, -2, -4)                      # A F# A B D C# B G: the second phrase
HEAD_MINOR = (-4, 2, 2, 1, -1, -4, -3)                        # A F G A Bb A F D


RINGING = ("harp", "celesta", "glockenspiel", "bells")         # their notes ring on: a line is the order of the strokes


def lines(events, ringing: bool = False) -> list[list]:
    """A track's notes as lines. The events do not say which voice a note belongs to, so a note continues the line
    that ended last before it (within 2.5 s; the nearest in pitch if two ended together) and a note that finds
    none begins a line: the notes of a chord are several lines. ringing: a struck or plucked note is over, for
    this purpose, when the next one is struck."""
    open_: list[list] = []
    for e in sorted(events, key=lambda e: (e.start, e.pitch)):
        best, rank = None, None
        for ln in open_:
            last = ln[-1]
            end = min(last.end, last.start + 0.08) if ringing else last.end
            if end - 0.06 <= e.start and e.start - end < 2.5:
                r = (-round(end / 0.05), abs(last.pitch - e.pitch))
                if rank is None or r < rank:
                    best, rank = ln, r
        if best is None:
            open_.append([e])
        else:
            best.append(e)
    return open_


def find(events, pattern, ringing: bool = False) -> list[float]:
    """Where an interval pattern begins (seconds), in any line of a track."""
    out = []
    for ln in lines(events, ringing):
        ps = [round(e.pitch) for e in ln]
        for i in range(len(ps) - len(pattern)):
            if all(ps[i + k + 1] - ps[i + k] == d for k, d in enumerate(pattern)):
                out.append(ln[i].start)
    return sorted(set(round(t, 2) for t in out))


def main() -> int:
    c = Check(HERE, score_mod.build)
    check, by, secs = c.check, c.by, c.sections

    # 1. what holds for any composed piece
    c.general(bars=score_mod.BARS, seconds=(360.0, 420.0), plays=PLAYS)
    c.keys(["D major", "F major", "A-flat major", "D minor", "B-flat major", "D major"], "the key plan")
    c.metre([[1, 4, 4], [33, 6, 8], [93, 4, 4]], "4/4, 6/8 from bar 33 (Under Sail, The Storm), 4/4 from bar 93")

    # 2. this piece's own rules, from the instruments' READMEs
    c.highest("violins1", "E6", "first violins at or below E6 (C#6 and above is one recording pitched up)")
    c.highest("violins2", "E6", "second violins at or below E6")
    c.highest("solo_violin", "C7", "solo violin inside its recorded range (to C7)")
    c.one_at_a_time("solo_violin", "solo violin: one note at a time")
    c.one_at_a_time("solo_cello", "solo cello: one note at a time")
    c.highest("horns", "D5", "horns at or below D5")
    c.highest("trumpets", "B5", "trumpets at or below B5 (D6 is a recording pitched up)")
    c.highest("trombones", "G4", "trombones at or below G4 (above it every note is transposed)")
    c.lowest("tuba", "A1", "tuba at A1 or above (D1 to G1 rest on one unsteady take)")
    c.lowest("flutes", "A4", "flutes at A4 or above (the low flute is weak and breathy)")
    c.highest("flutes", "Bb6", "flutes at or below B-flat 6")
    # a timpanist has four drums and needs time to retune one
    drums = sorted((e.start, round(e.pitch)) for e in by["timpani"])
    most = max(len({p for t, p in drums if t0 <= t < t0 + 6.0}) for t0, _ in drums)
    check("timpani: never more than four pitches inside six seconds (four drums, and time to retune)", most <= 4, most)
    # nobody blows or sings one note longer than this
    wind = ("flutes", "oboes", "clarinets", "bassoons", "horns", "trumpets", "trombones", "tuba", "choir")
    longest = {t: round(max(e.duration for e in by[t]), 1) for t in wind}
    check("winds, brass and choir: no note longer than 12 s", max(longest.values()) <= 12.0, longest)
    choir_parts = {e.params.get("part") for e in by["choir"]}
    check("every note of the choir names its part", choir_parts <= {"S", "A", "T", "B"} and len(choir_parts) == 4,
          sorted(str(p) for p in choir_parts))

    # 3. the two ideas
    def letters_of(times: list[float]) -> str:
        return "".join(sec["letter"] for sec in secs if any(sec["start_s"] - 0.1 <= t < sec["end_s"] - 0.1 for t in times))

    calls = {t: find(by[t], CALL, t in RINGING) for t in by}
    where = {t: letters_of(v) for t, v in calls.items() if v}
    c.note("the_call", {t: {"statements": len(calls[t]), "sections": where[t]} for t in where})
    in_sections = "".join(sorted(set("".join(where.values()))))
    check("the call (up a fourth, a step, a fourth) sounds in every section", in_sections == "ABCDEFGH",
          {"sections": in_sections, "statements": sum(len(v) for v in calls.values())})
    check("the call opens the piece on the harp and closes it on the solo violin",
          "A" in where.get("harp", "") and "H" in where.get("solo_violin", "") and "A" in where.get("horns", ""),
          {t: where.get(t) for t in ("harp", "horns", "flutes", "solo_violin", "celesta")})
    heads = {t: find(by[t], HEAD_MAJOR) for t in by}
    major = {t: letters_of(v) for t, v in heads.items() if v}
    minor = {t: letters_of(v) for t, v in ((t, find(by[t], HEAD_MINOR)) for t in by) if v}
    second = {t: letters_of(v) for t, v in ((t, find(by[t], HEAD_MAJOR_2)) for t in by) if v}
    c.note("the_theme", {"head_in_major": major, "head_in_minor": minor, "second_phrase": second})
    check("the theme's head: solo cello (B), violins (C), flute as a gigue (D), solo violin (F), everyone (G)",
          major.get("solo_cello", "").startswith("B") and "C" in major.get("violins1", "") and "D" in major.get("flutes", "")
          and "F" in major.get("solo_violin", "") and "G" in major.get("violins1", "") and "G" in major.get("violins2", ""),
          major)
    check("the theme in D minor at half speed: trombones and horns in the storm",
          minor.get("trombones") == "E" and minor.get("horns") == "E", minor)
    check("the second phrase: the cello in B, in the stillness and in the coda; the trumpets at the landfall",
          second.get("solo_cello") == "BFH" and "G" in second.get("trumpets", ""), second)

    # 4. the orchestration and the dynamics as written
    table = c.table
    sounding = {sec["letter"]: sum(1 for t in PLAYS if table[t][sec["letter"]] > 3) for sec in secs}
    c.note("tracks_per_section", sounding)
    print("  tracks per section: " + "  ".join(f"{k} {v}" for k, v in sounding.items()))
    check("orchestration: the landfall has the most of the orchestra, the cello's first statement and the "
          "stillness the fewest", sounding["G"] == max(sounding.values()) and sounding["G"] >= 20
          and max(sounding["B"], sounding["F"]) <= 8 and min(sounding["D"], sounding["E"]) >= 15, sounding)
    # a velocity is not a loudness across instruments: turn it back into dB re the reference with the same
    # tables the score used, then compare sections
    def written(tracks, letter: str):
        lv = []
        for t in tracks:
            for e in c.within(t, letter):
                art = e.articulation
                lv.append(score_mod.MODEL.level(e.instrument, art, e.pitch, e.velocity))
        return round(float(np.mean(lv)), 1) if lv else None

    strings = ("violins1", "violins2", "violas", "cellos", "basses")
    brass = ("horns", "trumpets", "trombones", "tuba")
    arc = {"strings": {sec["letter"]: written(strings, sec["letter"]) for sec in secs},
           "brass": {sec["letter"]: written(brass, sec["letter"]) for sec in secs},
           "choir": {sec["letter"]: written(("choir",), sec["letter"]) for sec in secs}}
    c.note("written_dynamics_db", arc)
    for k, row in arc.items():
        print(f"  written, {k:<8} (dB re the reference): " + "  ".join(f"{a} {v}" for a, v in row.items() if v is not None))
    st, br, chv = arc["strings"], arc["brass"], arc["choir"]
    check("written arc, strings: dawn, stillness and coda the softest, the storm and the landfall the loudest",
          max(st["A"], st["F"], st["H"]) < min(st[k] for k in "BCDEG") and min(st["E"], st["G"]) > max(st[k] for k in "ABCDFH"),
          st)
    check("written arc, brass: storm and landfall above everything before them", min(br["E"], br["G"]) > max(br["A"], br["C"], br["D"]), br)
    check("written arc, choir: it hums in the stillness and the coda and sings out at the landfall",
          chv["G"] - max(chv["F"], chv["H"]) >= 8.0, chv)
    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
