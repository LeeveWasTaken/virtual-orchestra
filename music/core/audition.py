"""Standard audition render (CONTRACT.md section 6): scale, chord, crescendo, legato phrase (the leitmotif).

    from core.audition import default_audition, render_audition
    events, marks = default_audition(inst)              # or build your own list + marks
    render_audition(inst, events, marks, out_dir, tag="v1")

Writes   <out_dir>/<id>_<tag>.wav          with hall reverb (how it will sit in the piece), 48 kHz 24-bit
         <out_dir>/<id>_<tag>_dry.wav      dry
         <out_dir>/<id>_<tag>.png          spectrogram + momentary loudness, sections marked
         <out_dir>/<id>_<tag>.json         measurements (loudness, peaks, band balance, clicks)
Levels are NOT normalised: auditions keep the calibrated level so instruments can be compared.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from . import SEC_PER_BEAT, SR
from .analysis import (band_balance, dc_offset, find_clicks, lufs_integrated, lufs_momentary_max, peak_db,
                       spectral_centroid, spectrogram_png, true_peak_db)
from .events import NoteEvent
from .instrument import Instrument
from .reverb import add_reverb, hall_ir
from .theory import D_HARMONIC_MINOR, LEITMOTIF, leitmotif_in_range, scale_notes


def default_audition(inst: Instrument, art_sustain: str | None = None, art_legato: str | None = None,
                     art_short: str | None = None) -> tuple[list[NoteEvent], list[tuple[float, str]]]:
    arts = inst.ranges
    sus = art_sustain or next((a for a in ("sustain", "aah", "pad", "hit") if a in arts), list(arts)[0])
    leg = art_legato or ("legato" if "legato" in arts else sus)
    lo, hi = arts[sus]
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    # 1) scale: D harmonic minor, one octave up and down in the middle of the range (eighths at 96 bpm)
    marks.append((t, "scale"))
    try:
        sh = leitmotif_in_range(lo, hi)
    except ValueError:
        sh = 12 * int(round(((lo + hi) / 2 - 62) / 12))
    base = 62 + sh
    if base - 0 < lo or base + 12 > hi:
        base = int(lo + (12 - (lo - 2) % 12) % 12)
    notes = [p for p in scale_notes(base, base + 12, D_HARMONIC_MINOR) if lo <= p <= hi]
    seq = notes + notes[-2::-1]
    step = SEC_PER_BEAT / 2
    short = art_short if (art_short in arts) else sus
    for k, p in enumerate(seq):
        ev.append(NoteEvent(p, t + k * step, step * 0.95, 84 + 10 * np.sin(k / 3), sus))
    t += len(seq) * step + 1.5
    # 1b) short articulation run, if there is one
    if art_short and art_short in arts:
        marks.append((t, art_short))
        lo2, hi2 = arts[art_short]
        ps = [p for p in notes if lo2 <= p <= hi2]
        for k, p in enumerate(ps + ps[-2::-1]):
            ev.append(NoteEvent(p, t + k * step / 1.0, step * 0.5, 96 if k % 4 == 0 else 80, art_short))
        t += len(ps) * 2 * step + 1.5
    # 2) chord: D minor in the instrument's register, as many notes as it can play
    marks.append((t, "chord"))
    poly = inst.max_polyphony
    cands = [base, base + 7, base + 3, base + 12, base - 12, base + 15, base + 19, base - 5]
    chord = [p for p in cands if lo <= p <= hi][:poly]
    if poly >= 2:
        for p in chord:
            ev.append(NoteEvent(p, t, 3.0, 88, sus))
    else:  # arpeggiate for monophonic instruments
        for k, p in enumerate(sorted(chord[:3] or [base])):
            ev.append(NoteEvent(p, t + k * 0.6, 0.55, 88, sus))
    t += 3.0 + 2.0
    # 3) crescendo: one held note pp -> ff (expression curve) for sustaining instruments,
    #    repeated notes with rising velocity for struck/plucked ones
    marks.append((t, "crescendo"))
    p = int(np.clip(base + 7, lo, hi))
    if sus in ("sustain", "aah", "ooh", "pad", "tremolo", "legato"):
        ev.append(NoteEvent(p, t, 5.0, 127, sus, expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]]))
        t += 5.0 + 2.5
    else:
        for k in range(12):
            ev.append(NoteEvent(p, t + k * 0.32, 0.3, 15 + k * 10, sus))
        t += 12 * 0.32 + 2.5
    # 4) legato phrase: the leitmotif
    marks.append((t, "leitmotif"))
    for (pp, sb, lb) in LEITMOTIF:
        q = pp + sh
        if not (arts[leg][0] <= q <= arts[leg][1]):
            continue
        ev.append(NoteEvent(q, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, 92 if sb < 4 else 84, leg))
    t += 12 * SEC_PER_BEAT
    return ev, marks


def write_wav(path, x: np.ndarray) -> None:
    sf.write(str(path), np.clip(np.asarray(x, dtype=np.float64), -1, 1), SR, subtype="PCM_24")


def render_audition(inst: Instrument, events: list[NoteEvent], marks: list[tuple[float, str]], out_dir,
                    tag: str = "audition", wet_db: float = -11.0, seed: int = 0) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dry = inst.render(events, seed=seed)
    wet = add_reverb(dry, wet_db, hall_ir())
    pk = peak_db(wet)
    trim = 0.0
    if pk > -1.0:  # keep the file playable; record that it was trimmed
        trim = -1.0 - pk
        wet = wet * 10 ** (trim / 20)
    base = out_dir / f"{inst.id}_{tag}"
    write_wav(str(base) + ".wav", wet)
    write_wav(str(base) + "_dry.wav", dry)
    spectrogram_png(wet, str(base) + ".png", title=f"{inst.id} - {tag}", marks=marks)
    meas = {
        "instrument": inst.id, "tag": tag, "seconds": len(dry) / SR,
        "dry": {"lufs_integrated": lufs_integrated(dry), "lufs_momentary_max": lufs_momentary_max(dry),
                "peak_dbfs": peak_db(dry), "true_peak_dbtp": true_peak_db(dry),
                "dc": [float(v) for v in dc_offset(dry)], "bands_db": band_balance(dry),
                "centroid_hz": spectral_centroid(dry), "clicks": find_clicks(dry)[:20]},
        "wet_trim_db": trim, "marks": marks,
    }
    Path(str(base) + ".json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    return meas
