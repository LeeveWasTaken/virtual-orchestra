"""The standard instrument test battery (CONTRACT.md section 6) and a tiny check/report helper.

In an instrument folder, test_<name>.py does:

    from core.testkit import Report, standard_battery
    rep = Report("violins")
    inst = create(...)
    standard_battery(rep, inst, pitched=["sustain", "staccato", "pizzicato", "tremolo"])
    ... instrument-specific checks: rep.check(name, value, ok, limit="...")
    rep.finish(Path(__file__).parent / "test_results.json")   # prints a table, exits 1 on any failure

Run from the repo root:  python music/instruments/violins/test_violins.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

from . import SR
from .analysis import (click_score, dc_offset, lufs_momentary_max, measure_f0, peak_db, release_report,
                       true_peak_db)
from .events import NoteEvent
from .instrument import Instrument, PlayabilityError
from .theory import midi_to_hz, midi_to_name

REFERENCE_LUFS = -20.0      # momentary-max loudness of one mid-range note at velocity 96, dry (CONTRACT 5)
REFERENCE_TOL = 2.0
PITCH_TOL_CENTS = 5.0


class Report:
    def __init__(self, name: str):
        self.name = name
        self.rows: list[dict] = []
        self.t0 = time.time()

    def check(self, name: str, value, ok: bool, limit: str = "", info: str = "") -> bool:
        if isinstance(value, (np.floating, np.integer)):
            value = value.item()
        self.rows.append({"check": name, "value": value, "ok": bool(ok), "limit": limit, "info": info})
        return bool(ok)

    def info(self, name: str, value, note: str = "") -> None:
        if isinstance(value, (np.floating, np.integer)):
            value = value.item()
        self.rows.append({"check": name, "value": value, "ok": None, "limit": "", "info": note})

    @property
    def failures(self) -> list[dict]:
        return [r for r in self.rows if r["ok"] is False]

    def finish(self, json_path: Path | None = None, exit: bool = True) -> bool:
        w = max([len(r["check"]) for r in self.rows] + [10])
        print(f"\n== {self.name}: {len(self.rows)} rows, {len(self.failures)} failures, {time.time() - self.t0:.1f}s")
        for r in self.rows:
            mark = "  " if r["ok"] is None else ("ok" if r["ok"] else "XX")
            v = r["value"]
            vs = f"{v:.2f}" if isinstance(v, float) else str(v)
            print(f" {mark} {r['check']:<{w}}  {vs:>12}  {r['limit']}  {r['info']}")
        if json_path:
            Path(json_path).write_text(json.dumps({"name": self.name, "failures": len(self.failures),
                                                   "rows": self.rows}, indent=1, default=str), encoding="utf-8", newline="\n")
        ok = not self.failures
        if exit:
            sys.exit(0 if ok else 1)
        return ok


def _probe_pitches(lo: float, hi: float, step: int = 5) -> list[int]:
    lo, hi = int(np.ceil(lo)), int(np.floor(hi))
    ps = list(range(lo, hi + 1, step))
    if ps[-1] != hi:
        ps.append(hi)
    return ps


def standard_battery(rep: Report, inst: Instrument, pitched: list[str] | None = None, sustained: list[str] | None = None,
                     reference_art: str | None = None, loudness_spread_db: float = 6.0, note_len: float = 2.0,
                     probe_step: int = 5, pitch_tol: float = PITCH_TOL_CENTS, min_dyn_range_db: float = 10.0,
                     skip: tuple = (), pitch_method: str = "spectral") -> None:
    """Runs the contract checks. pitched: articulations whose pitch is measured. sustained: articulations
    held for their duration (loudness consistency + release checks). reference_art: the articulation the
    -20 LUFS calibration refers to (default: 'sustain' if present, else the first pitched).
    pitch_method: "spectral" (default; steady and inharmonic tones) or "yin" (mean pitch through vibrato:
    use it for vibrato sections, voices and anything whose FM sidebands can out-weigh the carrier)."""
    arts = list(inst.ranges)
    pitched = [a for a in (pitched if pitched is not None else ([] if inst.unpitched else arts)) if a in inst.ranges]
    sustained = [a for a in (sustained if sustained is not None else [a for a in ("sustain", "legato", "tremolo", "aah", "ooh", "pad", "sub") if a in arts]) if a in inst.ranges]
    ref = reference_art or ("sustain" if "sustain" in arts else (pitched[0] if pitched else arts[0]))
    lo_r, hi_r = inst.ranges[ref]
    mid = int(round((lo_r + hi_r) / 2))

    # 1. pitch accuracy ---------------------------------------------------------------------------
    if "pitch" not in skip:
        worst = 0.0
        for art in pitched:
            lo, hi = inst.ranges[art]
            for p in _probe_pitches(lo, hi, probe_step):
                dur = note_len
                y = inst.render([NoteEvent(p, 0.0, dur, 96, art)], seed=1)
                t0 = 0.12 if art not in ("pizzicato", "staccato", "hit") else 0.03
                t1 = min(dur, len(y) / SR) if art not in ("pizzicato", "staccato", "hit") else min(0.6, len(y) / SR)
                m = measure_f0(y, midi_to_hz(p), t0=t0, t1=t1, method=pitch_method)
                c = m["cents"]
                worst = max(worst, abs(c))
                rep.check(f"pitch {art} {midi_to_name(p)}", round(c, 2), abs(c) <= pitch_tol, f"|c|<={pitch_tol}", m["method"])
        rep.info("pitch worst |cents|", round(worst, 2))

    # 2. loudness calibration + consistency across the range ---------------------------------------
    if "loudness" not in skip:
        for art in sustained or [ref]:
            lo, hi = inst.ranges[art]
            vals = {}
            for p in _probe_pitches(lo, hi, 3):
                y = inst.render([NoteEvent(p, 0.0, note_len, 96, art)], seed=2)
                vals[midi_to_name(p)] = lufs_momentary_max(y)
            v = np.array(list(vals.values()))
            spread = float(v.max() - v.min())
            rep.check(f"loudness spread {art}", round(spread, 2), spread <= loudness_spread_db, f"<= {loudness_spread_db} dB",
                      f"min {min(vals, key=vals.get)} {v.min():.1f} / max {max(vals, key=vals.get)} {v.max():.1f}")
            if art == ref or (ref not in sustained and art == (sustained or [ref])[0]):
                med = float(np.median(v))
                rep.check(f"reference level {art} vel96", round(med, 2), abs(med - REFERENCE_LUFS) <= REFERENCE_TOL,
                          f"{REFERENCE_LUFS}+-{REFERENCE_TOL} LUFS(M max)")
        if ref not in sustained:
            y = inst.render([NoteEvent(mid, 0.0, note_len, 96, ref)], seed=2)
            med = lufs_momentary_max(y)
            rep.check(f"reference level {ref} vel96", round(med, 2), abs(med - REFERENCE_LUFS) <= REFERENCE_TOL,
                      f"{REFERENCE_LUFS}+-{REFERENCE_TOL} LUFS(M max)")

    # 3. dynamics: soft vs loud -----------------------------------------------------------------------
    if "dynamics" not in skip:
        ys = inst.render([NoteEvent(mid, 0.0, note_len, 30, ref)], seed=3)
        yl = inst.render([NoteEvent(mid, 0.0, note_len, 120, ref)], seed=3)
        dr = lufs_momentary_max(yl) - lufs_momentary_max(ys)
        rep.check("dynamic range vel30->vel120", round(dr, 2), dr >= min_dyn_range_db, f">= {min_dyn_range_db} dB")

    # 4. clipping and headroom: loudest chord / burst ---------------------------------------------------
    if "clipping" not in skip:
        poly = max(1, inst.max_polyphony)
        lo, hi = inst.ranges[ref]
        chord = [p for p in (mid - 12, mid - 5, mid, mid + 4, mid + 7, mid + 12, mid + 16, mid + 19) if lo <= p <= hi][:poly]
        evs = [NoteEvent(p, 0.0, 2.0, 127, ref) for p in chord]
        evs += [NoteEvent(p, 2.5 + 0.2 * k, 0.15, 127, ref) for k, p in enumerate(chord * 2)]
        evs = [e for e in evs]
        try:
            y = inst.render(evs, seed=4)
        except PlayabilityError:
            y = inst.render(evs[:1], seed=4)
        pk, tp = peak_db(y), true_peak_db(y)
        rep.check("peak ff (max polyphony)", round(pk, 2), pk < -1.0, "< -1 dBFS")
        rep.check("true peak ff", round(tp, 2), tp < -0.5, "< -0.5 dBTP")
        y1 = inst.render([NoteEvent(mid, 0.0, 1.5, 127, ref)], seed=4)
        rep.check("peak ff single note", round(peak_db(y1), 2), peak_db(y1) <= -3.0, "<= -3 dBFS")

    # 5. DC offset --------------------------------------------------------------------------------------
    if "dc" not in skip:
        y = inst.render([NoteEvent(p, 0.3 * k, 0.8, 100, ref) for k, p in enumerate((mid - 7, mid, mid + 5))
                         if inst.ranges[ref][0] <= p <= inst.ranges[ref][1]][: max(1, inst.max_polyphony)], seed=5)
        dc = float(np.max(np.abs(dc_offset(y))))
        rep.check("DC offset", dc, dc < 1e-3, "< 1e-3 (-60 dBFS)")

    # 6. clicks at note boundaries (note-off of every articulation; legato junctions) ---------------------
    if "clicks" not in skip:
        for art in arts:
            if art in ("hit",):
                continue
            lo, hi = inst.ranges[art]
            p = int(np.clip(mid, lo, hi))
            y = inst.render([NoteEvent(p, 0.2, 1.0, 100, art)], seed=6)
            sc = click_score(y, 1.2)
            rep.check(f"click at note-off {art}", round(sc, 2), sc < 12.0, "< 12 dB")
            if art in sustained:
                sc0 = click_score(y, 0.2)
                rep.info(f"onset HF score {art}", round(sc0, 2), "a natural attack scores high; a click is a spike")
        if "legato" in inst.ranges:
            lo, hi = inst.ranges["legato"]
            p = int(np.clip(mid, lo, hi - 3))
            seq = [NoteEvent(p, 0.2, 0.8, 90, "legato"), NoteEvent(p + 2, 1.0, 0.8, 90, "legato"), NoteEvent(p + 3, 1.8, 1.0, 90, "legato")]
            if inst.max_polyphony < 2:
                pass
            y = inst.render(seq, seed=6)
            for t in (1.0, 1.8):
                sc = click_score(y, t)
                rep.check(f"click at legato junction t={t}", round(sc, 2), sc < 12.0, "< 12 dB")

    # 7. release tails ----------------------------------------------------------------------------------
    if "release" not in skip:
        for art in sustained or [ref]:
            lo, hi = inst.ranges[art]
            p = int(np.clip(mid, lo, hi))
            y = inst.render([NoteEvent(p, 0.0, 1.0, 100, art)], seed=7)
            r = release_report(y, 1.0)
            rep.check(f"release {art}: tail reaches silence", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "end < -70 dBFS")
            rep.check(f"release {art}: no re-swell", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "rise < 4 dB")
            rep.info(f"release {art}: t60 (s)", r["t60_s"])

    # 8. determinism + playability ------------------------------------------------------------------------
    if "determinism" not in skip:
        e = [NoteEvent(mid, 0.0, 0.6, 90, ref), NoteEvent(mid + 2 if mid + 2 <= hi_r else mid - 2, 0.6, 0.6, 90, ref)]
        a, b = inst.render(e, seed=11), inst.render(e, seed=11)
        rep.check("deterministic (same seed, same samples)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    if "playability" not in skip and not inst.unpitched:
        try:
            inst.render([NoteEvent(hi_r + 7, 0.0, 0.5, 90, ref)])
            rep.check("out-of-range note rejected", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check("out-of-range note rejected", True, True, "PlayabilityError")
