"""The classical idiom check of the flute and oboe (v5): short phrases in the style of Beethoven's Symphony No. 5,
I-II, written for this test (not the score), and what is measured on them.

    python music/instruments/woodwinds/woodwinds_idiom.py [flute oboe]     # prints the measurements

Phrases (sounding pitch; I: half note = 108, so an eighth is 0.139 s; II: eighth note = 92, 0.652 s):
  dolce     II-style cantabile line, p (vel 46), slurred, a swell on the last note          (oboe in A flat;
            flute: a violin melody of the I second subject in E flat, an octave up, as the flute doubles it)
  recit     I-style adagio recitative: a held note under a fermata (3 s, swell), then a slurred descent  (oboe)
  low       the flute's weak low register, p, slurred                                                     (flute)
  sf        Beethoven's sf inside a piano: quarter notes at vel 42, every fourth sf (vel 112, held 0.1 s - the
            recorded attacks need 60-100 ms to speak at f - then falling back towards p by 0.22 s)
  cresc     a slurred eighth-note run rising over the whole range, velocity 36 -> 118 (p -> ff)
  motto     ff: three staccato eighths and a long sf note (the motto's rhythm)

Piccolo and contrabassoon (v6): phrases in the style of the FINALE (IV: half note = 84, so a quarter is 0.357 s, an
eighth 0.179 s, a sixteenth 0.089 s; Presto: whole note = 112, a quarter 0.134 s), again written for this test:
  dolce     the p dolce bars of the coda: a slurred line of quarters and halves
  sf        sf inside p, as above
  cresc     piccolo: a slurred SIXTEENTH-note scale over two octaves, G5 -> G7, p -> ff (the exposed runs above the
            orchestra); contrabassoon: a slurred eighth-note line from C1 to G3, p -> ff
  motto     ff: three staccato eighths and a long note
  run       piccolo, ff, exposed: slurred sixteenth scales down and up between C6 and E7, then tongued sixteenths
  tutti     ff tutti writing: repeated staccato eighths, tongued quarters and halves (piccolo around G6-E7, the
            contrabassoon on C2 / G1 with an fp whole note and the low C1)
  presto    the coda's Presto: staccato quarters at 0.134 s, ff

Bass clarinet and English horn (v7): phrases in the roles the two have in a score, written for this test (quarter =
1.0 s in the slow solo, 0.5 s in the fast passage, so a sixteenth is 0.125 s):
  dolce     the slow solo, p, slurred: the English horn's singing middle register, the bass clarinet's chalumeau
  low       the low register, p, slurred (bass clarinet: down to the stretched Bb1)
  sf        sf inside p, as above
  cresc     a slurred eighth-note run over the whole range, p -> ff
  motto     ff: three staccato eighths and a long note
  run       the fast passage, f: slurred sixteenths down and up, then tongued sixteenths
  tutti     eight repeated staccato eighths, f

Measured per note: loudness (the loudest 100 ms of the note, K-weighted, LUFS-like), harmonic centroid (notes of
0.12 s and longer; between slurred neighbours compared as centroid / f0, so a leap does not count as a colour change), the click score at every slur junction and note-off, and isolated clicks over the whole phrase.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from scipy import signal  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import click_score, find_clicks  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from woodwinds_metrics import hcentroid  # noqa: E402
from woodwinds_timbre import _KW  # noqa: E402

E1 = 60.0 / (108 * 4)        # I: an eighth (half note = 108)
E2 = 60.0 / 92               # II: an eighth (eighth = 92)
Q4 = 60.0 / (84 * 2)         # IV: a quarter (half note = 84)
P4 = 60.0 / (112 * 4)        # IV, Presto: a quarter (whole note = 112)
GAP = 1.2                    # s of silence between the phrases
FINALE = ("piccolo", "contrabassoon")
SOLO = ("bass_clarinet", "english_horn")      # v7
S4 = 0.5                     # v7 phrases: a quarter in the fast passage (a sixteenth: 0.125 s)
# what a phrase is called in the audition's marks
NAMES = {"dolce": "slow solo", "low": "low register", "sf": "sf in p", "cresc": "p to ff run", "motto": "ff motto",
         "run": "fast passage", "tutti": "repeated staccato"}


def solo_phrases(iid: str) -> dict[str, list[NE]]:
    """The phrases of the bass clarinet and the English horn (module doc); sounding pitch."""
    t = 0.3
    ph: dict[str, list[NE]] = {}
    if iid == "english_horn":
        dolce = [(68, 1.5), (70, 0.5), (72, 2), (70, 1), (68, 1), (65, 1.5), (68, 0.5), (70, 2), (72, 1), (75, 1), (73, 2),
                 (72, 1), (70, 1), (68, 4)]
        low = [(52, 2), (55, 1), (57, 1), (59, 2), (57, 1), (55, 1), (54, 2), (52, 4)]
        sf_line = [64, 65, 67, 69, 71, 69, 67, 65, 64, 62, 64, 65]
        run = [52, 54, 56, 57, 59, 61, 63, 64, 66, 68, 69, 71, 73, 75, 76, 78, 80, 81]
        motto = (72, 67)
        down = [79, 77, 76, 74, 72, 71, 69, 67, 65, 64, 62]
        up = [64, 65, 67, 69, 71, 72, 74, 76, 77]
        tong = [72, 74, 76, 74, 72, 71, 69, 67]
        rep = 67
    else:
        dolce = [(50, 2), (53, 1), (55, 1), (57, 2), (55, 1), (53, 1), (52, 1.5), (50, 0.5), (48, 2), (50, 1), (53, 1), (50, 4)]
        low = [(38, 2), (41, 1), (43, 1), (45, 2), (43, 1), (41, 1), (40, 2), (38, 2), (36, 2), (34, 4)]
        sf_line = [45, 47, 48, 50, 52, 50, 48, 47, 45, 43, 45, 47]
        run = [38, 41, 43, 45, 48, 50, 53, 55, 57, 60, 62, 65, 67, 69, 72, 74, 77, 79]
        motto = (50, 45)
        down = [67, 65, 64, 62, 60, 58, 57, 55, 53, 52, 50]
        up = [52, 53, 55, 57, 58, 60, 62, 64, 65]
        tong = [60, 62, 64, 62, 60, 58, 57, 55]
        rep = 45
    ev, t = _line(t, dolce, S4, 46, swell_last=True)
    ph["dolce"] = ev
    t += GAP
    ev, t = _line(t, low, 0.4, 46, swell_last=True)
    ph["low"] = ev
    t += GAP
    ev = []
    for k, p in enumerate(sf_line):
        sf = k % 4 == 3
        ev.append(NE(p, t, S4 * 0.95, 112 if sf else 42, "sustain", expr=[[0, 1.0], [0.1, 1.0], [0.22, 0.45]] if sf else None))
        t += S4
    ph["sf"] = ev
    t += GAP
    ev = []
    for k, p in enumerate(run):
        ev.append(NE(p, t, 0.15, 36 + (118 - 36) * k / (len(run) - 1), "legato"))
        t += 0.15
    ph["cresc"] = ev
    t += GAP
    hi, lo = motto
    ev = [NE(hi, t + k * S4 / 2, S4 / 2 * 0.6, 115, "staccato") for k in range(3)]
    ev.append(NE(lo, t + 3 * S4 / 2, 4 * S4, 124, "sustain", expr=[[0, 1.0], [0.2, 0.88], [4 * S4, 0.85]]))
    ph["motto"] = ev
    t += 3 * S4 / 2 + 4 * S4 + GAP
    ev = []
    for p in down + up:
        ev.append(NE(p, t, S4 / 4, 100, "legato"))
        t += S4 / 4
    ev.append(NE(up[-1] + 2, t, S4, 100, "legato"))
    t += S4 + S4 / 2
    for p in tong:                                          # tongued sixteenths
        ev.append(NE(p, t, S4 / 4 * 0.6, 100, "staccato"))
        t += S4 / 4
    ph["run"] = ev
    t += GAP
    ph["tutti"] = [NE(rep, t + k * S4 / 2, S4 / 2 * 0.5, 104, "staccato") for k in range(8)]
    return ph



def _line(t, notes, unit, vel, art="legato", swell_last=False):
    out = []
    for k, (p, n) in enumerate(notes):
        expr = [[0, 0.85], [n * unit * 0.5, 1.0], [n * unit, 0.8]] if swell_last and k == len(notes) - 1 else None
        out.append(NE(p, t, n * unit, vel, art, expr=expr))
        t += n * unit
    return out, t


def finale_phrases(iid: str) -> dict[str, list[NE]]:
    """The finale-style phrases of the piccolo and the contrabassoon (module doc); sounding pitch."""
    t = 0.3
    ph: dict[str, list[NE]] = {}
    pic = iid == "piccolo"
    if pic:
        dolce = [(84, 2), (88, 1), (91, 1), (96, 2), (93, 1), (91, 1), (89, 2), (88, 1), (86, 1), (84, 4)]
        sf_line = [88, 89, 91, 93, 96, 93, 91, 89, 88, 86, 88, 89]
        run = [79, 81, 83, 84, 86, 88, 89, 91, 93, 95, 96, 98, 100, 101, 103]            # G major / C major scale
        cresc_unit = Q4 / 4
        motto = (96, 91)
    else:
        dolce = [(36, 2), (40, 1), (43, 1), (48, 2), (45, 1), (43, 1), (41, 2), (40, 1), (38, 1), (36, 4)]
        sf_line = [36, 38, 40, 41, 43, 41, 40, 38, 36, 35, 36, 38]
        run = [24, 26, 28, 29, 31, 33, 35, 36, 38, 40, 41, 43, 45, 47, 48, 50, 52, 53, 55]
        cresc_unit = Q4 / 2
        motto = (36, 31)
    ev, t = _line(t, dolce, Q4, 46, swell_last=True)
    ph["dolce"] = ev
    t += GAP
    ev = []
    for k, p in enumerate(sf_line):
        sf = k % 4 == 3
        ev.append(NE(p, t, Q4 * 0.95, 112 if sf else 42, "sustain", expr=[[0, 1.0], [0.1, 1.0], [0.22, 0.45]] if sf else None))
        t += Q4
    ph["sf"] = ev
    t += GAP
    ev = []
    for k, p in enumerate(run):
        ev.append(NE(p, t, cresc_unit, 36 + (118 - 36) * k / (len(run) - 1), "legato"))
        t += cresc_unit
    ph["cresc"] = ev
    t += GAP
    hi, lo = motto
    ev = [NE(hi, t + k * Q4 / 2, Q4 / 2 * 0.6, 115, "staccato") for k in range(3)]
    ev.append(NE(lo, t + 3 * Q4 / 2, 4 * Q4, 124, "sustain", expr=[[0, 1.0], [0.2, 0.88], [4 * Q4, 0.85]]))
    ph["motto"] = ev
    t += 3 * Q4 / 2 + 4 * Q4 + GAP
    if pic:
        down = [100, 98, 96, 95, 93, 91, 89, 88, 86, 84]
        up = [86, 88, 89, 91, 93, 95, 96, 98, 100]
        ev = []
        for p in down + up:
            ev.append(NE(p, t, Q4 / 4, 112, "legato"))
            t += Q4 / 4
        ev.append(NE(96, t, Q4, 112, "legato"))
        t += Q4 + Q4 / 2
        for p in [96, 98, 100, 98, 96, 95, 93, 91]:             # tongued sixteenths (the interpreter's short stroke)
            ev.append(NE(p, t, Q4 / 4 * 0.6, 108, "staccato"))
            t += Q4 / 4
        ph["run"] = ev
        t += GAP
        ev = [NE(91, t + k * Q4 / 2, Q4 / 2 * 0.5, 112, "staccato") for k in range(8)]
        t += 4 * Q4
        for p, n in [(96, 1), (96, 1), (100, 1), (100, 1), (103, 2), (100, 2)]:
            ev.append(NE(p, t, n * Q4 * 0.88, 116, "sustain"))
            t += n * Q4
        ph["tutti"] = ev
        t += GAP
        ev = [NE(p, t + k * P4, P4 * 0.5, 116, "staccato") for k, p in enumerate([96, 100, 103, 100, 96, 100, 103, 100, 96, 96, 96, 96])]
        ph["presto"] = ev
    else:
        ev = [NE(36, t + k * Q4 / 2, Q4 / 2 * 0.5, 112, "staccato") for k in range(8)]
        t += 4 * Q4
        for p, n in [(36, 1), (31, 1), (36, 1), (31, 1), (24, 2)]:
            ev.append(NE(p, t, n * Q4 * 0.88, 116, "sustain"))
            t += n * Q4
        ev.append(NE(31, t, 4 * Q4, 118, "sustain", expr=[[0, 1.0], [0.12, 1.0], [0.3, 0.42], [4 * Q4, 0.42]]))    # fp
        t += 4 * Q4
        ev.append(NE(24, t, 4 * Q4, 120, "sustain"))                                                                # the low C
        t += 4 * Q4
        ph["tutti"] = ev
        t += GAP
        ev = [NE(p, t + k * P4, P4 * 0.5, 116, "staccato") for k, p in enumerate([36, 43, 36, 43, 36, 31, 36, 31, 36, 36, 36, 36])]
        ph["presto"] = ev
    return ph


def phrases(iid: str) -> dict[str, list[NE]]:
    """{phrase name: events}; the phrases follow each other with GAP s of silence."""
    if iid in FINALE:
        return finale_phrases(iid)
    if iid in SOLO:
        return solo_phrases(iid)
    t = 0.3
    ph: dict[str, list[NE]] = {}
    if iid == "oboe":
        ev, t = _line(t, [(75, 1.5), (77, 0.5), (80, 1), (79, 0.5), (77, 0.5), (75, 1), (73, 0.5), (72, 0.5),
                          (70, 1), (72, 1), (68, 2)], E2, 46, swell_last=True)
        ph["dolce"] = ev
        t += GAP
        ev = [NE(79, t, 3.0, 50, "legato", expr=[[0, 0.85], [1.5, 1.0], [3.0, 0.8]])]
        t += 3.0
        e2, t = _line(t, [(77, 1), (75, 1), (74, 1), (72, 1), (71, 1), (72, 1), (74, 1), (67, 4)], 0.35, 50)
        ph["recit"] = ev + e2
        sf_line = [72, 74, 75, 77, 79, 77, 75, 74, 72, 71, 72, 74]
        run = [67, 68, 71, 72, 74, 75, 77, 79, 80, 83, 84, 86, 87, 89]
        motto = (79, 75)
    else:
        ev, t = _line(t, [(82, 2), (87, 2), (89, 2), (82, 2), (87, 2), (89, 2), (91, 2), (87, 2), (91, 2), (89, 2),
                          (87, 2), (86, 2), (87, 6)], E1, 48, swell_last=True)
        ph["dolce"] = ev
        t += GAP
        ev, t = _line(t, [(67, 2), (68, 1), (70, 1), (72, 2), (70, 1), (68, 1), (67, 3), (65, 1), (63, 2), (62, 2),
                          (60, 4)], 0.3, 46)
        ph["low"] = ev
        sf_line = [79, 81, 82, 84, 86, 84, 82, 81, 79, 77, 79, 81]
        run = [72, 74, 75, 77, 79, 80, 83, 84, 86, 87, 89, 91, 92, 95, 96]
        motto = (91, 87)
    t += GAP
    ev = []
    for k, p in enumerate(sf_line):
        sf = k % 4 == 3
        ev.append(NE(p, t, 2 * E1 * 0.95, 112 if sf else 42, "sustain",
                     expr=[[0, 1.0], [0.1, 1.0], [0.22, 0.45]] if sf else None))
        t += 2 * E1
    ph["sf"] = ev
    t += GAP
    ev = []
    for k, p in enumerate(run):
        ev.append(NE(p, t, E1, 36 + (118 - 36) * k / (len(run) - 1), "legato"))
        t += E1
    ph["cresc"] = ev
    t += GAP
    hi, lo = motto
    ev = [NE(hi, t + k * E1, E1 * 0.6, 115, "staccato") for k in range(3)]
    ev.append(NE(lo, t + 3 * E1, 8 * E1, 124, "sustain", expr=[[0, 1.0], [0.2, 0.88], [8 * E1, 0.85]]))
    ph["motto"] = ev
    return ph


def measure(inst, seed: int = 5) -> dict:
    """Render every phrase together (one performance) and measure it (module doc)."""
    ph = phrases(inst.id)
    ev = [e for v in ph.values() for e in v]
    y = inst.render(ev, seed=seed)
    kf = signal.sosfilt(_KW, np.asarray(y, dtype=np.float64), axis=0)

    pw = (kf ** 2).sum(axis=1)
    c = np.concatenate([[0.0], np.cumsum(pw)])

    starts = {round(x.end, 4) for v in ph.values() for x in v}

    def loud(e):
        """The note's loudest 100 ms (K-weighted, LUFS-like): an accent and a tongued attack count, a slow attack
        does not drag a note down. A slurred note is measured from 30 ms after the junction (not the crossfade
        with the previous note)."""
        slurred = e.articulation == "legato" and round(e.start, 4) in starts
        a, b = int((e.start + (0.03 if slurred else 0.0)) * SR), int(e.end * SR)
        w = min(int(0.1 * SR), b - a)
        s = np.arange(a, b - w + 1, int(0.01 * SR))
        return float(-0.691 + 10 * np.log10(((c[s + w] - c[s]) / w).max() + 1e-20))
    out: dict = {"phrases": {}}
    junction_clicks = []
    for name, notes in ph.items():
        L = [round(loud(e), 2) for e in notes]
        C = [round(hcentroid(y, e.pitch, e.start + 0.03, e.end - 0.01)) if e.duration >= 0.12 else None for e in notes]
        out["phrases"][name] = {"pitch": [e.pitch for e in notes], "velocity": [round(e.velocity) for e in notes],
                                "loudness": L, "centroid": C}
        for a, b in zip(notes[:-1], notes[1:]):
            if b.articulation == "legato" and abs(a.end - b.start) < 0.04:
                junction_clicks.append(click_score(y, b.start))
        junction_clicks.append(click_score(y, notes[-1].end))
    r = out["phrases"]
    cl = r["cresc"]["loudness"]
    out["cresc_rise_db"] = round(cl[-1] - cl[0], 2)
    # between the slurred notes (the first one is tongued: its recorded attack makes it louder than the steady
    # tone of the slurred notes after it)
    out["cresc_worst_step_db"] = round(float(np.min(np.diff(cl[1:]))), 2)
    out["cresc_worst_step2_db"] = round(float(np.min(np.array(cl[3:]) - np.array(cl[1:-2]))), 2)
    s = r["sf"]["loudness"]
    sf_idx = [k for k in range(len(s)) if k % 4 == 3]
    p_idx = [k for k in range(len(s)) if k % 4 != 3]
    out["sf_over_p_db"] = round(float(min(s[k] for k in sf_idx) - np.median([s[k] for k in p_idx])), 2)
    out["ff_over_p_db"] = round(float(r["motto"]["loudness"][-1] - np.median(r["dolce"]["loudness"])), 2)
    steps = []
    for name in r:
        notes = ph[name]
        for k in range(len(notes) - 1):
            ca, cb = r[name]["centroid"][k], r[name]["centroid"][k + 1]
            if ca and cb and notes[k + 1].articulation == "legato" and abs(notes[k].velocity - notes[k + 1].velocity) < 12:
                # brightness relative to the pitch (centroid / f0): a leap changes the centroid by itself
                steps.append(abs(np.log(cb / ca) - np.log(2.0) * (notes[k + 1].pitch - notes[k].pitch) / 12.0))
    out["legato_centroid_step_max"] = round(float(np.exp(max(steps))), 3) if steps else 1.0
    out["legato_centroid_step_median"] = round(float(np.exp(np.median(steps))), 3) if steps else 1.0
    out["junction_click_worst_db"] = round(float(max(junction_clicks)), 2)
    out["isolated_clicks"] = len(find_clicks(y))
    out["seconds"] = round(len(y) / SR, 1)
    if "run" in ph:      # the piccolo's exposed ff run: every sixteenth in tune and at one level
        from woodwinds_metrics import pitch_mean
        sl = [e for e in ph["run"] if e.articulation == "legato" and e.duration < 0.2]
        # frames: 21 ms for the piccolo's 89 ms notes at 1-3 kHz; v7's sixteenths of 125 ms: 43 ms, and 85 ms where
        # the run goes under 262 Hz (bass clarinet)
        nfr = 1024 if inst.id not in SOLO else (2048 if min(e.pitch for e in sl) >= 60 else 4096)
        cents = [pitch_mean(y, e.pitch, e.start + 0.02, e.end - 0.004, force_nfr=nfr) for e in sl]
        out["run_pitch_worst_cents"] = round(float(np.max(np.abs(cents))), 2)
        ls = [loud(e) for e in sl[1:]]
        out["run_level_spread_db"] = round(float(max(ls) - min(ls)), 2)
        st = [loud(e) for e in ph["run"] if e.articulation == "staccato"]
        out["run_tongued_level_spread_db"] = round(float(max(st) - min(st)), 2)
    if "tutti" in ph:    # repeated ff staccato eighths: how alike consecutive notes are, and their level spread
        rp = [e for e in ph["tutti"] if e.articulation == "staccato"]
        m = y.mean(axis=1).astype(np.float64)
        segs = [m[int(e.start * SR): int(e.start * SR) + int(0.12 * SR)] for e in rp]
        sims = []
        for a, b in zip(segs[:-1], segs[1:]):
            best = 0.0
            for lag in range(-480, 481, 2):
                u, v = (a[lag:], b[:len(b) - lag]) if lag >= 0 else (a[:lag], b[-lag:])
                best = max(best, float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-12)))
            sims.append(best)
        out["tutti_repeat_similarity_max"] = round(float(max(sims)), 3)
        ls = [loud(e) for e in rp]
        out["tutti_repeat_level_spread_db"] = round(float(max(ls) - min(ls)), 2)
    if "presto" in ph:
        ls = [loud(e) for e in ph["presto"]]
        out["presto_level_spread_db"] = round(float(max(ls) - min(ls)), 2)
        out["presto_over_p_db"] = round(float(np.median(ls) - np.median(r["dolce"]["loudness"])), 2)
    return out


def short_run(inst, seed: int = 5) -> dict:
    """How a run of short notes lands at p, f and ff (v7): eight staccato sixteenths (0.125 s apart) up and down a
    scale in the middle of the range at velocity 45 / 96 / 120, and a held note of the same velocity after each run.
    Per dynamic: the notes' loudness (loudest 100 ms, K-weighted) as median and spread, how far the run sits OVER
    the held note (its loudest 100 ms from 0.3 s on), when the first note is within 3 dB of its peak after its start
    (5 ms RMS), and the harmonic centroid of the run relative to its fundamentals."""
    lo, hi = inst.ranges["staccato"]
    base = int(round((lo + hi) / 2)) - 4
    ps = [base + k for k in (0, 2, 3, 5, 7, 5, 3, 2)]
    out = {}
    for name, vel in (("p", 45), ("f", 96), ("ff", 120)):
        ev = [NE(q, 0.3 + k * S4 / 4, S4 / 4 * 0.6, vel, "staccato") for k, q in enumerate(ps)]
        held = NE(ps[4], 0.3 + 8 * S4 / 4 + 0.6, 1.5, vel, "sustain")
        y = inst.render(ev + [held], seed=seed)
        kf = signal.sosfilt(_KW, np.asarray(y, dtype=np.float64), axis=0)
        c = np.concatenate([[0.0], np.cumsum((kf ** 2).sum(axis=1))])
        w = int(0.1 * SR)

        def loud(a, b):
            s_ = np.arange(int(a * SR), int(b * SR) - w + 1, int(0.01 * SR))
            return float(-0.691 + 10 * np.log10(((c[s_ + w] - c[s_]) / w).max() + 1e-20))
        L = [loud(e.start, e.start + S4 / 4) for e in ev]
        m = y.mean(axis=1).astype(np.float64)
        e5 = 10 * np.log10(np.convolve(m ** 2, np.ones(240) / 240, "same") + 1e-18)
        # when the FIRST note is within 3 dB of its peak (the later ones start inside the one before)
        seg = e5[int(ev[0].start * SR): int((ev[0].start + S4 / 4) * SR)]
        spoken = float(np.argmax(seg > seg.max() - 3.0) / SR)
        cen = float(np.median([hcentroid(y, e.pitch, e.start, e.start + S4 / 4) / (440.0 * 2 ** ((e.pitch - 69) / 12)) for e in ev]))
        out[name] = {"velocity": vel, "level_median": round(float(np.median(L)), 2), "level_spread_db": round(max(L) - min(L), 2),
                     "over_held_note_db": round(float(np.median(L)) - loud(held.start + 0.3, held.end), 2),
                     "first_note_spoken_ms": round(1000 * spoken),
                     "centroid_per_f0": round(cen, 2)}
    return out


if __name__ == "__main__":
    from core.registry import create
    import json
    for iid in sys.argv[1:] or ["flute", "oboe", "piccolo", "contrabassoon", "bass_clarinet", "english_horn"]:
        m = measure(create(iid))
        print(iid, json.dumps({k: v for k, v in m.items() if k != "phrases"}))
        for name, d in m["phrases"].items():
            print(f"  {name:6s} L {d['loudness']}")
            print(f"  {'':6s} C {d['centroid']}")
        if iid in SOLO:
            print("  short run:", json.dumps(short_run(create(iid))))
