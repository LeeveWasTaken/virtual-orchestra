"""Measure the recordings and write calibration.json (committed; the instruments read it).

    python music/instruments/ukulele_banjo/ukulele_banjo_calibrate.py            # everything (about 2 min)
    python music/instruments/ukulele_banjo/ukulele_banjo_calibrate.py takes      # one step: takes | force | level

  takes   every file of both libraries (the excluded ones too, with the reason): pitch, stiffness, pitch drift,
          energy off the partials, length, decay, peak, loudness. The pitch a take is PLAYED at (`root`) is the
          midpoint of the two readings the contract's test takes (0.12 s .. end and 0.03 .. 0.6 s).
          `gain_db` brings every take to the same loudness: half attack (first 120 ms), half loudest 400 ms.
  force   how recorded plucked strings change with force, measured on the two plucked instruments of VCSL that
          were recorded at three dynamics: the Strumstick (a small fretted folk instrument, finger) and the Dan
          Tranh (a zither, picks). Per note and pair of layers: the level difference and the difference of every
          partial. Fitted: a spectral tilt (flat up to pivot x f0, then tau dB per octave for every dB of level
          difference, over `octaves` octaves). No sample of either instrument is played: only these three
          numbers per way of plucking.
  level   the one gain per instrument that puts velocity 96 on the reference level, per-pitch trims, and the
          gain of the ukulele's chuck and tap.
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.analysis import _kweight, lufs_momentary_max, measure_f0
from core.events import NoteEvent
from core.paths import library
from core.samples import load_sample
from core.theory import midi_to_hz

import ukulele_banjo_takes as T
from ukulele_banjo_common import save_calibration_section, tilt_db

REF = {"ukulele": -20.0, "banjo": -21.5}      # momentary-max loudness of velocity 96 (median over the range)
PERC_PEAK_DB = -8.0
STAC_DB = -5.0                                # a damped stroke against a ringing one, same velocity


# ------------------------------------------------------------------------------------------ takes
def _two_windows(inst, key: str, pitch: int, art: str = "sustain") -> tuple:
    """The contract's two pitch readings of one take played at `pitch` (cents): held-note window, plucked window."""
    y = inst.render([NoteEvent(pitch, 0.0, 2.0, 96, art, params={"_take": key})], seed=1)
    long_w = measure_f0(y, midi_to_hz(pitch), t0=0.12, t1=min(2.0, len(y) / SR))
    short_w = measure_f0(y, midi_to_hz(pitch), t0=0.03, t1=min(0.6, len(y) / SR))
    return long_w["cents"], short_w["cents"], long_w["method"], short_w["method"]


