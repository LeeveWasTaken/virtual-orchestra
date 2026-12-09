"""Solo strings: builds calibration.json (the takes of both instruments, conditioned and measured).

    python music/instruments/solo_strings/solo_strings_calib.py          # ~6 min, 2 processes; fills the cache

Reads inventory.json (solo_strings_inventory.py), conditions every take (solo_strings_cond: the audio goes to
`music/.cache/solo_strings/`) and writes what the engine needs to know about each one, plus three things measured
on the sources: how the TinySOL players vibrate (the engine's vibrato targets), how their notes ring out, and the
EQ that turns a cello pluck played an octave up into a viola pluck.
Afterwards run solo_strings_levelcal.py: the level tables are measured through the engine.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
import solo_strings_cond as C  # noqa: E402
import solo_strings_dsp as D  # noqa: E402

OUT = HERE / "calibration.json"
OPEN = {"viola_solo": {"1c": 69, "2c": 62, "3c": 55, "4c": 48}}       # TinySOL's string names: 1c is the top string
# The cello's wolf note. The forte down-bow on F#3 growls: partials at 0.54, 0.86, 1.14, 1.43 ... x the fundamental,
# the one at 1.14 only 19.5 dB under the loudest harmonic (every other take of that key: 31 dB or more), 14.4 dB of
# the take's energy between its harmonics (median of the cello's takes: 30.8 dB). What lies between its harmonics is
# turned down by this many dB.
COMB = {"vc_sus_54_f_d": 16.0}


def raw_takes(inv: list[dict]) -> dict:
    cello = {"sus": [], "stac": [], "pizz": []}
    viola = {"sus": [], "pizz": []}
    for r in inv:
        if r["src"] == "bigcat" and r["art"] == "sus":
            cello["sus"].append({"name": f"vc_sus_{r['key']}_{r['dyn']}_{r['take']}", "lib": "bigcat_cello",
                                 "file": r["file"], "key": r["key"], "layer": r["dyn"], "var": r["take"],
                                 "onset": r["onset_s"], "end": min(r["usable_end_s"], r["seconds"] - 0.02),
                                 "attack": r["attack_s"] or 0.1})
            if cello["sus"][-1]["name"] in COMB:
                cello["sus"][-1]["comb"] = COMB[cello["sus"][-1]["name"]]
        elif r["src"] == "bigcat" and r["art"] == "stac":
            cello["stac"].append({"name": f"vc_stac_{r['key']}_{r['dyn']}_{r['take']}", "lib": "bigcat_cello",
                                  "file": r["file"], "key": r["key"], "layer": r["dyn"], "rr": int(r["take"])})
        elif r["src"] == "bigcat" and r["art"] == "pizz":
            cello["pizz"].append({"name": f"vc_pizz_{r['key']}_{r['take']}", "lib": "bigcat_cello", "file": r["file"],
                                  "key": r["key"], "layer": "mf", "rr": int(r["take"]), "onset": r["onset_s"]})
        elif r["src"] == "tinysol_va":
            viola["sus"].append({"name": f"va_sus_{r['key']}_{r['dyn']}_{r['take']}", "lib": "tinysol",
                                 "file": r["file"], "key": r["key"], "layer": r["dyn"], "var": r["take"],
                                 "open": r["key"] == OPEN["viola_solo"][r["take"]], "fix": r["fix"],
                                 "onset": r["onset_s"], "end": r["usable_end_s"], "attack": r["attack_s"] or 0.1,
                                 "hflat": True})
    return {"cello_solo": cello, "viola_solo": viola}


def _one(job: tuple) -> tuple:
    inst, kind, take = job
    _, meta = C.condition(kind, take)
    return inst, kind, {**take, **meta}


# ------------------------------------------------------------------------------------------ measured on the sources
def ltas(inv: list[dict], src: str) -> tuple[np.ndarray, np.ndarray]:
    """Long-term average spectrum (dB, 1/6-octave bands 80 Hz..12 kHz) of a TinySOL instrument: the mean over all
    mf and ff takes of each take's band levels relative to its own total."""
    from core.samples import load_sample
    fc = 80.0 * 2 ** (np.arange(0, 44) / 6.0)
    acc = []
    for r in inv:
        if r["src"] != src or r["dyn"] not in ("mf", "ff"):
            continue
        take = {"lib": "tinysol", "file": r["file"]}
        x = np.array(load_sample(C.src_path(take))[:, 0], dtype=np.float64)
        seg = x[int((r["onset_s"] + 0.4) * SR): int((r["usable_end_s"] - 0.2) * SR)]
        if len(seg) < 16384:
            continue
        f, p = signal.welch(seg, SR, nperseg=16384)
        tot = p.sum()
        acc.append([10 * np.log10(p[(f >= c / 2 ** (1 / 12)) & (f < c * 2 ** (1 / 12))].sum() / tot + 1e-12) for c in fc])
    return fc, np.mean(np.array(acc), axis=0)


