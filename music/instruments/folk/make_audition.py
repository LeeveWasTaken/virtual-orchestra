"""Render the current auditions of the folk folder.

    python music/instruments/folk/make_audition.py               # all seven
    python music/instruments/folk/make_audition.py kalimba       # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition. N is the current
version of that instrument (VERSIONS below; bump it when the instrument changes, keep older PNG/JSON).

Every audition: a scale over the whole range, a tune (the leitmotif), chords and arpeggios, one phrase at three
dynamics, then what the id has of its own (models, mallets, stopped notes, vibrato, bends, tremolo, bowing).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core import SEC_PER_BEAT
from core.audition import render_audition
from core.events import NoteEvent
from core.theory import LEITMOTIF, leitmotif_in_range

N = NoteEvent
VERSIONS = {"kalimba": 1, "mbira": 1, "dan_tranh": 1, "folk_harp": 1, "psaltery": 1, "strumstick": 1, "balafon": 1}
D_MINOR = (0, 2, 3, 5, 7, 8, 10)          # D natural minor, as pitch classes above D


def scale_over(lo: int, hi: int) -> list[int]:
    return [p for p in range(lo, hi + 1) if (p - 2) % 12 in D_MINOR]


class Reel:
    def __init__(self, inst):
        self.inst, self.ev, self.marks, self.t = inst, [], [], 0.3

    def mark(self, label):
        self.marks.append((self.t, label))

    def run(self, label, pitches, art, step=0.18, vel=84, length=None, params=None, gap=1.2):
        self.mark(label)
        for k, p in enumerate(pitches):
            self.ev.append(N(p, self.t + k * step, length or step * 0.95, float(np.clip(vel + 8 * np.sin(k / 3), 1, 127)), art, params=dict(params or {})))
        self.t += len(pitches) * step + gap

    def tune(self, label, art, params=None, last_art=None, gap=1.5, expr_last=None):
        lo, hi = (int(v) for v in self.inst.ranges[art])
        sh = leitmotif_in_range(lo, hi)
        self.mark(label)
        for i, (p, sb, lb) in enumerate(LEITMOTIF):
            last = i == len(LEITMOTIF) - 1
            a = (last_art or art) if last else art
            self.ev.append(N(p + sh, self.t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, 92 if sb < 4 else 84, a, params=dict(params or {}),
                             expr=expr_last if (last and expr_last) else None))
        self.t += 12 * SEC_PER_BEAT + gap
        return 62 + sh

    def chords(self, label, base, art, params=None, gap=1.5):
        """i - iv - V - i in D minor around `base`: each arpeggiated, the last as a block chord."""
        lo, hi = (int(v) for v in self.inst.ranges[art])
        poly = min(4, self.inst.max_polyphony)
        self.mark(label)
        prog = [(0, 3, 7, 12), (5, 8, 12, 17), (-5, 1, 4, 7), (0, 3, 7, 12)]
        for c, ch in enumerate(prog):
            ps = [base + d for d in ch if lo <= base + d <= hi][:poly]
            if c < 3:
                for k, p in enumerate(ps + ps[-2::-1]):
                    self.ev.append(N(p, self.t + k * 0.16, 0.15, 84, art, params=dict(params or {})))
                self.t += (2 * len(ps) - 1) * 0.16 + 0.25
            else:
                for p in ps:
                    self.ev.append(N(p, self.t, 2.2, 90, art, params=dict(params or {})))
                self.t += 2.2 + gap

    def dynamics(self, label, base, art, params=None, gap=1.5):
        lo, hi = (int(v) for v in self.inst.ranges[art])
        cell = [p for p in (base, base + 7, base + 8, base + 7) if lo <= p <= hi]
        for name, vel in (("pp", 36), ("mf", 80), ("ff", 122)):
            self.marks.append((self.t, f"{label} {name}"))
            for k, p in enumerate(cell):
                self.ev.append(N(p, self.t + k * 0.3, 0.28, vel, art, params=dict(params or {})))
            self.t += len(cell) * 0.3 + 0.9
        self.t += gap - 0.9


def build(inst_id: str):
    import instrument as folk
    inst = folk.INSTRUMENTS[inst_id]()
    r = Reel(inst)
    ref = "hit" if "hit" in inst.ranges else "sustain"
    lo, hi = (int(v) for v in inst.ranges[ref])
    sc = scale_over(lo, hi)
    if inst_id in ("kalimba", "mbira"):
        r.run("scale", sc + sc[-2::-1], "hit", step=0.16)
        base = r.tune("leitmotif", "hit")
        r.chords("arpeggios, chord", base, "hit")
        r.dynamics("three dynamics", base, "hit")
        r.run("stopped (staccato)", sc[len(sc) // 4: 3 * len(sc) // 4], "staccato", step=0.2)
        r.run("held and damped (sustain)", [base, base + 3, base + 7, base + 12], "sustain", step=0.6, length=0.5)
        for m in [m for m in inst.MODELS if m != inst.DEFAULT_MODEL]:
            mlo, mhi = (int(v) for v in inst.model_ranges(m)["hit"])
            ms = scale_over(mlo, mhi)
            r.run(f"model {m}: scale", ms + ms[-2::-1], "hit", step=0.14, params={"model": m})
        r.run("own tuning: the pentatonic of the tines" if inst_id == "kalimba" else "own tuning",
              [p for p in sorted(inst.own_tuning()) if lo <= p <= hi], "hit", step=0.3, params={"tuning": "own"}, gap=2.0)
    elif inst_id == "dan_tranh":
        r.run("scale", sc + sc[-2::-1], "sustain", step=0.16)
        base = r.tune("leitmotif", "sustain")
        r.tune("leitmotif with vibrato", "vibrato")
        r.chords("arpeggios, chord", base, "sustain")
        r.dynamics("three dynamics", base, "sustain")
        r.mark("bends (press, hold, release)")
        for k, p in enumerate((base - 5, base, base + 7)):
            r.ev.append(N(p, r.t + 2.2 * k, 2.0, 96, "sustain", params={"bend": [[0, 0], [0.2, 0], [0.55, 2.0], [1.2, 2.0], [1.6, 0.0]]}))
        r.t += 6.6 + 0.8
        r.run("twang: whole (params.twang = 1)", [base - 12, base - 10, base - 7, base - 5, base], "sustain", step=0.5, vel=120, length=0.45, params={"twang": 1.0})
        r.mark("tremolo crescendo")
        for k, p in enumerate((base, base + 7)):
            r.ev.append(N(p, r.t + 0.02 * k, 5.0, 120, "tremolo", expr=[[0.0, 0.15], [4.5, 1.0], [5.0, 1.0]]))
        r.t += 5.0 + 1.5
        r.run("stopped (staccato)", sc[len(sc) // 4: 3 * len(sc) // 4], "staccato", step=0.2, gap=2.0)
    elif inst_id == "folk_harp":
        r.run("scale", sc + sc[-2::-1], "sustain", step=0.13)
        base = r.tune("leitmotif", "sustain")
        r.chords("arpeggios, chord", base, "sustain")
        r.dynamics("three dynamics", base, "sustain")
        r.run("glissando, let ring (params.ring)", sc, "sustain", step=0.045, vel=78, length=0.04, params={"ring": True}, gap=4.0)
        slo, shi = (int(v) for v in inst.ranges["staccato"])
        r.run("stopped (staccato)", [p for p in sc if slo <= p <= shi][6:26], "staccato", step=0.2, gap=2.0)
    elif inst_id == "psaltery":
        r.run("scale, plucked (pizzicato)", sc + sc[-2::-1], "pizzicato", step=0.18)
        r.run("scale, spiccato bow (staccato)", sc + sc[-2::-1], "staccato", step=0.18)
        r.mark("scale, bowed (sustain)")
        for k, p in enumerate(sc):
            r.ev.append(N(p, r.t + k * 0.9, 0.85, 84, "sustain"))
        r.t += len(sc) * 0.9 + 3.0
        base = r.tune("leitmotif, bowed", "sustain", gap=3.0)
        r.chords("arpeggios, chord (pizzicato)", base, "pizzicato")
        r.dynamics("three dynamics (pizzicato)", base, "pizzicato")
        r.mark("bowed swell, two bows")
        for k, p in enumerate((base, base + 7)):
            r.ev.append(N(p, r.t + 0.4 * k, 5.0, 115, "sustain", expr=[[0.0, 0.2], [3.5, 1.0], [5.0, 0.5]]))
        r.t += 5.4 + 3.5
    elif inst_id == "strumstick":
        r.run("scale", sc + sc[-2::-1], "sustain", step=0.17)
        base = r.tune("leitmotif", "sustain")
        r.mark("strummed chords (three strings)")
        for c, ch in enumerate(((0, 7, 12), (5, 12, 17), (7, 14, 19), (0, 7, 12))):      # D, G, A, D on the open tuning D-A-D
            for rep in range(2):
                for k, d in enumerate(ch):
                    r.ev.append(N(lo + d, r.t + 0.025 * k, 0.5, 88 - 10 * rep, "sustain"))
                r.t += 0.6
        r.t += 1.5
        r.chords("arpeggios, chord", base, "sustain")
        r.dynamics("three dynamics", base, "sustain")
        r.run("stopped (staccato)", sc[len(sc) // 4: 3 * len(sc) // 4], "staccato", step=0.2, gap=2.0)
    else:   # balafon
        for m in ("trad", "hard", "soft"):
            r.run(f"scale, {m} mallets", sc + sc[-2::-1], "hit", step=0.15, params={"mallet": m})
        base = r.tune("leitmotif (rolled landing)", "hit", last_art="roll", expr_last=[[0.0, 0.4], [1.8, 1.0]])
        r.chords("arpeggios, chord", base, "hit")
        r.dynamics("three dynamics", base, "hit")
        r.mark("crescendo roll, two mallets a fifth apart")
        for k, p in enumerate((base, base + 7)):
            r.ev.append(N(p, r.t + 0.03 * k, 4.5, 120, "roll", expr=[[0.0, 0.12], [4.0, 1.0], [4.5, 1.0]]))
        r.t += 4.5 + 1.5
    return inst, r.ev, r.marks


def main(ids):
    for i in ids:
        inst, ev, marks = build(i)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=f"v{VERSIONS[i]}")
        d = meas["dry"]
        print(f"{i} v{VERSIONS[i]}: {meas['seconds']:.1f}s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  clicks {len(d['clicks'])}"
              f"  limiter GR {getattr(inst, 'last_gr_db', 0.0):.2f} dB", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or list(VERSIONS))
