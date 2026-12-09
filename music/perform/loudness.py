"""Does it get louder where the score says louder? Rendered excerpts measured against the marked dynamics.

Nobody can hear the result, so the claim "the dynamics are played" is checked by measurement: for every part,
short windows of its events in which the intended level is steady (one marked dynamic, no hairpin, no sf) are
rendered alone through the real instrument (core.registry.create(id).render) and their integrated loudness is
measured. The rank correlation (Spearman) between the intended level and the measured loudness must be high for
every part; the mean loudness per mark across the parts shows how well a dynamic balances between instruments.

    report = excerpt_loudness(piece_dir, ["mvt1", "mvt2"])       # needs the sample libraries
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

MUSIC = Path(__file__).resolve().parents[1]


def windows(rows: list[dict], events: list, length: float = 3.0, min_sound: float = 1.2, max_sd: float = 0.5,
            min_events: int = 2) -> list[dict]:
    """Windows of one part where the intended level is steady. rows/events: that part's, sorted by start."""
    if not events:
        return []
    out = []
    t_end = max(e.start + e.duration for e in events)
    starts = np.asarray([e.start for e in events])
    t = float(starts[0])
    while t < t_end:
        i0, i1 = int(np.searchsorted(starts, t)), int(np.searchsorted(starts, t + length))
        t += length
        if i1 - i0 < min_events:
            continue
        ev, rw = events[i0:i1], rows[i0:i1]
        # nothing still sounding from before the window may matter, and no curve may bend the level
        if any(e.expr and min(p[1] for p in e.expr) < 0.9 for e in ev):
            continue
        if any(r["role"] in ("grace", "chord_low") for r in rw):
            continue
        lv = np.asarray([r["mark_db"] for r in rw])           # the marked dynamic, nothing else
        played = np.asarray([r["level_db"] for r in rw])      # ... and what was played (accents show here)
        dur = np.asarray([min(e.duration, length) for e in ev])
        if dur.sum() < min_sound or float(lv.std()) > max_sd or float((played - lv).max()) > 4.5:
            continue
        out.append({"i0": i0, "i1": i1, "t0": float(ev[0].start), "bar": rw[0]["bar"],
                    "level_db": float(np.average(lv, weights=dur)), "events": i1 - i0,
                    "articulations": sorted({e.articulation for e in ev})})
    return out


def nearest_mark(level: float, levels: dict[str, float]) -> str:
    return min(levels, key=lambda k: abs(levels[k] - level))


def choose(wins: list[dict], levels: dict[str, float], per_level: int) -> list[dict]:
    """Up to `per_level` windows per marked dynamic, spread over the piece (deterministic)."""
    by = defaultdict(list)
    for w in wins:
        mark = nearest_mark(w["level_db"], levels)
        if abs(levels[mark] - w["level_db"]) <= 1.25:
            by[mark].append({**w, "mark": mark})
    out = []
    for mark, ws in by.items():
        idx = sorted({int(round(i)) for i in np.linspace(0, len(ws) - 1, min(per_level, len(ws)))})
        out += [ws[i] for i in idx]
    return sorted(out, key=lambda w: w["t0"])


def _render_part(task) -> list[dict]:
    """One part's chosen windows, rendered and measured (a worker process)."""
    inst_id, jobs = task
    if str(MUSIC) not in sys.path:
        sys.path.insert(0, str(MUSIC))
    from core.analysis import lufs_integrated, lufs_momentary_max
    from core.events import NoteEvent
    from core.registry import create
    inst = create(inst_id)
    out = []
    for job in jobs:
        evs = [NoteEvent.from_dict(d) for d in job["notes"]]
        t0 = min(e.start for e in evs) - 0.1
        for e in evs:
            e.start -= t0
        audio = inst.render(evs, seed=7)
        out.append({k: v for k, v in job.items() if k != "notes"}
                   | {"lufs": round(float(lufs_integrated(audio)), 2),
                      "lufs_momentary_max": round(float(lufs_momentary_max(audio)), 2),
                      "seconds": round(len(audio) / 48000.0, 2)})
    return out


def spearman(x, y) -> float:
    from scipy.stats import spearmanr
    if len(set(np.round(x, 2))) < 2 or len(x) < 3:
        return float("nan")
    return float(spearmanr(x, y).statistic)