def pizz_formant(inv: list[dict]) -> dict:
    """The EQ that makes a cello recording played an octave up sound like the viola, measured where both were
    recorded alike (TinySOL): viola spectrum at f minus cello spectrum at f / 2, their note sets being the same
    an octave apart. Mean removed over 200 Hz..5 kHz, smoothed over a third of an octave, within +-9 dB."""
    fc, va = ltas(inv, "tinysol_va")
    _, vc = ltas(inv, "tinysol_vc")
    d = va[6:] - vc[:-6]                               # 6 bands = one octave
    f = fc[6:]
    sel = (f >= 200) & (f <= 5000)
    d = d - d[sel].mean()
    d = np.convolve(np.pad(d, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
    return {"f": [round(float(v), 1) for v in f], "db": [round(float(v), 2) for v in np.clip(d, -9.0, 9.0)],
            "what": "viola LTAS(f) - cello LTAS(f/2), TinySOL mf+ff, dB"}


def vibrato_table(inv: list[dict]) -> dict:
    """How the TinySOL players vibrate (open strings left out): depth in cents (sine amplitude: sqrt 2 x the rms of
    the 3.5-9 Hz band of the pitch track) and rate in Hz, per dynamic and per register."""
    out = {}
    for src, name in (("tinysol_vc", "cello"), ("tinysol_va", "viola")):
        rows = [r for r in inv if r["src"] == src and r.get("vib_band_rms_cents") is not None
                and r["vib_band_rms_cents"] * np.sqrt(2) > 2.0]
        t = {"by_dynamic": {}, "by_register": {}}
        for dyn in ("pp", "mf", "ff"):
            g = [r for r in rows if r["dyn"] == dyn]
            t["by_dynamic"][dyn] = {"depth_cents": round(float(np.median([r["vib_band_rms_cents"] for r in g]) * np.sqrt(2)), 1),
                                    "rate_hz": round(float(np.median([r["vib_rate_hz"] for r in g])), 2), "takes": len(g)}
        lo = min(r["key"] for r in rows)
        for b in range(lo, lo + 48, 12):
            g = [r for r in rows if b <= r["key"] < b + 12]
            if g:
                t["by_register"][str(b)] = {"depth_cents": round(float(np.median([r["vib_band_rms_cents"] for r in g]) * np.sqrt(2)), 1),
                                            "rate_hz": round(float(np.median([r["vib_rate_hz"] for r in g])), 2), "takes": len(g)}
        out[name] = t
    return out


def release_table(inv: list[dict]) -> dict:
    """How the TinySOL notes ring out after the bow stops: seconds from 3 dB to 23 dB under the held level
    (mf takes, median per octave)."""
    from core.samples import load_sample
    out = {}
    for src, name in (("tinysol_vc", "cello"), ("tinysol_va", "viola")):
        acc: dict[int, list[float]] = {}
        lo = min(r["key"] for r in inv if r["src"] == src)
        for r in inv:
            if r["src"] != src or r["dyn"] != "mf":
                continue
            x = np.array(load_sample(C.src_path({"lib": "tinysol", "file": r["file"]}))[:, 0], dtype=np.float64)
            t, e = D.env_db(x, 0.03, 0.005)
            i0 = int(np.searchsorted(t, r["usable_end_s"] - 0.3))
            b3 = np.nonzero(e[i0:] < r["steady_rms_db"] - 3)[0]
            b23 = np.nonzero(e[i0:] < r["steady_rms_db"] - 23)[0]
            if len(b3) and len(b23):
                acc.setdefault(lo + 12 * ((r["key"] - lo) // 12), []).append(float(t[i0 + b23[0]] - t[i0 + b3[0]]))
        out[name] = {str(k): {"t20_s": round(float(np.median(v)), 3), "takes": len(v)} for k, v in sorted(acc.items())}
    return out


def main() -> None:
    inv = json.loads((HERE / "inventory.json").read_text(encoding="utf-8"))["files"]
    takes = raw_takes(inv)
    eq = pizz_formant(inv)
    for t in takes["cello_solo"]["pizz"]:
        takes["viola_solo"]["pizz"].append({**t, "name": t["name"].replace("vc_pizz_", "va_pizz_from_"),
                                            "key": t["key"] + 12, "shift": 12.0, "eq": eq})
    jobs = [(inst, kind, t) for inst, kinds in takes.items() for kind, ts in kinds.items() for t in ts]
    with ProcessPoolExecutor(max_workers=2) as ex:
        done = list(ex.map(_one, jobs, chunksize=8))
    out: dict = {"what": "built by solo_strings_calib.py from inventory.json; times in seconds of the conditioned take",
                 "cond_key": C.code_key(), "cello_solo": {}, "viola_solo": {}}
    for inst, kind, t in done:
        if kind == "pizz" and "eq" in t:
            t = {k: v for k, v in t.items() if k != "eq"}          # stored once, under "measured"
        out[inst].setdefault(kind, []).append(t)
    out["measured"] = {"pizz_formant": eq, "vibrato": vibrato_table(inv), "release": release_table(inv)}
    lines = ["{", f' "what": {json.dumps(out["what"])},', f' "cond_key": {json.dumps(out["cond_key"])},']
    for inst in ("cello_solo", "viola_solo"):
        lines.append(f' "{inst}": {{')
        kinds = list(out[inst])
        for j, kind in enumerate(kinds):
            lines.append(f'  "{kind}": [')
            rows = sorted(out[inst][kind], key=lambda t: t["name"])
            lines += ["   " + json.dumps(t, separators=(",", ":")) + ("," if i + 1 < len(rows) else "")
                      for i, t in enumerate(rows)]
            lines.append("  ]" + ("," if j + 1 < len(kinds) else ""))
        lines.append(" },")
    lines.append(' "measured": ' + json.dumps(out["measured"], indent=1).replace("\n", "\n "))
    lines.append("}")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    json.loads(OUT.read_text(encoding="utf-8"))
    for inst in ("cello_solo", "viola_solo"):
        for kind, rows in out[inst].items():
            print(f"{inst} {kind}: {len(rows)} takes")
            if kind == "sus":
                print("   left over pitch: mean |cents| %.2f, worst %.2f; std median %.2f; tracker good share min %.2f"
                      % (np.mean([abs(t["left_cents"]) for t in rows]), max(abs(t["left_cents"]) for t in rows),
                         np.median([t["left_std"] for t in rows]), min(t["track_good"] for t in rows)))
                print("   raw mistuning: mean |cents| %.2f, worst %.2f" % (np.mean([abs(t["raw_cents"]) for t in rows]),
                                                                           max(abs(t["raw_cents"]) for t in rows)))
                print("   speak point t_s: median %.3f max %.3f; entry median %.2f; usable %.2f..%.2f s"
                      % (np.median([t["t_s"] for t in rows]), max(t["t_s"] for t in rows),
                         np.median([t["entry"] for t in rows]), min(t["sus_end"] for t in rows),
                         max(t["sus_end"] for t in rows)))
    print(json.dumps(out["measured"]["vibrato"], indent=1))
    print(json.dumps(out["measured"]["release"]))
    print("pizz formant EQ:", list(zip(eq["f"], eq["db"]))[::3])


if __name__ == "__main__":
    main()
