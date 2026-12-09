"""Calibration of the harpsichord -> calibration.json (committed) and the tuned cache (git-ignored).

    python music/instruments/harpsichord/harpsichord_calibrate.py          # all stages, about 3 min

1 measure  every recording at its source rate: the string's fundamental and inharmonicity (harpsichord_lib.
           partial_fit around the pitch the file name gives + 12), so tune_cents = minus its distance from equal
           temperament at A4 = 440; the stereo image over the first 1.5 s (K-weighted): left/right balance,
           correlation, and from them the three gains of harpsichord_cache.condition; every release recording's
           level and decay.
2 keys     the key table of every model and choir: which recording a key plays (the nearest string; a tie takes
           the lower one, shifted up), by how many semitones, and which release recording.
3 tune     each key is rendered as the instrument plays it and read with the CONTRACT's measure
           (core.analysis.measure_f0, 0.12..2 s of a held note). A key that has its own recording gets the
           remainder baked into that recording (the cache is rebuilt, up to 3 passes); a shifted key keeps a
           fine_cents entry.
4 level    each key rendered at velocity 96, 2 s: its momentary-max loudness -> gain_db. Every 8' choir is
           brought to -20 LUFS on every key; a 4' choir keeps the level it was recorded at against its own 8'
           (the instrument's real balance of its stops). A correction is limited to +-6 dB around the choir's
           median, so strings that are weak by nature (the top of a 4') stay weaker, and to a velocity-127 peak
           of -3.5 dBFS. Release recordings keep their recorded relation to their string, pulled into
           -6 .. +2 dB of the choir's median release level (one clattering key does not stick out); a choir whose
           releases were recorded louder against their notes than the main instrument's is lowered to that level
           (the Flemish releases were 7 and 10 dB louder: a re-swell after the note-off by the contract's measure).
5 report   the numbers the README quotes ("measured").
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max, measure_f0, peak_db  # noqa: E402
from core.dsp import biquad  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import harpsichord_cache as HC  # noqa: E402
import harpsichord_lib as HL  # noqa: E402

CORR_FLOOR = 0.30          # least K-weighted left/right correlation of a conditioned sustain
TARGET_LUFS = -20.0
GAIN_WINDOW_DB = 6.0       # a key's gain stays within this of its choir's median gain
PEAK_127_DBFS = -3.5
REL_WINDOW_DB = (-6.0, 2.0)
MODEL_RANGE = {}           # filled from the recordings: lowest .. highest KEY that has a string within 1 semitone


def kweight(x: np.ndarray, sr: int) -> np.ndarray:
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, sr), biquad("highpass", 38.0, 0.5, 0.0, sr)])
    return signal.sosfilt(sos, x, axis=0)


def env_db(m: np.ndarray, sr: int, win: float = 0.02, hop: float = 0.005):
    w, h = int(win * sr), int(hop * sr)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    st = np.arange(0, max(1, len(m) - w + 1), h)
    return st / sr, 10 * np.log10((c[np.minimum(st + w, len(m))] - c[st]) / w + 1e-20)


# ------------------------------------------------------------------------------------------------ 1 measure
def measure(s: dict) -> dict:
    x, sr = HL.read_src(HL.lib_root(s["model"]) / s["file"])
    m = x.mean(axis=1)
    out = dict(s)
    out.update({"sr": sr, "src_s": round(len(x) / sr, 3), "raw_peak_dbfs": round(20 * np.log10(np.abs(x).max() + 1e-12), 2)})
    if s["kind"] == "rel":
        t, e = env_db(m, sr)
        i = int(np.argmax(e))
        out["raw_env_peak_db"] = round(float(e[i]), 2)
        d20 = np.nonzero(e[i:] < e[i] - 20.0)[0]
        out["decay_t60_s"] = round(float(3.0 * (t[i + d20[0]] - t[i])), 3) if len(d20) else None
        return out
    on = int(np.argmax(np.abs(m) > 0.05 * np.abs(m).max()))
    fit = HL.partial_fit(m, sr, midi_to_hz(s["sound"]), on / sr + 0.08, on / sr + 1.6, search_cents=95.0)
    cents = 1200 * np.log2(fit["f0"] / midi_to_hz(s["sound"]))
    seg = kweight(x[on: on + int(1.5 * sr)], sr)
    pl, pr = float(np.mean(seg[:, 0] ** 2)), float(np.mean(seg[:, 1] ** 2))
    corr = float(np.dot(seg[:, 0], seg[:, 1]) / (np.sqrt(pl * pr) * len(seg) + 1e-30))
    c = abs(corr)
    cap = HL.MODELS[s["model"]]["rumble_hp_hz"]
    hp = round(min(0.5 * midi_to_hz(s["sound"]), cap), 2) if cap else 0.0
    side = 1.0 if c >= CORR_FLOOR else float(np.sqrt(((1 + c) / (1 - c)) / ((1 + CORR_FLOOR) / (1 - CORR_FLOOR))))
    out.update({"f0_hz": round(fit["f0"], 4), "B": float(f"{fit['B']:.3e}"), "partials": fit["n"], "h1_rel_db": round(fit["h1_rel_db"], 1),
                "raw_cents": round(float(cents), 2), "tune_cents": round(float(-cents), 2),
                "raw_lufs": round(lufs_m(x, sr), 2), "raw_lr_db": round(10 * np.log10(pl / pr), 2), "raw_corr": round(corr, 3),
                "bal_db": round(10 * np.log10(pl / pr), 2), "flip": bool(corr < 0), "side": round(side, 4), "hp_hz": hp})
    return out


def lufs_m(x: np.ndarray, sr: int) -> float:
    z = (kweight(x, sr) ** 2).sum(axis=1)
    w = int(0.4 * sr)
    if len(z) < w:
        z = np.concatenate([z, np.zeros(w - len(z))])
    c = np.concatenate([[0.0], np.cumsum(z)])
    st = np.arange(0, len(z) - w + 1, int(0.05 * sr))
    return float(-0.691 + 10 * np.log10(np.maximum((c[st + w] - c[st]) / w, 1e-20)).max())


# ------------------------------------------------------------------------------------------------ 2 keys
def key_tables(samples: dict) -> tuple[dict, dict]:
    keys, ranges = {}, {}
    for model, md in HL.MODELS.items():
        lo, hi = -1, 999
        for choir, c in md["choirs"].items():
            snd = sorted(r["sound"] for r in samples.values() if r["model"] == model and r["choir"] == choir and r["kind"] == "sus")
            lo, hi = max(lo, snd[0] - c["transpose"]), min(hi, snd[-1] - c["transpose"])
        ranges[model] = [lo, hi]
        for choir, c in md["choirs"].items():
            sus = sorted(r["sound"] for r in samples.values() if r["model"] == model and r["choir"] == choir and r["kind"] == "sus")
            rel = sorted(r["sound"] for r in samples.values() if r["model"] == model and r["choir"] == choir and r["kind"] == "rel")
            tab = {}
            for k in range(lo, hi + 1):
                snd = k + c["transpose"]
                a = min(sus, key=lambda r: (abs(r - snd), r))
                b = min(rel, key=lambda r: (abs(r - snd), r))
                tab[k] = {"sus": f"{model}/{choir}/sus/{a}", "shift": snd - a, "fine_cents": 0.0, "gain_db": 0.0,
                          "rel": f"{model}/{choir}/rel/{b}", "rel_shift": snd - b, "rel_gain_db": 0.0}
            keys[f"{model}/{choir}"] = tab
    return keys, ranges


# ------------------------------------------------------------------------------------------------ 3, 4
def make(cal: dict):
    import instrument as HI
    HC.forget()
    return HI.Harpsichord(calibrating=True, cal=cal)


def each_key(cal: dict):
    for ch, tab in cal["keys"].items():
        model, choir = ch.split("/")
        reg = next(r for r, cs in HL.MODELS[model]["registers"].items() if cs == [choir])
        for k in sorted(tab):
            yield ch, model, choir, reg, k, tab[k]


def read_pitch(inst, model, reg, k, sounding) -> float:
    y = inst.render([NoteEvent(k, 0.0, 2.0, 96, "sustain", params={"model": model, "register": reg, "release": False})], seed=1)
    return float(measure_f0(y, midi_to_hz(sounding), t0=0.12, t1=2.0)["cents"])


def tune(cal: dict) -> dict:
    log = {}
    for it in range(3):                                   # keys that own a recording: bake the remainder in
        inst = make(cal)
        worst = 0.0
        for ch, model, choir, reg, k, ent in each_key(cal):
            if ent["shift"] != 0:
                continue
            c = read_pitch(inst, model, reg, k, k + HL.MODELS[model]["choirs"][choir]["transpose"])
            log.setdefault(ch, {}).setdefault(k, []).append(round(c, 2))
            worst = max(worst, abs(c))
            if abs(c) > 0.3:
                rec = cal["samples"][ent["sus"]]
                rec["tune_cents"] = round(rec["tune_cents"] - c, 2)
        print(f"  tune pass {it + 1}: worst reading {worst:.2f} cents")
        if worst <= 0.6:
            break
    for r in cal["samples"].values():                     # a release takes the tuning of its own string
        if r["kind"] == "rel":
            sus = cal["samples"].get(f"{r['model']}/{r['choir']}/sus/{r['sound']}")
            if sus is None:
                near = min((q for q in cal["samples"].values() if q["kind"] == "sus" and q["model"] == r["model"] and q["choir"] == r["choir"]),
                           key=lambda q: abs(q["sound"] - r["sound"]))
                sus = near
            r["tune_cents"] = sus["tune_cents"]
    inst = make(cal)
    for ch, model, choir, reg, k, ent in each_key(cal):   # shifted keys: a fine correction, twice
        if ent["shift"] == 0:
            continue
        for _ in range(2):
            c = read_pitch(inst, model, reg, k, k + HL.MODELS[model]["choirs"][choir]["transpose"])
            if abs(c) <= 0.3:
                break
            ent["fine_cents"] = round(ent["fine_cents"] - c, 2)
    return log


def level(cal: dict) -> None:
    inst = make(cal)
    raw_med = {}
    for model, md in HL.MODELS.items():
        for choir in md["choirs"]:
            raw_med[f"{model}/{choir}"] = float(np.median([r["raw_lufs"] for r in cal["samples"].values()
                                                            if r["model"] == model and r["choir"] == choir and r["kind"] == "sus"]))
    cal["choir_level_db"] = {}
    for ch, tab in cal["keys"].items():
        model, choir = ch.split("/")
        reg = next(r for r, cs in HL.MODELS[model]["registers"].items() if cs == [choir])
        first = next(iter(HL.MODELS[model]["choirs"]))                     # the model's 8'
        off = 0.0 if choir == first else raw_med[ch] - raw_med[f"{model}/{first}"]
        cal["choir_level_db"][ch] = round(off, 2)
        meas, peaks = {}, {}
        for k, ent in tab.items():
            ent["gain_db"], ent["rel_gain_db"] = 0.0, 0.0
        for k in sorted(tab):
            y = inst.render([NoteEvent(k, 0.0, 2.0, 96, "sustain", params={"model": model, "register": reg, "release": False})], seed=2)
            meas[k], peaks[k] = lufs_momentary_max(y), peak_db(y)
        want = {k: TARGET_LUFS + off - meas[k] for k in tab}
        med = float(np.median(list(want.values())))
        for k, ent in tab.items():
            g = float(np.clip(want[k], med - GAIN_WINDOW_DB, med + GAIN_WINDOW_DB))
            g = min(g, PEAK_127_DBFS - inst.level_db(127) - peaks[k])       # headroom of a single velocity-127 note
            ent["gain_db"] = round(g, 2)
        # releases: the recorded relation to the string, pulled toward the choir's median release level; and no
        # choir's median above the main instrument's (the first choir calibrated: 25..26 dB under its note)
        lv = {}
        for k, ent in tab.items():
            x = np.asarray(HC.load(ent["rel"], cal["samples"])[: int(0.5 * SR)], dtype=np.float64).mean(axis=1)
            lv[k] = float(env_db(x, SR)[1].max()) + ent["gain_db"]
        medr = float(np.median(list(lv.values())))
        ceil = cal.setdefault("release_level", {}).setdefault("ceiling_dbfs", round(medr, 2))
        down = min(0.0, ceil - medr)
        cal["release_level"][ch] = {"recorded_median_dbfs": round(medr, 2), "lowered_db": round(down, 2)}
        for k, ent in tab.items():
            ent["rel_gain_db"] = round(ent["gain_db"] + down + float(np.clip(lv[k], medr + REL_WINDOW_DB[0], medr + REL_WINDOW_DB[1])) - lv[k], 2)


# ------------------------------------------------------------------------------------------------ 5 report
def report(cal: dict, tune_log: dict) -> dict:
    inst = make(cal)
    rep = {}
    for ch, tab in cal["keys"].items():
        model, choir = ch.split("/")
        reg = next(r for r, cs in HL.MODELS[model]["registers"].items() if cs == [choir])
        tr = HL.MODELS[model]["choirs"][choir]["transpose"]
        sus = [r for r in cal["samples"].values() if r["model"] == model and r["choir"] == choir and r["kind"] == "sus"]
        rel = [r for r in cal["samples"].values() if r["model"] == model and r["choir"] == choir and r["kind"] == "rel"]
        raw_c = np.array([r["raw_cents"] for r in sus])
        cents, lufs, mono, corr, lr = [], [], [], [], []
        for k in sorted(tab):
            y = inst.render([NoteEvent(k, 0.0, 2.0, 96, "sustain", params={"model": model, "register": reg, "release": False})], seed=2)
            cents.append(measure_f0(y, midi_to_hz(k + tr), t0=0.12, t1=2.0)["cents"])
            lufs.append(lufs_momentary_max(y))
            mid = y.mean(axis=1, keepdims=True)
            mono.append(lufs_momentary_max(np.repeat(mid, 2, axis=1)) - lufs[-1])
            z = kweight(y[: int(1.5 * SR)].astype(np.float64), SR)
            corr.append(float(np.dot(z[:, 0], z[:, 1]) / np.sqrt(np.dot(z[:, 0], z[:, 0]) * np.dot(z[:, 1], z[:, 1]))))
            lr.append(float(10 * np.log10(np.mean(z[:, 0] ** 2) / np.mean(z[:, 1] ** 2))))
        gains = np.array([tab[k]["gain_db"] for k in sorted(tab)])
        raw_corr = np.array([r["raw_corr"] for r in sus])
        raw_lr = np.array([r["raw_lr_db"] for r in sus])
        d = [r["decay_t60_s"] for r in rel if r.get("decay_t60_s")]
        rep[ch] = {
            "keys": [min(tab), max(tab)], "key_names": [midi_to_name(min(tab)), midi_to_name(max(tab))],
            "strings_recorded": len(sus), "releases_recorded": len(rel), "keys_shifted": int(sum(1 for k in tab if tab[k]["shift"] != 0)),
            "largest_shift_semitones": int(max(abs(tab[k]["shift"]) for k in tab)),
            "raw_cents": {"median": round(float(np.median(raw_c)), 2), "min": round(float(raw_c.min()), 2), "max": round(float(raw_c.max()), 2),
                          "std": round(float(raw_c.std()), 2), "a4_hz": round(float(440 * 2 ** (np.median(raw_c) / 1200)), 2),
                          "outside_5": int((np.abs(raw_c) > 5).sum())},
            "cents_as_played": {"worst": round(float(np.max(np.abs(cents))), 2), "std": round(float(np.std(cents)), 2)},
            "raw_lufs": {"median": round(float(np.median([r["raw_lufs"] for r in sus])), 2), "min": min(r["raw_lufs"] for r in sus),
                         "max": max(r["raw_lufs"] for r in sus), "std": round(float(np.std([r["raw_lufs"] for r in sus])), 2)},
            "lufs_as_played": {"median": round(float(np.median(lufs)), 2), "min": round(float(min(lufs)), 2), "max": round(float(max(lufs)), 2)},
            "gain_db": {"median": round(float(np.median(gains)), 2), "min": float(gains.min()), "max": float(gains.max()),
                        "at_window_edge": int((np.abs(gains - np.median(gains)) > GAIN_WINDOW_DB - 0.02).sum())},
            "raw_corr": {"median": round(float(np.median(raw_corr)), 3), "min": float(raw_corr.min()), "max": float(raw_corr.max()),
                         "negative": int((raw_corr < 0).sum())},
            "raw_lr_db": {"min": float(raw_lr.min()), "max": float(raw_lr.max()), "std": round(float(raw_lr.std()), 2),
                          "trend_db_per_octave": round(float(np.polyfit([r["sound"] for r in sus], raw_lr, 1)[0] * 12), 2)},
            "side_gain": {"min": min(r["side"] for r in sus), "below_1": int(sum(1 for r in sus if r["side"] < 1))},
            "corr_as_played": {"median": round(float(np.median(corr)), 3), "min": round(float(min(corr)), 3)},
            "lr_db_as_played": {"min": round(float(min(lr)), 2), "max": round(float(max(lr)), 2)},
            "mono_minus_stereo_lu": {"median": round(float(np.median(mono)), 2), "min": round(float(min(mono)), 2), "max": round(float(max(mono)), 2)},
            "release_decay_t60_s": {"median": round(float(np.median(d)), 3) if d else None, "n": len(d)},
            "tune_passes": max((len(v) for v in tune_log.get(ch, {}).values()), default=0),
        }
    # the damper: decay of the release recordings by octave of the sounding string (main model)
    fit = {}
    for r in cal["samples"].values():
        if r["kind"] == "rel" and r["model"] == "main" and r.get("decay_t60_s"):
            fit.setdefault((r["sound"] - 29) // 12, []).append(r["decay_t60_s"])
    cal["damper_fit"] = {f"{midi_to_name(29 + 12 * o)}..": {"median_t60_s": round(float(np.median(v)), 3), "n": len(v)} for o, v in sorted(fit.items())}
    return rep


def main() -> None:
    t0 = time.time()
    inv = HL.inventory()
    print(f"measuring {len(inv)} recordings ...")
    samples = {HL.sample_id(s): measure(s) for s in inv}
    bad = [k for k, r in samples.items() if r["kind"] == "sus" and abs(r["raw_cents"]) > 60]
    if bad:
        raise SystemExit(f"recordings more than 60 cents from their name + 12: {bad}")
    keys, ranges = key_tables(samples)
    cal = {"about": "harpsichord calibration (python music/instruments/harpsichord/harpsichord_calibrate.py). sound = MIDI pitch a "
                    "recording sounds; tune_cents re-tunes it to equal temperament at A4 = 440; bal_db / flip / side = stereo "
                    "conditioning (harpsichord_cache.condition); keys = what each key of each model/choir plays.",
           "corr_floor": CORR_FLOOR, "target_lufs": TARGET_LUFS, "ranges": ranges, "samples": samples, "keys": keys}
    for r in samples.values():
        r.setdefault("tune_cents", 0.0)
    for r in samples.values():                             # first guess for the releases: their string's tuning
        if r["kind"] == "rel":
            sus = samples.get(f"{r['model']}/{r['choir']}/sus/{r['sound']}")
            r["tune_cents"] = sus["tune_cents"] if sus else 0.0
    print(f"ranges {ranges}; tuning ({time.time() - t0:.0f} s) ...")
    log = tune(cal)
    print(f"levels ({time.time() - t0:.0f} s) ...")
    level(cal)
    print(f"report ({time.time() - t0:.0f} s) ...")
    cal["measured"] = report(cal, log)
    cal["keys"] = {ch: {str(k): v for k, v in tab.items()} for ch, tab in cal["keys"].items()}
    HL.CALIB_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    HC.forget()
    print(f"cache: {HC.prune(cal['samples'])} stale files removed")
    for ch, m in cal["measured"].items():
        print(f"\n== {ch}: keys {m['key_names']} ({m['strings_recorded']} strings, {m['keys_shifted']} keys shifted, at most {m['largest_shift_semitones']} st)")
        print(f"   tuning raw: {m['raw_cents']}  -> as played: {m['cents_as_played']} ({m['tune_passes']} passes)")
        print(f"   level raw: {m['raw_lufs']} -> as played: {m['lufs_as_played']}; gain {m['gain_db']}")
        print(f"   stereo raw: corr {m['raw_corr']} L-R {m['raw_lr_db']}; side {m['side_gain']} -> corr {m['corr_as_played']} L-R {m['lr_db_as_played']}; mono-stereo {m['mono_minus_stereo_lu']}")
        print(f"   releases: {m['releases_recorded']}, decay T60 {m['release_decay_t60_s']}")
    print("damper fit (main):", cal["damper_fit"])
    print("release levels:", cal["release_level"])
    print(f"choir levels {cal['choir_level_db']}; {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
