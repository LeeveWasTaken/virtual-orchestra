"""Calibration of the VSCO 2 CE solo contrabass samples: what every file really sounds like.

    python music/instruments/basses/basses_calib.py        # (re)writes calibration.json (2 processes, ~1 min)

Per file we measure
  onset_s          first moment the 5 ms envelope is within 40 dB of the file's peak (leading silence to skip)
  cents            tuning error vs. the key it is mapped to (positive = sharp), see `estimate_f0`
  lufs             momentary-max loudness of what a note plays: first 2 s after the onset (sustained) or the
                   whole file (pizzicato / spiccato)
  fund_rel_db      level of the fundamental vs. the strongest of partials 1..8 (steady part)
  hf_ratio_db      energy 400 Hz - 4 kHz relative to the total (brightness; dynamics should move it)
  steady_s         [start, end] of the steady sustain (sustained families only): where loops may come from
  release_s        where the recording's own bow-off / release begins
  partials_db      levels of partials 1..12 (steady part, dB re. the strongest) for the timbre smoothing
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import numpy as np

from core import SR
from core.analysis import lufs_momentary_max, measure_f0
from core.paths import library
from core.samples import load_sample
from core.sfz import parse_sfz
from core.theory import midi_to_hz, name_to_midi

FAMILIES = {            # family -> (folder under Strings/Solo Contrabass, SFZ that maps it)
    "susvib": ("SusVib", "ContrabassSusVB.sfz"),
    "susnv": ("SusNV", "ContrabassSusNV.sfz"),
    "trem": ("Trem", "ContrabassTrem.sfz"),
    "spic": ("Spic", "ContrabassSpic.sfz"),
    "pizz": ("Pizz", "ContrabassPizz.sfz"),
}
SUSTAINED = {"susvib", "susnv", "trem"}
CAL_PATH = HERE / "calibration.json"


def sample_dir() -> Path:
    return library("vsco2ce") / "Strings" / "Solo Contrabass"


def zone_files() -> list[dict]:
    """Every sample file with its family, mapped key (root), velocity layer and round robin. The root comes
    from the file name + 12 (VSCO names are one octave low) and is cross-checked against the SFZ mapping."""
    lib = library("vsco2ce")
    out = []
    for fam, (folder, sfz) in FAMILIES.items():
        sfz_roots = {r.sample.name: r.root for r in parse_sfz(lib / sfz)}
        for p in sorted((sample_dir() / folder).glob("*.wav")):
            m = re.match(r"BKCtbss_[A-Za-z]+_([A-G]#?\d)_v(\d)_rr(\d)\.wav", p.name)
            if not m:
                continue
            root = name_to_midi(m.group(1)) + 12
            if p.name in sfz_roots and sfz_roots[p.name] != root:
                raise ValueError(f"{p.name}: name says {root}, SFZ says {sfz_roots[p.name]}")
            out.append({"file": f"{folder}/{p.name}", "family": fam, "root": root, "vl": int(m.group(2)),
                        "rr": int(m.group(3)), "in_sfz": p.name in sfz_roots})
    return out


# ------------------------------------------------------------------------------------------ measurements
def _spectrum(seg: np.ndarray, min_res_hz: float = 0.05):
    seg = seg - seg.mean()
    win = np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(max(len(seg) * 8, SR / min_res_hz))))
    nfft = min(nfft, 1 << 22)
    S = np.abs(np.fft.rfft(seg * win, nfft))
    return np.fft.rfftfreq(nfft, 1 / SR), S


def _peak(freqs, logs, f, cents):
    lo, hi = f * 2 ** (-cents / 1200), f * 2 ** (cents / 1200)
    i0, i1 = np.searchsorted(freqs, lo), np.searchsorted(freqs, hi)
    if i1 - i0 < 3:
        return f, -400.0
    i = i0 + int(np.argmax(logs[i0:i1]))
    a, b, c = logs[i - 1], logs[i], logs[i + 1]
    den = a - 2 * b + c
    p = 0.5 * (a - c) / den if den != 0 else 0.0
    return (i + p) * (freqs[1] - freqs[0]), b - 0.25 * (a - c) * p


def estimate_f0(x: np.ndarray, f_nom: float, t0: float, t1: float, n_harm: int = 8, search_cents: float = 150.0,
                kmin: int = 1, min_res: float = 0.05) -> dict:
    """Robust f0 of a (possibly weak-fundamental, vibrato or tremolo) bass note on [t0, t1]:
    1) harmonic-sum over candidates within +-search_cents (log magnitude, partials 1..n_harm below 3 kHz),
    2) refine every partial k with a parabolic peak within +-25 cents of k*f_coarse, f_k/k weighted by
       magnitude (partials more than 40 dB under the strongest are ignored; kmin=2 leaves the fundamental out).
    Long windows resolve tremolo/AM sidebands (they sit +-8..12 Hz away) from the carrier."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    seg = m[int(t0 * SR):int(t1 * SR)]
    freqs, S = _spectrum(seg, min_res)
    L = 20 * np.log10(S + 1e-12)
    cand = f_nom * 2 ** (np.linspace(-search_cents, search_cents, 1201) / 1200)
    ks = [k for k in range(1, n_harm + 1) if k * f_nom < 3000]
    score = np.zeros_like(cand)
    for k in ks:
        score += np.interp(k * cand, freqs, L)
    fc = cand[int(np.argmax(score))]
    pk = [(k,) + _peak(freqs, L, k * fc, 25) for k in ks]
    top = max(p[2] for p in pk)
    topk = max(p[2] for p in pk if p[0] >= kmin)
    use = [(f / k, 10 ** (lv / 20)) for k, f, lv in pk if lv > topk - 40 and k >= kmin]
    f = sum(a * w for a, w in use) / sum(w for _, w in use)
    return {"hz": float(f), "cents": float(1200 * np.log2(f / f_nom)),
            "partials_db": [float(p[2] - top) for p in pk]}


