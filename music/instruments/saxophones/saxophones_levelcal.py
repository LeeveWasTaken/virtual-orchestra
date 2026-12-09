"""Measures what the colour model leaves over, in level and (staccato) in pitch, and writes level_calibration.json.

    python music/instruments/saxophones/saxophones_levelcal.py [id ...]      (the later three: about 5 min, 2 processes)

saxophones_timbre predicts the loudness of a take filtered to a colour from its harmonics alone. What it cannot know
(the breath between the harmonics, the attack, harmonics it may not boost) is measured here: every take, at every
pitch it can be asked to play, at every grid point of the colour axis, is rendered alone at velocity 96 with that
colour forced (params `_take`, `_s`) and without vibrato; the difference between the reference and its
momentary-max loudness (the CONTRACT's measure) is stored per take, pitch and grid point (`takes`), and the engine
adds it. Sustains: a 2 s note against -20 LUFS. Staccatos: one 0.25 s note against -20 LUFS + STAC_REL (a single
short note fills a 400 ms meter only in part; STAC_REL is set so that a RUN of staccato notes reads what a held note
reads at the same velocity, README).

`tune`: the mean pitch, in cents, of a staccato note (the same renders) and of a tongued sustain of 0.105 s. The
library was recorded in a room, from far: while a note is still settling its partials do not move together (the
fundamental alone of a staccato is up to 13 cents from the tone as a whole, calibration.json `cents_f1`), so the
pitch a short note is heard at depends on which partials the colour leaves it. The engine plays every staccato that
much the other way, and the first tenth of a second of every tongued sustain (fading out by 160 ms).

The saxophones added after the tenor have three more tables, measured before the levels, in this order (each is
measured with nothing of an earlier table in it, so a second run writes the same file):
`bright` (bright_cal)   a staccato take's harmonic centroid as rendered over what calibration.json's harmonics give
`scoop`  (scoop_cal)    what is left of the tongue's pitch scoop in a held take once prepared (measure_scoop)
`att`    (steady_cal)   `takes` is measured on the HELD level (the median of the 400 ms loudness 0.7-1.7 s into the
                        note, against the reference less ATT_BUMP), and `att` is the gain on a tongued attack that
                        leaves its momentary maximum ATT_BUMP over that: a note slurred into, which has no attack,
                        then reads what a tongued one reads

Run it for the ids concerned after anything that changes a take's level or colour (calibration.json,
saxophones_timbre, the engine's gains); the test suite checks that the stored tables still fit (`level table is
current`, `attack table is current`). Do not run it for tenor_sax and saxello unless their renders are meant to
change: their entries are the ones of their first commit.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

OUT = _HERE / "level_calibration.json"
STAC_REL = -3.0           # dB: one isolated staccato note on the 400 ms meter against a held note
SHORT = 0.105             # s: the tongued note whose pitch is measured (a sixteenth at 143 quarter notes a minute)
ATT_BUMP = 0.3            # dB: what a tongued attack may add to the momentary maximum of a held note
IDS = ["tenor_sax", "saxello", "alto_sax", "baritone_sax", "soprano_sax"]
STYLE = {"sustain": "nv", "staccato": "stac", "subtone": "sub"}      # an articulation's takes in calibration.json
HELD = ("nv", "sub")      # the styles of held takes (saxophones_engine.HELD)
SCOOP_N, SCOOP_PASSES = 21, 3       # the attack's pitch contour: 0 .. 0.2 s every 10 ms, measured this many times
PARTS = ("takes", "tune", "bright", "att", "scoop")       # the tables of level_calibration.json, one take per line


def arts_of(inst) -> list[str]:
    """The articulations of an instrument that have takes of their own."""
    return ["sustain", "staccato"] + sorted(inst.sets)


def measure(job) -> tuple[str, str, str, dict, dict, dict]:
    iid, art = job
    from core.analysis import loudness_curve, lufs_momentary_max
    from core.events import NoteEvent
    from core.registry import create
    from saxophones_metrics import pitch_mean
    from saxophones_timbre import GRID, J_HI, J_LO
    inst = create(iid)
    takes = inst.takes_stac if art == "staccato" else inst.set_of(art)[0]
    for t in takes:
        t.resid, t.tune, t.att = {}, {}, {}
    by_rel = {t.rel: t for t in takes}
    short = art == "staccato"
    held = inst.steady_cal and not short          # level by the held tone, the attack's bump on its own
    dur, target = (0.25, inst.ref_lufs + STAC_REL) if short else (2.0, inst.ref_lufs)
    table, tune, att = {}, {}, {}
    for rel, pitches in sorted(inst.served(art).items()):
        row, trow, arow = {}, {}, {}
        for p in sorted(pitches):
            vals, cents, bumps = [], [], []
            for j in range(J_LO, J_HI + 1):
                ev = [NoteEvent(p, 0.0, dur, 96, art, params={"_take": rel, "_s": j * GRID, "vib": 0.0})]
                y = inst.render(ev, seed=1)
                if held:
                    def read(y):
                        tl, lk = loudness_curve(y, 0.4, 0.05)
                        return float(np.median(lk[(tl >= 0.7) & (tl <= 1.7)])), float(lk.max())
                    steady, top = read(y)
                    vals.append(round(target - ATT_BUMP - steady, 2))
                    a = min(0.0, ATT_BUMP - (top - steady))
                    for _ in range(3):          # the gain on the attack that leaves the bump at ATT_BUMP
                        if a > -0.15:
                            break
                        by_rel[rel].att = {p: np.full(J_HI - J_LO + 1, a)}
                        steady, top = read(inst.render(ev, seed=1))
                        if abs(top - steady - ATT_BUMP) < 0.1:
                            break
                        a = float(np.clip(a + ATT_BUMP - (top - steady), -12.0, 0.0))
                    by_rel[rel].att = {}
                    bumps.append(round(a if a <= -0.15 else 0.0, 2))
                else:
                    vals.append(round(target - float(lufs_momentary_max(y)), 2))
                if short:
                    cents.append(round(pitch_mean(y, p, 0.0, dur), 1))
                else:           # a tongued note of a tenth of a second: the pitch of the attack alone
                    ys = inst.render([NoteEvent(p, 0.0, SHORT, 96, art, params={"_take": rel, "_s": j * GRID, "vib": 0.0})],
                                     seed=1)
                    cents.append(round(pitch_mean(ys, p, 0.0, SHORT - 0.01), 1))
            row[str(p)] = vals
            if cents:
                trow[str(p)] = cents
            if bumps:
                arow[str(p)] = bumps
        table[rel] = row
        if trow:
            tune[rel] = trow
        if arow:
            att[rel] = arow
    return iid, art, inst.source, table, tune, att


def measure_bright(iid: str) -> tuple[str, str, dict, dict]:
    """A take's harmonic centroid as rendered (unfiltered: at the colour where the model leaves the take alone)
    over what its harmonics in calibration.json give; the model's centroid is multiplied by this.
    Staccatos (the first tenth of a second): a short note is brighter at its attack than over its body, by a
    factor that differs from take to take (the baritone's: 1.0 to 1.7), and the engine plays the attack.
    Sustains (bright_held; 0.3-1.3 s of a held note): what is played of a take is not always the second its
    harmonics were measured on (a take that swells in is entered late), and a neighbour's take borrowed as a
    second take has to land on the key's colour as it sounds. Returns (id, source, staccatos, sustains)."""
    from core.events import NoteEvent
    from core.registry import create
    from saxophones_metrics import hcentroid
    from saxophones_timbre import GRID, J_HI, J_LO, Colour
    inst = create(iid)
    jobs = [("staccato", inst.takes_stac, 0.25, (0.015, 0.115))]
    if inst.bright_held:
        jobs.append(("sustain", inst.takes_sus, 1.5, (0.3, 1.3)))
    out = []
    for art, takes, dur, win in jobs:
        old = inst.colour_stac if art == "staccato" else inst.colour_sus
        col = Colour(takes, old.amp, old.pivot, old.width)      # nothing of an earlier table in this measurement:
        if art == "staccato":                                   # a second run gives the same
            inst.colour_stac = col
        else:
            inst.colour_sus = col
        for t in takes:
            t.resid, t.tune, t.att, t.pfix = {}, {}, {}, np.zeros(0)
        table = {}
        for t in takes:
            p = int(np.clip(t.key, *inst.ranges[art]))
            s = float(np.clip(col.place(t, p), J_LO * GRID, J_HI * GRID))
            y = inst.render([NoteEvent(p, 0.0, dur, 96, art, params={"_take": t.rel, "_s": s, "vib": 0.0})], seed=1)
            table[t.rel] = round(hcentroid(y, p, *win) / col.centroid(t, p, s - col.place(t, p)), 3)
        out.append(table)
    return iid, inst.source, out[0], out[1] if len(out) > 1 else {}


def measure_scoop(iid: str) -> tuple[str, str, dict]:
    """The pitch of a held take's first 0.2 s as PREPARED (calibration.json's curve taken out, the baritone's
    dispersion in), against its tone 0.3-0.55 s in, on the curve's 10 ms grid: what is left of the tongue's scoop.
    The baritone's soft attacks rise from up to three semitones below within 50 ms; a curve of 10 ms steps, read
    off the raw recording, leaves 20-40 cents of that in the first 60 ms, and a tongued note of 0.2 s then reads
    up to 17 cents flat. Measured, taken out, measured again (SCOOP_PASSES times): `scoop`, added to the curve."""
    from core.events import NoteEvent
    from core.registry import create
    from saxophones_metrics import pitch_track
    from saxophones_timbre import GRID, J_HI, J_LO
    inst = create(iid)
    grid = np.arange(SCOOP_N) * 0.01
    taper = np.clip((grid[-1] - grid) / 0.06, 0.0, 1.0)
    taper = taper * taper * (3.0 - 2.0 * taper)                 # the fix joins the curve by 0.2 s
    out = {}
    for art in ["sustain"] + sorted(inst.sets):
        takes, col, _ = inst.set_of(art)
        for t in takes:
            t.resid, t.tune, t.att, t.pfix = {}, {}, {}, np.zeros(0)
        for t in takes:
            p = int(np.clip(t.key, *inst.ranges[art]))
            s = float(np.clip(round(col.place(t, p) / GRID), J_LO, J_HI)) * GRID          # the take as it is
            fix = np.zeros(SCOOP_N)
            for _ in range(SCOOP_PASSES):
                t.pfix = fix
                for cache in (inst._audio, inst._loop, inst._tracks, inst._curves):       # the take is prepared anew
                    cache.clear()
                y = inst.render([NoteEvent(p, 0.0, 0.6, 96, art, params={"_take": t.rel, "_s": s, "vib": 0.0})], seed=1)
                tt, c = pitch_track(y, p, 0.0, 0.55)
                late = (tt >= 0.3) & (tt <= 0.55)
                if late.sum() < 5:
                    break
                u = grid + t.t20 - t.start                      # when the note reaches each point of the grid
                dev = np.array([c[np.abs(tt - x) <= 0.0075].mean() if (np.abs(tt - x) <= 0.0075).any() else np.nan
                                for x in u]) - float(c[late].mean())
                ok = np.isfinite(dev)
                if ok.sum() < 3:
                    break
                dev = np.interp(grid, grid[ok], dev[ok]) * taper
                fix = np.clip(fix + np.clip(dev, -80.0, 80.0), -160.0, 160.0)
            t.pfix = np.zeros(0)
            out[t.rel] = [round(float(v), 1) for v in fix]
    return iid, inst.source, out


def main(ids) -> int:
    t0 = time.time()
    from core.registry import create
    from saxophones_calib import CAL, dump
    cal = json.loads(CAL.read_text(encoding="utf-8"))["samples"]
    doc = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for part in PARTS:
        doc.setdefault(part, {})
    first =[i for i in ids if create(i).bright_cal]
    if first:               # the staccato brightness first: the places, and so the levels, depend on it
        with ProcessPoolExecutor(max_workers=2) as ex:
            for iid, source, table, held in ex.map(measure_bright, first):
                doc["bright"] = {k: v for k, v in doc["bright"].items()
                                 if k in cal and not (cal[k]["inst"] == source and cal[k]["style"] in ("stac", "nv"))}
                for what, tb in (("staccato", table), ("sustain", held)):
                    doc["bright"].update(tb)
                    if tb:
                        v = np.array(list(tb.values()))
                        print(f"{iid} {what}: centroid as rendered over the model's, median x{np.median(v):.2f}, "
                              f"5..95 % x{np.percentile(v, 5):.2f} .. x{np.percentile(v, 95):.2f}, extremes "
                              f"x{v.min():.2f} .. x{v.max():.2f}", flush=True)
        doc["bright"] = dict(sorted(doc["bright"].items()))
        OUT.write_text(dump(doc, *PARTS), encoding="utf-8", newline="\n")
    second = [i for i in ids if create(i).scoop_cal]
    if second:              # then the attack's pitch contour: the level and the pitch of a short note depend on it
        with ProcessPoolExecutor(max_workers=2) as ex:
            for iid, source, table in ex.map(measure_scoop, second):
                doc["scoop"] = {k: v for k, v in doc["scoop"].items()
                                if k in cal and not (cal[k]["inst"] == source and cal[k]["style"] in HELD)}
                doc["scoop"].update(table)
                v = np.array(list(table.values()))
                print(f"{iid}: attack pitch left in the prepared takes, {len(table)} takes, cents in their first 60 ms "
                      f"(mean per take): median {np.median(v[:, :7].mean(axis=1)):+.1f}, extremes "
                      f"{v[:, :7].mean(axis=1).min():+.1f} .. {v[:, :7].mean(axis=1).max():+.1f}; "
                      f"largest single value {np.abs(v).max():.0f}", flush=True)
        doc["scoop"] = dict(sorted(doc["scoop"].items()))
        OUT.write_text(dump(doc, *PARTS), encoding="utf-8", newline="\n")
    jobs = [(i, a) for i in ids for a in arts_of(create(i))]
    with ProcessPoolExecutor(max_workers=2) as ex:          # contract: at most 2 processes
        for iid, art, source, table, tune, att in ex.map(measure, jobs):
            # this instrument's takes of this style are replaced as a whole (and takes no longer measured go)
            def old(k):
                return k not in cal or (cal[k]["inst"] == source and cal[k]["style"] == STYLE[art])
            for part, new in (("takes", table), ("tune", tune), ("att", att)):
                doc[part] = {k: v for k, v in doc[part].items() if not old(k)}
                doc[part].update(new)
            if att:
                b = np.array([x for row in att.values() for vals in row.values() for x in vals])
                print(f"{iid} {art}: attack gain, takes x pitches x colours that need one {np.mean(b < 0) * 100:.0f} %, "
                      f"median of those {np.median(b[b < 0]) if (b < 0).any() else 0.0:+.1f} dB, largest {b.min():+.1f} dB")
            c = np.array([x for row in tune.values() for vals in row.values() for x in vals])
            what = "pitch of a staccato" if art == "staccato" else f"pitch of a tongued {SHORT} s note"
            print(f"{iid} {art}: {what} as rendered, |cents| median {np.median(np.abs(c)):.1f}, "
                  f"95 % {np.percentile(np.abs(c), 95):.1f}, max {np.abs(c).max():.1f}")
            v = np.array([x for row in table.values() for vals in row.values() for x in vals])
            print(f"{iid} {art}: {len(table)} takes, {len(v)} numbers, residual median {np.median(v):+.2f} dB, "
                  f"5..95 % {np.percentile(v, 5):+.2f} .. {np.percentile(v, 95):+.2f}, extremes {v.min():+.2f} .. {v.max():+.2f}",
                  flush=True)
    doc["measure"] = "reference - momentary-max LUFS of the take alone at velocity 96, per pitch and grid point of s"
    doc["stac_rel_db"] = STAC_REL
    doc["takes"] = dict(sorted(doc["takes"].items()))
    doc["tune"] = dict(sorted(doc["tune"].items()))
    doc["att"] = dict(sorted(doc["att"].items()))
    doc["att_measure"] = (f"gain (dB) on a tongued attack that leaves its momentary maximum {ATT_BUMP} dB over the held "
                          "level (sustains of the instruments whose `takes` are measured on the held level)")
    doc["tune_measure"] = ("mean pitch (cents) of the take alone, per pitch and grid point of s: a staccato note, "
                           f"or the first {SHORT} s of a tongued sustain")
    doc["bright_measure"] = ("harmonic centroid of the unfiltered take as rendered / as calibration.json gives it "
                             "(staccatos: their first tenth of a second; sustains of instruments with bright_held: "
                             "0.3-1.3 s of a held note)")
    doc["scoop_measure"] = ("cents every 10 ms from a held take's onset: its pitch as prepared against its tone 0.3-0.55 s "
                            "in, added to calibration.json's pcurve (instruments with scoop_cal)")
    OUT.write_text(dump(doc, *PARTS), encoding="utf-8", newline="\n")
    print(f"written {OUT.name} in {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or IDS))
