"""Calibration of the one-player trombones (trombone_alto, trombone_tenor, trombone_bass): writes
solo_calibration.json. Run from the repo root:

    python music/instruments/trombones/trombones_solo_calib.py [model] [shock] [levels] [marcato] [validate]

Stages (default: all, about 6 minutes, 2 processes):
  model     the tenor's spectral envelope M(f) per dynamic layer, pooled over all roots of that layer (harmonic
            levels of every recording, per channel): what the formant EQ moves; and every recording's left/right
            balance, so each can be centred
  shock     per top-layer recording and channel: the amplitude each upper partial lacks against the same horn's
            ff short note, and its phase (trombones_solo.shock_partials)
  levels    per id, pitch and recording: the trim that puts a 2 s note at that recording's own dynamic on the
            level curve (a staccato: 0.25 s), so loudness rises with velocity at every semitone; and one gain
            for the marcato (`marcato` alone repeats only that)
  validate  the formant EQ against real recordings: one root transposed to another root's pitch, compared with
            that root's own recording (written into the file as "validation")

calibration.json (the section id `trombones`) is read, never written.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

import trombones_solo as solo  # noqa: E402
from trombones_solo import SPECS, TOP_LAYER, TOP_ROOT, track_harmonic, _lp  # noqa: E402

MAIN_CAL = json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))
OUT = solo.SOLO_CAL_PATH

MODEL_ROOTS = range(41, 61)        # roots whose five layers are five real dynamics (above C4 the top layer is an f)
MODEL_F = np.geomspace(60.0, 12000.0, 47)          # 1/6 octave
SUS_POS = [0.20, 0.36, 0.52, 0.70, 0.90]           # the sustain layers' dynamic positions (instrument.LAYER_POS)
FF_OFFSET_DB = -3.0                # a sustained ff sits this far under the short note's body above 3 kHz
SHOCK_MIN_DEFICIT_DB = 3.0
SHOCK_MAX_DEFICIT_DB = 40.0
SHOCK_FLOOR_DB = -60.0             # targets below this (re the tracked harmonic) are not worth a partial
SHOCK_F_LO = 1000.0                # no shock partial below this frequency (at the recording's own pitch)
BANDS = [(1000, 2000), (2000, 3000), (3000, 5000), (5000, 8000)]
REF_LUFS = -20.0
STACCATO_LUFS = -20.5              # a 0.25 s staccato at velocity 96 (the section id's convention)
MARCATO_LUFS = -20.0


def _eng():
    from core.registry import _load_folder
    return _load_folder("trombones")


# ------------------------------------------------------------------------------------------ envelopes
def harmonic_levels(y: np.ndarray, f0: float, t0: float, t1: float, fmax: float = 6000.0) -> np.ndarray:
    """Level of every harmonic of f0 up to fmax in y[t0:t1], dB re the segment's total power. Stereo is
    measured per channel and the POWERS are averaged: the two microphones of these recordings are out of phase
    above about 2 kHz, so a spectrum of the mono sum reads 3 to 8 dB low there (and is what nobody hears)."""
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    seg = y[int(t0 * SR): int(t1 * SR)]
    n = len(seg)
    S = (np.abs(np.fft.rfft(seg * np.hanning(n)[:, None], 4 * n, axis=0)) ** 2).mean(axis=1)
    f = np.fft.rfftfreq(4 * n, 1 / SR)
    tot = S.sum() + 1e-30
    K = int(fmax // f0)
    return np.asarray([10 * np.log10(S[(f > k * f0 * 0.985) & (f < k * f0 * 1.015)].sum() / tot + 1e-12) for k in range(1, K + 1)])


_ENV: dict = {}


def chan_env(set_key: str) -> dict:
    """{str(root): {str(layer): [dB re total for k = 1..K up to 12 kHz]}} like calibration.json "env", but from
    per-channel power (harmonic_levels) instead of the mono sum; round robins averaged."""
    if set_key in _ENV:
        return _ENV[set_key]
    lib = library("vsco2ce")
    acc: dict = {}
    for r in MAIN_CAL[set_key]:
        if r.get("exclude") or r["nominal"] > TOP_ROOT:
            continue
        x = load_sample(lib / r["file"])
        if set_key == "osus":
            a, b = r["onset"] + 0.3, min(r["onset"] + 1.8, r.get("sus_end", r["end"]))
        else:
            a, b = r["start"] + 0.02, r["start"] + 0.30
        acc.setdefault(str(r["nominal"]), {}).setdefault(str(r["layer_idx"]), []).append(
            harmonic_levels(x, midi_to_hz(r["root"]), a, b, 12000.0))
    out = {}
    for nm, dd in acc.items():
        out[nm] = {}
        for l, rows in dd.items():
            K = min(len(rr) for rr in rows)
            out[nm][l] = np.mean([rr[:K] for rr in rows], axis=0)
    _ENV[set_key] = out
    return out


# ------------------------------------------------------------------------------------------ model
def pooled(set_key: str, layer: str, roots) -> np.ndarray:
    """Median harmonic level (dB re the recording's total) against frequency, over the given roots, on MODEL_F."""
    env = chan_env(set_key)
    lf, lv = [], []
    for root in roots:
        e = env.get(str(root), {}).get(layer)
        if e is None:
            continue
        f0 = midi_to_hz(root)
        lf += list(np.log(f0 * np.arange(1, len(e) + 1)))
        lv += list(e)
    lf, lv = np.asarray(lf), np.asarray(lv)
    edges = np.log(MODEL_F)
    half = 0.5 * (edges[1] - edges[0])
    out = np.full(len(MODEL_F), np.nan)
    for i, c in enumerate(edges):
        sel = np.abs(lf - c) <= 1.5 * half           # overlapping third-octave windows
        if sel.sum() >= 3:
            out[i] = np.median(lv[sel])
    ok = np.isfinite(out)
    out = np.interp(edges, edges[ok], out[ok])
    return np.convolve(np.pad(out, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")


def fit_model() -> dict:
    db = [pooled("osus", str(l), MODEL_ROOTS) for l in range(1, 6)]
    db.append(pooled("oshort", "3", range(41, TOP_ROOT + 1)))        # a real ff: the short notes' loudest layer
    spread = []
    env = chan_env("osus")
    for li, curve in enumerate(db[:5]):
        res = []
        for root in MODEL_ROOTS:
            e = env.get(str(root), {}).get(str(li + 1))
            if e is None:
                continue
            fk = midi_to_hz(root) * np.arange(1, len(e) + 1)
            sel = (fk >= 150) & (fk <= 4000)
            res += list(np.asarray(e)[sel] - np.interp(np.log(fk[sel]), np.log(MODEL_F), curve))
        spread.append(round(float(np.sqrt(np.mean(np.square(res)))), 2))
    print("model: rms deviation of single harmonics from the pooled envelope, 150 Hz..4 kHz, per layer:", spread)
    return {"f": [round(float(f), 1) for f in MODEL_F], "pos": SUS_POS + [1.0],
            "db": [[round(float(v), 2) for v in c] for c in db],
            "fit_rms_db_per_layer": spread,
            "about": "pooled spectral envelope of the Olds tenor per dynamic layer (dB re total, a shape); "
                     "the last row is the ff short notes"}


# ------------------------------------------------------------------------------------------ balance
def fit_balance() -> dict:
    """Left/right level difference (dB) of every recording used: 1.5 s from the onset (short notes: 0.3 s)."""
    lib = library("vsco2ce")
    out = {}
    for key, span in (("osus", 1.5), ("oshort", 0.3)):
        for r in MAIN_CAL[key]:
            if r.get("exclude") or r["nominal"] > TOP_ROOT:
                continue
            x = load_sample(lib / r["file"]).astype(np.float64)
            i0 = int((r["onset"] if key == "osus" else r["start"]) * SR)
            seg = x[i0: i0 + int(span * SR)]
            out[Path(r["file"]).name] = round(float(10 * np.log10(np.mean(seg[:, 0] ** 2) / np.mean(seg[:, 1] ** 2))), 2)
    v = np.asarray(list(out.values()))
    print(f"balance: {len(v)} recordings, left minus right median {np.median(v):+.2f} dB ({v.min():+.2f}..{v.max():+.2f})")
    return out


# ------------------------------------------------------------------------------------------ shock partials
def _lockin(x: np.ndarray, phi: np.ndarray, k: float) -> np.ndarray:
    from scipy import signal
    return 2.0 * signal.sosfiltfilt(_lp(25.0), x * np.exp(-1j * k * phi))


def fit_shock() -> dict:
    env = {"osus": chan_env("osus"), "oshort": chan_env("oshort")}
    zones = {Path(z.path).name: z for z in _eng()._zones("osus")}
    out, report = {}, {}
    for r in MAIN_CAL["osus"]:
        if r["layer_idx"] != TOP_LAYER or r["nominal"] > TOP_ROOT:
            continue
        root = str(r["nominal"])
        x = solo.flat_sample(zones[Path(r["file"]).name]).astype(np.float64)      # what the engine plays
        f0 = midi_to_hz(r["root"])
        e_sus = np.asarray(env["osus"][root][str(TOP_LAYER)])
        e_sh = np.asarray(env["oshort"][root]["3"])
        h = int(np.argmax(e_sus[:4])) + 1
        K = min(int(solo.SHOCK_FMAX // f0), len(e_sh))
        fk = f0 * np.arange(1, K + 1)
        i0 = int((r["onset"] + 0.3) * SR)
        i1 = int(min(r["onset"] + 1.8, r["sus_end"]) * SR)
        pad = int(0.25 * SR)
        j0, j1 = max(0, i0 - pad), min(len(x), i1 + pad)
        taper = np.clip(np.log(fk / 1500.0) / np.log(2.0), 0.0, 1.0)          # 0 below 1.5 kHz, 1 above 3 kHz
        chans, betas = [], []
        for ch in (0, 1):
            a, phi = track_harmonic(x[j0:j1, ch], f0, h)
            seg = slice(i0 - j0, i1 - j0)
            abar = float(a[seg].mean())
            amp, th, coh = np.zeros(K), np.zeros(K), np.zeros(K)
            for k in range(1, K + 1):
                c = _lockin(x[j0:j1, ch], phi, k)[seg]
                amp[k - 1] = np.sqrt(np.mean(np.abs(c) ** 2))
                th[k - 1] = np.angle(c.mean())
                coh[k - 1] = np.abs(c.mean()) / (np.abs(c).mean() + 1e-30)
            sus_db = 20 * np.log10(amp / abar + 1e-12)
            anchor = (fk >= 300) & (fk <= 1500)
            off = float(np.median(sus_db[anchor] - e_sh[:K][anchor])) if anchor.any() else float(sus_db[h - 1] - e_sh[h - 1])
            tgt_db = e_sh[:K] + off + FF_OFFSET_DB * taper
            deficit = tgt_db - sus_db
            if K > 10:      # light smoothing above the 8th harmonic (single harmonics are individually noisy there)
                sm = np.convolve(np.pad(deficit, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
                deficit = np.where(np.arange(K) >= 8, sm, deficit)
            # shock waves add UPPER partials: below 1 kHz a difference between two recordings is the take, not
            # the dynamic, and is left alone (the deficit fades in from 1 to 2 kHz)
            deficit = np.minimum(deficit, SHOCK_MAX_DEFICIT_DB) * np.clip(np.log(fk / SHOCK_F_LO) / np.log(2.0), 0.0, 1.0)
            tgt_db = sus_db + deficit
            # phases: a partial the recording has keeps its own phase; beyond, the phase advance per harmonic
            # of the reliable ones is continued (the waveform's pulse stays where it is)
            good = coh >= 0.7
            pairs = [np.exp(1j * (th[k] - th[k - 1])) * min(amp[k], amp[k - 1]) for k in range(1, K) if good[k] and good[k - 1]]
            step = float(np.angle(np.sum(pairs))) if pairs else 0.0
            theta = th.copy()
            for k in range(1, K):
                if not good[k]:
                    theta[k] = theta[k - 1] + step
            beta_db = np.full(K, -200.0)
            for k in range(K):
                if deficit[k] < SHOCK_MIN_DEFICIT_DB or tgt_db[k] < SHOCK_FLOOR_DB:
                    continue
                t_lin, s_lin = 10 ** (tgt_db[k] / 20), 10 ** (sus_db[k] / 20)
                b = (t_lin - s_lin) if good[k] else np.sqrt(max(t_lin ** 2 - s_lin ** 2, 0.0))
                beta_db[k] = 20 * np.log10(b + 1e-12)
            betas.append(beta_db)
            chans.append({"abar": round(abar, 7), "th1": round(float(th[0]), 4), "theta": theta,
                          "sus_db": sus_db, "tgt_db": tgt_db})
        ks = [k for k in range(1, K + 1) if max(betas[0][k - 1], betas[1][k - 1]) > -150.0]
        name = Path(r["file"]).name
        out[name] = {"h": h, "k": ks,
                     "ch": [{"abar": c["abar"], "th1": c["th1"],
                             "beta_db": [round(float(betas[i][k - 1]), 2) for k in ks],
                             "theta": [round(float(np.angle(np.exp(1j * c["theta"][k - 1]))), 4) for k in ks]}
                            for i, c in enumerate(chans)]}
        def band_db(v):          # power of the harmonics in each band, dB re the tracked harmonic
            return [round(float(10 * np.log10(np.sum(10 ** (v[(fk >= a) & (fk < b)] / 10)) + 1e-12)), 1) for a, b in BANDS]
        b_sus, b_tgt = band_db(chans[0]["sus_db"]), band_db(chans[0]["tgt_db"])
        report[name] = {"root": r["nominal"], "h": h, "partials": len(ks),
                        "first_hz": round(float(ks[0] * f0)) if ks else None,
                        "bands_hz": [list(b) for b in BANDS], "recorded_db": b_sus, "target_db": b_tgt,
                        "missing_db": [round(t - s, 1) for s, t in zip(b_sus, b_tgt)]}
        print(f"shock {name}: root {r['nominal']} h{h}, {len(ks):2d} partials"
              + (f" from {ks[0] * f0:.0f} Hz" if ks else "") + f"; missing in 1-2/2-3/3-5/5-8 kHz: {report[name]['missing_db']} dB")
    return {"zones": out, "report": report}


# ------------------------------------------------------------------------------------------ levels
def _levels_one(sid: str) -> tuple[str, dict]:
    """Trims for one id (runs in a worker process). The calibration so far is read from the file."""
    eng = _eng()
    inst = eng.INSTRUMENTS[sid]()
    inst.trims = {}
    sp = SPECS[sid]
    out = {"sus": {}, "short": {}, "art": {}}
    for kind, art, dur, target in (("sus", "sustain", 2.0, REF_LUFS), ("short", "staccato", 0.25, STACCATO_LUFS)):
        table = inst.sus_map if kind == "sus" else inst.short_map
        for p in range(sp.lo, sp.hi + 1):
            row = {}
            for (lp, pool, _alt) in table[p]:
                want = target + float(inst.level_db(np.asarray([lp]))[0])
                for j, z in enumerate(pool):
                    inst._force_rr = j
                    y = inst.render([NoteEvent(p, 0.0, dur, lp * 127.0, art)], seed=2)
                    row[f"{z.layer_idx}.{z.rr}"] = round(want - lufs_momentary_max(y), 2)
            out[kind][str(p)] = row
        vals = [v for row in out[kind].values() for v in row.values()]
        print(f"{sid} {kind}: {len(vals)} trims, median {np.median(vals):+.2f} dB, range {min(vals):+.2f}..{max(vals):+.2f}", flush=True)
    inst._force_rr = None
    inst.trims = out
    out["art"]["marcato"] = _marcato_trim(inst)
    return sid, out


def _marcato_trim(inst) -> float:
    """One gain for the marcato: its median over the range at velocity 96 lands on MARCATO_LUFS."""
    inst.trims.setdefault("art", {})["marcato"] = 0.0
    sp = inst.spec
    vals = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, "marcato")], seed=2)) for p in range(sp.lo, sp.hi + 1, 3)]
    g = round(MARCATO_LUFS - float(np.median(vals)), 2)
    print(f"{sp.id} marcato: median {np.median(vals):.2f} LUFS -> {g:+.2f} dB", flush=True)
    return g


def fit_levels() -> dict:
    with ProcessPoolExecutor(max_workers=2) as ex:
        return dict(ex.map(_levels_one, list(SPECS)))


def fit_marcato(cal: dict) -> None:
    """Only the marcato gains again (after a change to the marcato alone); the other trims are kept."""
    eng = _eng()
    for sid in SPECS:
        inst = eng.INSTRUMENTS[sid]()
        inst.trims = cal["levels"][sid]
        cal["levels"][sid]["art"]["marcato"] = _marcato_trim(inst)


# ------------------------------------------------------------------------------------------ validation
def validate() -> dict:
    """The formant EQ against the recordings. Root A's layer L is transposed to root B's pitch (2 to 7
    semitones away) and compared, harmonic by harmonic up to 4 kHz, with root B's own layer-L recording:
    once as a plain transposition and once with the EQ (shift 0, as the tenor uses it). Harmonics that are
    noise in the target (< -55 dB re total) are left out. rms over all pairs, per distance."""
    from core.resample import resample
    lib = library("vsco2ce")
    rows = {}
    zones = {}
    for r in MAIN_CAL["osus"]:
        if r["nominal"] <= 60 and r["rr"] == 1:
            zones[(r["nominal"], r["layer_idx"])] = r
    roots = sorted({k[0] for k in zones})
    for layer, d in zip(range(1, 6), SUS_POS):
        for a in roots:
            for b in roots:
                n = b - a
                if a == b or abs(n) > 7 or abs(n) < 2:
                    continue
                ra, rb = zones[(a, layer)], zones[(b, layer)]
                xa = load_sample(lib / ra["file"])
                xb = load_sample(lib / rb["file"]).astype(np.float64)
                step = 2.0 ** ((rb["root"] - ra["root"]) / 12.0)
                na = int((ra["onset"] + 1.9) * SR / step)
                ya = resample(xa, step, out_len=na, start=0.0).astype(np.float64)
                f0 = midi_to_hz(rb["root"])
                t0a, t1a = (ra["onset"] + 0.3) / step, min(ra["onset"] + 1.8, ra["sus_end"]) / step
                ref = harmonic_levels(xb, f0, rb["onset"] + 0.3, min(rb["onset"] + 1.8, rb["sus_end"]), 4000.0)
                plain = harmonic_levels(ya, f0, t0a, t1a, 4000.0)
                fir = solo.formant_fir(rb["root"] - ra["root"], 0.0, d)
                yc = solo.apply_fir(ya, fir)
                corr = harmonic_levels(yc, f0, t0a, t1a, 4000.0)
                ok = ref > -55.0
                if ok.sum() < 3:
                    continue
                # compare shapes: remove the mean offset over the harmonics compared
                e_p = (plain - ref)[ok]; e_c = (corr - ref)[ok]
                key = f"{abs(n)}" + ("up" if n > 0 else "down")
                lk = np.log2(np.nonzero(ok)[0] + 1.0)
                rows.setdefault(key, []).append((float(np.sqrt(np.mean((e_p - e_p.mean()) ** 2))),
                                                 float(np.sqrt(np.mean((e_c - e_c.mean()) ** 2))),
                                                 float(np.polyfit(lk, e_p, 1)[0]), float(np.polyfit(lk, e_c, 1)[0])))
    out = {}
    for key in sorted(rows, key=lambda s: (s[1:], int(s[0]))):
        v = np.asarray(rows[key])
        out[key] = {"pairs": len(v), "rms_plain_db": round(float(v[:, 0].mean()), 2), "rms_eq_db": round(float(v[:, 1].mean()), 2),
                    "tilt_plain_db_per_oct": round(float(v[:, 2].mean()), 2), "tilt_eq_db_per_oct": round(float(v[:, 3].mean()), 2)}
        print(f"validate {key:>6}: {len(v):3d} pairs, shape error rms plain {out[key]['rms_plain_db']:.2f} dB -> EQ {out[key]['rms_eq_db']:.2f} dB;"
              f" tilt of the error {out[key]['tilt_plain_db_per_oct']:+.2f} -> {out[key]['tilt_eq_db_per_oct']:+.2f} dB per octave of harmonic number")
    return out


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return o


def save(cal: dict) -> None:
    OUT.write_text(json.dumps(_jsonable(cal), indent=0), encoding="utf-8", newline="\n")


def main() -> None:
    stages = sys.argv[1:] or ["model", "shock", "levels", "validate"]
    cal = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    cal["_doc"] = ("written by trombones_solo_calib.py for trombone_alto / trombone_tenor / trombone_bass: model = pooled "
                   "spectral envelope per dynamic layer; shock = per top-layer recording the missing ff partials "
                   "(beta_db re the tracked harmonic's steady amplitude abar, theta in rad); levels = per id, pitch "
                   "and recording (layer.rr) the trim in dB onto the level curve; balance = left minus right level "
                   "of every recording in dB; validation = the formant EQ against real recordings")
    if "model" in stages:
        cal["model"] = fit_model()
        cal["balance"] = fit_balance()
        cal.pop("levels", None)
        save(cal)
    solo.set_solo_cal(cal)
    if "shock" in stages:
        res = fit_shock()
        cal["shock"] = res["zones"]
        cal["shock_report"] = res["report"]
        cal.pop("levels", None)
        save(cal)
    if "levels" in stages:
        cal.pop("levels", None)
        save(cal)                       # the workers read the file
        cal["levels"] = fit_levels()
        save(cal)
    solo.set_solo_cal(cal)
    if "marcato" in stages and "levels" not in stages:
        fit_marcato(cal)
        save(cal)
    if "validate" in stages:
        cal["validation"] = validate()
        save(cal)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