def acf_pitch(x: np.ndarray, f_nom: float, t0: float, t1: float, frame: float = 0.12, hop: float = 0.03,
              cents: float = 150.0) -> tuple[float, int]:
    """Time-domain estimate: normalised autocorrelation of short band-limited frames (0.6 f0 .. 10 f0), lag
    of the maximum within +-cents of the nominal period (parabolic), energy x correlation weighted median.
    Returns (cents, number of frames with correlation > 0.5). Robust to tremolo sidebands, which smear the
    spectrum; unreliable when few frames pass."""
    from scipy import signal
    m = x.mean(axis=1) if x.ndim == 2 else x
    sos = signal.butter(4, [0.6 * f_nom, min(10 * f_nom, 2000.0)], "band", fs=SR, output="sos")
    a0, a1 = max(0, int(t0 * SR) - 4096), min(len(m), int(t1 * SR) + 8192)
    mb = np.zeros(len(m))
    mb[a0:a1] = signal.sosfiltfilt(sos, m[a0:a1])
    n = int(frame * SR)
    T = SR / f_nom
    tlo, thi = T * 2 ** (-cents / 1200), T * 2 ** (cents / 1200)
    lags = np.arange(int(tlo) - 1, int(thi) + 2)
    res, wts = [], []
    for s in range(int(t0 * SR), int(t1 * SR) - n - int(thi) - 2, int(hop * SR)):
        a = mb[s:s + n]
        ea = np.dot(a, a)
        if ea <= 0:
            continue
        r = np.empty(len(lags))
        for j, L in enumerate(lags):
            b = mb[s + L:s + L + n]
            r[j] = np.dot(a, b) / (np.sqrt(np.dot(b, b) * ea) + 1e-20)
        i = int(np.argmax(r))
        p = 0.0
        if 0 < i < len(r) - 1:
            den = r[i - 1] - 2 * r[i] + r[i + 1]
            p = 0.5 * (r[i - 1] - r[i + 1]) / den if den != 0 else 0.0
        if r[i] > 0.5:
            res.append(1200 * np.log2(T / (lags[i] + p)))
            wts.append(np.sqrt(ea / n) * r[i])
    if not res:
        return float("nan"), 0
    res, wts = np.array(res), np.array(wts)
    o = np.argsort(res)
    c = np.cumsum(wts[o]) / wts.sum()
    return float(res[o][min(len(o) - 1, np.searchsorted(c, 0.5))]), len(res)


