"""Render the horn audition: the standard sections (scale, staccato run, chord, crescendo, leitmotif) plus the
horn's jobs in the theme: dark pp intro chords with a swell, the leitmotif ff in its heroic register (marcato
head, slurred), marcato hits, an <> swell on a held note, and an a2 octave line.

    python music/instruments/horns/make_audition.py v3
    python music/instruments/horns/make_audition.py horn_muted [tag]     the muted horn (one player per note)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from core import SEC_PER_BEAT
from core.audition import default_audition, render_audition
from core.events import NoteEvent as N
from core.theory import LEITMOTIF, midi_to_hz

from horns_metrics import brass_index
from instrument import INSTRUMENTS

B = SEC_PER_BEAT


def extra_sections(t: float) -> tuple[list, list]:
    ev, marks = [], []
    # 1) intro: soft, dark Dm / Gm / Dm-A chords (4 horns, one each), each with a gentle swell
    marks.append((t, "pp chords"))
    for k, ch in enumerate(([50, 53, 57, 62], [50, 55, 58, 62], [49, 52, 57, 61])):
        for p in ch:
            ev.append(N(p, t + k * 4 * B, 4 * B, 40, "sustain", expr=[[0.0, 0.7], [1.2, 1.0], [2.5, 0.75]]))
    t += 12 * B + 1.5
    # 2) heroic: the leitmotif ff in the horn's singing register (D4..Bb4), marcato head then slurred, a4
    marks.append((t, "leitmotif ff"))
    for k, (pp, sb, lb) in enumerate(LEITMOTIF):
        art = "marcato" if k == 0 else "legato"
        ev.append(N(pp, t + sb * B, lb * B, 118 if sb < 8 else 112, art,
                    expr=[[0.0, 0.9], [lb * B, 1.0]] if lb >= 2 else None))
    t += 12 * B + 1.5
    # 3) marcato hits (D minor chord tones, f) and a staccato figure
    marks.append((t, "marcato / stacc"))
    for k, p in enumerate((62, 62, 65, 69, 62)):
        ev.append(N(p, t + k * B, 0.8 * B, 108, "marcato"))
    t += 5 * B
    for k, p in enumerate((57, 57, 62, 57, 65, 57, 69, 62)):
        ev.append(N(p, t + k * B / 2, B / 4, 100 if k % 2 == 0 else 84, "staccato"))
    t += 4 * B + 1.5
    # 4) <> swell on a held A3, and an a2 octave line (two players per note)
    marks.append((t, "swell <>"))
    ev.append(N(57, t, 6.0, 120, "sustain", expr=[[0.0, 0.2], [3.0, 1.0], [6.0, 0.15]]))
    t += 6.0 + 1.5
    marks.append((t, "octaves a2"))
    line = [(62, 0, 1), (64, 1, 1), (65, 2, 1), (69, 3, 1), (67, 4, 2), (65, 6, 2)]
    for pp, sb, lb in line:
        for o in (0, -12):
            ev.append(N(pp + o, t + sb * B, lb * B, 100, "legato"))
    t += 8 * B + 2.0
    return ev, marks


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "v1"
    inst = INSTRUMENTS["horns"]()
    ev, marks = default_audition(inst, art_short="staccato")
    t = max(e.end for e in ev) + 2.0
    ev2, marks2 = extra_sections(t)
    t0 = time.time()
    meas = render_audition(inst, ev + ev2, marks + marks2, Path(__file__).parent / "audition", tag=tag)
    dt = time.time() - t0
    # horn-specific numbers for the README: brightness and loudness by dynamic, per register
    rows = {}
    for p in (45, 53, 62, 67, 74):
        r = []
        for v in (30, 64, 96, 120, 127):
            y = inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=3)
            from core.analysis import lufs_momentary_max, spectral_centroid
            from horns_metrics import timbre
            tm = timbre(y, midi_to_hz(p))
            r.append({"vel": v, "lufs": round(lufs_momentary_max(y), 1), "bi_db": round(brass_index(y, midi_to_hz(p)), 1),
                      "band_1_4k_db": round(tm["band_1_4k_db"], 1), "centroid_hz": round(tm["centroid_hz"])})
        rows[str(p)] = r
    meas["horns"] = {"render_seconds": round(dt, 1), "timbre_by_velocity": rows}
    jp = Path(__file__).parent / "audition" / f"horns_{tag}.json"
    jp.write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    print(f"audition {tag}: {meas['seconds']:.1f} s rendered in {dt:.1f} s; dry LUFS-I {meas['dry']['lufs_integrated']:.1f}, "
          f"peak {meas['dry']['peak_dbfs']:.1f} dBFS, clicks {len(meas['dry']['clicks'])}")
    for p, r in rows.items():
        print(p, " | ".join(f"v{x['vel']}: {x['lufs']:.1f} LUFS BI {x['bi_db']:.0f} 1-4k {x['band_1_4k_db']:.0f} cen {x['centroid_hz']}" for x in r))


def muted_sections(t: float = 0.3) -> tuple[list, list]:
    """horn_muted: a scale, a staccato run, a melody (the leitmotif, slurred), a fanfare, pp to ff on one note,
    velocity steps, repeated sixteenths at p, f and ff, stopped-horn accents (marcato), four players in chords."""
    from core.theory import D_HARMONIC_MINOR, scale_notes
    ev, marks = [], []
    notes = list(scale_notes(50, 62, D_HARMONIC_MINOR))
    seq = notes + notes[-2::-1]
    step = B / 2
    marks.append((t, "scale"))
    for k, p in enumerate(seq):
        ev.append(N(p, t + k * step, step * 0.95, 84 + 10 * np.sin(k / 3), "sustain"))
    t += len(seq) * step + 1.2
    marks.append((t, "staccato"))
    for k, p in enumerate(seq):
        ev.append(N(p, t + k * step, step * 0.5, 96 if k % 4 == 0 else 80, "staccato"))
    t += len(seq) * step + 1.2
    marks.append((t, "melody (slurred)"))
    for p, sb, lb in LEITMOTIF:
        ev.append(N(p, t + sb * B, lb * B, 92 if sb < 4 else 84, "legato"))
    t += 12 * B + 1.0
    marks.append((t, "fanfare"))
    trip = B / 3
    call = [(57, 0, trip), (57, trip, trip), (57, 2 * trip, trip), (62, B, 2 * B), (57, 3 * B, trip), (57, 3 * B + trip, trip),
            (57, 3 * B + 2 * trip, trip), (65, 4 * B, B), (64, 5 * B, B), (62, 6 * B, 2 * B)]
    for p, s0, d in call:
        art = "staccato" if d < B * 0.5 else "marcato"
        ev.append(N(p, t + s0, d * (0.9 if art == "staccato" else 1.0), 112 if art == "marcato" else 104, art))
    t += 8 * B + 1.0
    marks.append((t, "pp to ff on one note"))
    ev.append(N(62, t, 5.0, 127, "sustain", expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]]))
    t += 5.0 + 1.2
    marks.append((t, "velocities 20..127"))
    for k, v in enumerate((20, 36, 50, 64, 78, 92, 108, 127)):
        ev.append(N(62, t + k * 0.7, 0.6, v, "sustain"))
    t += 8 * 0.7 + 1.0
    marks.append((t, "sixteenths p, f, ff"))
    for g, v in enumerate((50, 96, 120)):
        for k in range(8):
            ev.append(N(57, t + g * 9 * B / 4 + k * B / 4, B / 4, v, "staccato"))
    t += 27 * B / 4 + 1.0
    marks.append((t, "sforzato accents"))
    for k, p in enumerate((50, 57, 62, 65, 69, 74)):
        ev.append(N(p, t + k * B, B * 0.9, 118, "marcato"))
    t += 6 * B + 1.2
    marks.append((t, "four players"))
    for k, (ch, v) in enumerate((([50, 53, 57, 62], 44), ([50, 55, 58, 62], 70), ([49, 52, 57, 61], 100), ([50, 57, 62, 65], 118))):
        for p in ch:
            ev.append(N(p, t + k * 3 * B, 3 * B, v, "sustain", expr=[[0.0, 0.8], [1.0, 1.0], [1.8, 0.85]]))
    t += 12 * B + 1.5
    return ev, marks


def main_muted(tag: str = "v1") -> dict:
    from horns_muted import HornMuted
    ev, marks = muted_sections()
    meas = render_audition(HornMuted(), ev, marks, Path(__file__).parent / "audition", tag=tag)
    d = meas["dry"]
    print(f"horn_muted {tag}: {meas['seconds']:.1f} s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}  "
          f"peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f} Hz  clicks {len(d['clicks'])}")
    return meas


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "horn_muted":
        main_muted(sys.argv[2] if len(sys.argv) > 2 else "v1")
    else:
        main()
