"""How a clarinet's spectrum and attack change with its dynamic: measured, stored in dyn_model.json, and used to MAKE
the dynamics of the bass clarinet, which was recorded at ff only (v7).

    python music/instruments/woodwinds/woodwinds_dynmodel.py          # measure, fit, check -> dyn_model.json (~1 min)

The reference is TinySOL's B flat clarinet (Ircam, CC BY 4.0; `core.paths.library("tinysol")`): every semitone D3-G6
at pp, mf and ff, 126 notes. Nothing of it is played: it is measured, and only the numbers below are kept. Rendering
the bass clarinet needs dyn_model.json, not TinySOL.

What is measured per note: the level of every harmonic (peak within 3 % of k f0 over the steady part), its loudness
(median momentary loudness, LUFS) and the time its attack takes from -20 dB to -3 dB of the steady level.

The model. Two notes of one key differ by x dB of loudness (x = L_ff - L, so x = 0 is the ff note). Harmonic k then
changes, relative to the fundamental, by

    delta(key, k, x) = a min(x, 12) + b max(x - 12, 0)      (dB; the fundamental: 0)

two slopes that meet 12 dB under ff, where the measured mf lies (a quadratic through the same points, tried first,
made the mf 13 % too dark: a clarinet's upper harmonics fall slowly from ff to mf and fast below it),
fitted by weighted least squares through the (mf, ff) and (pp, ff) pairs of the keys around `key` (Gaussian, sigma 2.5
semitones) and the harmonics around k (sigma 0.18 octave), weighted by the harmonic's amplitude at ff, so the strong
harmonics decide (in the chalumeau the even harmonics lie 15-40 dB under the odd ones and count for little). It is
tabulated on a grid of key x harmonic number x loudness step, limited to -40..+6 dB, and from the fourth harmonic up a
harmonic never falls less than the one below it. Measured on TinySOL: mf lies 12 dB and pp 27 dB under ff (medians),
and at pp the third harmonic is 20-27 dB, the fifth 30-50 dB further down than the fundamental.

How the bass clarinet uses it (instrument.BassClarinet): a bass clarinet is a clarinet an octave lower with the same
fingerings, so the note p takes the row of the clarinet's key p + 12 by harmonic NUMBER; x is how far the note's
dynamic lies under the recording's ff on the instrument's own loudness curve. The colour follows the level exactly as
it does on the measured clarinet: 12 dB under ff sounds like its mf, 27 dB like its pp.

The checks written into dyn_model.json: each key predicted from the others (leave one out), and the model applied to
the three recorded layers of this folder's own clarinet (VSCO 2 CE: another instrument, player and room).
"""
from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

MODEL = HERE / "dyn_model.json"
KAPPA = np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 24, 28, 32, 40, 48, 64, 80], dtype=float)
XGRID = np.arange(0.0, 30.01, 3.0)            # dB under ff
LIMITS = (-40.0, 6.0)                          # dB: deepest cut, largest lift (the lift only on harmonics 2-3)
SIG_KEY, SIG_OCT = 2.5, 0.18
XKNEE = 12.0                                   # dB under ff where the two slopes meet (TinySOL's mf: 11.9 dB)


