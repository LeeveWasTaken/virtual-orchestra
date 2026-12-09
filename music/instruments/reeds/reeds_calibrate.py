"""Measure the recordings and write calibration.json (committed; the instruments read nothing else).

    python music/instruments/reeds/reeds_calibrate.py                 # all three
    python music/instruments/reeds/reeds_calibrate.py bagpipe         # one (the others are kept)

What it does, per instrument:
  1. measure every take (reeds_takes.measure_take): onset, steady part, pitch, loop, partials, release.
  2. accordion only: choose one take per key so the partial envelope runs as smoothly as possible along the
     keyboard (dynamic programming over all mf and ff takes of each key), a second take per key for the musette,
     and a per-partial EQ that puts both on the running median of their neighbours (+-3 keys, at most +-9 dB).
  3. tune in closed loop: play every take's own key for 2 s at velocity 96, measure the pitch exactly as the test
     does, correct the take's root; twice.
  4. level in closed loop: the same note must read -20 LUFS (momentary max); twice.
  5. the tables: ring-down times, the musette curve from the FreePats Hohner, the chanter's own scale, the
     measured pressure-to-colour slopes.
Step 1 is slow for the accordion (689 takes, ~3 min); _work/measure_<id>.json keeps it between runs
(delete it to measure again).
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter1d

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max, measure_f0  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import reeds_dsp as D  # noqa: E402
import reeds_takes as T  # noqa: E402

CAL = HERE / "calibration.json"
WORK = HERE / "_work"
KMAX = 40
VERSION = 1
PITCH_FLATTEN = {"bagpipe": 0.85, "harmonica": 0.85, "accordion": 0.85}   # share of a take's slow pitch curve removed
NOTCH_Q = 30.0                                            # a whistle is notched this narrowly (Hz / bandwidth)
ACC_FLATTEN_BELOW = 47                                    # accordion: only up to this key (B2); above, reeds are steady


def measured(inst: str, groups=None) -> dict:
    WORK.mkdir(exist_ok=True)
    p = WORK / f"measure_{inst}.json"
    have = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    todo = [t for t in T.inventory(inst) if (groups is None or t.group in groups) and t.id not in have]
    t0 = time.time()
    for t in todo:
        kw = {}
        if inst == "bagpipe":                       # the chanter starts sharp and wanders with the bag
            kw = {"xfade": 0.06, "loop_min": 1.2, "pitch_flatten": PITCH_FLATTEN["bagpipe"], "tries": 40}
        elif inst == "harmonica" and t.key <= 84:   # above C6 a period is under 46 samples: no reliable track
            kw = {"pitch_flatten": PITCH_FLATTEN["harmonica"], "tries": 24}
        elif inst == "accordion" and t.key <= ACC_FLATTEN_BELOW:   # big reeds speak flat and rise for up to a second
            kw = {"pitch_flatten": PITCH_FLATTEN["accordion"]}
        have[t.id] = T.measure_take(t, **kw)
    if todo:
        p.write_text(json.dumps(have, indent=0), encoding="utf-8", newline="\n")
        print(f"  measured {len(todo)} {inst} takes in {time.time() - t0:.0f} s")
    return {k: v for k, v in have.items() if groups is None or v["group"] in groups}


def take_entry(v: dict) -> dict:
    e = {"lib": v["lib"], "rel": v["rel"], "key": v["key"], "group": v["group"], "cents": v["cents"],
         "cents_steady": v["cents"], "onset": v["onset"], "full": v["full"], "held_end": v["held_end"],
         "loop": v["loop"], "level_p2p_db": v["level_p2p_db"]}
    if v.get("pcurve"):
        e["pcurve"] = v["pcurve"]
        e["pcurve_range_cents"] = v["pcurve_range_cents"]
    return e


# ------------------------------------------------------------------------------------------ closed loops
def tune_and_level(cls, cal: dict, section: str, jobs: list[tuple[str, int, dict]], passes: int = 3) -> None:
    """jobs: (take id, key, params). Corrects cal[section]["takes"][id]["cents"] and take_trim_db[id]."""
    sec = cal[section]
    sec.setdefault("take_trim_db", {})
    for ps in range(passes):
        inst = cls(calibration=cal, limiter=False)
        worst_c = worst_l = 0.0
        for tid, key, params in jobs:
            y = inst.render([NoteEvent(key, 0.0, 2.0, 96, "sustain", params=dict(params, _take=tid))], seed=1)
            m = measure_f0(y, midi_to_hz(key), t0=0.12, t1=2.0)
            c = m["cents"]
            if abs(c) < 60:
                sec["takes"][tid]["cents"] = round(sec["takes"][tid]["cents"] + c, 3)
            lv = lufs_momentary_max(y)
            sec["take_trim_db"][tid] = round(sec["take_trim_db"].get(tid, 0.0) + (-20.0 - lv), 3)
            worst_c, worst_l = max(worst_c, abs(c)), max(worst_l, abs(-20.0 - lv))
        print(f"  {section} pass {ps + 1}: worst pitch error {worst_c:.2f} cents, worst level error {worst_l:.2f} dB ({len(jobs)} takes)")


# ------------------------------------------------------------------------------------------ accordion
def shape(v: dict) -> np.ndarray:
    h = np.full(KMAX, -70.0)
    hh = np.asarray(v["harm_db"][:KMAX], dtype=float)
    h[: len(hh)] = np.maximum(hh, -70.0)
    return h - 10 * np.log10((10 ** (h / 10)).sum())


def sdist(a: np.ndarray, b: np.ndarray) -> float:
    w = 10 ** (np.maximum(a, b) / 20.0)
    d = a - b
    return float(np.sqrt((w * d * d).sum() / w.sum()))


def acc_good(v: dict, strict: bool) -> bool:
    flag = v["rel"].rsplit("-", 1)[-1].split(".")[0]
    if not strict:
        return v["loop"]["rho"] > 0.85 and (v["held_end"] - v["full"]) > 1.0
    return v["loop"]["rho"] > 0.93 and (v["held_end"] - v["full"]) > 1.6 and flag == "N" and v["level_p2p_db"] < 4.5


def acc_node_cost(v: dict, speak_want: float | None = None) -> float:
    """What makes a take a worse choice whatever its neighbours are: hiss (a quiet 16-bit take is a noisy one once
    it is normalised), other sound between its partials, an ff colour, and speaking later than the reeds around it
    (the player starting the bellows slowly, not the reed)."""
    c = 0.25 * max(0.0, -42.0 - v["rms_db"]) + (0.6 if v["group"].startswith("ff") else 0.0)
    c += 0.15 * max(0.0, v["hiss_db"] + 50.0) + 0.10 * max(0.0, v["noise_db"] + 38.0)
    if speak_want is not None:
        c += 25.0 * max(0.0, v["speak10"] - speak_want - 0.02)
    return c


def calibrate_accordion(cal: dict) -> None:
    from reeds_accordion import Accordion
    M = measured("accordion")
    keys = list(range(28, 110))
    C = []
    for k in keys:
        pool = [(i, v) for i, v in M.items() if v["key"] == k and v["group"].split("/")[0] in ("mf", "ff")]
        c = [iv for iv in pool if acc_good(iv[1], True)] or [iv for iv in pool if acc_good(iv[1], False)] or pool
        C.append(c)
    S = [[shape(v) for _, v in c] for c in C]
    # how fast a reed of this region speaks: the quicker quarter of all takes of the key, smoothed along the keys
    q = np.array([np.percentile([v["speak10"] for v in M.values() if v["key"] == k and not v["group"].startswith("p")], 25) for k in keys])
    speak_want = uniform_filter1d(np.array([np.median(q[max(0, j - 3): j + 4]) for j in range(len(q))]), 3, mode="nearest")
    node = [np.array([acc_node_cost(v, speak_want[j]) for _, v in C[j]]) for j in range(len(keys))]
    cost = [node[0]]
    back = []
    for j in range(1, len(keys)):
        d = np.array([[sdist(S[j - 1][a], S[j][b]) for a in range(len(C[j - 1]))] for b in range(len(C[j]))])
        tot = d + cost[-1][None, :]
        back.append(tot.argmin(axis=1))
        cost.append(tot.min(axis=1) + node[j])
    path = [int(cost[-1].argmin())]
    for b in back[::-1]:
        path.append(int(b[path[-1]]))
    path = path[::-1]
    main = [C[j][p] for j, p in enumerate(path)]
    A = np.array([shape(v) for _, v in main])
    tg = np.array([np.median(A[max(0, j - 3): j + 4], axis=0) for j in range(len(A))])
    tg = uniform_filter1d(tg, 3, axis=0, mode="nearest")
    # the plain first-take series, for the README's before/after
    N = np.array([shape(next(v for v in M.values() if v["key"] == k and v["group"] == "mf/n")) for k in keys])
    steps = lambda X: np.array([sdist(X[j - 1], X[j]) for j in range(1, len(X))])  # noqa: E731

    def eq_points(v: dict, target: np.ndarray) -> tuple[list, np.ndarray]:
        s = shape(v)
        f0 = midi_to_hz(v["key"] + v["cents"] / 100.0)
        nk = len(v["harm_db"][:KMAX])
        c = np.clip(target[:nk] - s[:nk], -9.0, 9.0)
        c[(s[:nk] < -45.0) & (target[:nk] < -45.0)] = 0.0       # nothing there on either side: leave it alone
        c[s[:nk] < -55.0] = np.minimum(c[s[:nk] < -55.0], 0.0)   # never lift what is only noise
        pts = [[round(f0 * 0.5, 2), 0.0]] + [[round(f0 * (k + 1), 2), round(float(c[k]), 2)] for k in range(nk)]
        pts.append([round(min(f0 * (nk + 1) * 1.5, 23000.0), 2), 0.0])
        after = s.copy()
        after[:nk] += c
        return pts, after - 10 * np.log10((10 ** (after / 10)).sum())

    takes, main_map, second_map = {}, {}, {}
    after = []
    for j, (tid, v) in enumerate(main):
        e = take_entry(v)
        e["eq"], a = eq_points(v, tg[j])
        after.append(a)
        takes[tid] = e
        main_map[str(keys[j])] = tid
    for j, k in enumerate(keys):
        pool = [(i, v) for i, v in M.items() if v["key"] == k and i != main[j][0]]
        loud = [iv for iv in pool if not iv[1]["group"].startswith("p")] or pool      # pp takes speak too slowly
        good = [iv for iv in loud if acc_good(iv[1], True)] or [iv for iv in loud if acc_good(iv[1], False)] or loud
        speak = main[j][1]["full"] - main[j][1]["onset"]
        tid, v = min(good, key=lambda iv: sdist(shape(iv[1]), tg[j]) + acc_node_cost(iv[1], speak_want[j])
                     + 8.0 * abs((iv[1]["full"] - iv[1]["onset"]) - speak))
        e = take_entry(v)
        e["eq"], _ = eq_points(v, tg[j])
        takes[tid] = e
        second_map[str(k)] = tid
    st_n, st_dp, st_eq = steps(N), steps(A), steps(np.array(after))
    smooth = {"first_takes_median_db": round(float(np.median(st_n)), 2), "first_takes_p90_db": round(float(np.percentile(st_n, 90)), 2),
              "chosen_median_db": round(float(np.median(st_dp)), 2), "chosen_p90_db": round(float(np.percentile(st_dp, 90)), 2),
              "chosen_eq_median_db": round(float(np.median(st_eq)), 2), "chosen_eq_p90_db": round(float(np.percentile(st_eq, 90)), 2),
              "chosen_eq_max_db": round(float(st_eq.max()), 2),
              "note": "weighted RMS difference of the partial levels (1..40) of neighbouring keys"}
    print("  accordion keyboard smoothness:", smooth)
    grp = {}
    for tid, _ in main:
        g = M[tid]["group"]
        grp[g] = grp.get(g, 0) + 1
    print("  chosen takes by set:", grp)

    # pressure -> colour, measured on the first-take series (pp, mf, ff of the same key): band above 2.5 f0
    # against the band below, per dB of level change
    ks = []
    for k in keys:
        try:
            trio = [next(v for v in M.values() if v["key"] == k and v["group"] == f"{d}/n") for d in ("pp", "mf", "ff")]
        except StopIteration:
            continue
        lo_hi = []
        for v in trio:
            h = np.asarray(v["harm_db"], dtype=float)
            p = 10 ** (h / 10)
            kk = np.arange(1, len(p) + 1)
            tot_rms = v["rms_db"]
            share_lo = p[kk < 2.5].sum() / p.sum()
            share_hi = max(p[kk >= 2.5].sum() / p.sum(), 1e-7)
            lo_hi.append((tot_rms + 10 * np.log10(share_lo), tot_rms + 10 * np.log10(share_hi)))
        for a, b in ((0, 1), (1, 2), (0, 2)):
            dl, dh = lo_hi[b][0] - lo_hi[a][0], lo_hi[b][1] - lo_hi[a][1]
            if dl > 5.0:
                ks.append((k, (dh - dl) / dl))
    kv = np.array([x[1] for x in ks])
    dyn = {"tilt_per_db_median": round(float(np.median(kv)), 3), "tilt_per_db_p25": round(float(np.percentile(kv, 25)), 3),
           "tilt_per_db_p75": round(float(np.percentile(kv, 75)), 3), "pairs": int(len(kv)),
           "level_lufs_median": {d: round(float(np.median([v["rms_db"] for v in M.values() if v["group"] == f"{d}/n"])), 1)
                                 for d in ("pp", "mf", "ff")},
           "note": "dB the partials from the third up gain beyond the first two, per dB of their level, pp/mf/ff "
                   "first takes of each key; level_lufs_median here is plain RMS dBFS of the steady part"}
    print("  accordion pressure -> colour:", dyn)

    # ring-down and musette from the FreePats Hohner (17 notes, key releases recorded)
    root = T._lib_root("freepats_accordion")
    rel, mus = [], []
    for p, key in T.hohner_files():
        m = load_sample(p).mean(axis=1).astype(np.float64)
        tr = T.two_reeds(m, midi_to_hz(key), 0.3, len(m) / SR - 0.05)
        if tr:
            mus.append((key, tr[1] - tr[0], tr[0], tr[2]))
        r = load_sample(root / "rel" / (p.stem + "_rel.flac")).mean(axis=1).astype(np.float64)
        t, e = D.env_db(r, 0.01, 0.001)
        ref = e[:20].max()
        a, b = np.nonzero(e < ref - 6)[0], np.nonzero(e < ref - 36)[0]
        if len(a) and len(b):
            rel.append((key, float(t[b[0]] - t[a[0]])))
    mk = np.array(mus)
    slope, icpt = np.polyfit(mk[:, 0] - 69.0, mk[:, 1], 1)
    rk = np.array(rel)
    rs, ri = np.polyfit(rk[:, 0] - 60.0, np.log(rk[:, 1]), 1)
    musette = {"a4": round(float(icpt), 2), "slope": round(float(slope), 4), "trim_db": -2.5,
               "measured": [[int(k), round(float(d), 1), round(float(lo), 1), round(float(w), 1)] for k, d, lo, w in mus],
               "median_cents": round(float(np.median(mk[:, 1])), 1), "low_reed_median_cents": round(float(np.median(mk[:, 2])), 1),
               "note": "FreePats Hohner: [key, cents between the two reeds, cents of the lower reed, level of the weaker dB]"}
    t60 = {str(k): round(float(np.clip(2.0 * np.exp(ri + rs * (k - 60.0)), 0.16, 0.60)), 3) for k in (28, 40, 52, 64, 76, 88, 100, 109)}
    print("  musette fit:", {k: musette[k] for k in ("a4", "slope", "median_cents", "low_reed_median_cents")}, " ring-down T60:", t60)

    cal["accordion"] = {"takes": takes, "main": main_map, "second": second_map, "smoothness": smooth, "dynamics": dyn,
                        "musette": musette, "release_t60": t60,
                        "release_measured_30db_s": [[int(k), round(v, 3)] for k, v in rel], "take_trim_db": {}}
    jobs = [(main_map[str(k)], k, {}) for k in keys] + [(second_map[str(k)], k, {}) for k in keys]
    tune_and_level(Accordion, cal, "accordion", jobs)

    # the EQ again, in closed loop: what the keyboard really renders is measured and the rest of the unevenness
    # taken out (the first EQ was laid out on the raw takes; flattening and the kernel's resolution leave a rest)
    def rendered_shapes(ids: list[str]) -> np.ndarray:
        inst = Accordion(calibration=cal, limiter=False)
        out = []
        for tid, k in zip(ids, keys):
            y = inst.render([NoteEvent(k, 0.0, 2.5, 96, params={"_take": tid})], seed=1)
            out.append(shape({"harm_db": T.harmonics(y.mean(axis=1).astype(np.float64), midi_to_hz(k), 1.0, 2.4)}))
        return np.array(out)

    def run_target(X: np.ndarray) -> np.ndarray:
        return uniform_filter1d(np.array([np.median(X[max(0, j - 3): j + 4], axis=0) for j in range(len(X))]), 3, axis=0, mode="nearest")

    ids_main, ids_second = [main_map[str(k)] for k in keys], [second_map[str(k)] for k in keys]
    R0 = rendered_shapes(ids_main)
    smooth["rendered_first_eq_median_db"] = round(float(np.median(steps(R0))), 2)
    smooth["rendered_first_eq_p90_db"] = round(float(np.percentile(steps(R0), 90)), 2)
    for rnd in range(2):
        R = rendered_shapes(ids_main)
        tgt = run_target(R)
        for ids, X in ((ids_main, R), (ids_second, rendered_shapes(ids_second))):
            for j, tid in enumerate(ids):
                pts = takes[tid]["eq"]
                for i in range(1, len(pts) - 1):
                    if i - 1 < KMAX and X[j][i - 1] > -55.0:
                        pts[i][1] = round(float(np.clip(pts[i][1] + np.clip(tgt[j][i - 1] - X[j][i - 1], -6.0, 6.0), -12.0, 12.0)), 2)
    R1 = rendered_shapes(ids_main)
    smooth["rendered_median_db"] = round(float(np.median(steps(R1))), 2)
    smooth["rendered_p90_db"] = round(float(np.percentile(steps(R1), 90)), 2)
    smooth["rendered_max_db"] = round(float(steps(R1).max()), 2)
    print("  rendered keyboard after the closed-loop EQ:", {k: v for k, v in smooth.items() if k.startswith("rendered")})
    tune_and_level(Accordion, cal, "accordion", jobs, passes=2)
    # the musette's level: two reeds must not be louder than one
    inst = Accordion(calibration=cal, limiter=False)
    d = []
    for k in range(40, 100, 5):
        a = lufs_momentary_max(inst.render([NoteEvent(k, 0.0, 2.0, 96)], seed=1))
        b = lufs_momentary_max(inst.render([NoteEvent(k, 0.0, 2.0, 96, params={"musette": True})], seed=1))
        d.append(b - a)
    cal["accordion"]["musette"]["trim_db"] = round(-2.5 - float(np.median(d)), 2)
    print(f"  musette on - off before the trim: median {np.median(d):+.2f} dB (range {min(d):+.2f} .. {max(d):+.2f})"
          f" -> trim {cal['accordion']['musette']['trim_db']} dB")


# ------------------------------------------------------------------------------------------ harmonica
def calibrate_harmonica(cal: dict) -> None:
    from reeds_harmonica import Harmonica
    M = measured("harmonica", groups=("super64/normal", "special20c/normal", "special20f/normal"))
    takes, models = {}, {"chromatic": {}, "diatonic": {}}
    for tid, v in M.items():
        if v["group"] == "super64/normal":
            takes[tid] = take_entry(v)
            models["chromatic"][str(v["key"])] = tid
    for g in ("special20f/normal", "special20c/normal"):       # the C harp wins where both hold a note
        for tid, v in M.items():
            if v["group"] == g:
                takes[tid] = take_entry(v)
                models["diatonic"][str(v["key"])] = tid
    used = {tid for mdl in models.values() for tid in mdl.values()}
    takes = {tid: t for tid, t in takes.items() if tid in used}        # the F instrument's C5, C6, C7 are not played
    for tid, t in takes.items():                                       # a whistle beside the tone is notched out
        if M[tid].get("whistles"):
            t["whistles"] = M[tid]["whistles"]
            t["notch"] = [[w[0], NOTCH_Q] for w in M[tid]["whistles"]]
            print(f"  {tid}: whistle {M[tid]['whistles']} (Hz, dB re the strongest partial) -> notched")
    rel = [(v["key"], v["release_30db_s"]) for tid, v in M.items() if tid in takes and v.get("release_30db_s")]
    rk = np.array(rel)
    rs, ri = np.polyfit(rk[:, 0] - 72.0, np.log(rk[:, 1]), 1)
    t60 = {str(k): round(float(np.clip(2.0 * np.exp(ri + rs * (k - 72.0)), 0.12, 0.5)), 3) for k in (48, 60, 72, 84, 98)}
    cal["harmonica"] = {"takes": takes, "models": models, "release_t60": t60,
                        "release_measured_30db_s": [[int(k), round(float(v), 3)] for k, v in sorted(rel)],
                        "take_trim_db": {}}
    jobs = [(tid, int(k), {"model": mdl}) for mdl in models for k, tid in sorted(models[mdl].items(), key=lambda kv: int(kv[0]))]
    tune_and_level(Harmonica, cal, "harmonica", jobs)
    grade_harmonica(cal, Harmonica, models)
    print("  harmonica ring-down T60:", t60, " keys:", {m: sorted(int(k) for k in models[m]) for m in models})


def band_ratio_db(y: np.ndarray, fc: float, t0: float = 0.6, t1: float = 1.9) -> float:
    """Level of the band above fc against the band below it, with the engine's own one-pole split (dB)."""
    m = y.mean(axis=1).astype(np.float64)[int(t0 * SR): int(t1 * SR)]
    lo = D.tilt(m, fc, np.ones(len(m)), np.zeros(len(m)))
    return float(10 * np.log10(np.mean((m - lo) ** 2) / (np.mean(lo ** 2) + 1e-30) + 1e-30))


