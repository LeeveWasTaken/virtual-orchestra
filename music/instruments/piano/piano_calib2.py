"""Calibration of the newer pianos -> calibration_kawai.json, calibration_upright.json (committed) and their
cache (git-ignored). The Steinway's calibration (piano_calib.py, calibration.json) is not touched.

    python music/instruments/piano/piano_calib2.py                    # both models, all stages
    python music/instruments/piano/piano_calib2.py kawai              # one model
    python music/instruments/piano/piano_calib2.py upright match trims

Stages (the same five as piano_calib.py, for recordings that kept their natural level):
  measure  per recording: onset, pitch (measure_f0 and the inharmonic partial fit), recorded loudness, the side
           gain that keeps the stereo pair mono-compatible, where its strike sinks into its own noise, tuning
           decision (piano_calib.choose_tuning; a first partial that sits off the string's partial series is
           moved onto it first); releases: their own pitch from C3 up, a high-pass under C3.
  cache    builds the tuned cache and the pedal rings; norm_db (every recording to the same loudness: the dynamics
           come from the velocity curve) and ring_norm_db (the ring RING_REL_DB under its strike).
  fine     every key as it is played, each layer, sustain and staccato: a correction where the pitch would read
           more than FINE_TOL off (sustain: measure_f0; staccato: partials 2..4 under C3, the centre of the first
           partial's strings above).
  match    per key and pair of neighbouring layers: the low-pass (cutoff, slope) that gives the louder recording
           the softer one's colour where it takes over, the gain that keeps the loudness on the velocity curve at
           four places above it; a hand-over that leaves too much colour is not made (`dropped`).
  trims    per key to -20 LUFS at velocity 96, capped by the velocity-127 peak.
"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max, measure_f0  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402
import piano_cache as PC  # noqa: E402
import piano_lib as PL  # noqa: E402
import piano_models as PM  # noqa: E402
from piano_calib import choose_tuning  # noqa: E402

INST = {"kawai": "piano_kawai", "upright": "piano_upright"}
NORM_TARGET = -14.0     # LUFS momentary max of every normalised recording (first 2 s) at unity gain
RING_REL_DB = -30.0     # the ring 0.4..2.4 s after the strike, against the strike itself (first 0.3 s); the
                        # instrument's ring_db sets the level heard (README "Pedal")
FINE_TOL = 2.5          # rendered pitch (measure_f0) kept within this, cents
FINE_MAX = 9.0
MATCH_FC_MIN = 300.0
LEFT_RMS_MAX, LEFT_BAND_MAX = 3.5, 6.0     # dB: a hand-over that leaves more colour than this is not made (match)
PEAK127_CAP = -3.5
STACC_HARM_BELOW = 48   # staccato under C3: pitch is read on partials 2..4 (0.6 s resolve +-3.5 Hz: 140 cents at E1)
FUND_FIX_MIN = 5.0      # cents between the first partial and the partial series above which it is moved (keys < C4)


def _load(model: str) -> dict:
    p = PM.calib_path(model)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"version": 1, "source": PM.MODELS[model]["source"]}


def _save(model: str, cal: dict) -> None:
    PM.calib_path(model).write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    PM.calibration.cache_clear()
    PM._MM.clear()


# ------------------------------------------------------------------------------------------------ stage 1
def _measure_one(s: dict) -> dict:
    x = PC.read_src(s["lib"], s["file"])
    out = dict(s)
    out["src_len_s"] = round(len(x) / PC.SRC_SR, 3)
    out["raw_peak_db"] = round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 2)
    hz = midi_to_hz(s["key"])
    if s["set"] == "rel":
        # a bass release also carries the damped string, and not at the pitch of the note it ends (20 cents off
        # on E1..C2): under the note's sixth partial only the damped note itself is heard (C3 and up: all of it)
        out.update(onset=0, fund_fix=0.0, noise_fc=0.0,
                   hp=round(6.0 * hz * float(np.clip((48 - s["key"]) / 12.0, 0.0, 1.0)), 1))
        # from C3 up the damped string in a release is read (first 0.3 s) and the release tuned by it: tuned like
        # the note it ends, the Kawai's releases sat 5..10 cents sharp of their notes and pulled a short note with them
        if s["key"] >= 48:
            m = measure_f0(np.asarray(x[: int(0.4 * PC.SRC_SR)], dtype=np.float64), hz, t0=0.01, t1=0.3, sr=PC.SRC_SR)
            if m["method"] == "fundamental" and m["fundamental_rel_db"] > -12.0 and abs(m["cents"]) < 60.0:
                out["own_cents"] = round(m["cents"], 2)
        return out
    on = PC.onset_index(x)
    start = max(0, on - int(PC.PRE_ROLL * PC.SRC_SR))
    seg0 = np.asarray(x[start:start + int(2.3 * PC.SRC_SR)], dtype=np.float64)
    a, b = seg0[:, 0], seg0[:, 1]
    out.update(onset=on, fund_fix=0.0, hp=0.0, noise_fc=PC.noise_cutoff(x, on, hz), raw_lufs=round(lufs_momentary_max(seg0[: 2 * PC.SRC_SR], sr=PC.SRC_SR), 2),
               side_gain=PC.side_gain_for(x[start:]), corr=round(float(a @ b / np.sqrt((a @ a) * (b @ b) + 1e-30)), 3))

    def read(xx) -> dict:
        seg = np.asarray(xx[start:start + int(2.3 * PC.SRC_SR)], dtype=np.float64)
        t1 = min(2.0, len(seg) / PC.SRC_SR)
        m = measure_f0(seg, hz, t0=0.12, t1=t1, sr=PC.SRC_SR)
        fit = PL.partial_fit(seg, hz, PC.SRC_SR, t0=0.12, t1=t1)
        return {
            "key": s["key"],
            "f0_fund_cents": round(1200 * np.log2(m["hz"] / hz), 2) if m["method"] == "fundamental" else None,
            "f0_meas_cents": round(m["cents"], 2), "f0_meas_method": m["method"],
            "f0_harm_cents": None if not np.isfinite(m["cents_harmonic"]) else round(m["cents_harmonic"], 2),
            "fund_rel_db": round(m["fundamental_rel_db"], 1),
            "fit_cents": None if not np.isfinite(fit["f0"]) else round(1200 * np.log2(fit["f0"] / hz), 2),
            "B": None if not np.isfinite(fit.get("B", np.nan)) else float(f"{fit['B']:.3g}"),
            "fit_n": fit["n"], "fit_res_cents": round(float(fit.get("rms_res_cents", float("nan"))), 2)}
    r = read(x)
    # A first partial that sits away from the string's own partial series (short bass strings on a small
    # soundboard) is moved onto the series (piano_cache.shift_fundamental) and everything is measured again; one
    # that the tuning rule could not reconcile with the partials 2..4 either is moved onto those.
    if s["key"] < 60 and r["f0_fund_cents"] is not None:
        fit_ok = r["fit_cents"] is not None and r["fit_n"] >= 6 and r["fit_res_cents"] <= 3.0
        ref = r["fit_cents"] if fit_ok else r["f0_harm_cents"]
        if ref is not None and abs(r["f0_fund_cents"] - ref) <= FUND_FIX_MIN:
            ref = r["f0_harm_cents"] if choose_tuning(r)[2] else None
        if ref is not None:
            out["fund_was_cents"] = r["f0_fund_cents"]
            out["fund_fix"] = round(float(ref - r["f0_fund_cents"]), 2)
            r = read(PC.shift_fundamental(x, hz, out["fund_fix"], on))
    out.update(r)
    return out


def stage_measure(model: str) -> None:
    inv = PM.inventory(model)
    with ProcessPoolExecutor(max_workers=2) as ex:
        rows = list(ex.map(_measure_one, inv, chunksize=8))
    samples = {}
    for r in rows:
        if r["set"] == "sus":
            r["tune_cents"], r["tune_from"], r["excluded"] = choose_tuning(r)
            if PM.sample_id(r) in PM.MODELS[model].get("exclude", ()):
                r["excluded"], r["tune_from"] = True, r["tune_from"] + " (unison strings apart: piano_models)"
        samples[PM.sample_id(r)] = r
    sus = [r for r in samples.values() if r["set"] == "sus" and not r["excluded"]]
    for r in samples.values():
        if r["set"] == "rel":               # a release is tuned and imaged like the note it ends
            src = min(sus, key=lambda q: (abs(q["key"] - r["key"]), abs(q["vl"] - (r["vl"] or 99))))
            r.update(tune_cents=src["tune_cents"], tune_from=f"sus/{src['key']}/vl{src['vl']}", excluded=False,
                     side_gain=src["side_gain"], belongs_to=f"sus/{src['key']}/vl{src['vl']}")
            if "own_cents" in r:
                r.update(tune_cents=round(-r["own_cents"], 2), tune_from="its own damped string")
    own = [r["own_cents"] + samples[r["belongs_to"]]["tune_cents"] for r in samples.values() if "own_cents" in r]
    if own:
        print(f"[{model}] releases tuned by their own string: {len(own)}; tuned like their notes they would have read "
              f"{np.mean(own):+.1f} cents on average ({min(own):+.1f} .. {max(own):+.1f})")
    fx = sorted((r["key"], r["vl"], float(r["fund_was_cents"]), r["fund_fix"], float(r["f0_fund_cents"])) for r in sus if r["fund_fix"])
    print(f"[{model}] first partial moved on {len(fx)} recordings (key, layer, was, moved by, reads now): {fx}")
    cal = _load(model)
    cal["samples"] = samples
    _save(model, cal)
    print(f"[{model}] {'id':14s} {'fund':>7s} {'harm':>7s} {'fit':>7s} {'B':>9s} {'n':>3s} {'res':>5s} {'fRel':>6s} "
          f"{'tune':>6s} {'lufs':>6s} {'side':>5s} {'onset':>6s}")
    for sid, r in samples.items():
        if r["set"] == "sus":
            print(f"   {sid:16s} {str(r['f0_fund_cents']):>7s} {str(r['f0_harm_cents']):>7s} {str(r['fit_cents']):>7s} "
                  f"{str(r['B']):>9s} {r['fit_n']:3d} {r['fit_res_cents']:5.1f} {r['fund_rel_db']:6.1f} "
                  f"{r['tune_cents']:+6.1f} {r['raw_lufs']:6.1f} {r['side_gain']:5.2f} {r['onset'] / 44.1:6.1f} "
                  f"{'EXCLUDED ' if r['excluded'] else ''}{r['tune_from']}")
    ex = [k for k, r in samples.items() if r.get("excluded")]
    for L in PM.MODELS[model]["layers"]:
        nf = sorted((r["key"], int(r["noise_fc"])) for r in sus if r["vl"] == L and r["noise_fc"])
        print(f"[{model}] layer {L}: noise low-pass on {len(nf)} of {sum(r['vl'] == L for r in sus)} recordings (key, Hz): {nf}")
    sg = [r["side_gain"] for r in sus]
    print(f"[{model}] {len(samples)} recordings, excluded: {ex}; side gain < 1 on {sum(g < 1 for g in sg)} of {len(sg)} "
          f"(lowest {min(sg):.2f})")


# ------------------------------------------------------------------------------------------------ stage 2
def _rms_db(x: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(np.asarray(x, dtype=np.float64) ** 2) + 1e-30))


def _cache_one(args) -> tuple[str, dict]:
    model, sid, spec = args
    x = np.load(PC.build_sample(model, spec), mmap_mode="r")
    seg = np.asarray(x[: int(2.0 * SR)], dtype=np.float64)
    r = {"lufs": round(lufs_momentary_max(seg), 2), "cached_len_s": round(len(x) / SR, 3),
         "peak_db": round(float(20 * np.log10(np.abs(seg).max() + 1e-12)), 2)}
    if spec["set"] == "sus":
        g = np.load(PC.build_ring(model, spec, PM.MODELS[model]["ring"]), mmap_mode="r")
        t1 = min(2.4, len(x) / SR)
        t0 = min(0.4, 0.25 * t1)
        strike = _rms_db(x[: int(0.3 * SR)])
        ring = _rms_db(g[int(t0 * PC.RING_SR):int(t1 * PC.RING_SR)])
        r["ring_norm_db"] = round(strike + RING_REL_DB - ring, 2)
    return sid, r


def stage_cache(model: str) -> None:
    cal = _load(model)
    PC.resonance(PM.MODELS[model]["ring"])          # once, before the two workers both want it
    jobs = [(model, sid, {k: r[k] for k in PM.SPEC_KEYS}) for sid, r in cal["samples"].items()]
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = dict(ex.map(_cache_one, jobs, chunksize=4))
    for sid, r in res.items():
        cal["samples"][sid].update(r)
        if cal["samples"][sid]["set"] == "sus":
            cal["samples"][sid]["norm_db"] = round(NORM_TARGET - r["lufs"], 2)
    for r in cal["samples"].values():
        if r["set"] == "rel":               # a release keeps its recorded level against the note it belongs to
            r["norm_db"] = cal["samples"][r["belongs_to"]]["norm_db"]
    _save(model, cal)
    lu = [r["lufs"] for r in cal["samples"].values() if r["set"] == "sus"]
    rn = [r["ring_norm_db"] for r in cal["samples"].values() if r["set"] == "sus"]
    live = {PC.sample_path(model, j[2]).name for j in jobs} | \
           {PC.ring_path(model, j[2], PM.MODELS[model]["ring"]).name for j in jobs if j[2]["set"] == "sus"}
    stale = [p for p in PC.cache_dir("piano").glob(f"{model}_*.npy") if p.name not in live]
    for p in stale:
        p.unlink()
    size = sum((PC.cache_dir("piano") / n).stat().st_size for n in live) / 1e6
    print(f"[{model}] cache: {len(live)} files, {size:.0f} MB ({len(stale)} stale removed); recorded loudness "
          f"{min(lu):.1f} .. {max(lu):.1f} LUFS; ring gain {min(rn):+.1f} .. {max(rn):+.1f} dB")


# ------------------------------------------------------------------------------------------------ stages 3-5
def _instrument(model: str, calibrating):
    import importlib.util
    spec = importlib.util.spec_from_file_location("piano_instrument_calib2", HERE / "instrument.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fp = os.environ.get("PIANO_FIXED_POS")          # development: the comparison in README "Iterations", no. 2
    if fp:
        mod.ModelPiano.fixed_pos = json.loads(fp)[model]
    return mod, mod.INSTRUMENTS[INST[model]](calibrating=calibrating)


def _fine_job(args) -> list[tuple[str, float, dict]]:
    model, keys = args
    import piano_metrics as PMx
    from core.events import NoteEvent
    mod, inst = _instrument(model, "fine")
    out = []
    for k in keys:
        hz = midi_to_hz(k)
        for layer in inst.layers:           # every layer, also one the match stage will not use on this key
            r = inst.nearest("sus", layer, k)
            sid = f"sus/{r}/vl{layer}"
            inst.force = (layer, mod.FC_TOP, 0.0, 1)
            for art, suffix, dur, t0, t1 in (("sustain", "", 2.0, 0.12, 2.0), ("staccato", "/st", 0.5, 0.03, 0.6)):
                y = inst.render([NoteEvent(k, 0.0, dur, 96, art)], seed=1)
                m = measure_f0(y, hz, t0=t0, t1=t1)
                c, h = m["cents"], m["cents_harmonic"]
                if art == "staccato" and k < STACC_HARM_BELOW and np.isfinite(h):
                    c = h       # a short damped bass note: the first partial cannot be read (README "Tuning")
                elif art == "staccato":
                    c = PMx.cluster_cents(y, hz, t0, t1)     # two unison strings: the middle, not whichever is louder
                lo, hi = -c - FINE_TOL, -c + FINE_TOL
                if np.isfinite(h) and k < 60 and (m["method"] == "harmonics" or m["fundamental_rel_db"] < -20):
                    lo, hi = max(lo, -h - FINE_TOL - 1.0), min(hi, -h + FINE_TOL + 1.0)
                delta = float(np.clip(0.0, lo, hi)) if lo <= hi else (lo + hi) / 2
                if abs(delta) > FINE_MAX:       # the reading jumped to another component: do not 'fix' that
                    delta = 0.0
                out.append((f"{sid}@{k}{suffix}", round(delta, 2),
                            {"cents": round(c, 2), "method": m["method"], "harm": round(h, 2) if np.isfinite(h) else None}))
    return out


def _halves(keys: list[int]) -> list[list[int]]:
    return [keys[0::2], keys[1::2]]


def stage_fine(model: str) -> None:
    cal = _load(model)
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = [r for part in ex.map(_fine_job, [(model, h) for h in _halves(list(range(21, 109)))]) for r in part]
    cal["fine_cents"] = {k: d for k, d, _ in sorted(res) if abs(d) >= 0.01}
    big = sorted(res, key=lambda r: -abs(r[1]))[:12]
    refused = [(k, i) for k, d, i in res if d == 0.0 and abs(i["cents"]) > FINE_TOL]
    print(f"[{model}] fine corrections: {len(cal['fine_cents'])} of {len(res)} played (key, recording, articulation); largest:")
    for k, d, info in big:
        print(f"   {k:24s} {d:+6.2f}  (measured {info})")
    print(f"[{model}] refused (reading jumped): {refused}")
    _save(model, cal)


BANDS = (250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0)   # octave bands the two recordings are compared in
MATCH_ORDERS = (1, 2, 3, 4, 5, 6)                       # 6 .. 36 dB/oct (cascaded one-pole low-passes)


def colour(P: np.ndarray, f: np.ndarray, f0: float) -> np.ndarray:
    """Octave bands 250 Hz..8 kHz and everything above max(3 kHz, 1.5 f0), each against the total (dB, floored at
    -70). P may be (n_f,) or (m, n_f)."""
    P = np.atleast_2d(P)
    tot = P.sum(axis=1) + 1e-30
    cols = [P[:, (f >= c / np.sqrt(2)) & (f < c * np.sqrt(2))].sum(axis=1) for c in BANDS]
    cols.append(P[:, f >= min(max(3000.0, 1.5 * f0), 0.45 * SR)].sum(axis=1))
    return np.maximum(10 * np.log10(np.array(cols).T / tot[:, None] + 1e-30), -70.0)


def fit_darkening(P_lo: np.ndarray, P_hi: np.ndarray, f: np.ndarray, f0: float) -> tuple[float, int, float]:
    """Cutoff and slope of the low-pass that brings the louder recording's spectrum closest to the softer one's:
    least squares over the octave bands above the fundamental and the energy above 3 kHz, in the bands where
    either of the two carries something (more than -55 dB of its total). A soft piano tone falls away faster with
    frequency than any one-pole filter makes a loud one fall, so the slope is fit too (6..36 dB/oct). Returns
    (cutoff or FC_TOP, order, rms of what is left, worst band left; dB)."""
    target = colour(P_lo, f, f0)[0]
    centres = np.array(BANDS + (1e9,))
    best = (1e18, 30000.0, 1)
    for order in MATCH_ORDERS:
        # never muffle the fundamental away: at most 9 dB off the first partial, whatever the slope
        fcs = np.geomspace(max(MATCH_FC_MIN, f0 / np.sqrt(10 ** (0.9 / order) - 1.0)), 24000.0, 96)
        H2 = (1.0 / (1.0 + (f[None, :] / fcs[:, None]) ** 2)) ** order
        c = colour(P_hi[None, :] * H2, f, f0)
        w = ((centres > 1.2 * f0)[None, :] & ((target[None, :] > -55.0) | (c > -55.0))).astype(float)
        w[:, -1] *= 2.0                                         # the top of the spectrum is where the ear hears "hard"
        err = (w * (c - target[None, :]) ** 2).sum(axis=1) / np.maximum(w.sum(axis=1), 1.0)
        i = int(np.argmin(err))
        if err[i] < best[0] - 1e-9:
            best = (float(err[i]), float(fcs[i]), order)
    c0 = colour(P_hi, f, f0)[0]
    w0 = ((centres > 1.2 * f0) & ((target > -55.0) | (c0 > -55.0))).astype(float)
    w0[-1] *= 2.0
    e0 = float((w0 * (c0 - target) ** 2).sum() / max(w0.sum(), 1.0))
    if e0 <= best[0]:                                           # already as dark as the softer one: leave it open
        return 30000.0, 1, float(np.sqrt(e0)), float(np.abs((c0 - target)[w0 > 0]).max()) if w0.any() else 0.0
    cb = colour(P_hi * (1.0 / (1.0 + (f / best[1]) ** 2)) ** best[2], f, f0)[0]
    wb = (centres > 1.2 * f0) & ((target > -55.0) | (cb > -55.0))
    return best[1], best[2], float(np.sqrt(best[0])), float(np.abs((cb - target)[wb]).max()) if wb.any() else 0.0


def _match_job(args) -> list[tuple[str, list, dict]]:
    """At each place where one recording hands over to the next on a key: the low-pass (cutoff, slope) that gives
    the louder recording the softer one's colour, and the gain that keeps the loudness on the velocity curve at
    four places inside the zone above."""
    model, keys = args
    from scipy import signal
    from core.events import NoteEvent
    mod, inst = _instrument(model, True)
    inst.bright_jitter = inst.level_jitter_db = 0.0
    out = []
    for k in keys:
        f0 = midi_to_hz(k)
        dropped = []
        while True:
            rows, res = inst.pos[k], []
            for lo, hi in zip(rows[:-1], rows[1:]):
                def meas(layer, fc, order=1):
                    inst.force = (layer, fc, 0.0, order)
                    y = inst.render([NoteEvent(k, 0.0, 1.0, 127 * lo[1], "sustain")], seed=1)
                    f, P = signal.welch(y.mean(axis=1)[: int(0.3 * SR)].astype(np.float64), SR, nperseg=4096)
                    return f, P, lufs_momentary_max(y)
                f, P_lo, l_ref = meas(lo[0], mod.FC_TOP)
                _, P_hi, l_open = meas(hi[0], mod.FC_TOP)
                fc, order, left, worst = fit_darkening(P_lo, P_hi, f, f0)
                if left > LEFT_RMS_MAX or worst > LEFT_BAND_MAX:
                    # no low-pass turns the louder recording into this softer one (a pp take with another balance
                    # of its first partials, a noisy one): the softer one is not used on this key, and the zone
                    # under the louder one is the louder one, darkened
                    dropped.append((lo[0], round(left, 1), round(worst, 1)))
                    inst.pos[k] = [r for r in rows if r[0] != lo[0]]
                    break
                gains = []
                for q in (0.0, 0.25, 0.5, 0.75):
                    lq = meas(hi[0], fc * (mod.FC_TOP / fc) ** (q ** mod.ZONE_WARP), order)[2] if fc < mod.OPEN_FC else l_open
                    gains.append(round((l_open - lq) + (l_ref - l_open) * (1.0 - q), 2))
                res.append((f"{k}/{lo[0]}{hi[0]}", [round(fc, 1), order] + gains, {"left": round(left, 2), "worst": round(worst, 2)}))
            else:
                break
        out.append((k, res, dropped))
    return out


def stage_match(model: str) -> None:
    cal = _load(model)
    cal.pop("match", None)
    cal.pop("dropped", None)
    _save(model, cal)
    with ProcessPoolExecutor(max_workers=2) as ex:
        parts = [r for part in ex.map(_match_job, [(model, h) for h in _halves(list(range(21, 109)))]) for r in part]
    parts.sort(key=lambda r: r[0])
    res = [r for _, rr, _ in parts for r in rr]
    cal["match"] = {k: v for k, v, _ in res}
    cal["dropped"] = {str(k): [d[0] for d in dr] for k, _, dr in parts if dr}
    g = [v[2] for v in cal["match"].values()]
    fcs = [v[0] for v in cal["match"].values()]
    left = np.array([i["left"] for _, _, i in res])
    worst = np.array([i["worst"] for _, _, i in res])
    nd = {}
    for k, _, dr in parts:
        for d in dr:
            nd.setdefault(d[0], []).append(k)
    print(f"[{model}] {len(g)} hand-overs matched; cutoff {min(fcs):.0f}..{max(fcs):.0f} Hz (median {np.median(fcs):.0f}); "
          f"slopes (order: count) {dict(sorted(__import__('collections').Counter(v[1] for v in cal['match'].values()).items()))}; "
          f"gain at the hand-over {min(g):+.1f}..{max(g):+.1f} dB; colour left over: rms {np.sqrt(np.mean(left ** 2)):.2f} dB "
          f"(worst {left.max():.1f}), worst band {worst.max():.1f} dB at {res[int(worst.argmax())][0]}")
    print(f"[{model}] recordings that would not hand over (colour left > {LEFT_RMS_MAX:g} dB rms or > {LEFT_BAND_MAX:g} dB in a band), "
          f"not used on these keys: " + "; ".join(f"layer {L}: {len(v)} keys {v}" for L, v in sorted(nd.items())))
    _save(model, cal)


def _trim_job(args) -> dict:
    model, keys = args
    from core.events import NoteEvent
    _, inst = _instrument(model, True)
    out = {}
    for k in keys:
        lv, pk = [], []
        for seed in (2, 3):
            y = inst.render([NoteEvent(k, 0.0, 2.0, 96, "sustain")], seed=seed)
            lv.append(lufs_momentary_max(y))
            y = inst.render([NoteEvent(k, 0.0, 1.5, 127, "sustain")], seed=seed)
            pk.append(float(20 * np.log10(np.abs(y).max() + 1e-12)))
        out[str(k)] = (round(float(np.mean(lv)), 3), round(max(pk), 3))
    return out


def stage_trims(model: str) -> None:
    cal = _load(model)
    with ProcessPoolExecutor(max_workers=2) as ex:
        lv = {}
        for part in ex.map(_trim_job, [(model, h) for h in _halves(list(range(21, 109)))]):
            lv.update(part)
    tr, capped = {}, []
    for k in sorted(lv, key=int):
        l, p127 = lv[k]
        t = -20.0 - l
        cap = PEAK127_CAP - p127
        if cap < t:
            capped.append((int(k), round(t - cap, 1)))
            t = cap
        tr[k] = round(t, 2)
    cal["trim_db"] = tr
    vals = np.array([v[0] for v in lv.values()])
    print(f"[{model}] untrimmed vel 96 loudness {vals.min():.1f} .. {vals.max():.1f} LUFS (median {np.median(vals):.1f}); "
          f"peak-capped keys (dB below -20 LUFS): {capped}")
    _save(model, cal)


STAGES = {"measure": stage_measure, "cache": stage_cache, "fine": stage_fine, "match": stage_match, "trims": stage_trims}

if __name__ == "__main__":
    args = sys.argv[1:]
    models = [a for a in args if a in INST] or list(INST)
    what = [a for a in args if a in STAGES] or list(STAGES)
    for mdl in models:
        for st in STAGES:
            if st in what:
                STAGES[st](mdl)
