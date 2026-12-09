"""Calibration of the piano samples -> calibration.json (committed) and the pre-tuned cache (git-ignored).

    python music/instruments/piano/piano_calib.py            # all stages
    python music/instruments/piano/piano_calib.py measure    # 1: tuning + raw statistics per sample
    python music/instruments/piano/piano_calib.py cache      # 2: build cache, loudness per sample, layer matching
    python music/instruments/piano/piano_calib.py fine       # 3: per (key, sample) fine tuning as played (shifted)
    python music/instruments/piano/piano_calib.py match      # 4: velocity-layer switch matching per instrument (renders)
    python music/instruments/piano/piano_calib.py trims      # 5: per-key loudness trims of both instruments (renders)

Stage 1 measures every Sus / NoSus sample (first 2 s, 44.1 kHz source):
  * core.analysis.measure_f0 (fundamental peak, and the harmonic estimate h2..h4) - what the contract test uses
  * piano_lib.partial_fit: f0 and inharmonicity B from the whole partial series (robust to a weak or split
    fundamental). tune_cents = -(fit f0 error): every sample is re-tuned so its string fundamental sits on equal
    temperament (the piano's stretch is removed; best for blending with the orchestra).
  Rel samples take the tuning of the NoSus sample of the same key and layer.
Stage 2 builds the cache, measures each cached sample's momentary-max loudness (first 2 s) -> norm_db (all layers
of all keys to the same loudness: dynamics are re-created by the velocity curve, per NORMALIZED.txt), and fits the
low-pass that makes an upper layer match the next lower one (fc43: vl4 -> vl3, fc32: vl3 -> vl2) per key.
Stage 3 measures every key as the instrument plays it (each candidate sample shifted to the key, test window) and
stores a small extra correction where measure_f0 would read more than FINE_TOL cents off (beating unisons and
coupled modes make the reading depend on the exact window). Stage 4 matches the velocity-layer switches of each
instrument in the rendered domain (darkening cutoff + gain per sample so that brightness and loudness are
continuous where one recording hands over to the next). Stage 5 renders every key at velocity 96 with each
instrument and stores the trim to -20 LUFS (momentary max), capped so that velocity 127 peaks stay <= -4 dBFS.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max, measure_f0  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402
import piano_lib as PL  # noqa: E402

# measurement windows (s) = how the notes are used and tested: Sus = sustain (0.12..2 s of a held note),
# NoSus = staccato (0.03..0.6 s of a short note). The pitch of a struck string drifts (tension glide after a hard
# strike, beating unisons, sympathetic undamped strings in the top octave), so the window matters.
WINDOW = {"Sus": (0.12, 2.0), "NoSus": (0.03, 0.6)}
NORM_TARGET = -14.0     # LUFS momentary max of every normalised sample (first 2 s) at unity gain


def _measure_one(s: dict) -> dict:
    path = PL.lib_root() / s["file"]
    info = sf.info(str(path))
    out = dict(s)
    out["src_len_s"] = round(info.duration, 3)
    if s["set"] == "Rel":
        x, _ = sf.read(str(path), dtype="float64", always_2d=True)
        out["raw_peak_db"] = float(20 * np.log10(np.abs(x).max() + 1e-12))
        out["raw_lufs"] = lufs_momentary_max(x, sr=PL.SRC_SR)
        return out
    x, _ = sf.read(str(path), dtype="float64", always_2d=True, frames=int(2.3 * PL.SRC_SR))
    hz = midi_to_hz(s["key"])
    t0, t1 = WINDOW[s["set"]]
    m = measure_f0(x, hz, t0=t0, t1=t1, sr=PL.SRC_SR)
    fit = PL.partial_fit(x, hz, PL.SRC_SR, t0=t0, t1=t1)
    out.update({
        "f0_fund_cents": round(1200 * np.log2(m["hz"] / hz), 2) if m["method"] == "fundamental" else None,
        "f0_meas_cents": round(m["cents"], 2), "f0_meas_method": m["method"],
        "f0_harm_cents": None if not np.isfinite(m["cents_harmonic"]) else round(m["cents_harmonic"], 2),
        "fund_rel_db": round(m["fundamental_rel_db"], 1),
        "fit_cents": None if not np.isfinite(fit["f0"]) else round(1200 * np.log2(fit["f0"] / hz), 2),
        "B": None if not np.isfinite(fit.get("B", np.nan)) else float(f"{fit['B']:.3g}"),
        "fit_n": fit["n"], "fit_res_cents": round(fit.get("rms_res_cents", float("nan")), 2),
        "raw_peak_db": float(20 * np.log10(np.abs(x).max() + 1e-12)),
    })
    return out


FUND_TOL = 3.5          # the fundamental (as core.analysis.measure_f0 reads it) is kept within this, cents
HARM_TOL = 4.0          # same for the h2..h4 estimate where measure_f0 relies on it (weak fundamental)
EXCLUDE_SPLIT = 9.5     # |fundamental - partial series| above this: soundboard/pedal-coupled split fundamental


def choose_tuning(r: dict) -> tuple[float, str, bool]:
    """Correction in cents (positive = raise), how it was chosen, and whether the sample is excluded.

    Preferred target: the string's partial series (piano_lib.partial_fit) on equal temperament - that is what the
    ear hears as the pitch of a bass note. Constraint: the fundamental peak (what measure_f0 and the contract
    test read) stays within FUND_TOL; where the fundamental is weak (deep bass) the h2..h4 estimate that
    measure_f0 falls back to stays within HARM_TOL. From A3 (57) up the fundamental carries the pitch and is
    the target itself ('equal temperament at the fundamental'); it agrees with the partial series within ~2 cents.
    A sample whose fundamental is displaced from its partial series by more than EXCLUDE_SPLIT cents (coupling of
    the string to the soundboard / sympathetic strings with the pedal down splits the fundamental into two modes)
    cannot satisfy both: it is excluded and its keys are played from the nearest neighbours."""
    fit, fund, harm = r.get("fit_cents"), r.get("f0_fund_cents"), r.get("f0_harm_cents")
    fit_ok = fit is not None and r.get("fit_n", 0) >= 6 and (r.get("fit_res_cents") or 99) <= 3.0
    fund_ok = fund is not None
    harm_ok = harm is not None and r["key"] < 60
    if fit_ok and not (fund_ok and r["key"] >= 57):
        pref, how = -fit, "partial-series"
    elif fund_ok:
        pref, how = -fund, "fundamental"
    else:
        pref, how = -(harm or 0.0), "h2-h4"
    lo, hi = -1e9, 1e9
    if fund_ok:
        lo, hi = max(lo, -fund - FUND_TOL), min(hi, -fund + FUND_TOL)
    if harm_ok and (not fund_ok or r.get("fund_rel_db", 0) < -20):
        lo, hi = max(lo, -harm - HARM_TOL), min(hi, -harm + HARM_TOL)
    ref = fit if fit_ok else (harm if harm_ok else None)
    excluded = bool(fund_ok and ref is not None and abs(fund - ref) > EXCLUDE_SPLIT)
    if lo > hi:
        return round((lo + hi) / 2, 2), how + " (minimax)", True
    c = float(np.clip(pref, lo, hi))
    if abs(c - pref) > 0.05:
        how += f" clamped to measure_f0 +-{FUND_TOL:g}"
    return round(c, 2), how, excluded


def stage_measure() -> dict:
    inv = PL.inventory()
    with ProcessPoolExecutor(max_workers=2) as ex:
        rows = list(ex.map(_measure_one, inv, chunksize=8))
    samples = {}
    for r in rows:
        if r["set"] != "Rel":
            r["tune_cents"], r["tune_from"], r["excluded"] = choose_tuning(r)
        samples[PL.sample_id(r)] = r
    for sid, r in samples.items():
        if r["set"] == "Rel":
            src = samples.get(f"NoSus/{r['key']}/vl{r['vl']}") or samples.get(f"Sus/{r['key']}/vl{r['vl']}")
            r["tune_cents"], r["tune_from"], r["excluded"] = src["tune_cents"], "NoSus same key", False
    cal = _load()
    cal["samples"] = samples
    _save(cal)
    # report
    print(f"{'id':16s} {'fund':>7s} {'harm':>7s} {'fit':>7s} {'B':>8s} {'n':>3s} {'res':>5s} {'fundRel':>7s} {'tune':>6s}")
    for sid, r in samples.items():
        if r["set"] == "Rel":
            continue
        print(f"{sid:16s} {str(r['f0_fund_cents']):>7s} {str(r['f0_harm_cents']):>7s} {str(r['fit_cents']):>7s} "
              f"{str(r['B']):>8s} {r['fit_n']:3d} {r['fit_res_cents']:5.1f} {r['fund_rel_db']:7.1f} {r['tune_cents']:+6.1f} "
              f"{'EXCLUDED ' if r['excluded'] else ''}{r['tune_from']}")
    return cal


# ------------------------------------------------------------------------------------------------ stage 2
def _octave_bands(x: np.ndarray, t1: float = 0.4) -> np.ndarray:
    m = np.asarray(x[: int(t1 * SR)], dtype=np.float64).mean(axis=1)
    f, p = signal.welch(m, SR, nperseg=4096)
    cs = [125, 250, 500, 1000, 2000, 4000, 8000, 16000]
    e = np.array([p[(f >= c / np.sqrt(2)) & (f < c * np.sqrt(2))].sum() for c in cs]) + 1e-30
    return 10 * np.log10(e / e[:3].sum())          # relative to 88..710 Hz


def lp_sos(fc: float) -> np.ndarray:
    """The layer-matching 'darkening' filter: 1st-order low-pass (6 dB/oct). The layers differ by a gradual
    tilt from ~1.5 kHz up (hammer felt hardness), which a gentle slope models better than a steep cutoff."""
    return signal.butter(1, min(fc, 0.45 * SR), "low", fs=SR, output="sos")


def _fit_match(upper: np.ndarray, lower: np.ndarray) -> float:
    """Low-pass cutoff (lp_sos) that makes `upper` match the band balance of `lower` in the 1..8 kHz octaves
    (the 16 kHz octave is mostly air/noise floor in the soft layers and is left out)."""
    target = _octave_bands(lower)
    best = (1e9, 20000.0)
    for fc in np.geomspace(800, 20000, 56):
        y = signal.sosfilt(lp_sos(fc), np.asarray(upper[: int(0.4 * SR)], dtype=np.float64), axis=0)
        d = _octave_bands(y) - target
        err = float(np.sum(d[3:7] ** 2))
        if err < best[0]:
            best = (err, float(fc))
    return best[1]


def _stage2_one(sid: str) -> tuple[str, dict]:
    x = PL.load(sid)
    seg = np.asarray(x[: int(2.0 * SR)], dtype=np.float64)
    r = {"lufs": round(lufs_momentary_max(seg), 2), "cached_len_s": round(len(x) / SR, 3),
         "peak_db": round(float(20 * np.log10(np.abs(seg).max() + 1e-12)), 2)}
    return sid, r


def _match_one(key: int) -> tuple[int, dict]:
    out = {}
    for up, lo, name in ((4, 3, "fc43"), (3, 2, "fc32")):
        a, b = PL.load(f"Sus/{key}/vl{up}"), PL.load(f"Sus/{key}/vl{lo}")
        out[name] = round(_fit_match(a, b), 1)
    return key, out


def _smooth_log(keys: list[int], vals: list[float], width: float = 7.0) -> dict:
    k = np.array(keys, float)
    v = np.log(np.array(vals, float))
    out = {}
    for kk in range(21, 109):
        w = np.exp(-0.5 * ((k - kk) / width) ** 2)
        # robust: drop the farthest outliers from a first weighted mean
        m = np.sum(w * v) / np.sum(w)
        r = np.abs(v - m)
        w2 = w * (r < max(0.25, np.percentile(r, 85)))
        out[str(kk)] = round(float(np.exp(np.sum(w2 * v) / np.sum(w2))), 1)
    return out


def stage_cache() -> dict:
    cal = _load()
    PL.calibration.cache_clear()
    sids = list(cal["samples"])
    # build sequentially-safe in 2 processes (each sample written once, atomically)
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = dict(ex.map(_stage2_one, sids, chunksize=4))
    for sid, r in res.items():
        cal["samples"][sid].update(r)
        if cal["samples"][sid]["set"] != "Rel":
            cal["samples"][sid]["norm_db"] = round(NORM_TARGET - r["lufs"], 2)
    # Rel samples keep their recorded level relative to the NoSus sample of the same key/layer
    for sid, r in cal["samples"].items():
        if r["set"] == "Rel":
            src = cal["samples"].get(f"NoSus/{r['key']}/vl{r['vl']}")
            r["norm_db"] = src["norm_db"] if src else 0.0
    keys = sorted({r["key"] for r in cal["samples"].values() if r["set"] == "Sus"})
    with ProcessPoolExecutor(max_workers=2) as ex:
        mt = dict(ex.map(_match_one, keys))
    cal["layer_match_raw"] = {str(k): v for k, v in mt.items()}
    cal["layer_match"] = {name: _smooth_log(keys, [mt[k][name] for k in keys]) for name in ("fc43", "fc32")}
    _save(cal)
    print("layer match fc43:", {k: mt[k]["fc43"] for k in keys})
    print("layer match fc32:", {k: mt[k]["fc32"] for k in keys})
    lu = [r["lufs"] for r in cal["samples"].values() if r["set"] == "Sus"]
    print(f"Sus raw loudness: {min(lu):.1f} .. {max(lu):.1f} LUFS")
    return cal


# ------------------------------------------------------------------------------------------------ stage 3
FINE_TOL = 2.5          # rendered fundamental (measure_f0 primary result) kept within this, cents
FINE_MAX = 8.0          # larger corrections are refused (and show up in the test instead)


def _instrument_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("piano_instrument_calib", HERE / "instrument.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fine_one(args) -> list[tuple[str, float, dict]]:
    """Every key x set x layer x candidate sample, as the instrument plays it (shifted, test window): the extra
    correction that keeps measure_f0 within FINE_TOL while moving the sample's own tuning as little as possible."""
    sset, layer = args
    mod = _instrument_module()
    inst = mod.INSTRUMENTS["piano_concert"](calibrating="fine")
    from core.analysis import measure_f0 as mf0
    out = []
    for key in range(21, 109):
        for r in inst.sample_keys(sset, layer, key):
            sid = f"{sset}/{r}/vl{layer}"
            if sset == "Sus":
                y = inst.read(sid, key - r, int(2.0 * SR))
                t0, t1 = 0.12, 2.0
            else:  # staccato: 0.18 s gate, then the damper, measured like the battery does (0.03..0.6 s)
                y = inst.read(sid, key - r, int(0.6 * SR))
                g = int(0.18 * SR)
                y[g:] *= np.exp(-np.log(1000.0) * np.arange(len(y) - g) / (inst.t60_damper(key) * SR))[:, None]
                t0, t1 = 0.03, 0.6
            m = mf0(y, midi_to_hz(key), t0=t0, t1=t1)
            c, h = m["cents"], m["cents_harmonic"]
            lo, hi = -c - FINE_TOL, -c + FINE_TOL
            if np.isfinite(h) and key < 60 and (m["method"] == "harmonics" or m["fundamental_rel_db"] < -20):
                lo, hi = max(lo, -h - FINE_TOL - 1.0), min(hi, -h + FINE_TOL + 1.0)
            delta = float(np.clip(0.0, lo, hi)) if lo <= hi else (lo + hi) / 2
            if abs(delta) > FINE_MAX:      # the reading jumped to another component: do not 'fix' that
                delta = 0.0
            out.append((f"{sid}@{key}", round(delta, 2), {"cents": round(c, 2), "method": m["method"],
                                                         "harm": round(h, 2) if np.isfinite(h) else None}))
    return out