# ------------------------------------------------------------------------------------------- runtime
class DynModel:
    """delta(key, kappa, x): dB by which the partial at kappa x f0 changes, relative to the fundamental, when a
    clarinet plays the note `key` (sounding pitch of the B flat clarinet) x dB under its ff."""

    def __init__(self, d: dict):
        self.keys = np.asarray(d["keys"], dtype=float)
        self.lk = np.log2(np.asarray(d["kappa"], dtype=float))
        self.x = np.asarray(d["x"], dtype=float)
        self.tab = np.asarray(d["delta"], dtype=float)          # (key, x, kappa)
        self.att_x = np.asarray(d["attack"]["x"], dtype=float)
        self.att_s = np.asarray(d["attack"]["s"], dtype=float)

    def delta(self, key: float, kappa, x: float) -> np.ndarray:
        k = float(np.clip(key, self.keys[0], self.keys[-1]))
        i = min(int(np.searchsorted(self.keys, k, side="right")) - 1, len(self.keys) - 2)
        fk = (k - self.keys[i]) / (self.keys[i + 1] - self.keys[i])
        xx = float(np.clip(x, self.x[0], self.x[-1]))
        j = min(int(np.searchsorted(self.x, xx, side="right")) - 1, len(self.x) - 2)
        fx = (xx - self.x[j]) / (self.x[j + 1] - self.x[j])
        row = ((1 - fk) * (1 - fx) * self.tab[i, j] + (1 - fk) * fx * self.tab[i, j + 1]
               + fk * (1 - fx) * self.tab[i + 1, j] + fk * fx * self.tab[i + 1, j + 1])
        lq = np.log2(np.maximum(np.asarray(kappa, dtype=float), 1.0))
        return np.interp(lq, self.lk, row)

    def attack(self, x: float) -> float:
        """Seconds a tongued attack takes from -20 dB to -3 dB of its steady level, x dB under ff."""
        return float(np.interp(x, self.att_x, self.att_s))


@lru_cache(maxsize=None)
def load() -> DynModel:
    return DynModel(json.loads(MODEL.read_text(encoding="utf-8")))


# ------------------------------------------------------------------------------------------- measurement
def _harm_abs(m: np.ndarray, f0: float, kmax: int = 80, fmax: float = 12000.0) -> tuple[list, list]:
    """(level of harmonics 1..K in dB, level of the noise between them: the median bin from (k - 0.5) f0 to
    (k + 0.5) f0 outside +-20 %)."""
    from core import SR
    n = len(m)
    nfft = 1 << int(np.ceil(np.log2(n)) + 1)
    w = np.hanning(n)
    sp = np.abs(np.fft.rfft(m * w, nfft)) ** 2 / (w.sum() ** 2) * 4
    fq = np.fft.rfftfreq(nfft, 1 / SR)
    out, noise = [], []
    for k in range(1, kmax + 1):
        f = k * f0
        if f > fmax:
            break
        a, b = np.searchsorted(fq, f * 0.97), np.searchsorted(fq, f * 1.03)
        out.append(10 * np.log10(float(sp[a:b].max()) + 1e-30))
        bg = sp[(fq > (k - 0.5) * f0) & (fq < (k + 0.5) * f0) & (np.abs(fq - k * f0) > 0.2 * f0)]
        noise.append(10 * np.log10(float(np.median(bg)) + 1e-30))
    return out, noise


def measure_reference() -> list[dict]:
    """TinySOL's B flat clarinet: one row per note (key, dynamic, loudness, harmonic levels, noise, attack time)."""
    from core import SR
    from core.analysis import loudness_curve
    from core.paths import library
    from core.samples import load_sample
    from core.theory import midi_to_hz, name_to_midi
    from woodwinds_calib import env_db, mono, pitch_track
    rows = []
    for f in sorted((library("tinysol") / "Winds" / "Clarinet_Bb" / "ordinario").glob("*.wav")):
        mt = re.match(r"ClBb-ord-([A-G]#?\d)-(pp|mf|ff)-", f.name)
        if not mt:
            continue
        key = name_to_midi(mt.group(1))
        x = load_sample(f)
        m = mono(x)
        e = env_db(m)
        emax = e.max()
        on = int(np.argmax(e > emax - 20)) * 0.01
        end = np.nonzero(e > emax - 6)[0][-1] * 0.01
        s0, s1 = on + 0.3, max(on + 0.8, min(end - 0.2, on + 1.8))
        t, c, lv = pitch_track(m, midi_to_hz(key), s0, s1)
        good = np.isfinite(c) & (lv > lv.max() - 20)
        cents = float(np.mean(c[good])) if good.sum() else 0.0
        h, nz = _harm_abs(m[int(s0 * SR):int(s1 * SR)], midi_to_hz(key + cents / 100))
        tl, lk = loudness_curve(x, 0.4, 0.05)
        e5 = env_db(m, 0.005)
        steady = float(np.median(e5[e5 > e5.max() - 12]))
        att = float((np.argmax(e5 > steady - 3) - np.argmax(e5 > steady - 20)) * 0.005)
        rows.append({"key": key, "dyn": mt.group(2), "cents": round(cents, 1), "attack": round(att, 3),
                     "lufs": round(float(np.median(lk[(tl >= s0) & (tl <= s1)])), 2),
                     "harm": [round(v, 1) for v in h], "noise": [round(v, 1) for v in nz]})
    return rows


