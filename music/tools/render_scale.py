"""Spike S4: how rendering scales to symphony-length units (CPU time, wall time, peak memory per worker).

    python music/tools/render_scale.py [--minutes 10] [--jobs 3] [--only horns cellos]

For each instrument a synthetic part of the given length is generated (seeded, inside the instrument's range and
polyphony): slurred lines, short notes and held chords at about two onsets per second, the density of a busy
orchestral part. Each instrument renders in a FRESH process (like music/render.py's workers); measured there: wall
time, CPU time, peak working set (psutil), output length. Writes music/tools/render_scale.json and prints CPU
seconds per second of music and GB per worker, the numbers that size a 32-minute symphony.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

MUSIC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MUSIC))

DEFAULT = ["violins", "violas", "cellos", "basses", "horns", "trumpets", "trombones", "tuba", "clarinet", "bassoon",
           "flute", "oboe", "timpani", "organ", "choir", "piano_concert", "harp", "church_bell"]
OUT = MUSIC / "tools" / "render_scale.json"


def synthetic_part(inst, seconds: float, seed: int):
    import numpy as np
    from core.events import NoteEvent
    rng = np.random.default_rng(seed)
    ranges = inst.ranges
    arts = [a for a in ("legato", "sustain", "staccato", "hit", "aah", "roll") if a in ranges]
    poly = max(1, min(3, inst.max_polyphony))
    t, out = 0.0, []
    while t < seconds:
        kind = rng.choice(["line", "short", "chord"], p=[0.5, 0.3, 0.2])
        if kind == "line" and "legato" in ranges:
            lo, hi = ranges["legato"]
            p = int(rng.integers(lo + (hi - lo) // 4, hi - (hi - lo) // 4 + 1))
            first = "sustain" if "sustain" in ranges else "legato"
            for k in range(int(rng.integers(3, 8))):
                d = float(rng.choice([0.25, 0.5, 0.75, 1.0]))
                out.append(NoteEvent(pitch=p, start=t, duration=d, velocity=float(rng.integers(50, 110)),
                                     articulation=first if k == 0 else "legato"))
                t += d
                p = int(np.clip(p + rng.integers(-3, 4), lo, hi))
        elif kind == "short" and ("staccato" in ranges or "hit" in ranges):
            art = "staccato" if "staccato" in ranges else "hit"
            lo, hi = ranges[art]
            for _ in range(int(rng.integers(4, 12))):
                out.append(NoteEvent(pitch=int(rng.integers(lo, hi + 1)), start=t, duration=0.2,
                                     velocity=float(rng.integers(50, 120)), articulation=art))
                t += 0.25
        else:
            art = arts[0] if arts else list(ranges)[0]
            if art == "legato" and "sustain" in ranges:
                art = "sustain"
            lo, hi = ranges[art]
            d = float(rng.choice([1.0, 2.0, 3.0]))
            for p in sorted({int(rng.integers(lo, hi + 1)) for _ in range(poly)}):
                out.append(NoteEvent(pitch=p, start=t, duration=d, velocity=float(rng.integers(40, 100)), articulation=art))
            t += d
        t += float(rng.choice([0.0, 0.25, 0.5]))
    return [e for e in out if e.start < seconds]


def run_one(args) -> dict:
    iid, seconds = args
    sys.path.insert(0, str(MUSIC))
    import psutil
    from core.registry import create
    proc = psutil.Process()
    t0, c0 = time.time(), time.process_time()
    inst = create(iid)
    t_load = time.time() - t0
    notes = synthetic_part(inst, seconds, seed=7)
    probs = inst.problems(notes)
    y = inst.render(notes, seed=1, strict=False) if probs else inst.render(notes, seed=1)
    wall, cpu = time.time() - t0, time.process_time() - c0
    mem = proc.memory_info()
    peak = getattr(mem, "peak_wset", None) or getattr(mem, "rss", 0)
    return {"id": iid, "notes": len(notes), "seconds_music": round(len(y) / 48000, 1), "wall_s": round(wall, 1),
            "cpu_s": round(cpu, 1), "load_s": round(t_load, 1), "cpu_per_music_s": round(cpu / seconds, 3),
            "ms_per_note": round(1000 * cpu / max(1, len(notes)), 1), "peak_gb": round(peak / 2 ** 30, 2),
            "unplayable": len(probs)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    ids = a.only or DEFAULT
    seconds = a.minutes * 60
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.jobs, max_tasks_per_child=1) as ex:
        res = list(ex.map(run_one, [(i, seconds) for i in ids]))
    total_cpu = sum(r["cpu_s"] for r in res)
    for r in res:
        print(f"{r['id']:<15} {r['notes']:>5} notes  wall {r['wall_s']:6.1f} s  cpu {r['cpu_s']:6.1f} s  "
              f"{r['cpu_per_music_s']:.3f} cpu-s/s  {r['ms_per_note']:6.1f} ms/note  load {r['load_s']:4.1f} s  "
              f"peak {r['peak_gb']:.2f} GB" + (f"  ({r['unplayable']} notes outside the rules)" if r["unplayable"] else ""))
    worst = max(res, key=lambda r: r["wall_s"])
    summary = {"minutes": a.minutes, "instruments": len(res), "total_cpu_s": round(total_cpu, 1),
               "cpu_s_per_music_s_all_tracks": round(total_cpu / seconds, 2),
               "slowest": worst["id"], "slowest_wall_s": worst["wall_s"],
               "peak_gb_max": max(r["peak_gb"] for r in res), "wall_s": round(time.time() - t0, 1)}
    print(f"\n{a.minutes:g} min x {len(res)} instruments: {total_cpu:.0f} CPU-s total = "
          f"{summary['cpu_s_per_music_s_all_tracks']} CPU-s per second of music for all of them; slowest {worst['id']} "
          f"{worst['wall_s']} s; peak per worker {summary['peak_gb_max']} GB; wall {summary['wall_s']} s with {a.jobs} jobs")
    if not a.only:
        OUT.write_text(json.dumps({"summary": summary, "instruments": res}, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