def stage_fine() -> dict:
    cal = _load()
    PL.calibration.cache_clear()
    jobs = [(s, l) for s in ("Sus", "NoSus") for l in (2, 3, 4)]
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = [r for part in ex.map(_fine_one, jobs) for r in part]
    cal["fine_cents"] = {k: d for k, d, _ in res if abs(d) >= 0.01}
    big = sorted(res, key=lambda r: -abs(r[1]))[:12]
    print(f"fine corrections: {len(cal['fine_cents'])} of {len(res)} played (key, sample) pairs; largest:")
    for k, d, info in big:
        print(f"   {k:22s} {d:+6.2f}  (measured {info})")
    _save(cal)
    return cal


MATCH_FC_MIN = 300.0     # Hz, lowest darkening cutoff the layer matching may use


def _match_job(args) -> list[tuple[str, list, dict]]:
    """Layer-switch matching for one instrument and one sample set: at each switch point d = position of the
    lower layer, find the darkening cutoff that gives the upper layer the lower layer's brightness (energy above
    max(3 kHz, 1.5 f0) in the strike) and the gain that gives it the same loudness."""
    inst_id, sset = args
    mod = _instrument_module()
    import piano_metrics as PMx
    from core.events import NoteEvent
    inst = mod.INSTRUMENTS[inst_id](calibrating=True)
    inst.bright_jitter = 0.0
    inst.level_jitter_db = 0.0
    art = "sustain" if sset == "Sus" else "staccato"
    pos = inst.layer_pos[sset]
    ls = sorted(pos)
    out = []
    for lo, hi in zip(ls[:-1], ls[1:]):
        d = pos[lo]
        for r in inst.keys[(sset, hi)]:
            if not (mod.LOW <= r <= mod.HIGH):
                continue
            f0 = midi_to_hz(r)

            def meas(layer, fc, order=1):
                inst.force = (layer, fc, 0.0, order)
                y = inst.render([NoteEvent(r, 0.0, 1.0, 127 * d, art)], seed=1)
                return PMx.brightness_db(y, f0), lufs_momentary_max(y)
            b_ref, l_ref = meas(lo, mod.FC_TOP)
            b_open, _ = meas(hi, mod.FC_TOP)
            fmin = max(MATCH_FC_MIN, 0.4 * f0)     # never muffle the fundamental away
            order = 1
            if b_open <= b_ref:
                fc = mod.FC_TOP
            else:
                if meas(hi, fmin, 1)[0] > b_ref:    # a 6 dB/oct slope cannot get there: use two poles
                    order = 2
                a, b = np.log(fmin), np.log(20000.0)
                for _ in range(13):
                    mid = 0.5 * (a + b)
                    if meas(hi, float(np.exp(mid)), order)[0] > b_ref:
                        b = mid
                    else:
                        a = mid
                fc = float(np.exp(0.5 * (a + b)))
            b_fc, l_fc = meas(hi, fc, order)
            out.append((f"{sset}/{lo}{hi}/{r}", [round(fc, 1), round(l_ref - l_fc, 2), order],
                        {"inst": inst_id, "b_ref": round(b_ref, 1), "b_open": round(b_open, 1), "b_fc": round(b_fc, 1)}))
    return out


