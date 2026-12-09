"""Tests for recorder_soprano, recorder_alto, recorder_tenor, recorder_bass: core.testkit.standard_battery for each
id + the recorder checks (pitch at every semitone and that it stands still, level at every semitone, velocity ->
loudness at every semitone, short notes against held ones, clicks, releases, slurs, runs of short notes, vibrato only
on request, determinism) + one consort check with all four.

    python music/instruments/recorders/test_recorders.py                     (all four, about 2 min, 2 processes)
    python music/instruments/recorders/test_recorders.py recorder_alto       (one id; test_results.json holds only it)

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

from core import SR  # noqa: E402
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db,  # noqa: E402
                           pitch_track_yin, release_report, true_peak_db)
from core.events import NoteEvent as NE  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402
from recorders_metrics import (attack_difference, body_level, env_db, hcentroid, junction, k_level, onset_time,  # noqa: E402
                               pitch_mean, pitch_track, rise_time, similarity, vibrato)


def replays(segs: list, p: float) -> tuple[int, float, float]:
    """Neighbouring notes that are one take played again: correlation above 2.5 f0 of 0.95 or more AND level
    envelopes of the first 100 ms within 0.5 dB rms (one take replayed reads 0.95-1.0 and 0.0-0.45; two takes of a
    nearly pure tone can correlate at 0.9, but they do not start alike). Returns (count, highest correlation,
    smallest envelope difference)."""
    sim = [similarity(a, b, p) for a, b in zip(segs[:-1], segs[1:])]
    env = [attack_difference(a, b) for a, b in zip(segs[:-1], segs[1:])]
    return sum(s_ >= 0.95 and e_ < 0.5 for s_, e_ in zip(sim, env)), max(sim), min(env)

IDS = ["recorder_soprano", "recorder_alto", "recorder_tenor", "recorder_bass"]
DYN_VELS = [20, 30, 36, 44, 50, 56, 60, 62, 64, 66, 68, 72, 78, 86, 92, 100, 108, 118, 127]


def slur_phrases(lo: int, hi: int) -> list[list[NE]]:
    """Slurred phrases that cover the range: steps, thirds, a fifth and an octave from every third semitone."""
    out = []
    for p in range(lo, hi + 1, 3):
        seq, t = [], 0.2
        for iv in (0, 2, 3, 1, 7, 3, 12, 5, 0):
            q = p + iv
            if q > hi:
                q -= 12
            if q < lo or (seq and q == seq[-1].pitch):
                continue
            seq.append(NE(q, t, 0.45, 88, "legato"))
            t += 0.45
        if len(seq) >= 3:
            out.append(seq)
    return out


def run_of(p: int, vel: float, art: str, n: int = 8, dt: float = 0.125, lo: int = 0, hi: int = 127) -> list[NE]:
    """n notes of dt seconds up and down a scale fragment around p."""
    steps = [0, 2, 4, 5, 7, 5, 4, 2]
    ps = [p + s if p + 7 <= hi else p - (7 - s) for s in steps]
    return [NE(int(np.clip(q, lo, hi)), 0.1 + k * dt, dt * (0.5 if art == "staccato" else 0.92), vel, art)
            for k, q in zip(range(n), ps * 2)]


def dense_part(inst, seconds: float = 120.0, seed: int = 5) -> list[NE]:
    rng = np.random.default_rng(seed)
    lo, hi = inst.ranges["sustain"]
    ev, t, p = [], 0.0, int((lo + hi) / 2)
    while t < seconds:
        mode = rng.integers(0, 3)
        if mode == 0:
            for _ in range(8):
                p = int(np.clip(p + rng.integers(-3, 4), lo, hi))
                ev.append(NE(p, t, 0.3125, 70 + rng.integers(0, 30), "legato"))
                t += 0.3125
        elif mode == 1:
            for _ in range(8):
                p = int(np.clip(p + rng.integers(-2, 3), lo, hi))
                ev.append(NE(p, t, 0.15625, 90, "staccato"))
                t += 0.15625
        else:
            ev.append(NE(p, t, 2.5, 70, "sustain", expr=[[0, 0.5], [1.5, 1.0], [2.5, 0.7]]))
            t += 2.5
    return [e for e in ev if e.start < seconds]


def recorder_checks(rep: Report, inst) -> None:
    iid = inst.id
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    mid = (lo + hi) // 2
    rng_all = range(lo, hi + 1)
    n_semi = hi - lo + 1

    # 1. pitch at EVERY semitone, held notes at p and f: mean, how far it wanders, the core's spectral measure --
    worst = wander = spec = onset_c = 0.0
    at = at_w = ""
    for p in rng_all:
        for v in (40, 110):
            y = inst.render([NE(p, 0.0, 2.0, v, "sustain")], seed=p)
            c, a = pitch_track(y, p, 0.15, 1.9)
            w = 10 ** (a / 10)
            m = float((c * w).sum() / w.sum())
            if abs(m) > worst:
                worst, at = abs(m), f"{midi_to_name(p)} vel {v}"
            sd = float(np.sqrt((w * (c - m) ** 2).sum() / w.sum()))
            if sd > wander:
                wander, at_w = sd, midi_to_name(p)
            spec = max(spec, abs(measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"]))
            onset_c = max(onset_c, abs(pitch_mean(y, p, 0.02, 0.10)))
    rep.check(f"{iid} pitch, every semitone held, p and f ({2 * n_semi} notes): worst mean", round(worst, 2), worst <= 5.0,
              "|c|<=5 cents", at)
    rep.check(f"{iid} pitch stands still: largest wander inside a held note (sd, 0.15-1.9 s)", round(wander, 2), wander <= 2.0,
              "<= 2 cents", at_w)
    rep.info(f"{iid} pitch, core spectral measure, worst / mean pitch of a note's first 20-100 ms, worst (cents)",
             f"{spec:.2f} / {onset_c:.1f}", "15 % of the tongue's own scoop is left in")

    # 2. pitch does not follow the level: the same note from pp to ff, and across a crescendo -------------------
    drift = 0.0
    for p in range(lo, hi + 1, 3):
        cs = [pitch_mean(inst.render([NE(p, 0.0, 1.2, v, "sustain")], seed=3), p, 0.2, 1.1) for v in (20, 64, 127)]
        drift = max(drift, max(cs) - min(cs))
    y = inst.render([NE(mid, 0.0, 4.0, 127, "sustain", expr=[[0.0, 0.15], [3.5, 1.0], [4.0, 1.0]])], seed=3)
    cr = pitch_mean(y, mid, 3.0, 3.9) - pitch_mean(y, mid, 0.3, 1.2)
    rep.check(f"{iid} pitch against velocity 20 / 64 / 127 (every 3rd semitone): largest difference", round(drift, 3),
              drift <= 1.0, "<= 1 cent")
    rep.check(f"{iid} pitch across a crescendo pp -> ff on one note (last second minus first)", round(cr, 3), abs(cr) <= 1.0,
              "|c| <= 1 cent", "on the instrument: about +3 cents per dB (README)")

    # 3. level at EVERY semitone at velocity 96, and velocity -> loudness at EVERY semitone -------------------
    for art, dur in (("sustain", 2.0), ("staccato", 0.25)):
        ref, steps, spans, wat = [], 9.0, [], ""
        for p in rng_all:
            L = [lufs_momentary_max(inst.render([NE(p, 0.0, dur, v, art)], seed=p)) for v in DYN_VELS]
            d = np.diff(L)
            if d.min() < steps:
                k = int(np.argmin(d))
                steps, wat = float(d.min()), f"{midi_to_name(p)} vel {DYN_VELS[k]}->{DYN_VELS[k + 1]}"
            spans.append(L[-1] - L[0])
            ref.append(lufs_momentary_max(inst.render([NE(p, 0.0, dur, 96, art)], seed=p)))
        ref = np.array(ref)
        if art == "sustain":
            rep.check(f"{iid} sustain velocity 96 at every semitone (LUFS M-max): furthest from -20", round(float(ref[np.argmax(np.abs(ref + 20))]), 2),
                      float(np.max(np.abs(ref + 20))) <= 0.5, "-20 +-0.5", f"{ref.min():.2f} .. {ref.max():.2f}")
        else:
            rep.info(f"{iid} staccato velocity 96 at every semitone (LUFS M-max of the short note): min .. max",
                     f"{ref.min():.2f} .. {ref.max():.2f}", "the tone of a short note is as loud as a held one (check 4)")
            rep.check(f"{iid} staccato velocity 96: spread over the range", round(float(ref.max() - ref.min()), 2),
                      ref.max() - ref.min() <= 3.0, "<= 3 dB")
        rep.check(f"{iid} {art}: velocity -> loudness at every semitone ({n_semi} x {len(DYN_VELS)} notes), smallest step",
                  round(steps, 2), steps > 0.0, "> 0 dB (no step down)", wat)
        rep.info(f"{iid} {art}: loudness velocity 20 -> 127 (dB, min / median / max over the range)",
                 f"{min(spans):.1f} / {np.median(spans):.1f} / {max(spans):.1f}")

    # 4. a short note's tone against a held note's, same velocity, every semitone, every take it cycles through ---
    dv, lens = [], []
    for p in rng_all:
        s = k_level(inst.render([NE(p, 0.0, 2.0, 96, "sustain")], seed=p), 0.6, 1.8)
        y = inst.render([NE(p, 0.5 * k, 0.2, 96, "staccato") for k in range(4)], seed=p)
        for k in range(4):
            dv.append(body_level(y, 0.5 * k, 0.5 * k + 0.45) - s)
            t, e = env_db(y[int(0.5 * k * SR): int((0.5 * k + 0.5) * SR)])
            lens.append(float(t[np.nonzero(e > e.max() - 40)[0][-1]]))
    dv = np.array(dv)
    rep.check(f"{iid} staccato: loudest 100 ms against the held note's steady level, every semitone and take (dB)",
              f"{dv.min():+.2f} .. {dv.max():+.2f}", float(np.max(np.abs(dv))) <= 1.0, "within +-1 dB")
    rep.check(f"{iid} staccato is short: 40 dB down after (s, longest)", round(max(lens), 3), max(lens) <= 0.4, "<= 0.4 s",
              f"shortest {min(lens):.3f}")
    worst_s, at = 0.0, ""
    for p in rng_all:
        for v in (40, 75, 115):
            y = inst.render([NE(p, 0.5 * k, 0.2, v, "staccato") for k in range(4)], seed=p + v)
            for k in range(4):
                c = abs(pitch_mean(y, p, 0.5 * k + 0.005, 0.5 * k + 0.3))
                if c > worst_s:
                    worst_s, at = c, f"{midi_to_name(p)} vel {v}"
    rep.check(f"{iid} pitch, every semitone staccato, 3 velocities x 4 repeats ({12 * n_semi} notes): worst", round(worst_s, 2),
              worst_s <= 5.0, "|c|<=5 cents", at)

    # 5. colour: how much it really changes with velocity ------------------------------------------------------
    ratios, shelf = [], []
    for p in range(lo, hi + 1, 2):
        a = inst.render([NE(p, 0.0, 1.2, 30, "sustain")], seed=3)
        b = inst.render([NE(p, 0.0, 1.2, 120, "sustain")], seed=3)
        ratios.append(hcentroid(b, p, 0.3, 1.1) / hcentroid(a, p, 0.3, 1.1))
        from recorders_metrics import harmonics
        ha, hb = harmonics(a, p, 0.3, 1.1), harmonics(b, p, 0.3, 1.1)
        k = min(len(ha), 5)
        if k >= 3:
            shelf.append(float(np.mean((hb[2:k] - hb[0]) - (ha[2:k] - ha[0]))))
    rep.check(f"{iid} colour: harmonic centroid velocity 120 / 30 (median over the range)", round(float(np.median(ratios)), 3),
              np.median(ratios) >= 1.0 and min(ratios) >= 0.999, ">= 1.0, never darker when louder",
              f"min {min(ratios):.3f} max {max(ratios):.3f}")
    rep.info(f"{iid} colour: harmonics 3-5 against the fundamental, velocity 120 minus 30 (dB, median / max)",
             f"{np.median(shelf):+.2f} / {max(shelf):+.2f}", "one recorded dynamic: velocity is level, hardly colour")

    # 6. onsets, clicks, releases ----------------------------------------------------------------------------
    w_on = w_ri = w_so = 0.0
    n_clicks, w_off = 0, -99.0
    for p in rng_all:
        y = inst.render([NE(p, 0.0, 2.0, 96, "sustain")], seed=p)
        w_on, w_ri = max(w_on, onset_time(y, 0.0)), max(w_ri, rise_time(y, 0.0))
        n_clicks += len(find_clicks(y))
        w_off = max(w_off, click_score(y, 2.0))
        ys = inst.render([NE(p, 0.0, 0.25, 96, "staccato")], seed=p)
        t, e = env_db(ys)
        w_so = max(w_so, float(t[np.nonzero(e > e.max() - 20)[0][0]]))
    rep.check(f"{iid} sustain onset: -20 dB point after the note start (worst)", round(w_on, 3), w_on <= 0.03, "<= 30 ms")
    rep.check(f"{iid} sustain onset: within 3 dB of the steady level after (worst)", round(w_ri, 3), w_ri <= 0.1, "<= 100 ms")
    rep.check(f"{iid} staccato onset: -20 dB re peak (worst)", round(w_so, 3), w_so <= 0.03, "<= 30 ms")
    rep.check(f"{iid} held notes at every semitone: isolated clicks", n_clicks, n_clicks == 0, "0")
    rep.check(f"{iid} note-off click score at every semitone (worst)", round(w_off, 2), w_off < 12.0, "< 12 dB")
    w_end, w_rise, t60 = -200.0, 0.0, 0.0
    for p in range(lo, hi + 1, 3):
        for art in ("sustain", "legato"):
            r = release_report(inst.render([NE(p, 0.0, 1.0, 100, art)], seed=7), 1.0)
            w_end, w_rise = max(w_end, r["end_level_dbfs"]), max(w_rise, r["max_rise_db"])
            t60 = max(t60, r["t60_s"] or 9.0)
    rep.check(f"{iid} release at every 3rd semitone: buffer ends at (dBFS, worst)", round(w_end, 1), w_end < -70.0, "< -70")
    rep.check(f"{iid} release: largest re-swell", round(w_rise, 2), w_rise < 4.0, "< 4 dB")
    rep.check(f"{iid} release: 60 dB down after (s, longest)", round(t60, 3), t60 <= 0.4, "<= 0.4 s")

    # 7. slurs: every join clean (no click, no hole, no smear), every slurred note in tune --------------------
    cl, dips, res, pc, ap, iso, nj = [], [], [], [], [], 0, 0
    for seq in slur_phrases(lo, hi):
        y = inst.render(seq, seed=seq[0].pitch)
        iso += len(find_clicks(y))
        pc += [abs(pitch_mean(y, e.pitch, e.start + 0.05, e.end - 0.03)) for e in seq]
        for a, b in zip(seq[:-1], seq[1:]):
            nj += 1
            cl.append(click_score(y, b.start))
            j = junction(y, b.start, a.pitch, b.pitch)
            dips.append(j["dip_db"])
            if np.isfinite(j["old_residue_db"]):
                res.append(j["old_residue_db"])
            # one pitch after the join: a mixture of old and new is not periodic
            _, apv = pitch_track_yin(y, midi_to_hz(b.pitch), t0=b.start + 0.06, t1=b.start + 0.26)
            ap.append(float(np.median(apv)))
    rep.check(f"{iid} slurs ({nj} joins over the range): worst click score", round(max(cl), 2), max(cl) < 12.0, "< 12 dB")
    rep.check(f"{iid} slurs: deepest level dip at a join", round(max(dips), 2), max(dips) < 3.0, "< 3 dB (no hole)")
    rep.check(f"{iid} slurs: old pitch left 60-120 ms after a join (worst of {len(res)} measurable joins)", round(max(res), 2),
              max(res) < -15.0, "< -15 dB (no smear)")
    rep.check(f"{iid} slurs: aperiodicity 60-260 ms after a join (YIN, worst of all {nj})", round(max(ap), 3), max(ap) < 0.2,
              "< 0.2 (one pitch)")
    rep.check(f"{iid} slurs: worst pitch of a slurred note (from 50 ms after the join)", round(max(pc), 2), max(pc) <= 5.0,
              "|c|<=5 cents")
    rep.check(f"{iid} slurs: isolated clicks", iso, iso == 0, "0")
    # a slur is not a second tongue: the first 60 ms of a slurred note carry no attack (their level stays at the
    # held tone's, where a tongued note has to rise from nothing)
    y = inst.render([NE(mid, 0.2, 0.6, 90, "legato"), NE(mid + 2, 0.8, 0.6, 90, "legato")], seed=2)
    t, e = env_db(y)
    lowest = float(e[(t > 0.78) & (t < 0.86)].min() - np.median(e[(t > 0.5) & (t < 0.75)]))
    rep.check(f"{iid} slur: lowest 5 ms level across the join against the held tone", round(lowest, 2), lowest > -3.0, "> -3 dB")
    y2 = inst.render([NE(mid, 0.2, 0.6, 90, "sustain"), NE(mid + 2, 0.8, 0.6, 90, "sustain")], seed=2)
    t, e = env_db(y2)
    tong = float(e[(t > 0.78) & (t < 0.86)].min() - np.median(e[(t > 0.5) & (t < 0.75)]))
    rep.check(f"{iid} tongued: the same two notes re-articulated dip by", round(tong, 2), tong < -3.0, "< -3 dB (a new attack)")

    # 8. runs of short notes at p and f: every note lands (level spread), tongued and staccato -----------------
    for art in ("staccato", "sustain"):
        for name, vel in (("p", 45), ("f", 105)):
            sp, off = [], []
            for p in range(lo, hi - 6, 4):
                ev = run_of(p, vel, art, lo=lo, hi=hi)
                y = inst.render(ev, seed=p)
                lv = [body_level(y, e.start, e.start + 0.125, 0.06) for e in ev]
                sp.append(max(lv) - min(lv))
                held = k_level(inst.render([NE(p, 0.0, 2.0, vel, "sustain")], seed=p), 0.6, 1.8)
                off.append(float(np.median(lv)) - held)
            rep.check(f"{iid} run of 0.125 s notes, {art}, {name} (velocity {vel}): level spread note to note (worst)",
                      round(max(sp), 2), max(sp) <= 3.0, "<= 3 dB", f"median {np.median(sp):.2f}; the notes' loudest 60 ms sit "
                      f"{np.median(off):+.1f} dB against a held note")

    # 9. repeated notes are not one recording replayed --------------------------------------------------------
    st = inst.stretch()
    for art, key, dt, dur, L in (("staccato", "staccato", 0.4, 0.2, 0.15), ("sustain", "tongued", 0.5, 0.45, 0.2)):
        single = [midi_to_name(p) for p in rng_all if len(st[key][p]) == 1]
        n_rep, sims, envs, spr, on = 0, [], [], [], []
        for p in rng_all:
            yy = inst.render([NE(p, dt * k, dur, 96, art) for k in range(8)], seed=p)
            m = yy.mean(axis=1)
            segs = [m[int(dt * k * SR): int(dt * k * SR) + int(L * SR)] for k in range(8)]
            if len(st[key][p]) > 1:
                r = replays(segs, p)
                n_rep += r[0]
                sims.append(r[1])
                envs.append(r[2])
            lv = [body_level(yy, dt * k, dt * k + (0.39 if art == "staccato" else 0.12)) for k in range(8)]
            spr.append(max(lv) - min(lv))
            on.append(max(onset_time(yy, dt * k, 0.2, 0.4) for k in range(8)) if art == "sustain" else 0.0)
        what = "staccato" if art == "staccato" else "tongued held"
        rep.check(f"{iid} eight repeated {what} notes, every semitone: neighbours that are one take replayed", n_rep, n_rep == 0,
                  "0", f"highest correlation above 2.5 f0 {max(sims):.2f}, least different starts {min(envs):.2f} dB; "
                  f"semitones with a single take (replayed): {', '.join(single) or 'none'}")
        rep.check(f"{iid} eight repeated {what} notes: level spread (worst)", round(max(spr), 2),
                  max(spr) <= (2.0 if art == "staccato" else 3.0), "<= 2 dB" if art == "staccato" else "<= 3 dB (loudest 100 ms of the first 120 ms)",
                  f"median {np.median(spr):.2f}")
        if art == "sustain":
            rep.check(f"{iid} eight repeated tongued held notes: latest -20 dB point of any start", round(max(on), 3),
                      max(on) <= 0.03, "<= 30 ms")

    # 10. long notes, expression, the breath entry -----------------------------------------------------------
    y = inst.render([NE(mid, 0.0, 14.0, 90, "sustain")], seed=2)
    tl, lk = loudness_curve(y, 0.4, 0.05)
    seg = lk[(tl > 1.0) & (tl < 13.5)]
    rep.check(f"{iid} 14 s note: isolated clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    rep.check(f"{iid} 14 s note: loudness swing 1-13.5 s", round(float(seg.max() - seg.min()), 2), seg.max() - seg.min() < 1.0,
              "< 1 dB (no pumping at the loop, no drift)")
    c, _ = pitch_track(y, mid, 0.5, 13.5)
    rep.check(f"{iid} 14 s note: pitch range", round(float(c.max() - c.min()), 2), c.max() - c.min() <= 4.0, "<= 4 cents")
    worst_len = 0.0
    for p in range(lo, hi + 1, 4):
        lv = [k_level(inst.render([NE(p, 0.0, d, 96, "sustain")], seed=p), max(0.1, d - 0.3), d) for d in (0.4, 1.0, 3.0, 8.0)]
        worst_len = max(worst_len, max(lv) - min(lv))
    rep.check(f"{iid} the level at the end of a 0.4 / 1 / 3 / 8 s note (every 4th semitone): largest difference",
              round(worst_len, 2), worst_len <= 1.0, "<= 1 dB (a note's loudness does not depend on its length)")
    y = inst.render([NE(mid, 0.0, 4.0, 127, "sustain", expr=[[0.0, 0.15], [3.5, 1.0], [4.0, 1.0]])], seed=3)
    tl, lk = loudness_curve(y, 0.4, 0.05)
    up = lk[(tl > 0.4) & (tl < 3.6)]
    rep.check(f"{iid} crescendo on one note (expr 0.15 -> 1): rise", round(float(up[-1] - up[0]), 2), up[-1] - up[0] >= 12.0,
              ">= 12 dB", f"largest fall on the way {max(0.0, float(-np.diff(up).min())):.2f} dB")
    rep.check(f"{iid} crescendo: never falls on the way", round(float(np.diff(up).min()), 3), np.diff(up).min() > -0.1, "> -0.1 dB")
    y = inst.render([NE(mid, 0.0, 3.0, 96, "sustain", expr=[[0.0, 1.0], [2.5, 0.0], [3.0, 0.0]])], seed=3)
    end = 20 * np.log10(np.abs(y[int(2.6 * SR): int(3.0 * SR)]).max() + 1e-12)
    rep.check(f"{iid} diminuendo to expr 0: the last 0.4 s peak at (dBFS)", round(float(end), 1), end < -60.0, "< -60 (niente)")
    y = inst.render([NE(mid, 0.0, 1.5, 96, "sustain", params={"attack": 0.3})], seed=3)
    rt = rise_time(y, 0.0, 0.6, 1.4)
    rep.check(f"{iid} params.attack = 0.3: the tone comes within 3 dB after (s)", round(rt, 3), 0.1 <= rt <= 0.3, "0.1 .. 0.3 s")

    # 11. vibrato only on request -----------------------------------------------------------------------------
    y0 = inst.render([NE(mid, 0.0, 3.5, 100, "sustain")], seed=4)
    y1 = inst.render([NE(mid, 0.0, 3.5, 100, "sustain", params={"vib": 1.0})], seed=4)
    d0, _, a0 = vibrato(y0, mid, 1.0, 3.4)
    d1, r1, a1 = vibrato(y1, mid, 1.0, 3.4)
    e1, _, _ = vibrato(y1, mid, 0.0, 0.5)
    rep.check(f"{iid} straight by default: 3-9 Hz pitch movement of a held note", round(d0, 2), d0 < 1.0, "< 1 cent",
              f"level movement {a0:.2f} dB")
    rep.check(f"{iid} params.vib = 1: depth (cents, peak)", round(d1, 2), 4.5 <= d1 <= 7.5, "4.5 .. 7.5 (design 6)")
    rep.check(f"{iid} params.vib = 1: rate (Hz)", round(r1, 2), 4.8 <= r1 <= 5.9, "4.8 .. 5.9 (design 5.42)")
    rep.info(f"{iid} params.vib = 1: level modulation (dB peak) / depth in the first 0.5 s (cents)", f"{a1:.2f} / {e1:.2f}")
    pv = pitch_mean(y1, mid, 1.0, 3.4)
    rep.check(f"{iid} params.vib = 1: mean pitch of the note", round(pv, 2), abs(pv) <= 3.0, "|c|<=3 cents")

    # 12. the rest: rumble, one channel, polyphony, range, seeds, speed ------------------------------------------
    from scipy import signal as _sig
    worst_sub = -200.0
    for p in range(lo, hi + 1, 3):
        for v in (35, 100):
            y = inst.render([NE(p, 0.0, 2.0, v, "sustain")], seed=3)[int(0.3 * SR):int(1.8 * SR)].mean(axis=1)
            f, P = _sig.welch(y, SR, nperseg=16384)
            worst_sub = max(worst_sub, 10 * np.log10(P[(f > 15) & (f < 0.6 * midi_to_hz(p))].sum() / P.sum() + 1e-20))
    rep.check(f"{iid} energy below 0.6 f0 (worst, every 3rd semitone, velocity 35 / 100)", round(float(worst_sub), 1),
              worst_sub < -40.0, "< -40 dB")
    y = inst.render(run_of(mid, 90, "sustain", lo=lo, hi=hi), seed=1)
    rep.check(f"{iid} both channels carry the same signal (largest difference)", float(np.max(np.abs(y[:, 0] - y[:, 1]))),
              bool(np.array_equal(y[:, 0], y[:, 1])), "0 (one player, one microphone: a mono sum loses nothing)")
    try:
        inst.render([NE(mid, 0, 1, 90), NE(mid + 4, 0.2, 1, 90)])
        rep.check(f"{iid} two notes at once rejected (one player)", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(f"{iid} two notes at once rejected (one player)", True, True, "PlayabilityError")
    bad = 0
    for p, art in ((lo - 1, "sustain"), (hi + 1, "sustain"), (lo - 1, "staccato"), (hi + 1, "legato")):
        try:
            inst.render([NE(p, 0, 0.5, 90, art)])
        except PlayabilityError:
            bad += 1
    rep.check(f"{iid} the notes just outside the range are rejected", bad, bad == 4, "4 of 4")
    st = inst.stretch()
    far = max(abs(s) for art in st for v in st[art].values() for _, s in v)
    moved = {art: sum(min(abs(s) for _, s in v) > 0 for v in st[art].values()) for art in st}
    rep.check(f"{iid} furthest a recording is moved (semitones)", far, far <= 2, "<= 2",
              f"semitones with no recording of their own: sustain {moved['sustain']}, staccato {moved['staccato']} of {n_semi}")
    seq = slur_phrases(lo, hi)[1]
    a, b = inst.render(seq, seed=1), inst.render(seq, seed=2)
    rep.check(f"{iid} seed changes the performance", bool(not np.array_equal(a, b)), not np.array_equal(a, b))
    ev = dense_part(inst)
    t = time.time()
    y = inst.render(ev, seed=9)
    dt = time.time() - t
    rep.check(f"{iid} render 120 s dense solo part (s)", round(dt, 2), dt < 30.0, "< 30 s", f"{len(ev)} notes")
    rep.check(f"{iid} dense part peak (dBFS)", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1")
    fc = find_clicks(y)
    rep.check(f"{iid} dense part: isolated clicks", len(fc), len(fc) == 0, "0", str(fc[:3]))
    b2 = inst.render(ev, seed=9)
    rep.check(f"{iid} dense part: same notes and seed, same samples", bool(np.array_equal(y, b2)), bool(np.array_equal(y, b2)))


def run_one(iid: str) -> list[dict]:
    rep = Report(iid)
    inst = create(iid)
    # Staccato pitch is measured on every semitone and take by recorder_checks (an energy-weighted track): the
    # battery's spectral measure over 0.6 s of a 0.2 s note reads a split line (the staccato row below is info).
    standard_battery(rep, inst, pitched=["sustain", "legato"], sustained=["sustain", "legato"])
    lo, hi = inst.ranges["staccato"]
    w = max(abs(measure_f0(inst.render([NE(p, 0.0, 2.0, 96, "staccato")], seed=1), midi_to_hz(p), t0=0.03, t1=0.6)["cents"])
            for p in range(int(lo), int(hi) + 1, 5))
    rep.info(f"{iid} staccato pitch, the battery's spectral measure (info)", round(float(w), 2))
    recorder_checks(rep, inst)
    rep.info(f"{iid} test time (s)", round(time.time() - rep.t0, 1))
    return rep.rows


def consort_rows() -> list[dict]:
    """All four together: a chord at the reference dynamic and at ff, summed dry (what the mixer receives); and that
    the engine's breath constants are the ones calibration.json measured."""
    rep = Report("consort")
    import recorders_engine as eng
    from recorders_takes import calibration
    b = calibration()["summary"]["breath"]
    want = (round(b["upper_harmonic_db_per_db"]["median"] - 1.0, 2), b["vibrato_rate_hz_median"],
            round(b["vibrato_depth_cents_median"] / b["vibrato_am_db_median"], 1))
    have = (eng.TILT_PER_DB, eng.VIB_RATE, eng.VIB_CENTS_PER_DB)
    rep.check("engine constants = calibration.json (shelf dB per dB, vibrato Hz, cents per dB)", str(have), have == want, str(want))
    insts = {i: create(i) for i in IDS}
    chord = {"recorder_soprano": 81, "recorder_alto": 77, "recorder_tenor": 72, "recorder_bass": 53}     # F major
    for name, vel in (("velocity 96", 96), ("velocity 127", 127)):
        y = sum(insts[i].render([NE(p, 0.0, 3.0, vel, "sustain")], seed=1) for i, p in chord.items())
        rep.info(f"consort: four-part chord F3 C5 F5 A5, {name}, dry sum (LUFS M-max / peak dBFS / true peak)",
                 f"{lufs_momentary_max(y):.2f} / {peak_db(y):.2f} / {true_peak_db(y):.2f}")
        if vel == 127:
            rep.check("consort: four parts at ff, dry sum peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
    y = sum(insts[i].render([NE(p, 0.0, 3.0, 96, "sustain")], seed=1) for i, p in chord.items())
    for i, p in chord.items():
        c = pitch_mean(y, p, 0.3, 2.8)
        rep.check(f"consort: {i.split('_')[1]} in the chord, pitch of its fundamental", round(c, 2), abs(c) <= 5.0, "|c|<=5 cents")
    return rep.rows


def main(ids):
    from concurrent.futures import ProcessPoolExecutor
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=min(2, len(ids))) as ex:      # contract: at most 2 processes
        results = list(ex.map(run_one, ids))
    names = list(ids)
    if len(ids) == len(IDS):
        results.append(consort_rows())
        names.append("consort")
    all_rows, fails = [], 0
    for iid, rows in zip(names, results):
        rep = Report(iid)
        rep.rows = rows
        rep.finish(None, exit=False)
        all_rows += [{**r, "instrument": iid} for r in rows]
        fails += len(rep.failures)
    (HERE / "test_results.json").write_text(json.dumps({"name": "recorders", "ids": list(ids), "failures": fails,
                                                        "rows": all_rows}, indent=1, default=str), encoding="utf-8", newline="\n")
    print(f"\n== recorders: {len(all_rows)} rows, {fails} failures, {time.time() - t0:.0f} s wall")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
