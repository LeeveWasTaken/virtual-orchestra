"""Render the timpani audition: python music/instruments/timpani/make_audition.py [tag]   (default tag = VERSION)

Sections: the core.audition default (scale, two-drum chord, velocity ramp, leitmotif fragment in range) plus
the jobs the timpani have in the theme: the D2/A2 key notes, soft D-A pedal rolls, the eighth-note ostinato with
accents, a pp->ff roll crescendo into a two-drum ff hit, a swell, chokes, and a 12 s steady roll.
Writes audition/timpani_<tag>.wav (+ _dry.wav, .png, .json) and adds timpani-specific measurements to the json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent as N  # noqa: E402

import instrument as ti  # noqa: E402
from timpani_measure import roll_texture  # noqa: E402

VERSION = "v3"
B = SEC_PER_BEAT


def build(inst):
    ev, marks = default_audition(inst)
    t = max(e.end for e in ev) + 2.0
    # key notes of the theme, mf, each left to ring for a beat and a half
    marks.append((t, "D minor notes"))
    for k, p in enumerate((38, 45, 50, 41, 43, 48, 46, 53, 57)):
        ev.append(N(p, t + k * 1.5 * B, 1.4 * B, 88, "hit"))
    t += 9 * 1.5 * B + 2.0
    # intro: soft D-A pedal rolls (swelling a little), one drum after the other
    marks.append((t, "pedal rolls pp"))
    ev.append(N(38, t, 4 * B * 2, 46, "roll", expr=[[0, 0.75], [2.5, 1.0], [5.0, 0.8]]))
    ev.append(N(45, t + 8 * B, 4 * B * 2, 44, "roll", expr=[[0, 0.8], [2.5, 1.0], [5.0, 0.7]]))
    t += 16 * B + 2.0
    # build: eighth-note ostinato D2 / A2 with accents on 1 and the 'and' of 2, two bars, crescendo
    marks.append((t, "ostinato"))
    pat = [38, 38, 45, 38, 38, 45, 38, 45]
    acc = [1, 0, 0, 1, 0, 0, 1, 0]
    for k in range(32):
        v = 62 + 30 * acc[k % 8] + k * 0.8
        ev.append(N(pat[k % 8], t + k * B / 2, B / 2 * 0.95, min(v, 127), "hit"))
    t += 16 * B + 2.0
    # the big roll crescendo into the climax: D2 roll pp -> fff over two bars, then D2 + A2 struck together
    marks.append((t, "roll cresc -> hit"))
    ev.append(N(38, t, 8 * B, 124, "roll", expr=[[0, 0.1], [3.0, 0.35], [5.0, 1.0]]))
    ev.append(N(38, t + 8 * B, 4 * B, 124, "hit"))
    ev.append(N(45, t + 8 * B, 4 * B, 118, "hit"))
    t += 12 * B + 2.5
    marks.append((t, "swell A2"))
    ev.append(N(45, t, 6 * B, 112, "swell"))
    ev.append(N(45, t + 6 * B, 2 * B, 110, "choke"))
    t += 8 * B + 2.0
    marks.append((t, "chokes"))
    for k, p in enumerate((50, 45, 38, 50)):
        ev.append(N(p, t + k * B, B, 112, "choke"))
    t += 4 * B + 2.0
    marks.append((t, "steady roll mf 12 s"))
    ev.append(N(43, t, 12.0, 80, "roll"))
    steady = (t, t + 12.0)
    return ev, marks, steady


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    inst = ti.Timpani()
    ev, marks, steady = build(inst)
    meas = render_audition(inst, ev, marks, HERE / "audition", tag=tag)
    dry = inst.render(ev, seed=0)
    meas["timpani"] = {"steady_roll_texture": roll_texture(dry, steady[0] + 1.0, steady[1] - 0.5),
                       "events": len(ev)}
    p = HERE / "audition" / f"timpani_{tag}.json"
    p.write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    print(json.dumps({k: meas["dry"][k] for k in ("lufs_integrated", "lufs_momentary_max", "peak_dbfs", "true_peak_dbtp", "bands_db", "centroid_hz")}, indent=1))
    print("clicks:", meas["dry"]["clicks"][:8])
    print("steady roll:", meas["timpani"]["steady_roll_texture"])


if __name__ == "__main__":
    main()
