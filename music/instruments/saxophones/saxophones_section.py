"""A four-part saxophone section (soprano, alto, tenor, baritone) for the audition and the tests: what the four
instruments do TOGETHER (chords in tune with each other, parts in balance, hits that land as one).

    parts()                 the passage: {instrument id: note events}, and its sections
    render(seed)            every part dry, and their mix on four seats (the mix is this file's own, for listening
                            and measuring: the real seats are the mixer's)
    measure(dry, mix)       per section: every note's pitch, each part's loudness, the mix's loudness and peak

Sounding pitches, D minor: a chorale (slurred, little vibrato), section hits (staccato, then an accented chord),
the leitmotif in four octaves, and one chord from pp to ff and back.
"""
from __future__ import annotations

import numpy as np

from core import SR
from core.analysis import find_clicks, loudness_curve, lufs_integrated, peak_db
from core.dsp import pan_stereo
from core.events import NoteEvent as NE
from core.registry import create
from core.theory import LEITMOTIF
from saxophones_metrics import level, pitch_mean

IDS = ("soprano_sax", "alto_sax", "tenor_sax", "baritone_sax")
SEATS = {"soprano_sax": -0.25, "alto_sax": -0.10, "tenor_sax": 0.10, "baritone_sax": 0.25}      # pan, for this mix
# chords, top voice first (soprano, alto, tenor, baritone)
CHORALE = [(74, 69, 65, 50), (74, 70, 67, 46), (73, 69, 64, 45), (74, 69, 65, 38),
           (77, 70, 65, 46), (76, 70, 67, 43), (76, 73, 67, 45), (74, 69, 65, 38)]
HITS = [(74, 69, 65, 50), (74, 69, 65, 50), (74, 70, 67, 43), (73, 69, 64, 45), (74, 69, 65, 50), (77, 72, 69, 53),
        (76, 73, 67, 45), (74, 69, 65, 38)]
OCTAVES = {"soprano_sax": 12, "alto_sax": 0, "tenor_sax": -12, "baritone_sax": -24}                 # leitmotif from D4
SWELL = (76, 69, 65, 38)                                                                             # D minor, add 9


def parts() -> tuple[dict, list[tuple[float, str]]]:
    ev = {i: [] for i in IDS}
    marks = []
    t = 0.3
    marks.append((t, "chorale"))
    for k, chord in enumerate(CHORALE):
        last = k == len(CHORALE) - 1
        for i, p in zip(IDS, chord):
            ev[i].append(NE(p, t, 4.0 if last else 2.0, 78, "legato" if k else "sustain", params={"vib": 0.3},
                            expr=[[0.0, 0.8], [1.5, 1.0], [4.0, 0.55]] if last else None))
        t += 4.0 if last else 2.0
    t += 1.2
    marks.append((t, "hits"))
    for k, chord in enumerate(HITS):
        last = k == len(HITS) - 1
        for i, p in zip(IDS, chord):
            ev[i].append(NE(p, t, 1.6 if last else 0.14, 108 if last else 100, "marcato" if last else "staccato",
                            params={"vib": 0.3} if last else {}))
        t += 1.6 if last else (0.5 if k % 3 == 2 else 0.25)
    t += 1.2
    marks.append((t, "octaves"))
    beat = 60.0 / 84.0
    for (p, sb, lb) in LEITMOTIF:
        for i in IDS:
            ev[i].append(NE(p + OCTAVES[i], t + sb * beat, lb * beat, 92, "legato" if sb else "sustain", params={"vib": 0.5}))
    t += 12 * beat + 1.2
    marks.append((t, "swell"))
    for i, p in zip(IDS, SWELL):
        ev[i].append(NE(p, t, 7.0, 124, "sustain", params={"vib": 0.3}, expr=[[0.0, 0.15], [4.0, 1.0], [7.0, 0.2]]))
    t += 7.0 + 0.6
    return ev, marks


def render(seed: int = 0) -> tuple[dict, np.ndarray, dict, list]:
    """(dry render per id, their mix, events, marks). The parts are centred mono sources: the mix puts them on
    four seats, at equal gain."""
    ev, marks = parts()
    dry = {i: create(i).render(ev[i], seed=seed + k) for k, i in enumerate(IDS)}
    n = max(len(y) for y in dry.values())
    mix = np.zeros((n, 2))
    for i, y in dry.items():
        mix[: len(y)] += pan_stereo(y, SEATS[i], 0.0)
    return dry, mix, ev, marks


def measure(dry: dict, mix: np.ndarray, ev: dict, marks: list) -> dict:
    out = {"mix": {"lufs_integrated": round(lufs_integrated(mix), 2), "peak_dbfs": round(peak_db(mix), 2),
                   "clicks": len(find_clicks(mix))}, "sections": {}}
    bounds = [m[0] for m in marks] + [len(mix) / SR]
    for k, (t0, name) in enumerate(marks):
        t1 = bounds[k + 1]
        row = {"parts": {}}
        for i in IDS:
            notes = [e for e in ev[i] if t0 - 1e-6 <= e.start < t1]
            stac = [e.articulation == "staccato" for e in notes]
            cents = [pitch_mean(dry[i], e.pitch, e.start + (0.0 if s else 0.06), e.start + (0.2 if s else e.duration - 0.02))
                     for e, s in zip(notes, stac)]
            tl, lk = loudness_curve(dry[i], 0.4, 0.05)
            sel = (tl >= t0 + 0.2) & (tl <= t1 - 0.4)
            row["parts"][i] = {"notes": len(notes), "pitch_worst_cents": round(float(np.nanmax(np.abs(cents))), 2),
                               "lufs_momentary_max": round(float(lk[sel].max()), 2),
                               "lufs_median": round(float(np.median(lk[sel])), 2)}
        tl, lk = loudness_curve(mix, 0.4, 0.05)
        sel = (tl >= t0 + 0.2) & (tl <= t1 - 0.4)
        row["mix_lufs_momentary_max"] = round(float(lk[sel].max()), 2)
        row["mix_peak_dbfs"] = round(peak_db(mix[int(t0 * SR):int(t1 * SR)]), 2)
        med = [row["parts"][i]["lufs_median"] for i in IDS]
        row["balance_spread_db"] = round(max(med) - min(med), 2)
        if name == "hits":           # do the four attacks land together? the -20 dB point of every part on every hit
            spread = []
            for e in [e for e in ev[IDS[0]] if t0 - 1e-6 <= e.start < t1]:
                on = []
                for i in IDS:
                    seg = dry[i][int((e.start - 0.02) * SR):int((e.start + 0.12) * SR), 0].astype(np.float64)
                    env = 10 * np.log10(np.convolve(seg ** 2, np.ones(96) / 96, "same") + 1e-20)
                    on.append(float(np.nonzero(env > env.max() - 20)[0][0]) / SR - 0.02)
                spread.append(max(on) - min(on))
            row["hits_onset_spread_ms_max"] = round(1000 * max(spread), 1)
        if name == "swell":
            e = ev[IDS[0]][-1]
            row["mix_lufs_at_s"] = {f"{u:.1f}": round(level(mix, e.start + u - 0.2, e.start + u + 0.2), 1) for u in (0.5, 2.0, 4.0, 5.5, 6.7)}
        out["sections"][name] = row
    return out