def step_takes() -> None:
    res = T.measure_all()
    for key, d in res.items():
        if d.get("perc"):
            d["gain_db"] = round(PERC_PEAK_DB - d["peak_db"], 2)
            continue
        long_w, short_w = d.pop("root_test"), d.pop("root_short")
        d["root_partials"] = d["root"]
        d["windows_apart_cents"] = round(100 * (long_w - short_w), 1)      # on the take itself
        d["gain_db"] = round(-(0.5 * d["lufs_attack"] + 0.5 * d["lufs_mmax"]), 2)
    save_calibration_section("takes", res)
    # the pitch a take is PLAYED at: put the midpoint of the two readings of the rendered note on the note
    import instrument as ub
    for rnd in range(3):
        worst = {}
        for inst_id in ("ukulele", "banjo"):
            inst = ub.INSTRUMENTS[inst_id](humanize=False, limiter=False)
            for z in inst.zones:
                p0 = int(np.clip(round(z.root), *inst.ranges["sustain"]))
                lw, sw, ml, ms = _two_windows(inst, z.key, p0)
                d = res[z.key]
                worst[inst_id] = max(worst.get(inst_id, 0.0), abs(lw), abs(sw))
                if rnd < 2:
                    d["root"] = round(d["root"] + 0.5 * (lw + sw) / 100.0, 4)
                d["windows_apart_cents"] = round(lw - sw, 1)
                d["f0_method"] = ml if ml == ms else f"{ml}/{ms}"
        save_calibration_section("takes", res)
        print(f"   roots, pass {rnd + 1}: worst reading {', '.join(f'{k} {v:.1f} cents' for k, v in worst.items())}")
    # the damped stroke lets you hear only the first tenth of a second of a take: its own tuning correction
    for d in res.values():
        d.pop("stac_cents", None)
    save_calibration_section("takes", res)
    for rnd in range(3):
        worst = {}
        for inst_id in ("ukulele", "banjo"):
            inst = ub.INSTRUMENTS[inst_id](humanize=False, limiter=False)
            for z in inst.zones:
                p0 = int(np.clip(round(z.root), *inst.ranges["staccato"]))
                y = inst.render([NoteEvent(p0, 0.0, 2.0, 96, "staccato", params={"_take": z.key})], seed=1)
                c = measure_f0(y, midi_to_hz(p0), t0=0.03, t1=0.6)["cents"]
                worst[inst_id] = max(worst.get(inst_id, 0.0), abs(c))
                if rnd < 2:
                    res[z.key]["stac_cents"] = round(float(np.clip(res[z.key].get("stac_cents", 0.0) + c, -40.0, 40.0)), 1)
        save_calibration_section("takes", res)
        print(f"   staccato tuning, pass {rnd + 1}: worst reading {', '.join(f'{k} {v:.1f} cents' for k, v in worst.items())}")
    for inst in ("ukulele", "banjo"):
        rows = [(k, d) for k, d in res.items() if k.startswith(inst) and not d.get("perc")]
        used = [d for _, d in rows if "excluded" not in d]
        dev = np.array([100 * (d["root"] - d["nominal"]) for _, d in rows])
        print(f"{inst}: {len(rows)} pitched files, {len(used)} used; pitch vs file name {dev.min():+.1f} .. {dev.max():+.1f} cents "
              f"(median {np.median(dev):+.1f}); notes {sorted({d['nominal'] for d in used})}")
        for k, d in rows:
            if "excluded" in d:
                print(f"   left out {k}: {d['excluded']}")
            elif abs(d["windows_apart_cents"]) > 5.0:
                print(f"   !! {k}: the two windows read {d['windows_apart_cents']:+.1f} cents apart ({d['f0_method']})")


# ------------------------------------------------------------------------------------------ force
def _coarse_f0(m: np.ndarray, on: int, lo: float = 60.0, hi: float = 1400.0) -> float:
    seg = m[on + int(0.03 * SR): on + int(0.33 * SR)].astype(np.float64)
    seg = (seg - seg.mean()) * np.hanning(len(seg))
    n = 1 << int(np.ceil(np.log2(2 * len(seg))))
    ac = np.fft.irfft(np.abs(np.fft.rfft(seg, n)) ** 2)[: len(seg)]
    tl, th = int(SR / hi), int(SR / lo)
    cand = ac[tl:th] / (ac[0] + 1e-30)
    pk, _ = signal.find_peaks(cand)
    if len(pk) == 0:
        return float("nan")
    first = pk[np.nonzero(cand[pk] >= 0.85 * cand[pk].max())[0][0]]
    return SR / (first + tl)


def _partials(m: np.ndarray, on: int, f0: float, B: float, seconds: float = 0.3, kmax: int = 40) -> tuple:
    """(levels dB of partials 1..K over the first `seconds`, True where the partial stands 10 dB out of the
    spectrum halfway to its neighbours)."""
    seg = m[on: on + int(seconds * SR)].astype(np.float64)
    seg = seg * np.hanning(len(seg))
    nfft = 1 << 17
    S = np.abs(np.fft.rfft(seg, nfft))
    df = SR / nfft
    lv, ok = [], []
    for k in range(1, kmax + 1):
        f = k * f0 * np.sqrt(1 + B * k * k)
        if f > 12000.0 or f > 0.45 * SR:
            break
        i0, i1 = int((f - 0.2 * f0) / df), int((f + 0.2 * f0) / df) + 1
        peak = float(np.max(S[i0:i1]))
        g0, g1 = int((f + 0.4 * f0) / df), int((f + 0.6 * f0) / df) + 1
        h0, h1 = int(max(f - 0.6 * f0, 20.0) / df), int(max(f - 0.4 * f0, 25.0) / df) + 1
        gap = float(np.median(np.concatenate([S[g0:g1], S[h0:h1]])))
        lv.append(20 * np.log10(peak + 1e-12))
        ok.append(peak > 3.16 * gap)
    return np.array(lv), np.array(ok)


