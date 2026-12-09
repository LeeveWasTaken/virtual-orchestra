"""Measure every harp sample and write calibration.json (run from the repo root):

    python music/instruments/harp/harp_calib.py

Per zone: trim/onset (`lead`), end + fade, rumble high-pass, mono-compatibility all-pass, measured sounding
pitch (core.analysis.measure_f0 on the preprocessed sample, same window as the test: 0.12..2.0 s after the
onset) and a gain that brings every zone to the same momentary-max loudness. Also records the raw tuning,
mono-sum loss before/after the fix and the L/R balance, for the README.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from core import SR
from core.analysis import loudness_curve, lufs_momentary_max, measure_f0
from core.dsp import pan_stereo
from core.resample import resample
from core.samples import load_sample
from core.theory import midi_to_hz

from harp_zones import (CALIB_PATH, SERVE, ZONE_FILES, centring_gains, find_end, find_onset, fundamental_phase,
                        nominal_midi, preprocess, zone_path)

ZONE_LUFS = -14.0          # every zone is normalised to this loudness (before the dynamic curve)
# Zone loudness = ALPHA * LUFS(400 ms window max) + (1 - ALPHA) * (100 ms window max, - ATTACK_OFFSET).
# 400 ms is the contract's metric (sustained notes); 100 ms is what a fast run or a repeated note is heard by.
# Takes of the same string differ by up to 3 dB in attack energy at equal 400 ms loudness (f plucks are
# peakier), so a blend keeps round robins and runs even without breaking the contract metric.
ALPHA = float(__import__("os").environ.get("HARP_ALPHA", "0.25"))
ATTACK_OFFSET = 4.0
PHASE_FIX_DEG = 100.0
MIN_GAIN = 0.5
PLR_MAX = 12.5             # peak-to-loudness ratio above which a take's peaks are limited


def mono_loss_db(x: np.ndarray, t0: int, t1: int) -> float:
    s = x[t0:t1].astype(np.float64)
    e_lr = np.mean(s[:, 0] ** 2 + s[:, 1] ** 2) / 2
    e_mid = np.mean((0.5 * (s[:, 0] + s[:, 1])) ** 2)
    return float(10 * np.log10(e_mid / e_lr + 1e-20))


def narrowed_loss_db(x: np.ndarray) -> float:
    """Momentary-max loudness after the mixer's placement of the harp (CONTRACT 6: pan -0.65, width 0.5)
    minus the stereo momentary-max loudness. 0 = perfectly mono-compatible."""
    return lufs_momentary_max(pan_stereo(x, -0.65, 0.5)) - lufs_momentary_max(x)


SPLICE_DROP_DB = 20.0       # splice where the soft take has decayed this much below its peak
SPLICE_XFADE = 0.5


def compute_splices(zones: dict) -> None:
    """For each mf/p take that rings clearly shorter than its f sibling (same string), find where to hand
    over to the sibling's tail: retune ratio, phase-aligning read position and level match."""
    from harp_zones import HarpZone, LAYER_POS, splice_tail
    def prepped(zid, fade=True):
        c = zones[zid]
        lib, fname = c["file"].split(":")
        return preprocess(load_sample(zone_path(lib, fname)), c["trim"], c["end"], c["fade"] if fade else 0, c["hp_hz"],
                          c["ap_hz"], c["rdelay"], c["gl"], c["gr"], c["peak_thr"])
    for zid, c in zones.items():
        c.pop("splice", None)
        if c["layer"] == "f":
            continue
        sibs = [k for k, v in zones.items() if v["layer"] == "f" and v["nominal"] == c["nominal"] and v["rr"] == 0]
        if not sibs:
            continue
        sib = zones[sibs[0]]
        if c["length_s"] >= 0.8 * sib["length_s"]:
            continue
        x, xs = prepped(zid, fade=False), prepped(sibs[0])   # the soft take's own end fade is never heard
        on, on_s = int(c["lead"] * SR), int(sib["lead"] * SR)
        m = np.sqrt((x.astype(np.float64) ** 2).mean(axis=1))
        w = int(0.02 * SR)
        nf = len(m) // w
        env = 20 * np.log10(np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1)) + 1e-12)
        ipk = int(np.argmax(env))
        below = np.nonzero(env[ipk:] < env[ipk] - SPLICE_DROP_DB)[0]
        t_s = (ipk + int(below[0])) * w if len(below) else len(x) - int(1.2 * SR)
        nx = int(min(SPLICE_XFADE, 0.25 * len(x) / SR) * SR)
        t_s = int(np.clip(t_s, on + int(0.2 * SR), len(x) - nx - 16))
        step = 2.0 ** ((c["root"] - sib["root"]) / 12.0)
        # sibling read position for the same time after the pluck, then the lag that best aligns the phase
        f0 = midi_to_hz(c["root"])
        base_pos = on_s + (t_s - on) * step
        ref = x[t_s:t_s + nx].astype(np.float64).mean(axis=1)
        best = (-np.inf, 0.0)
        per = SR / f0 * step
        for lag in np.linspace(-per, per, 81):
            cand = resample(np.ascontiguousarray(xs, dtype=np.float32), step, out_len=nx, start=base_pos + lag).astype(np.float64).mean(axis=1)
            cc = float(np.dot(ref, cand) / (np.linalg.norm(ref) * np.linalg.norm(cand) + 1e-20))
            if cc > best[0]:
                best = (cc, lag)
        fstart = base_pos + best[1]
        cand = resample(np.ascontiguousarray(xs, dtype=np.float32), step, out_len=nx, start=fstart).astype(np.float64)
        gain = float(np.sqrt(np.sum(x[t_s:t_s + nx].astype(np.float64) ** 2) / (np.sum(cand ** 2) + 1e-20)))
        rho = float(np.clip(best[0], 0.0, 1.0))
        c["splice"] = [sibs[0], int(t_s), round(float(fstart), 4), float(step), round(gain, 6), int(nx), round(rho, 3)]
        y = splice_tail(x[:t_s + nx + 16], xs, t_s, fstart, step, gain, nx, rho)
        c["splice_report"] = {"at_s": round((t_s - on) / SR, 3), "phase_corr": round(best[0], 3),
                              "length_s_before": c["length_s"], "length_s_after": round(len(y) / SR, 3)}
        print(f"splice {zid:7s} <- {sibs[0]:6s} at {(t_s - on) / SR:5.2f} s, corr {best[0]:5.2f}, length {c['length_s']:5.2f} -> {len(y) / SR:5.2f} s")