def grade_harmonica(cal: dict, cls, models: dict) -> None:
    """Keys made from a neighbour get a colour between their two recorded neighbours: the high band of each such
    key is shelved until its level against the low band lies on the line between the recorded notes on either side
    (closed loop, four rounds, at most +-9 dB), then the key is levelled to -20 LUFS again. Recorded notes are not
    touched."""
    from reeds_harmonica import MODELS
    sec = cal["harmonica"]
    sec["key_shelf_db"], sec["key_trim_db"], sec["grading"] = {}, {}, {}

    def ratios(inst, mdl, keys):
        return {k: band_ratio_db(inst.render([NoteEvent(k, 0.0, 2.0, 96, params={"model": mdl, "vibrato": 0})], seed=1),
                                 inst.tilt_fc(k)) for k in keys}

    for mdl, (lo, hi) in MODELS.items():
        keys = list(range(lo, hi + 1))
        rec = sorted(int(k) for k in models[mdl])
        made = [k for k in keys if k not in rec]
        R0 = ratios(cls(calibration=cal, limiter=False, grade=False), mdl, keys)
        want = {k: float(np.interp(k, rec, [R0[r] for r in rec])) for k in keys}
        shelf = {str(k): 0.0 for k in made}
        sec["key_shelf_db"][mdl] = shelf
        sec["key_trim_db"][mdl] = {}
        R = R0
        for _ in range(4):       # the two bands overlap (a one-pole split), so one step does not land: iterate
            for k in made:
                shelf[str(k)] = round(float(np.clip(shelf[str(k)] + 1.5 * (want[k] - R[k]), -9.0, 9.0)), 2)
            R = ratios(cls(calibration=cal, limiter=False), mdl, keys)
        for _ in range(2):
            inst = cls(calibration=cal, limiter=False)
            for k in made:
                y = inst.render([NoteEvent(k, 0.0, 2.0, 96, params={"model": mdl})], seed=1)
                cur = sec["key_trim_db"][mdl].get(str(k), sec["take_trim_db"][inst.take_for(mdl, k)])
                sec["key_trim_db"][mdl][str(k)] = round(float(cur + (-20.0 - lufs_momentary_max(y))), 3)
        R = ratios(cls(calibration=cal, limiter=False), mdl, keys)
        before, after = np.abs(np.diff([R0[k] for k in keys])), np.abs(np.diff([R[k] for k in keys]))
        sec["grading"][mdl] = {"largest_step_before_db": round(float(before.max()), 2), "largest_step_after_db": round(float(after.max()), 2),
                               "worst_distance_from_the_line_db": round(float(max(abs(R[k] - want[k]) for k in keys)), 2),
                               "largest_shelf_db": round(float(max(abs(v) for v in shelf.values())), 2),
                               "note": "step = change of (band above 3 f0) - (band below) between neighbouring keys"}
        print(f"  {mdl} colour steps between neighbouring keys:", sec["grading"][mdl])


