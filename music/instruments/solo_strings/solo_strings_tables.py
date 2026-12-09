"""Solo strings: the tables of the README, measured (tables.json).

    python music/instruments/solo_strings/solo_strings_tables.py        # ~3 min, 2 processes

  velocity   momentary-max loudness of one note at eight velocities and three registers, per articulation
             (the same velocities, registers and note lengths as music/tools/dynamic_tables.py)
  runs       where a run of short strokes lands at p, f and ff: the velocity that puts ONE stroke on the mark
             (as the performance engine chooses it from the table above), then runs of 0.14 s and 0.28 s notes
             (as music/perform/response.py measures them); and runs at fixed velocities against a held note
  response   how far a run of SUSTAINED notes of 0.10 .. 0.80 s falls short of its mark at p and f
  semitones  level and pitch of every semitone at velocity 96, per articulation
  colour     spectral centroid against velocity at three registers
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

OUT = HERE / "tables.json"
VELOCITIES = [20, 36, 50, 64, 78, 92, 108, 127]
MARKS = {"p": -11.0, "f": -1.0, "ff": 3.0}          # dB against the reference, as music/perform places them
REFERENCE = -20.0
GATE = 0.88
DUR = {"sustain": 2.0, "tremolo": 2.0, "staccato": 0.25, "pizzicato": 0.3}


def measure(iid: str, opts: dict | None = None) -> dict:
    from core import SR
    from core.analysis import lufs_momentary_max, measure_f0
    from core.events import NoteEvent as N
    from core.registry import create
    from core.theory import midi_to_hz, midi_to_name
    import solo_strings_dsp as D
    from scipy import signal
    inst = create(iid, **(opts or {}))
    R = inst.ranges
    out: dict = {"velocities": VELOCITIES, "velocity": {}, "semitones": {}}

    def one(p, dur, vel, art, seed=1, **params):
        return inst.render([N(p, 0.0, dur, vel, art, params=params)], seed=seed)

    for art in ("sustain", "staccato", "pizzicato", "tremolo"):
        lo, hi = R[art]
        pitches = sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)})
        rows = {midi_to_name(p): [round(lufs_momentary_max(one(p, DUR[art], v, art)), 2) for v in VELOCITIES] for p in pitches}
        out["velocity"][art] = {"lufs": rows, "range_db": [round(r[-1] - r[0], 1) for r in rows.values()],
                                "smallest_step_db": round(min(b - a for r in rows.values() for a, b in zip(r, r[1:])), 2)}
        lev, cen = [], []
        for p in range(int(lo), int(hi) + 1):
            y = one(p, 1.6 if art in ("sustain", "tremolo") else DUR[art], 96, art)
            lev.append(round(lufs_momentary_max(y), 2))
            m = y[:, 0].astype(np.float64)
            cen.append(round(measure_f0(y, midi_to_hz(p), t0=0.3, t1=1.6, method="yin")["cents"] if art == "sustain"
                             else D.gated_cents(m, midi_to_hz(p), 0.03, 1.5 if art == "tremolo" else 0.6), 2))
        out["semitones"][art] = {"from": int(lo), "lufs": lev, "cents": cen,
                                 "lufs_spread": round(max(lev) - min(lev), 2), "cents_abs_mean": round(float(np.mean(np.abs(cen))), 2),
                                 "cents_abs_max": round(float(np.max(np.abs(cen))), 2)}
    # ---- runs of short strokes
    mid = int(round(sum(R["staccato"]) / 2))
    grid = list(range(6, 127, 6)) + [127]
    table = {art: np.array([lufs_momentary_max(one(mid, DUR[art], v, art)) for v in grid]) for art in ("staccato", "sustain")}

    def vel_for(art, level):
        t = table[art]
        return float(np.interp(level, t, grid)) if level <= t[-1] else None

    def run(art, vel, length, seconds=1.7):
        step = length / GATE
        n = max(2, int(np.ceil(seconds / step)))
        return float(lufs_momentary_max(inst.render([N(mid, 0.1 + i * step, length, vel, art) for i in range(n)], seed=1)))

    out["runs"] = {"pitch": midi_to_name(mid), "one_stroke_at_127_lufs": round(float(table["staccato"][-1]), 2), "marks": {}, "fixed": {}}
    for name, lv in MARKS.items():
        target = REFERENCE + lv
        v = vel_for("staccato", target)
        row = {"target_lufs": target, "velocity": None if v is None else round(v, 1)}
        vv = 127.0 if v is None else v
        for length in (0.14, 0.28):
            row[f"run_{length:.2f}_minus_mark_db"] = round(run("staccato", vv, length) - target, 1)
        out["runs"]["marks"][name] = row
    for name, vel in (("p", 50), ("f", 100), ("ff", 127)):
        held = float(lufs_momentary_max(one(mid, 2.0, vel, "sustain")))
        out["runs"]["fixed"][name] = {"velocity": vel, "held_lufs": round(held, 1),
                                      "run_0.14_lufs": round(run("staccato", vel, 0.14), 1),
                                      "run_0.28_lufs": round(run("staccato", vel, 0.28), 1)}
    # ---- runs of sustained notes
    out["response"] = {}
    for name in ("p", "f"):
        target = REFERENCE + MARKS[name]
        v = vel_for("sustain", target)
        out["response"][name] = {f"{L:.2f}": round(run("sustain", v, L) - target, 1) for L in (0.10, 0.14, 0.20, 0.28, 0.40, 0.56, 0.80)}
    # ---- colour
    out["colour"] = {}
    lo, hi = R["sustain"]
    for p in sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)}):
        row = []
        for v in VELOCITIES:
            m = one(p, 1.4, v, "sustain", vib=0)[:, 0].astype(np.float64)[int(0.5 * SR): int(1.4 * SR)]
            f, pw = signal.welch(m, SR, nperseg=8192)
            row.append(round(float((f * pw).sum() / pw.sum()), 0))
        out["colour"][midi_to_name(p)] = row
    return out


def _job(a):
    return a[0], measure(*a)


def markdown(data: dict) -> str:
    L = []
    for iid, d in data.items():
        L.append(f"### {iid}\n")
        L.append("| articulation | note | " + " | ".join(f"v{v}" for v in d["velocities"]) + " | range |")
        L.append("| --- | --- | " + " | ".join("---" for _ in d["velocities"]) + " | --- |")
        for art, t in d["velocity"].items():
            for (note, row), rg in zip(t["lufs"].items(), t["range_db"]):
                L.append(f"| {art} | {note} | " + " | ".join(f"{v:.1f}" for v in row) + f" | {rg:.1f} dB |")
        L.append("")
        r = d["runs"]
        L.append(f"Runs of short strokes on {r['pitch']} (one stroke at velocity 127: {r['one_stroke_at_127_lufs']:.1f} LUFS):\n")
        L.append("| mark | target | velocity for one stroke | run of 0.14 s notes | run of 0.28 s notes |")
        L.append("| --- | --- | --- | --- | --- |")
        for name, row in r["marks"].items():
            v = "not reachable" if row["velocity"] is None else f"{row['velocity']:.0f}"
            L.append(f"| {name} | {row['target_lufs']:.1f} LUFS | {v} | {row['run_0.14_minus_mark_db']:+.1f} dB | {row['run_0.28_minus_mark_db']:+.1f} dB |")
        L.append("")
        L.append("| velocity | held note | run of 0.14 s notes | run of 0.28 s notes |")
        L.append("| --- | --- | --- | --- |")
        for name, row in r["fixed"].items():
            L.append(f"| {row['velocity']} ({name}) | {row['held_lufs']:.1f} | {row['run_0.14_lufs']:.1f} | {row['run_0.28_lufs']:.1f} |")
        L.append("")
        L.append("Runs of sustained notes minus the mark (dB), by note length (s):\n")
        L.append("| | " + " | ".join(d["response"]["p"]) + " |")
        L.append("| --- | " + " | ".join("---" for _ in d["response"]["p"]) + " |")
        for name, row in d["response"].items():
            L.append(f"| {name} | " + " | ".join(f"{v:+.1f}" for v in row.values()) + " |")
        L.append("")
        L.append("Every semitone at velocity 96: " + "; ".join(
            f"{art} level spread {t['lufs_spread']:.2f} dB, pitch mean |c| {t['cents_abs_mean']:.2f}, worst {t['cents_abs_max']:.2f}"
            for art, t in d["semitones"].items()) + "\n")
        L.append("Spectral centroid (Hz, vibrato off) by velocity: " + "; ".join(
            f"{n}: " + " ".join(f"{v:.0f}" for v in row) for n, row in d["colour"].items()) + "\n")
    return "\n".join(L)


def main() -> None:
    if "--print" in sys.argv:
        print(markdown(json.loads(OUT.read_text(encoding="utf-8"))))
        return
    with ProcessPoolExecutor(max_workers=2) as ex:
        data = dict(ex.map(_job, [("cello_solo", None), ("viola_solo", None)]))
    OUT.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    print(markdown(data))


if __name__ == "__main__":
    main()