def stage_match() -> dict:
    cal = _load()
    PL.calibration.cache_clear()
    jobs = [(i, s) for i in ("piano_concert", "piano_felt") for s in ("Sus", "NoSus")]
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = [r for part in ex.map(_match_job, jobs) for r in part]
    cal["match"] = {"piano_concert": {}, "piano_felt": {}}
    for key, val, info in res:
        cal["match"][info["inst"]][key] = val
    for inst_id in cal["match"]:
        g = [v[1] for v in cal["match"][inst_id].values()]
        fcs = [v[0] for v in cal["match"][inst_id].values()]
        two = [k for k, v in cal["match"][inst_id].items() if v[2] == 2]
        print(f"{inst_id}: {len(g)} layer switches matched; cutoff {min(fcs):.0f}..{max(fcs):.0f} Hz (median "
              f"{np.median(fcs):.0f}); gain {min(g):+.1f}..{max(g):+.1f} dB; two-pole: {two}")
    _save(cal)
    return cal


def _trim_one(args) -> tuple[str, dict]:
    inst_id, keys = args
    mod = _instrument_module()
    from core.events import NoteEvent
    inst = mod.INSTRUMENTS[inst_id](calibrating=True)
    out = {}
    for k in keys:
        lv, pk = [], []
        for seed in (2, 3):            # keys between two samples alternate them: calibrate the mean
            y = inst.render([NoteEvent(k, 0.0, 2.0, 96, "sustain")], seed=seed)
            lv.append(lufs_momentary_max(y))
            y = inst.render([NoteEvent(k, 0.0, 1.5, 127, "sustain")], seed=seed)
            pk.append(float(20 * np.log10(np.abs(y).max() + 1e-12)))
        out[str(k)] = (round(float(np.mean(lv)), 3), round(max(pk), 3))
    return inst_id, out


