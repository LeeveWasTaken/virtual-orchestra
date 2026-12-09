"""Auditions of the sung voices (one file per id): what a listener should check first.

    python music/instruments/voice/make_audition.py [voice_soprano voice_mezzo voice_tenor voice_bass voice_legato chamber_choir]

Writes audition/<id>_v1.wav (with the hall), _dry.wav (both git-ignored), .png (spectrogram and loudness, sections
marked) and .json (core.audition's measurements + per section: the pitch of every note, levels, the vibrato of the
longest note, which recordings were played and how far they were moved).
Solo voices: a scale (new onsets), the same staccato, the five vowels on one note, a slow slurred phrase with
vibrato, the same in straight tone, a fast slurred line, a crescendo on one note, one phrase at pp, mf and ff, the
leitmotif on "o", the ends of the range. voice_legato: the same without vowels and straight tone, and its recorded
slurs (steps, leaps, an octave up and down). chamber_choir: each part alone, a chorale on "aah" and on "ooh", a
swell, one chord on the five vowels, the leitmotif in octaves, eight parts at ff.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import loudness_curve, measure_f0  # noqa: E402
from core.audition import render_audition  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from core.registry import create  # noqa: E402
from core.theory import LEITMOTIF, midi_to_hz  # noqa: E402
from voice_metrics import level, pitch, upper_db  # noqa: E402

TAG = "v1"
MINOR = [0, 2, 3, 5, 7, 8, 11, 12]            # harmonic minor
# a slow phrase (semitones above the tonic, beats, beats long) and a fast line (eighths)
SLOW = [(7, 0.0, 3.0), (8, 3.0, 0.5), (7, 3.5, 0.5), (5, 4.0, 2.0), (3, 6.0, 1.0), (2, 7.0, 1.0), (0, 8.0, 4.0),
        (12, 12.5, 1.5), (11, 14.0, 0.5), (8, 14.5, 0.5), (7, 15.0, 4.0)]
FAST = [0, 2, 3, 5, 7, 8, 7, 5, 3, 5, 7, 12, 11, 8, 7, 5, 3, 2, 0, 2, 3, 7, 12, 8, 7, 5, 3, 2, 0]
PHRASE = [(0, 0.0, 1.0), (3, 1.0, 0.5), (5, 1.5, 0.5), (7, 2.0, 1.5), (8, 3.5, 0.5), (7, 4.0, 2.0)]
TONIC = {"voice_soprano": 62, "voice_mezzo": 62, "voice_tenor": 50, "voice_bass": 45, "voice_legato": 43}
BEAT = 60.0 / 66.0


def solo(inst) -> tuple[list[NE], list[tuple[float, str]], dict]:
    iid = inst.id
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    tonic = TONIC[iid]
    leg = iid == "voice_legato"
    ev, marks, sec = [], [], {}
    t = 0.3

    def mark(name):
        marks.append((round(t, 2), name))
        sec[name] = len(ev)
    mark("scale")
    ps = [tonic + s for s in MINOR]
    ps = ps + ps[-2::-1]
    for k, p in enumerate(ps):
        ev.append(NE(p, t + k * 0.5, 0.45, 86, "sustain"))
    t += len(ps) * 0.5 + 0.8
    mark("staccato")
    for k, p in enumerate(ps):
        ev.append(NE(p, t + k * 0.3, 0.15, 96 if k % 4 == 0 else 84, "staccato"))
    t += len(ps) * 0.3 + 1.0
    if not leg:
        mark("vowels a e i o u")
        for k, v in enumerate("aeiou"):
            ev.append(NE(tonic + 7, t + k * 2.4, 2.1, 84, "sustain", params={"vowel": v}))
        t += 5 * 2.4 + 0.6
    mark("slow phrase, slurred")
    for s, b, n in SLOW:
        ev.append(NE(tonic + s, t + b * BEAT, n * BEAT, 78 if n < 2 else 84, "legato"))
    t += 19.0 * BEAT + 1.2
    if not leg:
        mark("the same, straight tone")
        st = int(np.clip(tonic, inst.straight_range[0], inst.straight_range[1] - 12))   # the tenor's ends at C#4
        for s, b, n in SLOW:
            ev.append(NE(st + s, t + b * BEAT, n * BEAT, 78 if n < 2 else 84, "legato", params={"tone": "straight"}))
        t += 19.0 * BEAT + 1.2
    mark("fast line, slurred")
    for k, s in enumerate(FAST):
        ev.append(NE(tonic + s, t + k * 0.22, 0.22, 90, "legato"))
    t += len(FAST) * 0.22 + 1.0
    if leg:
        mark("leaps, slurred")
        for k, s in enumerate([0, 7, 0, 12, 0, 9, 4, 12, 5, 0]):
            ev.append(NE(tonic + s, t + k * 0.9, 0.9, 88, "legato"))
        t += 10 * 0.9 + 1.0
    mark("crescendo")
    ev.append(NE(tonic + 7, t, 6.0, 127, "sustain", expr=[[0.0, 0.12], [5.0, 1.0], [6.0, 1.0]]))
    t += 6.0 + 1.2
    for name, v in (("pp", 32), ("mf", 80), ("ff", 124)):
        mark(f"phrase {name}")
        for s, b, n in PHRASE:
            ev.append(NE(tonic + s, t + b * BEAT, n * BEAT, v, "legato"))
        t += 6.0 * BEAT + 1.0
    mark("leitmotif" if leg else "leitmotif on o")
    sh = tonic - 62 + (12 if tonic + 8 + 12 <= hi and iid != "voice_legato" else 0)
    for (p, sb, lb) in LEITMOTIF:
        ev.append(NE(p + sh, t + sb * BEAT, lb * BEAT, 88, "legato", params={} if leg else {"vowel": "o"}))
    t += 12 * BEAT + 1.2
    mark("ends of the range")
    ends = [lo, lo + 2, lo + 4, lo + 7, hi - 7, hi - 4, hi - 2, hi]
    for k, p in enumerate(ends):
        ev.append(NE(p, t + k * 1.0, 0.9, 84, "sustain"))
    t += 8 * 1.0 + 0.5
    sec["end"] = len(ev)
    return ev, marks, sec


def choir(inst) -> tuple[list[NE], list[tuple[float, str]], dict]:
    ev, marks, sec = [], [], {}
    t = 0.3

    def mark(name):
        marks.append((round(t, 2), name))
        sec[name] = len(ev)
    for part, tonic in (("S", 62), ("A", 62), ("T", 50), ("B", 50)):
        mark(f"part {part} alone")
        for s, b, n in PHRASE:
            ev.append(NE(tonic + s + (5 if part == "S" else 0), t + b * BEAT, n * BEAT, 84, "legato", params={"part": part}))
        t += 6.0 * BEAT + 0.8
    # a chorale in D minor: i  iv  V6  i | i6  iv  V  i   (bass, tenor, alto, soprano)
    chords = [(50, 57, 65, 69), (55, 58, 62, 70), (49, 57, 64, 69), (50, 57, 65, 74),
              (53, 57, 62, 74), (55, 58, 67, 74), (57, 61, 64, 73), (50, 57, 62, 74)]
    for name, art in (("chorale on aah", "aah"), ("chorale on ooh", "ooh")):
        mark(name)
        for k, ch in enumerate(chords):
            n = 2.0 if k % 4 == 3 else 1.0
            st = t + sum((2.0 if j % 4 == 3 else 1.0) for j in range(k)) * 2 * BEAT
            for p, part in zip(ch, "BTAS"):
                ev.append(NE(p, st, n * 2 * BEAT * 0.97, 80, art, params={"part": part}))
        t += 10 * 2 * BEAT + 1.2
    mark("swell")
    for p, part in zip((50, 57, 65, 69), "BTAS"):
        ev.append(NE(p, t, 6.0, 120, "aah", params={"part": part}, expr=[[0.0, 0.15], [3.5, 1.0], [6.0, 0.25]]))
    t += 6.0 + 1.2
    mark("one chord on a e i o u")
    for k, v in enumerate("aeiou"):
        for p, part in zip((50, 57, 62, 69), "BTAS"):
            ev.append(NE(p, t + k * 2.2, 2.0, 82, "sustain", params={"part": part, "vowel": v}))
    t += 5 * 2.2 + 0.8
    mark("leitmotif in octaves")
    for (p, sb, lb) in LEITMOTIF:
        ev.append(NE(p, t + sb * BEAT, lb * BEAT, 88, "legato", params={"part": "S"}))
        ev.append(NE(p - 12, t + sb * BEAT, lb * BEAT, 88, "legato", params={"part": "T"}))
    t += 12 * BEAT + 1.2
    mark("eight parts, ff")
    for p in (48, 55, 60, 64, 67, 72, 76, 79):
        ev.append(NE(p, t, 3.0, 124, "aah"))
    t += 3.0 + 0.5
    sec["end"] = len(ev)
    return ev, marks, sec


def measure(inst, ev, sec) -> dict:
    """What cannot be heard, per section, from the DRY render."""
    y = inst.render(ev, seed=0)
    rep = list(getattr(inst, "last_report", []))
    is_choir = inst.id == "chamber_choir"
    names = [k for k in sec if k != "end"]
    out = {}
    for i, name in enumerate(names):
        a, b = sec[name], sec[names[i + 1]] if i + 1 < len(names) else sec["end"]
        notes = ev[a:b]
        row = {"notes": len(notes), "from_s": round(notes[0].start, 2), "to_s": round(max(e.end for e in notes), 2)}
        if is_choir:
            lines = {}
            for e in notes:
                lines.setdefault(e.params.get("part", "?"), []).append(e)
            alone = all(b_.start >= a_.end - 1e-6 for a_, b_ in zip(notes, notes[1:]))
            if alone and len(lines) == 1:                                                      # one part alone
                c = [measure_f0(y, midi_to_hz(e.pitch), t0=e.start + 0.15, t1=e.end, method="yin")["cents"] for e in notes]
                row["pitch_worst_cents"] = round(float(np.nanmax(np.abs(c))), 2)
        else:
            stac = notes[0].articulation == "staccato"
            c = []
            for e in notes:
                long = e.duration >= 0.35 and not stac
                slur = e.articulation == "legato" and e is not notes[0]          # its first 80 to 150 ms are the glide
                c.append(pitch(y, e.pitch, e.start + (0.12 if long else (0.1 if slur else 0.02)),
                               e.start + (0.2 if stac else e.duration))["cents"])
            row["pitch_worst_cents"] = round(float(np.nanmax(np.abs(c))), 2)
            row["pitch_mean_abs_cents"] = round(float(np.nanmean(np.abs(c))), 2)
            mine = [r for r in rep if any(abs(r["start"] - e.start) < 1e-6 and r["pitch"] == e.pitch for e in notes)]
            if mine and "take" in mine[0]:
                row["recordings"] = {"moved_semitones": {str(k): sum(1 for r in mine if abs(r["shift"]) == k) for k in (0, 1, 2)},
                                     "from": {c_: sum(1 for r in mine if r["ctx"] == c_) for c_ in ("long", "arp", "scale")},
                                     "layers": {l: sum(1 for r in mine if r["layer"] == l) for l in "fps"},
                                     "on_their_loop": sum(1 for r in mine if r["looped"])}
            elif mine:
                row["slurs"] = {k: sum(1 for r in mine if r["kind"] == k) for k in ("recorded", "crossfade", "same note", "sustain", "short")}
            longest = max(notes, key=lambda e: e.duration)
            if longest.duration >= 1.6 and not longest.expr:
                m = pitch(y, longest.pitch, longest.start + 0.6, longest.end - 0.05)
                row["vibrato_longest_note"] = {"cents": round(m["vib_cents"], 1), "hz": round(m["vib_hz"], 2)}
        tl, lk = loudness_curve(y, 0.4, 0.05)
        s2 = (tl >= notes[0].start + 0.2) & (tl <= max(e.end for e in notes))
        row["lufs_momentary_max"] = round(float(lk[s2].max()), 2)
        row["lufs_momentary_median"] = round(float(np.median(lk[s2])), 2)
        if name in ("crescendo", "swell"):
            e = notes[0]
            row["lufs_at_s"] = {f"{u:.1f}": round(level(y, e.start + u - 0.2, e.start + u + 0.2), 1) for u in (0.5, 1.5, 2.5, 3.5, 4.5, 5.5)}
            row["above_2khz_db_at_s"] = {f"{u:.1f}": round(upper_db(y, e.start + u - 0.2, e.start + u + 0.2), 1) for u in (0.5, 2.5, 5.5)}
        if is_choir:
            seg = y[int((notes[0].start + 0.3) * SR):int(max(e.end for e in notes) * SR)]
            row["channel_correlation"] = round(float(np.corrcoef(seg[:, 0], seg[:, 1])[0, 1]), 2)
        out[name] = row
    if is_choir:
        out["singers"] = sorted({r["singer"] for r in rep})
    return out


def main(ids):
    for iid in ids:
        inst = create(iid)
        ev, marks, sec = choir(inst) if iid == "chamber_choir" else solo(inst)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=TAG)
        path = HERE / "audition" / f"{iid}_{TAG}.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["sections"] = measure(inst, ev, sec)
        path.write_text(json.dumps(doc, indent=1), encoding="utf-8", newline="\n")
        d = meas["dry"]
        print(f"{iid}: {meas['seconds']:.1f} s, {d['lufs_integrated']:.1f} LUFS integrated, peak {d['peak_dbfs']:.1f} dBFS, "
              f"clicks {len(d['clicks'])}")
        for name, row in doc["sections"].items():
            if isinstance(row, dict):
                print(f"   {row['from_s']:6.1f} s  {name:24s} " + "; ".join(f"{k} {v}" for k, v in row.items() if k not in ("from_s", "to_s", "notes")))


if __name__ == "__main__":
    main(sys.argv[1:] or ["voice_soprano", "voice_mezzo", "voice_tenor", "voice_bass", "voice_legato", "chamber_choir"])
