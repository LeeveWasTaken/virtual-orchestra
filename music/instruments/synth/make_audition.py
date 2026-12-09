"""Render the synth auditions (CONTRACT section 7):

    python music/instruments/synth/make_audition.py                        # every id at its current version
    python music/instruments/synth/make_audition.py synth_keys synth_lead  # some ids
    python music/instruments/synth/make_audition.py v2 synth_keys          # explicit tag

For each id: core.audition.default_audition (scale, chord, crescendo, leitmotif) plus
  synth_sub  a bass line at 96 BPM over Dm - Bb - Gm - A (D pedal in 8ths, re-articulated) and the same
             line slurred with glides
  synth_arp  the arcane arpeggio in 16ths over Dm - Bb - Gm - A (4 bars), then the same 4 bars with a
             velocity crescendo 50 -> 125 (the filter opens)
  synth_pad  a slow evolving chord: Dm(add9) for 12 s with an expression swell, then Bb(add9)/D -> A(sus4)
             -> A, long release
  synth_lead, synth_bass, synth_keys, synth_strings (synth_audition.py): every named sound in a short phrase,
             a filter sweep, the same figure at velocity 40 / 80 / 120
-> audition/<id>_<tag>.wav (hall), _dry.wav, .png (spectrogram), .json (core measurements + "synth_extra":
alias floor, mono fold-down, sub bands, limiter gain reduction).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SEC_PER_BEAT, SEC_PER_BAR, SR  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

import instrument as I  # noqa: E402
import synth_audition as SA  # noqa: E402
from synth_analysis import alias_floor, boundary_click_scores, mono_compat, sub_bands  # noqa: E402

VERSION = "v6"                                            # the dark layer
VERSIONS = {"synth_sub": VERSION, "synth_arp": VERSION, "synth_pad": VERSION,
            "synth_lead": "v3", "synth_bass": "v3", "synth_keys": "v3", "synth_strings": "v3"}
MONO = ("synth_sub", "synth_lead", "synth_bass")
STILL = {"vibrato": 0.0, "tremolo": 0.0, "ensemble": 0.0}  # for the alias measurement of the songwriter synths
OUT = HERE / "audition"
CHORDS = {"Dm": [62, 65, 69], "Bb": [58, 62, 65], "Gm": [55, 58, 62], "A": [57, 61, 64]}
PROG = ["Dm", "Bb", "Gm", "A"]


def arp_bars(t0: float, vel_from: float, vel_to: float) -> list[NoteEvent]:
    s16 = SEC_PER_BEAT / 4
    out = []
    for b, name in enumerate(PROG):
        c = CHORDS[name]
        tones = [c[0], c[1], c[2], c[0] + 12, c[1] + 12, c[2] + 12, c[0] + 24]
        seq = [tones[i] for i in (0, 1, 2, 3, 4, 5, 6, 5, 4, 3, 2, 1, 2, 3, 4, 3)]   # up, down, up: 16 steps
        for k in range(16):
            i = b * 16 + k
            v = vel_from + (vel_to - vel_from) * i / 63.0
            acc = 1.0 if k % 4 == 0 else (0.86 if k % 2 == 0 else 0.76)
            out.append(NoteEvent(seq[k], t0 + i * s16, s16 * 0.9, float(np.clip(v * acc, 1, 127)), "arp"))
    return out


def sub_line(t0: float, slur: bool) -> list[NoteEvent]:
    roots = {"Dm": 38, "Bb": 34, "Gm": 31, "A": 33}
    e8 = SEC_PER_BEAT / 2
    out = []
    for b, name in enumerate(PROG):
        r = roots[name]
        pat = [r, r, r, r + 7, r, r, r + 12, r + 7] if not slur else [r, r + 12, r + 7, r + 12]
        step = e8 if not slur else 2 * e8
        for k, p in enumerate(pat):
            t = t0 + b * SEC_PER_BAR + k * step
            if slur:
                out.append(NoteEvent(p, t, step, 92, "legato", params={"glide": 0.09}))
            else:
                out.append(NoteEvent(p, t, step * (0.92 if k % 2 else 0.98), 100 if k % 4 == 0 else 86, "sub"))
    return out


def pad_evolving(t0: float) -> list[NoteEvent]:
    ev = [NoteEvent(p, t0, 12.0, 100, "pad", expr=[[0, 0.45], [6.0, 1.0], [10.0, 0.8], [12.0, 0.6]])
          for p in (38, 45, 50, 53, 57, 64, 65, 69)]                               # Dm(add9)
    t = t0 + 12.0
    for chord, dur in (([38, 46, 50, 53, 58, 60, 65, 70], 5.0),                     # Bb(add9)/D
                       ([45, 50, 52, 57, 62, 64, 69, 74], 5.0),                     # A sus4
                       ([45, 49, 52, 57, 61, 64, 69, 73], 7.5)):                    # A
        ev += [NoteEvent(p, t, dur, 88, "pad", expr=[[0, 0.8], [dur, 1.0]]) for p in chord]
        t += dur
    return ev


def build(iid: str, inst) -> tuple[list[NoteEvent], list[tuple[float, str]]]:
    events, marks = default_audition(inst)
    t = max(e.end for e in events) + inst.tail + 0.8
    t = SEC_PER_BAR * np.ceil(t / SEC_PER_BAR)
    if iid == "synth_arp":
        marks.append((t, "arp Dm-Bb-Gm-A"))
        events += arp_bars(t, 92, 92)
        t += 4 * SEC_PER_BAR
        marks.append((t, "arp vel 50->125"))
        events += arp_bars(t, 50, 125)
    elif iid == "synth_sub":
        marks.append((t, "bass line"))
        events += sub_line(t, False)
        t += 4 * SEC_PER_BAR + 1.0
        marks.append((t, "glide line"))
        events += sub_line(t, True)
    elif iid == "synth_pad":
        marks.append((t, "evolving chord"))
        events += pad_evolving(t)
    elif iid in SA.BUILD:
        if iid == "synth_keys":
            events = SA.struck_crescendo(events, marks)
        ev, mk = SA.BUILD[iid](t)
        events += ev
        marks += mk
    return events, marks


def extras(iid: str, inst, meas: dict, events: list[NoteEvent]) -> dict:
    out = {"limiter_gr_db": inst.last_limiter_gr_db}
    dry_path = OUT / f"{iid}_{meas['tag']}_dry.wav"
    import soundfile as sf
    dry, _ = sf.read(str(dry_path))
    art = list(inst.ranges)[0]
    hi = int(inst.ranges[art][1])
    if iid in SA.BUILD:       # every sound of a songwriter synth, modulation off, wide open
        out["alias_floor_top_note_db"] = {}
        for snd in inst.SOUNDS:
            y = I.INSTRUMENTS[iid](sound=snd).render([NoteEvent(hi, 0.0, 3.0, 127, art, params=dict(STILL, cutoff=8.0, bright=2.0))], seed=3)
            base = 2 if snd in ("round", "bell") else 1
            out["alias_floor_top_note_db"][snd] = alias_floor(y, midi_to_hz(hi), 1.5, 2.9, base_hz=midi_to_hz(hi) / base)["floor_db"]
    else:
        y = inst.render([NoteEvent(hi, 0.0, 3.0, 127, art, params={"cutoff": 8.0} if iid != "synth_sub" else {})], seed=3)
        out["alias_floor_top_note_db"] = alias_floor(y, midi_to_hz(hi), 1.5, 2.9)["floor_db"]
    # core find_clicks flags (meas["dry"]["clicks"]) vs. the note boundaries: a flag that is not within 3 ms of
    # a note-on/off is not a boundary click (for the arp: the HF of a low saw sits in one edge per period)
    flags = [c[0] for c in meas["dry"]["clicks"]]
    out["find_clicks_flags"] = len(flags)
    out["find_clicks_at_note_offs"] = int(sum(np.min(np.abs(np.array([e.end for e in events]) - f)) < 0.003 for f in flags))
    if iid in SA.BUILD:
        # as core.analysis.click_score measures since its fix for bright low tones (90th percentile of the
        # surroundings). A note-off at which another note starts is that note's attack, not a release: left out.
        starts = np.array([e.start for e in events])
        offs = [e.end for e in events if np.min(np.abs(starts - e.end)) > 0.006]
        out["worst_note_off_click_score_db"] = float(boundary_click_scores(dry, offs, 90).max())
        slurs = [e.start for e in events if e.articulation == "legato"]
        out["worst_slur_click_score_db"] = float(boundary_click_scores(dry, slurs, 90).max()) if slurs else None
    else:
        sc = boundary_click_scores(dry, [e.end for e in events])
        out["worst_note_off_click_score_db"] = float(sc.max())
    if iid in MONO:
        out["bands"] = sub_bands(dry)
        out["mono_identical"] = bool(np.array_equal(dry[:, 0], dry[:, 1]))
    else:
        mc = mono_compat(dry)
        out["mono_fold_down_db"] = mc["drop_db"]
        out["mono_worst_band_db"] = mc["worst_band_drop_db"]
        out["side_mid_db"] = mc["side_db"]
        out["lr_corr"] = mc["corr"]
    return out


def main():
    ids = [a for a in sys.argv[1:] if a in VERSIONS]
    tags = [a for a in sys.argv[1:] if a not in VERSIONS]
    for iid in ids or list(VERSIONS):
        tag = tags[0] if tags else VERSIONS[iid]
        inst = I.INSTRUMENTS[iid]()
        events, marks = build(iid, inst)
        meas = render_audition(inst, events, marks, OUT, tag=tag)
        meas["synth_extra"] = extras(iid, inst, meas, events)
        p = OUT / f"{iid}_{tag}.json"
        p.write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
        d = meas["dry"]
        print(f"{iid} {tag}: {meas['seconds']:.1f} s, LUFS-I {d['lufs_integrated']:.1f}, M-max {d['lufs_momentary_max']:.1f}, "
              f"peak {d['peak_dbfs']:.1f}, TP {d['true_peak_dbtp']:.1f}, centroid {d['centroid_hz']:.0f} Hz, "
              f"clicks {len(d['clicks'])}, extra {json.dumps(meas['synth_extra'])}")


if __name__ == "__main__":
    main()
