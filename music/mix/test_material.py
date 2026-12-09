"""Test material for the mix/export chain while the real score is still being written.

    python music/mix/test_material.py [--jobs 3] [--force]

Writes a 16-bar (40 s) D-minor sketch that uses every instrument id (intro 1-4, build 5-8, climax 9-12,
resolution 13-16, with notes that ring across the loop end) plus four short stinger sketches, in the same
events format as music/score/ (meta: length_seconds, loop_end_seconds, sections, stems), and renders them
with music/render.py into music/mix/_work/ (theme/tracks, stingers/<name>/tracks). Nothing outside _work/.
This is NOT the theme: it only has to exercise the chain (loop fold, seating, hall, stems, dynamics, arc).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

MIX = Path(__file__).resolve().parent
MUSIC = MIX.parent
ROOT = MUSIC.parent
sys.path.insert(0, str(MUSIC))

from core import SEC_PER_BEAT  # noqa: E402
from core.events import NoteEvent, humanize, save_events  # noqa: E402
from core.registry import create  # noqa: E402

WORK = MIX / "_work"
BARS = 16
CHORDS = [  # per bar (cycle of 4): upper voicing, root for the bass
    {"name": "Dm", "tones": [62, 65, 69], "root": 38},
    {"name": "Gm", "tones": [62, 67, 70], "root": 43},
    {"name": "Bb", "tones": [62, 65, 70], "root": 34},
    {"name": "A", "tones": [61, 64, 69], "root": 33},
]
HEAD = [(0, 0.0, 2.0), (7, 2.0, 1.0), (8, 3.0, 0.5), (7, 3.5, 0.5)]           # D A Bb A, relative to D
MOTIF = HEAD + [(5, 4.0, 1.5), (3, 5.5, 0.5), (2, 6.0, 1.0), (-1, 7.0, 1.0), (0, 8.0, 4.0)]


class Score:
    def __init__(self):
        self.ev: list[NoteEvent] = []

    def add(self, track, inst, pitch, beat, dur, vel, art="sustain", expr=None, params=None):
        self.ev.append(NoteEvent(pitch=pitch, start=beat, duration=dur, velocity=vel, articulation=art,
                                 expr=expr, params=params or {}, track=track, instrument=inst))


def chord(bar):
    return CHORDS[(bar - 1) % 4]


def b0(bar):
    return (bar - 1) * 4.0


def theme() -> Score:
    s = Score()
    # ---------------- intro (1-4): pad, felt piano, choir hum, celesta motif, low cello
    for bar in range(1, 5):
        c = chord(bar)
        for p in c["tones"]:
            s.add("synth_pad", "synth_pad", p - 12, b0(bar), 3.92, 58, "pad")
        for k, p in enumerate([c["root"] + 12, c["tones"][0], c["tones"][1], c["tones"][2], c["tones"][1], c["tones"][0] + 12, c["tones"][2], c["tones"][1]]):
            s.add("piano_felt", "piano_felt", p, b0(bar) + k * 0.5, 0.9, 55 + (k % 3) * 4)
        for p in [c["root"] + 12, c["tones"][0] - 12 + 12]:
            s.add("choir", "choir", p if p >= 40 else p + 12, b0(bar), 3.92, 55, "mmm")
        s.add("cellos", "cellos", c["root"] + 12 if c["root"] + 12 >= 36 else c["root"] + 24, b0(bar), 3.92, 60,
              expr=[[0.0, 0.7], [1.2, 1.0], [2.4, 0.8]])
    for (iv, bt, ln) in HEAD:
        s.add("celesta", "celesta", 74 + iv, b0(2) + bt, ln, 78)
        s.add("celesta", "celesta", 74 + iv, b0(4) + bt, ln, 72)
    # ---------------- build (5-8): strings tremolo, horns pad, arp, taiko, clarinet/bassoon, harp, riser, timp roll
    for bar in range(5, 9):
        c = chord(bar)
        g = (bar - 5) / 3.0
        vel = int(70 + 25 * g)
        cres = [[0.0, 0.75], [2.5, 1.0]]
        for p in c["tones"][1:]:
            s.add("violins1", "violins", p + 12, b0(bar), 3.92, vel, "tremolo", expr=cres)
        s.add("violins2", "violins", c["tones"][0], b0(bar), 3.92, vel, "tremolo", expr=cres)
        s.add("violas", "violas", c["tones"][0] - 5 if c["tones"][0] - 5 >= 48 else c["tones"][0], b0(bar), 3.92, vel - 4, "sustain", expr=cres)
        s.add("cellos", "cellos", c["root"] + 12, b0(bar), 2.0, vel)
        s.add("cellos", "cellos", c["root"] + 19, b0(bar) + 2, 2.0, vel - 6)
        s.add("basses", "basses", c["root"], b0(bar), 3.92, vel - 4)
        for p in [c["tones"][0] - 12, c["tones"][1] - 12, c["tones"][2] - 12]:
            s.add("horns", "horns", p, b0(bar), 3.92, vel - 10)
        for k in range(16):
            s.add("synth_arp", "synth_arp", [c["tones"][0], c["tones"][1], c["tones"][2], c["tones"][1] + 12][k % 4], b0(bar) + k * 0.25, 0.25, 62 + int(12 * g), "arp")
        s.add("synth_sub", "synth_sub", c["root"] if c["root"] >= 24 else c["root"] + 12, b0(bar), 3.9, 85, "sub")
        s.add("clarinet", "clarinet", c["tones"][1] - 12 + 12, b0(bar), 3.92, vel - 8)
        s.add("bassoon", "bassoon", c["root"] + 12 if c["root"] + 12 >= 34 else c["root"] + 24, b0(bar), 3.92, vel - 8)
        for k in range(8):
            s.add("harp", "harp", [c["root"] + 24, c["tones"][0], c["tones"][1], c["tones"][2]][k % 4] + (12 if k >= 4 else 0), b0(bar) + k * 0.5, 1.0, 72 + (6 if k % 4 == 0 else 0))
        for k in range(8):
            key = 36 if k % 4 == 0 else 38
            s.add("taiko", "taiko", key, b0(bar) + k * 0.5, 0.3, int(70 + 25 * g + (12 if k % 4 == 0 else 0)), "hit")
        s.add("taiko", "taiko", 39, b0(bar) + 3.75, 0.1, 80, "hit")
        s.add("snare", "snare", 38, b0(bar) + 3.0, 1.0, int(50 + 30 * g), "roll", expr=[[0.0, 0.4], [0.6, 1.0]])
    s.add("flute", "flute", 81, b0(7), 8.0, 70, expr=[[0.0, 0.5], [5.0, 1.0]])
    s.add("fx", "fx", 60, b0(7), 8.0, 90, "swell")
    s.add("timpani", "timpani", 38, b0(8), 4.0, 100, "roll", expr=[[0.0, 0.3], [2.4, 1.0]])
    s.add("cymbals", "cymbals", 51, b0(8), 4.0, 95, "swell")
    # ---------------- climax (9-12): tutti, leitmotif in violins/horns/flute/glock, brass chords, drums, choir aah
    for bar in range(9, 13):
        c = chord(bar)
        for p in c["tones"]:
            s.add("choir", "choir", p, b0(bar), 3.95, 108, "aah")
            s.add("trombones", "trombones", p - 12, b0(bar), 3.8, 104, "marcato" if bar == 9 else "sustain")
        s.add("choir", "choir", c["root"] + 12, b0(bar), 3.95, 100, "aah")
        s.add("violins2", "violins", c["tones"][1] + 12, b0(bar), 3.92, 104)
        s.add("violas", "violas", c["tones"][0], b0(bar), 3.92, 104)
        s.add("tuba", "tuba", c["root"] if c["root"] >= 26 else c["root"] + 12, b0(bar), 3.8, 100)
        s.add("basses", "basses", c["root"], b0(bar), 2.0, 104)
        s.add("basses", "basses", c["root"] + 12, b0(bar) + 2, 2.0, 100)
        s.add("cellos", "cellos", c["root"] + 12, b0(bar), 1.0, 104, "staccato")
        s.add("cellos", "cellos", c["root"] + 19, b0(bar) + 1, 1.0, 100, "staccato")
        s.add("cellos", "cellos", c["root"] + 24, b0(bar) + 2, 2.0, 104)
        s.add("bassoon", "bassoon", c["root"] + 12 if c["root"] + 12 >= 34 else c["root"] + 24, b0(bar), 3.92, 100)
        for k in range(16):
            s.add("synth_arp", "synth_arp", [c["tones"][0] + 12, c["tones"][2], c["tones"][1] + 12, c["tones"][2] + 12][k % 4], b0(bar) + k * 0.25, 0.25, 80, "arp")
        s.add("synth_sub", "synth_sub", c["root"] if c["root"] >= 24 else c["root"] + 12, b0(bar), 3.9, 100, "sub")
        for p in [c["tones"][0] + 12, c["tones"][1] + 12]:
            s.add("trumpets", "trumpets", p, b0(bar), 0.5, 110, "marcato")
            s.add("trumpets", "trumpets", p, b0(bar) + 2.5, 1.5, 100, "sustain")
        s.add("piano_concert", "piano_concert", c["root"] + 12, b0(bar), 2.0, 100)
        for p in c["tones"]:
            s.add("piano_concert", "piano_concert", p + 12, b0(bar), 2.0, 96)
            s.add("piano_concert", "piano_concert", p + 12, b0(bar) + 2, 2.0, 88)
        s.add("timpani", "timpani", 38 if c["root"] in (38, 33) else 43, b0(bar), 1.0, 110, "hit")
        s.add("timpani", "timpani", 45, b0(bar) + 2, 1.0, 96, "hit")
        s.add("bass_drum", "bass_drum", 35, b0(bar), 2.0, 110, "hit")
        for k in range(4):
            s.add("taiko", "taiko", 43 if k == 0 else 38, b0(bar) + k, 0.4, 112 if k == 0 else 96, "hit")
            s.add("snare", "snare", 40 if k % 2 else 38, b0(bar) + k + 0.5, 0.2, 90, "hit")
    for start_bar in (9, 11):
        for (iv, bt, ln) in MOTIF:
            s.add("violins1", "violins", 74 + iv, b0(start_bar) + bt, ln, 112, "legato" if bt > 0 else "sustain")
            s.add("horns", "horns", 62 + iv, b0(start_bar) + bt, ln, 110, "legato" if bt > 0 else "marcato")
            if start_bar == 11:
                s.add("flute", "flute", 86 + iv, b0(start_bar) + bt, ln * 0.95, 100, "legato" if bt > 0 else "sustain")
    for (iv, bt, ln) in HEAD:
        s.add("glockenspiel", "glockenspiel", 86 + iv, b0(9) + bt, ln, 92)
        s.add("glockenspiel", "glockenspiel", 86 + iv, b0(11) + bt, ln, 92)
    s.add("cymbals", "cymbals", 49, b0(9), 2.0, 115, "hit")
    s.add("cymbals", "cymbals", 53, b0(10), 0.5, 80, "hit")
    s.add("cymbals", "cymbals", 49, b0(11), 2.0, 100, "hit")
    s.add("fx", "fx", 36, b0(9), 2.0, 110, "hit")
    s.add("coins", "coins", 62, b0(9) + 0.5, 1.0, 96, "hit")
    s.add("coins", "coins", 60, b0(12), 2.0, 100, "hit")
    # ---------------- resolution (13-16): felt piano, harp, oboe motif, choir ooh, music box, tam-tam, soft strings
    s.add("cymbals", "cymbals", 52, b0(13), 4.0, 90, "hit")
    s.add("fx", "fx", 40, b0(13), 4.0, 80, "hit")
    for bar in range(13, 17):
        c = chord(bar)
        if bar == 16:                          # the last bar thins out to the intro texture: it flows into bar 1
            dim = [[0.0, 1.0], [1.5, 0.8], [3.5, 0.5]]
            for p in c["tones"]:
                s.add("synth_pad", "synth_pad", p - 12, b0(bar), 3.92, 52, "pad", expr=dim)
            for k, p in enumerate([c["root"] + 12, c["tones"][0], c["tones"][1], c["tones"][2]]):
                s.add("piano_felt", "piano_felt", p, b0(bar) + k * 0.5, 0.9, 52 - 3 * k)
            s.add("choir", "choir", c["root"] + 12, b0(bar), 2.5, 50, "mmm", expr=dim)
            s.add("cellos", "cellos", c["root"] + 24, b0(bar), 3.92, 56, expr=dim)
            continue
        for p in c["tones"]:
            s.add("choir", "choir", p - 12 if p - 12 >= 48 else p, b0(bar), 3.92, 66, "ooh")
        s.add("violins2", "violins", c["tones"][2], b0(bar), 3.92, 62)
        s.add("violas", "violas", c["tones"][0] - 2 if bar % 2 else c["tones"][0], b0(bar), 3.92, 60)
        s.add("cellos", "cellos", c["root"] + 12, b0(bar), 3.92, 64)
        s.add("basses", "basses", c["root"], b0(bar), 3.92, 58, "pizzicato")
        for k in range(8):
            s.add("harp", "harp", [c["root"] + 24, c["tones"][0], c["tones"][1], c["tones"][2]][k % 4] + (12 if k % 8 >= 4 else 0), b0(bar) + k * 0.5, 1.0, 64)
        s.add("synth_pad", "synth_pad", c["tones"][0] - 12, b0(bar), 3.92, 50, "pad")
        s.add("synth_pad", "synth_pad", c["tones"][2] - 12, b0(bar), 3.92, 50, "pad")
    for (iv, bt, ln) in MOTIF:
        s.add("oboe", "oboe", 62 + iv, b0(13) + bt, ln, 78, "legato" if bt > 0 else "sustain")
    for (iv, bt, ln) in HEAD:
        s.add("music_box", "music_box", 86 + iv, b0(15) + bt, ln, 80, "hit")
    s.add("coins", "coins", 63, b0(15) + 2, 1.0, 70, "hit")
    # pick-up into bar 1 and notes ringing across the loop end (folded by the mixer)
    s.add("harp", "harp", 74, b0(16) + 3.5, 2.0, 52)
    s.add("synth_pad", "synth_pad", 50, b0(16) + 3, 3.0, 50, "pad")       # crosses the loop end by 2 beats
    return s


def stingers() -> dict[str, Score]:
    out = {}
    # round_win: trumpet head -> D major landing, strings and celesta, crash
    s = Score()
    for (iv, bt, ln) in HEAD:
        s.add("trumpets", "trumpets", 74 + iv, bt, ln * 0.9, 108, "marcato")
        s.add("celesta", "celesta", 86 + iv, bt, ln, 90)
    for p in (62, 66, 69, 74):
        if p != 62:
            s.add("violins", "violins", p + 12 if p + 12 <= 91 else p, 4.0, 3.0, 104)
        if p != 74:
            s.add("horns", "horns", p - 12, 4.0, 3.0, 100)
    s.add("timpani", "timpani", 50, 4.0, 1.0, 110, "hit")
    s.add("cymbals", "cymbals", 49, 4.0, 2.0, 105, "hit")
    s.add("coins", "coins", 62, 4.0, 1.0, 90, "hit")
    out["round_win"] = (s, 7 * SEC_PER_BEAT)
    # rare_drop: coin sweep, glock head, harp run, choir aah
    s = Score()
    s.add("coins", "coins", 61, 0.0, 1.0, 100, "hit")
    for k, p in enumerate([62, 65, 69, 74, 77, 81, 86, 89]):
        s.add("harp", "harp", p, k * 0.125, 1.5, 80)
    for (iv, bt, ln) in HEAD:
        s.add("glockenspiel", "glockenspiel", 86 + iv, 1.0 + bt, ln, 96)
    for p in (62, 65, 69, 74):
        s.add("choir", "choir", p, 1.0, 4.0, 96, "aah")
    s.add("synth_pad", "synth_pad", 62, 1.0, 4.0, 80, "pad")
    s.add("synth_pad", "synth_pad", 69, 1.0, 4.0, 80, "pad")
    s.add("cymbals", "cymbals", 51, 0.0, 1.0, 90, "swell")
    out["rare_drop"] = (s, 6 * SEC_PER_BEAT)
    # boss_start: impact, taiko ensemble, low brass cluster, timpani roll
    s = Score()
    s.add("fx", "fx", 36, 0.0, 2.0, 115, "hit")
    s.add("taiko", "taiko", 43, 0.0, 0.5, 120, "hit")
    s.add("taiko", "taiko", 36, 1.5, 0.5, 110, "hit")
    s.add("taiko", "taiko", 43, 2.0, 0.5, 120, "hit")
    for p in (38, 45, 51):
        s.add("trombones", "trombones", p, 0.0, 3.5, 112, "marcato")
    s.add("tuba", "tuba", 26, 0.0, 3.5, 112, "marcato")
    s.add("horns", "horns", 50, 0.0, 3.5, 110, "marcato")
    s.add("horns", "horns", 57, 0.0, 3.5, 110, "marcato")
    s.add("timpani", "timpani", 38, 2.0, 2.0, 110, "roll", expr=[[0.0, 0.4], [1.2, 1.0]])
    s.add("cymbals", "cymbals", 52, 0.0, 3.0, 100, "hit")
    out["boss_start"] = (s, 5 * SEC_PER_BEAT)
    # game_over: descending low strings, choir ooh, tam-tam
    s = Score()
    for k, p in enumerate([50, 49, 48, 46, 45]):
        s.add("cellos", "cellos", p, k * 1.0, 1.0 if k < 4 else 3.0, 90 - k * 4, "legato" if k else "sustain")
    for k, p in enumerate([38, 37, 36, 34, 33]):
        s.add("basses", "basses", p, k * 1.0, 1.0 if k < 4 else 3.0, 88 - k * 4, "legato" if k else "sustain")
    for p in (57, 62, 65):
        s.add("choir", "choir", p, 0.0, 6.0, 70, "ooh", expr=[[0.0, 1.0], [3.0, 0.4]])
    s.add("cymbals", "cymbals", 52, 0.0, 4.0, 85, "hit")
    s.add("piano_felt", "piano_felt", 38, 4.0, 3.0, 70)
    s.add("piano_felt", "piano_felt", 50, 4.0, 3.0, 64)
    out["game_over"] = (s, 8 * SEC_PER_BEAT)
    return out


def finish(s: Score, length_s: float | None, meta: dict, path: Path) -> list[NoteEvent]:
    by_track: dict[str, list] = {}
    for e in s.ev:
        by_track.setdefault(e.track, []).append(e)
    out = []
    for k, (tr, evs) in enumerate(sorted(by_track.items())):
        hz = humanize(evs, seed=k, timing_ms=6.0, velocity=3.0)
        for e in hz:
            e.start *= SEC_PER_BEAT
            e.duration *= SEC_PER_BEAT
            if e.expr:
                e.expr = [[t * SEC_PER_BEAT, v] for t, v in e.expr]
        probs = create(evs[0].instrument).problems(hz)
        if probs:
            raise SystemExit(f"{path.name} {tr}: " + "; ".join(probs[:5]))
        out += hz
    save_events(path, out, meta)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    sc = WORK / "score"
    (sc / "stingers").mkdir(parents=True, exist_ok=True)
    length = BARS * 4 * SEC_PER_BEAT
    sections = [{"name": "intro", "start_bar": 1, "end_bar": 4}, {"name": "build", "start_bar": 5, "end_bar": 8},
                {"name": "climax", "start_bar": 9, "end_bar": 12}, {"name": "resolution", "start_bar": 13, "end_bar": 16}]
    for x in sections:
        x["start"] = (x["start_bar"] - 1) * 4 * SEC_PER_BEAT
        x["end"] = x["end_bar"] * 4 * SEC_PER_BEAT
    t = theme()
    meta = {"title": "mixer test sketch (not the theme)", "bpm": 96, "bars": BARS, "length_seconds": length,
            "loop_end_seconds": length, "sections": sections}
    evs = finish(t, length, meta, sc / "test_theme_events.json")
    print(f"theme sketch: {len(evs)} events, {len({e.track for e in evs})} tracks, {length:.1f} s")
    for name, (s, ln) in stingers().items():
        evs = finish(s, ln, {"title": f"test stinger {name}", "length_seconds": ln}, sc / "stingers" / f"{name}_events.json")
        print(f"stinger {name}: {len(evs)} events, {ln:.2f} s")
    if a.no_render:
        return 0
    force = ["--force"] if a.force else []
    py = sys.executable
    r = subprocess.run([py, str(MUSIC / "render.py"), str(sc / "test_theme_events.json"), "--out", str(WORK / "theme" / "tracks"),
                        "--jobs", str(a.jobs), *force], cwd=ROOT)
    if r.returncode:
        return r.returncode
    for ev in sorted((sc / "stingers").glob("*_events.json")):
        name = ev.name[: -len("_events.json")]
        r = subprocess.run([py, str(MUSIC / "render.py"), str(ev), "--out", str(WORK / "stingers" / name / "tracks"),
                            "--jobs", str(a.jobs), "--tail", "6", *force], cwd=ROOT)
        if r.returncode:
            return r.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