# ------------------------------------------------------------------------------------------ bagpipe
def calibrate_bagpipe(cal: dict) -> None:
    from reeds_bagpipe import Bagpipe
    M = measured("bagpipe")
    takes = {tid: take_entry(v) for tid, v in M.items()}
    by_key: dict[int, list[str]] = {}
    for tid, v in sorted(M.items(), key=lambda kv: (kv[1]["key"], kv[1]["rr"])):
        if v["group"] == "chanter":
            by_key.setdefault(v["key"], []).append(tid)
    have = sorted(by_key)
    chanter = {}
    for k in range(65, 82):
        src = k if k in by_key else {66: 67, 68: 67}.get(k, min(have, key=lambda h: (abs(h - k), h > k)))
        chanter[str(k)] = by_key[src]
    drones = {"low": next(t for t, v in M.items() if v["group"] == "drone" and v["key"] == 43),
              "high": next(t for t, v in M.items() if v["group"] == "drone" and v["key"] == 55)}
    # the chanter's own tuning: cents of every note against equal temperament at 440, and against its own G4
    own = {k: float(np.mean([M[t]["cents"] for t in by_key[k]])) for k in have}
    g = own[67]
    own_scale = {str(k): round(own[(k if k in own else {66: 67, 68: 67}.get(k, 79))] - g, 1) for k in range(65, 82)}
    for k in (66, 68, 80, 81):
        own_scale[str(k)] = 0.0 if k in (66, 68) else own_scale["79"]
    cal["bagpipe"] = {"takes": takes, "chanter": chanter, "drones": drones,
                      "recorded_cents_vs_440": {midi_to_name(k): [round(M[t]["cents"], 1) for t in by_key[k]] for k in have},
                      "drone_cents_vs_440": {"G2": round(M[drones["low"]]["cents"], 1), "G3": round(M[drones["high"]]["cents"], 1)},
                      "own_scale": own_scale, "take_trim_db": {}}
    jobs = [(tid, v["key"], {}) for tid, v in M.items() if v["group"] == "chanter"]
    tune_and_level(_Forced(Bagpipe, "sustain"), cal, "bagpipe", jobs)
    tune_and_level(_Forced(Bagpipe, "drone"), cal, "bagpipe", [(drones["low"], 43, {}), (drones["high"], 55, {})])
    # how loud the drones are against the chanter: the library's own balance (its SFZ plays the drone files 11 and
    # 3 dB down, the chanter files as they are), expressed in loudness. Nobody here has heard the instrument; the
    # person who recorded it set these.
    sfz = next(T._lib_root("freepats_bagpipe").glob("Bagpipe 2*.sfz")).read_text(encoding="utf-8", errors="replace")
    vol = {}
    for block in sfz.split("<group>"):
        v = re.search(r"volume=(-?[\d.]+)", block)
        f = re.search(r"sample=samples/(drone_\w+)\.flac", block)
        if v and f:
            vol[f.group(1)] = float(v.group(1))
    lv = {tid: lufs_momentary_max(load_sample(T.library(v["lib"]) / v["rel"])) for tid, v in M.items()}
    ch = float(np.median([lv[t] for t, v in M.items() if v["group"] == "chanter"]))
    cal["bagpipe"]["drone_balance_db"] = {w: round(lv[drones[w]] + vol[drones[w]] - ch, 1) for w in ("low", "high")}
    cal["bagpipe"]["drone_balance_source"] = {"sfz_volume_db": vol, "chanter_files_median_lufs": round(ch, 1),
                                              "drone_files_lufs": {w: round(lv[drones[w]], 1) for w in ("low", "high")}}
    print("  drone balance against the chanter (dB):", cal["bagpipe"]["drone_balance_db"])
    print("  chanter as recorded, cents vs 440:", cal["bagpipe"]["recorded_cents_vs_440"])
    print("  own scale against G4:", own_scale)


