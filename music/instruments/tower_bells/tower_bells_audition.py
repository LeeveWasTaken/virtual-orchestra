"""Audition programmes for the tower_bells folder.

tubular_bells: D harmonic minor scale (damped), the head cell D-A-Bb-A twice (in rhythm, let ring; then as a
slow toll, one note per bar), a D-minor chord (let ring), a velocity ramp, the leitmotif, a let-ring arpeggio.
church_bell: a slow toll on D3 (every 2.5 s, varied velocity), the bells of the range (D4 down to D2), a
velocity ramp, and the bell over a soft low D-minor chord (cellos D2-A2-F3, rendered with
core.registry.create("cellos") for the audition only).

`render_with_bed` is core.audition.render_audition (copied, not edited) with one addition: an optional dry
`bed` (another instrument's render) mixed under the instrument before the reverb. The JSON measurements are
taken on the instrument's own dry render (calibrated level, comparable with every other audition).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from core import SEC_PER_BEAT, SR
from core.analysis import (band_balance, dc_offset, find_clicks, lufs_integrated, lufs_momentary_max, peak_db,
                           spectral_centroid, spectrogram_png, true_peak_db)
from core.audition import write_wav
from core.events import NoteEvent
from core.reverb import add_reverb, hall_ir
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, LEITMOTIF_HEAD, scale_notes

WET_DB = -6.0     # the tower bells sit far back in the hall (CONTRACT section 6: send -4 dB)
B = SEC_PER_BEAT


def tubular_audition(inst) -> tuple[list[NoteEvent], list[tuple[float, str]]]:
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    # 1. scale D4-D5 harmonic minor, eighths, damped at each note end
    marks.append((t, "scale (damped)"))
    notes = scale_notes(62, 74, D_HARMONIC_MINOR)
    seq = notes + notes[-2::-1]
    for k, p in enumerate(seq):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2 * 0.95, 84 + 10 * np.sin(k / 3), "hit"))
    t += len(seq) * B / 2 + 1.5
    # 2a. head cell in rhythm, let ring
    marks.append((t, "head cell D A Bb A (let ring)"))
    for (p, sb, lb) in LEITMOTIF_HEAD:
        ev.append(NoteEvent(p, t + sb * B, lb * B, 100 if sb == 0 else (84 if p != 70 else 92), "hit", params={"damp": False}))
    t += 4 * B + 3.0
    # 2b. head cell as a slow toll: one note per bar, each rings until the next is struck (light damper)
    marks.append((t, "head cell as a toll"))
    for k, (p, _, _) in enumerate(LEITMOTIF_HEAD):
        ev.append(NoteEvent(p, t + k * 4 * B, 4 * B * 0.98, [96, 80, 88, 74][k], "hit", params={"damp": 1.5}))
    t += 16 * B + 2.0
    # 3. chord: D minor, let ring
    marks.append((t, "chord Dm (let ring)"))
    for p in (62, 65, 69, 74):
        ev.append(NoteEvent(p, t, 3.0, 88, "hit", params={"damp": False}))
    t += 6.0
    # 4. velocity ramp on D4
    marks.append((t, "velocity ramp D4"))
    for k in range(12):
        ev.append(NoteEvent(62, t + k * 0.42, 0.4, 15 + k * 10, "hit"))
    t += 12 * 0.42 + 2.0
    # 5. the leitmotif (damped at each note end: the pedal is lifted between notes)
    marks.append((t, "leitmotif"))
    for (p, sb, lb) in LEITMOTIF:
        ev.append(NoteEvent(p, t + sb * B, lb * B, 92 if sb < 4 else 84, "hit"))
    t += 12 * B + 1.5
    # 6. let ring: D-minor arpeggio up the range
    marks.append((t, "let ring arpeggio"))
    for k, p in enumerate([62, 65, 69, 74, 77]):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2, 70 + 4 * k, "hit", params={"damp": False}))
    return ev, marks


def church_audition(inst) -> tuple[list[NoteEvent], list[tuple[float, str]], dict]:
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    # 1. slow toll on D3, every bar (2.5 s), varied velocity
    marks.append((t, "toll D3 every 2.5 s"))
    for k, v in enumerate([88, 76, 100, 82, 110, 72, 94, 84]):
        ev.append(NoteEvent(50, t + k * 2.5, 2.4, v, "hit"))
    t += 8 * 2.5 + 4.0
    # 2. the bells of the range, high to low
    marks.append((t, "range D4 A3 F3 D3 A2 D2"))
    for k, p in enumerate([62, 57, 53, 50, 45, 38]):
        ev.append(NoteEvent(p, t + k * 3.75, 3.7, 90, "hit"))
    t += 6 * 3.75 + 5.0
    # 3. velocity ramp on D3
    marks.append((t, "velocity ramp D3"))
    for k, v in enumerate([20, 37, 54, 71, 88, 105, 122, 127]):
        ev.append(NoteEvent(50, t + k * 1.875, 1.8, v, "hit"))
    t += 8 * 1.875 + 5.0
    # 4. over a soft low D-minor chord (cellos D2 A2 F3): D3 toll, then A2, then D3
    marks.append((t, "over a soft Dm chord (cellos)"))
    bed = {"start": t, "notes": [(38, 50), (45, 46), (53, 42)], "duration": 15.0}
    for k, (p, v) in enumerate([(50, 84), (50, 72), (45, 80), (50, 92), (50, 70)]):
        ev.append(NoteEvent(p, t + 0.5 + k * 2.5, 2.4, v, "hit"))
    return ev, marks, bed


def render_bed(bed: dict, n: int) -> np.ndarray:
    """The cello chord under the church bell (audition only)."""
    from core.registry import create
    cel = create("cellos")
    ev = [NoteEvent(p, bed["start"], bed["duration"], v, "sustain", expr=[[0.0, 0.5], [2.0, 1.0], [bed["duration"] - 3.0, 1.0],
                                                                        [bed["duration"], 0.6]]) for p, v in bed["notes"]]
    y = cel.render(ev, seed=3)
    out = np.zeros((n, 2))
    m = min(n, len(y))
    out[:m] = y[:m]
    return out


def render_with_bed(inst, events, marks, out_dir, tag: str, wet_db: float = WET_DB, seed: int = 0,
                    bed: np.ndarray | None = None, bed_info: str = "") -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dry = inst.render(events, seed=seed)
    gr = float(getattr(inst, "last_gr_db", 0.0))
    mix = dry.astype(np.float64)
    if bed is not None:
        m = min(len(mix), len(bed))
        mix = mix.copy()
        mix[:m] += bed[:m]
    wet = add_reverb(mix, wet_db, hall_ir())
    pk = peak_db(wet)
    trim = 0.0
    if pk > -1.0:
        trim = -1.0 - pk
        wet = wet * 10 ** (trim / 20)
    base = out_dir / f"{inst.id}_{tag}"
    write_wav(str(base) + ".wav", wet)
    write_wav(str(base) + "_dry.wav", mix)
    spectrogram_png(wet, str(base) + ".png", title=f"{inst.id} - {tag} (hall, wet {wet_db:.0f} dB)", marks=marks)
    meas = {
        "instrument": inst.id, "tag": tag, "seconds": len(dry) / SR, "wet_db": wet_db, "bed": bed_info,
        "dry": {"lufs_integrated": lufs_integrated(dry), "lufs_momentary_max": lufs_momentary_max(dry),
                "peak_dbfs": peak_db(dry), "true_peak_dbtp": true_peak_db(dry),
                "dc": [float(v) for v in dc_offset(dry)], "bands_db": band_balance(dry),
                "centroid_hz": spectral_centroid(dry), "clicks": find_clicks(dry)[:20],
                "limiter_gr_db": gr},
        "wet_trim_db": trim, "marks": marks,
    }
    with open(str(base) + ".json", "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(meas, indent=1) + "\n")
    return meas
