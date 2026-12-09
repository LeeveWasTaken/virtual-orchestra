"""Calibration of the electric pianos: measures the sources and writes calibration.json (committed).

    python music/instruments/epianos/epianos_calibrate.py                 # every stage
    python music/instruments/epianos/epianos_calibrate.py fine loud         # some stages (need the earlier ones)

Stages
  sources   every file: length, peak, tuning, how it ends, late decay rate; which files are cut while ringing;
            the keyboard's decay trend that bounds each continued tail (Wurlitzer: the reed's decay rate from the
            pp and mp recordings; CP80: the late envelope slope)
  cache     prepare every sample (epianos_lib.process: trim, continue the tail, 48 kHz, tune) and record what the
            tail continuation did
  stats     per prepared sample: gain to -20 LUFS (momentary max of the first 2 s) and the band spectrum of its attack
  fine      per key and layer: tuning correction where the rendered note is more than 0.8 cents off
  loud      per key and step of the dynamic axis: what is left between the loudness of the rendered note and the
            level law (this puts every key at -20 LUFS at velocity 96 and takes out any step between layers)
  holdout   the evidence for the continued tails: cut each truncated recording at 55 % and at 75 % of its length,
            continue it, compare with the rest of the recording
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max, measure_f0  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

import epianos_lib as L  # noqa: E402
import epianos_tail as ET  # noqa: E402

INSTS = ("rhodes", "wurlitzer", "electric_grand", "pianet")
REED_BOUNDS = (0.6, 1.7)          # a reed's decay rate may be this far from the keyboard's trend
STRING_BOUNDS = (0.5, 2.0)


def save(cal: dict) -> None:
    """One sample per line, the rest indented: readable diffs."""
    parts = ["{"]
    keys = [k for k in cal if k not in ("samples", "loud_db", "holdout")]
    for k in keys:
        parts.append(f" {json.dumps(k)}: {json.dumps(cal[k], indent=1, sort_keys=True).replace(chr(10), chr(10) + ' ')},")
    for name in ("loud_db", "holdout"):           # two levels deep, then one line each
        if name in cal:
            parts.append(f" {json.dumps(name)}: {{")
            outer = sorted(cal[name])
            for i, a in enumerate(outer):
                parts.append(f"  {json.dumps(a)}: {{")
                inner = list(cal[name][a])
                for j, b in enumerate(inner):
                    val = cal[name][a][b]
                    if name == "holdout":
                        rows = ",\n     ".join(f"{json.dumps(s)}: {json.dumps(h, sort_keys=True)}" for s, h in sorted(val["files"].items()))
                        txt = f'{{"summary": {json.dumps(val["summary"], sort_keys=True)}, "files": {{\n     {rows}}}}}'
                    else:
                        txt = json.dumps(val)
                    parts.append(f"   {json.dumps(b)}: {txt}{',' if j < len(inner) - 1 else ''}")
                parts.append("  }" + ("," if i < len(outer) - 1 else ""))
            parts.append(" },")
    parts.append(' "samples": {')
    sids = sorted(cal["samples"])
    for i, sid in enumerate(sids):
        parts.append(f"  {json.dumps(sid)}: {json.dumps(cal['samples'][sid], sort_keys=True)}{',' if i < len(sids) - 1 else ''}")
    parts.append(" }")
    parts.append("}")
    with open(L.CALIB_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(parts) + "\n")
    L._calib_cached.cache_clear()


def load() -> dict:
    return json.loads(L.CALIB_PATH.read_text(encoding="utf-8")) if L.CALIB_PATH.exists() else {"samples": {}}


def _trend(keys, rates) -> tuple[float, float]:
    """ln(rate) ~ a + b key, refit once without the points more than 2.5 robust sigmas off."""
    k, y = np.asarray(keys, float), np.log(np.asarray(rates, float))
    b, a = np.polyfit(k, y, 1)
    r = y - (a + b * k)
    mad = np.median(np.abs(r - np.median(r))) * 1.4826 + 1e-9
    ok = np.abs(r) < 2.5 * mad
    if ok.sum() >= 4:
        b, a = np.polyfit(k[ok], y[ok], 1)
    return float(a), float(b)


# ------------------------------------------------------------------------------------------ stages
def stage_sources(cal: dict) -> None:
    old = cal.get("samples", {})
    cal["samples"] = {}
    cal["trend"] = {}
    for inst in INSTS:
        for s in L.sources(inst):
            m = L.measure_source(s)
            if s["kind"] == "note":
                m["tune_cents"] = round(-m["cents"], 2)
                m["tail_kind"] = L.TAIL[inst] if m["truncated"] else None
            for keep in ("norm_db", "bands", "tail", "prepared_s"):
                if keep in old.get(s["sid"], {}):
                    m[keep] = old[s["sid"]][keep]
            cal["samples"][s["sid"]] = m
        notes = {sid: c for sid, c in cal["samples"].items() if sid.startswith(inst + "/") and c["kind"] == "note"}
        cut = {sid: c for sid, c in notes.items() if c["truncated"]}
        print(f"[sources] {inst}: {len(notes)} notes, {len(cut)} cut while ringing, tuning "
              f"{min(c['cents'] for c in notes.values()):+.1f}..{max(c['cents'] for c in notes.values()):+.1f} cents, "
              f"{min(c['seconds'] for c in notes.values()):.2f}..{max(c['seconds'] for c in notes.values()):.2f} s")
        if inst == "wurlitzer":
            # the reed's decay rate, free fit on every file; the trend from the pp and mp files (small swing:
            # the fundamental follows the reed)
            for sid, c in cut.items():
                s = L.source(sid)
                x = L.trimmed(s)
                spec = ET.fit_reed(x, L.SRC_SR, midi_to_hz(c["key"]) * 2 ** (c["cents"] / 1200.0))
                c["reed_free_db_s"] = round(8.686 * spec["alpha"], 2)
            soft = [c for c in cut.values() if c["layer"] in ("pp", "mp")]
            a, b = _trend([c["key"] for c in soft], [c["reed_free_db_s"] for c in soft])
            cal["trend"][inst] = {"ln_a": round(a, 4), "b_per_key": round(b, 5), "unit": "dB/s", "from": "reed model, pp and mp files",
                                  "bounds": list(REED_BOUNDS)}
            for c in cut.values():
                t = float(np.exp(a + b * c["key"])) / 8.686
                c["alpha_bounds"] = [round(REED_BOUNDS[0] * t, 5), round(REED_BOUNDS[1] * t, 5)]
        elif inst == "electric_grand":
            a, b = _trend([c["key"] for c in cut.values()], [max(c["late_slope_db_s"], 0.2) for c in cut.values()])
            cal["trend"][inst] = {"ln_a": round(a, 4), "b_per_key": round(b, 5), "unit": "dB/s", "from": "late envelope slope of the cut files",
                                  "bounds": list(STRING_BOUNDS)}
            for c in cut.values():
                t = float(np.exp(a + b * c["key"])) / 8.686
                c["alpha_bounds"] = [round(STRING_BOUNDS[0] * t, 5), round(STRING_BOUNDS[1] * t, 5)]
        if inst in cal["trend"]:
            tr = cal["trend"][inst]
            print(f"          decay trend: {np.exp(tr['ln_a'] + tr['b_per_key'] * 36):.2f} dB/s at C2, "
                  f"{np.exp(tr['ln_a'] + tr['b_per_key'] * 60):.2f} at C4, {np.exp(tr['ln_a'] + tr['b_per_key'] * 84):.2f} at C6")


def stage_cache(cal: dict) -> None:
    t0 = time.time()
    built = 0
    for sid in sorted(cal["samples"]):
        cp = L.cache_path(sid, cal)
        c = cal["samples"][sid]
        if not c.get("tail_kind"):
            c.pop("tail", None)
        if cp.exists() and ("tail" in c or not c.get("tail_kind")) and "prepared_s" in c:
            continue
        y, info = L.process(sid, cal)
        tmp = cp.with_name(cp.stem + ".tmpcal.npy")
        np.save(tmp, y.astype(np.float32))
        tmp.replace(cp)
        c["prepared_s"] = round(len(y) / SR, 2)
        if c.get("tail_kind"):
            c["tail"] = info
        built += 1
    n = L.prune_cache(cal)
    print(f"[cache] {built} prepared, {n} stale files removed, {time.time() - t0:.0f} s; "
          f"{sum(p.stat().st_size for p in L.cache_dir('epianos').glob('*.npy')) / 1e6:.0f} MB in {L.cache_dir('epianos')}")
    for inst in ("wurlitzer", "electric_grand"):
        tl = [c["tail"] for sid, c in cal["samples"].items() if sid.startswith(inst + "/") and c.get("tail")]
        if tl:
            j = np.array([t["join_res_db"] for t in tl])
            print(f"        {inst}: {len(tl)} tails, join residual median {np.median(j):.1f} dB, worst {j.max():.1f} dB; "
                  f"decay {min(t['alpha_db_s'] for t in tl):.1f}..{max(t['alpha_db_s'] for t in tl):.1f} dB/s")


def stage_stats(cal: dict) -> None:
    for sid, c in cal["samples"].items():
        if c["kind"] != "note":
            continue
        x = np.asarray(L.load(sid), dtype=np.float64)
        seg = x[: int(2.0 * SR)]
        c["norm_db"] = round(-20.0 - lufs_momentary_max(np.stack([seg, seg], axis=1)), 2)
        c["bands"] = [round(float(v), 1) for v in L.band_db(x, midi_to_hz(c["key"]))]
    print(f"[stats] {sum(1 for c in cal['samples'].values() if 'norm_db' in c)} samples")


def _make(inst: str, mode):
    import epianos_player as P
    return {"rhodes": P.Rhodes, "wurlitzer": P.Wurlitzer, "electric_grand": P.ElectricGrand, "pianet": P.Pianet}[inst](calibrating=mode)


def stage_loud(cal: dict) -> None:
    """Every key at every step of the dynamic axis (d = q / 127): the loudness the rendered note has against the
    loudness the level law asks for. The table takes the difference out: the level of every key at velocity 96
    (the contract's -20 LUFS), and any step where the audio changes from one layer to the next."""
    import epianos_player as P
    cal["loud_db"] = {}
    cal.pop("trim_db", None)
    cal.pop("step_db", None)
    save(cal)
    for inst in INSTS:
        ins = _make(inst, "loud")
        tab, sw, ref = {}, [], []
        for k in range(ins.LOW, ins.HIGH + 1):
            # 2 s notes, as the contract measures: a loud bass note of the Rhodes grows during its first second
            # (its loudest 400 ms are centred 1.1 s in), a short note would be measured too low.
            # Every second step is measured, and the two steps at each change of the audio layer; the steps
            # between are the mean of their two neighbours (never across a change of layer: both sides of
            # one are measured)
            ok = ins.audible(k)
            qs = set(range(1, P.D_STEPS + 1, 2)) | {P.D_STEPS}
            for lo in ok[:-1]:
                q0 = int(np.floor(ins.pos[lo] * P.D_STEPS + 1e-9))
                qs |= {q for q in (q0, q0 + 1) if 1 <= q <= P.D_STEPS}
            row = np.full(P.D_STEPS + 1, np.nan)
            for q in sorted(qs):
                v = max(1.0, q / P.D_STEPS * 127.0)
                y = ins.render([NoteEvent(k, 0.0, 2.0, v, "sustain")], seed=2)
                row[q] = -20.0 - (lufs_momentary_max(y) - ins.level_db(v))
            for q in range(2, P.D_STEPS):
                if np.isnan(row[q]):
                    row[q] = 0.5 * (row[q - 1] + row[q + 1])
            row[0] = row[1]
            tab[str(k)] = [round(float(x), 2) for x in row]
            ref.append(row[int(round(96 / 127 * P.D_STEPS))])
            # the step at each change of the audio layer
            for lo in ok[:-1]:
                q0 = int(np.floor(ins.pos[lo] * P.D_STEPS + 1e-9))
                if 1 <= q0 < P.D_STEPS:
                    sw.append(row[q0 + 1] - row[q0])
        cal["loud_db"][inst] = tab
        allv = np.array([x for r in tab.values() for x in r])
        sw, ref = np.abs(np.array(sw)), np.array(ref)
        print(f"[loud] {inst}: table {allv.min():+.2f}..{allv.max():+.2f} dB; at velocity 96 {ref.min():+.2f}..{ref.max():+.2f} dB over {len(ref)} keys; "
              f"across a change of layer median {np.median(sw):.2f}, p90 {np.percentile(sw, 90):.2f}, worst {sw.max():.2f} dB")


def stage_fine(cal: dict) -> None:
    cal["fine_cents"] = {}
    save(cal)
    L._calib_cached.cache_clear()
    for inst in INSTS:
        ins = _make(inst, "fine")
        worst, n = 0.0, 0
        for k in range(ins.LOW, ins.HIGH + 1):
            for ly in ins.order:
                if not ins.keys[ly] or abs(ins.nearest(ly, k) - k) > ins.MAX_SHIFT:
                    continue
                v = max(1, int(np.floor(ins.pos[ly] * 127)))
                if ins.audio_layer(k, v / 127.0)[0] != ly:
                    continue
                y = ins.render([NoteEvent(k, 0.0, 2.0, v, "sustain")], seed=1)
                c = measure_f0(y, midi_to_hz(k), t0=0.12, t1=2.0)["cents"]
                worst = max(worst, abs(c))
                if abs(c) > 0.8 and abs(c) < 12.0:
                    cal["fine_cents"][f"{inst}/{ins.nearest(ly, k)}/{ly}@{k}"] = round(-c, 2)
                    n += 1
        print(f"[fine] {inst}: worst rendered deviation before correction {worst:.2f} cents, {n} corrections")


def stage_holdout(cal: dict) -> None:
    cal["holdout"] = {}
    for inst, kind in (("wurlitzer", "reed"), ("electric_grand", "modes")):
        res = {}
        for share in (0.55, 0.75):
            rows = {}
            for sid, c in sorted(cal["samples"].items()):
                if not sid.startswith(inst + "/") or not c.get("tail_kind"):
                    continue
                x = L.trimmed(L.source(sid))
                f0 = midi_to_hz(c["key"]) * 2 ** (c["cents"] / 1200.0)
                h = ET.holdout(x, L.SRC_SR, f0, kind, share=share,
                               alpha_bounds=tuple(c["alpha_bounds"]) if c.get("alpha_bounds") else None)
                if h is not None:
                    rows[sid] = h
            a = np.array([abs(h["level_err_end_db"]) for h in rows.values()])
            col = np.array([h["colour_err_max_db"] for h in rows.values() if "colour_err_max_db" in h])
            j = np.array([h["join_res_db"] for h in rows.values()])
            ahead = np.array([h["ahead_s"] for h in rows.values()])
            summ = {"files": len(rows), "ahead_s_median": round(float(np.median(ahead)), 2), "ahead_s_max": round(float(ahead.max()), 2),
                    "level_err_end_db": {"median": round(float(np.median(a)), 2), "p90": round(float(np.percentile(a, 90)), 2), "max": round(float(a.max()), 2)},
                    "colour_err_max_db": {"median": round(float(np.median(col)), 2), "p90": round(float(np.percentile(col, 90)), 2), "max": round(float(col.max()), 2)},
                    "join_res_db": {"median": round(float(np.median(j)), 1), "worst": round(float(j.max()), 1)}}
            res[f"cut_at_{int(share * 100)}"] = {"summary": summ, "files": rows}
            print(f"[holdout] {inst} cut at {int(share * 100)} %: {len(rows)} files, looking {summ['ahead_s_median']} s ahead (max {summ['ahead_s_max']}); "
                  f"level at the end off by median {summ['level_err_end_db']['median']} / p90 {summ['level_err_end_db']['p90']} / max {summ['level_err_end_db']['max']} dB; "
                  f"colour max {summ['colour_err_max_db']['median']} / {summ['colour_err_max_db']['p90']} / {summ['colour_err_max_db']['max']} dB; join {summ['join_res_db']}")
        cal["holdout"][inst] = res


STAGES = {"sources": stage_sources, "cache": stage_cache, "stats": stage_stats, "fine": stage_fine,
          "loud": stage_loud, "holdout": stage_holdout}


def main(argv):
    todo = argv or list(STAGES)
    cal = load()
    for name in STAGES:
        if name in todo:
            t0 = time.time()
            STAGES[name](cal)
            save(cal)
            print(f"   ({name}: {time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main(sys.argv[1:])
