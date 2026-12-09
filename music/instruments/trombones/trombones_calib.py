"""Measure every trombone sample we use and write calibration.json (per-sample tuning, loudness, onset,
attack, loop points and inter-layer phase alignment). Run from the repo root:

    python music/instruments/trombones/trombones_calib.py

Sources (VSCO 2 CE, CC0):
  Brass/OldTrombone/Sustain  1950s Olds Super tenor; unreleased VSCO 2 test set: 5 dynamic layers, 24-bit,
                             "phase-locked" (pitch-flattened) sustains          -> set "osus"
  Brass/OldTrombone/Short    same horn, 3 layers x 4..7 round robins            -> set "oshort"
  Brass/Tenor Trombone/sus   VSCO 2 CE release tenor, 16-bit, 2..3 layers       -> set "tsus" (pedal register)
  Brass/Tenor Trombone/stac  4 layers x 2 round robins                          -> set "tstac" (pedal register)

File names are one octave LOW versus MIDI (VSCO convention, confirmed by TromboneSus.sfz:
"tenortbn_sus_F3" sits on key 65 = F4). Every pitch below is measured, not trusted.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402
from core.analysis import loudness_curve, measure_f0, spectral_centroid  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import hz_to_midi, midi_to_hz, name_to_midi  # noqa: E402

CAL_PATH = HERE / "calibration.json"
PREROLL = 0.006          # s kept before the measured onset
DRIFT_MAX = 20.0         # cents: short notes whose pitch moves more than this inside the note are excluded
SHORT_MIN_LEN = 0.45     # s: ... and shorts that end before the 0.6 s a listener (and the pitch test) integrates

# set key -> (folder relative to the library root, file-name regex: note, layer, rr, kind)
SETS = {
    "osus": ("Brass/OldTrombone/Sustain", r"Trombone_Sustain_([A-G]#?\d)_v(\d)_(\d)\.wav", "sustain"),
    "tsus": ("Brass/Tenor Trombone/sus", r"tenortbn_sus_([A-G]#?\d)_v(\d)_(\d)\.wav", "sustain"),
    "oshort": ("Brass/OldTrombone/Short", r"Trombone_Short_([A-G]#?\d)_v(\d)_(\d)\.wav", "short"),
    "tstac": ("Brass/Tenor Trombone/stac", r"tenortbn_stac_([A-G]#?\d)_v(\d)_rr?(\d)\.wav", "short"),
}


def env_db(m: np.ndarray, win: float) -> np.ndarray:
    w = int(win * SR)
    nf = len(m) // w
    e = np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    return 20 * np.log10(e)


def best_lag(a: np.ndarray, b: np.ndarray, ia: int, ib: int, n: int, max_lag: int) -> tuple[int, float]:
    """Lag l (samples) maximising corr(a[ia:ia+n], b[ib+l:ib+l+n])."""
    A = a[ia:ia + n]
    A = A / (np.sqrt(np.mean(A ** 2)) + 1e-20)
    best = (0, -2.0)
    for l in range(-max_lag, max_lag + 1):
        s = ib + l
        if s < 0 or s + n > len(b):
            continue
        B = b[s:s + n]
        c = float(np.mean(A * B) / (np.sqrt(np.mean(B ** 2)) + 1e-20))
        if c > best[1]:
            best = (l, c)
    return best


def measure_file(path: Path, nominal: int, kind: str) -> dict:
    x = load_sample(path).astype(np.float64)
    m = x.mean(axis=1)
    e5 = env_db(m, 0.005)
    pk = e5.max()
    on_i = int(np.argmax(e5 > pk - 40))
    onset = on_i * 0.005
    seg = e5[on_i: on_i + int(0.6 / 0.005)]
    attack = int(np.argmax(seg > seg.max() - 3)) * 0.005
    above = np.nonzero(e5 > pk - 50)[0]
    end = float((above[-1] + 1) * 0.005) if len(above) else len(m) / SR
    length = len(m) / SR
    row = {"nominal": nominal, "onset": round(onset, 4), "attack": round(attack, 4), "end": round(end, 3),
           "length": round(length, 3)}
    if kind == "short":
        # what a listener integrates (and the contract test measures): the note from 30 to 600 ms after
        # the playback start, energy weighted; plus the early/late halves to flag pitch drift (falls/scoops)
        st = max(0.0, onset - PREROLL)
        t0, t1 = st + 0.03, min(st + 0.6, len(m) / SR)
        fa = measure_f0(x, midi_to_hz(nominal), t0=st + 0.03, t1=st + 0.18, search_cents=110)
        fb = measure_f0(x, midi_to_hz(nominal), t0=st + 0.15, t1=min(st + 0.45, len(m) / SR), search_cents=110)
        row["drift_cents"] = round(float(fb["cents"] - fa["cents"]), 1)
    else:
        t0 = onset + 0.35
        t1 = min(end - 0.3, onset + 2.5)
        if t1 - t0 < 0.4:
            t0, t1 = onset + 0.15, max(onset + 0.6, end - 0.1)
    f = measure_f0(x, midi_to_hz(nominal), t0=t0, t1=t1, search_cents=110)
    root = hz_to_midi(f["hz"]) if np.isfinite(f["hz"]) else float(nominal)
    row["root"] = round(float(root), 4)
    row["cents_off"] = round(float((root - nominal) * 100), 2)
    # loudness: 90th percentile of momentary loudness over the first 2 s after onset (what a 2 s note shows)
    i0 = int(onset * SR)
    tt, lk = loudness_curve(x[i0: i0 + int(2.2 * SR)], 0.4, 0.05)
    row["loud"] = round(float(np.percentile(lk, 90)) if kind == "sustain" else float(lk.max()), 2)
    steady = x[int(t0 * SR): int(t1 * SR)]
    row["centroid_hz"] = round(spectral_centroid(steady), 1) if len(steady) > 4096 else None
    if kind == "sustain":
        # steady region and loop: from attack end + 0.25 s to where the 50 ms envelope leaves the plateau
        e50 = env_db(m, 0.05)
        a_t = onset + max(attack, 0.08) + 0.25
        ia = int(a_t / 0.05)
        plateau = np.median(e50[ia: max(ia + 2, int((end - 0.4) / 0.05))])
        k = ia
        last_ok = ia
        while k < len(e50):
            if e50[k] >= plateau - 3.0:
                last_ok = k
            elif e50[k] < plateau - 8.0:
                break
            k += 1
        sus_end = (last_ok + 1) * 0.05
        row["sus_end"] = round(float(sus_end), 3)
        period = SR / midi_to_hz(root)
        la = int(a_t * SR)
        lb_nom = int((sus_end - 0.12) * SR)
        if lb_nom - la < int(0.5 * SR):        # very short plateau: loop what there is
            lb_nom = la + int(0.5 * SR)
        xf = int(min(0.15, (lb_nom - la) / SR / 4) * SR)
        # loop junction: choose b near lb_nom so that x[b-xf:b] matches x[a-xf:a] best (phase-coherent seam)
        lag, c = best_lag(m, m, la - xf, lb_nom - xf, xf, int(period * 0.75) + 2)
        row["loop_a"] = la
        row["loop_b"] = lb_nom + lag
        row["loop_xf"] = xf
        row["loop_corr"] = round(c, 3)
        # level trend across the loop (dB/s, line fit on the 50 ms envelope): the loop copies are
        # de-trended so a long note does not repeat the recording's slow diminuendo as a sawtooth
        e_a, e_b = int(la / SR / 0.05), int((lb_nom + lag) / SR / 0.05)
        if e_b - e_a >= 6:
            tt = np.arange(e_a, e_b) * 0.05
            row["loop_trend_db_s"] = round(float(np.polyfit(tt, e50[e_a:e_b], 1)[0]), 3)
        else:
            row["loop_trend_db_s"] = 0.0
    return row


def scan() -> dict:
    lib = library("vsco2ce")
    out: dict = {}
    for key, (folder, rx, kind) in SETS.items():
        rows = []
        for p in sorted((lib / folder).glob("*.wav")):
            mm = re.fullmatch(rx, p.name)
            if not mm:
                print("skip", p.name)
                continue
            nominal = name_to_midi(mm.group(1)) + 12      # names are one octave low
            r = {"file": f"{folder}/{p.name}", "layer_idx": int(mm.group(2)), "rr": int(mm.group(3))}
            r.update(measure_file(p, nominal, kind))
            rows.append(r)
        out[key] = rows
        print(f"{key}: {len(rows)} samples")
    # inter-layer phase alignment for the sustains (so layer crossfades add coherently instead of combing):
    # every sample of one (set, note) is aligned to the reference layer at 1.0 s after its onset
    for key in ("osus", "tsus"):
        groups: dict = {}
        for r in out[key]:
            groups.setdefault(r["nominal"], []).append(r)
        for nominal, rows in groups.items():
            ref = sorted(rows, key=lambda r: (abs(r["layer_idx"] - 3), r["rr"]))[0]
            xr = _lp_mono(lib / ref["file"])
            period = SR / midi_to_hz(ref["root"])
            for r in rows:
                start = max(0.0, r["onset"] - PREROLL)
                if r is ref:
                    r["start"] = round(start, 6)
                    r["align_corr"] = 1.0
                    continue
                xo = _lp_mono(lib / r["file"])
                ref_start = max(0.0, ref["onset"] - PREROLL)
                ia = int((ref_start + 1.0) * SR)
                ib = int((start + 1.0) * SR)
                lag, c = best_lag(xr, xo, ia, ib, int(0.12 * SR), int(period / 2) + 1)
                s = start + lag / SR
                if s < 0:
                    s += period / SR
                r["start"] = round(s, 6)
                r["align_corr"] = round(c, 3)
    for key in ("oshort", "tstac"):
        for r in out[key]:
            r["start"] = round(max(0.0, r["onset"] - PREROLL), 6)
        # short notes whose pitch falls/scoops by more than DRIFT_MAX inside the note are excluded, as long
        # as at least two round robins of that (note, layer) remain; otherwise the two steadiest are kept
        groups: dict = {}
        for r in out[key]:
            groups.setdefault((r["nominal"], r["layer_idx"]), []).append(r)
        for g in groups.values():
            g.sort(key=lambda r: (r["length"] - r["start"] < SHORT_MIN_LEN, abs(r["drift_cents"])))
            keep = [r for r in g if abs(r["drift_cents"]) <= DRIFT_MAX and r["length"] - r["start"] >= SHORT_MIN_LEN]
            if len(keep) < 2:          # keep the two steadiest, but never one that slides > 40 cents
                keep = [g[0]] + [r for r in g[1:2] if abs(r["drift_cents"]) <= 40.0]
            for r in g:
                if r not in keep:
                    r["exclude"] = True
        n_ex = sum(1 for r in out[key] if r.get("exclude"))
        print(f"{key}: excluded {n_ex} of {len(out[key])} (pitch drift > {DRIFT_MAX} cents or shorter than {SHORT_MIN_LEN} s)")
    return out


def _lp_mono(path: Path) -> np.ndarray:
    x = load_sample(path).astype(np.float64).mean(axis=1)
    sos = signal.butter(4, 2500, "low", fs=SR, output="sos")
    return signal.sosfiltfilt(sos, x)


BANDS_FIT = [(3000, 5000), (5000, 8000)]


def band_rel_db(m: np.ndarray, bands) -> np.ndarray:
    f, P = signal.welch(m, SR, nperseg=8192)
    tot = P.sum() + 1e-30
    return np.array([10 * np.log10(P[(f >= a) & (f < b)].sum() / tot + 1e-30) for a, b in bands])


def _instrument():
    sys.path.insert(0, str(HERE.parents[1]))
    from core.registry import _load_folder
    mod = _load_folder("trombones")
    return mod


ENV_FMAX = 12000.0      # harmonic envelopes are measured up to here


def measure_envelopes(cal: dict) -> dict:
    """Harmonic envelope of every recording's steady part (sustains: 0.3..1.8 s after onset; shorts:
    20..300 ms): level of harmonic k (k = 1.. up to 12 kHz) in dB re the segment's total power - a shape,
    not a level - averaged over round robins: env[set][nominal][layer] = [dB for k = 1..K]. Harmonic
    numbers make it pitch-independent (a note transposed from this root keeps its harmonic levels); the
    instrument interpolates between neighbouring layers with it (velocity -> timbre without seams)."""
    lib = library("vsco2ce")
    out: dict = {}
    for key in ("osus", "tsus", "oshort", "tstac"):
        acc: dict = {}
        for r in cal[key]:
            if r.get("exclude"):
                continue
            x = load_sample(lib / r["file"]).astype(np.float64).mean(axis=1)
            if key in ("osus", "tsus"):
                a, b = r["onset"] + 0.3, min(r["onset"] + 1.8, r.get("sus_end", r["end"]))
            else:
                a, b = r["start"] + 0.02, r["start"] + 0.30
            seg = x[int(a * SR): int(b * SR)]
            n = len(seg)
            S = np.abs(np.fft.rfft(seg * np.hanning(n), 4 * n)) ** 2
            f = np.fft.rfftfreq(4 * n, 1 / SR)
            tot = S.sum() + 1e-30
            f0 = midi_to_hz(r["root"])
            K = int(ENV_FMAX // f0)
            row = []
            for k in range(1, K + 1):
                sel = (f > k * f0 * 0.985) & (f < k * f0 * 1.015)
                row.append(10 * np.log10(S[sel].sum() / tot + 1e-12))
            acc.setdefault(str(r["nominal"]), {}).setdefault(str(r["layer_idx"]), []).append(row)
        out[key] = {}
        for nm, dd in acc.items():
            out[key][nm] = {}
            for l, rows in dd.items():
                K = min(len(rr) for rr in rows)
                out[key][nm][l] = [round(float(v), 1) for v in np.mean([rr[:K] for rr in rows], axis=0)]
    return {"kind": "harmonic", "fmax_hz": ENV_FMAX, "sets": out}


FF_SUSTAIN_OFFSET_DB = -3.0   # a short note's body still carries attack brightness: sustained ff sits ~3 dB lower


def fit_steep(cal: dict) -> dict:
    """Per-register ff brightness: at vel 127 (after the steepener) the sustained note's 3-8 kHz share must
    match the same horn's real ff short notes (OldTrombone/Short v3, body 60..400 ms after onset, mean of
    the round robins) minus FF_SUSTAIN_OFFSET_DB. Solved for the 2.5..9 kHz band gain by bisection."""
    from core.events import NoteEvent
    mod = _instrument()
    mod.CAL.clear(); mod.CAL.update(cal)
    inst = mod.Trombones()
    lib = library("vsco2ce")
    roots = sorted({r["nominal"] for r in cal["oshort"]})
    out, report, kap_out = {}, {}, {}
    for root in roots:
        rows = [r for r in cal["oshort"] if r["nominal"] == root and r["layer_idx"] == 3]
        tg = np.mean([band_rel_db(load_sample(lib / r["file"]).astype(np.float64).mean(axis=1)
                                  [int((r["start"] + 0.06) * SR): int((r["start"] + 0.40) * SR)], BANDS_FIT) for r in rows], axis=0)
        tg = tg + FF_SUSTAIN_OFFSET_DB

        def err(k, g):
            inst._steep_override = (k, g)
            y = inst.render([NoteEvent(root, 0.0, 2.0, 127, "sustain", params={"player": 0})], seed=9)
            return float(np.mean(band_rel_db(y.mean(axis=1)[int(0.3 * SR): int(1.8 * SR)], BANDS_FIT) - tg))

        def bisect(f, lo, hi, it=10):
            for _ in range(it):
                mid = 0.5 * (lo + hi)
                if f(mid) < 0:
                    lo = mid
                else:
                    hi = mid
            return 0.5 * (lo + hi)
        kmax, gmax = mod.STEEP_KAPPA_MAX, mod.BRASS_DB_MAX
        e_none, e_full = err(0.0, 0.0), err(kmax, 0.0)
        if e_none >= 0:                      # the recording alone is already as bright as the target
            k, g = 0.0, 0.0
        elif e_full >= 0:                    # steepening alone reaches it: find the kappa
            k, g = bisect(lambda v: err(v, 0.0), 0.0, kmax), 0.0
        else:                                # full steepening plus some 2.5..9 kHz gain
            k = kmax
            g = gmax if err(kmax, gmax) <= 0 else bisect(lambda v: err(kmax, v), 0.0, gmax)
        e_fit = err(k, g)
        kap_out[str(root)] = round(k, 3)
        out[str(root)] = round(g, 2)
        report[str(root)] = {"target_3_5k_5_8k_db": [round(float(v), 1) for v in tg], "err_unprocessed_db": round(e_none, 1),
                             "err_full_steepening_db": round(e_full, 1), "err_fitted_db": round(e_fit, 1)}
        print(f"brass root {root}: target {tg.round(1)}  err raw {e_none:+.1f}, full steep {e_full:+.1f} -> kappa {k:.2f} band {g:.1f} dB (residual {e_fit:+.1f})")
        inst._steep_override = None
    ks = sorted(out, key=float)

    def smooth(d):
        v = np.array([d[k] for k in ks])
        return np.convolve(np.pad(v, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
    return {"kappa_by_root": {k: round(float(x), 3) for k, x in zip(ks, smooth(kap_out))},
            "brass_db_by_root": {k: round(float(x), 2) for k, x in zip(ks, smooth(out))},
            "raw_kappa": kap_out, "raw_db": out, "fit": report,
            "target_bands": [list(b) for b in BANDS_FIT], "ff_sustain_offset_db": FF_SUSTAIN_OFFSET_DB}


def fit_levels(cal: dict) -> dict:
    """Articulation trims (median over the range at vel 96 -> target LUFS M-max) and a smoothed per-pitch
    correction so that every note of the range lands on the same loudness at the same velocity."""
    from core.analysis import lufs_momentary_max
    from core.events import NoteEvent
    mod = _instrument()
    cal = dict(cal); cal["levels"] = {}
    mod.CAL.clear(); mod.CAL.update(cal)
    inst = mod.Trombones()
    targets = {"sustain": -20.0, "marcato": -20.0, "staccato": -20.5}
    pitch_gain = {}
    for fam, art in (("sustain", "sustain"), ("staccato", "staccato")):
        lo, hi = inst.ranges[art]
        vals = {}
        for p in range(lo, hi + 1):
            y = inst.render([NoteEvent(p, 0.0, 2.0, 96, art, params={"player": 0})], seed=2)
            vals[p] = lufs_momentary_max(y)
        ps = sorted(vals)
        v = np.array([vals[p] for p in ps])
        dev = v - np.median(v)
        sm = np.convolve(np.pad(dev, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
        pitch_gain[fam] = {str(p): round(float(np.clip(-x, -4, 4)), 2) for p, x in zip(ps, sm)}
        print(f"{fam}: raw spread {v.max() - v.min():.2f} dB (min {ps[int(np.argmin(v))]} max {ps[int(np.argmax(v))]})")
    cal["levels"] = {"pitch_gain_db": pitch_gain, "art_gain_db": {}}
    mod.CAL.clear(); mod.CAL.update(cal)
    inst = mod.Trombones()
    art_gain = {}
    for art, target in targets.items():
        lo, hi = inst.ranges[art]
        vals = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, art, params={"player": 0})], seed=2))
                for p in range(lo, hi + 1, 3)]
        art_gain[art] = round(target - float(np.median(vals)), 2)
        print(f"{art}: median {np.median(vals):.2f} LUFS -> trim {art_gain[art]:+.2f} dB")
    return {"pitch_gain_db": pitch_gain, "art_gain_db": art_gain,
            "targets_lufs_mmax_vel96": targets}


def save(cal: dict) -> None:
    CAL_PATH.write_text(json.dumps(cal, indent=0), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    stages = sys.argv[1:] or ["samples", "steep", "levels"]
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8")) if CAL_PATH.exists() else {}
    if "samples" in stages:
        data = scan()
        cal.update({"_doc": "per-sample measurements written by trombones_calib.py; roots are measured MIDI "
                            "pitches, loud = LUFS (90th pct momentary over 2 s; shorts: max), start/onset/attack "
                            "in s, loop_a/loop_b/loop_xf in samples at 48 kHz; steep = fitted ff brightener "
                            "scale per root; levels = articulation and per-pitch trims", **data})
        cal.pop("steep", None); cal.pop("levels", None)
        save(cal)
        for key in ("osus", "tsus"):
            lc = [r["loop_corr"] for r in data[key]]
            ac = [r["align_corr"] for r in data[key]]
            print(key, "loop corr min %.2f median %.2f; align corr min %.2f median %.2f" % (min(lc), np.median(lc), min(ac), np.median(ac)))
    if "samples" in stages or "env" in stages:
        cal["env"] = measure_envelopes(cal)
        save(cal)
    if "steep" in stages:
        cal.pop("levels", None)
        cal["steep"] = fit_steep(cal)
        save(cal)
    if "levels" in stages:
        cal["levels"] = fit_levels(cal)
        save(cal)
    print("wrote", CAL_PATH)
