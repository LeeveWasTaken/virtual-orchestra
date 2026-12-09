"""Renders the woodwind auditions: audition/<id>_<version>.wav (+ _dry.wav, .png, .json).

    python music/instruments/woodwinds/make_audition.py                 bass clarinet and English horn (v7)
    python music/instruments/woodwinds/make_audition.py piccolo contrabassoon      (v6)
    python music/instruments/woodwinds/make_audition.py flute oboe      (v5; clarinet and bassoon stay at v4)

Sections: core.audition.default_audition (scale, staccato run, chord, crescendo, legato leitmotif) plus
  breath   the leitmotif head at pp entering from nothing (params.attack), as in the mysterious intro
  vibrato  one long expressive note: vibrato blooms after the onset, follows the swell (clarinet: straight,
           then the same with params.vib)
  a2       both players, slurred, the leitmotif in diatonic thirds (call-and-response colour)
  flute: flourish (legato 16th run to the top + staccato) | bassoon: ostinato (staccato eighths)
  oboe / clarinet: the lonely intro phrase, pp, whole leitmotif with a breath entry
  flute / oboe (v5): beethoven - the classical idiom phrases of woodwinds_idiom.py (Beethoven 5 I-II style: dolce
           line, recitative / low register, sf inside p, p -> ff run, ff motto)
  piccolo / contrabassoon (v6): finale - phrases in the style of Beethoven 5 IV (woodwinds_idiom.finale_phrases:
           p dolce, sf, p -> ff run, ff motto, the piccolo's exposed run in sixteenths, ff tutti, the Presto)
  bass clarinet / English horn (v7): pp to ff - one note at eight velocities (20..127; the default audition's
           "crescendo" is the same on ONE held note); then woodwinds_idiom.solo_phrases: slow solo, low register, sf in
           p, p to ff run, ff motto, fast passage (slurred, then tongued sixteenths), repeated staccato
The JSON also records woodwind metrics (vibrato, brightness by velocity, legato junction quality).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from core.registry import create  # noqa: E402
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, leitmotif_in_range  # noqa: E402
from woodwinds_metrics import brightness, junction, pitch_mean, vibrato  # noqa: E402

VERSIONS = {"flute": "v5", "oboe": "v5", "clarinet": "v4", "bassoon": "v4",     # unchanged since
            "piccolo": "v6", "contrabassoon": "v6",                             # new in v6
            "bass_clarinet": "v7", "english_horn": "v7"}                        # new in v7
IDS = list(VERSIONS)
Q = SEC_PER_BEAT


def third_above(p: int) -> int:
    """Diatonic third above p in D harmonic minor (C# -> E, D -> F, A -> C#...)."""
    scale = sorted({(pc + 12 * o) for o in range(0, 11) for pc in D_HARMONIC_MINOR})
    i = max(k for k, s in enumerate(scale) if s <= p)
    return scale[i + 2]


def build(inst):
    ev, marks = default_audition(inst, art_sustain="sustain", art_legato="legato", art_short="staccato")
    t = max(e.end for e in ev) + 2.0
    lo, hi = inst.ranges["legato"]
    sh = leitmotif_in_range(int(lo), int(hi))
    # breath: the head cell D A Bb A at pp, entering from nothing
    marks.append((t, "breath pp"))
    head = [(62, 0.0, 2.0), (69, 2.0, 1.0), (70, 3.0, 0.5), (69, 3.5, 1.5)]
    for k, (p, sb, lb) in enumerate(head):
        ev.append(NE(p + sh, t + sb * Q, lb * Q, 40, "legato",
                     params={"attack": 0.6} if k == 0 else {}, expr=[[0, 0.8], [lb * Q, 1.0]]))
    t += 5 * Q + 2.0
    # vibrato: one long swelling note (and the clarinet's optional vibrato)
    marks.append((t, "vibrato"))
    p = int(np.clip(69 + sh, lo, hi))
    ev.append(NE(p, t, 4.0, 100, "sustain", expr=[[0, 0.6], [2.0, 1.0], [4.0, 0.7]]))
    t += 5.0
    if inst.vibrato.amount == 0:
        ev.append(NE(p, t, 4.0, 100, "sustain", expr=[[0, 0.6], [2.0, 1.0], [4.0, 0.7]], params={"vib": 0.8}))
        t += 5.0
    t += 1.0
    if inst.max_polyphony >= 2:
        # a2: the leitmotif in thirds, both players slurred
        marks.append((t, "a2 thirds"))
        for (pp, sb, lb) in LEITMOTIF:
            q = pp + sh
            up = third_above(q)
            if up > hi:
                continue
            ev.append(NE(q, t + sb * Q, lb * Q, 82, "legato", track="2"))
            ev.append(NE(up, t + sb * Q, lb * Q, 86, "legato", track="1"))
        t += 12 * Q + 2.0
    if inst.id in ("piccolo", "contrabassoon"):
        pass                     # their role is the finale: the phrases of woodwinds_idiom.finale_phrases below
    elif inst.id == "flute":
        marks.append((t, "flourish"))
        run = [p for p in range(74, 97) if p % 12 in D_HARMONIC_MINOR]
        for k, p in enumerate(run):
            ev.append(NE(p, t + k * Q / 4, Q / 4, 90 + k, "legato"))
        t += len(run) * Q / 4
        for k, p in enumerate([93, 89, 86, 81, 86, 89, 93, 98 - 2]):
            ev.append(NE(min(p, 96), t + k * Q / 2, Q / 4, 104, "staccato"))
        t += 4 * Q + 2.0
    elif inst.id == "bassoon":
        marks.append((t, "ostinato"))
        pat = [38, 45, 50, 45, 38, 45, 49, 45]
        for bar in range(2):
            for k, p in enumerate(pat):
                ev.append(NE(p, t + (bar * 8 + k) * Q / 2, Q / 2 * 0.6, 100 if k % 4 == 0 else 86, "staccato"))
        t += 8 * Q + 2.0
    else:
        marks.append((t, "lonely intro"))
        for k, (pp, sb, lb) in enumerate(LEITMOTIF):
            ev.append(NE(pp + sh, t + sb * Q, lb * Q, 52 if sb < 8 else 46, "legato",
                         params={"attack": 0.8} if k == 0 else {}, expr=[[0, 0.85], [lb * Q, 1.0]]))
        t += 12 * Q + 2.0
    if getattr(inst, "dyn_cal", False):
        from woodwinds_idiom import FINALE, NAMES, SOLO, phrases
        if inst.id in SOLO:      # pp to ff on one note, velocity by velocity
            marks.append((t, "pp to ff"))
            pq = int(round((lo + hi) / 2))
            for k, v in enumerate((20, 36, 50, 64, 78, 92, 108, 127)):
                ev.append(NE(pq, t + k * 1.3, 1.1, v, "sustain"))
            t += 8 * 1.3 + 1.5
        if inst.id in FINALE:    # one mark per phrase: dolce, sf, cresc, motto, run, tutti, presto
            for name, v in phrases(inst.id).items():
                marks.append((t + v[0].start, f"finale {name}"))
        elif inst.id in SOLO:    # one mark per phrase: slow solo, low register, sf, p to ff run, motto, fast passage
            for name, v in phrases(inst.id).items():
                marks.append((t + v[0].start, NAMES[name]))
        else:
            marks.append((t, "beethoven"))
        ph = [e for v in phrases(inst.id).values() for e in v]
        for e in ph:
            ev.append(NE(e.pitch, t + e.start, e.duration, e.velocity, e.articulation, expr=e.expr, params=e.params))
        t += max(e.end for e in ph) + 2.0
    return ev, marks


def metrics(inst) -> dict:
    lo, hi = inst.ranges["sustain"]
    mid = int(round((lo + hi) / 2))
    out = {}
    pv, vkw = (mid + 2, {}) if lo >= 34 else (55, {"nfr": 4096})        # contrabassoon: as in the test
    y = inst.render([NE(pv, 0.0, 3.5, 104, "sustain")], seed=4)
    d, r, am = vibrato(y, pv, 1.0, 3.4, **vkw)
    out["vibrato_f"] = {"depth_cents": round(d, 2), "rate_hz": round(r, 2), "am_db": round(am, 2)}
    out["brightness_by_velocity"] = {}
    for v in (30, 64, 96, 120):
        cen, hb = brightness(inst.render([NE(mid, 0.0, 2.0, v, "sustain")], seed=3), mid, 0.4, 1.8)
        out["brightness_by_velocity"][str(v)] = {"centroid_hz": round(cen), "harmonic_brightness_db": round(hb, 2)}
    sh = leitmotif_in_range(int(lo), int(hi))
    ev = [NE(p + sh, 0.3 + sb * Q, lb * Q, 88, "legato") for (p, sb, lb) in LEITMOTIF]
    y = inst.render(ev, seed=3)
    js = [junction(y, b.start, a.pitch, b.pitch) for a, b in zip(ev[:-1], ev[1:]) if b.start - a.start >= 0.25]
    fr = (lambda e: None) if lo >= 34 else (lambda e: 4096 if e.duration < 0.5 else 8192)
    res = [j["old_residue_db"] for j in js if np.isfinite(j["old_residue_db"])]
    out["leitmotif"] = {"worst_pitch_cents": round(max(abs(pitch_mean(y, e.pitch, e.start + 0.07, e.end - 0.03, force_nfr=fr(e)))
                                                       for e in ev), 2),
                        "max_junction_dip_db": round(max(j["dip_db"] for j in js), 2),
                        "max_old_residue_db": round(max(res), 2) if res else None}
    if getattr(inst, "dyn_cal", False):
        from woodwinds_idiom import SOLO, measure, short_run
        out["beethoven_idiom" if inst.id not in SOLO else "phrases"] = measure(inst)
        if inst.id in SOLO:
            out["short_notes_p_f_ff"] = short_run(inst)
    return out


def main(ids):
    for iid in ids:
        inst = create(iid)
        ev, marks = build(inst)
        VERSION = VERSIONS[iid]
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=VERSION)
        meas["woodwinds"] = metrics(inst)
        path = HERE / "audition" / f"{iid}_{VERSION}.json"
        path.write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
        dry = meas["dry"]
        print(f"{iid} {VERSION}: {meas['seconds']:.1f} s, LUFS-I {dry['lufs_integrated']:.1f}, peak {dry['peak_dbfs']:.1f}, "
              f"clicks {len(dry['clicks'])}, centroid {dry['centroid_hz']:.0f} Hz, {json.dumps(meas['woodwinds'])}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["bass_clarinet", "english_horn"])
