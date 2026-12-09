"""Render the organ auditions (run from the repo root):

    python music/instruments/organ/make_audition.py v3

Writes into audition/ (WAV git-ignored, PNG + JSON committed):
  organ_<tag>.*            manuals: the standard audition (scale, chord, crescendo, leitmotif; soft registration),
                           then the leitmotif on full, a full chord, a swell crescendo on full, a 30 s soft chord
  organ_pedal_<tag>.*      pedal: the standard audition, low D 16' soft (the intro note), full pedal, the 32'
  organ_cathedral_<tag>.*  manuals + pedal together, the way the theme will use them: dark soft chords
                           Dm - Bb/D - Gm/D - A/D over a 16' D, the leitmotif soft then full (with harmony and
                           pedal), the full-organ climax chord, and a 30 s held soft chord over the pedal
Hall reverb send -5 dB (CONTRACT 6: the organ IS the room), levels not normalised.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT as B, SR  # noqa: E402
from core.analysis import (band_balance, dc_offset, find_clicks, lufs_integrated, lufs_momentary_max,  # noqa: E402
                           peak_db, spectral_centroid, spectrogram_png, true_peak_db)
from core.audition import default_audition, render_audition, write_wav  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.reverb import add_reverb, hall_ir  # noqa: E402
from core.theory import LEITMOTIF  # noqa: E402

import instrument as I  # noqa: E402

WET_DB = -5.0
BAR = 4 * B


def N(p, t, d, v=80, art="sustain", **params):
    expr = params.pop("expr", None)
    return NoteEvent(p, t, d, v, art, expr=expr, params=params)


def leitmotif(t0: float, shift: int, vel: float, reg, art="legato") -> list[NoteEvent]:
    return [N(p + shift, t0 + sb * B, lb * B, vel if sb < 4 else vel - 6, art, registration=reg) for p, sb, lb in LEITMOTIF]


def organ_events() -> tuple[list, list]:
    org = I.Organ()
    ev, marks = default_audition(org)
    t = max(e.end for e in ev) + 2.0
    marks.append((t, "leitmotif full"))
    ev += leitmotif(t, 0, 100, "full")
    t += 3 * BAR + 2.0
    marks.append((t, "chord full"))
    ev += [N(p, t, 3.0, 100, registration="full") for p in (50, 57, 62, 65, 69, 74)]
    t += 5.0
    marks.append((t, "swell full (expr)"))
    ev.append(N(62, t, 6.0, 127, expr=[[0.0, 0.2], [5.0, 1.0], [6.0, 1.0]], registration="full"))
    t += 8.5
    marks.append((t, "30 s soft chord"))
    ev += [N(p, t, 30.0, 72) for p in (50, 53, 57, 62)]
    return ev, marks


def pedal_events() -> tuple[list, list]:
    ped = I.OrganPedal()
    ev, marks = default_audition(ped)
    t = max(e.end for e in ev) + 2.0
    marks.append((t, "low D 16' soft"))
    ev.append(N(26, t, 8.0, 90))
    t += 10.0
    marks.append((t, "D2 soft -> full"))
    ev.append(N(38, t, 4.0, 90))
    ev.append(N(38, t + 4.0, 4.0, 100, registration="full"))
    t += 10.0
    marks.append((t, "line full"))
    for k, p in enumerate((26, 33, 34, 33, 31, 29, 28, 25, 26)):
        ev.append(N(p, t + k * B, B, 100, "legato", registration="full"))
    t += 9 * B + 2.5
    marks.append((t, "D2 + 32'"))
    ev.append(N(38, t, 6.0, 96, sub32=1.0))
    t += 8.5
    marks.append((t, "D1 full + 32' (resultant)"))
    ev.append(N(26, t, 6.0, 110, registration="full", sub32=1.0))
    return ev, marks


def cathedral_events() -> tuple[list, list, list]:
    """(manual events, pedal events, marks)."""
    man, ped, marks = [], [], []
    t = 0.3
    # A. dark soft chords over a 16' low D: Dm - Bb/D - Gm/D - A/D - Dm (common tones held, the rest slurred)
    marks.append((t, "soft chords over 16' D"))
    v = 62
    ped.append(N(26, t, 6 * BAR, 84))
    voices = [[(50, 0, 6)],                                  # D3 throughout
              [(53, 0, 2), (55, 2, 1), (52, 3, 1), (53, 4, 2)],   # F3 F3 | G3 | E3 | F3
              [(57, 0, 1), (58, 1, 2), (57, 3, 3)],          # A3 | Bb3 Bb3 | A3 ...
              [(62, 0, 3), (61, 3, 1), (62, 4, 2)]]          # D4 D4 D4 | C#4 | D4
    for vc in voices:
        for k, (p, b0, nb) in enumerate(vc):
            man.append(N(p, t + b0 * BAR, nb * BAR, v, "legato" if k else "sustain",
                         expr=[[0.0, 0.85], [nb * BAR * 0.5, 1.0], [nb * BAR, 0.9]]))
    t += 6 * BAR + 2.0
    # B. the leitmotif, soft (alone), then full with harmony and the full pedal
    marks.append((t, "leitmotif soft"))
    man += leitmotif(t, 0, 84, "soft")
    t += 3 * BAR + 1.5
    marks.append((t, "leitmotif full + harmony + pedal"))
    man += leitmotif(t, 12, 112, "full")
    harm = [((50, 57, 62, 65), 0, 4), ((50, 55, 58, 62), 4, 1.5), ((57, 62, 65), 5.5, 1.5), ((57, 61, 64), 7, 1), ((50, 57, 62, 65), 8, 4)]
    for ps, b0, nb in harm:
        for p in ps:
            man.append(N(p, t + b0 * B, nb * B, 104, registration="full"))
    for p, b0, nb in ((26, 0, 4), (31, 4, 1.5), (33, 5.5, 2.5), (26, 8, 4)):
        ped.append(N(p, t + b0 * B, nb * B, 104, "legato" if b0 else "sustain", registration="full"))
    t += 3 * BAR + 2.0
    # C. the full-organ climax chord (10 manual notes, pedal octave D1 + D2 with the 32')
    marks.append((t, "climax: full organ"))
    for p in (38, 45, 50, 53, 57, 62, 65, 69, 74, 77):
        man.append(N(p, t, 6.0, 120, registration="full", expr=[[0.0, 0.8], [3.0, 1.0], [6.0, 1.0]]))
    ped.append(N(26, t, 6.0, 120, registration="full", sub32=1.0))
    ped.append(N(38, t, 6.0, 110, registration="full"))
    t += 9.0
    # D. a long held chord (30 s): soft Dm over the 16' D
    marks.append((t, "30 s soft chord + 16' D"))
    for p in (50, 53, 57, 62):
        man.append(N(p, t, 30.0, 70))
    ped.append(N(26, t, 30.0, 80))
    return man, ped, marks


def render_combined(tag: str, out: Path) -> dict:
    man, ped, marks = cathedral_events()
    org, pdl = I.Organ(), I.OrganPedal()
    a = org.render(man, seed=1)
    gr_m = org.last_gain_reduction_db
    b = pdl.render(ped, seed=1)
    n = max(len(a), len(b))
    dry = np.zeros((n, 2))
    dry[: len(a)] += a
    dry[: len(b)] += b
    # each instrument stays under -1.5 dBFS on its own; their sum at the climax does not (the mixer's job):
    # the combined files are trimmed so the dry sum peaks at -1 dBFS (recorded in the JSON)
    dry_trim = min(0.0, -1.0 - peak_db(dry))
    dry = dry * 10 ** (dry_trim / 20)
    wet = add_reverb(dry, WET_DB, hall_ir())
    pk = peak_db(wet)
    trim = 0.0
    if pk > -1.0:
        trim = -1.0 - pk
        wet = wet * 10 ** (trim / 20)
    base = out / f"organ_cathedral_{tag}"
    write_wav(str(base) + ".wav", wet)
    write_wav(str(base) + "_dry.wav", dry)
    spectrogram_png(wet, str(base) + ".png", title=f"organ + organ_pedal (cathedral) - {tag}", marks=marks)
    meas = {"instrument": "organ+organ_pedal", "tag": tag, "seconds": n / SR,
            "dry": {"lufs_integrated": lufs_integrated(dry), "lufs_momentary_max": lufs_momentary_max(dry),
                    "peak_dbfs": peak_db(dry), "true_peak_dbtp": true_peak_db(dry),
                    "dc": [float(v) for v in dc_offset(dry)], "bands_db": band_balance(dry),
                    "centroid_hz": spectral_centroid(dry), "clicks": find_clicks(dry)[:20],
                    "manuals_leveller_gain_reduction_db": gr_m},
            "dry_trim_db": dry_trim, "wet_trim_db": trim, "wet_send_db": WET_DB, "marks": marks}
    Path(str(base) + ".json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    return meas


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "v1"
    out = HERE / "audition"
    out.mkdir(exist_ok=True)
    ev, marks = organ_events()
    m1 = render_audition(I.Organ(), ev, marks, out, tag=tag, wet_db=WET_DB)
    ev, marks = pedal_events()
    m2 = render_audition(I.OrganPedal(), ev, marks, out, tag=tag, wet_db=WET_DB)
    m3 = render_combined(tag, out)
    for m in (m1, m2, m3):
        d = m["dry"]
        print(f"{m['instrument']:18s} {m['seconds']:6.1f}s  LUFS-I {d['lufs_integrated']:6.1f}  M-max {d['lufs_momentary_max']:6.1f}  "
              f"peak {d['peak_dbfs']:6.2f}  TP {d['true_peak_dbtp']:6.2f}  clicks {len(d['clicks'])}  {d['clicks'][:4]}")


if __name__ == "__main__":
    main()
