"""Checks for the one-player ids (the engine in trumpets_voice.py), written once for every id and mute.

    voice_checks(rep, make, tag, lo, hi, ...) -> measurements (dict, for the README's tables)

`rep` is a core.testkit.Report; every row is prefixed with `[tag]`. `make(**options)` builds the instrument. The
contract battery runs first; then pitch, loudness against velocity at EVERY semitone, timbre, attacks, runs of
short notes, slurs, vibrato, long notes, swells, repeated notes, polyphony and speed.
"""
from __future__ import annotations

import time
from dataclasses import replace

import numpy as np
from scipy import signal

from core import SR
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db,
                           pitch_track_yin, spectral_centroid, true_peak_db)
from core.events import NoteEvent as N
from core.instrument import PlayabilityError
from core.testkit import standard_battery
from core.theory import midi_to_hz, midi_to_name

VELS = [16, 28, 40, 52, 64, 76, 88, 96, 104, 112, 120, 127]
RUN_GATE = 0.88                 # as music/perform/response.py: a note sounds this share of its slot
RUN_SECONDS = 1.7
RUN_LENGTHS = [0.10, 0.14, 0.20, 0.28]
RUN_STAC = [0.14, 0.28]
RUN_VELS = {"p": 50, "f": 96, "ff": 120}


class Prefixed:
    """A Report that prefixes every row (standard_battery only calls check and info)."""

    def __init__(self, rep, tag: str):
        self.rep, self.tag = rep, tag

    def check(self, name, value, ok, limit="", info=""):
        return self.rep.check(f"[{self.tag}] {name}", value, ok, limit, info)

    def info(self, name, value, note=""):
        self.rep.info(f"[{self.tag}] {name}", value, note)


def mono(y):
    return np.asarray(y, dtype=np.float64).mean(axis=1)