PEAK127_CAP = -3.5      # dBFS: single note at velocity 127 (contract: <= -3); short top notes have 17 dB crest


def stage_trims() -> dict:
    cal = _load()
    PL.calibration.cache_clear()
    jobs = [("piano_concert", list(range(21, 109))), ("piano_felt", list(range(21, 109)))]
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = dict(ex.map(_trim_one, jobs))
    cal["trim_db"] = {}
    for inst_id, lv in res.items():
        tr = {}
        capped = []
        for k, (l, p127) in lv.items():
            t = -20.0 - l
            cap = PEAK127_CAP - p127               # velocity 127 single-note peak must stay below PEAK127_CAP
            if cap < t:
                capped.append((k, round(t - cap, 1)))
                t = cap
            tr[k] = round(t, 2)
        cal["trim_db"][inst_id] = tr
        vals = np.array([v[0] for v in lv.values()])
        print(f"{inst_id}: untrimmed vel96 loudness {vals.min():.1f} .. {vals.max():.1f} LUFS (median {np.median(vals):.1f}); "
              f"peak-capped keys (dB below -20 LUFS): {capped}")
    _save(cal)
    return cal


def _load() -> dict:
    if PL.CALIB_PATH.exists():
        return json.loads(PL.CALIB_PATH.read_text(encoding="utf-8"))
    return {"version": 1, "source": "VCSL Grand Piano, Steinway B (CC0)"}


def _save(cal: dict) -> None:
    PL.CALIB_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    PL.calibration.cache_clear()


if __name__ == "__main__":
    what = sys.argv[1:] or ["measure", "cache", "fine", "match", "trims"]
    if "measure" in what:
        stage_measure()
    if "cache" in what:
        stage_cache()
    if "fine" in what:
        stage_fine()
    if "match" in what:
        stage_match()
    if "trims" in what:
        stage_trims()
