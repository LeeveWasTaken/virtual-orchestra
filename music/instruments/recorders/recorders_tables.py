"""The numbers of the README: velocity -> loudness tables, runs of short notes, colour, stretch, and the before /
after measurements of every iteration (the engine's steps can be switched off one by one for this).

    python music/instruments/recorders/recorders_tables.py              # everything, about 6 min, 2 processes
    python music/instruments/recorders/recorders_tables.py --tables     # only the tables of the current version

Writes measurements.json (committed) and prints the tables as Markdown.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import loudness_curve, lufs_momentary_max  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from core.registry import create  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402
from recorders_metrics import (attack_difference, body_level, harmonics, hcentroid, junction, k_level, pitch_mean,  # noqa: E402
                               pitch_track, similarity)

IDS = ["recorder_soprano", "recorder_alto", "recorder_tenor", "recorder_bass"]
VELS = [20, 36, 50, 64, 78, 92, 96, 108, 127]          # the S7 velocities of music/tools/dynamic_tables.py + 96
OUT = HERE / "measurements.json"

# the iterations (README): every step can be switched off through create(id, **options)
V1 = dict(pitch_fix=False, level_fix=False, window=False, stac_body=99.0, align=False, graft=False, att_fix=False)
CONFIGS = {
    "v1 recordings as they are": V1,
    "v2 pitch held": {**V1, "pitch_fix": True},
    "v3 level held, steady window": {**V1, "pitch_fix": True, "level_fix": True, "window": True},
    "v4 short notes of one length, slurs in phase": {**V1, "pitch_fix": True, "level_fix": True, "window": True,
                                                    "stac_body": 0.0, "align": True},
    "v5 second tongued start, starts of one weight": {},
}


def tables(iid: str) -> dict:
    inst = create(iid)
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    reg = sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)})
    out: dict = {"range": [lo, hi], "range_names": [midi_to_name(lo), midi_to_name(hi)]}
    vt: dict = {}
    for art, dur in (("sustain", 2.0), ("staccato", 0.25)):
        rows = {midi_to_name(p): [round(lufs_momentary_max(inst.render([NE(p, 0.0, dur, v, art)], seed=1)), 2) for v in VELS]
                for p in reg}
        allp = np.array([[lufs_momentary_max(inst.render([NE(p, 0.0, dur, v, art)], seed=p)) for v in VELS]
                         for p in range(lo, hi + 1)])
        vt[art] = {"velocities": VELS, "registers": rows,
                   "every_semitone_min": [round(float(v), 2) for v in allp.min(axis=0)],
                   "every_semitone_median": [round(float(v), 2) for v in np.median(allp, axis=0)],
                   "every_semitone_max": [round(float(v), 2) for v in allp.max(axis=0)]}
    out["velocity_to_loudness_lufs"] = vt
    # ---- runs of short notes: sixteenths at 120 (0.125 s) and eighths (0.25 s), p and f
    runs: dict = {}
    steps = [0, 2, 4, 5, 7, 5, 4, 2] * 2
    for art in ("staccato", "sustain"):
        for dt in (0.125, 0.25):
            for name, vel in (("p", 45), ("f", 105)):
                sp, off, mm = [], [], []
                for p in range(lo, hi - 6, 3):
                    ev = [NE(p + s, 0.1 + k * dt, dt * (0.5 if art == "staccato" else 0.92), vel, art) for k, s in enumerate(steps)]
                    y = inst.render(ev, seed=p)
                    lv = [body_level(y, e.start, e.start + dt, 0.06) for e in ev]
                    held = inst.render([NE(p, 0.0, 2.0, vel, "sustain")], seed=p)
                    sp.append(max(lv) - min(lv))
                    off.append(float(np.median(lv)) - k_level(held, 0.6, 1.8))
                    mm.append(lufs_momentary_max(y) - lufs_momentary_max(held))
                runs[f"{art} {dt} s {name} (velocity {vel})"] = {
                    "note_to_note_spread_db_median_worst": [round(float(np.median(sp)), 2), round(max(sp), 2)],
                    "loudest_60ms_vs_held_db_median": round(float(np.median(off)), 2),
                    "run_lufs_mmax_vs_held_db_median": round(float(np.median(mm)), 2),
                    "run_lufs_mmax_vs_held_db_min_max": [round(min(mm), 2), round(max(mm), 2)]}
    out["runs"] = runs
    # ---- colour against velocity
    rat, up = [], []
    for p in range(lo, hi + 1):
        a = inst.render([NE(p, 0.0, 1.2, 30, "sustain")], seed=3)
        b = inst.render([NE(p, 0.0, 1.2, 120, "sustain")], seed=3)
        rat.append(hcentroid(b, p, 0.3, 1.1) / hcentroid(a, p, 0.3, 1.1))
        ha, hb = harmonics(a, p, 0.3, 1.1), harmonics(b, p, 0.3, 1.1)
        k = min(len(ha), 5)
        up.append([float(hb[j] - hb[0] - (ha[j] - ha[0])) for j in range(1, k)])
    h2 = [u[0] for u in up if len(u) > 0]
    h3 = [u[1] for u in up if len(u) > 1]
    out["colour_velocity_30_to_120"] = {
        "harmonic_centroid_ratio_min_median_max": [round(min(rat), 3), round(float(np.median(rat)), 3), round(max(rat), 3)],
        "harmonic_2_vs_fundamental_db_median": round(float(np.median(h2)), 2),
        "harmonic_3_vs_fundamental_db_median": round(float(np.median(h3)), 2),
        "level_db": round(float(lufs_momentary_max(b) - lufs_momentary_max(a)), 2)}
    # ---- colour from semitone to semitone (every whole tone is another recording)
    cen, h2l = [], []
    for p in range(lo, hi + 1):
        y = inst.render([NE(p, 0.0, 1.2, 96, "sustain", params={"attack": 0.05})], seed=3)
        cen.append(hcentroid(y, p, 0.3, 1.1) / midi_to_hz(p))
        h = harmonics(y, p, 0.3, 1.1)
        h2l.append(float(max(h[1:4]) - h[0]) if len(h) > 3 else float(h[1] - h[0]))
    stp = np.exp(np.abs(np.diff(np.log(cen))))
    k = int(np.argmax(stp))
    out["colour_semitone_to_semitone"] = {
        "harmonic_centroid_over_f0_min_median_max": [round(min(cen), 2), round(float(np.median(cen)), 2), round(max(cen), 2)],
        "strongest_of_harmonics_2_to_4_vs_fundamental_db_min_median_max": [round(min(h2l), 1), round(float(np.median(h2l)), 1), round(max(h2l), 1)],
        "centroid_step_between_neighbours_median_largest": [round(float(np.median(stp)), 3), round(float(stp.max()), 3)],
        "largest_step_at": f"{midi_to_name(lo + k)}->{midi_to_name(lo + k + 1)}"}
    # ---- colour inside one held note: its first quarter second against its steady part (the attack hands over to
    #      the steady window 0.25 s after the end of the rise; a grafted start hands over after 85 ms)
    chg = []
    for p in range(lo, hi + 1):
        for sd in (p, p + 1):               # two seeds: the note's own start and its second one
            y = inst.render([NE(p, 0.0, 1.4, 96, "sustain")], seed=sd)
            chg.append(abs(float(np.log2(hcentroid(y, p, 0.08, 0.24) / hcentroid(y, p, 0.6, 1.2)))) * 12)
    out["colour_inside_a_note"] = {"centroid_first_quarter_second_vs_steady_semitones_median_worst":
                                   [round(float(np.median(chg)), 2), round(max(chg), 2)]}
    # ---- what plays every semitone
    st = inst.stretch()
    out["stretch"] = {art: {midi_to_name(p): [[k.split("/")[-1].replace("Recorder_", "").replace("_rr1_Main", ""), s] for k, s in v]
                            for p, v in st[art].items()} for art in st}
    out["moved_semitones"] = {art: {str(d): sum(min(abs(s) for _, s in v) == d for v in st[art].values()) for d in (0, 1, 2)}
                              for art in ("sustain", "staccato")}
    return {iid: out}


def iteration(args: tuple) -> dict:
    name, iid = args
    inst = create(iid, **CONFIGS[name])
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    r: dict = {}
    mean, wander, onset, lv96, swing, rng8, endd = [], [], [], [], [], [], []
    for p in range(lo, hi + 1):
        y = inst.render([NE(p, 0.0, 2.0, 96, "sustain")], seed=p)
        c, a = pitch_track(y, p, 0.15, 1.9)
        w = 10 ** (a / 10)
        m = float((c * w).sum() / w.sum())
        mean.append(abs(m))
        wander.append(float(np.sqrt((w * (c - m) ** 2).sum() / w.sum())))
        onset.append(abs(pitch_mean(y, p, 0.02, 0.10)))
        lv96.append(lufs_momentary_max(y))
        y8 = inst.render([NE(p, 0.0, 8.0, 96, "sustain")], seed=p)
        tl, lk = loudness_curve(y8, 0.4, 0.05)
        seg = lk[(tl > 0.6) & (tl < 7.7)]
        swing.append(float(seg.max() - seg.min()))
        c8, _ = pitch_track(y8, p, 0.3, 7.8)
        rng8.append(float(c8.max() - c8.min()))
        ends = [k_level(inst.render([NE(p, 0.0, d, 96, "sustain")], seed=p), max(0.1, d - 0.3), d) for d in (0.4, 1.0, 3.0)]
        endd.append(max(ends + [k_level(y8, 7.7, 8.0)]) - min(ends + [k_level(y8, 7.7, 8.0)]))
    r["held: worst mean pitch (cents)"] = round(max(mean), 2)
    r["held: wander inside a 2 s note, sd (cents), median / worst"] = [round(float(np.median(wander)), 2), round(max(wander), 2)]
    r["held: mean pitch of the first 20-100 ms, worst (cents)"] = round(max(onset), 1)
    r["held: pitch range inside an 8 s note (cents), median / worst"] = [round(float(np.median(rng8)), 1), round(max(rng8), 1)]
    r["held: velocity 96 at every semitone, LUFS M-max, min .. max"] = [round(min(lv96), 2), round(max(lv96), 2)]
    r["held: loudness swing inside an 8 s note (dB), median / worst"] = [round(float(np.median(swing)), 2), round(max(swing), 2)]
    r["held: level at the end of a 0.4 / 1 / 3 / 8 s note, largest difference (dB), median / worst"] = [
        round(float(np.median(endd)), 2), round(max(endd), 2)]
    # staccato
    st = inst.stretch()
    sp, mm, pc, bd = [], [], [], []
    for p in range(lo, hi + 1):
        y = inst.render([NE(p, 0.4 * k, 0.2, 96, "staccato") for k in range(8)], seed=p)
        held = k_level(inst.render([NE(p, 0.0, 2.0, 96, "sustain")], seed=p), 0.6, 1.8)
        lv = [lufs_momentary_max(y[int(0.4 * k * SR): int((0.4 * k + 0.4) * SR)]) for k in range(8)]
        mm.append(max(lv) - min(lv))
        b = [body_level(y, 0.4 * k, 0.4 * k + 0.39) - held for k in range(8)]
        bd += b
        sp.append(max(b) - min(b))
        pc += [abs(pitch_mean(y, p, 0.4 * k + 0.005, 0.4 * k + 0.3)) for k in range(8)]
    r["staccato: worst pitch (cents)"] = round(max(pc), 2)
    r["staccato: eight repeats, spread of each note's LUFS M-max (dB), median / worst"] = [round(float(np.median(mm)), 2), round(max(mm), 2)]
    r["staccato: loudest 100 ms against the held tone (dB), min .. max"] = [round(min(bd), 2), round(max(bd), 2)]
    # repeated tongued notes
    rep_n, single, att = 0, 0, []
    for p in range(lo, hi + 1):
        yy = inst.render([NE(p, 0.5 * k, 0.45, 96, "sustain") for k in range(8)], seed=p)
        m = yy.mean(axis=1)
        segs = [m[int(0.5 * k * SR): int(0.5 * k * SR) + int(0.2 * SR)] for k in range(8)]
        rep_n += sum(similarity(a, b, p) >= 0.95 and attack_difference(a, b) < 0.5 for a, b in zip(segs[:-1], segs[1:]))
        single += len(st["tongued"][p]) == 1
        lv = [body_level(yy, 0.5 * k, 0.5 * k + 0.12) for k in range(8)]
        att.append(max(lv) - min(lv))
    r["tongued repeats: neighbours that are one take replayed, of %d" % (7 * (hi - lo + 1))] = int(rep_n)
    r["tongued repeats: semitones with a single start, of %d" % (hi - lo + 1)] = int(single)
    r["tongued repeats: spread of the first 120 ms (dB), median / worst"] = [round(float(np.median(att)), 2), round(max(att), 2)]
    # slurs
    dips = []
    for p in range(lo, hi - 3, 2):
        seq = [NE(p, 0.2, 0.45, 88, "legato"), NE(p + 2, 0.65, 0.45, 88, "legato"), NE(p + 3, 1.1, 0.45, 88, "legato"),
               NE(p + 1, 1.55, 0.45, 88, "legato"), NE(p, 2.0, 0.6, 88, "legato")]
        y = inst.render(seq, seed=p)
        dips += [junction(y, b.start, a.pitch, b.pitch)["dip_db"] for a, b in zip(seq[:-1], seq[1:])]
    r["slurs: level dip at the join (dB), median / worst"] = [round(float(np.median(dips)), 2), round(max(dips), 2)]
    return {(name, iid): r}


def main(argv) -> None:
    from concurrent.futures import ProcessPoolExecutor
    doc = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    with ProcessPoolExecutor(max_workers=2) as ex:
        doc["tables"] = {k: v for d in ex.map(tables, IDS) for k, v in d.items()}
        if "--tables" not in argv:
            res = {}
            for d in ex.map(iteration, [(n, i) for n in CONFIGS for i in IDS]):
                res.update(d)
            its: dict = {}
            for name in CONFIGS:
                per = {i: res[(name, i)] for i in IDS}
                keys = list(per[IDS[0]])
                its[name] = {"options": CONFIGS[name], "per_instrument": per}
                # the consort's worst (or widest) figure of every row
                agg = {}
                for k in keys:
                    k0 = k.split(", of ")[0] if ", of " in k else k
                    vals = [per[i][kk] for i in IDS for kk in per[i] if kk.split(", of ")[0] == k0]
                    if isinstance(vals[0], list) and "min .. max" in k:
                        agg[k0] = [min(v[0] for v in vals), max(v[1] for v in vals)]
                    elif isinstance(vals[0], list):
                        agg[k0] = [round(float(np.median([v[0] for v in vals])), 2), max(v[1] for v in vals)]
                    elif "of " in k and isinstance(vals[0], int):
                        agg[k0] = int(sum(vals))
                    else:
                        agg[k0] = max(vals)
                its[name]["all_four"] = agg
            doc["iterations"] = its
    OUT.write_text(json.dumps(doc, indent=1), encoding="utf-8", newline="\n")
    # ---- Markdown
    for iid, t in doc["tables"].items():
        print(f"\n### {iid} ({t['range_names'][0]}-{t['range_names'][1]})\n")
        for art in ("sustain", "staccato"):
            v = t["velocity_to_loudness_lufs"][art]
            print(f"| {art}, velocity | " + " | ".join(str(x) for x in v["velocities"]) + " |")
            print("| --- |" + " ---: |" * len(v["velocities"]))
            for nm, row in v["registers"].items():
                print(f"| {nm} | " + " | ".join(f"{x:.1f}" for x in row) + " |")
            print("| every semitone, min | " + " | ".join(f"{x:.1f}" for x in v["every_semitone_min"]) + " |")
            print("| every semitone, max | " + " | ".join(f"{x:.1f}" for x in v["every_semitone_max"]) + " |\n")
        for k, v in t["runs"].items():
            print(f"- {k}: {v}")
        for k in ("colour_velocity_30_to_120", "colour_semitone_to_semitone", "colour_inside_a_note", "moved_semitones"):
            if k in t:
                print(f"- {k}: {t[k]}")
    for name, it in doc.get("iterations", {}).items():
        print(f"\n## {name}")
        for k, v in it["all_four"].items():
            print(f"  {k}: {v}")


if __name__ == "__main__":
    main(sys.argv[1:])
