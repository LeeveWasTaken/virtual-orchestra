"""Solo strings (cello_solo, viola_solo): the contract battery and the checks of this folder. Exits 1 on a failure.

    python music/instruments/solo_strings/test_solo_strings.py              # both, one process each (~4 min)
    python music/instruments/solo_strings/test_solo_strings.py cello_solo   # one

Pitch is measured at EVERY semitone of every articulation: sustained notes with core's YIN (the mean through the
vibrato), short strokes and plucks with the same tracker over the frames within 30 dB of the loudest
(solo_strings_dsp.gated_cents: their window ends in a decay). Loudness at every semitone, and its steps over
thirteen velocities at every semitone, on the CONTRACT's meter (momentary max).
"""
from __future__ import annotations

import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db,  # noqa: E402
                           true_peak_db)
from core.events import NoteEvent as N  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

IDS = ("cello_solo", "viola_solo")
VELS = (8, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 127)
SHORT = ("staccato", "pizzicato")
TARGET = {"sustain": -20.0, "staccato": -21.5, "pizzicato": -23.0}       # LUFS, one note at velocity 96


class Rep:
    """A Report whose rows carry the instrument id (the two instruments run in two processes)."""

    def __init__(self, prefix: str):
        self.prefix, self.rows = prefix, []

    def check(self, name, value, ok, limit="", info=""):
        if isinstance(value, (np.floating, np.integer)):
            value = value.item()
        self.rows.append({"check": f"{self.prefix}: {name}", "value": value, "ok": bool(ok), "limit": limit, "info": info})
        return bool(ok)

    def info(self, name, value, note=""):
        if isinstance(value, (np.floating, np.integer)):
            value = value.item()
        self.rows.append({"check": f"{self.prefix}: {name}", "value": value, "ok": None, "limit": "", "info": note})


def mono(y: np.ndarray) -> np.ndarray:
    return y[:, 0].astype(np.float64)


def centroid(y: np.ndarray, p: float, t0: float, t1: float) -> float:
    """Centroid (Hz) of the HARMONICS of a note between t0 and t1: the spectrum within 12 % of f0 around every
    harmonic. The bow noise between them is left out: it is the colour of the tone that is compared."""
    from scipy import signal
    f, pw = signal.welch(mono(y)[int(t0 * SR): int(t1 * SR)], SR, nperseg=8192)
    f0 = midi_to_hz(p)
    k = np.round(f / f0)
    near = (np.abs(f - k * f0) < 0.12 * f0) & (k >= 1)
    return float((f * pw * near).sum() / ((pw * near).sum() + 1e-30))


def harmonic_am(y: np.ndarray, f0: float, t0: float, t1: float) -> float:
    """Median over harmonics 2..10 of the level swing (dB, sine amplitude) of each harmonic at vibrato rates."""
    import solo_strings_dsp as D
    from scipy import signal
    x = mono(y)
    ts, c, _ = D.pitch_curve(x, f0, t0, t1)
    sos = signal.butter(2, [3.5, 9.0], "band", fs=200.0, output="sos")
    tt = np.arange(len(x)) / SR
    idx = np.clip((ts * SR).astype(int), 0, len(x) - 1)
    lp = signal.firwin(int(SR / (0.45 * f0)) * 4 + 1, 0.45 * f0, fs=SR)
    out = []
    for k in range(2, 11):
        if k * f0 > 9000:
            break
        zb = signal.fftconvolve(x * np.exp(-2j * np.pi * k * f0 * tt), lp, mode="same")[idx]
        a = 20 * np.log10(np.abs(zb) + 1e-9)
        out.append(np.sqrt(2) * np.std(signal.sosfiltfilt(sos, a - a.mean())[20:-20]))
    return float(np.median(out))


def env_ms(y: np.ndarray, win: float = 0.01, hop: float = 0.0025) -> tuple[np.ndarray, np.ndarray]:
    import solo_strings_dsp as D
    return D.env_db(mono(y), win, hop)


def vib_depth(y: np.ndarray, f0: float, t0: float, t1: float) -> tuple[float, float, float]:
    """(depth cents as a sine amplitude, rate Hz, std of the whole pitch track) of a note between t0 and t1."""
    import solo_strings_dsp as D
    from scipy import signal
    ts, c, _ = D.pitch_curve(mono(y), f0, t0, t1, smooth_hz=14.0)
    if len(c) < 40:
        return 0.0, 0.0, float(np.std(c)) if len(c) else 0.0
    sos = signal.butter(2, [3.5, 9.0], "band", fs=200.0, output="sos")
    v = signal.sosfiltfilt(sos, c - c.mean())
    sp = np.abs(np.fft.rfft(v * np.hanning(len(v)), 8192))
    fq = np.fft.rfftfreq(8192, 0.005)
    return float(np.sqrt(2) * np.std(v)), float(fq[int(np.argmax(sp))]), float(np.std(c))


