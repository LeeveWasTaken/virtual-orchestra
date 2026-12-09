"""Timpani sample analysis -> calibration.json (run: python music/instruments/timpani/timpani_calib.py).

Pass 1 (samples): for every VCSL "Timpani 2" hit (drums 1-8, each recorded at several tunings A, B, C ...,
3 velocity layers v2/v3/v5, 2 round robins) measure
  onset      first sample above 10 % of the peak, minus a 2 ms pre-roll (so a note's attack lands on time)
  f1         the principal (1,1) mode. Two steps:
               a) per tuning group (all 6 files of e.g. drum 3, tuning C): sum the normalised power spectra
                  of [onset+0.15, onset+1.2] s and grid-search f in 60..260 Hz for the timpani mode pattern
                  (1,1) at f, (2,1) at 1.45..1.58 f, (3,1) at 1.90..2.07 f  (score = L(f) + 0.6 L(2,1) + 0.4 L(3,1))
               b) per file: core.analysis.measure_f0 (Hann, 16x zero padded FFT, parabolic peak) within
                  +-60 cents of the group value, on [onset+0.03, onset+0.6] s - the same window the test uses
                  on a rendered hit, so calibration and test measure the same thing.
  doublet    strongest competing peak within +-7 % of f1 (a split principal = unclear, beating pitch), dB re f1
  p11        level of the principal relative to the strongest partial in 50..1000 Hz, dB
  lufs_m     momentary-max loudness (BS.1770, 400 ms) of the trimmed file at unity gain
  centroid   spectral centroid of the first 1.5 s (brightness; used to check the layers are ordered)
  crest_db   sample peak minus lufs_m (the attack's height above the 400 ms loudness)
  settled    the principal on [onset+0.6, onset+1.6] s re f1 (where a loud stroke has finished gliding down)
  deglide    cents the ring is raised (smoothstep 0.2 -> 0.8 s) to undo that settling, zones up to D3, timpani_dsp.py
  late_cents the principal measured on [onset+0.3, onset+1.5] s re f1: |late| <= 10 c means the (1,1) mode stays
             the dominant line near f1 while the drum rings (late_ok). Rolls only use late_ok zones, because a
             roll keeps every stroke's whole decay in play.
A zone is used if the principal is clear: no separate competing peak within +-7 % stronger than -8 dB re the
principal (measured on [onset+0.03, onset+1.5] s so 2-4 Hz doublets resolve) and p11 > -30 dB.

Pass 2 (rolls, needs instrument.py): render a 3 s roll at velocity 96 on every pitch and store the trim that
brings its momentary-max loudness to the -20 LUFS reference (strokes pile up their ring, more on the low,
long-ringing drums, so the build-up is measured rather than guessed).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.analysis import lufs_momentary_max, measure_f0, spectral_centroid  # noqa: E402
from core.paths import library  # noqa: E402
from core.theory import hz_to_midi  # noqa: E402

CAL_PATH = HERE / "calibration.json"
HIT_DIR = ("Membranophones", "Struck Membranophones", "Timpani 2", "Hit")
NAME_RE = re.compile(r"Timpani(\d)([A-J])_hit_v(\d)_rr(\d)_main\.wav")
PRE_ROLL = 0.002
SHELF_GAINS = (-12.0, -9.0, -6.0, -3.0, 0.0, 3.0, 6.0, 9.0)   # dB, brightness shelf settings measured per zone
# Tuning groups whose spectra show a clean timpani mode series (1,1) : (2,1) : (3,1) ~ 1 : 1.5 : 2 with a single,
# unsplit principal (checked on spectrum plots of every group, see README). Drum 7 (all tunings), 1A, 6D, 6F-6J,
# 8A, 8B have split / doubled principals or sympathetic clutter and are not used.
GROUPS_OK = {"1B", "1C", "1D", "2A", "2B", "3A", "3B", "3C", "4A", "5A", "5B", "6B", "6C", "6E", "8C", "8D", "8E"}
F0_WINDOW = (0.03, 0.6)      # seconds after the trimmed start (same as the standard battery for 'hit')


def _spectrum(m: np.ndarray, sr: int, t0: float, t1: float, nfft: int = 1 << 17):
    seg = m[int(t0 * sr):int(t1 * sr)]
    seg = seg - seg.mean()
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) ** 2
    f = np.fft.rfftfreq(nfft, 1 / sr)
    return f, S


def _mode_pattern_f1(f: np.ndarray, P: np.ndarray) -> float:
    L = 10 * np.log10(P + 1e-30)
    L -= L[(f > 40) & (f < 1000)].max()

    def band_max(lo, hi):
        i0, i1 = np.searchsorted(f, lo), np.searchsorted(f, hi)
        return L[i0:i1].max() if i1 > i0 else -120.0

    best = None
    for fc in np.arange(60.0, 260.0, 0.25):
        sc = band_max(fc * 0.99, fc * 1.01) + 0.6 * band_max(fc * 1.45, fc * 1.58) + 0.4 * band_max(fc * 1.90, fc * 2.07)
        if best is None or sc > best[0]:
            best = (sc, fc)
    fc = best[1]
    i0, i1 = np.searchsorted(f, fc * 0.985), np.searchsorted(f, fc * 1.015)
    i = i0 + int(np.argmax(L[i0:i1]))
    a, b, c = L[i - 1], L[i], L[i + 1]
    p = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    return float((i + p) * (f[1] - f[0]))


def _peak_db_near(f, L, lo, hi, excl=None):
    m = (f >= lo) & (f <= hi)
    if excl is not None:
        m &= ~((f >= excl[0]) & (f <= excl[1]))
    return float(L[m].max()) if m.any() else -120.0


def _doublet_db(f, L, f1):
    """Level (dB re the principal) of the strongest SEPARATE local maximum within +-4 % of f1 (a split
    principal: two close peaks that beat). The principal is the local maximum nearest f1 (within 1.5 %, which
    allows for the pitch glide of loud strokes between the short and the long window)."""
    from scipy.signal import find_peaks
    m = (f >= f1 * 0.96) & (f <= f1 * 1.04)
    idx = np.nonzero(m)[0]
    seg = L[idx]
    pk, _ = find_peaks(seg, prominence=3.0)
    if not len(pk):
        return -60.0
    fp = f[idx][pk]
    lp = seg[pk]
    main = int(np.argmin(np.abs(fp - f1)))
    if abs(fp[main] - f1) > 0.015 * f1:
        return -60.0
    others = np.delete(lp, main)
    return float(others.max() - lp[main]) if len(others) else -60.0


def _intruders(m: np.ndarray, sr: int, f1: float) -> list[dict]:
    """Lines near the principal that ring on: on [onset+0.3, onset+2.0] s, the strongest separate peak in
    0.80..0.965 f1 and in 1.035..1.22 f1. One that comes within 12 dB of the principal (also measured in that
    window, +-3 % for the glide) is recorded as {ratio, excess_db}: drum 1 at low tension has a strong line at
    1.06..1.09 f1 (most likely the air-stiffened (0,1) mode), the high drums ring sympathetically with a
    neighbouring drum ~0.85 f1 (an F#3 under an A3). The instrument notches them out (narrow, Q 20)."""
    from scipy.signal import find_peaks
    f, S = _spectrum(m, sr, 0.3, 2.0, nfft=1 << 19)
    L = 10 * np.log10(S + 1e-30)
    l1 = _peak_db_near(f, L, f1 * 0.97, f1 * 1.03)
    out = []
    for lo, hi in ((0.80, 0.965), (1.035, 1.22)):
        idx = np.nonzero((f >= f1 * lo) & (f <= f1 * hi))[0]
        pk, _ = find_peaks(L[idx], prominence=6.0)
        if not len(pk):
            continue
        j = idx[pk[int(np.argmax(L[idx][pk]))]]
        ex = float(L[j] - l1)
        if ex > -12.0:
            out.append({"ratio": round(float(f[j] / f1), 4), "excess_db": round(ex, 1)})
    return out


def _shelf_loss(y: np.ndarray, sr: int, ref: float) -> list[float]:
    """Loudness change (LUFS-M max) of the zone through the instrument's brightness shelf at SHELF_GAINS, so a
    darker/brighter stroke keeps the loudness the velocity curve asks for."""
    from scipy.signal import sosfilt
    from core.dsp import biquad
    import instrument as ti
    out = []
    for g in SHELF_GAINS:
        z = y if g == 0 else sosfilt(biquad("highshelf", ti.SHELF_HZ, 0.6, g, sr), y, axis=0)
        out.append(round(lufs_momentary_max(z, sr) - ref, 3))
    return out


def _centroid_sens(y: np.ndarray, sr: int) -> float:
    """d ln(centroid) / d(shelf dB) around 0 dB (from +-3 dB shelves)."""
    from scipy.signal import sosfilt
    from core.dsp import biquad
    import instrument as ti
    c = [spectral_centroid(sosfilt(biquad("highshelf", ti.SHELF_HZ, 0.6, g, sr), y, axis=0), sr) for g in (-3.0, 3.0)]
    return round(float(np.log(c[1] / c[0]) / 6.0), 5)


def _brightness_norm(zones: list[dict]) -> None:
    """Per layer, fit ln(centroid) linearly over the zones' roots; each zone gets bright_db, the shelf offset that
    moves it onto the fit (clipped to +-4 dB for v3/v5, +-2 dB for v2 whose soft strokes have almost nothing
    above the 300 Hz shelf, so a big shelf would only lift room noise). Within a layer drums then match better,
    so round robins match and a layer change is the only timbre step (smoothed by the velocity shelf)."""
    for L in ("v2", "v3", "v5"):
        zs = [z for z in zones if z["use"] and z["layer"] == L]
        x = np.array([z["root"] for z in zs])
        yv = np.log([z["centroid_hz"] for z in zs])
        a, b = np.polyfit(x, yv, 1)
        for z in zs:
            dev = float(np.log(z["centroid_hz"]) - (a * z["root"] + b))
            lim = 2.0 if L == "v2" else 4.0
            z["bright_db"] = round(float(np.clip(-dev / max(z["centroid_sens"], 0.01), -lim, lim)), 2)
    for z in zones:
        z.setdefault("bright_db", 0.0)


def analyse_hits() -> list[dict]:
    root = library("vcsl")
    folder = root.joinpath(*HIT_DIR)
    files = sorted(p for p in folder.glob("*.wav") if NAME_RE.fullmatch(p.name))
    groups: dict[str, list[dict]] = {}
    for p in files:
        drum, tun, vel, rr = NAME_RE.fullmatch(p.name).groups()
        x, sr = sf.read(str(p), dtype="float64", always_2d=True)
        m = x.mean(axis=1)
        pk = np.abs(m).max()
        on = max(0.0, int(np.argmax(np.abs(m) > 0.1 * pk)) / sr - PRE_ROLL)
        rec = {"file": "/".join(HIT_DIR + (p.name,)), "lib": "vcsl", "drum": drum, "tuning": tun,
               "group": f"{drum}{tun}", "layer": f"v{vel}", "rr": int(rr), "onset_s": round(on, 5),
               "peak_db": round(float(20 * np.log10(pk)), 2), "seconds": round(len(m) / sr - on, 3)}
        y = x[int(on * sr):]
        rec["_m"], rec["_sr"], rec["_y"] = m[int(on * sr):], sr, y
        groups.setdefault(rec["group"], []).append(rec)
    out = []
    for g, recs in sorted(groups.items()):
        P = None
        for r in recs:
            f, S = _spectrum(r["_m"], r["_sr"], 0.15, 1.2)
            S = S / S[(f > 40) & (f < 1000)].max()
            P = S if P is None else P + S
        fg = _mode_pattern_f1(f, P)
        for r in recs:
            m, sr, y = r.pop("_m"), r.pop("_sr"), r.pop("_y")
            meas = measure_f0(m, fg, t0=F0_WINDOW[0], t1=F0_WINDOW[1], search_cents=60.0, sr=sr)
            f1 = meas["hz"] if meas["method"] == "fundamental" else fg
            fq, S = _spectrum(m, sr, *F0_WINDOW, nfft=1 << 18)
            L = 10 * np.log10(S + 1e-30)
            l1 = _peak_db_near(fq, L, f1 * 0.995, f1 * 1.005)
            fd, Sd = _spectrum(m, sr, F0_WINDOW[0], 1.5, nfft=1 << 18)   # longer window resolves close doublets
            Ld = 10 * np.log10(Sd + 1e-30)
            r["group_f1_hz"] = round(fg, 3)
            r["f1_hz"] = round(float(f1), 3)
            r["root"] = round(float(hz_to_midi(f1)), 4)
            r["doublet_db"] = round(_doublet_db(fd, Ld, f1), 2)
            r["p11_db"] = round(l1 - _peak_db_near(fq, L, 50, 1000), 2)
            r["group_dev_cents"] = round(float(1200 * np.log2(f1 / fg)), 1)
            r["lufs_m"] = round(lufs_momentary_max(y[: int(3.0 * sr)], sr), 2)
            r["crest_db"] = round(float(20 * np.log10(np.abs(y[: int(3.0 * sr)]).max())) - r["lufs_m"], 2)
            late = measure_f0(m, f1, t0=0.3, t1=1.5, search_cents=60.0, sr=sr)
            r["late_cents"] = round(float(1200 * np.log2(late["hz"] / f1)), 2)
            r["late_ok"] = bool(abs(r["late_cents"]) <= 10.0)
            r["intruders"] = _intruders(m, sr, f1)
            # de-glide (v3): the low drums' loud strokes settle flat of their early pitch; raise the ring by that
            # much (ramp 0.08..0.5 s). Only up to D3, where the (1,1) line is reliably the one measured late.
            st = measure_f0(m, f1, t0=0.6, t1=1.6, search_cents=60.0, sr=sr)
            r["settled_cents"] = round(float(1200 * np.log2(st["hz"] / f1)), 2)
            # de-glide: raise the ring by D with a smoothstep 0.2 -> 0.8 s. That ramp moves the 0.03-0.6 s reading by
            # only ~0.1 D but the settled ring by ~1.0 D (measured), so D = -settled / 0.9 puts the ring where the
            # stroke is calibrated. Low drums only (<= D3), where the (1,1) line is reliably the one measured late.
            ok = r["settled_cents"] < -6.0 and r["late_cents"] < -4.0 and r["root"] <= 50.5
            r["deglide_cents"] = round(float(min(45.0, -r["settled_cents"] / 0.9)), 1) if ok else 0.0
            r["late_ok"] = bool(abs(r["late_cents"] + r["deglide_cents"]) <= 10.0)
            r["shelf_loss_db"] = _shelf_loss(y[: int(3.0 * sr)], sr, r["lufs_m"])
            r["centroid_sens"] = _centroid_sens(y[: int(1.5 * sr)], sr)
            r["centroid_hz"] = round(spectral_centroid(y[: int(1.5 * sr)], sr), 1)
            reasons = []
            chk = measure_f0(m, f1, t0=F0_WINDOW[0], t1=F0_WINDOW[1], search_cents=120.0, sr=sr)
            r["test_window_check_cents"] = round(float(1200 * np.log2(chk["hz"] / f1)), 2)
            if abs(r["test_window_check_cents"]) > 3:
                reasons.append(f"another peak within 120 c is stronger ({r['test_window_check_cents']} c)")
            if r["doublet_db"] > -6:
                reasons.append(f"split principal ({r['doublet_db']} dB)")
            if r["p11_db"] < -30:
                reasons.append(f"weak principal ({r['p11_db']} dB)")
            if r["group"] not in GROUPS_OK:
                reasons.append("group not in GROUPS_OK")
            if not (36.5 <= r["root"] <= 58.5):
                reasons.append("outside D2..A3")
            r["use"] = not reasons
            r["reason"] = "; ".join(reasons)
            out.append(r)
    return out


def main():
    zones = analyse_hits()
    _brightness_norm(zones)
    old = json.loads(CAL_PATH.read_text(encoding="utf-8")) if CAL_PATH.exists() else {}
    cal = {
        "_doc": "Per-sample tuning (root = measured principal (1,1) mode, fractional MIDI) and loudness of the "
                "VCSL 'Timpani 2' hits; roll build-up trims per pitch. Written by timpani_calib.py.",
        "f0_window_s": list(F0_WINDOW), "pre_roll_s": PRE_ROLL,
        "zones": zones,
        "shelf_gains_db": list(SHELF_GAINS),
        "roll_trim_db": old.get("roll_trim_db", {}),
        "roll_cents": old.get("roll_cents", {}),
        "tune_fix_cents": old.get("tune_fix_cents", {}),
        "hit_trim_db": old.get("hit_trim_db", {}),
    }
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    used = [z for z in zones if z["use"]]
    print(f"{len(zones)} hit samples analysed, {len(used)} used")
    for g in sorted({z["group"] for z in zones}, key=lambda g: np.median([z["root"] for z in zones if z["group"] == g])):
        zs = [z for z in zones if z["group"] == g]
        print(f"  {g}: f1 {zs[0]['group_f1_hz']:7.2f} Hz  roots " + " ".join(
            f"{z['layer']}r{z['rr']}:{z['root']:.2f}{'' if z['use'] else '(x)'}" for z in zs)
            + "   " + "; ".join(sorted({z['reason'] for z in zs if z['reason']}))[:120])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "rolls":
        from timpani_rollcal import calibrate_rolls  # noqa: E402  (pass 2)
        calibrate_rolls()
    else:
        main()