def _klufs(x: np.ndarray, on: int, seconds: float = 0.4) -> float:
    seg = _kweight(np.asarray(x[on: on + int(seconds * SR)], dtype=np.float64))
    return float(-0.691 + 10 * np.log10(np.sum(seg ** 2) / (seconds * SR) + 1e-20))


def _layer_sets() -> dict:
    root = library("vcsl") / "Chordophones"
    return {
        "finger": ("VCSL Strumstick (finger): vl1 / vl2 / vl3",
                   root / "Composite Chordophones" / "Strumstick" / "Finger", r"_([A-G]#?\d)_(vl\d)_rr\d", ["vl1", "vl2", "vl3"]),
        "pick": ("VCSL Dan Tranh (picks): mf / f / ff",
                 root / "Zithers" / "Dan Tranh" / "Normal", r"^([A-Ga-g]#?\d)_(mf|f|ff)_\d", ["mf", "f", "ff"]),
    }


def force_pairs(kind: str) -> list[dict]:
    """Every (softer, louder) pair of layers of every note: level difference (dB) and partial differences."""
    _, folder, pat, layers = _layer_sets()[kind]
    notes: dict = {}
    for f in sorted(folder.glob("*.wav")):
        mt = re.search(pat, f.name)
        if mt:
            notes.setdefault(mt.group(1).upper(), {})[mt.group(2)] = f
    pairs = []
    for name, ls in sorted(notes.items()):
        got = []
        for L in layers:
            if L not in ls:
                continue
            x = np.asarray(load_sample(str(ls[L])), dtype=np.float64)
            m = x.mean(axis=1)
            got.append((L, x, m, T.find_onset(m)))
        if len(got) < 2:
            continue
        _, xl, ml, onl = got[-1]
        cf = _coarse_f0(ml, onl)
        if not np.isfinite(cf):
            continue
        s = T.series_f0(ml, cf, onl / SR + 0.03, onl / SR + 0.45, span=50)
        f0, B = s["hz"], s["B"]
        meas = [(L, _klufs(x, on), *_partials(m, on, f0, B)) for (L, x, m, on) in got]
        for a in range(len(meas)):
            for b in range(a + 1, len(meas)):
                la, lb = meas[a], meas[b]
                n = min(len(la[2]), len(lb[2]))
                ok = la[3][:n] & lb[3][:n] & (lb[2][:n] > lb[2][:n].max() - 45.0)
                if ok.sum() < 4 or lb[1] - la[1] < 2.0:
                    continue
                pairs.append({"note": name, "f0": f0, "soft": la[0], "loud": lb[0], "dL": lb[1] - la[1],
                              "k": np.arange(1, n + 1)[ok], "d": (la[2][:n] - lb[2][:n])[ok]})
    return pairs


def fit_force(pairs: list[dict]) -> dict:
    """Grid search: tau (dB per octave per dB of level), pivot and octaves minimising the Huber cost of
    (partial difference - tilt - offset per pair)."""
    best = None
    for pivot in (1.0, 1.4, 2.0):
        for octs in (2.0, 3.0, 4.0, 5.0, 6.0):
            for tau in np.arange(0.0, 0.81, 0.02):
                cost, n = 0.0, 0
                for p in pairs:
                    res = p["d"] - tilt_db(p["k"] * p["f0"], p["f0"], -tau * p["dL"], pivot, octs)
                    res = res - np.median(res)
                    a = np.abs(res)
                    cost += float(np.sum(np.where(a < 6.0, 0.5 * a * a, 6.0 * (a - 3.0))))
                    n += len(res)
                if best is None or cost / n < best[0]:
                    best = (cost / n, pivot, octs, float(tau))
    _, pivot, octs, tau = best
    res_all, flat_all = [], []
    for p in pairs:
        res = p["d"] - tilt_db(p["k"] * p["f0"], p["f0"], -tau * p["dL"], pivot, octs)
        res_all.append(res - np.median(res))
        flat_all.append(p["d"] - np.median(p["d"]))
    # what the data says, in bands of the partial number: dB lost per dB of level, relative to partials 1-2
    bands = [(1, 2), (3, 4), (5, 8), (9, 16), (17, 40)]
    table = {}
    for a, b in bands:
        v = []
        for p in pairs:
            ref = p["d"][(p["k"] >= 1) & (p["k"] <= 2)]
            sel = p["d"][(p["k"] >= a) & (p["k"] <= b)]
            if len(ref) and len(sel):
                v.append((float(np.mean(sel)) - float(np.mean(ref))) / p["dL"])
        table[f"{a}-{b}"] = {"measured": round(float(np.median(v)), 3) if v else None, "n": len(v)}
    for a, b in bands:
        kk = np.arange(a, b + 1, dtype=float)
        ref = np.mean(tilt_db(np.array([1.0, 2.0]) * 200.0, 200.0, -tau * 10.0, pivot, octs))
        table[f"{a}-{b}"]["filter"] = round(float(np.mean(tilt_db(kk * 200.0, 200.0, -tau * 10.0, pivot, octs)) - ref) / 10.0, 3)
    return {"tau": round(tau, 3), "pivot": pivot, "octaves": octs, "pairs": len(pairs),
            "level_difference_db": {"median": round(float(np.median([p["dL"] for p in pairs])), 1),
                                    "max": round(float(np.max([p["dL"] for p in pairs])), 1)},
            "residual_rms_db": round(float(np.sqrt(np.mean(np.concatenate(res_all) ** 2))), 2),
            "rms_without_filter_db": round(float(np.sqrt(np.mean(np.concatenate(flat_all) ** 2))), 2),
            "db_per_db_of_level_by_partial": table}


