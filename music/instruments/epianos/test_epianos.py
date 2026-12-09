"""Tests for rhodes, wurlitzer, electric_grand and pianet. Run from the repo root:

    python music/instruments/epianos/test_epianos.py [ids...]     (exits 1 on any failure; writes test_results.json)

1. core.testkit.standard_battery for each instrument (contract section 5), limits as they are. One exception,
   argued in the README: for the wurlitzer and the electric grand the battery measures the pitch of `sustain`
   only. Its window for short notes (0.03..0.6 s) cannot tell 5 cents on a bass note that the damper stops after
   0.18 s; `staccato` is the sustain note let go early, which is checked sample by sample on all four
   (staccato()), and its readings in that window are reported.
2. Electric-piano checks: pitch of every key and of every layer; level of every key; loudness rising with velocity
   with no step down (every second velocity on three keys) and the measured velocity table; the colour rising with
   velocity and continuous across the layer switches; decays (monotone, and across the point where a continued
   tail takes over from the recording); dampers (bass slower, undamped top keys ring on); the sustain pedal,
   and a pedal that outlasts the last written note (the note rings to the pedal's end and the render ends in
   silence); the Pianet's release sound; repeated notes; clicks at note-offs in fast playing; the tremolo (off by
   default, rate, depth, panning or amplitude); headroom and the output limiter; determinism; render speed.
   For the Rhodes: from which velocity each octave has anything above its second harmonic (speaks()).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
from scipy import signal  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import click_score, lufs_momentary_max, measure_f0, peak_db, true_peak_db  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import epianos_lib as L  # noqa: E402
import instrument as EP  # noqa: E402

N = NoteEvent
IDS = ("rhodes", "wurlitzer", "electric_grand", "pianet")
STACCATO_PITCH_UNREADABLE = ("wurlitzer", "electric_grand")     # README: the staccato exception in the battery


def rms_db(x: np.ndarray, t0: float, t1: float) -> float:
    seg = x[int(t0 * SR):int(t1 * SR)]
    return float(10 * np.log10(np.mean(np.asarray(seg, dtype=np.float64) ** 2) + 1e-30))


def colour_db(y: np.ndarray, f0: float) -> float:
    """Energy above the second harmonic (2.5 f0), and above 800 Hz at least (a bass string has nearly all of its
    energy over 2.5 f0 at any dynamic), relative to all; first 0.4 s."""
    m = y[: int(0.4 * SR)].mean(axis=1)
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2
    f = np.fft.rfftfreq(len(m), 1 / SR)
    return float(10 * np.log10(S[f > max(2.5 * f0, 800.0)].sum() / (S.sum() + 1e-30) + 1e-30))


def keys3(inst) -> list[int]:
    lo, hi = inst.LOW, inst.HIGH
    return [lo + 7, (lo + hi) // 2, hi - 9]


def battery(rep: Report, inst) -> None:
    sub = Report(inst.id)
    pitched = ["sustain"] if inst.id in STACCATO_PITCH_UNREADABLE else ["sustain", "staccato"]
    standard_battery(sub, inst, pitched=pitched, sustained=["sustain"], reference_art="sustain")
    for r in sub.rows:
        r = dict(r)
        r["check"] = f"{inst.id}: {r['check']}"
        rep.rows.append(r)


def staccato(rep: Report, inst) -> None:
    """Staccato is the sustain note let go early: the same samples until the key comes up, then the damper."""
    same, short = True, True
    for k in range(inst.LOW, inst.HIGH + 1, 6):
        a = inst.render([N(k, 0.0, 2.0, 96, "sustain")], seed=1)
        b = inst.render([N(k, 0.0, 2.0, 96, "staccato")], seed=1)
        n = int(0.18 * SR)                        # a 2 s staccato note: the key comes up after 0.18 s
        # (to 1e-6: the two notes differ in length, and so does the rounding inside the FFT of the morph EQ)
        same = same and bool(np.max(np.abs(a[:n] - b[:n])) < 1e-6)
        if inst.DAMPER_TOP is None or k <= inst.DAMPER_TOP:
            short = short and rms_db(b.mean(axis=1), 0.9, 1.0) < rms_db(a.mean(axis=1), 0.9, 1.0) - 30.0
    rep.check(f"{inst.id}: staccato = the sustain note until the key comes up (same samples to -120 dBFS, every 6th key)", same, same)
    rep.check(f"{inst.id}: staccato is short (0.9 s in: 30 dB under the held note; keys with a damper)", short, short)
    worst, where, n_off = 0.0, "", 0
    for k in range(inst.LOW, inst.HIGH + 1, 5):
        y = inst.render([N(k, 0.0, 2.0, 96, "staccato")], seed=1)
        c = measure_f0(y, midi_to_hz(k), t0=0.03, t1=min(0.6, len(y) / SR))["cents"]
        n_off += abs(c) > 5.0
        if abs(c) > abs(worst):
            worst, where = c, midi_to_name(k)
    rep.info(f"{inst.id}: staccato pitch as the battery would read it (0.03..0.6 s), worst / readings over 5 cents",
             f"{worst:+.2f} / {n_off}", f"at {where}; the same notes held: see 'pitch every key'")


def pitch(rep: Report, inst) -> None:
    worst, wk = 0.0, None
    for k in range(inst.LOW, inst.HIGH + 1):
        y = inst.render([N(k, 0.0, 2.0, 96, "sustain")], seed=1)
        c = measure_f0(y, midi_to_hz(k), t0=0.12, t1=2.0)["cents"]
        if abs(c) > abs(worst):
            worst, wk = c, k
    rep.check(f"{inst.id}: pitch every key ({inst.HIGH - inst.LOW + 1}), worst", round(worst, 2), abs(worst) <= 5.0,
              "|c|<=5", f"at {midi_to_name(wk)} (velocity 96)")
    worst, where = 0.0, ""
    for k in range(inst.LOW, inst.HIGH + 1, 3):
        for v in (20, 45, 70, 110, 127):
            y = inst.render([N(k, 0.0, 2.0, v, "sustain")], seed=1)
            c = measure_f0(y, midi_to_hz(k), t0=0.12, t1=2.0)["cents"]
            if abs(c) > abs(worst):
                worst, where = c, f"{midi_to_name(k)} velocity {v}"
    rep.check(f"{inst.id}: pitch at velocities 20/45/70/110/127, every 3rd key, worst", round(worst, 2),
              abs(worst) <= 5.0, "|c|<=5", where)
    # does a held note keep its pitch? the last second of a 5 s note against its first two
    drift, where = 0.0, ""
    for k in keys3(inst):
        y = inst.render([N(k, 0.0, 5.0, 96, "sustain")], seed=1)
        a = measure_f0(y, midi_to_hz(k), t0=0.12, t1=2.0)["cents"]
        b = measure_f0(y, midi_to_hz(k), t0=3.0, t1=5.0)["cents"]
        if abs(b - a) > abs(drift):
            drift, where = b - a, midi_to_name(k)
    rep.info(f"{inst.id}: pitch drift 3..5 s against 0.12..2 s", round(drift, 2), where)


def levels(rep: Report, inst) -> None:
    vals = {}
    for k in range(inst.LOW, inst.HIGH + 1):
        vals[k] = lufs_momentary_max(inst.render([N(k, 0.0, 2.0, 96, "sustain")], seed=2))
    v = np.array(list(vals.values()))
    rep.check(f"{inst.id}: level of every key at velocity 96, spread", round(float(v.max() - v.min()), 2),
              v.max() - v.min() <= 3.0, "<= 3 dB (contract: 6)", f"median {np.median(v):.2f} LUFS")
    pk = max(peak_db(inst.render([N(k, 0.0, 1.5, 127, "sustain")], seed=4)) for k in range(inst.LOW, inst.HIGH + 1, 4))
    rep.check(f"{inst.id}: single note velocity 127, every 4th key, highest peak", round(pk, 2), pk <= -3.0, "<= -3 dBFS")


def velocity(rep: Report, inst, human) -> None:
    """Loudness and colour against velocity, on the mean voice (inst: humanize=False). The per-strike variation
    is random by design (level, brightness, two EQ peaks): what it does to single strikes is measured on `human`."""
    ks = keys3(inst)
    vs = list(range(1, 128, 2))
    worst_step, where = 9.0, ""
    worst_jump, jwhere = 0.0, ""
    for k in ks:
        lu, col = [], []
        for v in vs:
            y = inst.render([N(k, 0.0, 2.0, v, "sustain")], seed=3)      # 2 s: the contract's note
            lu.append(lufs_momentary_max(y))
            col.append(colour_db(y, midi_to_hz(k)))
        lu, col = np.array(lu), np.array(col)
        d = np.diff(lu)
        if d.min() < worst_step:
            worst_step, where = float(d.min()), f"{midi_to_name(k)} velocity {vs[int(np.argmin(d))]}->{vs[int(np.argmin(d)) + 1]}"
        # colour: a jump is a step that leaves the trend of the steps around it (the median of five), where there
        # is colour to hear (above -40 dB re the note: a top key is a pure tone at any velocity, what is left 60 dB
        # down moves in steps and nobody hears it). The steepest rise itself is told, not judged: where the bark
        # comes in, a real instrument changes fast.
        dc = np.diff(col)
        aud = np.maximum(col[:-1], col[1:]) > -40.0
        for i in range(2, len(dc) - 2):
            if aud[i]:
                ex = float(dc[i] - np.median(dc[i - 2:i + 3]))
                if abs(ex) > abs(worst_jump):
                    worst_jump, jwhere = ex, f"{midi_to_name(k)} velocity {vs[i]}->{vs[i + 1]}"
        if aud.any():
            i = int(np.argmax(np.where(aud, dc, -99.0)))
            rep.info(f"{inst.id}: colour, steepest rise between velocities 2 apart at {midi_to_name(k)} (dB)", round(float(dc[i]), 2),
                     f"velocity {vs[i]}->{vs[i + 1]}")
        tab = [inst.render([N(k, 0.0, 2.0, v, "sustain")], seed=3) for v in (1, 16, 32, 48, 64, 80, 96, 112, 127)]
        rep.info(f"{inst.id}: velocity table {midi_to_name(k)} LUFS at 1/16/32/48/64/80/96/112/127",
                 " ".join(f"{lufs_momentary_max(y):.1f}" for y in tab))
        rep.info(f"{inst.id}: colour table {midi_to_name(k)} dB at 1/16/32/48/64/80/96/112/127",
                 " ".join(f"{colour_db(y, midi_to_hz(k)):.1f}" for y in tab))
        rise = float(col[vs.index(121)] - col[vs.index(25)])
        rep.check(f"{inst.id}: colour velocity 25 -> 121 at {midi_to_name(k)}", round(rise, 2), rise >= 3.0, ">= 3 dB brighter")
        rep.info(f"{inst.id}: loudness velocity 15 -> 127 at {midi_to_name(k)}", round(float(lu[-1] - lu[vs.index(15)]), 2))
    rep.check(f"{inst.id}: loudness never steps down with velocity (mean voice, every 2nd velocity, 3 keys), smallest step",
              round(worst_step, 3), worst_step >= 0.0, ">= 0 dB", where)
    # single strikes around the mean voice: 12 seeds, three velocities, the middle key
    k = ks[1]
    dev = []
    for v in (40, 80, 115):
        ref = lufs_momentary_max(inst.render([N(k, 0.0, 2.0, v, "sustain")], seed=0))
        dev += [lufs_momentary_max(human.render([N(k, 0.0, 2.0, v, "sustain")], seed=s)) - ref for s in range(12)]
    dev = np.array(dev)
    rep.check(f"{inst.id}: single strikes against the mean voice (36 strikes), largest loudness deviation", round(float(np.abs(dev).max()), 2),
              np.abs(dev).max() <= 1.5, "<= 1.5 dB", f"mean {dev.mean():+.2f}, sd {dev.std():.2f}")
    rep.check(f"{inst.id}: colour continuous across the layers, largest step off the trend around it (velocities 2 apart)",
              round(worst_jump, 2), abs(worst_jump) <= 2.5, "<= 2.5 dB", jwhere)


SPEAKS = ((28, 35), (36, 47), (48, 59), (60, 71), (72, 83), (84, 95))     # E1..B1, then the octaves from C2 to B6
SPEAKS_V = (32, 40, 48, 56, 64, 72, 80, 96)


def speaks(rep: Report, inst) -> None:
    """From which velocity a key has anything above its second harmonic ("colour", as everywhere here; mean voice).
    Told for every octave: the colour at eight velocities (median of the octave's keys) and the first velocity
    from which it STAYS above -30 dB (a thousandth of the note's energy) and above -20 dB (a hundredth), as the
    lowest / median / highest of the keys; and the colour of the first 40 ms alone. Told, not judged: a composer needs it before writing soft chords
    (Lemon Street's pads at velocity 40 came out as fundamentals at 150..400 Hz and nothing else)."""
    vs = list(range(24, 128, 2))
    for lo, hi in SPEAKS:
        if lo < inst.LOW or hi > inst.HIGH:
            continue
        col, att = [], []
        for k in range(lo, hi + 1):
            ys = [inst.render([N(k, 0.0, 0.5, v, "sustain")], seed=3) for v in vs]
            col.append([colour_db(y, midi_to_hz(k)) for y in ys])
            att.append([colour_db(y[: int(0.04 * SR)], midi_to_hz(k)) for y in ys])     # the strike alone: is a bell hidden there?
        col, att = np.array(col), np.array(att)
        name = f"{midi_to_name(lo)}..{midi_to_name(hi)}"
        rep.info(f"{inst.id}: colour {name} (dB, median of {hi - lo + 1} keys) at velocity " + "/".join(str(v) for v in SPEAKS_V),
                 " ".join(f"{np.median(col[:, vs.index(v)]):.1f}" for v in SPEAKS_V),
                 "darkest key: " + " ".join(f"{col[:, vs.index(v)].min():.0f}" for v in SPEAKS_V))
        rep.info(f"{inst.id}: colour of the first 40 ms {name} (dB, median of {hi - lo + 1} keys) at velocity " + "/".join(str(v) for v in SPEAKS_V),
                 " ".join(f"{np.median(att[:, vs.index(v)]):.1f}" for v in SPEAKS_V),
                 "brightest key: " + " ".join(f"{att[:, vs.index(v)].max():.0f}" for v in SPEAKS_V))
        for thr in (-30.0, -20.0):
            first = []
            for row in col:
                under = np.nonzero(row < thr)[0]
                first.append(vs[0] if not len(under) else (vs[under[-1] + 1] if under[-1] + 1 < len(vs) else None))
            n_never = sum(f is None for f in first)
            got = sorted(f for f in first if f is not None)
            val = "never (to velocity 126)" if not got else f"{got[0]} / {got[len(got) // 2]} / {got[-1]}"
            rep.info(f"{inst.id}: first velocity from which the colour stays above {thr:.0f} dB, {name}: lowest / median / highest key",
                     val, f"{n_never} of {len(first)} keys never" if n_never else "")


def decays(rep: Report, inst, cal: dict) -> None:
    # a held note falls: largest rise of the 200 ms level after 0.3 s. (Not for the electric grand: its string
    # pairs beat by 6..13 dB over seconds in the recordings themselves.)
    worst, where = 0.0, ""
    t20 = {}
    for k in keys3(inst):
        y = inst.render([N(k, 0.0, 6.0, 96, "sustain")], seed=5).mean(axis=1)
        e = np.array([rms_db(y, t, t + 0.2) for t in np.arange(0.3, 5.8, 0.1)])
        rise = float(np.max(e - np.minimum.accumulate(e)))
        if rise > worst:
            worst, where = rise, midi_to_name(k)
        b = np.nonzero(e < e[0] - 20.0)[0]
        t20[midi_to_name(k)] = round(0.3 + 0.1 * float(b[0]), 1) if len(b) else None
    if inst.id == "electric_grand":
        rep.info(f"{inst.id}: held note, largest rise of the level (string pairs beat)", round(worst, 2), where)
    else:
        rep.check(f"{inst.id}: held note decays, largest rise of the level", round(worst, 2), worst <= 1.5, "<= 1.5 dB", where)
    rep.info(f"{inst.id}: time to fall 20 dB (bass / middle / treble key)", str(t20))
    # where a continued tail takes over from the recording: level before against after, and a click score
    tails = [(sid, c) for sid, c in cal["samples"].items() if sid.startswith(inst.id + "/") and c.get("tail")]
    if not tails:
        return
    step_w, click_w, sw, cw = 0.0, -99.0, "", ""
    steps_all: list = []
    steps_far: list = []
    for sid, c in tails:
        cut = c["tail"]["cut_s"] * 2.0 ** (-c["tune_cents"] / 1200.0)     # the cut, in the tuned sample
        if cut > L.CAP - 1.0:
            continue
        k, ly = c["key"], c["layer"]
        v = max(1, int(np.floor(inst.pos[ly] * 127)))
        if inst.audio_layer(k, v / 127.0) != (ly, k):
            continue
        y = inst.render([N(k, 0.0, cut + 0.8, v, "sustain")], seed=5).mean(axis=1)
        # four windows, two before the hand-over and two after it: does the level go on as it came?
        w = min(0.15, (cut - 0.06) / 2.2)
        g = 0.05 + (0.1 if inst.id == "electric_grand" else 0.0)          # the crossfade ends at the cut
        l1, l2 = rms_db(y, cut - g - 2 * w, cut - g - w), rms_db(y, cut - g - w, cut - g)
        l3, l4 = rms_db(y, cut + 0.05, cut + 0.05 + w), rms_db(y, cut + 0.05 + w, cut + 0.05 + 2 * w)
        st = (l3 - l2) - ((0.05 + g + w) / w) * 0.5 * ((l2 - l1) + (l4 - l3))   # 0 for a decay that keeps its slope
        if inst.id == "electric_grand":
            # strings beat: a window of 0.15 s sees the beat, not the hand-over. Judged instead: the level of the
            # first 0.15 s of the tail against the last 0.3 s before the crossfade; and only where the note is
            # still less than 30 dB under its attack when its recording stops (the others are told below)
            st = rms_db(y, cut + 0.05, cut + 0.2) - rms_db(y, cut - 0.45, cut - 0.15)
            steps_all.append(st)
            if c["end_rel_db"] <= -30.0:
                steps_far.append(st)
                continue
        if abs(st) > abs(step_w):
            step_w, sw = st, sid
        cs = max(click_score(y, cut - 0.05), click_score(y, cut - 0.025), click_score(y, cut))
        if cs > click_w:
            click_w, cw = cs, sid
    lim = 2.0 if inst.id == "wurlitzer" else 7.0      # strings: a beat may stand anywhere at the cut
    name = "level across the join of recording and continued tail, worst step"
    if steps_all:
        a = np.abs(np.array(steps_all))
        name += f" ({len(steps_all) - len(steps_far)} files cut less than 30 dB under their attack)"
        rep.info(f"{inst.id}: level across the join, all {len(a)} files: median / over 4 dB / over 6 dB / worst",
                 f"{np.median(a):.1f} dB / {int((a > 4.0).sum())} / {int((a > 6.0).sum())} / {steps_all[int(np.argmax(a))]:+.1f} dB",
                 f"the {len(steps_far)} files cut 30..45 dB down: worst {max(steps_far, key=abs):+.1f} dB")
    rep.check(f"{inst.id}: {name}", round(step_w, 2), abs(step_w) <= lim, f"<= {lim} dB", sw)
    rep.check(f"{inst.id}: click score at the join, worst", round(click_w, 2), click_w < 12.0, "< 12 dB", cw)
    j = np.array([c["tail"]["join_res_db"] for _, c in tails])
    rep.info(f"{inst.id}: {len(tails)} continued tails, join residual median / worst (dB)", f"{np.median(j):.1f} / {j.max():.1f}")
    h = cal.get("holdout", {}).get(inst.id, {})
    for name, r in h.items():
        s = r["summary"]
        rep.info(f"{inst.id}: hold-out {name} %: level at the end off by median / p90 / max (dB), {s['files']} files, "
                 f"{s['ahead_s_median']} s ahead", f"{s['level_err_end_db']['median']} / {s['level_err_end_db']['p90']} / {s['level_err_end_db']['max']}")


def dampers(rep: Report, inst) -> None:
    lo, mid, hi = keys3(inst)
    t60 = {}
    for k in (lo, mid, hi, inst.HIGH):
        y = inst.render([N(k, 0.0, 1.0, 100, "sustain")], seed=7).mean(axis=1)
        ref = rms_db(y, 0.95, 1.0)
        e = np.array([rms_db(y, t, t + 0.02) for t in np.arange(1.0, len(y) / SR - 0.02, 0.005)])
        b = np.nonzero(e < ref - 40.0)[0]
        t60[k] = 1.5 * (0.005 * float(b[0]) + 0.01) if len(b) else None
    rep.info(f"{inst.id}: damper T60 (s, from the fall of 40 dB) bass / middle / treble / top key",
             " / ".join("-" if t60[k] is None else f"{t60[k]:.2f}" for k in (lo, mid, hi, inst.HIGH)))
    rep.check(f"{inst.id}: the bass damps more slowly than the middle", round((t60[lo] or 9) - (t60[mid] or 0), 3),
              t60[lo] is not None and t60[mid] is not None and t60[lo] > t60[mid], "> 0 s")
    if inst.DAMPER_TOP is not None:
        k = inst.HIGH - 3
        y = inst.render([N(k, 0.0, 0.3, 100, "sustain")], seed=7).mean(axis=1)
        yd = inst.render([N(inst.DAMPER_TOP - 2, 0.0, 0.3, 100, "sustain")], seed=7).mean(axis=1)
        ring = rms_db(y, 0.5, 0.6) - rms_db(y, 0.2, 0.3)
        damp = rms_db(yd, 0.5, 0.6) - rms_db(yd, 0.2, 0.3)
        rep.check(f"{inst.id}: undamped top key rings on after note-off (level 0.25 s later)", round(ring, 2),
                  ring > damp + 15.0, "> damped key + 15 dB", f"damped key {midi_to_name(inst.DAMPER_TOP - 2)}: {damp:.1f} dB")
    for k in (lo, inst.HIGH):
        y = inst.render([N(k, 0.0, 0.5, 127, "sustain")], seed=7)
        end = rms_db(y.mean(axis=1), len(y) / SR - 0.05, len(y) / SR)
        rep.check(f"{inst.id}: buffer ends in silence after {midi_to_name(k)}", round(end, 1), end < -70.0, "< -70 dBFS")


def pedal(rep: Report, inst) -> None:
    k = keys3(inst)[1]
    if not inst.HAS_PEDAL:
        try:
            inst.render([N(k, 0.0, 0.3, 90, "sustain", params={"pedal": 2.0})])
            rep.check(f"{inst.id}: a pedal is refused (the instrument has none)", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check(f"{inst.id}: a pedal is refused (the instrument has none)", True, True, "PlayabilityError")
        return
    a = inst.render([N(k, 0.0, 2.0, 90, "sustain"), N(k + 4, 2.4, 0.2, 80, "sustain")], seed=9)
    b = inst.render([N(k, 0.0, 0.3, 90, "sustain", params={"pedal": 2.0}), N(k + 4, 2.4, 0.2, 80, "sustain")], seed=9)
    m = min(len(a), len(b))
    same = bool(np.array_equal(a[:m], b[:m]))
    rep.check(f"{inst.id}: pedal held to 2 s = key held to 2 s (same samples)", same, same)
    c = inst.render([N(k, 0.0, 0.3, 90, "sustain")], seed=9).mean(axis=1)
    held = rms_db(b.mean(axis=1), 1.4, 1.6) - rms_db(b.mean(axis=1), 0.05, 0.25)
    let_go = rms_db(np.concatenate([c, np.zeros(2 * SR)]), 1.4, 1.6) - rms_db(c, 0.05, 0.25)
    rep.check(f"{inst.id}: pedalled short note still sounds at 1.5 s", round(held, 1), held > -30.0 and let_go < -60.0,
              "> -30 dB, without pedal < -60 dB", f"without pedal {let_go:.1f} dB")
    # staccato under the pedal rings as well; 14 pedalled notes exceed no polyphony limit
    try:
        y = inst.render([N(k - 7 + i, 0.1 * i, 0.08, 80, "staccato", params={"pedal": 2.5 - 0.1 * i}) for i in range(14)], seed=9)
        rep.check(f"{inst.id}: 14 short notes under one pedal are playable", True, True)
        rep.info(f"{inst.id}: level of those 14 notes at 2.0 s (dBFS)", round(rms_db(y.mean(axis=1), 1.9, 2.1), 1))
    except PlayabilityError as ex:
        rep.check(f"{inst.id}: 14 short notes under one pedal are playable", False, False, "", str(ex)[:60])
    pedal_rings_out(rep, inst)


def end_db(y: np.ndarray, seconds: float) -> float:
    """Level (dBFS, rms) of the last `seconds` of a render."""
    seg = np.asarray(y, dtype=np.float64).mean(axis=1)[-max(1, int(round(seconds * SR))):]
    return float(10 * np.log10(np.mean(seg ** 2) + 1e-30))


def end_click(y: np.ndarray) -> float:
    """Click score at the end of a render, as a mixer sees it: the track goes on as silence."""
    return click_score(np.concatenate([y, np.zeros((SR // 2, 2), dtype=y.dtype)]), len(y) / SR)


def pedal_rings_out(rep: Report, inst) -> None:
    """A pedal that outlasts the written note, at the END of a render. core's `render` ends at the last WRITTEN
    end plus the tail and knows nothing of pedals: the note was cut off while it rang (Lemon Street's last Rhodes
    chord: from -31 dBFS to digital silence, 1.5 s after its written end; the mixer's click check found 28 dB).
    Asked for here: the note rings to the pedal's end as if the key were held that long, the damper falls, and the
    render ends in silence `tail` after it."""
    ped = 5.0
    want = int(np.ceil((ped + inst.tail) * SR))
    worst_len, worst_1ms, worst_50, worst_click, same, where = 0.0, -999.0, -999.0, -99.0, True, ""
    for k in sorted(set(keys3(inst) + [60])):
        y = inst.render([N(k, 0.0, 1.0, 96, "sustain", params={"pedal": ped})], seed=1)
        key = inst.render([N(k, 0.0, ped, 96, "sustain")], seed=1)           # the key held for the pedal's time
        same = same and y.shape == key.shape and bool(np.array_equal(y, key))
        if abs(len(y) - want) / SR >= abs(worst_len):
            worst_len = (len(y) - want) / SR
        if end_db(y, 0.001) > worst_1ms:
            worst_1ms, where = end_db(y, 0.001), midi_to_name(k)
        worst_50 = max(worst_50, end_db(y, 0.05))
        worst_click = max(worst_click, end_click(y))
    rep.check(f"{inst.id}: pedal 5 s on a 1 s note: the render lasts to the pedal's end plus the tail (s off, 4 keys)",
              round(worst_len, 3), worst_len == 0.0, f"0 ({ped + inst.tail:.1f} s)")
    rep.check(f"{inst.id}: pedal 5 s on a 1 s note = the key held for 5 s (same samples, the whole render, 4 keys)", same, same)
    rep.check(f"{inst.id}: pedal 5 s on a 1 s note: level of the render's last millisecond, worst key", round(worst_1ms, 1),
              worst_1ms < -70.0, "< -70 dBFS", where)
    rep.check(f"{inst.id}: pedal 5 s on a 1 s note: level of the render's last 50 ms, worst key", round(worst_50, 1),
              worst_50 < -70.0, "< -70 dBFS (contract: release)")
    rep.check(f"{inst.id}: pedal 5 s on a 1 s note: click score where the render ends, worst key", round(worst_click, 2),
              worst_click < 12.0, "< 12 dB")
    # the ending that showed it: a soft five-note chord with tremolo, written 4 quarter notes at 76, pedal 7 s,
    # after a bar of other notes; and a staccato chord under a long pedal
    q = 60.0 / 76.0
    k = keys3(inst)[1]
    chord = [k - 17, k - 1, k + 2, k + 6, k + 9]
    lead = [N(k + 4, 0.0, 2 * q, 60, "sustain"), N(k + 2, 2 * q, 2 * q, 58, "sustain")]
    for name, art, dur in (("a chord of 4 quarter notes with tremolo, pedal 7 s", "sustain", 4 * q),
                           ("a staccato chord with tremolo, pedal 7 s", "staccato", 0.3)):
        y = inst.render(lead + [N(p, 4 * q, dur, 59, art, params={"pedal": 7.0, "tremolo": True}) for p in chord], seed=3)
        off = 4 * q + 7.0
        m = y.astype(np.float64).mean(axis=1)
        ring = rms_db(m, off - 0.2, off - 0.01) if len(m) >= int(off * SR) else -300.0
        ok = len(y) == int(np.ceil((off + inst.tail) * SR)) and ring > -70.0 and end_db(y, 0.05) < -70.0 and end_click(y) < 12.0
        rep.check(f"{inst.id}: {name}: rings to the pedal's end, then ends in silence", ok, ok, "",
                  f"length {len(y) / SR:.2f} s (pedal's end {off:.2f} s + tail {inst.tail}), level before the pedal's end "
                  f"{ring:.1f} dBFS, last 50 ms {end_db(y, 0.05):.1f} dBFS, click at the end {end_click(y):.1f} dB")
    # where no pedal outlasts the last written end, this folder's `render` is core's, sample for sample
    from core.instrument import Instrument
    ev = [N(k, 0.0, 0.3, 90, "sustain", params={"pedal": 2.0}), N(k + 7, 0.5, 0.1, 70, "staccato", params={"pedal": 1.0}),
          N(k + 4, 2.4, 0.4, 80, "sustain", params={"tremolo": True}), N(k - 12, 2.6, 0.2, 100, "staccato")]
    a, b = inst.render(ev, seed=9), Instrument.render(inst, ev, seed=9)
    same = a.shape == b.shape and bool(np.array_equal(a, b))
    rep.check(f"{inst.id}: pedals that end before the last written end: the same samples as core's render", same, same, "",
              f"{len(a) / SR:.3f} s")


def release_sound(rep: Report, inst) -> None:
    """Pianet: the pad landing on the reed is in the release, and fades with the time the key was held."""
    k = 61
    sos = signal.butter(4, 1500.0, "high", fs=SR, output="sos")

    def pad(held):
        a = inst.render([N(k, 0.0, held, 96, "sustain")], seed=7).mean(axis=1)
        b = inst.render([N(k, 0.0, held, 96, "sustain", params={"release": False})], seed=7).mean(axis=1)
        d = a - b                                 # what the pad's landing adds
        return rms_db(d, held, held + 0.05), rms_db(a, held - 0.05, held), d, a
    l1, n1, d1, a1 = pad(0.5)
    l3, n3, _, _ = pad(3.0)
    rep.check(f"{inst.id}: release sound present: its level against the note at note-off (0.5 s held)", round(l1 - n1, 1),
              -40.0 < l1 - n1 < 0.0, "-40 .. 0 dB")
    rep.check(f"{inst.id}: nothing but the release differs when it is switched off", round(rms_db(d1, 0.0, 0.5), 1),
              rms_db(d1, 0.0, 0.5) < -200.0, "silence before note-off")
    rep.check(f"{inst.id}: release sound is quieter after a long note (3 s against 0.5 s held)", round(l3 - l1, 1),
              l3 < l1 - 6.0, "< -6 dB")
    h = signal.sosfilt(sos, d1)
    rep.info(f"{inst.id}: release sound, share of its energy above 1.5 kHz (dB)",
             round(rms_db(h, 0.5, 0.55) - rms_db(d1, 0.5, 0.55), 1))
    for k2 in (33, 61, 85):
        y = inst.render([N(k2, 0.0, 0.5, 96, "sustain")], seed=7)
        rep.check(f"{inst.id}: click score at note-off with the release sound, {midi_to_name(k2)}", round(click_score(y, 0.5), 2),
                  click_score(y, 0.5) < 12.0, "< 12 dB")


def repeated(rep: Report, inst) -> None:
    k = keys3(inst)[1]
    ev = [N(k, 0.6 * i, 0.5, 90, "sustain") for i in range(8)]
    y = inst.render(ev, seed=12).mean(axis=1)
    segs = [y[int(0.6 * i * SR): int(0.6 * i * SR) + int(0.25 * SR)] for i in range(8)]
    corr = []
    for i in range(8):
        for j in range(i + 1, 8):
            a, b = segs[i], segs[j]
            corr.append(float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b) + 1e-30)))
    # a tone that is nearly a sine correlates by the cosine of a phase difference: -1..1 whatever the strikes
    # sound like. Told for the record; what is checked is what can be heard: level and the balance of the bands.
    rep.info(f"{inst.id}: 8 repeated notes, waveform correlation between strikes, highest / mean", f"{max(corr):.2f} / {np.mean(corr):.2f}")
    lv = np.array([rms_db(s, 0.0, 0.25) for s in segs])
    rep.check(f"{inst.id}: 8 repeated notes, level spread", round(float(lv.max() - lv.min()), 2),
              0.15 <= lv.max() - lv.min() <= 2.0, "0.15 .. 2 dB (differ, the key keeps its voice)")
    # balance of the bands (one per harmonic) of the strikes, each strike's own level taken out
    B = np.array([L.band_db(s, midi_to_hz(k)) for s in segs])
    keep = B.mean(axis=0) > B.mean(axis=0).max() - 30.0
    B = B[:, keep] - B[:, keep].mean(axis=1, keepdims=True)
    bal = lambda i, j: float(np.sqrt(np.mean((B[i] - B[j]) ** 2)))        # noqa: E731
    # one strike after the other: level and balance together must differ (the machine-gun test)
    nxt = [float(np.hypot(lv[i + 1] - lv[i], bal(i, i + 1))) for i in range(7)]
    rep.check(f"{inst.id}: 8 repeated notes, each strike against the next: smallest difference (level and balance, dB)",
              round(min(nxt), 3), min(nxt) >= 0.1, ">= 0.1 dB (not one sample fired twice)", f"median {np.median(nxt):.2f}")
    pair = [bal(i, j) for i in range(8) for j in range(i + 1, 8)]
    rep.check(f"{inst.id}: 8 repeated notes, band balance: the two least alike strikes differ by (rms dB)", round(max(pair), 2),
              max(pair) <= 3.0, "<= 3 dB (one key, one voice)", f"median of all pairs {np.median(pair):.2f}")
    cents = [measure_f0(np.stack([s, s], axis=1), midi_to_hz(k), t0=0.03, t1=0.25)["cents"] for s in segs]
    rep.check(f"{inst.id}: 8 repeated notes, pitch spread", round(float(max(cents) - min(cents)), 2), max(cents) - min(cents) < 2.0, "< 2 cents")
    a = inst.render(ev[:3], seed=1)
    b = inst.render(ev[:3], seed=2)
    rep.check(f"{inst.id}: another seed gives other strikes", bool(not np.array_equal(a, b)), not np.array_equal(a, b))


def clicks(rep: Report, inst) -> None:
    worst = -99.0
    for base in keys3(inst):
        step = 0.14
        ev = [N(base + (i % 8) - 4, 0.2 + i * step, step * 0.9, 80 + 5 * (i % 3), "sustain") for i in range(16)]
        y = inst.render(ev, seed=6)
        for i in range(16):
            # the next attack lands 14 ms after this note-off: score the note-off only
            worst = max(worst, click_score(y, 0.2 + i * step + step * 0.9))
    if inst.id == "pianet":
        rep.info(f"{inst.id}: click score at note-offs in a fast run (the pad landing is a recorded sound)", round(worst, 2))
    else:
        rep.check(f"{inst.id}: click score at note-offs in a fast run, 3 registers", round(worst, 2), worst < 12.0, "< 12 dB")
    k = keys3(inst)[1]
    y = inst.render([N(k, 0.2, 2.0, 100, "sustain"), N(k, 0.9, 1.0, 100, "sustain")], seed=6)
    a = inst.render([N(k, 0.9, 1.0, 100, "sustain")], seed=6)
    rep.info(f"{inst.id}: re-strike of a sounding key, level against a fresh strike (dB)",
             round(rms_db(y.mean(axis=1), 0.9, 1.3) - rms_db(a.mean(axis=1), 0.9, 1.3), 2), "one tine, one sound: the old voice is faded out")


def tremolo(rep: Report, inst) -> None:
    k = keys3(inst)[1]
    chord = [k - 5, k, k + 4]
    dry = inst.render([N(p, 0.0, 3.0, 90, "sustain") for p in chord], seed=8)
    rep.check(f"{inst.id}: tremolo off by default (both channels identical)", bool(np.array_equal(dry[:, 0], dry[:, 1])),
              bool(np.array_equal(dry[:, 0], dry[:, 1])))
    mode = inst.TREMOLO["mode"]
    for rate, depth in ((inst.TREMOLO["rate"], inst.TREMOLO["depth"]), (3.0, 0.9)):
        wet = inst.render([N(p, 0.0, 3.0, 90, "sustain", params={"tremolo": True, "tremolo_rate": rate, "tremolo_depth": depth})
                           for p in chord], seed=8)
        hop = int(0.01 * SR)
        nfr = int(2.8 * SR) // hop
        el = np.array([np.sqrt(np.mean(wet[i * hop:(i + 2) * hop, 0] ** 2) + 1e-20) for i in range(nfr)])
        er = np.array([np.sqrt(np.mean(wet[i * hop:(i + 2) * hop, 1] ** 2) + 1e-20) for i in range(nfr)])
        ed = np.array([np.sqrt(np.mean(dry[i * hop:(i + 2) * hop].mean(axis=1) ** 2) + 1e-20) for i in range(nfr)])
        sig = 20 * np.log10(el / er) if mode == "pan" else 20 * np.log10((el + er) / (2 * ed))
        sig = sig[20:] - np.mean(sig[20:])
        S = np.abs(np.fft.rfft(sig * np.hanning(len(sig)), 8192))
        f = np.fft.rfftfreq(8192, 0.01)
        fpk = float(f[1 + int(np.argmax(S[1:]))])
        rep.check(f"{inst.id}: {mode} tremolo, measured rate at {rate} Hz", round(fpk, 2), abs(fpk - rate) < 0.15, "+-0.15 Hz")
        if mode == "pan":
            swing = float(np.percentile(20 * np.log10(el / er)[20:], 97) - np.percentile(20 * np.log10(el / er)[20:], 3))
            th = np.pi / 4 * (1 + depth)
            want = 2 * 20 * np.log10(np.sin(th) / np.cos(th))
            rep.check(f"{inst.id}: pan tremolo depth {depth}: swing between the channels", round(swing, 1),
                      abs(swing - want) < 0.2 * want + 1.0, f"{want:.1f} dB +-20 %")
        else:
            g = (el + er) / (2 * ed)
            swing = float(20 * np.log10(np.percentile(g[20:], 97) / np.percentile(g[20:], 3)))
            want = -20 * np.log10(1 - depth)
            rep.check(f"{inst.id}: amplitude tremolo depth {depth}: swing of the level", round(swing, 1),
                      abs(swing - want) < 0.2 * want + 1.0, f"{want:.1f} dB +-20 %")
            rep.check(f"{inst.id}: amplitude tremolo keeps both channels identical (depth {depth})",
                      bool(np.array_equal(wet[:, 0], wet[:, 1])), bool(np.array_equal(wet[:, 0], wet[:, 1])))
        dl = lufs_momentary_max(wet) - lufs_momentary_max(dry)
        from core.analysis import lufs_integrated
        di = lufs_integrated(wet[: int(3.0 * SR)]) - lufs_integrated(dry[: int(3.0 * SR)])
        rep.check(f"{inst.id}: tremolo depth {depth} leaves the loudness alone (integrated, 3 s)", round(di, 2), abs(di) <= 0.6,
                  "+-0.6 LU", f"momentary max {dl:+.2f}")
    other = "amp" if mode == "pan" else "pan"
    wet = inst.render([N(k, 0.0, 1.0, 90, "sustain", params={"tremolo": 0.5, "tremolo_mode": other})], seed=8)
    same = bool(np.array_equal(wet[:, 0], wet[:, 1]))
    rep.check(f"{inst.id}: tremolo_mode '{other}' selectable", same == (other == "amp"), same == (other == "amp"))
    try:
        inst.render([N(k, 0.0, 1.0, 90, "sustain", params={"tremolo": True, "tremolo_rate": 30.0})])
        rep.check(f"{inst.id}: tremolo rate 30 Hz refused", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(f"{inst.id}: tremolo rate 30 Hz refused", True, True, "PlayabilityError")


def headroom(rep: Report, inst) -> None:
    k = keys3(inst)[1]
    chord = [k - 12, k - 5, k, k + 4, k + 7, k + 12, k + 16, k + 19, k - 8, k + 2]
    y = inst.render([N(p, 0.0, 2.0, 127, "sustain") for p in chord], seed=4)
    rep.check(f"{inst.id}: 10-note chord velocity 127: peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS",
              f"limiter {inst.last_gain_reduction_db:.1f} dB")
    rep.check(f"{inst.id}: 10-note chord velocity 127: true peak", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP")
    inst.render([N(p, 0.0, 2.0, 100, "sustain") for p in chord[2:6]], seed=4)
    rep.check(f"{inst.id}: limiter idle on a 4-note chord at velocity 100", round(inst.last_gain_reduction_db, 2),
              inst.last_gain_reduction_db == 0.0, "0 dB")
    inst.render([N(inst.LOW + 2, 0.0, 2.0, 127, "sustain")], seed=4)
    rep.check(f"{inst.id}: limiter idle on a single bass note at velocity 127", round(inst.last_gain_reduction_db, 2),
              inst.last_gain_reduction_db == 0.0, "0 dB")
    try:
        inst.render([N(inst.LOW - 1, 0.0, 0.5, 90, "sustain")])
        rep.check(f"{inst.id}: note below the range refused", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(f"{inst.id}: note below the range refused", True, True, "PlayabilityError")


def speed(rep: Report, inst) -> None:
    rng = np.random.default_rng(0)
    ev = []
    lo, hi = inst.LOW, inst.HIGH
    for i in range(480):
        t = i * 0.125
        ev.append(N(int(rng.integers(lo, hi + 1)), t, float(rng.choice([0.12, 0.25, 0.5, 1.0])), int(rng.integers(30, 120)), "sustain"))
    ev = [e for e in ev]
    t0 = time.time()
    try:
        inst.render(ev, seed=0, strict=False)
        rep.info(f"{inst.id}: render 60 s, 480 notes (s)", round(time.time() - t0, 1), "machine shared with other sessions")
    except Exception as ex:      # noqa: BLE001
        rep.check(f"{inst.id}: render 60 s, 480 notes", False, False, "", str(ex)[:80])


def main(ids) -> None:
    rep = Report("epianos")
    cal = L.calibration()
    for i in ids:
        inst = EP.INSTRUMENTS[i]()
        t0 = time.time()
        battery(rep, inst)
        staccato(rep, inst)
        pitch(rep, inst)
        levels(rep, inst)
        mean = EP.INSTRUMENTS[i](humanize=False)
        velocity(rep, mean, inst)
        if i == "rhodes":
            speaks(rep, mean)
        decays(rep, inst, cal)
        dampers(rep, inst)
        pedal(rep, inst)
        if i == "pianet":
            release_sound(rep, inst)
        repeated(rep, inst)
        clicks(rep, inst)
        tremolo(rep, inst)
        headroom(rep, inst)
        speed(rep, inst)
        rep.info(f"{i}: test time (s)", round(time.time() - t0, 1))
    full = sorted(ids) == sorted(IDS)
    rep.finish(HERE / "test_results.json" if full else HERE / "_work" / "test_partial.json")


if __name__ == "__main__":
    main([a for a in sys.argv[1:] if a in IDS] or list(IDS))