def _pairs(rows: list[dict]) -> list[dict]:
    """Per key and soft dynamic: x (dB under ff), the change of every harmonic relative to the fundamental, and the
    weight of each (the harmonic's amplitude at ff; 0.3 of it where the soft harmonic is within 6 dB of the noise:
    its true level is lower still)."""
    by: dict = {}
    for r in rows:
        by.setdefault(r["key"], {})[r["dyn"]] = r
    out = []
    for key in sorted(by):
        if len(by[key]) < 3:
            continue
        ff = by[key]["ff"]
        hf = np.asarray(ff["harm"])
        for dyn in ("mf", "pp"):
            r = by[key][dyn]
            n = min(len(hf), len(r["harm"]))
            h, nz = np.asarray(r["harm"][:n]), np.asarray(r["noise"][:n])
            d = (h - h[0]) - (hf[:n] - hf[0])
            w = 10 ** ((hf[:n] - hf[:n].max()) / 20.0) * np.where(h > nz + 6.0, 1.0, 0.3)
            out.append({"key": key, "dyn": dyn, "x": ff["lufs"] - r["lufs"], "delta": d, "w": w, "ff": hf[:n], "soft": h})
    return out


def fit(pairs: list[dict], skip_key: int | None = None, keys=None) -> np.ndarray:
    """The table delta[key, x, kappa] (module doc). skip_key: leave that key's notes out (the check)."""
    keys = np.arange(50, 92, dtype=float) if keys is None else np.asarray(keys, dtype=float)
    P, K, X, D, W = [], [], [], [], []
    for pr in pairs:
        if pr["key"] == skip_key:
            continue
        n = len(pr["delta"])
        P.append(np.full(n, pr["key"])); K.append(np.log2(np.arange(1, n + 1)))
        X.append(np.full(n, pr["x"])); D.append(pr["delta"]); W.append(pr["w"])
    P, K, X, D, W = (np.concatenate(a) for a in (P, K, X, D, W))
    tab = np.zeros((len(keys), len(XGRID), len(KAPPA)))
    for i, g in enumerate(keys):
        wk = W * np.exp(-0.5 * ((P - g) / SIG_KEY) ** 2)
        for q, kap in enumerate(KAPPA):
            if kap == 1:
                continue
            w = wk * np.exp(-0.5 * ((K - np.log2(kap)) / SIG_OCT) ** 2)
            sel = w > 1e-6 * w.max()
            A = np.stack([np.minimum(X[sel], XKNEE), np.maximum(X[sel] - XKNEE, 0.0)], axis=1) * np.sqrt(w[sel])[:, None]
            c, *_ = np.linalg.lstsq(A, D[sel] * np.sqrt(w[sel]), rcond=None)
            tab[i, :, q] = c[0] * np.minimum(XGRID, XKNEE) + c[1] * np.maximum(XGRID - XKNEE, 0.0)
    tab = np.clip(tab, LIMITS[0], LIMITS[1])
    tab[:, :, 3:] = np.minimum(tab[:, :, 3:], 0.0)              # a lift only on harmonics 2 and 3
    for q in range(4, len(KAPPA)):                              # from the 4th up: never less than the one below
        tab[:, :, q] = np.minimum(tab[:, :, q], tab[:, :, q - 1])
    return tab


