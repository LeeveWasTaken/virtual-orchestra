"""Calibration of the folk folder -> calibration.json (committed).

    python music/instruments/folk/folk_calibrate.py            # everything (about 8 minutes)
    python music/instruments/folk/folk_calibrate.py takes      # stage 1 only
    python music/instruments/folk/folk_calibrate.py roots      # stage 2 only
    python music/instruments/folk/folk_calibrate.py trims [id ...]   # stage 3 (all ids, or the ones named)

Stage 1 "takes": every recording is measured (folk_takes.measure_take): its pitch in the windows the
articulations are judged in, its pitch glide, loudness, peak, brightness, decay, noise, and how much its click is
held back. The excluded takes are measured too and listed with the reason.
Stage 2 "roots": every take is PLAYED once per articulation on its own pitch; the residual corrects its root for
that articulation (a stopped note is too short to be tuned from the open take).
Stage 3 "trims": every id is rendered at every semitone of its range, for both round-robin sources, at velocity
96 (loudness) and 127 (peak); the residual to -20 LUFS becomes a trim per pitch and source, reduced where the
velocity-127 peak would pass -3.3 dBFS. Stopped notes are calibrated STOP_DB under the reference and tuned per
pitch as they come out ("stop_cents"). Then rolls and tremolos (humanised strokes, every 2nd semitone) and bowed
notes get their own trims.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core import SR
from core.analysis import lufs_momentary_max, measure_f0, peak_db
from core.events import NoteEvent as N
from core.theory import midi_to_hz

from folk_common import load_calibration, save_calibration_section
from folk_takes import EXCLUDE, PROC_VERSION, all_takes, measure_take, pitch_cents

PEAK_CAP = -3.3
STOP_MAKEUP = 4.0


def stage_takes():
    t0 = time.time()
    out = {}
    for t in all_takes():
        m = measure_take(t)
        if t.key in EXCLUDE:
            m["excluded"] = EXCLUDE[t.key]
        out[t.key] = m
    save_calibration_section("takes", out)
    save_calibration_section("version", PROC_VERSION)
    used = [m for m in out.values() if "excluded" not in m and m["art"] not in ("trem", "vib")]
    print(f"takes: {len(out)} measured, {len(EXCLUDE)} excluded, {len(used)} playable, "
          f"{sum(1 for m in used if m['curve'])} de-glided, {time.time() - t0:.0f}s")
    for k, why in EXCLUDE.items():
        m = out[k]
        print(f"  excluded {k.split('/')[-1]}: {why} (steadiness {m['early_late']:+.1f}, fundamental {m['fund_rel_db']:+.1f} dB)")


def _loud(y) -> float:
    return lufs_momentary_max(y[: int(2.6 * SR)])


def _cents(y, p, art, bowed=False) -> float:
    """Pitch error of a rendered note in the window the tests use for that articulation."""
    t0, t1 = (0.5, 2.0) if bowed else ((0.03, 0.6) if art in ("hit", "staccato", "pizzicato") else (0.12, 2.0))
    return measure_f0(y, midi_to_hz(p), t0=t0, t1=min(t1, len(y) / SR))["cents"]


def stroke_cents(flat, p, art, params, harmonics=4, vel=96, n=12) -> float:
    """Mean pitch of the strokes of a roll / tremolo (cents re p): each stroke measured on its own, from 12 ms
    after it lands to 4 ms before the next (the instrument must be rendered without humanisation, so the
    strokes land exactly every 1 / rate seconds)."""
    dt = 1.0 / float(params.get("rate", flat.roll_rate(p)))
    m = flat.render([N(p, 0.0, (n + 1) * dt, vel, art, params=dict(params))], seed=1).mean(axis=1).astype(np.float64)
    cs = [pitch_cents(m, k * dt + 0.012, (k + 1) * dt - 0.004, midi_to_hz(p), harmonics, 60.0) for k in range(2, n)]
    return float(np.mean([c for c in cs if c is not None]))


def _plan(inst):
    """[(group, mode, pitch reference, articulation, model, params)] for every way the id is played."""
    if inst.VARIANTS:
        todo = [(v, inst.DEFAULT_MODEL, {"mallet": v}) for v in inst.VARIANTS]
    elif len(inst.MODELS) > 1:
        todo = [(m, m, {"model": m}) for m in inst.MODELS]
    else:
        todo = [(None, inst.DEFAULT_MODEL, {})]
    plan = []
    for g, model, prm in todo:
        for a in inst.ranges:
            src, mode, ref = inst.ARTS[a]
            if mode != "roll" and a != "vibrato":
                plan.append((g or src, mode, ref, a, model, prm, prm.get("mallet", src)))
    return plan


def stage_roots():
    """Each take's pitch as it is PLAYED: one note per take and articulation, on the take's own pitch, at the
    velocity of its layer; the residual (cents) corrects the take's root for that articulation's window. A
    stopped note lasts 0.1-0.3 s: its pitch cannot be read off the open take (residuals up to 27 cents)."""
    import instrument as folk
    t0 = time.time()
    save_calibration_section("take_cents", {})
    out, worst = {}, {}
    for i, f in folk.INSTRUMENTS.items():
        inst = f(trims=False, humanize=False, limiter=False)
        for g, mode, ref, a, model, prm, src_art in _plan(inst):
            lo, hi = inst.model_ranges(model)[a]
            for src in inst._sources[(inst.MODELS[model], src_art)]:
                for ti in src.takes.values():
                    p = float(np.clip(round(ti.roots[ref]), lo, hi))
                    q = dict(prm, _take=ti.key)
                    y = inst.render([N(p, 0.0, 2.0, int(np.clip(round(127 * ti.pos), 1, 127)), a, params=q)], seed=1)
                    c = _cents(y, p, a, mode == "bow")
                    worst[(i, ref)] = max(worst.get((i, ref), 0.0), abs(c))
                    if abs(c) <= 35.0:
                        out.setdefault(ti.key, {})["late" if mode == "bow" else ref] = round(c, 2)
    save_calibration_section("take_cents", out)
    # tremolo strokes (strings): about 0.1 s each, tuned as they come out, per take
    for i, f in folk.INSTRUMENTS.items():
        inst = f(humanize=False, limiter=False, trims=False)
        for a in inst.ranges:
            src_art, mode, ref = inst.ARTS[a]
            if mode != "roll" or ref != "roll":
                continue
            lo, hi = inst.ranges[a]
            for src in inst._sources[(inst.MODELS[inst.DEFAULT_MODEL], src_art)]:
                for ti in src.takes.values():
                    p = float(np.clip(round(ti.roots["short"]), lo, hi))
                    c = stroke_cents(inst, p, a, {"_take": ti.key}, vel=int(np.clip(round(127 * ti.pos), 1, 127)))
                    worst[(i, "roll")] = max(worst.get((i, "roll"), 0.0), abs(c))
                    if abs(c) <= 35.0:
                        out.setdefault(ti.key, {})["roll"] = round(c, 2)
    save_calibration_section("take_cents", out)
    print("roots: residual of a played note before correction, worst per id and window (cents): "
          + ", ".join(f"{i} {ref} {v:.1f}" for (i, ref), v in worst.items()) + f"; {time.time() - t0:.0f}s", flush=True)


def stage_trims(ids):
    import instrument as folk
    cal = dict(load_calibration().get("trims", {}))
    for i in ids:
        t0 = time.time()
        cal.pop(i, None)
        save_calibration_section("trims", cal)
        inst = folk.INSTRUMENTS[i](humanize=False, limiter=False)       # no trims on file for this id now
        plan = _plan(inst)
        groups, worst, capped, stop_worst = {}, 0.0, 0, 0.0
        lev_done = set()
        for g, mode, ref, a, model, prm, _ in plan:
            kind = {"ring": "ring", "damp": "ring", "stop": "stop", "bow": "bow"}[mode]
            lo, hi = (int(v) for v in inst.model_ranges(model)[a])
            level = (g, kind) not in lev_done
            lev_done.add((g, kind))
            if kind == "bow":
                tab = groups.setdefault(g, {}).setdefault("bow", {})
                for p in range(lo, hi + 1):
                    y = inst.render([N(p, 0.0, 2.0, 96, a, params=dict(prm))], seed=1)
                    tab[str(p)] = round(-20.0 - _loud(y), 2)
                    worst = max(worst, abs(_cents(y, p, a, True)))
                continue
            target = -20.0 + (inst.STOP_DB if kind == "stop" else 0.0)
            for rank in (0, 1):
                rt = groups.setdefault(g, {}).setdefault(kind, {}).setdefault(str(rank), {})
                st = groups[g].setdefault("stop_cents", {}).setdefault(str(rank), {}) if kind == "stop" else None
                for p in range(lo, hi + 1):
                    q = dict(prm, rank=rank)
                    y = inst.render([N(p, 0.0, 2.0, 96, a, params=q)], seed=1)
                    c = _cents(y, p, a)
                    if st is not None:      # stopped notes: 0.1-0.3 s of sound, tuned as they come out
                        stop_worst = max(stop_worst, abs(c))
                        st[str(p)] = round(-c, 1) if abs(c) <= 40.0 else 0.0
                    else:
                        worst = max(worst, abs(c))
                    if level:
                        trim = target - _loud(y)
                        if kind == "stop":      # a stopped bass tine is simply quieter: no more than +4 dB of make-up
                            trim = min(trim, STOP_MAKEUP)
                        pk = peak_db(inst.render([N(p, 0.0, 2.0, 127, a, params=q)], seed=1)) + trim
                        if pk > PEAK_CAP:
                            trim -= pk - PEAK_CAP
                            capped += 1
                        rt[str(p)] = round(trim, 2)
        cal[i] = groups
        save_calibration_section("trims", cal)
        # rolls / tremolos: humanised strokes on top of the hit trims
        rolls = [(a, model, prm) for a in inst.ranges if inst.ARTS[a][1] == "roll"
                 for model, prm in ([(inst.DEFAULT_MODEL, {"mallet": v}) for v in inst.VARIANTS] or [(inst.DEFAULT_MODEL, {})])]
        if rolls:
            inst = folk.INSTRUMENTS[i](limiter=False)
            for a, model, prm in rolls:
                g = prm.get("mallet", inst.ARTS[a][0])
                lo, hi = (int(v) for v in inst.model_ranges(model)[a])
                tab = {}
                for p in sorted(set(list(range(lo, hi + 1, 2)) + [hi])):
                    tab[str(p)] = round(-20.0 - _loud(inst.render([N(p, 0.0, 2.0, 96, a, params=dict(prm))], seed=2)), 2)
                groups[g]["roll"] = tab
            cal[i] = groups
            save_calibration_section("trims", cal)
        flat = []
        for g in groups.values():
            for kn, k in g.items():
                if kn == "stop_cents":
                    continue
                first = next(iter(k.values()))
                flat += [x for r in k.values() for x in r.values()] if isinstance(first, dict) else list(k.values())
        print(f"trims {i}: {len(flat)} levels {min(flat):+.1f}..{max(flat):+.1f} dB ({capped} held back by the peak cap); "
              f"worst pitch at velocity 96: {worst:.1f} cents (rung / held), stopped notes before their own tuning {stop_worst:.1f}; "
              f"{time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] == "takes":
        stage_takes()
    if not args or args[0] == "roots":
        stage_roots()
    if not args or args[0] == "trims":
        import instrument as folk
        stage_trims(args[1:] or list(folk.INSTRUMENTS))
