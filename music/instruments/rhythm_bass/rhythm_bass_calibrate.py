"""Calibrate the rhythm_bass folder: writes calibration.json (committed).

    python music/instruments/rhythm_bass/rhythm_bass_calibrate.py            # takes, then timbre
    python music/instruments/rhythm_bass/rhythm_bass_calibrate.py takes      # stage 1 (about 4 min, 2 processes)
    python music/instruments/rhythm_bass/rhythm_bass_calibrate.py timbre     # stage 2 (seconds; needs stage 1)
    python music/instruments/rhythm_bass/rhythm_bass_calibrate.py takes only=meat/arco    # re-measure one group
    python music/instruments/rhythm_bass/rhythm_bass_calibrate.py stac       # the staccato tuning alone

Stage 1  "takes": every used sample, prepared (rhythm_bass_prep): tuning (cents from the note it is named for:
         fundamental, partials 2-4, strength of the fundamental, the number it is tuned by), loudness (momentary
         max), peak, length, the power in seven octave-of-partials bands, decay after 1 / 2 / 4 s; for bowed takes
         the steady part that can be looped, its level wobble and the intonation track (cents every 0.1 s); for
         release samples the level of their first two periods.
         Staccato takes are too short for that pitch estimate: they are tuned by the short-note estimate
         (rhythm_bass_takes.short_estimate) relative to what the ringing takes of the same fret read with it
         ("stac_offset").
Stage 2  "timbre": per instrument, group and note, the difference between neighbouring recorded dynamics in each
         band (loudness-normalised, averaged over the takes, smoothed over neighbouring notes). The player
         morphs a take towards the dynamic that is asked for with these numbers.
         "dyn": the recorded loudness of each layer relative to the loudest (median over the notes): how far the
         velocity law departs from the recordings is stated from it.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from rhythm_bass_common import load_calibration, save_calibration_section
from rhythm_bass_takes import BAND_EDGES, BAND_TOP, LAYER_POS, N_BANDS, by_key, inventory, measure_take

from core.theory import midi_to_hz


def _one(key: str):
    try:
        return key, measure_take(by_key()[key])
    except Exception as ex:  # noqa: BLE001
        return key, {"error": repr(ex)}


def stage_takes(processes: int = 2, only: str = "") -> dict:
    from multiprocessing import Pool
    keys = [t.key for t in inventory() if only in t.key]
    out = dict(load_calibration().get("takes", {})) if only else {}
    with Pool(processes) as pool:
        for i, (k, v) in enumerate(pool.imap(_one, keys, chunksize=16)):
            out[k] = v
            if i % 300 == 0:
                print(f"  takes {i}/{len(keys)}", flush=True)
    bad = [k for k, v in out.items() if "error" in v]
    for k in bad:
        print("ERROR", k, out[k]["error"])
    out = {k: out[k] for k in (t.key for t in inventory()) if k in out}
    save_calibration_section("takes", out)
    cs = np.array([abs(v.get("cents", 0.0)) for v in out.values() if "cents" in v])
    print(f"takes: {len(out)} measured, {len(bad)} errors; raw tuning: median |{np.median(cs):.1f}|, worst |{cs.max():.1f}| cents")
    return out


def stage_stac(takes: dict) -> dict:
    """Staccato takes (black): tuned by the short-note estimate, re what the ringing takes of the fret read."""
    from core import SR
    from rhythm_bass_takes import SHORT_WINDOW, audio, short_estimate
    reg, stac = {}, {}
    for k in takes:
        inst, grp, midi, layer, rr = k.split("/")
        if inst == "black" and grp == "reg" and layer in ("mf", "f"):
            reg.setdefault(int(midi), []).append(k)
        if inst == "black" and grp == "stac":
            stac.setdefault(int(midi), []).append(k)
    offset = {}
    for m in sorted(stac):
        base = float(np.median([takes[k]["cents"] for k in reg[m]]))
        offs = []
        for k in reg[m]:
            t = by_key()[k]
            x, pre = audio(t)
            e = short_estimate(x, t.f0, pre / SR + SHORT_WINDOW[0], pre / SR + SHORT_WINDOW[1], takes[k]["cents"])
            offs.append(e - takes[k]["cents"])
        offset[str(m)] = round(float(np.median(offs)), 2)
        for k in stac[m]:
            t = by_key()[k]
            x, pre = audio(t)
            e = short_estimate(x, t.f0, pre / SR + SHORT_WINDOW[0], pre / SR + SHORT_WINDOW[1], base)
            takes[k]["short"] = round(e, 2)
            takes[k]["cents"] = round(e - offset[str(m)], 2)
            takes[k].pop("cf", None), takes[k].pop("ch", None), takes[k].pop("f1", None)
    save_calibration_section("takes", takes)
    save_calibration_section("stac_offset", offset)
    d = np.array([takes[k]["cents"] - float(np.median([takes[q]["cents"] for q in reg[m]])) for m in stac for k in stac[m]])
    o = np.array(list(offset.values()))
    print(f"staccato: {len(d)} takes tuned by the short-note estimate; what an in-tune ringing note reads with it: "
          f"{o.min():+.1f}..{o.max():+.1f} cents (median {np.median(o):+.1f}); staccato re the ringing takes of the fret: "
          f"median {np.median(d):+.1f}, 5 % {np.percentile(d, 5):+.1f}, 95 % {np.percentile(d, 95):+.1f} cents")
    return takes


def stage_timbre(takes: dict) -> None:
    groups: dict = {}
    for k, v in takes.items():
        inst, grp, midi, layer, rr = k.split("/")
        if "bands" in v:
            groups.setdefault((inst, grp), {}).setdefault(int(midi), {}).setdefault(layer, []).append(v)
    timbre, dyn = {}, {}
    for (inst, grp), notes in groups.items():
        pos = LAYER_POS[(inst, grp)]
        layers = sorted(pos, key=pos.get)
        if len(layers) < 2:
            continue
        midis = sorted(notes)
        raw = {}
        rel = {ly: [] for ly in layers}
        for m in midis:
            f0 = midi_to_hz(m)
            used = sum(1 for a in BAND_EDGES[:-1] if a * f0 < BAND_TOP)
            prof = {}
            for ly in layers:
                vs = notes[m].get(ly, [])
                if not vs:
                    continue
                # band powers normalised to the take's loudness, averaged over the takes in the power domain
                p = np.mean([10 ** ((np.array(v["bands"]) - v["lufs"]) / 10.0) for v in vs], axis=0)
                prof[ly] = 10 * np.log10(p + 1e-30)
                rel[ly].append(float(np.median([v["lufs"] for v in vs])) - float(np.median([v["lufs"] for v in notes[m][layers[-1]]])))
            pairs = []
            for a, b in zip(layers[:-1], layers[1:]):
                if a not in prof or b not in prof:
                    pairs.append([0.0] * N_BANDS)
                    continue
                d = prof[b] - prof[a]
                top = max(prof[a].max(), prof[b].max())
                for i in range(N_BANDS):          # a band in the noise of either layer, or unused: hold the band below
                    if i >= used or min(prof[a][i], prof[b][i]) < top - 70.0:
                        d[i] = d[i - 1] if i else 0.0
                pairs.append(np.clip(d, -24.0, 24.0).tolist())
            raw[m] = np.array(pairs)
        # lightly smoothed over the neighbouring sampled notes (a quarter of each)
        sm = {}
        for i, m in enumerate(midis):
            w = [(raw[midis[j]], wt) for j, wt in ((i - 1, 0.25), (i, 0.5), (i + 1, 0.25)) if 0 <= j < len(midis)]
            sm[m] = sum(a * wt for a, wt in w) / sum(wt for _, wt in w)
        timbre[f"{inst}/{grp}"] = {"layers": layers, "notes": {str(m): np.round(sm[m], 2).tolist() for m in midis}}
        dyn[f"{inst}/{grp}"] = {ly: round(float(np.median(rel[ly])), 2) for ly in layers}
        d0 = np.array([sm[m] for m in midis])
        print(f"timbre {inst}/{grp}: {len(midis)} notes, layers {layers}; recorded loudness re the loudest layer {dyn[f'{inst}/{grp}']}")
        for j, (a, b) in enumerate(zip(layers[:-1], layers[1:])):
            print(f"    {a}->{b}: median band change (dB, loudness-normalised) " + " ".join(f"{v:+5.1f}" for v in np.median(d0[:, j, :], axis=0)))
    save_calibration_section("timbre", timbre)
    save_calibration_section("dyn", dyn)


def main(stages):
    only = next((a.split("=", 1)[1] for a in stages if a.startswith("only=")), "")
    takes = stage_takes(only=only) if "takes" in stages else dict(load_calibration()["takes"])
    if "takes" in stages or "stac" in stages:
        takes = stage_stac(takes)
    if "timbre" in stages:
        stage_timbre(takes)


if __name__ == "__main__":
    main(sys.argv[1:] or ["takes", "timbre"])