def _centroid(level_db: np.ndarray) -> float:
    p = 10 ** (np.asarray(level_db) / 10)
    return float((np.arange(1, len(p) + 1) * p).sum() / p.sum())


def _score(pred: np.ndarray, pr: dict) -> tuple[float, float, float]:
    """(power-weighted rms error in dB of the predicted soft spectrum, harmonic centroid predicted / measured,
    harmonic centroid of the ff note / measured: what no model would give)."""
    n = len(pr["delta"])
    meas = pr["ff"] - pr["ff"][0] + pr["delta"]
    est = pr["ff"] - pr["ff"][0] + pred[:n]
    w = 10 ** (np.maximum(meas, est) / 10)
    rms = float(np.sqrt((w * (est - meas) ** 2).sum() / w.sum()))
    return rms, _centroid(est) / _centroid(meas), _centroid(pr["ff"]) / _centroid(meas)


def check_leave_one_out(pairs: list[dict]) -> dict:
    keys = np.arange(50, 92, dtype=float)
    res = {"mf": [], "pp": []}
    for key in sorted({p["key"] for p in pairs}):
        m = DynModel({"keys": keys.tolist(), "kappa": KAPPA.tolist(), "x": XGRID.tolist(),
                      "delta": fit(pairs, skip_key=key).tolist(), "attack": {"x": [0, 1], "s": [0, 0]}})
        for pr in pairs:
            if pr["key"] == key:
                res[pr["dyn"]].append(_score(m.delta(key, np.arange(1, len(pr["delta"]) + 1), pr["x"]), pr))
    out = {}
    for dyn, rs in res.items():
        r = np.array(rs)
        out[dyn] = {"notes": len(r), "rms_db_median": round(float(np.median(r[:, 0])), 1),
                    "centroid_ratio_median": round(float(np.exp(np.median(np.log(r[:, 1])))), 2),
                    "centroid_ratio_p10_p90": [round(float(np.exp(np.percentile(np.log(r[:, 1]), q))), 2) for q in (10, 90)],
                    "centroid_ratio_without_model_median": round(float(np.exp(np.median(np.log(r[:, 2])))), 2)}
    return out


def check_vsco(model: DynModel) -> dict:
    """The model on this folder's own clarinet (VSCO 2 CE, three recorded layers on eleven keys): the loud take's
    spectrum moved to the loudness of the two softer takes, against what those takes really are. x is the difference
    of the raw files' loudness (calibration.json, lufs_early); keys whose layers lie under 3 dB apart are left out."""
    from woodwinds_calib import set_regions
    cal = json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))["samples"]
    by: dict = {}
    for r in set_regions("clar_sus"):
        c = cal[f"clar_sus/{r.sample.name}"]
        by.setdefault(r.root_pitch, []).append((r.lovel, c["lufs_early"], np.asarray(c["harm_db"])))
    rs, xs = [], []
    for key, ls in sorted(by.items()):
        ls.sort(key=lambda a: a[0])
        loud = ls[-1]
        for lo in ls[:-1]:
            x = loud[1] - lo[1]
            if x < 3.0:
                continue
            n = min(len(loud[2]), len(lo[2]))
            pr = {"ff": loud[2][:n], "delta": (lo[2][:n] - lo[2][0]) - (loud[2][:n] - loud[2][0])}
            rs.append(_score(model.delta(key, np.arange(1, n + 1), x), pr))
            xs.append(x)
    r = np.array(rs)
    return {"pairs": len(r), "x_db_min_max": [round(min(xs), 1), round(max(xs), 1)],
            "rms_db_median": round(float(np.median(r[:, 0])), 1),
            "centroid_ratio_median": round(float(np.exp(np.median(np.log(r[:, 1])))), 2),
            "centroid_ratio_p10_p90": [round(float(np.exp(np.percentile(np.log(r[:, 1]), q))), 2) for q in (10, 90)],
            "centroid_ratio_without_model_median": round(float(np.exp(np.median(np.log(r[:, 2])))), 2)}