class _Forced:
    """Make tune_and_level play an articulation other than sustain (the bagpipe's drones)."""

    def __init__(self, cls, art):
        self.cls, self.art = cls, art

    def __call__(self, **kw):
        inst = self.cls(**kw)
        art = self.art
        orig = inst.render

        def render(notes, seed=0, strict=True):
            for e in notes:
                e.articulation = art
            return orig(notes, seed=seed, strict=strict)
        inst.render = render
        return inst


def dumps(obj, level: int = 0) -> str:
    """JSON with sorted keys, one key per line, and every list on ONE line (the file holds thousands of EQ and
    pitch-curve points)."""
    pad = " " * (level + 1)
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        rows = [f"{pad}{json.dumps(str(k))}: {dumps(obj[k], level + 1)}" for k in sorted(obj, key=str)]
        return "{" + chr(10) + ("," + chr(10)).join(rows) + chr(10) + " " * level + "}"
    return json.dumps(obj, separators=(", ", ": "), sort_keys=True)


def save(cal: dict) -> None:
    """Write calibration.json through a temporary file: a failed run never leaves it half written."""
    tmp = CAL.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(dumps(cal) + chr(10))
    json.loads(tmp.read_text(encoding="utf-8"))
    tmp.replace(CAL)


def main(which: list[str]) -> None:
    cal = json.loads(CAL.read_text(encoding="utf-8")) if CAL.exists() and CAL.stat().st_size > 2 else {}
    cal["version"] = VERSION
    for w in which:
        t0 = time.time()
        print(f"== {w}")
        {"accordion": calibrate_accordion, "harmonica": calibrate_harmonica, "bagpipe": calibrate_bagpipe}[w](cal)
        save(cal)
        print(f"   {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main(sys.argv[1:] or ["bagpipe", "harmonica", "accordion"])