def step_force() -> None:
    out = {}
    for kind, (title, *_rest) in _layer_sets().items():
        pairs = force_pairs(kind)
        fit = fit_force(pairs)
        fit["measured_on"] = title
        out[kind] = fit
        print(f"force {kind}: {title}: {fit['pairs']} pairs (level differences: median {fit['level_difference_db']['median']} dB), "
              f"tilt {fit['tau']} dB/octave per dB from {fit['pivot']} x f0 over {fit['octaves']} octaves "
              f"(rms {fit['rms_without_filter_db']} -> {fit['residual_rms_db']} dB)")
        for k, v in fit["db_per_db_of_level_by_partial"].items():
            print(f"    partials {k:6s} measured {v['measured']}  filter {v['filter']}  (n {v['n']})")
    save_calibration_section("force", out)


# ------------------------------------------------------------------------------------------ level
def step_level() -> None:
    import instrument as ub
    save_calibration_section("level", {})
    save_calibration_section("trims", {})
    level, trims = {}, {}
    for inst_id in ("ukulele", "banjo"):
        inst = ub.INSTRUMENTS[inst_id](humanize=False, limiter=False)
        lo, hi = (int(v) for v in inst.ranges["sustain"])
        base = inst.global_db
        per, stac = {}, {}
        for p in range(lo, hi + 1):
            for art, tab in (("sustain", per), ("staccato", stac)):
                v = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, art, params={"_take": z.key})]))
                     for z in inst.pool(p)]
                tab[p] = float(np.mean(v))
        arr = np.array([per[p] for p in sorted(per)])
        med = float(np.median(arr))
        g = base + REF[inst_id] - med
        # the damped stroke: STAC_DB under a ringing note of the same velocity, at every pitch
        tr = {p: float(np.clip((REF[inst_id] + STAC_DB) - (stac[p] + REF[inst_id] - med), -8.0, 12.0)) for p in stac}
        trims[inst_id] = {"staccato": {str(p): round(t, 2) for p, t in sorted(tr.items())}}
        level[inst_id] = {"global_db": round(g, 2), "reference_lufs": REF[inst_id], "staccato_db": STAC_DB,
                          "sustain_spread_db": round(float(arr.max() - arr.min()), 2)}
        print(f"level {inst_id}: global {g:+.2f} dB; vel-96 loudness by pitch {arr.min() - med:+.1f} .. {arr.max() - med:+.1f} dB around "
              f"the median; staccato trims {min(tr.values()):+.1f} .. {max(tr.values()):+.1f} dB")
    save_calibration_section("level", level)
    save_calibration_section("trims", trims)


def main(steps) -> None:
    t0 = time.time()
    for s in steps:
        {"takes": step_takes, "force": step_force, "level": step_level}[s]()
    print(f"calibration written ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main(sys.argv[1:] or ["takes", "force", "level"])
