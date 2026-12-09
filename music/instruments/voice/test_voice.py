"""Tests for the sung voices: four solo singers from VocalSet, the legato voice with its recorded slurs, and the
chamber choir. For each id core.testkit.standard_battery, then what a voice needs checked:

  solo voices   pitch of every semitone on every vowel, with vibrato and straight (2 s notes) and of short notes
                (0.15, 0.3 and 0.6 s); how far the nearest recorded note is; velocity to loudness and colour across
                the hand-over from the piano to the forte takes; an 8 s note on its loop; slurs through the range;
                that the vowels are different sounds and the straight tone is straight; repeated notes
  voice_legato  every sustain (2 s and 12 s), the short notes, a sample of the recorded slurs (`--full`: all 347):
                pitch before and after, where the glide sits, clicks, the dip; slurs that were not recorded
  chamber_choir each part's unison: pitch, beating, width; how many sing each note; parts, a divided part (its notes
                share the part's power), headroom at velocity 127 over voicings and seeds
  every id      the velocity table of music/tools/dynamic_tables.py: loudness rises with every step, to 127

    python music/instruments/voice/test_voice.py                 (all, about 2 min, 2 processes)
    python music/instruments/voice/test_voice.py voice_tenor     (one or several ids)
    python music/instruments/voice/test_voice.py --full          (every recorded slur of voice_legato: 3 min more)

Writes test_results.json (when all ids are run) and exits 1 on any failure.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import (find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db,  # noqa: E402
                           true_peak_db)
from core.events import NoteEvent as NE  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402
from voice_metrics import glide, junction, level, level_range, pitch, thirds, upper_db  # noqa: E402

SOLO = ["voice_soprano", "voice_mezzo", "voice_tenor", "voice_bass"]
IDS = SOLO + ["voice_legato", "chamber_choir"]
VOWELS = "aeiou"
VELS = [20, 36, 50, 64, 70, 74, 80, 96, 108, 127]          # dense around 72, where the layers hand over


def worst(rep, name, rows, limit, unit="cents", info=""):
    """rows: [(value, label)]. One check on the worst, with how many there were."""
    v = max(rows, key=lambda r: abs(r[0]))
    over = sum(1 for r in rows if abs(r[0]) > limit)
    rep.check(f"{name}: worst of {len(rows)}", round(float(v[0]), 2), over == 0, f"|x|<={limit} {unit}",
              f"{v[1]}{'; ' + str(over) + ' over' if over else ''}{'; ' + info if info else ''}")


# ============================================================================================ every id
TABLE_VELS = [20, 36, 50, 64, 78, 92, 108, 127]            # music/tools/dynamic_tables.py


def velocity_table(rep: Report, inst) -> None:
    """The velocity -> loudness table the performance engine reads (music/tools/dynamic_tables.py: one dry note of
    2 s, momentary-max LUFS, three registers, eight velocities), with a stricter rule than the tool's: loudness
    RISES with every step, to the top. (The tool calls a table monotonic while no step falls by more than 0.5 dB;
    the choir once gained nothing from velocity 92 to 108 and lost 0.6 dB from 108 to 127, and no row here saw
    it: its top was held down for the headroom of eight notes at ff.)"""
    iid = inst.id
    art = next(a for a in ("sustain", "aah") if a in inst.ranges)
    lo, hi = inst.ranges[art]
    rows = {}
    for p in sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)}):
        rows[p] = [lufs_momentary_max(inst.render([NE(p, 0.0, 2.0, v, art)], seed=1)) for v in TABLE_VELS]
    steps = np.array([np.diff(r) for r in rows.values()])
    k = int(np.argmin(steps.min(axis=0)))
    rep.check(f"{iid} velocity table ({art}, {' '.join(midi_to_name(p) for p in rows)}): smallest step",
              round(float(steps.min()), 2), steps.min() >= 0.5, ">= 0.5 dB",
              f"from velocity {TABLE_VELS[k]} to {TABLE_VELS[k + 1]}; " + " / ".join(" ".join(f"{x:.1f}" for x in r) for r in rows.values()))
    top = steps[:, -2:]
    rep.check(f"{iid} velocity table: 92 -> 108 and 108 -> 127 (ff is louder than f, fff louder than ff)",
              f"{top[:, 0].min():.2f} / {top[:, 1].min():.2f}", top.min() >= 0.5, ">= 0.5 dB each")
    span = [r[-1] - r[0] for r in rows.values()]
    rep.check(f"{iid} velocity table: velocity 20 -> 127", round(float(min(span)), 1), min(span) >= 15.0, ">= 15 dB",
              f"{min(span):.1f} to {max(span):.1f} dB over the three registers")


# ============================================================================================ solo voices
def solo_checks(rep: Report, inst) -> None:
    iid = inst.id
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    slo, shi = (int(v) for v in inst.straight_range)
    mid = int(round((lo + hi) / 2))

    # 1. pitch of every semitone on every vowel, both tones, 2 s (its mean from 120 ms on: CONTRACT 5) -----------
    for tone, (a, b) in (("vibrato", (lo, hi)), ("straight", (slo, shi))):
        rows, sds, shifts, ctx, loops = [], [], [], [], 0
        for p in range(a, b + 1):
            for v in VOWELS:
                y = inst.render([NE(p, 0.0, 2.0, 96, "sustain", params={"vowel": v, "tone": tone})], seed=1)
                m = pitch(y, p, 0.12, 2.0)
                r = inst.last_report[0]
                rows.append((m["cents"], f"{midi_to_name(p)} {v} ({r['take']}, {r['ctx']}, shift {r['shift']:+.0f})"))
                sds.append(m["sd"])
                shifts.append(abs(r["shift"]))
                ctx.append(r["ctx"])
                loops += r["looped"]
        worst(rep, f"{iid} pitch, {tone}, 2 s, every semitone and vowel", rows, 5.0)
        rep.info(f"{iid} {tone}: pitch sd within a note, median (cents)", round(float(np.median(sds)), 1),
                 "the vibrato as recorded" if tone == "vibrato" else "what is left of it in the straight tone")
        n = len(shifts)
        rep.info(f"{iid} {tone}: notes on a take of the same pitch / 1 / 2 semitones away (%)",
                 "/".join(str(round(100 * sum(1 for s in shifts if s == k) / n)) for k in (0, 1, 2)),
                 f"from long tones {ctx.count('long')}, arpeggio notes {ctx.count('arp')}, scale notes {ctx.count('scale')}; "
                 f"{loops} of {n} use their loop within 2 s")
        rep.check(f"{iid} {tone}: no note farther than 2 semitones from a recording", max(shifts), max(shifts) <= 2.0,
                  "<= 2 semitones")
    for tone in ("vibrato", "straight"):
        tab = inst.shift_table(tone)
        far = [(p, v) for p, row in tab.items() for v, d in row.items() if d is None or d > 2]
        rep.check(f"{iid} {tone}: every semitone of the range has every vowel within 2 semitones", len(far), not far, "0",
                  str(far[:4]))

    # 2. short notes: each on ITS mean (a note cut from a vibrato would sit where the cut found it) --------------
    for L in (0.15, 0.3, 0.6):
        rows = []
        for p in range(lo, hi + 1, 2):
            for v in ("a", "o", "i"):
                ev = [NE(p, 0.1 + k * (L + 0.25), L, 90, "sustain", params={"vowel": v}) for k in range(3)]
                y = inst.render(ev, seed=p)
                for k in range(3):
                    t0 = 0.1 + k * (L + 0.25)
                    m = pitch(y, p, t0 + (0.12 if L >= 0.35 else 0.02), t0 + L)
                    rows.append((m["cents"], f"{midi_to_name(p)} {v} note {k + 1} ({inst.last_report[k]['take']})"))
        worst(rep, f"{iid} pitch, notes of {L} s (three takes each)", rows, 6.0 if L < 0.2 else 5.0)
    rows = []
    for p in range(lo, hi + 1, 2):
        ev = [NE(p, 0.1 + k * 0.4, 0.2, 96, "staccato") for k in range(3)]
        y = inst.render(ev, seed=p)
        for k in range(3):
            m = pitch(y, p, 0.1 + k * 0.4 + 0.02, 0.1 + k * 0.4 + 0.18)
            rows.append((m["cents"], f"{midi_to_name(p)} note {k + 1}"))
    worst(rep, f"{iid} pitch, staccato", rows, 6.0)

    # 3. velocity: louder at every step, the forte takes brighter, no jump where the layers hand over ----------
    for p in sorted({int(round(lo + f * (hi - lo))) for f in (0.2, 0.5, 0.8)}):
        lv, up, lay = [], [], []
        for v in VELS:
            y = inst.render([NE(p, 0.0, 1.5, v, "sustain")], seed=3)
            lv.append(level(y, 0.2, 1.5))
            up.append(upper_db(y, 0.2, 1.5))
            lay.append(inst.last_report[0]["layer"])
        name = midi_to_name(p)
        k = VELS.index(70)
        steps = np.delete(np.diff(lv), k)                 # the step across the hand-over has its own row
        rep.check(f"{iid} {name}: louder with every velocity step", round(float(steps.min()), 2), steps.min() > 0.2,
                  "> 0.2 dB", " ".join(f"{x:.1f}" for x in lv))
        rep.check(f"{iid} {name}: step across the hand-over (velocity 70 -> 74)", round(float(lv[k + 1] - lv[k]), 2),
                  -0.8 < lv[k + 1] - lv[k] < 2.5, "-0.8 .. 2.5 dB",
                  f"layers {lay[k]} -> {lay[k + 1]}: two recordings, each levelled to +-1 dB; the gain alone is 0.6 dB")
        s7 = [lv[VELS.index(v)] for v in (20, 36, 50, 64, 80, 96, 108, 127)]
        rep.check(f"{iid} {name}: louder over every 14 velocities or more", round(float(np.diff(s7).min()), 2), np.diff(s7).min() > 0.3, "> 0.3 dB")
        rep.check(f"{iid} {name}: range velocity 20 -> 127", round(float(lv[-1] - lv[0]), 2), lv[-1] - lv[0] >= 15.0,
                  ">= 15 dB")
        rep.check(f"{iid} {name}: brighter when loud (above 2 kHz, velocity 36 -> 108)",
                  round(float(up[VELS.index(108)] - up[VELS.index(36)]), 2), up[VELS.index(108)] - up[VELS.index(36)] >= 1.5,
                  ">= 1.5 dB", f"layers {lay[VELS.index(36)]} -> {lay[VELS.index(108)]}; " + " ".join(f"{x:.1f}" for x in up))
        rep.info(f"{iid} {name}: colour step across the hand-over (above 2 kHz, dB)", round(float(up[k + 1] - up[k]), 2),
                 "the tilt leads one layer's colour into the other's")
    # a crescendo on one note (expression): level follows, no click, no jump
    y = inst.render([NE(mid, 0.2, 5.0, 127, "sustain", expr=[[0.0, 0.15], [4.5, 1.0], [5.0, 1.0]])], seed=3)
    tt, lk = loudness_curve(y, 0.4, 0.1)
    seg = lk[(tt > 0.6) & (tt < 5.0)]
    rep.check(f"{iid} crescendo on one note: rise", round(float(seg[-1] - seg[0]), 2), seg[-1] - seg[0] >= 12.0, ">= 12 dB")
    rep.check(f"{iid} crescendo on one note: largest fall on the way", round(float(np.max(-np.diff(seg))), 2),
              np.max(-np.diff(seg)) < 1.5, "< 1.5 dB per 100 ms", "the vibrato and the loop move the level a little")
    rep.check(f"{iid} crescendo on one note: clicks", len(find_clicks(y)), not find_clicks(y), "0")

    # 4. a long note on its loop: no click, no pumping, on pitch ----------------------------------------------
    rows, rng_, clicks = [], [], 0
    for p in sorted({lo, lo + 4, mid - 3, mid, mid + 4, hi - 3, hi}):
        for tone in ("vibrato", "straight"):
            if tone == "straight" and not (slo <= p <= shi):
                continue
            y = inst.render([NE(p, 0.0, 8.0, 90, "sustain", params={"tone": tone})], seed=2)
            clicks += len(find_clicks(y))
            rng_.append((level_range(y, 0.5, 8.0), f"{midi_to_name(p)} {tone} ({inst.last_report[0]['take']})"))
            rows.append((pitch(y, p, 0.12, 8.0)["cents"], f"{midi_to_name(p)} {tone}"))
    rep.check(f"{iid} 8 s notes: clicks", clicks, clicks == 0, "0")
    worst(rep, f"{iid} 8 s notes: pitch", rows, 5.0)
    v = max(rng_, key=lambda r: r[0])
    rep.check(f"{iid} 8 s notes: loudness of 400 ms windows, highest less lowest", round(float(v[0]), 2), v[0] < 6.0,
              "< 6 dB", v[1] + "; a long tone swells and fades by itself, a loop must not pump")

    # 5. slurs through the range: no click, no hole, the new note on pitch ---------------------------------------
    ps, p = [], lo
    while p + 4 <= hi:
        ps += [p, p + 4, p + 2]
        p += 3
    ps += list(range(min(p, hi), lo - 1, -5))
    step = 0.6
    ev = [NE(q, 0.2 + k * step, step, 88, "legato") for k, q in enumerate(ps)]
    y = inst.render(ev, seed=5)
    J = [junction(y, 0.2 + k * step, 0.25, 0.3) for k in range(1, len(ps))]
    rep.check(f"{iid} slurs: worst click score at {len(J)} junctions", round(max(j["click"] for j in J), 2),
              max(j["click"] for j in J) < 12.0, "< 12 dB")
    dips = np.array([j["dip"] for j in J])
    rep.check(f"{iid} slurs: level under the quieter note at the junction, median / worst",
              f"{np.median(dips):.1f} / {dips.max():.1f}", np.median(dips) < 4.0 and dips.max() < 9.0, "median < 4, worst < 9 dB",
              "a vibrato's own swing is in this number")
    rows = [(pitch(y, q, 0.2 + k * step + 0.12, 0.2 + (k + 1) * step)["cents"], f"{midi_to_name(q)} (note {k + 1})")
            for k, q in enumerate(ps)]
    worst(rep, f"{iid} slurs: pitch of the notes of the line (from 120 ms after each slur to the next)", rows, 8.0,
          info="0.6 s notes; the first 80 ms of each are the glide")
    g = [glide(y, ps[k - 1], ps[k], 0.2 + k * step) for k in range(1, len(ps)) if abs(ps[k] - ps[k - 1]) >= 2]
    rep.info(f"{iid} slurs: the pitch is halfway (ms after the note's start, median) / 10-90 % takes (ms)",
             f"{1000 * np.nanmedian([x['mid'] for x in g]):.0f} / {1000 * np.nanmedian([x['t10_90'] for x in g]):.0f}")
    rep.check(f"{iid} slurs: a slurred note has no new onset (takes start in their core)",
              sum(1 for r in inst.last_report[1:] if r["real_onset"]), all(not r["real_onset"] for r in inst.last_report[1:]), "0")

    # 6. the vowels are five sounds, each the one it says ----------------------------------------------------
    for p in sorted({mid - 4, mid + 3}):
        S = {v: thirds(inst.render([NE(p, 0.0, 1.5, 90, "sustain", params={"vowel": v})], seed=1), 0.2, 1.5) for v in VOWELS}
        d = [float(np.sqrt(np.mean((S[a] - S[b]) ** 2))) for i, a in enumerate(VOWELS) for b in VOWELS[i + 1:]]
        rep.check(f"{iid} {midi_to_name(p)}: nearest two vowels (third-octave spectra, rms)", round(min(d), 2), min(d) > 2.5,
                  "> 2.5 dB", f"median of the ten pairs {np.median(d):.1f} dB")

    # 7. straight is straight, vibrato is vibrato --------------------------------------------------------------
    sv, ss = [], []
    for p in range(max(lo, slo), min(hi, shi) + 1, 3):
        for v in ("a", "e", "u"):
            sv.append(pitch(inst.render([NE(p, 0.0, 2.5, 90, "sustain", params={"vowel": v})], seed=1), p, 0.5, 2.4))
            ss.append(pitch(inst.render([NE(p, 0.0, 2.5, 90, "sustain", params={"vowel": v, "tone": "straight"})], seed=1), p, 0.5, 2.4))
    rep.check(f"{iid} straight tone: vibrato left in it, median / worst (cents)",
              f"{np.median([m['vib_cents'] for m in ss]):.1f} / {max(m['vib_cents'] for m in ss):.1f}",
              np.median([m["vib_cents"] for m in ss]) < 12.0, "median < 12 cents")
    rep.info(f"{iid} vibrato as recorded on held notes: width median (cents) / rate (Hz)",
             f"{np.median([m['vib_cents'] for m in sv]):.0f} / {np.median([m['vib_hz'] for m in sv]):.1f}",
             f"range {min(m['vib_cents'] for m in sv):.0f} .. {max(m['vib_cents'] for m in sv):.0f} cents")
    rep.check(f"{iid} the default tone has more vibrato than the straight one",
              round(float(np.median([m["sd"] for m in sv]) / max(1e-6, np.median([m["sd"] for m in ss]))), 2),
              np.median([m["sd"] for m in sv]) > 1.5 * np.median([m["sd"] for m in ss]), "pitch sd > 1.5 x")

    # 8. a note sung twice is two recordings where there are two -------------------------------------------------
    same, n = 0, 0
    for p in range(lo, hi + 1, 3):
        y = inst.render([NE(p, 0.1 + k * 0.7, 0.5, 90, "sustain") for k in range(2)], seed=p)
        n += 1
        same += inst.last_report[0]["take"] == inst.last_report[1]["take"]
    rep.info(f"{iid} a note repeated at once: the same recording again (of {n} notes)", same,
             "where a pitch and vowel has one take of the fitting length")

    # 9. params and playability -----------------------------------------------------------------------------
    for bad in ({"vowel": "x"}, {"tone": "straight", "_p": hi}):
        p = bad.pop("_p", mid)
        if "tone" in bad and slo <= p <= shi:
            continue
        try:
            inst.render([NE(p, 0.0, 0.5, 90, "sustain", params=bad)])
            ok = False
        except PlayabilityError:
            ok = True
        rep.check(f"{iid} rejected: {bad} at {midi_to_name(p)}", ok, ok, "PlayabilityError")
    a = create(iid).render([NE(mid, 0.0, 0.6, 90, "legato"), NE(mid + 2, 0.6, 0.6, 90, "legato")], seed=7)
    b = create(iid).render([NE(mid, 0.0, 0.6, 90, "legato"), NE(mid + 2, 0.6, 0.6, 90, "legato")], seed=7)
    rep.check(f"{iid} two instances, same seed: identical samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    rep.check(f"{iid} both channels alike (mono recordings)", bool(np.array_equal(a[:, 0], a[:, 1])), bool(np.array_equal(a[:, 0], a[:, 1])))
    # speed: a minute of busy singing
    rng = np.random.default_rng(5)
    ev, t, p = [], 0.0, mid
    while t < 60.0:
        if rng.integers(0, 3) == 0:
            ev.append(NE(p, t, 2.4, 80, "sustain", expr=[[0, 0.5], [1.2, 1.0], [2.4, 0.6]]))
            t += 2.5
        else:
            for _ in range(8):
                p = int(np.clip(p + rng.integers(-3, 4), lo, hi))
                ev.append(NE(p, t, 0.3, 60 + int(rng.integers(0, 50)), "legato"))
                t += 0.3
    t0 = time.time()
    y = inst.render(ev, seed=5)
    dt = time.time() - t0
    rep.check(f"{iid} a minute of singing ({len(ev)} notes): clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    rep.info(f"{iid} a minute of singing: render time (s)", round(dt, 1))


# ============================================================================================ the legato voice
def legato_checks(rep: Report, inst, full: bool) -> None:
    import voice_legato as vl
    iid = inst.id
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    rows2, rows12, sds, rng_, clicks, lv = [], [], [], [], 0, []
    for p in range(lo, hi + 1):
        y = inst.render([NE(p, 0.0, 2.0, 96, "sustain")], seed=1)
        m = pitch(y, p, 0.12, 2.0)
        rows2.append((m["cents"], midi_to_name(p)))
        sds.append(m["sd"])
        lv.append(lufs_momentary_max(y))
        y = inst.render([NE(p, 0.0, 12.0, 96, "sustain")], seed=1)
        rows12.append((pitch(y, p, 0.12, 12.0)["cents"], midi_to_name(p)))
        clicks += len(find_clicks(y))
        rng_.append((level_range(y, 0.5, 12.0), midi_to_name(p)))
    worst(rep, f"{iid} pitch of every sustain, 2 s", rows2, 5.0)
    worst(rep, f"{iid} pitch of every sustain, 12 s (on its loop)", rows12, 3.0)
    rep.info(f"{iid} pitch sd within a held note, median / worst (cents)", f"{np.median(sds):.1f} / {max(sds):.1f}",
             "as recorded 10 to 26, and a wander of 14 to 79: the slow part is read out")
    rep.check(f"{iid} 12 s notes: clicks", clicks, clicks == 0, "0")
    v = max(rng_, key=lambda r: r[0])
    rep.check(f"{iid} 12 s notes: loudness of 400 ms windows, highest less lowest", round(float(v[0]), 2), v[0] < 6.0,
              "< 6 dB", v[1] + "; the recordings swell and fade by themselves")
    rep.check(f"{iid} loudness of the 21 notes at velocity 96, spread", round(float(max(lv) - min(lv)), 2),
              max(lv) - min(lv) < 3.0, "< 3 dB")
    # stereo: recorded in stereo, kept
    y = inst.render([NE(48, 0.0, 2.0, 96, "sustain")], seed=1)
    c = float(np.corrcoef(y[int(0.3 * SR):int(1.8 * SR), 0], y[int(0.3 * SR):int(1.8 * SR), 1])[0, 1])
    rep.info(f"{iid} correlation of the two channels (C3)", round(c, 3), "a stereo recording of one singer")
    # velocity
    lvv, up = [], []
    for vel in VELS:
        y = inst.render([NE(50, 0.0, 1.5, vel, "sustain")], seed=3)
        lvv.append(level(y, 0.2, 1.5))
        up.append(upper_db(y, 0.2, 1.5))
    rep.check(f"{iid} louder with every velocity step", round(float(np.diff(lvv).min()), 2), np.diff(lvv).min() > 0.2, "> 0.2 dB",
              " ".join(f"{x:.1f}" for x in lvv))
    rep.info(f"{iid} above 2 kHz, velocity 36 -> 108 (dB)", round(float(up[VELS.index(108)] - up[VELS.index(36)]), 2),
             "one recorded dynamic: the colour is a tilt of +-3 dB, not another recording")
    # short notes
    rows, lvs = [], []
    for p in range(lo, hi + 1):
        ev = [NE(p, 0.1 + 0.45 * k, 0.2, 96, "staccato") for k in range(4)]
        y = inst.render(ev, seed=p)
        for k in range(4):
            m = pitch(y, p, 0.1 + 0.45 * k + 0.03, 0.1 + 0.45 * k + 0.2)
            rows.append((m["cents"], f"{midi_to_name(p)} take {k + 1}"))
        lvs.append(lufs_momentary_max(y))
    worst(rep, f"{iid} pitch of the short notes (four takes of every note)", rows, 8.0,
          info="as recorded up to 156 cents off, and bending")
    rep.check(f"{iid} short notes: loudness spread over the range", round(float(max(lvs) - min(lvs)), 2), max(lvs) - min(lvs) < 4.0, "< 4 dB")
    # the recorded slurs
    pairs = sorted(vl.pairs())
    if not full:
        pairs = pairs[::6]
    old, new, dips, bumps, clk, mids, t1090 = [], [], [], [], [], [], []
    for (a, b) in pairs:
        y = inst.render([NE(a, 0.0, 1.0, 96, "sustain"), NE(b, 1.0, 1.2, 96, "legato")], seed=1)
        assert inst.last_report[1]["kind"] == "recorded"
        old.append((pitch(y, a, 0.3, 0.8)["cents"], f"{midi_to_name(a)} -> {midi_to_name(b)}"))
        new.append((pitch(y, b, 1.35, 2.1)["cents"], f"{midi_to_name(a)} -> {midi_to_name(b)}"))
        j = junction(y, 1.0, 0.4, 0.5)
        dips.append(j["dip"])
        bumps.append(j["bump"])
        clk.append(j["click"])
        g = glide(y, a, b, 1.0)
        mids.append(g["mid"])
        t1090.append(g["t10_90"])
    n = len(pairs)
    worst(rep, f"{iid} recorded slurs ({n} of {len(vl.pairs())}): the old note's pitch", old, 5.0)
    worst(rep, f"{iid} recorded slurs: the new note's pitch (from 350 ms on)", new, 5.0, info="as recorded -58 .. +38 cents")
    rep.check(f"{iid} recorded slurs: worst click score", round(max(clk), 2), max(clk) < 12.0, "< 12 dB")
    rep.check(f"{iid} recorded slurs: level under the quieter note, median / worst", f"{np.median(dips):.1f} / {max(dips):.1f}",
              np.median(dips) < 4.0 and max(dips) < 9.0, "median < 4, worst < 9 dB", "in the recordings: median 0 to 1.4, worst 7.1")
    rep.check(f"{iid} recorded slurs: level over the louder note, worst", round(max(bumps), 2), max(bumps) < 3.0, "< 3 dB")
    rep.check(f"{iid} recorded slurs: the glide's middle after the note's start, median (ms)", round(1000 * float(np.nanmedian(mids)), 1),
              0.0 <= np.nanmedian(mids) <= 0.07, "0 .. 70 ms", f"range {1000 * np.nanmin(mids):.0f} .. {1000 * np.nanmax(mids):.0f}; in the files 118 .. 273 ms after their start")
    rep.info(f"{iid} recorded slurs: 10-90 % of the glide, median (ms)", round(1000 * float(np.nanmedian(t1090)), 0))
    # slurs nobody recorded: more than an octave, and the same note again
    for a, b, kind in ((40, 55, "crossfade"), (56, 41, "crossfade"), (50, 50, "same note")):
        y = inst.render([NE(a, 0.0, 1.0, 96, "sustain"), NE(b, 1.0, 1.0, 96, "legato")], seed=1)
        j = junction(y, 1.0, 0.4, 0.4)
        ok = inst.last_report[1]["kind"] == kind and j["click"] < 12.0 and j["dip"] < 9.0
        rep.check(f"{iid} unrecorded slur {midi_to_name(a)} -> {midi_to_name(b)} ({kind}): click / dip", f"{j['click']:.1f} / {j['dip']:.1f}", ok,
                  "< 12 dB / < 9 dB")
    # a line of slurs, short notes (the next slur begins before the last has settled)
    ps = [50, 52, 53, 55, 57, 55, 53, 52, 50, 48, 45, 50, 57, 53, 50]
    for step in (0.5, 0.25):
        y = inst.render([NE(q, 0.2 + k * step, step, 90, "legato") for k, q in enumerate(ps)], seed=1)
        kinds = [r["kind"] for r in inst.last_report[1:]]
        rep.check(f"{iid} a line of slurs, {step} s notes: clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0", f"{kinds.count('recorded')} of {len(kinds)} slurs recorded")
        # a slurred note arrives about 0.13 s after its start and leaves about 0.1 s before the next: the singer's
        # own glides. What is between is the note.
        rows = [(pitch(y, q, 0.2 + k * step + (0.2 if step > 0.3 else 0.12), 0.2 + (k + 1) * step - (0.14 if step > 0.3 else 0.08))["cents"],
                 f"{midi_to_name(q)} (note {k + 1})") for k, q in enumerate(ps)]
        if step > 0.3:
            worst(rep, f"{iid} a line of slurs, {step} s notes: pitch of each note between its two glides", rows, 8.0)
        else:
            rep.info(f"{iid} a line of slurs, {step} s notes: pitch between the glides (50 ms), median / worst |cents|",
                     f"{np.nanmedian(np.abs([r[0] for r in rows])):.1f} / {np.nanmax(np.abs([r[0] for r in rows])):.1f}",
                     "at this speed a note is hardly more than its two glides, as it is for the singer")
    try:
        inst.render([NE(50, 0.0, 0.5, 90, "sustain", params={"vowel": "o"})])
        ok = False
    except PlayabilityError:
        ok = True
    rep.check(f"{iid} rejected: a vowel that was not recorded", ok, ok, "PlayabilityError")
    a = create(iid).render([NE(50, 0.0, 0.6, 90, "sustain"), NE(53, 0.6, 0.6, 90, "legato")], seed=7)
    b = create(iid).render([NE(50, 0.0, 0.6, 90, "sustain"), NE(53, 0.6, 0.6, 90, "legato")], seed=7)
    rep.check(f"{iid} two instances, same seed: identical samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))


# ============================================================================================ the chamber choir
def choir_checks(rep: Report, inst) -> None:
    import voice_choir as vc
    iid = inst.id
    for part in vc.PARTS:
        lo, hi = inst.part_ranges[part]
        counts = {p: min(len(vc.singers_at(part, p, v)) for v in VOWELS) for p in range(lo, hi + 1)}
        rep.info(f"{iid} part {part} {midi_to_name(lo)}..{midi_to_name(hi)}: singers on a note, fewest / most",
                 f"{min(counts.values())} / {max(counts.values())}", f"of {len(vc.members(part))}: {' '.join(vc.members(part))}")
        rep.check(f"{iid} part {part}: at least two singers on every note and vowel", min(counts.values()), min(counts.values()) >= 2, ">= 2")
        rows, beats, corr, sds, lv = [], [], [], [], []
        for p in range(lo, hi + 1, 2):
            for art in ("aah", "ooh"):
                y = inst.render([NE(p, 0.0, 2.5, 96, art, params={"part": part})], seed=1)
                m = measure_f0(y, midi_to_hz(p), t0=0.2, t1=2.5, method="yin")
                rows.append((m["cents"], f"{midi_to_name(p)} {art} ({len(inst.last_report)} singers)"))
                sds.append(m["std_cents"])
                tt, lk = loudness_curve(y, 0.05, 0.01)
                beats.append(float(np.std(lk[(tt > 0.5) & (tt < 2.4)])))
                corr.append(float(np.corrcoef(y[int(0.5 * SR):int(2.4 * SR), 0], y[int(0.5 * SR):int(2.4 * SR), 1])[0, 1]))
                lv.append(lufs_momentary_max(y))
        worst(rep, f"{iid} part {part}: pitch of the unison (YIN mean), aah and ooh", rows, 5.0,
              info="every singer is on pitch to a cent and then put off by about 6: the mean of the sum is a weighted one")
        rep.info(f"{iid} part {part}: pitch sd of the unison, median (cents)", round(float(np.median(sds)), 1))
        rep.check(f"{iid} part {part}: the unison beats (loudness sd over 50 ms windows), median", round(float(np.median(beats)), 2),
                  0.4 < np.median(beats) < 3.5, "0.4 .. 3.5 dB", "one voice alone: 0.2 to 0.6; the synthesised choir: 1.5 to 4.3")
        rep.info(f"{iid} part {part}: correlation of the two channels, median", round(float(np.median(corr)), 2))
        rep.check(f"{iid} part {part}: loudness spread over the part's range", round(float(max(lv) - min(lv)), 2), max(lv) - min(lv) < 6.0, "< 6 dB")
    # the choir is as loud as one voice whoever sings: a part of 7 against a part of 3
    a = lufs_momentary_max(inst.render([NE(67, 0.0, 2.0, 96, "aah", params={"part": "S"})], seed=1))
    b = lufs_momentary_max(inst.render([NE(67, 0.0, 2.0, 96, "aah", params={"part": "A"})], seed=1))
    rep.check(f"{iid} seven sopranos against three altos on G4", round(float(a - b), 2), abs(a - b) < 2.5, "|d| < 2.5 dB")
    # parts: chosen by pitch, given by param, refused out of range
    y = inst.render([NE(p, 0.0, 1.0, 90, "aah") for p in (48, 55, 64, 72)], seed=1)
    got = sorted({r["part"] for r in inst.last_report})
    rep.check(f"{iid} a chord C3 G3 E4 C5 without parts: all four sing", "".join(got), got == ["A", "B", "S", "T"], "ABST")
    y = inst.render([NE(60, 0.0, 1.0, 90, "aah", params={"part": "T"})], seed=1)
    rep.check(f"{iid} params.part is obeyed", inst.last_report[0]["part"], all(r["part"] == "T" for r in inst.last_report), "T")
    try:
        inst.render([NE(80, 0.0, 1.0, 90, "aah", params={"part": "B"})])
        ok = False
    except PlayabilityError:
        ok = True
    rep.check(f"{iid} rejected: G#5 for the basses", ok, ok, "PlayabilityError")
    # a divided part shares its singers
    y = inst.render([NE(64, 0.0, 1.5, 90, "aah", params={"part": "S"}), NE(67, 0.0, 1.5, 90, "aah", params={"part": "S"})], seed=1)
    per = {}
    for r in inst.last_report:
        per.setdefault(r["line"], set()).add(r["singer"])
    rep.check(f"{iid} a divided part: singers per line, none in both", "/".join(str(len(v)) for v in per.values()),
              len(per) == 2 and not (per[0] & per[1]), "two lines, disjoint")
    # a slurred phrase stays with one part and has no hole
    ev = [NE(q, 0.2 + 0.6 * k, 0.6, 88, "legato") for k, q in enumerate((62, 65, 69, 67, 65, 62))]
    y = inst.render(ev, seed=1)
    rep.check(f"{iid} a slurred phrase: one part", "".join(sorted({r["part"] for r in inst.last_report})),
              len({r["part"] for r in inst.last_report}) == 1, "one")
    J = [junction(y, 0.2 + 0.6 * k, 0.25, 0.3) for k in range(1, 6)]
    rep.check(f"{iid} a slurred phrase: worst click score / deepest dip", f"{max(j['click'] for j in J):.1f} / {max(j['dip'] for j in J):.1f}",
              max(j["click"] for j in J) < 12.0 and max(j["dip"] for j in J) < 8.0, "< 12 dB / < 8 dB",
              "the unison's own beating is in the dip (its lowest 50 ms in half a second)")
    # the notes a part sings at once share the part's power: a divided part is as loud as the part alone, and
    # the whole choir is as loud with eight notes as with four (twenty singers either way)
    one = lufs_momentary_max(inst.render([NE(67, 0.0, 2.0, 96, "aah", params={"part": "S"})], seed=1))
    two = lufs_momentary_max(inst.render([NE(64, 0.0, 2.0, 96, "aah", params={"part": "S"}),
                                          NE(67, 0.0, 2.0, 96, "aah", params={"part": "S"})], seed=1))
    rep.check(f"{iid} the sopranos divided (E4 and G4) against the sopranos on G4", round(float(two - one), 2), abs(two - one) < 2.0,
              "|d| < 2 dB", "each of the two notes has 3 dB less")
    four = lufs_momentary_max(inst.render([NE(p, 0.0, 2.5, 127, "aah") for p in (48, 55, 64, 72)], seed=4))
    ch = [NE(p, 0.0, 2.5, 127, "aah") for p in (48, 55, 60, 64, 67, 72, 76, 79)]
    y = inst.render(ch, seed=4)
    rep.check(f"{iid} eight notes at velocity 127 against four", round(float(lufs_momentary_max(y) - four), 2),
              abs(lufs_momentary_max(y) - four) < 1.5, "|d| < 1.5 dB", f"{lufs_momentary_max(y):.1f} and {four:.1f} LUFS")
    # headroom at velocity 127 (CONTRACT 5), over voicings and seeds: the loudest the choir can be
    pk = {}
    for name, ps in (("eight notes", (48, 55, 60, 64, 67, 72, 76, 79)), ("eight notes, close", (55, 58, 62, 65, 67, 70, 74, 77)),
                     ("six notes", (48, 55, 60, 64, 69, 76)), ("four parts", (48, 55, 64, 72)), ("four parts, high", (55, 62, 69, 77))):
        for seed in (0, 1, 2):
            z = inst.render([NE(p, 0.0, 2.5, 127, "aah") for p in ps], seed=seed)
            pk[(name, seed)] = (peak_db(z), true_peak_db(z))
    wk = max(pk, key=lambda q: pk[q][0])
    rep.check(f"{iid} velocity 127, five chords and three seeds: highest peak", round(pk[wk][0], 2), pk[wk][0] < -1.0, "< -1 dBFS",
              f"{wk[0]}, seed {wk[1]}; true peak {max(v[1] for v in pk.values()):.2f} dBTP; lowest {min(v[0] for v in pk.values()):.2f}")
    rep.check(f"{iid} eight notes at velocity 127: peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS", f"true peak {true_peak_db(y):.2f}")
    c = float(np.corrcoef(y[int(0.5 * SR):int(2.4 * SR), 0], y[int(0.5 * SR):int(2.4 * SR), 1])[0, 1])
    rep.check(f"{iid} eight notes: correlation of the two channels", round(c, 2), c < 0.8, "< 0.8", "the synthesised choir: 0.31")
    mono = y.mean(axis=1)
    loss = 10 * np.log10(np.mean(mono ** 2) / np.mean((y[:, 0] ** 2 + y[:, 1] ** 2) / 2))
    rep.check(f"{iid} eight notes: what a mono sum loses", round(float(loss), 2), loss > -3.0, "> -3 dB")
    S = {v: thirds(inst.render([NE(p, 0.0, 1.5, 90, "sustain", params={"vowel": v}) for p in (50, 57, 65, 69)], seed=1), 0.3, 1.5) for v in VOWELS}
    d = [float(np.sqrt(np.mean((S[a] - S[b]) ** 2))) for i, a in enumerate(VOWELS) for b in VOWELS[i + 1:]]
    rep.check(f"{iid} a chord on five vowels: nearest two (third-octave spectra, rms)", round(min(d), 2), min(d) > 2.0, "> 2 dB",
              f"median of the ten pairs {np.median(d):.1f} dB")
    # three seeds: the unison's mean pitch moves with who leans where
    ws = []
    for seed in (1, 2, 3):
        w = 0.0
        for part in vc.PARTS:
            lo, hi = inst.part_ranges[part]
            for p in range(lo, hi + 1, 4):
                y = inst.render([NE(p, 0.0, 2.5, 96, "aah", params={"part": part})], seed=seed)
                w = max(w, abs(measure_f0(y, midi_to_hz(p), t0=0.2, t1=2.5, method="yin")["cents"]))
        ws.append(round(w, 1))
    rep.info(f"{iid} unison pitch, worst note with seeds 1, 2, 3 (cents)", "/".join(str(w) for w in ws))
    a = create(iid).render(ch[:4], seed=7)
    b = create(iid).render(ch[:4], seed=7)
    rep.check(f"{iid} two instances, same seed: identical samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    t0 = time.time()
    ev = []
    for bar in range(12):
        for k, p in enumerate((48 + (bar % 3), 55, 62 + (bar % 2), 67, 71, 74)):
            ev.append(NE(p, bar * 2.5, 2.4, 70 + 5 * (bar % 4), "aah" if bar % 2 else "ooh"))
    y = inst.render(ev, seed=5)
    rep.check(f"{iid} 30 s of six-part chords: clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    rep.info(f"{iid} 30 s of six-part chords: render time (s)", round(time.time() - t0, 1))


# ============================================================================================ main
def run_id(args) -> tuple[str, list]:
    iid, full = args
    rep = Report(iid)
    inst = create(iid)
    if iid == "chamber_choir":
        standard_battery(rep, inst, pitched=["aah", "ooh", "sustain", "legato"], sustained=["aah", "ooh", "sustain", "legato"],
                         reference_art="aah", pitch_method="yin")
        velocity_table(rep, inst)
        choir_checks(rep, inst)
    else:
        standard_battery(rep, inst, pitched=["sustain", "legato", "staccato"], sustained=["sustain", "legato"],
                         pitch_method="yin")
        velocity_table(rep, inst)
        if iid == "voice_legato":
            legato_checks(rep, inst, full)
        else:
            solo_checks(rep, inst)
    for r in rep.rows:
        if not r["check"].startswith(iid):
            r["check"] = f"{iid} {r['check']}"
    return iid, rep.rows


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    full = "--full" in sys.argv
    ids = args or IDS
    for i in ids:
        if i not in IDS:
            raise SystemExit(f"unknown id {i} (have {IDS})")
    rep = Report("voice")
    if len(ids) > 1:
        from multiprocessing import Pool
        with Pool(2) as pool:
            done = dict(pool.imap_unordered(run_id, [(i, full) for i in ids]))
    else:
        done = dict([run_id((ids[0], full))])
    for i in ids:
        rep.rows += done[i]
    rep.finish(HERE / "test_results.json" if set(ids) == set(IDS) else None)


if __name__ == "__main__":
    main()
