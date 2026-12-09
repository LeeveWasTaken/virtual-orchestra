"""Auditions of the saxophones (one file per id, and the four-part section): what a listener should check first.

    python music/instruments/saxophones/make_audition.py [soprano_sax alto_sax tenor_sax baritone_sax saxello section]

Writes audition/<id>_v1.wav (with the hall), _dry.wav (both git-ignored), .png (spectrogram and loudness, sections
marked) and .json (core.audition's measurements + what each section measures: pitch of every note, levels, vibrato).
Sections: a scale (tongued, then staccato), a ballad phrase with long notes (slurred, vibrato), a fast line (slurred
and tongued sixteenths), a crescendo on one note, the same phrase at pp, mf and ff, accents, the top of the range;
the baritone also a phrase in subtone. `section`: audition/sax_section_v1.*, soprano, alto, tenor and baritone
together (saxophones_section.py: a chorale, hits, the leitmotif in octaves, a swell).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.analysis import loudness_curve, spectrogram_png  # noqa: E402
from core.audition import render_audition, write_wav  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from core.registry import create  # noqa: E402
from saxophones_metrics import hcentroid, level, pitch_mean, vibrato  # noqa: E402

TAG = "v1"
MINOR = [0, 2, 3, 5, 7, 8, 11, 12]            # harmonic minor
# a ballad phrase (semitones above the tonic, beats, beats long) and a fast line (sixteenths)
BALLAD = [(7, 0.0, 3.0), (8, 3.0, 0.5), (7, 3.5, 0.5), (5, 4.0, 2.0), (3, 6.0, 1.0), (2, 7.0, 1.0), (0, 8.0, 4.0),
          (12, 12.5, 1.5), (11, 14.0, 0.5), (8, 14.5, 0.5), (7, 15.0, 5.0)]
FAST = [0, 2, 3, 5, 7, 8, 7, 5, 3, 5, 7, 12, 11, 8, 7, 5, 3, 2, 0, 2, 3, 7, 12, 15, 14, 12, 11, 8, 7, 5, 3, 2]


def build(inst) -> tuple[list[NE], list[tuple[float, str]], dict]:
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    # D3 / Bb3 / D3 / D2 / Bb3: the phrases reach 27 semitones above the tonic
    tonic = {"tenor_sax": 50, "saxello": 58, "alto_sax": 50, "baritone_sax": 38, "soprano_sax": 58}.get(inst.id, lo + 6)
    beat = 60.0 / 66.0
    ev, marks, sec = [], [], {}
    t = 0.3

    def mark(name):
        marks.append((t, name))
        sec[name] = len(ev)
    mark("scale")
    ps = [tonic + s for s in MINOR] + [tonic + 12 + s for s in MINOR[1:]]
    ps = ps + ps[-2::-1]
    for k, p in enumerate(ps):
        ev.append(NE(p, t + k * 0.3, 0.28, 86, "sustain"))
    t += len(ps) * 0.3 + 0.8
    mark("staccato scale")
    for k, p in enumerate(ps):
        ev.append(NE(p, t + k * 0.2, 0.12, 96 if k % 4 == 0 else 82, "staccato"))
    t += len(ps) * 0.2 + 1.0
    mark("ballad")
    for s, b, n in BALLAD:
        ev.append(NE(tonic + 12 + s, t + b * beat, n * beat, 74 if n < 2 else 80, "legato"))
    t += 20.5 * beat + 1.0
    mark("fast slurred")
    for k, s in enumerate(FAST):
        ev.append(NE(tonic + 12 + s, t + k * 0.11, 0.11, 92, "legato"))
    t += len(FAST) * 0.11 + 0.7
    mark("fast tongued")
    for k, s in enumerate(FAST):
        ev.append(NE(tonic + 12 + s, t + k * 0.125, 0.105, 92, "sustain"))
    t += len(FAST) * 0.125 + 1.0
    mark("crescendo")
    ev.append(NE(tonic + 12, t, 6.0, 127, "sustain", expr=[[0.0, 0.1], [5.0, 1.0], [6.0, 1.0]]))
    t += 6.0 + 1.2
    phrase = [(0, 0.0, 1.0), (3, 1.0, 0.5), (5, 1.5, 0.5), (7, 2.0, 1.5), (8, 3.5, 0.5), (7, 4.0, 2.0)]
    for name, v in (("pp", 30), ("mf", 76), ("ff", 124)):
        mark(f"phrase {name}")
        for s, b, n in phrase:
            ev.append(NE(tonic + 12 + s, t + b * beat, n * beat, v, "legato"))
        t += 6.0 * beat + 0.9
    mark("accents")
    for k, s in enumerate([0, 0, 7, 7, 12, 12, 7, 3]):
        ev.append(NE(tonic + s, t + k * 0.45, 0.4 if k % 2 else 0.22, 104, "marcato"))
    t += 8 * 0.45 + 1.0
    mark("top of the range")
    top = [hi - 12, hi - 9, hi - 7, hi - 5, hi - 4, hi - 2, hi]
    for k, p in enumerate(top + top[-2::-1]):
        ev.append(NE(p, t + k * 0.4, 0.4, 88, "legato"))
    t += 13 * 0.4 + 0.5
    if "subtone" in inst.ranges:
        t += 0.7
        mark("subtone")
        slo = int(inst.ranges["subtone"][0])
        for s, b, n in [(1, 0.0, 2.0), (5, 2.0, 1.0), (8, 3.0, 1.0), (13, 4.0, 3.0), (12, 7.0, 1.0), (8, 8.0, 1.0), (5, 9.0, 2.0),
                        (0, 11.0, 4.0)]:
            ev.append(NE(slo + s, t + b * beat, n * beat, 58, "subtone", params={"legato": b > 0}))
        t += 15.0 * beat + 0.5
    sec["end"] = len(ev)
    return ev, marks, sec


def measure(inst, ev, sec) -> dict:
    """What cannot be heard, per section, from the DRY render."""
    y = inst.render(ev, seed=0)
    names = [k for k in sec if k != "end"]
    out = {}
    for i, name in enumerate(names):
        notes = ev[sec[name]: sec[names[i + 1]] if i + 1 < len(names) else sec["end"]]
        stac = notes[0].articulation == "staccato"
        cents = [pitch_mean(y, e.pitch, e.start + (0.0 if stac or e.duration < 0.2 else 0.05),
                            e.start + (0.18 if stac else e.duration - 0.01)) for e in notes]
        row = {"notes": len(notes), "pitch_worst_cents": round(float(np.nanmax(np.abs(cents))), 2),
               "pitch_mean_abs_cents": round(float(np.nanmean(np.abs(cents))), 2)}
        tl, lk = loudness_curve(y, 0.4, 0.05)
        s2 = (tl >= notes[0].start + 0.2) & (tl <= notes[-1].end)
        row["lufs_momentary_max"] = round(float(lk[s2].max()), 2)
        row["lufs_momentary_median"] = round(float(np.median(lk[s2])), 2)
        long = [e for e in notes if e.duration >= 1.6 and not e.expr]
        if long:
            e = max(long, key=lambda e: e.duration)
            d, r, am = vibrato(y, e.pitch, e.start + 1.0, e.end - 0.05)
            row["vibrato_longest_note"] = {"cents": round(d, 1), "hz": round(r, 2), "level_db": round(am, 2),
                                           "first_0.4s_cents": round(vibrato(y, e.pitch, e.start + 0.03, e.start + 0.4)[0], 1)}
            row["centroid_longest_note_hz"] = round(hcentroid(y, e.pitch, e.start + 0.5, e.end - 0.1))
        if name == "crescendo":
            e = notes[0]
            row["lufs_at_s"] = {f"{u:.1f}": round(level(y, e.start + u - 0.2, e.start + u + 0.2), 1)
                                for u in (0.5, 1.5, 2.5, 3.5, 4.5, 5.5)}
            row["centroid_at_s"] = {f"{u:.1f}": round(hcentroid(y, e.pitch, e.start + u - 0.2, e.start + u + 0.2))
                                    for u in (0.5, 2.5, 5.5)}
        out[name] = row
    return out


def section():
    """The four saxophones together: audition/sax_section_v1.wav (with the hall), _dry.wav, .png, .json."""
    from core.reverb import add_reverb, hall_ir
    from saxophones_section import measure as measure_section, render
    dry, mix, ev, marks = render(seed=0)
    base = HERE / "audition" / f"sax_section_{TAG}"
    wet = add_reverb(mix, -11.0, hall_ir())
    write_wav(str(base) + ".wav", wet)
    write_wav(str(base) + "_dry.wav", mix)
    spectrogram_png(wet, str(base) + ".png", title=f"saxophone section (soprano, alto, tenor, baritone) - {TAG}", marks=marks)
    doc = {"instruments": list(dry), "tag": TAG, "seconds": len(mix) / 48000, "marks": marks, **measure_section(dry, mix, ev, marks)}
    Path(str(base) + ".json").write_text(json.dumps(doc, indent=1), encoding="utf-8", newline="\n")
    print(f"section: {doc['seconds']:.1f} s, mix {doc['mix']}")
    for name, row in doc["sections"].items():
        print(f"   {name:10s} " + "; ".join(f"{k.split('_')[0]} {v['pitch_worst_cents']} c {v['lufs_median']} LUFS" for k, v in row["parts"].items())
              + f" | mix max {row['mix_lufs_momentary_max']} LUFS, peak {row['mix_peak_dbfs']}, balance {row['balance_spread_db']} dB"
              + (f", onsets within {row['hits_onset_spread_ms_max']} ms" if "hits_onset_spread_ms_max" in row else "")
              + (f", swell {row['mix_lufs_at_s']}" if "mix_lufs_at_s" in row else ""))


def main(ids):
    for iid in ids:
        if iid == "section":
            section()
            continue
        inst = create(iid)
        ev, marks, sec = build(inst)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=TAG)
        path = HERE / "audition" / f"{iid}_{TAG}.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["sections"] = measure(inst, ev, sec)
        path.write_text(json.dumps(doc, indent=1), encoding="utf-8", newline="\n")
        d = meas["dry"]
        print(f"{iid}: {meas['seconds']:.1f} s, {d['lufs_integrated']:.1f} LUFS integrated, peak {d['peak_dbfs']:.1f} dBFS, "
              f"clicks {len(d['clicks'])}")
        for name, row in doc["sections"].items():
            print(f"   {name:18s} {row}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["soprano_sax", "alto_sax", "tenor_sax", "baritone_sax", "saxello", "section"])
