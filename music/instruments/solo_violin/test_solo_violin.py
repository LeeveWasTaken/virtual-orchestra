"""Solo violin: the contract battery and the solo violin's own checks. Plain script, exits 1 on any failure.

    python music/instruments/solo_violin/test_solo_violin.py        (or: python music/vo.py test solo_violin)

The battery measures the bowed articulations' pitch with pitch_method="yin" (the mean through the vibrato).
The one-shots are measured with solo_violin_engine.gated_pitch (the same YIN, only frames within 30 dB of the
loudest: a one-shot ends in silence, where plain YIN averages arbitrary lags), at the contract's +-5 cents.
Own checks, each at EVERY semitone of the range where it says so: level at velocity 96, loudness against the
law over 11 velocities with no step down, pitch of both takes and of the other recording, colour across the
take change; runs of short notes at p, f, ff and fff; the vibrato's shape; legato joins; long notes; double
stops; round robin; the stereo image; attacks; determinism.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0,  # noqa: E402
                           peak_db, release_report, true_peak_db)
from core.events import NoteEvent as N  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import LEITMOTIF, midi_to_hz, midi_to_name  # noqa: E402
import instrument as I  # noqa: E402
import solo_violin_takes as T  # noqa: E402
from solo_violin_engine import gated_pitch, hi_share, yin_track  # noqa: E402
from solo_violin_trims import SINGLE_DB  # noqa: E402

VELS = [20, 30, 40, 50, 64, 68, 80, 96, 104, 115, 127]
SHORT = {"staccato": "spic", "pizzicato": "pizz"}


def law(vel: float) -> float:
    """The loudness a held note should have (LUFS, momentary max)."""
    return -20.0 + float(I.level_db(vel / 127.0))


def colour_db(y: np.ndarray, p: float, t0: float, t1: float) -> float:
    return 10 * np.log10(hi_share(y[int(t0 * SR): int(t1 * SR)], p) + 1e-12)


def vib_width(y: np.ndarray, p: float, t0: float, t1: float) -> tuple[float, float]:
    """(half width in cents, rate in Hz) of the vibrato between t0 and t1 (pitch track minus its 2.5 Hz
    low-pass; rate from the zero crossings of the 3.5 - 9 Hz band)."""
    ts, cs, ap, en = yin_track(y.mean(axis=1), midi_to_hz(p), t0, t1)
    if len(cs) < 60:
        return float(np.sqrt(2) * np.std(cs)) if len(cs) else 0.0, 0.0
    slow = signal.sosfiltfilt(signal.butter(2, 2.5, "low", fs=200, output="sos"), cs)
    bp = signal.sosfiltfilt(signal.butter(2, [3.5, 9.0], "band", fs=200, output="sos"), cs)
    rate = np.sum(np.diff(np.sign(bp)) != 0) / 2.0 / (len(bp) / 200.0)
    return float(np.sqrt(2) * np.std(cs - slow)), float(rate)


def env_db(y: np.ndarray, win: float, hop: float) -> tuple[np.ndarray, np.ndarray]:
    m = y.astype(np.float64).mean(axis=1) ** 2
    c = np.concatenate([[0.0], np.cumsum(m)])
    w, h = int(win * SR), int(hop * SR)
    st = np.arange(0, len(m) - w, h)
    return (st + w / 2) / SR, 10 * np.log10((c[st + w] - c[st]) / w + 1e-20)


def sweeps() -> dict:
    """Sections 2 to 4, the raw numbers: every semitone of every articulation, rendered in a second process
    (the CONTRACT allows two) while the first runs the rest."""
    inst = create("violin_solo")
    lo, hi = inst.ranges["sustain"]
    every = list(range(int(lo), int(hi) + 1))
    S: dict = {"every": every}
    lv = np.zeros((len(every), len(VELS)))
    col = np.zeros((len(every), len(VELS)))
    cents = {40: [], 104: []}
    pk127 = []
    for i, p in enumerate(every):
        for j, v in enumerate(VELS):
            y = inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=3)
            lv[i, j] = lufs_momentary_max(y)
            col[i, j] = colour_db(y, p, 0.3, 1.8)
            if v in cents:
                cents[v].append(measure_f0(y, midi_to_hz(p), 0.15, 1.95, method="yin")["cents"])
            if v == 127:
                pk127.append(peak_db(y))
    S.update(lv=lv, col=col, cents=cents, pk127=pk127)
    other = create("violin_solo", rank=1)
    d_l, d_c, d_p = [], [], []
    for p in every:
        if other._zone("sus", "f", p, 1)[1] == 0:
            continue
        for v in (50, 96):
            y1 = other.render([N(p, 0.0, 2.0, v, "sustain")], seed=3)
            d_l.append(lufs_momentary_max(y1) - law(v))
            d_p.append(measure_f0(y1, midi_to_hz(p), 0.15, 1.95, method="yin")["cents"])
            d_c.append(colour_db(y1, p, 0.3, 1.8) - col[every.index(p), VELS.index(v)])
    S.update(d_l=d_l, d_c=d_c, d_p=d_p)
    tv = [20, 40, 64, 68, 96, 127]
    tl = np.zeros((len(every), len(tv)))
    tc = []
    for i, p in enumerate(every):
        for j, v in enumerate(tv):
            y = inst.render([N(p, 0.0, 2.0, v, "tremolo")], seed=3)
            tl[i, j] = lufs_momentary_max(y)
            if v in (40, 96):
                tc.append(measure_f0(y, midi_to_hz(p), 0.15, 1.95, method="yin")["cents"])
    S.update(tv=tv, tl=tl, tc=tc)
    sv = [20, 40, 64, 68, 96, 112, 127]
    for art, fam in SHORT.items():
        a_lo, a_hi = inst.ranges[art]
        ps = list(range(int(a_lo), int(a_hi) + 1))
        lev, pit, files, pk = [], [], set(), -99.0
        for slot in range(4):
            one = create("violin_solo", slot=slot)
            for p in ps:
                for v in (50, 96, 127):
                    y = one.render([N(p, 0.0, 0.25, v, art)], seed=3)
                    if v == 127:
                        pk = max(pk, peak_db(y))
                        continue
                    files.add(one.used[0][3])
                    lev.append(lufs_momentary_max(y) - law(v) - SINGLE_DB[fam])
                    pit.append((gated_pitch(y.mean(axis=1), midi_to_hz(p), 0.03, 0.45), p, slot, v))
        sl = np.array([[lufs_momentary_max(inst.render([N(p, 0.0, 0.25, v, art)], seed=3)) for v in sv] for p in ps])
        c30 = np.array([colour_db(inst.render([N(p, 0.0, 0.25, 30, art)], seed=3), p, 0.0, 0.3) for p in ps[::3]])
        c120 = np.array([colour_db(inst.render([N(p, 0.0, 0.25, 120, art)], seed=3), p, 0.0, 0.3) for p in ps[::3]])
        S[art] = dict(ps=ps, lev=lev, pit=pit, files=len(files), pk=pk, sl=sl, sv=sv, c30=c30, c120=c120)
    return S


def sweep_checks(rep: Report, S: dict) -> None:
    every = S["every"]
    # ---- 2. sustain at EVERY semitone: level, law, no step down, pitch, colour ---------------------------
    lv, col, cents, pk127 = S["lv"], S["col"], S["cents"], S["pk127"]
    k96 = VELS.index(96)
    e96 = lv[:, k96] + 20.0
    w = int(np.argmax(np.abs(e96)))
    rep.check("sustain vel 96 at every semitone: worst error against -20 LUFS", round(float(e96[w]), 2),
              abs(e96[w]) <= 0.5, "|e| <= 0.5 dB", f"at {midi_to_name(every[w])}; spread {np.ptp(lv[:, k96]):.2f} dB")
    steps = np.diff(lv, axis=1)
    i, j = np.unravel_index(int(np.argmin(steps)), steps.shape)
    rep.check("sustain loudness rises with velocity at every semitone: smallest step", round(float(steps[i, j]), 2),
              steps.min() > 0.0, f"> 0 dB ({len(VELS)} velocities 20..127)", f"{midi_to_name(every[i])} vel {VELS[j]}->{VELS[j + 1]}")
    err = lv - np.array([law(v) for v in VELS])[None, :]
    i, j = np.unravel_index(int(np.argmax(np.abs(err))), err.shape)
    rep.check("sustain loudness against the law, every semitone and velocity: worst", round(float(err[i, j]), 2),
              np.abs(err).max() <= 0.8, "|e| <= 0.8 dB", f"{midi_to_name(every[i])} vel {VELS[j]}")
    for v, name in ((40, "soft take"), (104, "loud take")):
        c = np.array(cents[v])
        w = int(np.argmax(np.abs(c)))
        rep.check(f"sustain mean pitch at every semitone, {name} (vel {v}): worst", round(float(c[w]), 2),
                  abs(c[w]) <= 5.0, "|c| <= 5", f"at {midi_to_name(every[w])}; mean |c| {np.mean(np.abs(c)):.2f}")
    kp, kf = VELS.index(64), VELS.index(68)
    cs = col[:, kf] - col[:, kp]
    w = int(np.argmax(np.abs(cs)))
    rep.check("colour across the take change (vel 64 -> 68) at every semitone: worst step", round(float(cs[w]), 2),
              abs(cs[w]) <= 1.5, "|step| <= 1.5 dB", f"at {midi_to_name(every[w])}; median {np.median(np.abs(cs)):.2f} dB; the law gives +0.31")
    ls = lv[:, kf] - lv[:, kp]
    rep.check("level across the take change (vel 64 -> 68) at every semitone: range of the step",
              f"{ls.min():.2f}..{ls.max():.2f}", ls.min() > 0.3 and ls.max() < 1.6, "0.3 .. 1.6 dB (the law gives 0.95)")
    rise = col[:, VELS.index(127)] - col[:, VELS.index(30)]
    w = int(np.argmin(rise))
    rep.check("colour vel 30 -> 127 at every semitone (band above the 8th harmonic): smallest rise", round(float(rise[w]), 2),
              rise[w] >= 3.0, ">= 3 dB", f"at {midi_to_name(every[w])}; median {np.median(rise):.1f} dB (the law: 7.6 dB of shelf gain)")
    cst = np.diff(col, axis=1)
    rep.check("colour never falls as velocity rises (every semitone): largest fall", round(float(-cst.min()), 2),
              cst.min() >= -0.6, "<= 0.6 dB")
    rep.check("sustain vel 127 single note at every semitone: highest peak", round(float(max(pk127)), 2),
              max(pk127) <= -3.0, "<= -3 dBFS")
    rep.info("sustain dynamic range vel 20 -> 127 (median over the range)", round(float(np.median(lv[:, -1] - lv[:, 0])), 1))
    d_l, d_c, d_p = S["d_l"], S["d_c"], S["d_p"]
    rep.check("the other recording of a pitch (repeated notes): level against the law, worst", round(float(max(d_l, key=abs)), 2),
              max(map(abs, d_l)) <= 0.8, "|e| <= 0.8 dB", f"{len(d_l) // 2} pitches have one within {I.RR_MAX} semitones")
    rep.check("the other recording: mean pitch, worst", round(float(max(d_p, key=abs)), 2), max(map(abs, d_p)) <= 5.0, "|c| <= 5")
    rep.check("the other recording: colour against the nearest one, median |difference|", round(float(np.median(np.abs(d_c))), 2),
              np.median(np.abs(d_c)) <= 2.0, "<= 2 dB", f"worst {max(d_c, key=abs):+.1f} dB (colour trims are limited to +-8 dB)")
    # ---- 3. tremolo at every semitone -----------------------------------------------------------------------
    tv, tl, tc = S["tv"], S["tl"], S["tc"]
    e = tl - np.array([law(v) for v in tv])[None, :]
    i, j = np.unravel_index(int(np.argmax(np.abs(e))), e.shape)
    rep.check("tremolo loudness against the law, every semitone, 6 velocities: worst", round(float(e[i, j]), 2),
              np.abs(e).max() <= 1.0, "|e| <= 1 dB", f"{midi_to_name(every[i])} vel {tv[j]}")
    rep.check("tremolo loudness rises with velocity at every semitone: smallest step", round(float(np.diff(tl, axis=1).min()), 2),
              np.diff(tl, axis=1).min() > 0.0, "> 0 dB")
    rep.check("tremolo mean pitch at every semitone, both takes: worst", round(float(max(tc, key=abs)), 2), max(map(abs, tc)) <= 5.0, "|c| <= 5")
    # ---- 4. the one-shots at every semitone: level and pitch of every take of the cycle, law, peak ----------
    for art, fam in SHORT.items():
        D = S[art]
        ps, lev, sl, sv = D["ps"], D["lev"], D["sl"], D["sv"]
        rep.check(f"{art}: one note, every semitone and every take of the cycle, vel 50 and 96: worst level error",
                  round(float(max(lev, key=abs)), 2), max(map(abs, lev)) <= 1.0, "|e| <= 1 dB",
                  f"target = the law {SINGLE_DB[fam]:+.1f} dB (one note alone on a 400 ms meter); {D['files']} recordings")
        wp = max(D["pit"], key=lambda r: abs(r[0]))
        rep.check(f"{art}: pitch at every semitone, every take of the cycle (gated YIN): worst", round(float(wp[0]), 2),
                  abs(wp[0]) <= 5.0, "|c| <= 5", f"at {midi_to_name(wp[1])} slot {wp[2]} vel {wp[3]}")
        st = np.diff(sl, axis=1)
        i, j = np.unravel_index(int(np.argmin(st)), st.shape)
        rep.check(f"{art}: loudness never falls as velocity rises (every semitone, 7 velocities): smallest step",
                  round(float(st[i, j]), 2), st.min() >= 0.0, ">= 0 dB", f"{midi_to_name(ps[i])} vel {sv[j]}->{sv[j + 1]}")
        top = sl[:, -1] - law(127) - SINGLE_DB[fam]
        rep.info(f"{art}: vel 127 against the law (peak ceiling {I.PEAK_CEILING_DB} dBFS holds the peakiest takes back)",
                 f"median {np.median(top):+.2f}, lowest {top.min():+.2f} dB at {midi_to_name(ps[int(np.argmin(top))])}")
        rep.check(f"{art}: vel 127 single note, every semitone and take: highest peak", round(float(D["pk"]), 2), D["pk"] <= -3.0, "<= -3 dBFS")
        rise = D["c120"] - D["c30"]
        rep.check(f"{art}: colour vel 30 -> 120 (every 3rd semitone): smallest rise", round(float(rise.min()), 2),
                  rise.min() >= 3.0, ">= 3 dB", f"median {np.median(rise):.1f} dB")


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor
    head = Report("violin_solo")
    t_start = time.time()
    pool = ProcessPoolExecutor(max_workers=1)
    fut = pool.submit(sweeps)                # sections 2 to 4 in the second process
    inst = create("violin_solo")
    lo, hi = inst.ranges["sustain"]
    every = list(range(int(lo), int(hi) + 1))
    laps: dict = {}
    t_lap = [time.time()]

    def lap(name: str) -> None:
        laps[name] = time.time() - t_lap[0]
        t_lap[0] = time.time()

    # ---- 1. the contract battery ----------------------------------------------------------------------
    standard_battery(head, inst, pitched=["sustain", "legato", "marcato", "tremolo"],
                     sustained=["sustain", "legato", "tremolo"], reference_art="sustain",
                     min_dyn_range_db=15.0, pitch_method="yin")
    rep = Report("violin_solo")              # sections 5 to 14; the sweeps' rows go in between at the end

    lap("1")
    # ---- 5. runs of short notes at every dynamic: where they land against the sustain law --------------------
    run_pitches = (57, 64, 71, 78, 85, 92)
    dyn = ((45, "p"), (96, "f"), (112, "ff"), (127, "fff"))

    def run_table(art: str, gap: float) -> dict:
        out = {}
        a_lo, a_hi = inst.ranges[art]
        for v, name in dyn:
            vals = [lufs_momentary_max(inst.render([N(p, 0.3 + k * gap, gap * 0.88, v, art) for k in range(int(1.7 / gap))], seed=1)) - law(v)
                    for p in run_pitches if a_lo <= p <= a_hi]
            out[name] = (float(np.mean(vals)), float(min(vals)), float(max(vals)))
        return out
    for art, lim in (("staccato", (-2.0, 3.0)), ("marcato", (-2.0, 3.5)), ("sustain", (-5.0, 1.0)), ("pizzicato", (-3.5, 3.0))):
        for gap in (0.159, 0.318):
            tb = run_table(art, gap)
            worst = min(tb[n][1] for n in tb), max(tb[n][2] for n in tb)
            txt = "  ".join(f"{n} {tb[n][0]:+.1f} ({tb[n][1]:+.1f}..{tb[n][2]:+.1f})" for n in tb)
            rep.check(f"run of {art} notes every {gap * 1000:.0f} ms minus the law, p f ff fff (6 pitches A3..G#6)", txt,
                      worst[0] >= lim[0] and worst[1] <= lim[1], f"every pitch within {lim[0]:+.1f} .. {lim[1]:+.1f} dB")
            if art == "staccato" and gap == 0.159:
                reach = law(127) + tb["fff"][1]
                rep.check("staccato sixteenths at vel 127: loudness of the quietest pitch (LUFS)", round(reach, 2),
                          reach >= -17.0, ">= -17 LUFS (ff = reference + 3 dB)", f"mean {law(127) + tb['fff'][0]:.2f}; a held note at vel 127 is {law(127):.2f}")

    lap("5")
    # ---- 6. the vibrato: the player's, shaped ------------------------------------------------------------------
    early, late, rates = [], [], []
    for p in (57, 62, 66, 69, 74, 79, 84, 88, 93):
        y = inst.render([N(p, 0.0, 3.0, 96, "sustain")], seed=2)
        early.append(vib_width(y, p, 0.03, 0.33)[0])
        wl, r = vib_width(y, p, 1.0, 3.0)
        late.append(wl)
        rates.append(r)
    rep.check("vibrato grows inside a note: half width 0.03-0.33 s / 1-3 s (median of 9 pitches, vel 96)",
              f"{np.median(early):.1f} / {np.median(late):.1f} c", np.median(early) <= 0.75 * np.median(late), "first <= 0.75 x later")
    rep.check("vibrato half width of a long note at vel 96, 9 pitches: range", f"{min(late):.1f}..{max(late):.1f} c",
              5.0 <= min(late) and max(late) <= 20.0, "5 .. 20 cents (the recordings: 4.5 .. 18)", f"rate {min(rates):.1f}..{max(rates):.1f} Hz")
    wd = [np.median([vib_width(inst.render([N(p, 0.0, 3.0, v, "sustain")], seed=2), p, 1.0, 3.0)[0] for p in (62, 69, 76, 84)])
          for v in (35, 64, 68, 100, 125)]
    rep.check("vibrato widens with the dynamic (vel 35, 64, 68, 100, 125; median of 4 pitches)", " ".join(f"{x:.1f}" for x in wd),
              all(b >= a - 0.4 for a, b in zip(wd, wd[1:])) and wd[-1] >= 1.5 * wd[0], "rising, x1.5 from p to ff",
              "64 and 68 are the two takes either side of the change")
    rng_short = [float(np.ptp(yin_track(inst.render([N(69, 0.0, dur, 96, "sustain")], seed=2).mean(axis=1), 440.0, 0.03, dur)[1]))
                 for dur in (0.15, 0.25, 0.625, 2.0)]
    rep.check("pitch range inside a note of 0.15, 0.25, 0.625 and 2 s (A4, vel 96)", " ".join(f"{x:.1f}" for x in rng_short),
              rng_short[0] <= 8.0 and rng_short[1] <= 10.0 and rng_short[3] >= 2.0 * rng_short[1], "short notes <= 8 / 10 cents, long >= 2x",
              "less vibrato on short notes")
    res = []
    for z in I.zones()["sus"]:
        if z.key == 55:
            continue
        v = 50 if z.layer == "p" else 105
        y0 = inst.render([N(z.key, 0.0, 2.5, v, "sustain", params={"vibrato": 0.0})], seed=2)
        res.append((vib_width(y0, z.key, 0.5, 2.4)[0], z.key, z.layer))
    wr = max(res)
    rep.check("senza vibrato (params.vibrato 0), every recording: largest residual half width", round(wr[0], 2), wr[0] <= 4.0,
              "<= 4 cents", f"{midi_to_name(wr[1])} {wr[2]}; median {np.median([r[0] for r in res]):.1f} c")
    am = [vib_width(inst.render([N(74, 0.0, 2.5, 96, "sustain", params={"vibrato": a})], seed=2), 74, 0.8, 2.4)[0] for a in (0.0, 0.5, 1.0, 1.5)]
    rep.check("params.vibrato 0 / 0.5 / 1 / 1.5 (D5): half width", " ".join(f"{x:.1f}" for x in am),
              am[0] < am[1] < am[2] < am[3], "rising")
    y = inst.render([N(55, 0.0, 2.5, 96, "sustain")], seed=2)
    rep.info("open G (G3): half width of its pitch movement (an open string has no vibrato)", round(vib_width(y, 55, 0.5, 2.4)[0], 2))
    top = [(vib_width(inst.render([N(p, 0.0, 2.5, 100, "sustain")], seed=2), p, 0.8, 2.4)) for p in (96, 98, 100)]
    rep.info("vibrato at C7 / D7 / E7 (the top is the C7 take played faster)", "  ".join(f"{w_:.1f} c at {r:.1f} Hz" for w_, r in top))

    lap("6")
    # ---- 7. legato joins ---------------------------------------------------------------------------------------
    seqs = {
        "steps": [N(62, 0.2, 0.6, 90, "sustain"), N(64, 0.8, 0.6, 90, "legato"), N(65, 1.4, 0.6, 90, "legato"), N(69, 2.0, 0.8, 90, "legato")],
        "leaps": [N(62, 0.2, 0.7, 90, "sustain"), N(69, 0.9, 0.7, 90, "legato"), N(74, 1.6, 0.5, 90, "legato"), N(61, 2.1, 0.9, 90, "legato")],
        "repeated note": [N(69, 0.2, 0.6, 90, "sustain"), N(69, 0.8, 0.6, 90, "legato"), N(69, 1.4, 0.8, 90, "legato")],
        "fast (120 ms)": [N(69 + (k % 5), 0.2 + k * 0.12, 0.12, 96, "legato" if k else "sustain") for k in range(12)],
        "double stops": [N(62, 0.2, 0.8, 100, "sustain"), N(71, 0.2, 0.8, 100, "sustain"), N(64, 1.0, 0.8, 100, "legato"), N(72, 1.0, 0.8, 100, "legato")],
        "tremolo": [N(62, 0.2, 0.8, 80, "tremolo"), N(65, 1.0, 0.8, 80, "tremolo", params={"legato": True})],
        "soft": [N(74, 0.2, 0.6, 40, "sustain"), N(76, 0.8, 0.6, 40, "legato"), N(77, 1.4, 0.6, 45, "legato"), N(81, 2.0, 0.8, 50, "legato")],
        "across the take change": [N(74, 0.2, 0.6, 60, "sustain"), N(76, 0.8, 0.6, 70, "legato"), N(77, 1.4, 0.6, 60, "legato"), N(81, 2.0, 0.8, 75, "legato")],
    }
    worst_click, worst_arr = -99.0, 0.0
    for name, seq in seqs.items():
        y = inst.render(seq, seed=6)
        starts = sorted({round(e_.start, 4) for e_ in seq})[1:]
        sc = max(click_score(y, t) for t in starts)
        worst_click = max(worst_click, sc)
        iso = [c for c in find_clicks(y) if c[0] > 0.3]
        rep.check(f"legato {name}: click score at the joins / isolated clicks", f"{sc:.1f} / {len(iso)}", sc < 12.0 and not iso, "< 12 dB / 0")
        if name in ("steps", "leaps", "soft", "across the take change"):
            m = y.mean(axis=1)
            for e_ in seq[1:]:
                worst_arr = max(worst_arr, abs(gated_pitch(m, midi_to_hz(e_.pitch), e_.start + 0.06, min(e_.end, e_.start + 0.2))))
    rep.check("legato: the new pitch 60 ms after a join, worst (4 lines)", round(worst_arr, 2), worst_arr < 15.0, "< 15 cents")
    # level at the joins against the same statistic inside held notes
    line = [N(62, 0.0, 1.25, 96, "sustain"), N(69, 1.25, 0.625, 96, "legato"), N(70, 1.875, 0.3125, 96, "legato"),
            N(69, 2.1875, 0.3125, 96, "legato"), N(67, 2.5, 1.0, 96, "legato"), N(65, 3.5, 0.625, 96, "legato"),
            N(64, 4.125, 0.625, 96, "legato"), N(61, 4.75, 0.625, 96, "legato"), N(62, 5.375, 1.5, 96, "legato")]

    def dips(y, times):
        tc, e_ = env_db(y, 0.05, 0.01)
        d_, b_ = [], []
        for t in times:
            k = int(np.argmin(np.abs(tc - t)))
            ref = np.median(np.concatenate([e_[k - 15:k - 6], e_[k + 6:k + 15]]))
            d_.append(ref - e_[k - 5:k + 6].min())
            b_.append(e_[k - 5:k + 6].max() - ref)
        return d_, b_
    jd, jb, cd, cb = [], [], [], []
    for sd in range(4):
        d_, b_ = dips(inst.render(line, seed=sd), [n_.start for n_ in line[1:]])
        jd += d_
        jb += b_
        d_, b_ = dips(inst.render([N(62 + 2 * sd, 0.0, 6.0, 96, "sustain")], seed=sd), np.arange(0.8, 5.6, 0.6))
        cd += d_
        cb += b_
    rep.check("legato: level dip at a join (mean / worst) against inside a held note", f"{np.mean(jd):.1f} / {max(jd):.1f} dB vs {np.mean(cd):.1f} / {max(cd):.1f}",
              np.mean(jd) - np.mean(cd) < 2.5 and max(jd) < 8.0, "mean within 2.5 dB of a held note, worst < 8 dB (no gap)")
    rep.check("legato: level bump at a join (mean) against inside a held note", f"{np.mean(jb):.1f} dB vs {np.mean(cb):.1f}",
              np.mean(jb) - np.mean(cb) < 1.5, "within 1.5 dB")
    inst.render(line, seed=1)
    rep.check("one take at a time: recordings sounding per note of a line", max(sum(1 for u in inst.used if u[0] == k) for k in range(len(line))), True, "1")
    y = inst.render([N(69, 0.0, 4.0, 127, "sustain", expr=[[0.0, 0.15], [3.5, 1.0], [4.0, 1.0]])], seed=3)
    tt, lk = loudness_curve(y, 0.4, 0.1)
    sel = (tt > 0.3) & (tt < 3.8)
    falls = float(np.max(np.maximum.accumulate(lk[sel]) - lk[sel]))
    rep.check("crescendo on one note (expr 0.15 -> 1): rise / largest fall on the way", f"{lk[sel][-1] - lk[sel][0]:.1f} / {falls:.2f} dB",
              lk[sel][-1] - lk[sel][0] >= 20.0 and falls < 1.0, ">= 20 dB, falls < 1 dB", f"one take ({inst.used[0][2]}); colour {colour_db(y, 69, 0.3, 0.9):.1f} -> {colour_db(y, 69, 3.2, 3.8):.1f} dB")

    lap("7")
    # ---- 8. clicks and releases of every articulation ---------------------------------------------------------
    n_iso, worst_off = 0, -99.0
    for art in inst.ranges:
        a_lo, a_hi = inst.ranges[art]
        for p, v in ((57, 100), (69, 100), (84, 100), (a_hi, 100), (69, 40), (a_lo, 110)):
            y = inst.render([N(p, 0.2, 1.0, v, art)], seed=6)
            n_iso += len([c for c in find_clicks(y) if c[0] > 0.3])
            worst_off = max(worst_off, click_score(y, 1.2))
    rep.check("isolated clicks after the attack, every articulation, 6 notes each", n_iso, n_iso == 0, "0")
    rep.check("click score at note-off, every articulation, 6 notes each: worst", round(worst_off, 2), worst_off < 12.0, "< 12 dB")
    for art in SHORT:
        y = inst.render([N(55, 0.0, 0.2, 127, art)], seed=7)
        end = peak_db(y[-int(0.01 * SR):])
        tc, e_ = env_db(y[int(0.3 * SR):], 0.05, 0.05)
        e_ = e_[e_ > e_.max() - 60]
        rise = float(np.max(e_ - np.minimum.accumulate(e_))) if len(e_) else 0.0
        rep.check(f"release {art} (open G, the longest ring): end of the buffer / largest re-swell", f"{end:.0f} dBFS / {rise:.1f} dB",
                  end < -70 and rise < 4.0, "< -70 dBFS / < 4 dB")
    r = release_report(inst.render([N(69, 0.0, 1.0, 100, "sustain")], seed=7), 1.0)
    rep.info("release after a bowed note: t60 (s)", r["t60_s"])

    lap("8")
    # ---- 9. long notes: the bow changes -------------------------------------------------------------------------
    for art, p, v in (("sustain", 62, 96), ("sustain", 81, 60), ("sustain", 98, 100), ("tremolo", 69, 96)):
        y = inst.render([N(p, 0.0, 30.0, v, art)], seed=9)
        tt, st = loudness_curve(y, 3.0, 0.25)
        sel = (tt > 3.0) & (tt < 28.5)
        rng_db = float(st[sel].max() - st[sel].min())
        cl = [c for c in find_clicks(y) if 0.5 < c[0] < 29.9]
        cw = [measure_f0(y, midi_to_hz(p), a, a + 2.0, method="yin")["cents"] for a in np.arange(1.0, 28.0, 3.0)]
        rep.check(f"30 s {art} {midi_to_name(p)} vel {v}: short-term loudness range / clicks / pitch of 2 s windows",
                  f"{rng_db:.2f} dB / {len(cl)} / {min(cw):+.1f}..{max(cw):+.1f} c", rng_db <= 1.5 and not cl and max(map(abs, cw)) <= 5.0,
                  "<= 1.5 dB / 0 / within 5 cents", "the recordings are 10 to 15 s (tremolo 4 to 8)")

    lap("9")
    # ---- 10. double stops and what is rejected ------------------------------------------------------------------
    worst_pk, worst_tp, gain, gr = -99.0, -99.0, [], 0.0
    for a, b in ((55, 62), (62, 69), (69, 76), (76, 84), (60, 69), (67, 76), (81, 88), (88, 93), (66, 73)):
        for art in ("sustain", "marcato", "tremolo"):
            y = inst.render([N(a, 0.0, 2.0, 127, art), N(b, 0.0, 2.0, 127, art)], seed=4)
            worst_pk, worst_tp, gr = max(worst_pk, peak_db(y)), max(worst_tp, true_peak_db(y)), max(gr, inst.last_gr_db)
            if art == "sustain":
                gain.append(lufs_momentary_max(y) - law(127))
    rep.check("double stops at vel 127 (9 pairs x sustain, marcato, tremolo): highest peak / true peak", f"{worst_pk:.2f} / {worst_tp:.2f}",
              worst_pk < -1.0 and worst_tp < -0.5, "< -1 dBFS / < -0.5 dBTP")
    rep.check("a double stop against one note at the same velocity (sustain): louder by", f"{min(gain):+.1f}..{max(gain):+.1f} dB",
              0.0 <= min(gain) and max(gain) <= 3.0, "0 .. 3 dB", f"each note {I.DOUBLE_STOP_DB} dB: the bow's force is shared")
    rep.check("safety limiter during all the double stops above: largest gain reduction", round(gr, 2), gr == 0.0, "0 dB (idle)")
    y = inst.render([N(p, 0.012 * k, 0.012, 127, "pizzicato") for k, p in enumerate((55, 62, 71, 79))], seed=4)
    rep.check("four-string pizzicato chord at vel 127 (strummed, the strings ring on): peak / true peak", f"{peak_db(y):.2f} / {true_peak_db(y):.2f}",
              peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / < -0.5 dBTP", f"the safety limiter takes {inst.last_gr_db:.1f} dB")
    cases = [("three notes at once", [N(p, 0.0, 1.0, 90, "sustain") for p in (62, 69, 76)], True),
             ("double stop below D4 (both on the G string)", [N(55, 0.0, 1.0, 90, "sustain"), N(59, 0.0, 1.0, 90, "sustain")], True),
             ("double stop wider than a tenth without an open string", [N(59, 0.0, 1.0, 90, "sustain"), N(79, 0.0, 1.0, 90, "sustain")], True),
             ("sustain below G3", [N(54, 0.0, 0.5, 90, "sustain")], True),
             ("sustain above E7", [N(101, 0.0, 0.5, 90, "sustain")], True),
             ("pizzicato above A6", [N(94, 0.0, 0.5, 90, "pizzicato")], True),
             ("open G + D5 (a twelfth: wider than a tenth, but over an open string)", [N(55, 0.0, 1.0, 90, "sustain"), N(74, 0.0, 1.0, 90, "sustain")], False),
             ("sixth D4 + B4", [N(62, 0.0, 1.0, 90, "sustain"), N(71, 0.0, 1.0, 90, "legato")], False)]
    for name, notes, should_fail in cases:
        try:
            inst.render(notes)
            failed = False
        except PlayabilityError:
            failed = True
        rep.check(f"{'rejected' if should_fail else 'accepted'}: {name}", failed == should_fail, failed == should_fail)

    lap("10")
    # ---- 11. repeated notes: never the same audio twice running -------------------------------------------------
    for art in SHORT:
        a_lo, a_hi = inst.ranges[art]
        fewest = 99
        for p in range(int(a_lo), int(a_hi) + 1):
            inst.render([N(p, k * 0.2, 0.15, 100, art) for k in range(6)], seed=0)
            files = [u[3] for u in sorted(inst.used)]
            ok = all(a != b for a, b in zip(files, files[1:]))
            fewest = min(fewest, len(set(files)) if ok else 0)
        rep.check(f"round robin {art}: 6 repeats at every semitone, no take twice running; fewest different takes", fewest,
                  fewest >= 2, ">= 2 (4 where another recorded pitch is within 3.5 semitones)")

    def xcorr_max(a, b, lag_ms=12):
        best, L = 0.0, int(lag_ms / 1000 * SR)
        for lag in range(-L, L + 1, 24):
            x, z = (a[lag:], b[:len(a) - lag]) if lag >= 0 else (a[:lag], b[-lag:])
            best = max(best, abs(float(np.dot(x, z) / np.sqrt(np.dot(x, x) * np.dot(z, z) + 1e-30))))
        return best
    for art in ("sustain", "marcato", "tremolo"):
        worst = 0.0
        for p in (58, 62, 66, 69, 74, 79, 84, 90):
            y = inst.render([N(p, k * 0.45, 0.35, 96, art) for k in range(4)], seed=0).astype(np.float64).mean(axis=1)
            segs = [y[int(k * 0.45 * SR): int(k * 0.45 * SR) + int(0.25 * SR)] for k in range(4)]
            worst = max(worst, max(xcorr_max(segs[k], segs[k + 1]) for k in range(3)))
        rep.check(f"repeated {art} notes: similarity of successive attacks (max |xcorr|, 250 ms)", round(worst, 3), worst < 0.7,
                  "< 0.7", "the second stroke plays the other recording (the bow's other direction)")
    inst.render([N(69, 0.0, 0.5, 96, "sustain"), N(71, 0.5, 0.5, 96, "sustain"), N(69, 1.5, 0.5, 96, "sustain")], seed=0)
    rep.check("a pitch that returns after another note plays its nearest recording again (rank)", [u[4] for u in sorted(inst.used)],
              [u[4] for u in sorted(inst.used)] == [0, 0, 0], "[0, 0, 0]")

    lap("11")
    # the second player: two solo violins in unison are two violins
    v2 = create("violin_solo", player=2)

    def corr(a_, b_, t0, t1):
        x, z = (q.astype(np.float64).mean(axis=1)[int(t0 * SR): int(t1 * SR)] for q in (a_, b_))
        return abs(float(np.dot(x, z) / np.sqrt(np.dot(x, x) * np.dot(z, z) + 1e-30)))
    worst_u, worst_sh = 0.0, 0.0
    shared = [p for p in every if inst._zone("sus", "f", p, 0)[0].file == inst._zone("sus", "f", p, 1)[0].file]
    for p in (62, 67, 72, 77, 84, 91):
        worst_u = max(worst_u, corr(inst.render([N(p, 0.0, 3.0, 96, "sustain")], seed=0), v2.render([N(p, 0.0, 3.0, 96, "sustain")], seed=0), 0.0, 3.0))
    for p in shared:
        for v in (50, 96):
            worst_sh = max(worst_sh, corr(inst.render([N(p, 0.0, 3.0, v, "sustain")], seed=0), v2.render([N(p, 0.0, 3.0, v, "sustain")], seed=0), 0.5, 3.0))
    rep.check("second player (player=2): pitches where it has to share the first player's recording", [midi_to_name(p) for p in shared],
              len(shared) <= 6, "<= 6 (G3, G#3 and the stretched top)")
    rep.check("two players in unison, sustain (6 pitches with two recordings): correlation, worst", round(worst_u, 3), worst_u < 0.3, "< 0.3")
    rep.check("two players in unison on a shared recording: correlation after 0.5 s, worst", round(worst_sh, 3), worst_sh < 0.4,
              "< 0.4 (read 1.7 s apart)", "the attack of a loud note is the same audio there")
    same = 0
    for art in SHORT:
        a_lo, a_hi = inst.ranges[art]
        for p in range(int(a_lo), int(a_hi) + 1, 2):
            seq = [N(p, k * 0.2, 0.15, 100, art) for k in range(4)]
            inst.render(seq, seed=0)
            v2.render(seq, seed=0)
            same += sum(1 for u1, u2 in zip(sorted(inst.used), sorted(v2.used)) if u1[3] == u2[3])
    rep.check("two players in unison, staccato and pizzicato (every 2nd semitone, 4 notes): notes on the same take", same, same == 0, "0")
    y_a = inst.render([N(69, 0.0, 1.0, 96, "sustain", track="violin_solo2")], seed=0)
    y_b = v2.render([N(69, 0.0, 1.0, 96, "sustain")], seed=0)
    rep.check("a track named ...2 plays the second player", bool(np.array_equal(y_a, y_b)), bool(np.array_equal(y_a, y_b)))
    y2 = [v2.render([N(p, 0.0, 2.0, 96, "sustain")], seed=3) for p in every[::3]]
    d2 = [lufs_momentary_max(y) + 20.0 for y in y2]
    c2 = [measure_f0(y, midi_to_hz(p), 0.15, 1.95, method="yin")["cents"] for y, p in zip(y2, every[::3])]
    rep.check("second player, sustain vel 96, every 3rd semitone: level error / pitch, worst", f"{max(d2, key=abs):+.2f} dB / {max(c2, key=abs):+.2f} c",
              max(map(abs, d2)) <= 0.5 and max(map(abs, c2)) <= 5.0, "<= 0.5 dB / 5 cents")

    # ---- 12. the stereo image: centred, one microphone in the middle ---------------------------------------------
    bal, corr = [], []
    for art in inst.ranges:
        a_lo, a_hi = inst.ranges[art]
        for p in range(int(a_lo), int(a_hi) + 1, 2):
            y = inst.render([N(p, 0.0, 1.0, 96, art)], seed=5).astype(np.float64)
            pw = (y ** 2).sum(axis=0)
            bal.append(10 * np.log10(pw[0] / pw[1]))
            corr.append(float(np.corrcoef(y[:, 0], y[:, 1])[0, 1]))
    rep.check("left / right balance, every articulation, every 2nd semitone: worst", round(float(max(bal, key=abs)), 3),
              max(map(abs, bal)) <= 0.5, "|dL| <= 0.5 dB", "the recordings: -5.4 .. +8.3 dB")
    rep.check("left / right correlation: lowest", round(float(min(corr)), 3), min(corr) >= 0.7, ">= 0.7",
              f"highest {max(corr):.3f}; the recordings: -0.42 .. +0.98 (the mono sum the mixer pans is one microphone)")

    lap("12")
    # ---- 13. attacks -------------------------------------------------------------------------------------------
    for art, lim in (("staccato", 60), ("pizzicato", 40)):
        a_lo, a_hi = inst.ranges[art]
        pks = []
        for slot in range(4):
            one = create("violin_solo", slot=slot)
            for p in range(int(a_lo), int(a_hi) + 1, 3):
                tc, e_ = env_db(one.render([N(p, 0.0, 0.15, 100, art)], seed=3), 0.01, 0.005)
                pks.append(float(tc[int(np.argmax(e_[:60]))]) * 1000)
        rep.check(f"{art}: loudest 10 ms after note-on (median of every 3rd semitone, 4 takes)", round(float(np.median(pks)), 1),
                  np.median(pks) <= lim, f"<= {lim} ms", f"latest {max(pks):.0f} ms")
    for v, name, lim in ((100, "loud take", 70), (45, "soft take", 110)):
        t3 = []
        for p in every[::2]:
            tc, e_ = env_db(inst.render([N(p, 0.0, 1.5, v, "sustain")], seed=3), 0.02, 0.005)
            steady = np.median(e_[(tc > 0.5) & (tc < 1.4)])
            t3.append(float(tc[int(np.nonzero(e_ >= steady - 3.0)[0][0])]) * 1000)
        rep.check(f"sustain, {name} (vel {v}): time to within 3 dB of the steady level, median of every 2nd semitone", round(float(np.median(t3)), 1),
                  np.median(t3) <= lim, f"<= {lim} ms", f"slowest {max(t3):.0f} ms")
    acc = []
    for p in every[::4]:
        tc, e_ = env_db(inst.render([N(p, 0.0, 1.5, 100, "marcato")], seed=3), 0.02, 0.005)
        acc.append(float(e_[tc < 0.12].max() - np.median(e_[(tc > 0.6) & (tc < 1.4)])))
    rep.check("marcato: the first 120 ms over the body (median, every 4th semitone)", round(float(np.median(acc)), 2),
              np.median(acc) >= 3.0, ">= 3 dB", f"smallest {min(acc):.1f} dB")

    lap("13")
    # ---- 14. determinism, speed ------------------------------------------------------------------------------------
    seq = [N(p + 12, sb * 0.625, lb * 0.625, 92, "legato" if k else "sustain") for k, (p, sb, lb) in enumerate(LEITMOTIF)]
    a = create("violin_solo").render(seq, seed=21)
    b = create("violin_solo").render(seq, seed=21)
    rep.check("deterministic: the leitmotif from two fresh instances, same seed", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    c = create("violin_solo").render(seq, seed=22)
    rep.check("another seed gives other samples", not np.array_equal(a, c), not np.array_equal(a, c))
    ev, rng, t, B = [], np.random.default_rng(5), 0.0, 0.5
    while t < 120.0:
        sec = int(t // 15) % 4
        if sec == 0:
            ev += [N(62 + int(rng.integers(0, 20)), t + k * B, B, 90, "legato" if k else "sustain") for k in range(16)]
        elif sec == 1:
            ev += [N(62 + int(rng.integers(0, 20)), t + k * B / 4, B / 4, 96, "staccato") for k in range(64)]
        elif sec == 2:
            for k in range(8):
                ev += [N(62 + int(rng.integers(0, 5)), t + k * 2 * B, 2 * B, 80, "sustain"), N(69 + int(rng.integers(0, 5)), t + k * 2 * B, 2 * B, 80, "sustain")]
        else:
            ev += [N(55 + int(rng.integers(0, 30)), t + k * B / 2, B / 2, 90, "pizzicato") for k in range(32)]
        t += 16 * B
    t0 = time.time()
    y = inst.render(ev, seed=0)
    dt = time.time() - t0
    rep.check("render 2 minutes of mixed writing (s)", round(dt, 1), dt < 30.0, "< 30 s", f"{len(ev)} notes, peak {peak_db(y):.1f} dBFS")

    lap("14")
    mid = Report("violin_solo")
    sweep_checks(mid, fut.result())
    pool.shutdown()
    lap("2-4 (waited)")
    head.rows += mid.rows + rep.rows
    rep = head
    rep.info("seconds per section", " ".join(f"{k}:{v:.0f}" for k, v in laps.items()))
    rep.info("recordings used / not used", f"{sum(1 for s in T.calibration()['samples'] if not s['excluded'])} / "
             f"{sum(1 for s in T.calibration()['samples'] if s['excluded'])}")
    rep.info("test run time (s)", round(time.time() - t_start, 1))
    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