def drift_track(x: np.ndarray, f_nom: float, t0: float, t1: float, hop: float = 0.1, frame: float = 0.4) -> list[float]:
    """Slow intonation of a sustained recording: harmonic-weighted f0 (estimate_f0) of 0.4 s frames every
    0.1 s from t0 to t1, 5-frame median then 5-frame mean (vibrato averages out). Cents re. nominal."""
    out = []
    t = t0
    while t + frame <= t1:
        try:
            out.append(estimate_f0(x, f_nom, t, t + frame, search_cents=60.0, min_res=0.25)["cents"])
        except Exception:
            out.append(out[-1] if out else 0.0)
        t += hop
    if len(out) < 5:
        return [float(np.median(out))] * max(1, len(out)) if out else [0.0]
    from scipy.ndimage import median_filter, uniform_filter1d
    v = uniform_filter1d(median_filter(np.asarray(out), size=5, mode="nearest"), 5, mode="nearest")
    return [round(float(c), 2) for c in v]


def envelope_db(m: np.ndarray, win: float = 0.05) -> np.ndarray:
    w = int(win * SR)
    nf = len(m) // w
    e = np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    return 20 * np.log10(e)


OPEN_STRINGS = (28, 33, 38, 43)   # E1 A1 D2 G2
LTAS_BANDS = [100.0 * 2 ** (k / 3) for k in range(21)]      # 100 Hz .. 10 kHz, third octaves


def choose_tuning(r: dict) -> tuple[float, str]:
    """Which measurement to trust per family (see README, 'Tuning'):
    sustained bowed notes: the long-window harmonic estimate (agrees with the autocorrelation within ~1 cent);
    tremolo: time-domain estimates only (the bow-stroke AM smears every partial over +-10 Hz, so spectral
             peaks are meaningless): mean of our autocorrelation and the core YIN when both track enough
             frames; an open string is taken as in tune otherwise (E1: both trackers fail, 48-141 frames);
    spiccato / pizzicato below D3 (f0 < 147 Hz): partials 2..8 only (mean of two estimators: magnitude-weighted
             2..8 and the core's peaks 2..4). After the bow leaves / the pluck the string vibrates freely and
             its fundamental mode is pulled by the body resonance (~105 Hz: G#2 fundamental -36 cents, A2 +16
             cents, consistently in every take) while the upper partials stay harmonic; pitch perception of
             low notes follows harmonics 3-5 (the dominance region), so they set the tuning.
    spiccato / pizzicato from D3 up: the fundamental (the core's peak method): there it is 17-27 dB above
             partials 2..4 and is what the ear follows."""
    fam = r["family"]
    if fam in ("susvib", "susnv"):
        return r["cents"], "harmonic-weighted"
    if fam == "trem":
        acf_ok = r["cents_acf"] is not None and r["acf_frames"] >= 100
        yin_ok = r.get("cents_yin") is not None and r.get("yin_frames", 0) >= 300
        if acf_ok and yin_ok:
            return round((r["cents_acf"] + r["cents_yin"]) / 2, 2), "mean of autocorrelation and YIN"
        if acf_ok:
            return r["cents_acf"], "autocorrelation"
        if yin_ok:
            return r["cents_yin"], "YIN"
        if r["root"] in OPEN_STRINGS:
            return 0.0, "open string"
        vals = [v for v in (r["cents_acf"], r["cents"], r["cents_core_harm"]) if v is not None]
        return float(np.median(vals)), "median"
    if r["root"] >= 50 and r["cents_core_fund"] is not None:
        return r["cents_core_fund"], "fundamental peak"
    vals = [v for v in (r["cents_h2"], r["cents_core_harm"]) if v is not None]
    return round(float(np.mean(vals)), 2), "harmonics (2-8 weighted, 2-4 peaks), mean"


