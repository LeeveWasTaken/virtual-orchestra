"""Tests for the five saxophones (soprano, alto, tenor, baritone, saxello): core.testkit.standard_battery for each
id + saxophone checks (pitch at every note and with every take, velocity -> loudness and colour at every semitone,
the hand-over between recorded dynamics, runs of short notes at p, f and ff, slurs, vibrato, accents, releases,
clicks, determinism, range, speed, and that level_calibration.json still fits the code), the baritone's subtone,
and the four together as a section (saxophones_section.py).

    python music/instruments/saxophones/test_saxophones.py              (all, about 3 min, 2 processes)
    python music/instruments/saxophones/test_saxophones.py saxello      (one id; test_results.json then holds only it)
    python music/instruments/saxophones/test_saxophones.py section      (the four-part passage alone)

Writes test_results.json (all rows of all ids) and exits 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT, SR  # noqa: E402
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, peak_db,  # noqa: E402
                           release_report)
from core.events import NoteEvent as NE  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_name  # noqa: E402
from saxophones_calib import hz  # noqa: E402
from saxophones_metrics import (hcentroid, junction, level, onset_time, pitch_mean, run_level, upper_db,  # noqa: E402
                                vibrato)

IDS = ["soprano_sax", "alto_sax", "tenor_sax", "baritone_sax", "saxello", "section"]
VELS = [20, 36, 50, 64, 74, 80, 84, 88, 92, 96, 108, 118, 127]      # dense where the two layers hand over
TWINS = ("alto_sax", "soprano_sax")     # their alternate takes are the same player on the same note, recorded dry and
                                        # close: one waveform to 0.95-0.99 over 0.3 s. That no recording is replayed is
                                        # checked for every id on the attacks; the 0.97 limit holds where a take comes
                                        # from another key or another dynamic (tenor, saxello, baritone)
S7_VELS = [20, 36, 50, 64, 78, 92, 108, 127]                         # music/tools/dynamic_tables.py
MARKS = {"p": 45, "f": 96, "ff": 127}                                # velocities standing for p, f and ff


def dense_part(inst, seconds=120.0, seed=5):
    """Two minutes of busy solo writing for the speed test: slurred eighths, staccato sixteenths, swelling long
    notes, accented quarters."""
    rng = np.random.default_rng(seed)
    lo, hi = inst.ranges["sustain"]
    ev, t, p = [], 0.0, int(lo + (hi - lo) * 0.45)
    while t < seconds:
        mode = rng.integers(0, 4)
        if mode == 0:
            for _ in range(8):
                p = int(np.clip(p + rng.integers(-3, 4), lo, hi))
                ev.append(NE(p, t, SEC_PER_BEAT / 2, 70 + rng.integers(0, 40), "legato"))
                t += SEC_PER_BEAT / 2
        elif mode == 1:
            for _ in range(8):
                p = int(np.clip(p + rng.integers(-2, 3), lo, hi))
                ev.append(NE(p, t, SEC_PER_BEAT / 4 * 0.8, 60 + rng.integers(0, 60), "staccato"))
                t += SEC_PER_BEAT / 4
        elif mode == 2:
            ev.append(NE(p, t, 4 * SEC_PER_BEAT, 70, "sustain", expr=[[0, 0.5], [1.5, 1.0], [2.5, 0.7]]))
            t += 4 * SEC_PER_BEAT
        else:
            for _ in range(4):
                p = int(np.clip(p + rng.integers(-4, 5), lo, hi))
                ev.append(NE(p, t, SEC_PER_BEAT * 0.9, 100, "marcato"))
                t += SEC_PER_BEAT
    return [e for e in ev if e.start < seconds]


def slur_line(lo: int, hi: int, step: float = 0.32, vel: int = 88) -> list[NE]:
    """One slurred line through every semitone of the range: up by thirds and back by seconds, then down."""
    ps, p = [], lo
    while p + 3 <= hi:
        ps += [p, p + 3, p + 1]
        p += 2
    ps += list(range(min(p, hi), lo - 1, -5))
    return [NE(q, 0.2 + k * step, step, vel, "legato") for k, q in enumerate(ps)]


def sax_checks(rep: Report, inst) -> None:
    iid = inst.id
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    slo, shi = (int(v) for v in inst.ranges["staccato"])
    mid = int(round((lo + hi) / 2))
    regs = [int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)]

    # 1. pitch at every note: every semitone, both layers, every take a repeated note cycles through ------------
    worst, at, n = 0.0, "", 0
    for p in range(lo, hi + 1):
        for v in (60, 104):
            y = inst.render([NE(p, k * 0.5, 0.45, v, "sustain") for k in range(4)], seed=p)
            for k in range(4):
                c = abs(pitch_mean(y, p, k * 0.5, k * 0.5 + 0.45))
                n += 1
                if c > worst:
                    worst, at = c, f"{midi_to_name(p)} vel {v} repeat {k + 1}"
        c = abs(pitch_mean(inst.render([NE(p, 0.0, 2.0, 82, "sustain")], seed=p), p, 0.1, 1.9))     # with vibrato
        n += 1
        if c > worst:
            worst, at = c, f"{midi_to_name(p)} vel 82, 2 s with vibrato"
    rep.check(f"{iid} pitch, sustain: worst note of {n} (every semitone, both layers, every take, 0.45 s and 2 s)",
              round(worst, 2), worst <= 5.0, "|c|<=5 cents", at)
    # the lengths between a sixteenth and a held note, where a tongue's scoop weighs most (the baritone's soft
    # attacks rise from as far as three semitones below: README, iteration 16)
    worst, at, n = 0.0, "", 0
    for p in range(lo, hi + 1):
        for v in (45, 75, 104):
            for L in (0.15, 0.2, 0.3):
                y = inst.render([NE(p, k * (L + 0.08), L, v, "sustain") for k in range(4)], seed=p)
                for k in range(4):
                    c = abs(pitch_mean(y, p, k * (L + 0.08), k * (L + 0.08) + L - 0.01))
                    n += 1
                    if c > worst:
                        worst, at = c, f"{midi_to_name(p)} vel {v}, {L} s, repeat {k + 1}"
    rep.check(f"{iid} pitch, tongued notes of 0.15, 0.2 and 0.3 s: worst note of {n} (every semitone, velocity 45, 75, 104, "
              f"every take)", round(worst, 2), worst <= 5.0, "|c|<=5 cents", at)
    worst, at, n = 0.0, "", 0
    for p in range(slo, shi + 1):
        for v in (50, 110):
            y = inst.render([NE(p, k * 0.3, 0.2, v, "staccato") for k in range(4)], seed=p)
            for k in range(4):
                c = abs(pitch_mean(y, p, k * 0.3, k * 0.3 + 0.28))
                n += 1
                if c > worst:
                    worst, at = c, f"{midi_to_name(p)} vel {v} repeat {k + 1}"
    rep.check(f"{iid} pitch, staccato: worst note of {n} (every semitone, both layers, every take)", round(worst, 2),
              worst <= 5.0, "|c|<=5 cents", at)
    ps = list(range(lo, hi + 1)) + list(range(hi - 1, lo, -3))
    worst, at = 0.0, ""
    for v in (60, 100):
        ev = [NE(p, 0.2 + k * 0.125, 0.105, v, "sustain") for k, p in enumerate(ps)]
        y = inst.render(ev, seed=3)
        errs = [abs(pitch_mean(y, e.pitch, e.start, e.end - 0.01)) for e in ev]
        if max(errs) > worst:
            worst, at = max(errs), f"{midi_to_name(ev[int(np.argmax(errs))].pitch)} vel {v}"
    rep.check(f"{iid} pitch, fast tongued line (sixteenths of 0.105 s through every semitone, {2 * len(ps)} notes): worst note",
              round(worst, 2), worst <= 5.0, "|c|<=5 cents", at)
    ev = slur_line(lo, hi)
    y = inst.render(ev, seed=3)
    errs = [abs(pitch_mean(y, e.pitch, e.start + 0.06, e.end - 0.01)) for e in ev]
    k = int(np.argmax(errs))
    rep.check(f"{iid} pitch, slurred line through every semitone ({len(ev)} notes of 0.32 s): worst note",
              round(max(errs), 2), max(errs) <= 5.0, "|c|<=5 cents", f"{midi_to_name(ev[k].pitch)}; 60 ms after each junction to the end")

    # 2. the slurs of that line: no click, no hole, the old note gone ------------------------------------------
    clicks = [click_score(y, e.start) for e in ev[1:]]
    rep.check(f"{iid} slur: worst junction click", round(max(clicks), 2), max(clicks) < 12.0, "< 12 dB")
    dips, resid = [], []
    for a, b in zip(ev[:-1], ev[1:]):
        j = junction(y, b.start, a.pitch, b.pitch)
        dips.append(j["dip_db"])
        if np.isfinite(j["old_residue_db"]) and abs(b.pitch - a.pitch) % 12:
            resid.append(j["old_residue_db"])
    rep.check(f"{iid} slur: level dip at a junction (max)", round(max(dips), 2), max(dips) < 4.0, "< 4 dB (no hole)",
              "the junction +-30 ms against the tone's own troughs around it")
    rep.check(f"{iid} slur: old pitch left 60-120 ms after a junction (max)", round(max(resid), 2), max(resid) < -15.0,
              "< -15 dB (no smear)")
    rep.check(f"{iid} slurred line: isolated clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    # a slur is not an attack: the tongued note starts from silence, the slurred one from the tone before it
    yt = inst.render([NE(mid, 0.2, 0.5, 90, "sustain"), NE(mid + 2, 0.75, 0.5, 90, "sustain")], seed=3)
    ys = inst.render([NE(mid, 0.2, 0.5, 90, "legato"), NE(mid + 2, 0.7, 0.5, 90, "legato")], seed=3)
    gap_t = level(yt, 0.715, 0.745) - level(yt, 0.4, 0.6)
    gap_s = level(ys, 0.685, 0.715) - level(ys, 0.4, 0.6)
    rep.check(f"{iid} tongued notes are separated, slurred ones are not (level between two notes, dB re the tone)",
              f"{gap_t:.1f} / {gap_s:.1f}", gap_t < -6.0 and gap_s > -3.0, "tongued < -6, slurred > -3")
    yl = inst.render([NE(mid, 0.2, 0.5, 90, "legato"), NE(mid + 2, 0.9, 0.5, 90, "legato")], seed=3)
    rep.check(f"{iid} a legato note after a rest is tongued (onset within)", round(onset_time(yl, 0.9, 0.2, 0.45), 3),
              onset_time(yl, 0.9, 0.2, 0.45) <= 0.04, "<= 40 ms")

    # 3. velocity -> loudness and colour at every semitone ----------------------------------------------------
    for art, dur, a, b in (("sustain", 1.2, lo, hi), ("staccato", 0.25, slo, shi)):
        worst, at, ref, spans, down, dat, up, uat, fp = 9.0, "", [], [], 9.0, "", 0.0, "", []
        for p in range(a, b + 1):
            L, C = [], []
            for v in VELS:
                y = inst.render([NE(p, 0.0, dur, v, art, params={"vib": 0.0})], seed=p)      # the round robins vary
                L.append(lufs_momentary_max(y))
                C.append(hcentroid(y, p, 0.25, 1.1) if art == "sustain" else hcentroid(y, p, 0.015, 0.115))
            d = np.diff(L)
            if d.min() < worst:
                worst, at = float(d.min()), f"{midi_to_name(p)} vel {VELS[int(np.argmin(d))]}->{VELS[int(np.argmin(d)) + 1]}"
            dc = np.diff(np.log(C)) * 4.0 / np.diff(VELS)          # per 4 velocities, the width of the hand-over
            if dc.min() < down:
                down, dat = float(dc.min()), f"{midi_to_name(p)} vel {VELS[int(np.argmin(dc))]}->{VELS[int(np.argmin(dc)) + 1]}"
            if dc.max() > up:
                up, uat = float(dc.max()), f"{midi_to_name(p)} vel {VELS[int(np.argmax(dc))]}->{VELS[int(np.argmax(dc)) + 1]}"
            ref.append(L[VELS.index(96)])
            spans.append(L[-1] - L[0])
            fp.append(C[VELS.index(118)] / C[VELS.index(36)])
        nn = (b - a + 1) * len(VELS)
        rep.check(f"{iid} {art}: loudness rises with velocity at every semitone ({nn} notes), smallest step",
                  round(worst, 2), worst >= 0.0, ">= 0 dB (no step down)", at)
        rep.check(f"{iid} {art}: level at velocity 96 over the semitones, spread", round(max(ref) - min(ref), 2),
                  max(ref) - min(ref) <= 1.5, "<= 1.5 dB", f"median {np.median(ref):.2f} LUFS")
        rep.check(f"{iid} {art}: loudness velocity 20 -> 127 (median)", round(float(np.median(spans)), 2),
                  np.median(spans) >= 20.0, ">= 20 dB", f"min {min(spans):.1f}, max {max(spans):.1f}")
        # the centroid of one second of a take scatters by 10-15 % around the value its place on the colour axis was
        # computed from (its harmonics wander by 2-8 dB over a note, README): that is what shows where two takes meet
        rep.check(f"{iid} {art}: colour does not fall back as velocity rises, largest drop of the centroid per 4 velocities",
                  round(float(np.exp(down)), 3), np.exp(down) >= (0.82 if art == "sustain" else 0.75),
                  ">= x0.82" if art == "sustain" else ">= x0.75 (a 100 ms body measures less exactly)", dat)
        rep.check(f"{iid} {art}: colour is continuous (also where recorded dynamics hand over), largest rise of the centroid per 4 velocities",
                  round(float(np.exp(up)), 3), np.exp(up) <= 1.35, "<= x1.35", uat)
        rep.check(f"{iid} {art}: brighter at ff than at p, centroid vel 118 / vel 36 (lowest semitone / median)",
                  f"{min(fp):.2f} / {np.median(fp):.2f}", min(fp) >= 1.03 and np.median(fp) >= 1.25, ">= 1.03 / >= 1.25")
    y1 = inst.render([NE(mid, 0.0, 2.0, 30, "sustain")], seed=1)
    y2 = inst.render([NE(mid, 0.0, 2.0, 120, "sustain")], seed=1)
    rep.info(f"{iid} mid {midi_to_name(mid)}: harmonics above 1.5 kHz against all, vel 30 / vel 120 (dB)",
             f"{upper_db(y1, mid, 0.3, 1.8):.1f} / {upper_db(y2, mid, 0.3, 1.8):.1f}")
    # the lead's measure (dynamic_tables.py): three registers, eight velocities, defaults (vibrato on)
    for art, dur in (("sustain", 2.0), ("staccato", 0.25)):
        rows = {p: [lufs_momentary_max(inst.render([NE(p, 0.0, dur, v, art)], seed=1)) for v in S7_VELS] for p in regs}
        mono = min(float(np.diff(r).min()) for r in rows.values())
        rep.check(f"{iid} {art}: S7 table (3 registers x 8 velocities, vibrato on) monotonic, smallest step", round(mono, 2),
                  mono >= 0.0, ">= 0 dB")
        for p, r in rows.items():
            rep.info(f"{iid} {art} table {midi_to_name(p)} (LUFS at vel {' '.join(str(v) for v in S7_VELS)})",
                     " ".join(f"{x:.1f}" for x in r))

    # 4. runs of short notes at p, f and ff: where they land against a held note -------------------------------
    stac, sus, ff_run = [], [], []
    for p in regs:
        for name, v in MARKS.items():
            held = lufs_momentary_max(inst.render([NE(p, 0.1, 2.0, v, "sustain")], seed=1))
            st = [run_level(inst, p, v, "staccato", n) for n in (0.14, 0.28)]
            su = [run_level(inst, p, v, "sustain", n) for n in (0.14, 0.20, 0.28)]
            ma = [run_level(inst, p, v, "marcato", n) for n in (0.14, 0.28)]
            stac += [x - held for x in st]
            sus += [x - held for x in su]
            if name == "ff":
                ff_run += st
            rep.info(f"{iid} runs at {name} (vel {v}) {midi_to_name(p)}: held | staccato 0.14 0.28 | tongued 0.14 0.20 0.28 | "
                     f"marcato 0.14 0.28 (LUFS)", f"{held:.1f} | " + " ".join(f"{x:.1f}" for x in st) + " | "
                     + " ".join(f"{x:.1f}" for x in su) + " | " + " ".join(f"{x:.1f}" for x in ma))
    rep.check(f"{iid} a run of staccato notes reads what a held note reads at the same velocity (p, f, ff; 3 registers)",
              f"{min(stac):+.1f} .. {max(stac):+.1f}", min(stac) >= -2.5 and max(stac) <= 2.5, "within +-2.5 dB")
    rep.check(f"{iid} a run of short tongued notes speaks (0.14-0.28 s notes against the held note)", round(min(sus), 2),
              min(sus) >= -4.0, ">= -4 dB")
    rep.check(f"{iid} the loud end is reachable in short notes: staccato runs at vel 127 (lowest)", round(min(ff_run), 2),
              min(ff_run) >= -17.5, ">= -17.5 LUFS (ff = reference + 3 dB = -17)")

    # 5. vibrato: like a player's -------------------------------------------------------------------------------
    vb = inst.vibrato
    for p in (regs[0], regs[2]):
        want = vb.amount * inst.vib_depth(p)
        y = inst.render([NE(p, 0.0, 3.5, 92, "sustain")], seed=4)
        d, r, am = vibrato(y, p, 1.2, 3.4)
        rep.check(f"{iid} vibrato {midi_to_name(p)}: depth of a long note (cents)", round(d, 2), 0.7 * want <= d <= 1.3 * want,
                  f"{0.7 * want:.1f}..{1.3 * want:.1f} (the library's vibrato takes: {want:.1f})")
        rep.check(f"{iid} vibrato {midi_to_name(p)}: rate (Hz)", round(r, 2), abs(r - vb.rate) <= 0.35, f"{vb.rate} +-0.35")
        # what the vibrato adds: a tongued attack moves in pitch by itself (the baritone's low notes by 2.4 cents
        # in their first 0.4 s), so the same note without vibrato is the reference
        y0 = inst.render([NE(p, 0.0, 3.5, 92, "sustain", params={"vib": 0.0})], seed=4)
        early, early0 = vibrato(y, p, 0.03, 0.4)[0], vibrato(y0, p, 0.03, 0.4)[0]
        rep.check(f"{iid} vibrato {midi_to_name(p)}: grows on a long note, depth in its first 0.4 s over the note without vibrato",
                  round(early - early0, 2), early - early0 < 0.3 * d, "< 30 % of the full depth",
                  f"{early:.2f} cents with, {early0:.2f} without")
        short = vibrato(inst.render([NE(p, 0.0, 0.5, 92, "sustain")], seed=4), p, 0.03, 0.5)[0]
        short0 = vibrato(inst.render([NE(p, 0.0, 0.5, 92, "sustain", params={"vib": 0.0})], seed=4), p, 0.03, 0.5)[0]
        rep.check(f"{iid} vibrato {midi_to_name(p)}: little on a short note (0.5 s), over the note without vibrato",
                  round(short - short0, 2), short - short0 < 0.3 * d, "< 30 % of the full depth",
                  f"{short:.2f} cents with, {short0:.2f} without")
        off = vibrato(y0, p, 1.2, 3.4)[0]
        rep.check(f"{iid} vibrato {midi_to_name(p)}: params.vib = 0 switches it off", round(off, 2), off < 1.5, "< 1.5 cents")
        more = vibrato(inst.render([NE(p, 0.0, 3.5, 92, "sustain", params={"vib": 1.5})], seed=4), p, 1.2, 3.4)[0]
        rep.check(f"{iid} vibrato {midi_to_name(p)}: params.vib = 1.5 deepens it (x)", round(more / d, 2), 1.25 <= more / d <= 1.75,
                  "1.25..1.75")
        soft = vibrato(inst.render([NE(p, 0.0, 3.5, 36, "sustain")], seed=4), p, 1.2, 3.4)[0]
        rep.info(f"{iid} vibrato {midi_to_name(p)}: depth at vel 36 / level modulation at vel 92", f"{soft:.1f} cents / {am:.2f} dB")
        c = pitch_mean(y, p, 0.1, 3.4)
        rep.check(f"{iid} vibrato {midi_to_name(p)}: the note stays in tune under it", round(c, 2), abs(c) <= 5.0, "|c|<=5 cents")

    # 6. marcato: an accent, then the same note ------------------------------------------------------------------
    for p in regs:
        ym = inst.render([NE(p, 0.0, 1.5, 96, "marcato", params={"vib": 0.0})], seed=1)
        ysu = inst.render([NE(p, 0.0, 1.5, 96, "sustain", params={"vib": 0.0})], seed=1)
        a = level(ym, 0.01, 0.11) - level(ysu, 0.01, 0.11)
        b = level(ym, 0.8, 1.3) - level(ysu, 0.8, 1.3)
        rep.check(f"{iid} marcato {midi_to_name(p)}: over the sustain in the first 100 ms / after 0.8 s (dB)", f"{a:+.1f} / {b:+.1f}",
                  1.2 <= a <= 4.5 and abs(b) < 0.3, "+1.2..+4.5 / 0")
    def accent_colour(v):       # centroid of the accent over the sustain's, per register (50-200 ms: the tone is
        out = []                # there; before that a low note's attack is a transient with no harmonics to weigh)
        for p in regs:
            ym = inst.render([NE(p, 0.0, 1.5, v, "marcato", params={"vib": 0.0})], seed=1)
            ysu = inst.render([NE(p, 0.0, 1.5, v, "sustain", params={"vib": 0.0})], seed=1)
            out.append(hcentroid(ym, p, 0.05, 0.2) / hcentroid(ysu, p, 0.05, 0.2))
        return out
    cr = accent_colour(96)
    rep.check(f"{iid} marcato: the accent is brighter too (centroid 50-200 ms over the sustain's at vel 96, median of the registers, x)",
              round(float(np.median(cr)), 3), np.median(cr) >= 1.03 and min(cr) >= 1.0, ">= 1.03, no register under 1",
              " ".join(f"{x:.3f}" for x in cr))
    rep.info(f"{iid} marcato at vel 112 (beyond the loudest recorded dynamic): the same ratio per register",
             " ".join(f"{x:.3f}" for x in accent_colour(112)))

    # 7. a crescendo on one note --------------------------------------------------------------------------------
    y = inst.render([NE(mid, 0.0, 5.0, 127, "sustain", expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]], params={"vib": 0.0})], seed=1)
    tl, lk = loudness_curve(y, 0.4, 0.1)
    seg = lk[(tl > 0.3) & (tl < 4.7)]
    rep.check(f"{iid} crescendo on one note (expr 0.12 -> 1 at vel 127): rise", round(float(seg[-1] - seg[0]), 2),
              seg[-1] - seg[0] >= 18.0, ">= 18 dB")
    rep.check(f"{iid} crescendo: smallest step of the loudness curve (100 ms steps)", round(float(np.diff(seg).min()), 2),
              np.diff(seg).min() >= -0.3, ">= -0.3 dB (no step back where the colour versions blend)")
    cs = [hcentroid(y, mid, t, t + 0.4) for t in (0.5, 1.5, 2.5, 3.5, 4.4)]
    rep.check(f"{iid} crescendo: the colour brightens all the way (centroid at 0.5 .. 4.4 s, Hz)", " ".join(f"{c:.0f}" for c in cs),
              all(b >= a * 0.98 for a, b in zip(cs, cs[1:])) and cs[-1] >= 1.25 * cs[0], "rising, end >= 1.25 x start")
    rep.check(f"{iid} crescendo: isolated clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")

    # 8. clicks and releases across the range --------------------------------------------------------------------
    worst_c, worst_r, t60 = -99.0, 0.0, 0.0
    for p in range(lo, hi + 1, 5):
        for art in ("sustain", "marcato", "staccato"):
            y = inst.render([NE(p, 0.2, 1.0 if art != "staccato" else 0.15, 100, art)], seed=6)
            if art != "staccato":
                worst_c = max(worst_c, click_score(y, 1.2))
                r = release_report(y, 1.2)
                worst_r = max(worst_r, r["max_rise_db"])
                t60 = max(t60, r["t60_s"] or 9.0)
            rep_end = 20 * np.log10(np.abs(y[-2400:]).max() + 1e-12)
            if rep_end > -70:
                rep.check(f"{iid} {art} {midi_to_name(p)}: the buffer ends in silence", round(float(rep_end), 1), False, "< -70 dBFS")
    rep.check(f"{iid} click at note-off (worst, every 5 semitones, sustain and marcato)", round(worst_c, 2), worst_c < 12.0, "< 12 dB")
    rep.check(f"{iid} release: no re-swell (worst) / falls 60 dB within (s, worst)", f"{worst_r:.2f} / {t60:.2f}",
              worst_r < 4.0 and t60 <= 0.5, "< 4 dB / <= 0.5 s")
    y = inst.render([NE(mid, 0.0, 0.25, 96, "staccato")], seed=2)
    env = 20 * np.log10(np.sqrt(np.convolve(y[:, 0].astype(np.float64) ** 2, np.ones(480) / 480, "same")) + 1e-12)
    t40 = np.nonzero(env > env.max() - 40)[0][-1] / SR
    rep.check(f"{iid} staccato decays 40 dB within (s)", round(float(t40), 3), t40 <= 0.4, "<= 0.4 s")
    y = inst.render([NE(mid, 0.0, 0.15, 96, "staccato"), NE(mid + 2, 0.156, 0.15, 96, "staccato")], seed=2)
    r = junction(y, 0.156, mid, mid + 2)["old_residue_db"]
    rep.check(f"{iid} staccato line: the old note is gone 60-120 ms after the next (dB)", round(r, 2), r < -12.0, "< -12 dB")
    worst_on = max(onset_time(inst.render([NE(p, 0.0, 2.0, v, "sustain")], seed=2), 0.0)
                   for p in range(lo, hi + 1, 4) for v in (40, 100))
    rep.check(f"{iid} sustain onset latency (worst, -20 dB point)", round(worst_on, 3), worst_on <= 0.04, "<= 40 ms")

    # 9. repetition: not one take replayed -------------------------------------------------------------------------
    def xc(a, b, L=960, st=4):
        best = 0.0
        for lag in range(-L, L + 1, st):
            x, z = (a[lag:], b[:len(b) - lag]) if lag >= 0 else (a[:lag], b[-lag:])
            best = max(best, float(np.dot(x, z) / (np.linalg.norm(x) * np.linalg.norm(z) + 1e-12)))
        return best

    def attack_residual(yy, step):      # dB: what of a note's first 80 ms the note before it does not explain (worst pair)
        m = yy[:, 0].astype(np.float64)
        segs = [m[int(k * step * SR):int(k * step * SR) + 3840] for k in range(4)]
        return 10 * np.log10(1.0 - max(xc(segs[k], segs[k + 1], 120, 1) for k in range(3)) ** 2 + 1e-6)
    for art, step, seg_n in (("sustain", 0.625, 14400), ("staccato", 0.3, 9600)):
        sims, spreads, gaps = [], [], []
        srv = inst.served(art)
        for p in range(lo + 1, hi, 4):
            yy = inst.render([NE(p, k * step, step * 0.9, 92, art) for k in range(4)], seed=5)
            m = yy[:, 0].astype(np.float64)
            segs = [m[int(k * step * SR):int(k * step * SR) + seg_n] for k in range(4)]
            sims.append(max(xc(segs[k], segs[k + 1]) for k in range(3)))
            w = (0.1, 0.5) if art == "sustain" else (0.015, 0.115)
            cs = [hcentroid(yy, p, k * step + w[0], k * step + w[1]) for k in range(4)]
            spreads.append(max(cs) / min(cs) - 1)
            one = sorted(r for r, ps in srv.items() if p in ps)[0]          # the same line, ONE recording replayed
            y1 = inst.render([NE(p, k * step, step * 0.9, 92, art, params={"_take": one}) for k in range(4)], seed=5)
            gaps.append(attack_residual(yy, step) - attack_residual(y1, step))
        rep.check(f"{iid} repeated {art} notes: no recording is replayed, what differs between consecutive attacks (80 ms) "
                  f"over the same line with one take forced (smallest)", round(min(gaps), 1), min(gaps) >= 6.0, ">= 6 dB")
        if iid in TWINS:
            rep.info(f"{iid} repeated {art} notes: similarity of consecutive notes (worst; the library's takes of one note "
                     f"are one waveform to 0.95-0.99, one take replayed reads 0.996+)", round(max(sims), 3))
        else:
            rep.check(f"{iid} repeated {art} notes: similarity of consecutive notes (worst)", round(max(sims), 3), max(sims) <= 0.97,
                      "<= 0.97 (one take replayed: 0.99+)")
        rep.check(f"{iid} repeated {art} notes: colour spread of the takes (median)", round(100 * float(np.median(spreads)), 1),
                  np.median(spreads) <= 0.18, "<= 18 % harmonic centroid", f"worst {100 * max(spreads):.0f} %")

    # 10. a long note, rumble, mono ------------------------------------------------------------------------------------
    y = inst.render([NE(mid, 0.0, 14.0, 90, "sustain", params={"vib": 0.0})], seed=2)
    tl, lk = loudness_curve(y, 0.4, 0.05)
    seg = lk[(tl > 1.0) & (tl < 13.5)]
    rep.check(f"{iid} 14 s note: clicks", len(find_clicks(y[: int(14.0 * SR)])), len(find_clicks(y[: int(14.0 * SR)])) == 0, "0")
    rep.check(f"{iid} 14 s note: loudness swing 1-13.5 s", round(float(seg.max() - seg.min()), 2), seg.max() - seg.min() < 2.0,
              "< 2 dB (no pumping, no drift)")
    c = pitch_mean(y, mid, 6.0, 13.5)
    rep.check(f"{iid} 14 s note: pitch in its second half", round(c, 2), abs(c) <= 5.0, "|c|<=5 cents")
    swing = 0.0
    for p in range(lo, hi + 1, 3):
        for v in (30, 110):
            tl, lk = loudness_curve(inst.render([NE(p, 0.0, 4.0, v, "sustain", params={"vib": 0.0})], seed=p), 0.4, 0.05)
            seg = lk[(tl > 0.3) & (tl < 3.7)]
            swing = max(swing, float(seg.max() - seg.min()))
    rep.check(f"{iid} 4 s notes at vel 30 and 110, every 3 semitones: loudness swing (worst)", round(swing, 2), swing < 2.0, "< 2 dB")
    from scipy import signal as _sig
    worst_sub = -200.0
    for p in range(lo, hi + 1, 3):
        for v in (35, 100):
            m = inst.render([NE(p, 0.0, 2.0, v, "sustain")], seed=3)[int(0.3 * SR):int(1.8 * SR), 0]
            f, P = _sig.welch(m, SR, nperseg=16384)
            worst_sub = max(worst_sub, 10 * np.log10(P[(f > 15) & (f < 0.6 * hz(p))].sum() / P.sum() + 1e-20))
    rep.check(f"{iid} energy below 0.6 f0 (worst, every 3 st, vel 35/100)", round(float(worst_sub), 1), worst_sub < -40.0, "< -40 dB")
    rep.check(f"{iid} centred mono source: both channels identical", bool(np.array_equal(y[:, 0], y[:, 1])),
              bool(np.array_equal(y[:, 0], y[:, 1])), "True (README: the recorded pair does not sum)")

    # 11. range and polyphony are enforced ------------------------------------------------------------------------------
    for label, evs in ((f"below the range ({midi_to_name(lo - 1)})", [NE(lo - 1, 0, 1, 90)]),
                       (f"above the range ({midi_to_name(hi + 1)})", [NE(hi + 1, 0, 1, 90)]),
                       ("two notes at once (one player)", [NE(mid, 0, 1, 90), NE(mid + 4, 0.2, 1, 90)]),
                       ("an unknown articulation", [NE(mid, 0, 1, 90, "tremolo")])):
        try:
            inst.render(evs)
            rep.check(f"{iid} rejected: {label}", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check(f"{iid} rejected: {label}", True, True, "PlayabilityError")

    # 12. level_calibration.json fits the code ------------------------------------------------------------------------------
    from saxophones_timbre import GRID, J_HI, J_LO
    from saxophones_levelcal import ATT_BUMP
    rng = np.random.default_rng(7)
    off, bump = [], []
    sets = [(inst.takes_sus, "sustain", 2.0, 0.0), (inst.takes_stac, "staccato", 0.25, None)]
    sets += [(v[0], a, 2.0, 0.0) for a, v in inst.sets.items()]
    for takes, art, dur, rel_db in sets:
        if rel_db is None:
            rel_db = json.loads((HERE / "level_calibration.json").read_text(encoding="utf-8"))["stac_rel_db"]
        for _ in range(10):
            t = takes[int(rng.integers(len(takes)))]
            if not t.resid:
                off.append(99.0)
                continue
            p = sorted(t.resid)[int(rng.integers(len(t.resid)))]
            j = int(rng.integers(J_LO, J_HI + 1))
            y = inst.render([NE(p, 0.0, dur, 96, art, params={"_take": t.rel, "_s": j * GRID, "vib": 0.0})], seed=1)
            if inst.steady_cal and art != "staccato":       # calibrated on the held level, the attack's bump apart
                tl, lk = loudness_curve(y, 0.4, 0.05)
                steady = float(np.median(lk[(tl >= 0.7) & (tl <= 1.7)]))
                off.append(abs(steady - (inst.ref_lufs + rel_db - ATT_BUMP)))
                bump.append(float(lk.max()) - steady)
            else:
                off.append(abs(lufs_momentary_max(y) - (inst.ref_lufs + rel_db)))
    rep.check(f"{iid} level table is current: {len(off)} takes at a random pitch and colour against the reference (worst)",
              round(max(off), 2), max(off) <= 0.25, "<= 0.25 dB (else run saxophones_levelcal.py)")
    if bump:
        rep.check(f"{iid} attack table is current: a tongued attack over the held level, {len(bump)} takes (largest)",
                  round(max(bump), 2), max(bump) <= ATT_BUMP + 0.25, f"<= {ATT_BUMP + 0.25:.2f} dB (the table aims at {ATT_BUMP})")

    # 13. speed, and the seed ---------------------------------------------------------------------------------------------
    ev = dense_part(inst)
    t = time.time()
    y = inst.render(ev, seed=9)
    dt = time.time() - t
    rep.check(f"{iid} render 120 s of dense solo writing (s)", round(dt, 2), dt < 30.0, "< 30 s", f"{len(ev)} notes")
    rep.check(f"{iid} dense part peak (dBFS)", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1")
    rep.check(f"{iid} dense part: isolated clicks", len(find_clicks(y)), len(find_clicks(y)) <= 2, "<= 2", str(find_clicks(y)[:3]))
    ev2 = slur_line(mid - 6, mid + 6) + [NE(mid, 9.0 + 0.3 * k, 0.2, 90, "staccato") for k in range(4)]
    a, b, c = inst.render(ev2, seed=1), inst.render(ev2, seed=1), inst.render(ev2, seed=2)
    rep.check(f"{iid} same seed, same samples (slurs, staccato, vibrato)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    rep.check(f"{iid} another seed, another performance", bool(not np.array_equal(a, c)), not np.array_equal(a, c))


def subtone_checks(rep: Report, inst) -> None:
    """The baritone's subtone: a held articulation with recordings of its own, for the low register."""
    iid = inst.id
    lo, hi = (int(v) for v in inst.ranges["subtone"])
    worst, at, n = 0.0, "", 0
    for p in range(lo, hi + 1):
        for v in (40, 80):
            y = inst.render([NE(p, k * 0.6, 0.55, v, "subtone") for k in range(4)], seed=p)
            for k in range(4):
                c = abs(pitch_mean(y, p, k * 0.6, k * 0.6 + 0.55))
                n += 1
                if c > worst:
                    worst, at = c, f"{midi_to_name(p)} vel {v} repeat {k + 1}"
    rep.check(f"{iid} subtone pitch: worst note of {n} (every semitone, both takes)", round(worst, 2), worst <= 5.0,
              "|c|<=5 cents", at)
    step, ref, dark = 9.0, [], []
    for p in range(lo, hi + 1):
        L = [lufs_momentary_max(inst.render([NE(p, 0.0, 1.2, v, "subtone", params={"vib": 0.0})], seed=p)) for v in VELS]
        step = min(step, float(np.diff(L).min()))
        ref.append(L[VELS.index(96)])
        a = hcentroid(inst.render([NE(p, 0.0, 1.2, 60, "subtone", params={"vib": 0.0})], seed=p), p, 0.25, 1.1)
        b = hcentroid(inst.render([NE(p, 0.0, 1.2, 60, "sustain", params={"vib": 0.0})], seed=p), p, 0.25, 1.1)
        dark.append(a / b)
    rep.check(f"{iid} subtone: loudness rises with velocity at every semitone, smallest step", round(step, 2), step >= 0.0,
              ">= 0 dB")
    rep.check(f"{iid} subtone: level at velocity 96 over the semitones, spread", round(max(ref) - min(ref), 2),
              max(ref) - min(ref) <= 1.5, "<= 1.5 dB", f"median {np.median(ref):.2f} LUFS")
    rep.info(f"{iid} subtone against the sustain at velocity 60: centroid ratio (lowest / median / highest semitone)",
             f"{min(dark):.2f} / {np.median(dark):.2f} / {max(dark):.2f}")
    ev = [NE(p, 0.2 + k * 0.5, 0.5, 64, "subtone", params={"legato": k > 0}) for k, p in enumerate(list(range(lo, hi + 1, 2)) + [hi - 1, lo + 3])]
    y = inst.render(ev, seed=3)
    dips = [junction(y, e2.start, e1.pitch, e2.pitch)["dip_db"] for e1, e2 in zip(ev[:-1], ev[1:])]
    clicks = [click_score(y, e.start) for e in ev[1:]]
    errs = [abs(pitch_mean(y, e.pitch, e.start + 0.06, e.end - 0.01)) for e in ev]
    rep.check(f"{iid} subtone slurred (params.legato): dip (max) / junction click (max) / worst pitch",
              f"{max(dips):.2f} dB / {max(clicks):.2f} / {max(errs):.2f} c", max(dips) < 4.0 and max(clicks) < 12.0 and max(errs) <= 5.0,
              "< 4 dB / < 12 / <= 5 cents")
    y = inst.render([NE(lo + 6, 0.0, 9.0, 60, "subtone", params={"vib": 0.0})], seed=2)
    tl, lk = loudness_curve(y, 0.4, 0.05)
    seg = lk[(tl > 1.0) & (tl < 8.5)]
    rep.check(f"{iid} subtone 9 s note: loudness swing / clicks", f"{seg.max() - seg.min():.2f} dB / {len(find_clicks(y[: int(9.0 * SR)]))}",
              seg.max() - seg.min() < 2.0 and len(find_clicks(y[: int(9.0 * SR)])) == 0, "< 2 dB / 0")
    try:
        inst.render([NE(hi + 1, 0, 1, 60, "subtone")])
        rep.check(f"{iid} rejected: subtone above its recordings ({midi_to_name(hi + 1)})", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(f"{iid} rejected: subtone above its recordings ({midi_to_name(hi + 1)})", True, True, "PlayabilityError")


def section_checks() -> list[dict]:
    """Soprano, alto, tenor and baritone together (saxophones_section.py): what only shows when they play as one."""
    from saxophones_section import IDS as PARTS, measure, render
    rep = Report("section")
    dry, mix, ev, marks = render(seed=0)
    m = measure(dry, mix, ev, marks)
    worst = max(r["pitch_worst_cents"] for sec in m["sections"].values() for r in sec["parts"].values())
    rep.check("section: worst note of the four parts (chorale, hits, octaves, swell)", worst, worst <= 5.0, "|c|<=5 cents")
    ch = m["sections"]["chorale"]
    rep.check("section chorale: the four parts at one velocity, spread of their loudness", ch["balance_spread_db"],
              ch["balance_spread_db"] <= 2.0, "<= 2 dB", " ".join(f"{k.split('_')[0]} {v['lufs_median']}" for k, v in ch["parts"].items()))
    h = m["sections"]["hits"]
    rep.check("section hits: the four attacks land together (spread of the -20 dB points, worst hit)", h["hits_onset_spread_ms_max"],
              h["hits_onset_spread_ms_max"] <= 25.0, "<= 25 ms")
    sw = list(m["sections"]["swell"]["mix_lufs_at_s"].values())
    rep.check("section swell: the mix rises and falls (LUFS at 0.5, 2, 4, 5.5, 6.7 s)", " ".join(f"{v:.1f}" for v in sw),
              sw[0] < sw[1] < sw[2] and sw[2] > sw[3] > sw[4] and sw[2] - sw[0] >= 15.0, "up by >= 15 dB, then down")
    rep.check("section mix: peak (dBFS)", m["mix"]["peak_dbfs"], m["mix"]["peak_dbfs"] < -1.0, "< -1 (four parts at ff, equal gain)")
    rep.check("section mix: isolated clicks", m["mix"]["clicks"], m["mix"]["clicks"] == 0, "0")
    # beating between the parts of a chord: the octave doublings of the leitmotif are the strictest case (parts a
    # few cents apart beat slowly): the level of the mix under each held note against a steady tone
    oc = m["sections"]["octaves"]
    rep.info("section octaves: worst pitch per part (cents)", " ".join(f"{k.split('_')[0]} {v['pitch_worst_cents']}" for k, v in oc["parts"].items()))
    for name, sec in m["sections"].items():
        rep.info(f"section {name}: mix momentary max (LUFS) / peak (dBFS) / parts' median loudness",
                 f"{sec['mix_lufs_momentary_max']} / {sec['mix_peak_dbfs']} / " + " ".join(str(sec["parts"][i]["lufs_median"]) for i in PARTS))
    a2 = render(seed=0)[1]
    rep.check("section: same seed, same samples", bool(np.array_equal(mix, a2)), bool(np.array_equal(mix, a2)))
    return rep.rows


def run_one(iid: str) -> list[dict]:
    if iid == "section":
        return section_checks()
    rep = Report(iid)
    inst = create(iid)
    # Pitch in the battery: the core's YIN mean (through vibrato). Staccato is measured by sax_checks on every
    # semitone with a track of its own: a staccato note is 0.1-0.15 s of tone and then silence, which the battery's
    # 0.6 s window is not made for (the woodwinds folder documents the same).
    held = ["sustain", "legato", "marcato"] + [a for a in inst.sets if a in inst.ranges]
    standard_battery(rep, inst, pitched=held, sustained=held, pitch_method="yin")
    sax_checks(rep, inst)
    if "subtone" in inst.ranges:
        subtone_checks(rep, inst)
    rep.info(f"{iid} test time (s)", round(time.time() - rep.t0, 1))
    return rep.rows


def main(ids):
    from concurrent.futures import ProcessPoolExecutor
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=min(2, len(ids))) as ex:      # contract: at most 2 processes
        results = list(ex.map(run_one, ids))
    all_rows, fails = [], 0
    for iid, rows in zip(ids, results):
        rep = Report(iid)
        rep.rows = rows
        rep.finish(None, exit=False)
        all_rows += [{**r, "instrument": iid} for r in rows]
        fails += len(rep.failures)
    (HERE / "test_results.json").write_text(json.dumps({"name": "saxophones", "ids": ids, "failures": fails,
                                                        "rows": all_rows}, indent=1, default=str), encoding="utf-8", newline="\n")
    print(f"\n== saxophones: {len(all_rows)} rows, {fails} failures, {time.time() - t0:.0f} s wall")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
