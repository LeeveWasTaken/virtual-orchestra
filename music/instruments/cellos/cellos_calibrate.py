"""Calibrate the cello-section samples and write calibration.json (committed; the instrument reads it).

    python music/instruments/cellos/cellos_calibrate.py          # phase 1 + phase 2 (~1 minute)
    python music/instruments/cellos/cellos_calibrate.py --phase1 # raw analysis only (keeps old gains)

Phase 1 (raw files), per sample:
  * sustained (sus, trem): sustain level (median 50 ms RMS over the steady part), energy onset (first point
    40 dB under the sustain level = the alignment point), attack end (within 3 dB of sustain), accent size
    (the trem 'f' files start ~8-15 dB hot), release start (where the recorded release begins), the stable
    region used for splicing long notes, and the level wobble inside it.
  * short (spic, pizz): peak (2 ms RMS), onset times 40/30/20/15/12/6 dB under the peak, energy start and the
    perceptual attack time (cellos_dsp.attack_points); the PAT is the alignment point that the instrument puts
    exactly on the event start (the energy start sounds up to 45 ms before it).
  * tuning: YIN (cellos_dsp.yin_mean), energy- and periodicity-weighted, over 0.15..5 s after the onset
    (sustained) or 0.02..0.5 s (short). On a synthetic 8-player section with vibrato/tremolo and a known mean
    pitch YIN errs 1.2 cents RMS, the single-peak core.analysis.measure_f0 11 cents (see README).
  * usability: short samples whose pitch wanders too much inside the note for a constant correction
    (weighted spread > 16.5 cents, or > 6 cents when also more than 30 cents off) and tremolos that are
    mostly bow noise (median YIN aperiodicity > 0.4) are not used.
Phase 2 (closed loop through the instrument, one zone at a time at its own key, velocity 96 = 0 dB on the
dynamic curve, no random variation): loudness (momentary max) -> gain_db so every zone plays at the
-20 LUFS reference (two passes), and a YIN check of the rendered pitch (reported, not fed back). Then the
short articulations get an articulation trim so that a line of eighths at velocity 96 reads LINE_LUFS.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import loudness_curve, lufs_momentary_max, measure_f0, spectral_centroid  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402
from cellos_dsp import attack_points, env_db, first_crossing, smooth_db, yin_mean, yin_track  # noqa: E402
from cellos_samples import inventory  # noqa: E402

CAL_PATH = HERE / "calibration.json"
# short notes: the perceptual attack time (cellos_dsp.attack_points: mean of the -15/-12/-9 dB crossings of a
# 10 ms envelope) lands on the grid; the faint bow scrape before it (energy_start, -40 dB) sounds before the
# beat, the way players place a spiccato. A single 2 ms threshold would either sit on that faint scrape (the
# body of the stroke then lands 20-50 +- 16 ms late) or on the wiggly attack ramp (+-6 ms jitter).
# a running line of eighths at velocity 96 reads this (momentary max): spiccato and pizzicato are a little
# lighter than sustained bowing at the same marking, and short notes have 11-16 dB peak-to-loudness ratios
# (a single note normalised to -20 LUFS would clip in a ff chord)
LINE_LUFS = {"staccato": -21.0, "pizzicato": -22.0}
TARGET_LUFS = -20.0
# The SFZ maps trem_B2_v2_1.wav to key 59, but it sounds B2 = MIDI 47 (harmonics at 246/370/505/623 Hz,
# YIN periodic only at 47): it is the loud B1-zone tremolo, mislabeled. Measured, so we trust the measurement.
ROOT_OVERRIDE = {"trem/trem_B2_v2_1.wav": 47}
SHORT_MAX_SD, SHORT_MAX_SD_IF_OFF, TREM_MAX_AP = 16.5, 6.0, 0.4


def _r(v, k=4):
    return None if v is None or (isinstance(v, float) and not np.isfinite(v)) else round(float(v), k)


def analyse(s) -> dict:
    x = load_sample(s.path)
    dur = len(x) / SR
    root = ROOT_OVERRIDE.get(s.key, s.root)
    t, e = env_db(x, 0.002, 0.0005)
    d: dict = {"root": root, "sfz_root": s.root, "layer": s.layer, "rr": s.rr, "dur": _r(dur, 3), "use": True}
    if s.fam in ("sus", "trem"):
        t50, e50 = env_db(x, 0.05, 0.01)
        sel = (t50 > 0.8) & (t50 < 0.6 * dur)
        sus_db = float(np.median(e50[sel]))
        es = smooth_db(e50, 10)
        above = np.nonzero(es >= sus_db - 6.0)[0]
        release_start = float(t50[above[-1]])
        attack_end = first_crossing(t50, smooth_db(e50, 2), sus_db - 3.0)
        onset40 = first_crossing(t, e, sus_db - 40.0)
        onset20 = first_crossing(t, e, sus_db - 20.0)
        early = t50 < attack_end + 0.6
        accent_db = float(e50[early].max() - sus_db)
        accent_end = 0.0
        if accent_db > 3.0:
            ipk = int(np.argmax(np.where(early, e50, -999)))
            below = np.nonzero(smooth_db(e50, 3)[ipk:] <= sus_db + 1.5)[0]
            accent_end = float(t50[ipk + below[0]]) if len(below) else attack_end + 0.5
        loop_a = max(attack_end, accent_end) + 0.4
        loop_b = release_start - 0.4
        tt, lk = loudness_curve(x, 0.4, 0.05)
        ls = lk[(tt > loop_a) & (tt < loop_b)]
        align = onset40
        cents, sd = yin_mean(x, midi_to_hz(root), align + 0.15, min(loop_b, align + 5.0))
        _, _, ap, _ = yin_track(x, midi_to_hz(root), loop_a, loop_b)
        mf0 = measure_f0(x[int(max(0.0, align - 0.004) * SR):], midi_to_hz(root), t0=0.15, t1=2.0)
        d.update({"sus_db": _r(sus_db, 2), "onset40": _r(onset40), "onset20": _r(onset20),
                  "energy_start": _r(onset40),
                  "attack_end": _r(attack_end), "accent_db": _r(accent_db, 2), "accent_end": _r(accent_end),
                  "release_start": _r(release_start), "loop": [_r(loop_a), _r(loop_b)],
                  "wobble_std_db": _r(float(np.std(ls)) if len(ls) else None, 2),
                  "wobble_range_db": _r(float(np.ptp(ls)) if len(ls) else None, 2),
                  "align": _r(align), "cents": _r(cents, 2), "cents_sd": _r(sd, 2),
                  "aperiodicity": _r(float(np.median(ap)), 3), "cents_measure_f0": _r(mf0["cents"], 2),
                  "centroid_hz": _r(spectral_centroid(x[int(loop_a * SR):int(min(loop_b, loop_a + 3) * SR)]), 0)})
        if s.fam == "trem" and d["aperiodicity"] > TREM_MAX_AP:
            d["use"], d["why_not"] = False, f"mostly bow noise (aperiodicity {d['aperiodicity']})"
    else:
        early = t < 0.5
        pk_i = int(np.argmax(np.where(early, e, -999)))
        pk = float(e[pk_i])
        ons = {f"onset{abs(int(k))}": _r(first_crossing(t, e, pk + k)) for k in (-40, -30, -20, -15, -12, -6)}
        ap = attack_points(x, 0.0, min(dur, 0.8))
        align = ap["pat"]
        cents, sd = yin_mean(x, midi_to_hz(root), align + 0.03, align + 0.6)
        a0 = max(0.0, align - 0.006)
        mf0 = measure_f0(x[int(a0 * SR):], midi_to_hz(root), t0=0.03 + (align - a0), t1=0.6 + (align - a0))
        d.update({"peak_db": _r(pk, 2), "t_peak": _r(float(t[pk_i])), **ons, "align": _r(align),
                  "energy_start": _r(ap["energy_start"]), "lead": _r(align - ap["energy_start"]),
                  "cents": _r(cents, 2), "cents_sd": _r(sd, 2), "cents_measure_f0": _r(mf0["cents"], 2),
                  "centroid_hz": _r(spectral_centroid(x[int(a0 * SR):int((a0 + 0.4) * SR)]), 0)})
        if sd > SHORT_MAX_SD or (abs(cents) > 30 and sd > SHORT_MAX_SD_IF_OFF):
            d["use"], d["why_not"] = False, f"pitch unstable inside the note (mean {cents:+.0f}, spread {sd:.0f} cents)"
    return d


def phase1() -> dict:
    cal = {"about": "cellos calibration (cellos_calibrate.py). root = sounding MIDI key, cents = tuning error of "
                    "the file (+ = sharp, YIN), align = alignment point in the file (s), gain_db = trim to the "
                    "-20 LUFS momentary-max reference at velocity 96, use = false: sample not used (why_not).",
           "target_lufs": TARGET_LUFS, "line_lufs": LINE_LUFS, "samples": {}}
    for s in inventory():
        cal["samples"][s.key] = analyse(s)
    return cal


def phase2(cal: dict, passes: int = 2) -> dict:
    """Closed loop: render each zone alone through the instrument; set gain_db; check pitch with YIN."""
    import importlib
    import instrument as cello_mod
    importlib.reload(cello_mod)
    from core.events import NoteEvent
    for p in range(passes):
        inst = cello_mod.Cellos(calibration=cal)
        for s in inventory():
            c = cal["samples"][s.key]
            if not c["use"]:
                continue
            art = {"sus": "sustain", "trem": "tremolo", "spic": "staccato", "pizz": "pizzicato"}[s.fam]
            short = s.fam in ("spic", "pizz")
            dur = 0.3125 if short else 2.0
            ev = NoteEvent(c["root"], 0.0, dur, 96, art, params={"_zone": s.key, "_novar": True})
            y = inst.render([ev], seed=0, strict=False)
            lufs = lufs_momentary_max(y)
            c["gain_db"] = _r(c.get("gain_db", 0.0) + (TARGET_LUFS - lufs), 3)
            if p == passes - 1:
                w = (0.03, 0.6) if short else (0.15, 2.0)
                c["check_cents_yin"] = _r(yin_mean(y, midi_to_hz(c["root"]), *w)[0], 2)
                c["check_lufs"] = _r(lufs, 2)
    # articulation trims for the short notes: a D3 line of eighths at velocity 96 -> LINE_LUFS
    cal["art_gain_db"] = {}
    for art, target in LINE_LUFS.items():
        inst = cello_mod.Cellos(calibration=cal)
        vals = []
        for base in (38, 50, 57):
            line = [NoteEvent(base + (0, 0, 3, 0, 2, 0, 0, 0)[k % 8], 0.2 + k * 0.3125, 0.3125, 96, art) for k in range(16)]
            vals.append(lufs_momentary_max(inst.render(line, seed=1)))
        cal["art_gain_db"][art] = _r(target - float(np.mean(vals)), 3)
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    return cal


def main():
    t0 = time.time()
    cal = phase1()
    if "--phase1" in sys.argv:
        old = json.loads(CAL_PATH.read_text(encoding="utf-8")) if CAL_PATH.exists() else {"samples": {}}
        for k, v in cal["samples"].items():           # keep phase-2 results if present
            if k in old["samples"] and "gain_db" in old["samples"][k]:
                v["gain_db"] = old["samples"][k]["gain_db"]
        cal["art_gain_db"] = old.get("art_gain_db", {})
        CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    else:
        for v in cal["samples"].values():
            v["gain_db"] = 0.0
        cal["art_gain_db"] = {}
        cal = phase2(cal)
    n_used = sum(v["use"] for v in cal["samples"].values())
    print(f"calibration written: {CAL_PATH} ({n_used}/{len(cal['samples'])} samples used, {time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