def run(iid: str) -> list[dict]:
    import solo_strings_cond as C
    import solo_strings_dsp as D
    from solo_strings_engine import CAL, FAMILY, LCAL
    rep = Rep(iid)
    t_start = time.time()
    inst = create(iid)
    R = inst.ranges
    mid = int(round(sum(R["sustain"]) / 2))

    # ---- 0. the tables belong to this code ---------------------------------------------------------------
    rep.check("calibration.json was built by this conditioning code", CAL["cond_key"], CAL["cond_key"] == C.code_key(),
              "solo_strings_calib.py")
    rep.check("level tables present (sus, stroke, pizz)", sorted(LCAL.get(iid, {})), sorted(LCAL.get(iid, {})) == ["pizz", "stroke", "sus"],
              "solo_strings_levelcal.py")

    # ---- 1. the contract battery (pitch: section 2, at every semitone) -----------------------------------
    standard_battery(rep, inst, pitched=[], sustained=["sustain", "legato", "tremolo"], reference_art="sustain",
                     min_dyn_range_db=15.0, skip=("pitch",), pitch_method="yin")

    # ---- 2. pitch and level at every semitone --------------------------------------------------------------
    missing = 0
    for art in ("sustain", "staccato", "pizzicato", "tremolo"):
        lo, hi = R[art]
        cents, levels = {}, {}
        for p in range(int(lo), int(hi) + 1):
            dur = {"sustain": 1.6, "tremolo": 1.6, "staccato": 0.25, "pizzicato": 0.3}[art]
            y = inst.render([N(p, 0.0, dur, 96, art)], seed=1)
            table = {"sus": "sus", "trem": "sus", "stroke": "stroke", "pizz": "pizz"}[FAMILY[art]]
            missing += sum(1 for u in inst.used if u[3] not in LCAL[iid][table].get(str(p), {}))
            if art == "sustain":
                cents[p] = measure_f0(y, midi_to_hz(p), t0=0.3, t1=1.6, method="yin")["cents"]
            else:
                cents[p] = D.gated_cents(mono(y), midi_to_hz(p), 0.03, 1.5 if art == "tremolo" else 0.6)
            levels[p] = lufs_momentary_max(y)
        c = np.array(list(cents.values()))
        w = max(cents, key=lambda k: abs(cents[k]))
        rep.check(f"pitch {art}: worst |cents| over {len(c)} semitones", round(float(np.abs(c).max()), 2),
                  np.abs(c).max() <= 5.0, "<= 5", f"at {midi_to_name(w)}; mean |c| {np.abs(c).mean():.2f}, mean {c.mean():+.2f}")
        v = np.array(list(levels.values()))
        if art in TARGET:
            dev = v - TARGET[art]
            w = max(levels, key=lambda k: abs(levels[k] - TARGET[art]))
            rep.check(f"level {art} vel 96 at every semitone: worst distance from {TARGET[art]} LUFS",
                      round(float(np.abs(dev).max()), 2), np.abs(dev).max() <= 1.0, "<= 1 dB",
                      f"at {midi_to_name(w)}; spread {v.max() - v.min():.2f} dB, median {np.median(v):.2f}")
        else:
            rep.check(f"level {art} vel 96 at every semitone: spread", round(float(v.max() - v.min()), 2),
                      v.max() - v.min() <= 4.0, "<= 4 dB", f"median {np.median(v):.2f} LUFS")
    rep.check("every take the engine chose has its level row", missing, missing == 0, "0 missing")
    # the other recorded dynamics and a slurred arrival, every third semitone
    worst, where = 0.0, ""
    for p in range(int(R["sustain"][0]), int(R["sustain"][1]) + 1, 3):
        for vel in (40, 70, 124):
            y = inst.render([N(p, 0.0, 1.4, vel, "sustain")], seed=2)
            c = measure_f0(y, midi_to_hz(p), t0=0.3, t1=1.4, method="yin")["cents"]
            if abs(c) > worst:
                worst, where = abs(c), f"{midi_to_name(p)} vel {vel}"
            y = inst.render([N(p, 0.0, 0.25, vel, "staccato")], seed=2)
            c = D.gated_cents(mono(y), midi_to_hz(p), 0.03, 0.6)
            if abs(c) > worst:
                worst, where = abs(c), f"{midi_to_name(p)} staccato vel {vel}"
        q = p + 2 if p + 2 <= R["legato"][1] else p - 2
        y = inst.render([N(q, 0.0, 0.6, 90, "sustain"), N(p, 0.6, 1.2, 90, "legato")], seed=2)
        c = measure_f0(y, midi_to_hz(p), t0=0.6 + 0.25, t1=1.8, method="yin")["cents"]
        if abs(c) > worst:
            worst, where = abs(c), f"{midi_to_name(p)} slurred"
    rep.check("pitch at vel 40, 70, 124 (sustain, staccato) and after a slur: worst |cents|", round(worst, 2), worst <= 5.0,
              "<= 5", where)

    # ---- 3. velocity steps at every semitone ----------------------------------------------------------------
    for art in ("sustain", "staccato", "pizzicato"):
        lo, hi = R[art]
        worst_step, where, spans, tops = 99.0, "", [], []
        dur = {"sustain": 1.2, "staccato": 0.25, "pizzicato": 0.3}[art]
        for p in range(int(lo), int(hi) + 1):
            v = np.array([lufs_momentary_max(inst.render([N(p, 0.0, dur, vel, art)], seed=3)) for vel in VELS])
            st = np.diff(v)
            if st.min() < worst_step:
                worst_step = float(st.min())
                where = f"{midi_to_name(p)} vel {VELS[int(np.argmin(st))]}->{VELS[int(np.argmin(st)) + 1]}"
            spans.append(v[VELS.index(120)] - v[VELS.index(30)])
            tops.append(v[-1])
        rep.check(f"velocity steps {art}: smallest loudness step over {len(VELS)} velocities at every semitone",
                  round(worst_step, 2), worst_step > 0.0, "> 0 dB (never down)", where)
        rep.check(f"dynamic range {art} vel 30 -> 120 at every semitone: smallest", round(float(min(spans)), 2),
                  min(spans) >= 15.0, ">= 15 dB", f"largest {max(spans):.1f} dB; vel 127 reads {min(tops):.1f}..{max(tops):.1f} LUFS")

    # ---- 4. colour: continuous across the recorded dynamics, brighter when louder, even from semitone to semitone
    steps, where, wr, gains = [], "", 1.0, []
    vels = list(range(16, 128, 4))
    for p in range(int(R["sustain"][0]) + 1, int(R["sustain"][1]) + 1, 4):
        cs = np.array([centroid(inst.render([N(p, 0.0, 1.2, vel, "sustain", params={"vib": 0})], seed=4), p, 0.5, 1.2)
                       for vel in vels])
        r = np.maximum(cs[1:] / cs[:-1], cs[:-1] / cs[1:])
        steps += list(r)
        if r.max() > wr:
            wr = float(r.max())
            where = f"{midi_to_name(p)} vel {vels[int(np.argmax(r))]}->{vels[int(np.argmax(r)) + 1]}"
        gains.append(cs[vels.index(120)] / cs[vels.index(40)])
    rep.check("colour: largest step of the harmonics' centroid between velocities 4 apart (sustain)", round(wr, 3),
              wr <= 1.40, "<= x1.40", f"{where}; median x{np.median(steps):.3f}, 95 % of steps under x{np.percentile(steps, 95):.3f}")
    rep.check("colour: centroid at vel 120 / vel 40, smallest over the range", round(float(min(gains)), 2), min(gains) > 1.0,
              "> 1 (louder is brighter)", f"median x{np.median(gains):.2f}")
    cs = np.array([centroid(inst.render([N(p, 0.0, 1.2, 84, "sustain", params={"vib": 0})], seed=4), p, 0.5, 1.2)
                   for p in range(int(R["sustain"][0]), int(R["sustain"][1]) + 1)])
    r = np.maximum(cs[1:] / cs[:-1], cs[:-1] / cs[1:])
    k = int(np.argmax(r))
    rep.info("colour from semitone to semitone (vel 84): step of the harmonics' centroid, median / 90 % / largest",
             f"x{np.median(r):.2f} / x{np.percentile(r, 90):.2f} / x{r.max():.2f}",
             f"largest at {midi_to_name(int(R['sustain'][0]) + k)}->{midi_to_name(int(R['sustain'][0]) + k + 1)}")

    # ---- 5. short notes: prompt, and loud enough in a run -----------------------------------------------------
    for art, lim in (("staccato", 60.0), ("pizzicato", 60.0)):
        lo, hi = R[art]
        pk = []
        for p in range(int(lo), int(hi) + 1, 3):
            for vel in (50, 110):
                t, e = env_ms(inst.render([N(p, 0.0, 0.15, vel, art)], seed=5))
                pk.append(1000 * float(t[int(np.nonzero(e >= e.max() - 3.0)[0][0])]))
        rep.check(f"{art}: time to within 3 dB of the peak, median (ms)", round(float(np.median(pk)), 1), np.median(pk) <= lim,
                  f"<= {lim:.0f} ms", f"slowest {max(pk):.0f} ms")
    runs = {}
    for name, vel in (("p", 50), ("f", 100), ("ff", 127)):
        vals = []
        for p in (R["staccato"][0] + 7, mid, R["staccato"][1] - 9):
            ev = [N(p, 0.1 + k * 0.16, 0.14, vel, "staccato") for k in range(11)]
            run_l = lufs_momentary_max(inst.render(ev, seed=5))
            held = lufs_momentary_max(inst.render([N(p, 0.1, 2.0, vel, "sustain")], seed=5))
            vals.append((run_l, run_l - held))
        runs[name] = (float(np.mean([a for a, _ in vals])), float(np.mean([b for _, b in vals])), float(min(a for a, _ in vals)))
    rep.info("run of short strokes (0.14 s every 0.16 s) at p / f / ff (vel 50 / 100 / 127), LUFS",
             " / ".join(f"{runs[k][0]:.1f}" for k in ("p", "f", "ff")),
             "minus a held note of that velocity: " + " / ".join(f"{runs[k][1]:+.1f}" for k in ("p", "f", "ff")) + " dB")
    rep.check("run of short strokes at ff reaches the ff mark (-17 LUFS), lowest of three registers", round(runs["ff"][2], 2),
              runs["ff"][2] >= -17.0, ">= -17 LUFS")
    rep.check("run of short strokes: f above p, ff above f", round(runs["ff"][0] - runs["f"][0], 2),
              runs["f"][0] > runs["p"][0] + 6 and runs["ff"][0] > runs["f"][0] + 2, "f - p > 6, ff - f > 2 dB")
    # a stroke lasts as long as it is written
    lens = []
    for dur in (0.08, 0.2):
        t, e = env_ms(inst.render([N(mid, 0.0, dur, 96, "staccato")], seed=5))
        above = np.nonzero(e >= e.max() - 10.0)[0]
        lens.append(float(t[above[-1]] - t[above[0]]))
    rep.check("staccato: a 0.2 s stroke sounds longer than a 0.08 s one (time within 10 dB of the peak)",
              round(lens[1] - lens[0], 3), lens[1] - lens[0] > 0.05, "> 0.05 s", f"{lens[0]:.3f} s and {lens[1]:.3f} s")

    # ---- 6. vibrato: the engine's, like a player's ---------------------------------------------------------------
    f0 = midi_to_hz(mid)
    y = inst.render([N(mid, 0.0, 3.0, 90, "sustain", params={"vib": 0})], seed=6)
    _, _, std0 = vib_depth(y, f0, 0.4, 2.9)
    rep.check("vibrato off (params.vib 0): pitch movement of a held note, std", round(std0, 2), std0 < 1.5, "< 1.5 cents")
    y = inst.render([N(mid, 0.0, 3.0, 90, "sustain")], seed=6)
    dep, rate, _ = vib_depth(y, f0, 1.2, 2.9)
    want = inst.interp_pts(inst.vib.depth, mid)
    rep.check("vibrato on a long note: depth (cents, sine amplitude) / the measured target", round(dep / want, 2),
              0.7 <= dep / want <= 1.4, "0.7 .. 1.4", f"{dep:.1f} cents at {rate:.2f} Hz, target {want:.1f}")
    rep.check("vibrato rate", round(rate, 2), 4.6 <= rate <= 6.0, "4.6 .. 6.0 Hz")
    early, _, _ = vib_depth(y, f0, 0.05, 0.45)
    rep.check("vibrato grows: depth in the first 0.4 s / after 1.2 s", round(early / dep, 2), early / dep < 0.8, "< 0.8")
    ys = inst.render([N(mid, 0.0, 0.25, 90, "sustain")], seed=6)
    ts, cs, _ = D.pitch_curve(mono(ys), f0, 0.05, 0.25)
    rep.check("vibrato on a short note (0.25 s): pitch range / twice the long note's depth", round(float(np.ptp(cs)) / (2 * dep), 2),
              np.ptp(cs) / (2 * dep) < 0.35, "< 0.35 (little)")
    y2 = inst.render([N(mid, 0.0, 3.0, 90, "sustain", params={"vib": 1.5})], seed=6)
    d2, _, _ = vib_depth(y2, f0, 1.2, 2.9)
    rep.check("params.vib 1.5 deepens it", round(d2 / dep, 2), 1.3 <= d2 / dep <= 1.7, "1.3 .. 1.7")
    soft, _, _ = vib_depth(inst.render([N(mid, 0.0, 3.0, 30, "sustain")], seed=6), f0, 1.2, 2.9)
    rep.check("vibrato is smaller at pp (vel 30) than at f (vel 90)", round(soft / dep, 2), soft / dep < 0.9, "< 0.9")
    am = [harmonic_am(inst.render([N(p, 0.0, 3.5, 90, "sustain")], seed=6), midi_to_hz(p), 1.0, 3.4)
          for p in (mid - 9, mid, mid + 8)]
    am0 = harmonic_am(inst.render([N(mid, 0.0, 3.5, 90, "sustain", params={"vib": 0})], seed=6), f0, 1.0, 3.4)
    rep.check("vibrato moves the harmonics' levels: swing per harmonic (dB, median of h2..h10), three notes",
              round(float(np.mean(am)), 2), 1.2 <= np.mean(am) <= 3.5, "1.2 .. 3.5 dB (TinySOL's players: 1.2 .. 3.2)",
              f"{' '.join(f'{v:.1f}' for v in am)}; without vibrato {am0:.1f}")

    # ---- 7. legato joins -----------------------------------------------------------------------------------------
    b = mid
    seqs = {
        "steps": [N(b, 0.2, 0.7, 90, "sustain"), N(b + 2, 0.9, 0.7, 90, "legato"), N(b + 3, 1.6, 0.5, 90, "legato"),
                  N(b + 1, 2.1, 0.9, 90, "legato")],
        "leaps": [N(b, 0.2, 0.7, 90, "sustain"), N(b + 7, 0.9, 0.7, 90, "legato"), N(b + 12, 1.6, 0.5, 90, "legato"),
                  N(b - 5, 2.1, 0.9, 90, "legato")],
        "repeated": [N(b, 0.2, 0.6, 90, "sustain"), N(b, 0.8, 0.6, 90, "legato"), N(b, 1.4, 0.8, 90, "legato")],
        "portamento": [N(b, 0.2, 0.8, 90, "sustain"), N(b + 7, 1.0, 0.9, 90, "legato", params={"portamento": 0.8}),
                       N(b + 2, 1.9, 0.9, 90, "legato", params={"portamento": 0.4})],
        "fast 16ths": [N(b + (k % 5), 0.2 + k * 0.12, 0.12, 96, "legato" if k else "sustain") for k in range(12)],
        "double stops": [N(b, 0.2, 0.8, 90, "sustain"), N(b + 9, 0.2, 0.8, 90, "sustain"),
                         N(b + 2, 1.0, 0.8, 90, "legato"), N(b + 10, 1.0, 0.8, 90, "legato")],
        "tremolo": [N(b, 0.2, 0.8, 80, "tremolo"), N(b + 3, 1.0, 0.8, 80, "tremolo", params={"legato": True})],
        "detached": [N(b + (k % 3) * 2, 0.2 + k * 0.4, 0.4, 96, "sustain") for k in range(6)],
    }
    worst = 0.0
    for name, seq in seqs.items():
        y = inst.render(seq, seed=7)
        sc = max(click_score(y, t) for t in sorted({round(e.start, 4) for e in seq})[1:])
        worst = max(worst, sc)
        rep.check(f"clicks at junctions: {name}", round(sc, 2), sc < 12.0, "< 12 dB")
    rep.info("worst junction click score", round(worst, 2))
    y = inst.render([N(b + 3, 0.0, 6.0, 124, "sustain", expr=[[0.0, 0.1], [3.2, 1.0], [6.0, 0.15]])], seed=7)
    takes = [u[3] for u in inst.used]
    cl = [c for c in find_clicks(y) if 0.1 < c[0] < 6.0]
    rep.check("a swell through every recorded dynamic: isolated clicks", len(cl), len(cl) == 0, "0",
              f"{len(takes)} takes in turn: {' '.join(t.split('_')[3] for t in takes)}")
    y = inst.render([N(b + 3, 0.0, 6.0, 124, "sustain", expr=[[0.0, 0.1], [3.2, 1.0], [6.0, 0.15]], params={"vib": 0})], seed=7)
    tt, lk = loudness_curve(y, 0.1, 0.02)
    sel = (tt > 0.3) & (tt < 3.1)
    back = float(np.max(np.maximum.accumulate(lk[sel]) - lk[sel]))
    rep.check("the same swell without vibrato: largest fall of the 100 ms loudness while it rises", round(back, 2),
              back < 1.5, "< 1.5 dB", "with vibrato the level swings with the pitch, as measured on the players (section 6)")
    # level and pitch across slurs, against points inside held notes
    seq = [N(b, 0.0, 1.25, 96, "sustain"), N(b + 7, 1.25, 0.625, 96, "legato"), N(b + 8, 1.875, 0.3125, 96, "legato"),
           N(b + 7, 2.1875, 0.3125, 96, "legato"), N(b + 5, 2.5, 1.0, 96, "legato"), N(b + 3, 3.5, 0.625, 96, "legato"),
           N(b + 2, 4.125, 0.625, 96, "legato"), N(b - 1, 4.75, 0.625, 96, "legato"), N(b, 5.375, 1.5, 96, "legato")]

    def junction_stats(y, times):
        m = mono(y) ** 2
        c = np.concatenate([[0.0], np.cumsum(m)])
        w, h = int(0.05 * SR), int(0.01 * SR)
        st = np.arange(0, len(m) - w, h)
        e = 10 * np.log10((c[st + w] - c[st]) / w + 1e-20)
        tcen = (st + w / 2) / SR
        dips, bumps = [], []
        for t in times:
            k = int(np.argmin(np.abs(tcen - t)))
            ref = np.median(np.concatenate([e[k - 15:k - 6], e[k + 6:k + 15]]))
            dips.append(ref - e[k - 5:k + 6].min())
            bumps.append(e[k - 5:k + 6].max() - ref)
        return np.array(dips), np.array(bumps)
    jd, jb, cd, cb = [], [], [], []
    for sd in range(3):
        y = inst.render(seq, seed=sd)
        d_, b_ = junction_stats(y, [n_.start for n_ in seq[1:]])
        jd += list(d_); jb += list(b_)
        yc = inst.render([N(b + 2 * sd, 0.0, 6.0, 96, "sustain")], seed=sd)
        d_, b_ = junction_stats(yc, np.arange(0.8, 5.6, 0.6))
        cd += list(d_); cb += list(b_)
    rep.check("legato: mean level dip at junctions - inside notes", round(float(np.mean(jd) - np.mean(cd)), 2),
              np.mean(jd) - np.mean(cd) < 1.5, "< 1.5 dB", f"junction {np.mean(jd):.1f}, inside {np.mean(cd):.1f} dB")
    rep.check("legato: mean level bump at junctions - inside notes", round(float(np.mean(jb) - np.mean(cb)), 2),
              np.mean(jb) - np.mean(cb) < 1.5, "< 1.5 dB", f"junction {np.mean(jb):.1f}, inside {np.mean(cb):.1f} dB")
    rep.check("legato: worst dip at a junction", round(float(np.max(jd)), 2), np.max(jd) < 5.0, "< 5 dB (no gap)",
              f"inside notes worst {np.max(cd):.1f} dB")
    y = inst.render(seq, seed=8)
    errs = [abs(D.gated_cents(mono(y), midi_to_hz(n_.pitch), n_.start + 0.08, min(n_.end, n_.start + 0.3))) for n_ in seq[1:]]
    rep.check("legato: new pitch reached 80 ms after the note start (worst, incl. vibrato)", round(float(max(errs)), 2),
              max(errs) < 15.0, "< 15 cents")

    # ---- 8. long notes: the extension neither pulses nor clicks -----------------------------------------------------
    for p in (R["sustain"][0] + 5, mid + 7):
        y = inst.render([N(p, 0.0, 20.0, 96, "sustain")], seed=9)
        tt, st = loudness_curve(y, 3.0, 0.25)
        sel = (tt > 3.0) & (tt < 18.5)
        rng_db = float(st[sel].max() - st[sel].min())
        rep.check(f"20 s sustain {midi_to_name(p)}: short-term loudness range", round(rng_db, 2), rng_db <= 2.0, "<= 2 dB")
        cl = [c for c in find_clicks(y) if 0.5 < c[0] < 19.9]
        rep.check(f"20 s sustain {midi_to_name(p)}: clicks at the seams", len(cl), len(cl) == 0, "0")
        c = measure_f0(y, midi_to_hz(p), t0=10.0, t1=18.0, method="yin")["cents"]
        rep.check(f"20 s sustain {midi_to_name(p)}: pitch of the extended part", round(c, 2), abs(c) <= 5.0, "|c| <= 5")

    # ---- 9. releases of the short notes; headroom of every articulation ---------------------------------------------
    for art in SHORT:
        lo = int(R[art][0])
        y = inst.render([N(lo, 0.0, 0.2, 127, art)], seed=10)
        end = peak_db(y[-int(0.01 * SR):])
        rep.check(f"release {art} (lowest note, vel 127): tail reaches silence", round(end, 1), end < -70, "end < -70 dBFS")
        t, e = D.env_db(mono(y)[int(0.35 * SR):], 0.05, 0.01)
        e = e[e > e.max() - 60]
        rise = float(np.max(e - np.minimum.accumulate(e))) if len(e) > 1 else 0.0
        rep.check(f"release {art}: no re-swell (50 ms envelope)", round(rise, 2), rise < 4.0, "rise < 4 dB")
    for art in ("sustain", "tremolo", "staccato", "pizzicato"):
        lo, hi = R[art]
        pk, tp = -200.0, -200.0
        for pair in ((lo, lo + 7), (mid - 4, mid + 5), (hi - 9, hi)):
            y = inst.render([N(p, 0.0, 1.2, 127, art) for p in pair], seed=10)
            pk, tp = max(pk, peak_db(y)), max(tp, true_peak_db(y))
        rep.check(f"peak of a double stop at vel 127, {art}", round(pk, 2), pk < -1.0 and tp < -0.5, "< -1 dBFS, TP < -0.5",
                  f"TP {tp:.1f}")
        one = max(peak_db(inst.render([N(p, 0.0, 1.2, 127, art)], seed=10)) for p in (lo, mid, hi))
        rep.check(f"peak of one note at vel 127, {art}", round(one, 2), one <= -3.0, "<= -3 dBFS")

    # ---- 10. takes: a repeated note is never the same take twice in a row ----------------------------------------------
    for art in ("sustain", "staccato", "pizzicato"):
        lo, hi = R[art]
        fewest = 99
        for p in range(int(lo), int(hi) + 1):
            dur = 0.15 if art in SHORT else 0.35
            inst.render([N(p, k * 0.4, dur, 100, art) for k in range(6)], seed=0)
            names = [u[3] for u in sorted(inst.used)]
            fewest = min(fewest, len(set(names)) if all(a != b for a, b in zip(names, names[1:])) else 0)
        rep.check(f"repeated {art} notes: no take twice in a row, at every semitone; fewest different takes", fewest,
                  fewest >= 2, ">= 2")

    # ---- 11. tremolo: bow strokes ---------------------------------------------------------------------------------------
    y = inst.render([N(mid, 0.0, 3.0, 96, "tremolo")], seed=11)
    t, e = D.env_db(mono(y)[int(0.3 * SR): int(2.8 * SR)], 0.01, 0.0025)
    sp = np.abs(np.fft.rfft((e - e.mean()) * np.hanning(len(e)), 16384))
    fq = np.fft.rfftfreq(16384, 0.0025)
    band = (fq > 6) & (fq < 20)
    rate = float(fq[band][int(np.argmax(sp[band]))])
    rep.check("tremolo: stroke rate (peak of the envelope spectrum)", round(rate, 2), abs(rate - inst.trem_rate) < 1.5,
              f"{inst.trem_rate} +- 1.5 /s", f"envelope swings {np.percentile(e, 95) - np.percentile(e, 5):.1f} dB (5..95 %)")
    lv = [lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "tremolo")], seed=11)) -
          lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "sustain")], seed=11)) for p in (R["tremolo"][0] + 4, mid, R["tremolo"][1] - 6)]
    rep.check("tremolo against a held note of the same velocity, three registers", round(float(np.mean(lv)), 2),
              max(abs(v) for v in lv) <= 3.0, "within 3 dB", " ".join(f"{v:+.1f}" for v in lv))

    # ---- 12. playability ---------------------------------------------------------------------------------------------------
    cases = [("sustain", R["sustain"][0] - 1), ("sustain", R["sustain"][1] + 1), ("pizzicato", R["pizzicato"][1] + 1),
             ("staccato", R["staccato"][1] + 1)]
    for art, p in cases:
        try:
            inst.render([N(p, 0.0, 0.5, 90, art)])
            rep.check(f"reject {art} {midi_to_name(int(p))}", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check(f"reject {art} {midi_to_name(int(p))}", True, True, "PlayabilityError")
    try:
        inst.render([N(p, 0.0, 1.0, 90, "sustain") for p in (mid, mid + 4, mid + 7)])
        rep.check("reject a three-note chord (two strings at once at most)", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("reject a three-note chord (two strings at once at most)", True, True, "PlayabilityError")
    try:
        inst.render([N(mid, 0.0, 0.5, 90, "marcato")])
        rep.check("reject an articulation it does not have (marcato)", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("reject an articulation it does not have (marcato)", True, True, "PlayabilityError")
    if iid == "viola_solo":
        inst.render([N(62, 0.0, 0.8, 90, "sustain", params={"string": "G"})], seed=0)
        rep.check("params.string 'G' plays D4 on the G string", inst.used[0][3], inst.used[0][3].endswith("_3c"), "a 3c take")
        inst.render([N(62, 0.0, 0.8, 90, "sustain")], seed=0)
        rep.check("D4 without a string named: stopped on the G string, not the open D", inst.used[0][3],
                  inst.used[0][3].endswith("_3c"), "a 3c take")
        try:
            inst.render([N(62, 0.0, 0.8, 90, "sustain", params={"string": "A"})])
            rep.check("reject D4 on the A string", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check("reject D4 on the A string", True, True, "PlayabilityError")

    # ---- 13. speed and determinism --------------------------------------------------------------------------------------------
    ev = []
    rng = np.random.default_rng(5)
    t = 0.0
    while t < 60.0:
        sec = int(t // 10) % 4
        if sec == 0:
            for k in range(16):
                ev.append(N(mid + int(rng.integers(-5, 6)), t + k * 0.3125, 0.3125, 90, "legato" if k % 8 else "sustain"))
            t += 5.0
        elif sec == 1:
            for k in range(40):
                ev.append(N(mid + int(rng.integers(-7, 8)), t + k * 0.125, 0.11, 100, "staccato"))
            t += 5.0
        elif sec == 2:
            for k in range(4):
                ev.append(N(mid - 5, t + k * 1.25, 1.25, 80, "sustain"))
                ev.append(N(mid + 4 + k % 2, t + k * 1.25, 1.25, 80, "tremolo" if k % 2 else "sustain"))
            t += 5.0
        else:
            for k in range(16):
                ev.append(N(min(mid + int(rng.integers(-7, 8)), R["pizzicato"][1]), t + k * 0.3125, 0.3, 90, "pizzicato"))
            t += 5.0
    t0 = time.time()
    y = inst.render(ev, seed=0)
    dt = time.time() - t0
    rep.check("render one minute of dense writing (s)", round(dt, 1), dt < 30.0, "< 30 s",
              f"{len(ev)} notes, peak {peak_db(y):.1f} dBFS")
    cl = find_clicks(y)
    rep.info("dense writing: isolated HF spikes found (bow changes and plucks included)", len(cl))
    a = create(iid).render(ev[:60], seed=21)
    bb = create(iid).render(ev[:60], seed=21)
    rep.check("deterministic (fresh instances, same seed)", bool(np.array_equal(a, bb)), bool(np.array_equal(a, bb)))
    cc = create(iid).render(ev[:60], seed=22)
    rep.check("another seed gives another performance", bool(not np.array_equal(a, cc)), not np.array_equal(a, cc))
    rep.check("both channels alike (mono sources, centred)", float(np.max(np.abs(a[:, 0] - a[:, 1]))), np.array_equal(a[:, 0], a[:, 1]),
              "identical")
    rep.info("test run time (s)", round(time.time() - t_start, 1))
    return rep.rows


def main() -> None:
    ids = [a for a in sys.argv[1:] if a in IDS] or list(IDS)
    rep = Report("solo_strings")
    if len(ids) > 1:
        with ProcessPoolExecutor(max_workers=2) as ex:
            for rows in ex.map(run, ids):
                rep.rows += rows
    else:
        rep.rows += run(ids[0])
    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