def main() -> None:
    lowest = min(nominal_midi(f) for _, _, f, _, _ in ZONE_FILES)
    zones = {}
    for zid, lib, fname, layer, rr in ZONE_FILES:
        path = zone_path(lib, fname)
        raw = load_sample(path)
        nom = nominal_midi(fname)
        i_start, i_on = find_onset(raw)
        i_end = find_end(raw)
        n = i_end - i_start
        fade = int(np.clip(0.12 * n, 0.3 * SR, 2.5 * SR))
        lowest_served = 24 if nom == lowest else nom - SERVE
        hp = round(0.5 * midi_to_hz(lowest_served), 2)
        # raw tuning (before anything) and the fundamental's L/R phase
        raw_f0 = measure_f0(raw, midi_to_hz(nom), t0=i_on / SR + 0.12, t1=min(len(raw) / SR, i_on / SR + 2.0))
        f0_est = raw_f0["hz"] if np.isfinite(raw_f0["hz"]) else midi_to_hz(nom)
        ph = fundamental_phase(raw, f0_est, i_on)
        lead = (i_on - i_start) / SR
        on = i_on - i_start
        win = (on + int(0.05 * SR), on + int(1.0 * SR))
        y_nofix = preprocess(raw, i_start, i_end, fade, hp, 0.0)
        y, ap, rd = y_nofix, 0.0, 0.0
        short_n = on + int(0.5 * SR)
        base = narrowed_loss_db(y_nofix[:short_n])
        if base < -1.0:                 # try the fixes; keep the best only if it gains >= MIN_GAIN dB
            best = (base + MIN_GAIN, None)
            if abs(ph) > PHASE_FIX_DEG:
                cand = round(float(f0_est), 3)
                yf = preprocess(raw, i_start, i_end, fade, hp, cand)
                v = narrowed_loss_db(yf[:short_n])
                if v > best[0]:
                    best = (v, ("ap", cand, yf))
            tmax = min(0.001, 0.5 / f0_est)
            short = raw[i_start:i_start + short_n + 64]
            for tau in np.linspace(-tmax, tmax, 41):
                if abs(tau) < 1e-6:
                    continue
                yd = preprocess(short, 0, len(short), 0, hp, 0.0, float(tau))
                v = narrowed_loss_db(yd[:short_n])
                if v > best[0]:
                    best = (v, ("rd", round(float(tau), 7), None))
            if best[1] is not None:
                kind, val, yf = best[1]
                if kind == "ap":
                    y, ap = yf, val
                else:
                    rd = val
                    y = preprocess(raw, i_start, i_end, fade, hp, 0.0, rd)
        bal_raw = 10 * np.log10(np.sum(y[on:on + SR, 0].astype(np.float64) ** 2) / np.sum(y[on:on + SR, 1].astype(np.float64) ** 2))
        gl, gr = centring_gains(y, on)
        y = preprocess(raw, i_start, i_end, fade, hp, ap, rd, gl, gr)
        plr_before = 20 * np.log10(np.abs(y).max()) - lufs_momentary_max(y)
        peak_thr = 0.0
        if plr_before > PLR_MAX:
            peak_thr = float(10 ** ((lufs_momentary_max(y) + PLR_MAX) / 20))
            y = preprocess(raw, i_start, i_end, fade, hp, ap, rd, gl, gr, peak_thr)
        plr_after = 20 * np.log10(np.abs(y).max()) - lufs_momentary_max(y)
        m = measure_f0(y, midi_to_hz(nom), t0=lead + 0.12, t1=min(len(y) / SR, lead + 2.0))
        cents = m["cents"] if np.isfinite(m["cents"]) else 0.0
        lu400 = lufs_momentary_max(y)
        lu100 = float(loudness_curve(y, 0.1, 0.005)[1].max())
        lu = ALPHA * lu400 + (1 - ALPHA) * (lu100 - ATTACK_OFFSET)
        seg = y[on:on + SR].astype(np.float64)
        bal = 10 * np.log10(np.sum(seg[:, 0] ** 2) / np.sum(seg[:, 1] ** 2))
        # noise floor of the RAW file (10th percentile of 20 ms RMS over its last quarter), after normalisation
        mr = np.sqrt((raw.astype(np.float64) ** 2).mean(axis=1))
        w = int(0.02 * SR)
        nfr = len(mr) // w
        envr = 20 * np.log10(np.sqrt((mr[: nfr * w].reshape(nfr, w) ** 2).mean(axis=1)) + 1e-12)
        floor_norm = float(np.percentile(envr[int(nfr * 0.75):], 10)) + (ZONE_LUFS - lu)
        zones[zid] = {
            "file": f"{lib}:{fname}", "nominal": nom, "layer": layer, "rr": rr,
            "root": round(nom + cents / 100.0, 4), "tuning_cents": round(cents, 2), "f0_method": m["method"],
            "gain_db": round(ZONE_LUFS - lu, 3), "lufs_m_raw": round(lu400, 2), "lufs_100ms_raw": round(lu100, 2),
            "lead": round(lead, 5), "trim": int(i_start), "end": int(i_end), "fade": int(fade),
            "length_s": round(n / SR, 3), "hp_hz": hp, "ap_hz": ap, "rdelay": rd, "fund_phase_deg": round(ph, 1),
            "mono_loss_db_before": round(mono_loss_db(y_nofix, *win), 2), "mono_loss_db_after": round(mono_loss_db(y, *win), 2),
            "narrowed_loss_db_before": round(narrowed_loss_db(y_nofix[:on + int(0.5 * SR)]), 2),
            "narrowed_loss_db_after": round(narrowed_loss_db(y[:on + int(0.5 * SR)]), 2),
            "lr_balance_db_raw": round(float(bal_raw), 2), "lr_balance_db": round(float(bal), 2),
            "gl": round(gl, 5), "gr": round(gr, 5), "peak_thr": peak_thr,
            "plr_db_before": round(float(plr_before), 2), "plr_db_after": round(float(plr_after), 2), "noise_floor_dbfs_norm": round(floor_norm, 1),
        }
        z = zones[zid]
        print(f"{zid:8s} root {z['root']:8.3f} ({cents:+6.1f} c, {m['method'][:4]})  gain {z['gain_db']:+6.1f}  lead {lead * 1000:5.1f} ms  "
              f"len {z['length_s']:6.2f} s  hp {hp:6.1f}  phase {ph:6.0f}  narrowed {z['narrowed_loss_db_before']:5.1f} -> {z['narrowed_loss_db_after']:5.1f} dB (ap {ap:.0f} rd {rd*1000:+.3f}ms)  floor {floor_norm:6.1f}  PLR {plr_before:5.1f} -> {plr_after:5.1f}")
    compute_splices(zones)
    data = {"_doc": "Per-zone calibration of the harp samples, written by harp_calib.py. root = measured sounding "
                    "pitch (MIDI, fractional); gain_db brings each zone to %.1f (blend of 400 ms and 100 ms window loudness); trim/end/fade in "
                    "48 kHz frames of the cached sample; lead = s from buffer start to the pluck onset." % ZONE_LUFS,
            "zone_lufs": ZONE_LUFS, "alpha": ALPHA, "attack_offset": ATTACK_OFFSET, "zones": zones}
    CALIB_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    print(f"wrote {CALIB_PATH}")


