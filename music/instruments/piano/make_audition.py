"""Render the auditions of the pianos (CONTRACT section 7):

    python music/instruments/piano/make_audition.py                       # every id at its current version
    python music/instruments/piano/make_audition.py piano_kawai           # some ids
    python music/instruments/piano/make_audition.py piano_concert v2      # explicit tag

-> audition/<id>_<tag>.wav (hall), _dry.wav, .png (spectrogram + loudness, sections marked), .json (measurements)

Sections (both): scale (D harmonic minor, 8ths), staccato run, D minor chord (held, pedal), crescendo (one key
struck with rising velocity 15..127: a piano cannot swell a held note), the leitmotif (sustain, legato-like
overlaps). Extras: piano_concert - low octaves (D1+D2 / A1+A2 doubling the bass, ff) and the bell-like high
register (leitmotif head in octaves 6-7); piano_felt - the quiet intro statement (leitmotif pp over a low D pedal)
and the resolution (i - iv - V - i, soft).

piano_kawai and piano_upright (build_new): a scale over the whole keyboard (white keys A0..C8), soft chords with
the pedal, a fast passage (broken chords in sixteenths, then a staccato run), a loud chordal passage, one chord at
five velocities (25 50 75 100 125); the upright then plays a ragtime-style phrase with the honky-tonk setting
(params.honky = 1: stride left hand, syncopated right hand; our own eight bars).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, scale_notes  # noqa: E402

import instrument as PI  # noqa: E402
import piano_metrics as M  # noqa: E402

VERSION = "v5"                 # piano_concert, piano_felt
NEW_VERSION = "v1"             # piano_kawai, piano_upright
B = SEC_PER_BEAT


def leitmotif(t0: float, shift: int, vel_head: float, vel_tail: float, overlap: float = 0.04) -> list[NoteEvent]:
    """The leitmotif as a pianist plays it legato: each key held slightly into the next note."""
    out = []
    for (p, sb, lb) in LEITMOTIF:
        v = vel_head if sb < 4 else vel_tail
        out.append(NoteEvent(p + shift, t0 + sb * B, lb * B + overlap, v, "sustain"))
    return out


def common(inst) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    ev, marks = [], []
    t = 0.3
    marks.append((t, "scale"))
    notes = scale_notes(62, 74, D_HARMONIC_MINOR)
    seq = notes + notes[-2::-1]
    for k, p in enumerate(seq):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2 * 0.95, 84 + 10 * np.sin(k / 3), "sustain"))
    t += len(seq) * B / 2 + 1.5
    marks.append((t, "staccato"))
    for k, p in enumerate(seq):
        ev.append(NoteEvent(p, t + k * B / 2, B / 4, 96 if k % 4 == 0 else 80, "staccato"))
    t += len(seq) * B / 2 + 1.5
    marks.append((t, "chord"))
    for p in (38, 50, 57, 62, 65, 69, 74):
        ev.append(NoteEvent(p, t, 3.0, 88, "sustain"))
    t += 3.0 + 2.0
    marks.append((t, "crescendo"))
    for k in range(12):
        ev.append(NoteEvent(69, t + k * 0.32, 0.3, min(127, 15 + k * 10.2), "sustain"))
    t += 12 * 0.32 + 2.5
    marks.append((t, "leitmotif"))
    ev += leitmotif(t, 0, 92, 84)
    t += 12 * B + 1.5
    return ev, marks, t


def concert_extras(t: float) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    ev, marks = [], []
    marks.append((t, "low octaves ff"))
    for k, (p, d) in enumerate([(26, 2), (26, 1), (33, 1), (34, 2), (33, 2), (26, 4)]):
        st = t + sum(x for _, x in [(26, 2), (26, 1), (33, 1), (34, 2), (33, 2), (26, 4)][:k]) * B
        for q in (p, p + 12):
            ev.append(NoteEvent(q, st, d * B, 112 if k in (0, 5) else 104, "sustain"))
    t += 12 * B + 2.0
    marks.append((t, "bell register"))
    for rep_, sh in enumerate((24, 36)):
        t0 = t + rep_ * 4 * B
        for (p, sb, lb) in LEITMOTIF[:4]:
            ev.append(NoteEvent(p + sh, t0 + sb * B, lb * B, 100, "sustain"))
            ev.append(NoteEvent(p + sh - 12, t0 + sb * B, lb * B, 90, "sustain"))
    t += 8 * B + 3.0
    return ev, marks, t


def felt_extras(t: float) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    ev, marks = [], []
    marks.append((t, "intro pp"))
    ev.append(NoteEvent(38, t, 12 * B, 40, "sustain"))
    ev.append(NoteEvent(50, t + 4 * B, 8 * B, 34, "sustain"))
    ev += leitmotif(t, 0, 46, 40, overlap=0.08)
    t += 12 * B + 2.0
    marks.append((t, "resolution"))
    prog = [((38, 50, 57, 62, 65), 4), ((43, 55, 58, 62, 67), 4), ((45, 52, 57, 61, 64), 4), ((38, 50, 57, 62, 65, 69), 8)]
    for chord, beats in prog:
        for i, p in enumerate(chord):
            ev.append(NoteEvent(p, t + 0.03 * i, beats * B, 52 - 2 * i, "sustain"))
        t += beats * B
    t += 3.0
    return ev, marks, t


def build(inst):
    ev, marks, t = common(inst)
    ex, mk, t = (concert_extras if inst.id == "piano_concert" else felt_extras)(t)
    return ev + ex, marks + mk


WHITE = (0, 2, 4, 5, 7, 9, 11)
FIVE = (25, 50, 75, 100, 125)


def build_new(inst):
    ev, marks = [], []
    t = 0.3
    marks.append((t, "scale A0-C8"))
    keys = [k for k in range(21, 109) if k % 12 in WHITE]
    step = B / 4
    for i, k in enumerate(keys):
        ev.append(NoteEvent(k, t + i * step, step * 1.6, 78 + 10 * np.sin(i / 5), "sustain", params={"pedal": 0.0}))
    t += len(keys) * step + 2.5
    marks.append((t, "soft chords, pedal"))
    prog = [(38, 50, 57, 62, 65, 69), (43, 50, 58, 62, 67, 70), (45, 52, 57, 61, 64, 69), (38, 45, 53, 57, 62, 65, 74)]
    for chord in prog:
        for i, q in enumerate(chord):
            ev.append(NoteEvent(q, t + 0.035 * i, 4 * B - 0.035 * i, 46 - 2 * (i % 3), "sustain"))
        t += 4 * B
    t += 2.5
    marks.append((t, "fast passage"))
    for bar, (lo, hi) in enumerate([((50, 57, 62, 65), 2), ((55, 58, 62, 67), 2), ((57, 61, 64, 69), 2), ((50, 57, 62, 65), 3)]):
        pat = [lo[j % 4] + 12 * (j // 4) for j in range(4 * hi)]
        pat = pat + pat[-2::-1][: 16 - len(pat)] if len(pat) < 16 else pat[:16]
        for j, q in enumerate(pat):
            ev.append(NoteEvent(q, t + j * B / 4, B / 4 * 1.1, 84 + 12 * (j % 4 == 0), "sustain", params={"pedal": 0.0}))
        t += 4 * B
    run = [62 + d for d in (0, 2, 3, 5, 7, 8, 10, 12, 14, 15, 17, 19, 20, 22, 24, 22, 20, 19, 17, 15, 14, 12, 10, 8, 7, 5, 3, 2, 0)]
    for j, q in enumerate(run):
        ev.append(NoteEvent(q, t + j * B / 6, B / 8, 88, "staccato"))
    t += len(run) * B / 6 + 2.0
    marks.append((t, "loud chords"))
    loud = [((26, 38, 45, 50), (62, 65, 69, 74)), ((31, 43, 50, 55), (62, 67, 70, 74)), ((33, 45, 52, 57), (61, 64, 69, 73)),
            ((26, 38, 45, 50), (65, 69, 74, 77)), ((34, 46, 53, 58), (62, 65, 70, 74)), ((33, 45, 52, 57), (64, 69, 73, 76))]
    for i, (lh, rh) in enumerate(loud):
        for q in lh + rh:
            ev.append(NoteEvent(q, t, B * 0.92, 114 + 8 * (i % 2), "sustain"))
        t += B
    for q in (26, 38, 45, 50, 62, 65, 69, 74, 81):
        ev.append(NoteEvent(q, t, 4 * B, 124, "sustain"))
    t += 4 * B + 3.0
    marks.append((t, "5 velocities"))
    for v in FIVE:
        for q in (50, 57, 62, 65, 69):
            ev.append(NoteEvent(q, t, 2 * B, v, "sustain"))
        t += 2 * B + 0.6
    t += 2.0
    if inst.id == "piano_upright":
        marks.append((t, "ragtime, honky-tonk"))
        s16 = 0.15                                   # a sixteenth at quarter = 100
        H = {"honky": 1.0}
        bars = [("C", [(0, 76), (1, 79), (3, 84), (4, 83), (5, 79), (7, 76)]), ("C", [(0, 72), (1, 76), (3, 79), (4, 81), (6, 79)]),
                ("G", [(0, 74), (1, 77), (3, 83), (4, 81), (5, 77), (7, 74)]), ("C", [(0, 76), (2, 72), (3, 76), (4, 79), (6, 84)]),
                ("F", [(0, 81), (1, 77), (3, 84), (4, 81), (5, 77), (7, 72)]), ("C", [(0, 79), (1, 76), (3, 84), (4, 79), (6, 76)]),
                ("G", [(0, 77), (1, 74), (3, 79), (4, 83), (5, 86), (7, 83)]), ("C", [(0, 84), (2, 79), (3, 76), (4, 72)])]
        left = {"C": ((36, 48), (55, 60, 64), (31, 43)), "G": ((31, 43), (55, 59, 65), (26, 38)), "F": ((29, 41), (57, 60, 65), (36, 48))}
        for b, (ch, mel) in enumerate(bars):
            t0 = t + b * 8 * s16
            bass, chord, alt = left[ch]
            for q in bass:
                ev.append(NoteEvent(q, t0, 1.6 * s16, 84, "sustain", params=H))
            for q in alt:
                ev.append(NoteEvent(q, t0 + 4 * s16, 1.6 * s16, 78, "sustain", params=H))
            for off in (2, 6):
                for q in chord:
                    ev.append(NoteEvent(q, t0 + off * s16, 1.2 * s16, 68, "staccato", params=H))
            for i, (pos, q) in enumerate(mel):
                nxt = mel[i + 1][0] if i + 1 < len(mel) else 8
                ev.append(NoteEvent(q, t0 + pos * s16, (nxt - pos) * s16 * 0.95, 96 if (nxt - pos) > 1 else 86, "sustain", params=H))
        t += len(bars) * 8 * s16 + 2.5
    return ev, marks


def extras(inst) -> dict:
    """Piano-specific numbers appended to the audition JSON."""
    from core.analysis import lufs_momentary_max
    from core.theory import midi_to_hz
    N = NoteEvent
    out = {"limiter_gain_reduction_db": inst.last_gain_reduction_db, "notes": {}}
    for k in (36, 62, 86):
        for v in (40, 96, 120):
            y = inst.render([N(k, 0.0, 2.0, v, "sustain")], seed=1)
            f0 = midi_to_hz(k)
            out["notes"][f"{k}_v{v}"] = {"centroid_hz": round(M.centroid(y, 0, 0.3), 1),
                                         "brightness_db": round(M.brightness_db(y, f0), 2),
                                         "knock_db": round(M.knock_db(y, f0), 2),
                                         "rise_10_50_ms": round(M.rise_ms(y), 2)}
    if inst.id in ("piano_kawai", "piano_upright"):
        out["five_velocities"] = {}
        for v in FIVE:
            y = inst.render([N(q, 0.0, 2 * B, v, "sustain") for q in (50, 57, 62, 65, 69)], seed=0)
            out["five_velocities"][str(v)] = {"lufs_momentary_max": round(lufs_momentary_max(y), 2),
                                              "brightness_db": round(M.hf_ratio_db(y, 3000.0), 2),
                                              "centroid_hz": round(M.centroid(y, 0, 0.3), 1)}
    return out


def main(ids: list[str], tag: str | None = None) -> dict:
    res = {}
    for iid in ids:
        inst = PI.INSTRUMENTS[iid]()
        new = iid in ("piano_kawai", "piano_upright")
        ev, marks = build_new(inst) if new else build(inst)
        vtag = tag or (NEW_VERSION if new else VERSION)
        render_audition(inst, ev, marks, HERE / "audition", tag=vtag)
        p = HERE / "audition" / f"{iid}_{vtag}.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["piano"] = extras(inst)
        p.write_text(json.dumps(d, indent=1), encoding="utf-8", newline="\n")
        res[iid] = d
        print(f"{iid} {vtag}: {d['seconds']:.1f} s, LUFS-I {d['dry']['lufs_integrated']:.1f}, peak {d['dry']['peak_dbfs']:.1f} dBFS, "
              f"centroid {d['dry']['centroid_hz']:.0f} Hz, clicks {len(d['dry']['clicks'])}, limiter GR {d['piano']['limiter_gain_reduction_db']:.1f} dB")
    return res


if __name__ == "__main__":
    args = sys.argv[1:]
    names = [a for a in args if a in PI.INSTRUMENTS] or list(PI.INSTRUMENTS)
    tags = [a for a in args if a not in PI.INSTRUMENTS]
    main(names, tags[0] if tags else None)
