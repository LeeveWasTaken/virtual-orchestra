"""Render the auditions of the cymbals and fx (current tag below), plus a combined 96 BPM demo.

    python music/instruments/cymbals_fx/make_audition.py            # tag = TAG
    python music/instruments/cymbals_fx/make_audition.py v2         # explicit tag

Writes audition/<id>_<tag>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition for
  cymbals            every key and articulation, velocity ramps, swells of several lengths, a 96 BPM demo
  fx                 every key, velocity ramps, swells of several lengths, a 96 BPM demo
  cymbals_fx_demo    both together (8 bars at 96 BPM): tam-tam swell + reverse swell into an impact and a
                     crash on a downbeat, iron impacts as the reliquary machine, a cymbal swell into a crash,
                     a riser into the climax downbeat, a downlifter after it
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core import SEC_PER_BAR, SEC_PER_BEAT
from core.audition import render_audition
from core.events import NoteEvent
from core.instrument import Instrument

import instrument as I

TAG = "v4"
BAR, BEAT = SEC_PER_BAR, SEC_PER_BEAT
OUT = HERE / "audition"


def N(k, t, d, v, art, **kw):
    return NoteEvent(k, round(t, 4), d, v, art, **kw)


def cymbals_events():
    ev, marks = [], []
    t = 0.5
    marks.append((t, "keys"))
    ev += [N(49, t, 0.5, 100, "hit")]; t += 3.5
    ev += [N(49, t, BEAT, 110, "choke")]; t += 1.75
    ev += [N(51, t, 0.5, 100, "hit")]; t += 3.0
    ev += [N(51, t, 3.0, 96, "roll", expr=[[0, 0.35], [1.5, 1.0], [3.0, 0.55]])]; t += 6.5
    ev += [N(51, t, BAR, 100, "swell")]; t += BAR + 4.0
    ev += [N(53, t + k * BEAT, 0.3, v, "hit") for k, v in enumerate((100, 70, 85, 120))]; t += 5.0
    ev += [N(52, t, 0.5, 110, "hit")]; t += 7.0
    ev += [N(52, t, 2 * BAR, 100, "swell")]; t += 2 * BAR + 6.0
    ev += [N(54, t, 0.5, 105, "hit")]; t += 7.0
    marks.append((t, "vel ramps"))
    for k, n, gap in ((49, 8, BAR / 2), (51, 8, BAR / 2), (53, 6, BEAT), (52, 5, BAR), (54, 5, BAR)):
        for i in range(n):
            ev.append(N(k, t + i * gap, 0.3, int(20 + i * (107 / (n - 1))), "hit"))
        t += n * gap + 3.0
    marks.append((t, "swells 1/2.5/5/7.5 s"))
    for d in (1.0, 2.5, 5.0, 7.5):
        ev.append(N(51, t, d, 100, "swell"))
        ev.append(N(52, t + d + 3.0, d, 100, "swell"))
        t += 2 * d + 7.0
    # demo at 96 BPM, bars of 2.5 s
    t0 = t + 1.0
    marks.append((t0, "demo 96 BPM"))
    b = lambda bar, beat=0.0: t0 + (bar - 1) * BAR + beat * BEAT
    ev += [N(52, b(1), 0.5, 55, "hit"), N(54, b(1), 0.5, 70, "hit")]                 # dark opening: tam-tam + gong
    ev += [N(51, b(1, 0.5), 2 * BAR - 0.5 * BEAT, 100, "swell")]                    # 2-bar swell ...
    ev += [N(49, b(3), 0.5, 118, "hit"), N(53, b(3, 2), 0.3, 90, "hit"), N(53, b(3, 3), 0.3, 80, "hit")]   # ... into a crash
    ev += [N(51, b(4), BAR, 95, "swell"), N(49, b(5), BEAT, 112, "choke")]          # 1-bar swell into a choked clash
    ev += [N(51, b(5, 2), 2 * BAR - 2 * BEAT, 90, "roll", expr=[[0, 0.2], [2 * BAR - 2 * BEAT, 1.0]])]   # crescendo roll ...
    ev += [N(52, b(7), 0.5, 124, "hit"), N(49, b(7), 0.5, 124, "hit")]             # ... into the climax: tam-tam + clash
    ev += [N(53, b(8, k), 0.3, 70 + 10 * k, "hit") for k in (0, 1, 2, 3)]
    t = b(10)
    return ev, marks


def fx_events():
    ev, marks = [], []
    t = 0.5
    marks.append((t, "keys"))
    ev += [N(60, t, BAR, 100, "swell")]; t += BAR + 2.0
    ev += [N(61, t, BAR, 100, "swell")]; t += BAR + 2.0
    ev += [N(36, t, 0.5, 100, "hit")]; t += 5.0
    ev += [N(38, t, 0.5, 100, "hit")]; t += 5.0
    ev += [N(40, t, BAR, 100, "hit")]; t += BAR + 2.0
    marks.append((t, "vel ramps"))
    for k in (36, 38):
        for i, v in enumerate((30, 55, 80, 105, 127)):
            ev.append(N(k, t + i * BAR, 0.5, v, "hit"))
        t += 5 * BAR + 2.0
    for k, art in ((60, "swell"), (40, "hit")):
        for v in (40, 80, 120):
            ev.append(N(k, t, BAR, v, art))
            t += BAR + 1.5
    marks.append((t, "swells 1/2.5/5 s"))
    for d in (1.0, 2.5, 5.0):
        ev.append(N(60, t, d, 100, "swell")); t += d + 1.5
        ev.append(N(61, t, d, 100, "swell")); t += d + 1.5
    t0 = t + 1.0
    marks.append((t0, "demo 96 BPM"))
    b = lambda bar, beat=0.0: t0 + (bar - 1) * BAR + beat * BEAT
    for bar in (1, 2):                                                             # the reliquary machine: the head rhythm
        for beat, v in ((0, 100), (2, 84), (3, 92), (3.5, 80)):                    # of "The Tithe" (half, q, 8th, 8th)
            ev.append(N(38, b(bar, beat), 0.3, v, "hit"))
    ev += [N(61, b(3), BAR, 105, "swell"), N(36, b(4), 0.5, 110, "hit")]            # reverse swell into an impact
    ev += [N(60, b(4, 2), 2 * BAR - 2 * BEAT, 110, "swell")]                       # riser into the climax downbeat
    ev += [N(36, b(6), 0.5, 124, "hit"), N(38, b(6), 0.5, 118, "hit"), N(40, b(6, 1), BAR, 95, "hit")]
    return ev, marks


class Demo(Instrument):
    """Audition-only router: events with instrument='fx' go to the fx, the rest to the cymbals."""
    id = "cymbals_fx_demo"
    family = "percussion"
    unpitched = True
    ranges = {"hit": (36, 54), "choke": (49, 49), "roll": (51, 51), "swell": (51, 61)}
    max_polyphony = 12
    tail = 16.0

    def __init__(self):
        super().__init__()
        self.cym = I.INSTRUMENTS["cymbals"]()
        self.fx = I.INSTRUMENTS["fx"]()

    def problems(self, notes):
        return (self.cym.problems([e for e in notes if e.instrument != "fx"])
                + self.fx.problems([e for e in notes if e.instrument == "fx"]))

    def render_notes(self, notes, n, rng):
        seed = int(rng.integers(0, 1 << 30))
        out = np.zeros((n, 2))
        for inst, sel in ((self.cym, [e for e in notes if e.instrument != "fx"]), (self.fx, [e for e in notes if e.instrument == "fx"])):
            if sel:
                y = inst.render(sel, seed=seed).astype(np.float64)
                out[: min(n, len(y))] += y[:n]
        from cymbals_fx_dsp import limit
        return limit(out, -1.5)


def demo_events():
    ev, marks = [], []
    t0 = 0.5
    b = lambda bar, beat=0.0: t0 + (bar - 1) * BAR + beat * BEAT
    C = lambda *a, **kw: N(*a, **kw)
    F = lambda *a, **kw: NoteEvent(*a, instrument="fx", **kw)
    marks += [(b(1), "tam-tam swell + reverse"), (b(3), "impact+crash"), (b(5), "swell->clash"), (b(6, 2), "riser"),
              (b(8), "climax"), (b(9), "downlifter")]
    ev += [C(52, b(1), 2 * BAR, 85, "swell"), F(61, b(2), BAR, 100, "swell")]
    ev += [F(36, b(3), 0.5, 112, "hit"), C(49, b(3), 0.5, 116, "hit"), C(54, b(3), 0.5, 90, "hit")]
    for bar in (3, 4):
        for beat, v in ((1, 92), (3, 88)):
            ev.append(F(38, b(bar, beat), 0.3, v, "hit"))
        ev.append(C(53, b(bar, 2.5), 0.3, 80, "hit"))
    ev += [C(51, b(4), BAR, 100, "swell"), C(49, b(5), BEAT, 110, "choke"), F(38, b(5), 0.3, 110, "hit")]
    ev += [F(60, b(6, 2), 2 * BAR - 2 * BEAT, 115, "swell"), C(51, b(7), BAR, 105, "swell")]
    ev += [F(36, b(8), 0.5, 127, "hit"), C(49, b(8), 0.5, 127, "hit"), C(52, b(8), 0.5, 120, "hit"), F(38, b(8), 0.4, 115, "hit")]
    ev += [F(40, b(9), BAR, 100, "hit"), C(51, b(10), 2 * BAR, 50, "roll", expr=[[0, 1.0], [2 * BAR, 0.3]])]
    return ev, marks


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else TAG
    for inst, (ev, marks) in ((I.INSTRUMENTS["cymbals"](), cymbals_events()), (I.INSTRUMENTS["fx"](), fx_events()),
                              (Demo(), demo_events())):
        m = render_audition(inst, ev, marks, OUT, tag=tag, seed=0)
        d = m["dry"]
        print(f"{inst.id}_{tag}: {m['seconds']:.1f}s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}  "
              f"peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  clicks {len(d['clicks'])}  wet trim {m['wet_trim_db']:.1f}")


if __name__ == "__main__":
    main()