TRIM_TARGETS = {"sustain": -20.0, "staccato": -23.0, "harmonic": -25.0}   # LUFS momentary max at velocity 96
TRIM_SEEDS = range(1, 7)
TREND_HALF = 6


def calibrate_trims() -> None:
    """Stage 2: render every pitch of every articulation at velocity 96 (6 seeds = several round-robin picks)
    with the zone calibration only, and store the per-pitch residual to the target as `trims_db`."""
    from core.events import NoteEvent
    from instrument import Harp
    data = json.loads(CALIB_PATH.read_text(encoding="utf-8"))
    # (a) etouffe per take: a damped pluck is only the attack, which is sharp (tension modulation) by up to
    #     ~15 cents on the low and middle strings, and its loudness depends on the take's attack energy
    for k in ("et_cents", "et_db"):
        for z in data["zones"].values():
            z[k] = 0.0
    CALIB_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    import harp_zones
    harp_zones.load_calibration.cache_clear(); harp_zones.zones.cache_clear()
    h = Harp(no_trims=True)
    lo_s, hi_s = h.ranges["staccato"]
    for zid, z in data["zones"].items():
        p = int(np.clip(z["nominal"], lo_s, hi_s))
        cs, ls = [], []
        for s in (1, 2, 3):
            y = h.render([NoteEvent(p, 0.0, 1.0, 96, "staccato", params={"_zone": zid})], seed=s)
            m = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)
            cs.append(m["cents"])
            ls.append(lufs_momentary_max(y))
        z["et_cents"] = round(float(np.median(cs)), 2)
        z["et_db"] = round(TRIM_TARGETS["staccato"] - float(np.mean(ls)), 2)
        print(f"{zid:8s} etouffe at {p}: {np.median(cs):+6.1f} c, {np.mean(ls):6.1f} LUFS")
    CALIB_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    harp_zones.load_calibration.cache_clear(); harp_zones.zones.cache_clear()
    h = Harp(no_trims=True)
    # (b) per-pitch residuals of every articulation at velocity 96
    #     The trims target the same blend as the zones (ALPHA x 400 ms + (1 - ALPHA) x 100 ms window loudness),
    #     so they never re-introduce attack differences between neighbouring strings. The 100 ms offset is the
    #     median (L100 - L400) of the articulation, so the median 400 ms loudness lands on the target.
    trims, report = {}, {}
    for art, (lo, hi) in h.ranges.items():
        ps = list(range(int(lo), int(hi) + 1))
        v400, v100 = [], []
        for p in ps:
            a, b = [], []
            for s in TRIM_SEEDS:
                y = h.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=s)
                a.append(lufs_momentary_max(y))
                b.append(float(loudness_curve(y, 0.1, 0.005)[1].max()))
            v400.append(float(np.mean(a)))
            v100.append(float(np.mean(b)))
        v400, v100 = np.array(v400), np.array(v100)
        off = float(np.median(v100 - v400))
        blend = ALPHA * v400 + (1 - ALPHA) * (v100 - off)
        tr = TRIM_TARGETS[art] - blend
        # remove the smooth register trend the attack weighting leaves in the 400 ms loudness (slow bass
        # attacks would end up ~2 dB hot, peaky top strings ~1 dB quiet): +-6 semitone moving average
        res = v400 + tr - TRIM_TARGETS[art]
        trend = np.array([res[max(0, i - TREND_HALF): i + TREND_HALF + 1].mean() for i in range(len(res))])
        tr = tr - trend
        trims[art] = {str(p): round(float(t), 2) for p, t in zip(ps, tr)}
        after = v400 + tr
        report[art] = {"target": TRIM_TARGETS[art], "attack_offset_db": round(off, 2),
                       "untrimmed_400ms_spread_db": round(float(v400.max() - v400.min()), 2),
                       "trimmed_400ms_spread_db_est": round(float(after.max() - after.min()), 2),
                       "trimmed_400ms_median_est": round(float(np.median(after)), 2)}
        print(f"{art:9s} untrimmed L400 {v400.min():6.1f} .. {v400.max():6.1f} (spread {v400.max() - v400.min():4.1f})  "
              f"-> est. trimmed L400 spread {after.max() - after.min():4.1f} dB, median {np.median(after):6.2f} (offset {off:.2f})")
    data["trims_db"] = trims
    data["trims_report"] = report
    CALIB_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    print(f"wrote trims to {CALIB_PATH}")


if __name__ == "__main__":
    if "--trims-only" not in sys.argv:
        main()
    calibrate_trims()
