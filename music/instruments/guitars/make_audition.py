"""Render the current auditions of the guitars folder.

    python music/instruments/guitars/make_audition.py                    # all four
    python music/instruments/guitars/make_audition.py guitar_classical   # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition. N is the current
version of that instrument (VERSIONS below; bump it when the instrument changes, keep older PNG/JSON).
The JSON also gets the plan's summary: strings used, takes used, the limiter's largest gain reduction; for
guitar_overdrive also what the amplifier did: every section's loudness, how hard its strokes drove the amplifier,
the gains that levelled them and the amplifier's alias floor.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core import SR
from core.analysis import lufs_momentary_max
from core.audition import render_audition

from guitars_audition import guitar_audition, overdrive_audition

VERSIONS = {"guitar_electric": 1, "guitar_acoustic": 1, "guitar_classical": 1, "guitar_overdrive": 1}


def overdrive_summary(inst, ev, marks, seconds: float) -> dict:
    """Per section: loudness of the dry render, the sound, how many strokes, their gains after the amplifier and
    how hard the section drives the amplifier. And the amplifier's alias floor (a sine at the top note)."""
    import guitars_amp as GA
    import guitars_ampcheck as AC
    strokes = inst.last_strokes
    dry = inst.render(ev, seed=0)                       # the same render again (deterministic): dry, for the sections
    di = inst.render_di(ev, seed=0)
    out = {"sections": [], "amp_version": GA.AMP_VERSION}
    for (t0, label), t1 in zip(marks, [m[0] for m in marks[1:]] + [seconds]):
        st = [s for s in strokes if t0 - 0.02 <= s["t"] < t1 - 0.02]
        if not st:
            continue
        snd = st[0]["sound"]
        a, b = int(max(0.0, t0 - 0.05) * SR), int(t1 * SR)
        seg = di[a:b]
        amp = inst.amp(GA.Settings(snd))
        lin = amp.process(seg * 1e-3) * 1e3
        act = amp.process(seg)
        comp = 10 * np.log10((np.mean(AC._kweighted(lin) ** 2) + 1e-30) / (np.mean(AC._kweighted(act) ** 2) + 1e-30))
        g = [s["gain_db"] for s in st]
        out["sections"].append({"section": label, "sound": snd, "strokes": len(st), "lufs_momentary_max": round(lufs_momentary_max(dry[a:b]), 2),
                                "compression_db": round(float(comp), 1), "stroke_gain_db": [round(min(g), 2), round(max(g), 2)]})
    out["alias_floor_top_note_db"] = {}
    for snd in GA.SOUNDS:
        y = GA.Amp(snd).process(AC.probe(1174.66, 2.0))
        out["alias_floor_top_note_db"][snd] = round(AC.alias_floor(y, 1174.66, 0.8, 1.95)["floor_db"], 1)
    return out


def main(ids):
    import instrument as guitars
    for i in ids:
        inst = guitars.INSTRUMENTS[i]()
        ev, marks = overdrive_audition(inst) if i == "guitar_overdrive" else guitar_audition(inst)
        probs = inst.problems(ev)
        if probs:
            raise SystemExit("\n".join(probs))
        tag = f"v{VERSIONS[i]}"
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=tag)
        plan = inst.last_plan
        extra = {"notes": len(ev), "limiter_gain_reduction_db": round(inst.last_gr_db, 2),
                 "strings": dict(sorted(Counter(str(v["string"]) for v in plan).items())),
                 "takes_used": len({v["take"] for v in plan}),
                 "layers": dict(sorted(Counter(v["layer"] for v in plan).items())),
                 "slurred_notes": sum(1 for v in plan if v["slur_from"] >= 0),
                 "notes_ended_by_a_new_pluck": sum(1 for v in plan if v["t_cut"] is not None)}
        path = HERE / "audition" / f"{i}_{tag}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["guitar"] = extra
        if i == "guitar_overdrive":
            data["amplifier"] = overdrive_summary(inst, ev, marks, meas["seconds"])
            for sec in data["amplifier"]["sections"]:
                print(f"    {sec['section']:36s} {sec['sound']:7s} {sec['strokes']:3d} strokes  {sec['lufs_momentary_max']:6.1f} LUFS  "
                      f"compression {sec['compression_db']:5.1f} dB  gains {sec['stroke_gain_db'][0]:+.1f}..{sec['stroke_gain_db'][1]:+.1f} dB")
        path.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
        d = meas["dry"]
        print(f"{i} {tag}: {meas['seconds']:.1f}s  {len(ev)} notes  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  clicks {len(d['clicks'])}"
              f"  limiter GR {inst.last_gr_db:.2f} dB  takes {extra['takes_used']}  slurs {extra['slurred_notes']}")


if __name__ == "__main__":
    main(sys.argv[1:] or list(VERSIONS))