def excerpt_loudness(piece_dir: Path, units: list[str], settings: dict, per_level: int = 2, workers: int = 4,
                     min_rho: float = 0.8, min_span_db: float = 8.0, say=print) -> dict:
    sys.path.insert(0, str(MUSIC))
    from core.events import load_events
    levels = {k: v for k, v in settings["levels_db"].items()}
    jobs_by_part: dict[tuple, list] = defaultdict(list)
    shas = {}
    for u in units:
        folder = piece_dir / "units" / u
        events, _meta = load_events(folder / "events.json")
        perf = json.loads((folder / "performance.json").read_text(encoding="utf-8"))
        rows = [dict(zip(perf["columns"], r)) for r in perf["rows"]]
        shas[u] = json.loads((folder / "score_report.json").read_text(encoding="utf-8"))["events_sha256"]
        by_part = defaultdict(lambda: ([], []))
        for r, e in zip(rows, events):
            by_part[r["part"]][0].append(r)
            by_part[r["part"]][1].append(e)
        for pid, (rw, ev) in by_part.items():
            for w in choose(windows(rw, ev), levels, per_level):
                jobs_by_part[ev[0].instrument, pid].append(
                    {"unit": u, "part": pid, "mark": w["mark"], "level_db": round(w["level_db"], 2),
                     "bar": w["bar"], "events": w["events"], "articulations": w["articulations"],
                     "notes": [e.to_dict() for e in ev[w["i0"]:w["i1"]]]})
    tasks = [(inst_id, jobs) for (inst_id, _pid), jobs in sorted(jobs_by_part.items())]
    say(f"loudness: {sum(len(t[1]) for t in tasks)} excerpts of {len(tasks)} parts, {workers} workers")
    results = []
    with ProcessPoolExecutor(max_workers=max(1, workers)) as ex:
        for res in ex.map(_render_part, tasks):
            results += res
    parts = {}
    for pid in sorted({r["part"] for r in results}):
        rs = [r for r in results if r["part"] == pid]
        rho = spearman([r["level_db"] for r in rs], [r["lufs"] for r in rs])
        by_mark = defaultdict(list)
        for r in rs:
            by_mark[r["mark"]].append(r["lufs"])
        means = {m: round(float(np.mean(v)), 2) for m, v in sorted(by_mark.items(), key=lambda kv: levels[kv[0]])}
        ordered = list(means.values())
        span = max(levels[m] for m in means) - min(levels[m] for m in means) if means else 0.0
        rises = all(a < b for a, b in zip(ordered, ordered[1:]))
        # the rank correlation is the verdict where a part's excerpts span real contrast; with two neighbouring
        # marks only (the timpani: f and ff) the means must still rise, and a weak correlation is reported
        ok = (not np.isnan(rho) and rho >= min_rho) if span >= min_span_db else rises
        parts[pid] = {"excerpts": len(rs), "marks": len(means), "span_db": round(span, 1),
                      "spearman": None if np.isnan(rho) else round(rho, 3), "mean_lufs_by_mark": means,
                      "means_rise_with_the_marks": rises, "judged_by": "spearman" if span >= min_span_db else "means",
                      "ok": bool(ok)}
    rho_all = spearman([r["level_db"] for r in results], [r["lufs"] for r in results])
    balance = {}
    for mark in sorted({r["mark"] for r in results}, key=lambda m: levels[m]):
        per = {pid: p["mean_lufs_by_mark"][mark] for pid, p in parts.items() if mark in p["mean_lufs_by_mark"]}
        v = list(per.values())
        balance[mark] = {"target_lufs_held_note": round(settings["reference_lufs"] + levels[mark], 1),
                         "parts": len(v), "mean_lufs": round(float(np.mean(v)), 2),
                         "spread_db": round(float(max(v) - min(v)), 2), "by_part": per}
    return {"about": "integrated loudness of rendered excerpts with a steady marked dynamic, per part",
            "events_sha256": shas, "excerpts": len(results), "min_spearman": min_rho, "min_span_db": min_span_db,
            "spearman_all_parts": round(rho_all, 3), "parts": parts, "balance_by_mark": balance,
            "ok": all(p["ok"] for p in parts.values()) and rho_all >= min_rho,
            "rows": sorted(results, key=lambda r: (r["part"], r["unit"], r["bar"]))}