def analyze(z: dict) -> dict:
    p = sample_dir() / z["file"]
    x = np.asarray(load_sample(p), dtype=np.float64)
    m = x.mean(axis=1)
    dur = len(m) / SR
    f_nom = midi_to_hz(z["root"])
    # onset: 5 ms envelope reaches peak - 40 dB
    w5 = int(0.005 * SR)
    e5 = envelope_db(m, 0.005)
    i_on = int(np.argmax(e5 > e5.max() - 40.0))
    onset = max(0.0, i_on * w5 / SR - 0.004)
    res = dict(z)
    res["length_s"] = round(dur, 3)
    res["onset_s"] = round(onset, 4)
    e50 = envelope_db(m, 0.05)
    if z["family"] in SUSTAINED:
        # release start: the last time the envelope is within 6 dB of its median sustain level
        i0 = int((onset + 0.3) / 0.05)
        med = float(np.median(e50[i0:]))
        above = np.nonzero(e50 > med - 6.0)[0]
        rel = (above[-1] + 1) * 0.05 if len(above) else dur
        steady = [onset + 0.45, max(onset + 0.9, rel - 0.35)]
        t0, t1 = onset + 0.6, min(rel - 0.3, onset + 6.0)
        if t1 - t0 < 1.0:
            t0, t1 = onset + 0.3, max(onset + 1.3, rel - 0.1)
        lufs = lufs_momentary_max(x[int(onset * SR):int((onset + 2.0) * SR)])
        res["release_s"] = round(float(rel), 3)
        res["steady_s"] = [round(float(steady[0]), 3), round(float(steady[1]), 3)]
        # level wobble inside the steady part (bow changes, swells): std of the 50 ms envelope, dB
        a, b = int(steady[0] / 0.05), int(steady[1] / 0.05)
        res["steady_std_db"] = round(float(np.std(e50[a:b])), 2)
        res["steady_level_db"] = round(float(np.median(e50[a:b])), 2)
        # attack: first time the envelope is within 3 dB of the steady level (a legato note skips this)
        i_att = int(np.argmax(e50[int(onset / 0.05):] > res["steady_level_db"] - 3.0))
        res["attack_s"] = round(i_att * 0.05, 3)
        # natural clicks (bow knocks, chair...) inside the steady part: repaired in the engine, avoided by loops
        from core.analysis import find_clicks
        res["clicks_s"] = [round(float(t), 4) for t, v in find_clicks(x, threshold_db=12.0) if steady[0] < t < steady[1]
                           and not (z["family"] == "trem")]
        # loop source: the longest part of the steady region whose 0.25 s envelope stays within 3 dB (p5..p95)
        e25 = envelope_db(m, 0.25)
        sa, sb = int(np.ceil(steady[0] / 0.25)), int(steady[1] / 0.25)
        best = (sa, min(sb, sa + 8))
        for L in range(sb - sa, 7, -1):
            spreads = [(np.percentile(e25[s:s + L], 95) - np.percentile(e25[s:s + L], 5), s)
                       for s in range(sa, sb - L + 1)]
            sp, s = min(spreads)
            if sp <= 3.0:
                best = (s, s + L)
                break
        else:
            sp, s = min((np.percentile(e25[s:s + 8], 95) - np.percentile(e25[s:s + 8], 5), s) for s in range(sa, max(sa + 1, sb - 7)))
            best = (s, s + 8)
        res["loop_s"] = [round(best[0] * 0.25, 3), round(min(best[1] * 0.25, steady[1]), 3)]
    else:
        t0, t1 = onset + 0.03, onset + 0.6
        lufs = lufs_momentary_max(x[int(onset * SR):])
    est = estimate_f0(x, f_nom, t0, min(t1, dur))
    mf = measure_f0(x, f_nom, t0=t0, t1=min(t1, dur))
    ac, nfr = acf_pitch(x, f_nom, t0, min(t1, dur) if z["family"] not in SUSTAINED else min(t1, t0 + 5.0))
    res["cents"] = round(est["cents"], 2)
    res["cents_h2"] = round(estimate_f0(x, f_nom, t0, min(t1, dur), kmin=2)["cents"], 2)
    res["cents_acf"] = round(ac, 2) if np.isfinite(ac) else None
    res["acf_frames"] = nfr
    res["cents_core_fund"] = round(mf["cents"], 2) if mf["method"] == "fundamental" else None
    res["cents_core_harm"] = round(mf["cents_harmonic"], 2) if np.isfinite(mf["cents_harmonic"]) else None
    if z["family"] == "trem":
        from core.analysis import measure_f0_yin
        my = measure_f0_yin(x, f_nom, t0=steady[0], t1=min(steady[1], steady[0] + 5.0))
        res["cents_yin"] = round(float(my["cents"]), 2) if np.isfinite(my["cents"]) else None
        res["yin_frames"] = int(my.get("frames", 0))
    res["tune_cents"], res["tune_method"] = choose_tuning(res)
    if z["family"] in ("susvib", "susnv"):
        # time-varying intonation: frame centres from onset + 0.1 + 0.2 s, every 0.1 s, up to the release
        d0 = onset + 0.1
        res["drift_t0_s"] = round(d0 + 0.2, 3)
        res["drift_cents"] = drift_track(x, f_nom, d0, min(res["release_s"], dur))
    elif z["family"] in ("spic", "pizz"):
        # closed loop: the tuning that makes this take measure in tune, by the pitch method that applies to
        # the sounding note (harmonics 2-4 below D3, fundamental peak from D3 up; README "Pitch of free
        # vibration"), averaged over the transpositions it serves (-2..+2 semitones)
        from core.resample import resample
        errs = []
        a0 = int(onset * SR)
        for sh in (-2, -1, 0, 1, 2):
            y = resample(x, 2.0 ** (sh / 12.0), start=float(a0))
            pn = z["root"] + sh
            mm = measure_f0(y, midi_to_hz(pn), t0=0.03, t1=min(0.6, len(y) / SR))
            c = mm["cents_harmonic"] if pn < 50 else mm["cents"]
            if np.isfinite(c):
                errs.append(c)
        res["cents_closed_loop"] = round(float(np.median(errs)), 2) if errs else None
        res["closed_loop_spread"] = round(float(np.max(errs) - np.min(errs)), 2) if errs else None
        if errs:
            res["tune_cents"], res["tune_method"] = res["cents_closed_loop"], "closed loop (test method, -2..+2 st)"
    res["fund_rel_db"] = round(est["partials_db"][0], 2)
    res["partials_db"] = [round(v, 1) for v in est["partials_db"]]
    res["lufs"] = round(float(lufs), 2)
    # long-term spectrum in third-octave bands (timbre smoothing across the keyboard, see basses_engine.zone_eq)
    if z["family"] in SUSTAINED:
        la, lb = steady[0] + 0.3, min(steady[1], steady[0] + 5.0)
    else:
        la, lb = onset, min(dur, onset + 0.6)
    from scipy import signal as _sg
    f_w, p_w = _sg.welch(m[int(la * SR):int(lb * SR)], SR, nperseg=8192)
    tot = p_w[(f_w >= 30) & (f_w < 12000)].sum()
    res["ltas_db"] = [round(float(10 * np.log10(p_w[(f_w >= fc * 2 ** (-1 / 6)) & (f_w < fc * 2 ** (1 / 6))].sum() / tot + 1e-12)), 2)
                      for fc in LTAS_BANDS]
    # brightness
    seg = m[int(t0 * SR):int(min(t1, dur) * SR)]
    freqs, S = _spectrum(seg, 1.0)
    P = S ** 2
    res["hf_ratio_db"] = round(float(10 * np.log10(P[(freqs >= 400) & (freqs < 4000)].sum() / P.sum())), 2)
    res["centroid_hz"] = round(float((freqs * P).sum() / P.sum()), 1)
    return res


def main():
    from multiprocessing import Pool
    zs = zone_files()
    with Pool(2) as pool:
        res = pool.map(analyze, zs)
    data = {"_doc": "Measured per-sample data for music/instruments/basses (see basses_calib.py). cents: tuning "
                    "error (positive = sharp) vs. the mapped key; lufs: momentary-max loudness of a 2 s note "
                    "(sustained) or the whole file (short).",
            "source": "vsco2ce Strings/Solo Contrabass", "zones": res}
    CAL_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    print(f"wrote {CAL_PATH} ({len(res)} zones)")
    for r in res:
        print(f"{r['file']:40s} root {r['root']} on {r['onset_s']:.3f} tune {r['tune_cents']:+6.1f} ({r['tune_method'][:5]}) est {r['cents']:+6.1f} acf {r['cents_acf']} "
              f"(core fund {r['cents_core_fund']}, harm {r['cents_core_harm']}) lufs {r['lufs']:6.1f} "
              f"fund {r['fund_rel_db']:+6.1f} hf {r['hf_ratio_db']:+6.1f} "
              f"{'steady ' + str(r.get('steady_s')) + ' std ' + str(r.get('steady_std_db')) if 'steady_s' in r else ''}")


if __name__ == "__main__":
    main()