def env_db(y, win=0.010):
    """Level every ms (RMS of `win` s starting there), dB."""
    m = mono(y)
    w = int(win * SR)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    s = np.arange(0, max(1, len(m) - w), SR // 1000)
    return 10 * np.log10((c[s + w] - c[s]) / w + 1e-20)


def reach_ms(y, below: float, held=(0.4, 0.9)) -> float:
    """ms from the start of the buffer until the level first comes within `below` dB of the held level (the
    median over `held` seconds), counted to the middle of the 10 ms window."""
    e = env_db(y)
    st = float(np.median(e[int(held[0] * 1000):int(held[1] * 1000)]))
    return float(np.argmax(e > st - below)) + 5.0


def band_share(y, lo, hi):
    f, p = signal.welch(np.asarray(y, dtype=np.float64), SR, nperseg=8192, axis=0)
    p = p.mean(axis=1)
    return float(10 * np.log10(p[(f >= lo) & (f < hi)].sum() / p.sum() + 1e-12))


def body(y, a=0.3, b=0.85):
    return y[int(a * SR):int(b * SR)]


def run_loudness(inst, pitch, vel, length, art, params) -> float:
    step = length / RUN_GATE
    n = max(2, int(np.ceil(RUN_SECONDS / step)))
    ev = [N(pitch, 0.1 + i * step, length, vel, art, params=dict(params)) for i in range(n)]
    return float(lufs_momentary_max(inst.render(ev, seed=1)))


def voice_checks(rep, make, tag: str, lo: int, hi: int, *, params: dict | None = None, options: dict | None = None,
                 desks: int = 1, open_ref=None, colour_bands: list | None = None, firm_ms: float = 40.0,
                 jump_oct: float = 0.45, hf_split: float = 2000.0, vib_rate: float = 5.3, like_max: float = 0.97) -> dict:
    """colour_bands: [(f_lo, f_hi, min_db, max_db)] limits for (this id's band share) - (open_ref's band share), in
    dB, checked at five pitches and two dynamics (the mute's colour). open_ref: the open instrument."""
    P = Prefixed(rep, tag)
    params = dict(params or {})
    inst = make(**(options or {}))
    meas: dict = {"tag": tag, "range": [lo, hi]}

    def note(p, t, dur, vel, art="sustain", **kw):
        return N(p, t, dur, vel, art, params=dict(params), **kw)

    # ---------------------------------------------------------------- 1 the contract battery
    standard_battery(P, inst, pitched=["sustain", "legato", "marcato", "staccato"], sustained=["sustain", "legato"],
                     reference_art="sustain")

    # ---------------------------------------------------------------- 2, 3 every semitone at twelve velocities:
    #   loudness of a held note and of a staccato; pitch at velocity 40 / 96 / 120; colour at 64 and 112
    pitches = list(range(lo, hi + 1))
    tab = np.zeros((len(pitches), len(VELS)))
    stab = np.zeros((len(pitches), len(VELS)))
    worst = 0.0
    colour = {64: ([], []), 112: ([], [])}
    for i, p in enumerate(pitches):
        for j, v in enumerate(VELS):
            y = inst.render([note(p, 0.0, 0.9, v)], seed=2)
            tab[i, j] = lufs_momentary_max(y)
            if v in (40, 96, 120):
                c = measure_f0(y, midi_to_hz(p), t0=0.12, t1=0.9)["cents"]
                worst = c if abs(c) > abs(worst) else worst
            if v in colour:
                colour[v][0].append(spectral_centroid(body(y)))
                colour[v][1].append(band_share(body(y), hf_split, 24000.0))
            stab[i, j] = float(loudness_curve(inst.render([note(p, 0.0, 0.25, v, "staccato")], seed=2), 0.1, 0.005)[1].max())
    P.check("pitch, every semitone at velocity 40 / 96 / 120: worst", round(worst, 2), abs(worst) <= 5.0, "|c|<=5")
    for name, t in (("sustain", tab), ("staccato", stab)):
        steps = np.diff(t, axis=1)
        i, j = np.unravel_index(int(np.argmin(steps)), steps.shape)
        P.check(f"loudness rises with velocity at every semitone, {name}: smallest step", round(float(steps.min()), 2),
                steps.min() >= 0.3, ">= +0.3 dB", f"{midi_to_name(pitches[i])} velocity {VELS[j]} -> {VELS[j + 1]}; "
                f"{len(pitches)} semitones x {len(VELS)} velocities")
        col96 = t[:, VELS.index(96)]
        P.check(f"velocity 96 at every semitone, {name}: lowest", round(float(col96.min()), 2),
                col96.min() >= (-21.0 if name == "sustain" else -21.5), "within 1 dB of -20 LUFS" if name == "sustain" else
                "loudest 100 ms of one note: -21.5..-15.5 (a RUN of them is levelled to -20)", f"highest {col96.max():.2f}, median {np.median(col96):.2f}")
        P.check(f"velocity 96 at every semitone, {name}: highest", round(float(col96.max()), 2),
                col96.max() <= (-19.0 if name == "sustain" else -15.5), "")
        spread = t.max(axis=0) - t.min(axis=0)
        P.check(f"spread over the range at each velocity, {name}: largest", round(float(spread.max()), 2), spread.max() <= 3.0,
                "<= 3 dB", f"at velocity {VELS[int(np.argmax(spread))]}")
        P.info(f"loudness by velocity {'/'.join(str(v) for v in VELS)}, {name}, median over the range",
               " / ".join(f"{v:.1f}" for v in np.median(t, axis=0)))
    meas["velocities"] = VELS
    meas["sustain_lufs"] = {"median": np.round(np.median(tab, axis=0), 2).tolist(), "min": np.round(tab.min(axis=0), 2).tolist(),
                            "max": np.round(tab.max(axis=0), 2).tolist()}
    meas["staccato_lufs_100ms"] = {"median": np.round(np.median(stab, axis=0), 2).tolist(),
                                   "min": np.round(stab.min(axis=0), 2).tolist(), "max": np.round(stab.max(axis=0), 2).tolist()}
    meas["smallest_step_db"] = {"sustain": round(float(np.diff(tab, axis=1).min()), 2),
                                "staccato": round(float(np.diff(stab, axis=1).min()), 2)}

    # ---------------------------------------------------------------- 4 timbre follows the dynamic
    probes = sorted({int(round(lo + f * (hi - lo))) for f in (0.08, 0.3, 0.5, 0.7, 0.92)})
    rises, mono_ok = [], True
    cen_rows = {}
    for p in probes:
        cs = [spectral_centroid(body(inst.render([note(p, 0.0, 1.0, v)], seed=3))) for v in (30, 64, 96, 120)]
        mono_ok &= bool(np.all(np.diff(cs) > -0.03 * np.array(cs[:-1])))
        rises.append(float(np.log2(cs[-1] / cs[0])))
        cen_rows[midi_to_name(p)] = [round(c) for c in cs]
        P.info(f"centroid {midi_to_name(p)} at velocity 30 / 64 / 96 / 120 (Hz)", " / ".join(f"{c:.0f}" for c in cs))
    P.check("centroid never falls with a dynamic step (3 % allowed: some notes are nearly a sine at every dynamic)", mono_ok, mono_ok)
    P.check("centroid rise velocity 30 -> 120 (octaves, mean)", round(float(np.mean(rises)), 2), np.mean(rises) >= 0.6, ">= 0.6 oct",
            f"smallest {min(rises):.2f} oct")
    meas["centroid_hz_v30_64_96_120"] = cen_rows
    for vel, (cs, hf) in colour.items():
        j = np.abs(np.diff(np.log2(cs)))
        P.check(f"colour from one semitone to the next, velocity {vel}: largest centroid jump", round(float(j.max()), 2),
                j.max() <= jump_oct, f"<= {jump_oct} oct", f"at {midi_to_name(pitches[int(np.argmax(j))])}; mean {j.mean():.3f} oct")
        h = np.abs(np.diff(hf))
        P.info(f"energy above {hf_split:.0f} Hz from one semitone to the next, velocity {vel}: largest step (dB)",
               round(float(h.max()), 1), f"at {midi_to_name(pitches[int(np.argmax(h))])}; mean {h.mean():.1f} dB")
    # the mute's colour against the open instrument
    if open_ref is not None and colour_bands:
        rows = {f"{a:.0f}-{b:.0f}": [] for a, b, _, _ in colour_bands}
        for p in probes:
            for vel in (64, 110):
                ym = body(inst.render([note(p, 0.0, 1.0, vel)], seed=3))
                yo = body(open_ref.render([N(p, 0.0, 1.0, vel, "sustain")], seed=3))
                for a, b, _, _ in colour_bands:
                    rows[f"{a:.0f}-{b:.0f}"].append(band_share(ym, a, b) - band_share(yo, a, b))
        for a, b, mn, mx in colour_bands:
            v = np.array(rows[f"{a:.0f}-{b:.0f}"])
            P.check(f"colour against the open instrument: {a:.0f}-{b:.0f} Hz share, median", round(float(np.median(v)), 1),
                    mn <= np.median(v) <= mx, f"{mn:+.0f}..{mx:+.0f} dB", f"range {v.min():+.1f}..{v.max():+.1f} dB over "
                    f"{len(probes)} pitches x 2 dynamics")
        meas["colour_vs_open_db"] = {k: [round(float(np.median(v)), 1), round(float(np.min(v)), 1), round(float(np.max(v)), 1)]
                                     for k, v in rows.items()}

    # ---------------------------------------------------------------- 5 attacks
    att = list(range(lo, hi + 1, 3))
    f5 = np.array([reach_ms(inst.render([note(p, 0.0, 1.0, 110)], seed=1), 5.0) for p in att])
    f2 = np.array([reach_ms(inst.render([note(p, 0.0, 1.0, 110)], seed=1), 2.0) for p in att])
    s5 = np.array([reach_ms(inst.render([note(p, 0.0, 1.0, 30)], seed=1), 5.0) for p in att])
    k5 = np.array([reach_ms(inst.render([note(p, 0.0, 1.0, 100, "staccato")], seed=1), 5.0, (0.03, 0.12)) for p in att])
    P.check("attack at velocity 110, held note: within 5 dB of the level after (ms, slowest)", float(f5.max()), f5.max() <= firm_ms,
            f"<= {firm_ms:.0f} ms", f"median {np.median(f5):.0f} ms; within 2 dB: median {np.median(f2):.0f}, slowest {f2.max():.0f} ms")
    P.check("attack at velocity 30 is softer than at 110 (median, ms)", float(np.median(s5)), np.median(s5) >= np.median(f5) + 4,
            ">= the firm attack + 4 ms", f"slowest {s5.max():.0f} ms")
    P.check("attack of a staccato at velocity 100: within 5 dB after (ms, slowest)", float(k5.max()), k5.max() <= firm_ms,
            f"<= {firm_ms:.0f} ms", f"median {np.median(k5):.0f} ms")
    on = np.array([reach_ms(inst.render([note(p, 0.0, 1.0, 100)], seed=1), 20.0) for p in att])
    P.check("onset (-20 dB) after the written start, velocity 100: latest - earliest", float(on.max() - on.min()), on.max() - on.min() <= 12,
            "<= 12 ms", f"median {np.median(on):.0f} ms")
    meas["attack_ms"] = {"v110_within_5db": [float(np.median(f5)), float(f5.max())], "v110_within_2db": [float(np.median(f2)), float(f2.max())],
                         "v30_within_5db": [float(np.median(s5)), float(s5.max())], "staccato_v100_within_5db": [float(np.median(k5)), float(k5.max())]}

    # ---------------------------------------------------------------- 6 runs of short notes at p, f and ff
    runs: dict = {}
    for p in sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)}):
        for dyn, vel in RUN_VELS.items():
            held = float(lufs_momentary_max(inst.render([note(p, 0.1, 2.0, vel)], seed=1)))
            row = {"held_lufs": round(held, 2),
                   "sustain": {f"{L:.2f}": round(run_loudness(inst, p, vel, L, "sustain", params) - held, 2) for L in RUN_LENGTHS},
                   "staccato": {f"{L:.2f}": round(run_loudness(inst, p, vel, L, "staccato", params) - held, 2) for L in RUN_STAC},
                   "marcato": {f"{L:.2f}": round(run_loudness(inst, p, vel, L, "marcato", params) - held, 2) for L in RUN_STAC}}
            runs.setdefault(midi_to_name(p), {})[dyn] = row
            P.info(f"runs at {midi_to_name(p)} {dyn} (velocity {vel}), dB re the held note: sustain 0.10/0.14/0.20/0.28 s | staccato 0.14/0.28 s",
                   " / ".join(f"{v:+.1f}" for v in row["sustain"].values()) + " | " + " / ".join(f"{v:+.1f}" for v in row["staccato"].values()))
    st = np.array([v for pr in runs.values() for r in pr.values() for v in r["staccato"].values()])
    su = np.array([r["sustain"]["0.14"] for pr in runs.values() for d, r in pr.items() if d != "p"])
    ff = np.array([r["staccato"]["0.14"] for pr in runs.values() for d, r in pr.items() if d == "ff"])
    P.check("runs of staccato notes against the held note, p / f / ff, three registers: lowest", round(float(st.min()), 2), st.min() >= -2.5,
            ">= -2.5 dB", f"highest {st.max():+.2f} dB")
    P.check("runs of staccato notes against the held note: highest", round(float(st.max()), 2), st.max() <= 2.5, "<= +2.5 dB")
    P.check("runs of staccato sixteenths at ff reach the loud end (re the held ff note): lowest", round(float(ff.min()), 2), ff.min() >= -1.5, ">= -1.5 dB")
    P.check("runs of 0.14 s sustain notes at f and ff against the held note: lowest", round(float(su.min()), 2), su.min() >= -3.0, ">= -3 dB")
    meas["runs_db_re_held"] = runs

    # ---------------------------------------------------------------- 7 slurs
    mid = int(round((lo + hi) / 2))
    base = int(np.clip(mid - 5, lo, hi - 12))
    seq = [note(base + iv, 0.2 + t, d, 90, "legato") for iv, t, d in
           ((0, 0.0, 0.6), (7, 0.6, 0.6), (8, 1.2, 0.3), (7, 1.5, 0.3), (5, 1.8, 0.9), (12, 2.7, 0.8), (3, 3.5, 0.9))]
    # the slur's mechanism, looked at directly: every note's own buffer is caught on its way into the mix, and the
    # phase of the fundamental (band-pass, analytic signal) of the old and of the new note is read at the junction
    caught = []
    play = inst.voice.note

    def spy(*a, **k):
        buf, s0, info = play(*a, **k)
        caught.append((buf.mean(axis=1), s0))
        return buf, s0, info
    inst.voice.note = spy
    try:
        y = inst.render(seq, seed=3)
    finally:
        inst.voice.note = play
    off_deg = []
    for i in range(1, len(seq)):
        J = int(round(seq[i].start * SR))
        f = midi_to_hz(seq[i].pitch)
        sos = signal.butter(2, [0.7 * f, 1.4 * f], "band", fs=SR, output="sos")
        ph = []
        for m, s0 in (caught[i - 1], caught[i]):
            full = np.zeros(J + 4000)
            k = min(len(m), len(full) - s0)
            full[s0:s0 + k] = m[:k]
            ph.append(np.angle(signal.hilbert(signal.sosfiltfilt(sos, full))[J]) / (2 * np.pi))
        off_deg.append(float(((ph[1] - ph[0] + 0.5) % 1.0 - 0.5) * 360.0))
    worst_deg = max(abs(v) for v in off_deg)
    P.check("slur: the new note's fundamental against the old one's at the junction (degrees, worst)", round(worst_deg, 1),
            worst_deg <= 20.0, "<= 20 degrees", "in phase: the two add; the other partials are not aligned")
    e20 = env_db(y, 0.020)
    dips, bumps, cl = [], [], []
    for e in seq[1:]:
        i = int(e.start * 1000) - 10
        before, after = np.median(e20[i - 120:i - 40]), np.median(e20[i + 60:i + 140])
        seg = e20[i - 40:i + 60]
        dips.append(float(min(before, after) - seg.min()))
        bumps.append(float(seg.max() - max(before, after)))
        cl.append(click_score(y, e.start))
    # the 20 ms level of a held note moves by itself: the same statistic over 100 ms stretches of held notes
    own = []
    for e in (seq[0], seq[4], seq[6]):
        eh = env_db(inst.render([note(e.pitch, 0.0, 1.5, 90)], seed=3), 0.020)[400:1300]
        for i in range(0, 800, 100):
            ref = np.median(eh[max(0, i - 100):i + 200])
            own.append((ref - eh[i:i + 100].min(), eh[i:i + 100].max() - ref))
    own = np.percentile(np.array(own), 90, axis=0)
    P.check("slur: deepest dip at a junction (20 ms level)", round(max(dips), 2), max(dips) <= 4.5, "<= 4.5 dB",
            f"a held note's 20 ms level dips {own[0]:.1f} dB by itself (90th percentile)")
    P.check("slur: highest bump at a junction (20 ms level)", round(max(bumps), 2), max(bumps) <= 4.5, "<= 4.5 dB",
            f"a held note's rises {own[1]:.1f} dB by itself")
    P.check("slur: worst click score at a junction", round(max(cl), 2), max(cl) < 12.0, "< 12 dB")
    stray = [c for c in find_clicks(y) if c[0] > seq[0].start + 0.08]
    P.check("slur: clicks found after the first attack", len(stray), len(stray) == 0, "0")
    wp = max(abs(measure_f0(y, midi_to_hz(e.pitch), t0=e.start + 0.07, t1=e.end - 0.06, method="yin")["cents"]) for e in seq)
    P.check("slur: every note's pitch between the glides (yin), worst", round(float(wp), 2), wp <= 5.0, "|c|<=5")
    tied = lufs_momentary_max(y[int(1.9 * SR):int(2.8 * SR)]) - lufs_momentary_max(inst.render([note(base + 5, 0.2, 0.9, 90)], seed=3))
    P.info("slurred note against the same note tongued (momentary max, dB)", round(float(tied), 2))
    meas["slur"] = {"dip_db": round(max(dips), 2), "bump_db": round(max(bumps), 2), "pitch_worst_cents": round(float(wp), 2),
                    "fundamental_phase_worst_deg": round(worst_deg, 1),
                    "held_note_own_dip_bump_db": [round(float(own[0]), 2), round(float(own[1]), 2)]}

    # ---------------------------------------------------------------- 8 vibrato: off unless asked for
    def vib_stats(pr):
        yv = inst.render([N(mid, 0.0, 2.6, 92, "sustain", params={**params, **pr})], seed=1)
        fs, ap = pitch_track_yin(yv, midi_to_hz(mid), 1.0, 2.4, 150.0, hop=0.005)
        c = 1200 * np.log2(fs / midi_to_hz(mid))
        spec = np.abs(np.fft.rfft((c - c.mean()) * np.hanning(len(c)), 4096))
        fr = np.fft.rfftfreq(4096, 0.005)
        b = (fr > 3.0) & (fr < 9.0)
        return float(fr[b][int(np.argmax(spec[b]))]), float((np.percentile(c, 95) - np.percentile(c, 5)) / 2), float(c.mean())
    r0, d0, m0 = vib_stats({})
    P.check("no vibrato unless asked for: pitch movement of a held note (+- cents)", round(d0, 2), d0 <= 3.0, "<= 3 cents")
    r1, d1, m1 = vib_stats({"vibrato": 1.0})
    P.check("params.vibrato = 1: rate (Hz)", round(r1, 2), abs(r1 - vib_rate) <= 0.5, f"{vib_rate} +- 0.5", f"depth +-{d1:.1f} cents")
    P.check("params.vibrato = 1: depth (+- cents)", round(d1, 1), 12.0 <= d1 <= 26.0, "12..26")
    P.check("params.vibrato = 1: mean pitch", round(m1, 2), abs(m1) <= 5.0, "|c|<=5")
    r2, d2, _ = vib_stats({"vibrato": 0.5, "vibrato_rate": 6.3})
    P.check("params.vibrato = 0.5, vibrato_rate = 6.3: rate (Hz)", round(r2, 2), abs(r2 - 6.3) <= 0.5, "6.3 +- 0.5", f"depth +-{d2:.1f} cents")
    P.check("params.vibrato = 0.5 is shallower than 1", round(d2 / max(d1, 1e-6), 2), 0.3 <= d2 / max(d1, 1e-6) <= 0.75, "0.3..0.75 of it")
    meas["vibrato"] = {"off_cents": round(d0, 2), "on_rate_hz": round(r1, 2), "on_depth_cents": round(d1, 1)}

    # ---------------------------------------------------------------- 9 a note longer than its recording
    worst_r, n_cl, late = 0.0, 0, 0.0
    for p in sorted({int(round(lo + f * (hi - lo))) for f in (0.2, 0.5, 0.8)}):
        y = inst.render([note(p, 0.0, 14.0, 90)], seed=1)
        tt, lk = loudness_curve(y, 0.4, 0.05)
        sel = (tt > 0.6) & (tt < 13.8)
        worst_r = max(worst_r, float(lk[sel].max() - lk[sel].min()))
        n_cl += len([c for c in find_clicks(y) if c[0] > 0.08])
        c = measure_f0(y, midi_to_hz(p), t0=8.0, t1=13.5)["cents"]
        late = c if abs(c) > abs(late) else late
    P.check("a 14 s note (the recording loops): loudness range over the note", round(worst_r, 2), worst_r <= 3.0, "<= 3 dB")
    P.check("a 14 s note: clicks found", n_cl, n_cl == 0, "0")
    P.check("a 14 s note: pitch after 8 s, worst", round(late, 2), abs(late) <= 5.0, "|c|<=5")

    # ---------------------------------------------------------------- 10 swells
    y = inst.render([note(mid, 0.0, 5.0, 127, expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]])], seed=3)
    tt, lk = loudness_curve(y, 0.4, 0.05)
    sel = (tt > 0.4) & (tt < 4.8)
    back = float(np.max(np.maximum.accumulate(lk[sel]) - lk[sel]))
    span = float(lk[sel].max() - lk[sel].min())
    c0, c1 = spectral_centroid(y[int(0.3 * SR):int(0.8 * SR)]), spectral_centroid(y[int(4.3 * SR):int(4.9 * SR)])
    P.check("crescendo pp -> ff on one note: loudness never falls back", round(back, 2), back <= 1.0, "<= 1 dB")
    P.check("crescendo: loudness span", round(span, 1), span >= 15.0, ">= 15 dB")
    P.check("crescendo: centroid end / start", round(c1 / c0, 2), c1 / c0 >= 1.6, ">= 1.6", f"{c0:.0f} -> {c1:.0f} Hz")
    n_cl = len([c for c in find_clicks(y) if c[0] > 0.08])
    y = inst.render([note(mid, 0.0, 6.0, 115, expr=[[0.0, 1.0], [2.0, 0.25], [4.0, 0.9], [6.0, 0.3]])], seed=3)
    n_cl += len([c for c in find_clicks(y) if c[0] > 0.08])
    P.check("crescendo and fp<> swell: clicks found after the attack", n_cl, n_cl == 0, "0")
    meas["crescendo"] = {"span_db": round(span, 1), "fall_back_db": round(back, 2), "centroid_hz": [round(c0), round(c1)]}

    # ---------------------------------------------------------------- 11 repeated notes
    step = 0.15625                                   # sixteenths at 96 bpm
    seq = [note(mid, 0.5 + k * step, step, 100, "staccato") for k in range(8)]
    y = inst.render(seq, seed=6)
    m = mono(y)
    e1 = env_db(y, 0.005)
    lat = []
    for e in seq:
        i = int(e.start * 1000)
        pk = e1[i:i + 80].max()
        lat.append(float(np.argmax(e1[i:i + 80] > pk - 10)))
    lat = np.array(lat)
    P.check("repeated sixteenths: onset jitter (latest - earliest)", float(lat.max() - lat.min()), lat.max() - lat.min() <= 8, "<= 8 ms")
    segs = [m[int(e.start * SR):int((e.start + 0.06) * SR)] for e in seq]
    cors = [float(np.max(signal.correlate(a, b, mode="full")) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))
            for a, b in zip(segs[:-1], segs[1:])]
    P.check("repeated sixteenths: neighbouring attacks differ (largest cross-correlation)", round(max(cors), 3), max(cors) < like_max,
            f"< {like_max}", "recordings of neighbouring roots take turns (1.00 = one recording twice)")
    pk = np.array([float(loudness_curve(y[int(e.start * SR):int((e.start + step) * SR)], 0.1, 0.005)[1].max()) for e in seq])
    P.check("repeated sixteenths: loudness from note to note (max - min)", round(float(pk.max() - pk.min()), 2), pk.max() - pk.min() <= 1.5, "<= 1.5 dB")
    gap = float(np.median([e1[int((e.start + step) * 1000) - 12] - e1[int(e.start * 1000) + 20:int(e.start * 1000) + 60].max() for e in seq[:-1]]))
    P.check("repeated sixteenths: the level between two notes (re the note)", round(gap, 1), gap <= -8.0, "<= -8 dB (a gap, not a smear)")

    # ---------------------------------------------------------------- 12 marcato
    ym, ys = inst.render([note(mid, 0.0, 1.5, 100, "marcato")], seed=9), inst.render([note(mid, 0.0, 1.5, 100)], seed=9)
    tt, lm = loudness_curve(ym, 0.05, 0.005)
    _, ls = loudness_curve(ys, 0.05, 0.005)
    acc = float(lm[tt < 0.2].max() - np.median(lm[(tt > 0.6) & (tt < 1.3)]))
    acc_s = float(ls[tt < 0.2].max() - np.median(ls[(tt > 0.6) & (tt < 1.3)]))
    P.check("marcato: accent over its own body", round(acc, 2), acc >= acc_s + 2.5, f">= the held note's + 2.5 dB ({acc_s:.1f})")
    ca, cb = spectral_centroid(ym[int(0.02 * SR):int(0.12 * SR)]), spectral_centroid(ys[int(0.02 * SR):int(0.12 * SR)])
    P.check("marcato: attack brighter than a held note's", round(ca / cb, 2), ca / cb >= 1.03, ">= 1.03x", f"{cb:.0f} -> {ca:.0f} Hz")

    # ---------------------------------------------------------------- 13 players
    chord = [p for p in (mid - 3, mid + 4, mid + 9, mid - 8, mid + 12) if lo <= p <= hi]
    try:
        inst.render([note(p, 0.0, 1.0, 90) for p in chord[: desks + 1]])
        P.check(f"{desks + 1} notes at once are refused ({desks} player{'s' if desks > 1 else ''})", False, False, "PlayabilityError")
    except PlayabilityError:
        P.check(f"{desks + 1} notes at once are refused ({desks} player{'s' if desks > 1 else ''})", True, True, "PlayabilityError")
    if desks > 1:
        l1 = lufs_momentary_max(inst.render([note(mid, 0.0, 1.5, 96)], seed=7))
        yc = inst.render([note(p, 0.0, 1.5, 96) for p in chord[:desks]], seed=7)
        lc = lufs_momentary_max(yc)
        want = 10 * np.log10(desks)
        P.check(f"a chord of {desks} against one note (each note has its own player)", round(float(lc - l1), 2), abs(lc - l1 - want) <= 2.5,
                f"{want:+.1f} +- 2.5 dB", "every player is calibrated alone")
        corr = float(np.corrcoef(yc[int(0.3 * SR):int(1.4 * SR), 0], yc[int(0.3 * SR):int(1.4 * SR), 1])[0, 1])
        P.info("chord: L/R correlation", round(corr, 3))
        yu = inst.render([note(mid, 0.0, 1.0, 96), replace(note(mid, 0.0, 1.0, 96), pitch=mid + 0.0001)], seed=7)
        P.info("two players on one pitch against one (dB)", round(float(lufs_momentary_max(yu) - l1), 2), "two different persons: no fixed comb")
    a, b = inst.render([note(mid, 0.0, 1.0, 90)], seed=1), inst.render([note(mid, 0.0, 1.0, 90)], seed=2)
    P.check("another seed, another performance", not np.array_equal(a, b), not np.array_equal(a, b))
    ok = True
    for art in inst.ranges:
        for p in (lo, hi):
            try:
                inst.render([note(p, 0.0, 0.3, 90, art)])
            except PlayabilityError:
                ok = False
    P.check(f"every articulation plays {midi_to_name(lo)} and {midi_to_name(hi)}", ok, ok)
    for p in (lo - 1, hi + 1):
        try:
            inst.render([note(p, 0.0, 0.5, 90)])
            P.check(f"{midi_to_name(p)} refused", False, False, "PlayabilityError")
        except PlayabilityError:
            P.check(f"{midi_to_name(p)} refused", True, True, "PlayabilityError")

    # ---------------------------------------------------------------- 14 speed
    rng = np.random.default_rng(12)
    evs, t = [], 0.0
    line = [mid + k for k in (0, 3, 2, 0, -1, 0, 7, 5)]
    while t < 30.0:
        kind = int(rng.integers(0, 3))
        if kind == 0:
            evs += [note(p, t, 2.4, 100) for p in chord[:desks]]
        elif kind == 1:
            for k in range(8):
                evs += [note(p, t + k * 0.3125, 0.3, 105, "staccato") for p in chord[:desks]]
        else:
            evs += [note(int(np.clip(p, lo, hi)), t + k * 0.3125, 0.3125, 100, "legato") for k, p in enumerate(line)]
        t += 2.5
    t0 = time.time()
    yy = inst.render(evs, seed=12)
    dt = time.time() - t0
    P.check("render speed: 30 s of dense writing (s)", round(dt, 2), dt < 15.0, "< 15 s", f"{len(evs)} notes, peak {peak_db(yy):.1f} dBFS, "
            f"true peak {true_peak_db(yy):.1f} dBTP")
    return meas