def main() -> None:
    rows = measure_reference()
    pairs = _pairs(rows)
    keys = np.arange(50, 92, dtype=float)
    tab = fit(pairs)
    x_mf = float(np.median([p["x"] for p in pairs if p["dyn"] == "mf"]))
    x_pp = float(np.median([p["x"] for p in pairs if p["dyn"] == "pp"]))
    att = {d: float(np.median([r["attack"] for r in rows if r["dyn"] == d])) for d in ("ff", "mf", "pp")}
    data = {"doc": ("Written by woodwinds_dynmodel.py. How the harmonics of a B flat clarinet change with its dynamic, "
                    "measured on TinySOL (Ircam, CC BY 4.0; 126 notes: D3-G6 at pp, mf, ff). delta[key][x][kappa] = dB "
                    "by which the partial at kappa x f0 changes relative to the fundamental when the note `key` "
                    "(sounding) is played x dB (loudness) under its ff. attack = seconds from -20 dB to -3 dB of the "
                    "steady level (medians at ff, mf, pp). checks: each key predicted from the others, and the model "
                    "against the recorded layers of VSCO 2 CE's clarinet."),
            "keys": keys.tolist(), "kappa": KAPPA.tolist(), "x": XGRID.tolist(),
            "delta": np.round(tab, 2).tolist(),
            "attack": {"x": [0.0, round(x_mf, 1), round(x_pp, 1)], "s": [round(att[d], 3) for d in ("ff", "mf", "pp")]},
            "reference": {"notes": len(rows), "x_mf_db_median": round(x_mf, 1), "x_pp_db_median": round(x_pp, 1),
                          "x_pp_db_min_max": [round(min(p["x"] for p in pairs if p["dyn"] == "pp"), 1),
                                              round(max(p["x"] for p in pairs if p["dyn"] == "pp"), 1)],
                          "lufs_median": {d: round(float(np.median([r["lufs"] for r in rows if r["dyn"] == d])), 1)
                                          for d in ("pp", "mf", "ff")}}}
    model = DynModel(data)
    data["checks"] = {"leave_one_key_out": check_leave_one_out(pairs), "vsco_clarinet_layers": check_vsco(model)}
    lines = ["{"]
    for k, v in data.items():
        if k == "delta":
            lines.append(' "delta": [')
            for i, kt in enumerate(v):
                lines.append("  [" + ", ".join(json.dumps(r, separators=(",", ":")) for r in kt) + "]" + ("," if i < len(v) - 1 else ""))
            lines.append(" ],")
        else:
            lines.append(f" {json.dumps(k)}: {json.dumps(v)}" + ("," if k != "checks" else ""))
    lines.append("}")
    MODEL.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    load.cache_clear()
    print(f"written {MODEL.name}: {len(rows)} notes; mf {x_mf:.1f} dB and pp {x_pp:.1f} dB under ff; attack "
          f"{att['ff'] * 1000:.0f} / {att['mf'] * 1000:.0f} / {att['pp'] * 1000:.0f} ms (ff / mf / pp)")
    print("checks:", json.dumps(data["checks"], indent=1))
    np.set_printoptions(linewidth=220, precision=0, suppress=True)
    for key in (50, 57, 62, 67, 72, 77, 82, 88):
        for x in (12.0, 27.0):
            print(f" key {key} x {x:4.0f} dB, harmonics 1-16: " + " ".join(f"{v:5.0f}" for v in model.delta(key, np.arange(1, 17), x)))


if __name__ == "__main__":
    main()
