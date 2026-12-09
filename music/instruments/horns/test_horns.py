"""Horn section tests: the contract battery plus horn-specific checks. Exits 1 on any failure.

    python music/instruments/horns/test_horns.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from core import SR
from core.analysis import click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db
from core.events import NoteEvent as N
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

from horns_metrics import brass_index, comb_check, junction, rms_env_db, timbre
from instrument import INSTRUMENTS


def main():
    rep = Report("horns")
    inst = INSTRUMENTS["horns"]()

    # horn_muted (one player per note) is checked by horns_muted_checks.py in a second process while this one tests
    # the section; its rows are added after the section's
    import json
    import os
    import subprocess
    import tempfile
    here = Path(__file__).resolve().parent
    one_rows = Path(tempfile.gettempdir()) / f"horns_one_player_rows_{os.getpid()}.json"
    one_proc = subprocess.Popen([sys.executable, str(here / "horns_muted_checks.py"), "--rows", str(one_rows)],
                                stdout=subprocess.DEVNULL)

    # ---- 1. the contract battery (pitch on every articulation, loudness, dynamics, headroom, DC, clicks,
    #         release, determinism, range)
    # Staccato pitch is measured separately (section 2b): the FFT peak of a SUM of four different 0.2 s takes is
    # not defined to +-5 cents (README: 'Exception: staccato section pitch'); every take and the leading
    # player are held to +-5 cents there.
    # Sustained articulations are a 4-player section with +-2 cent detunes and independent drift: their pitch is the
    # MEAN pitch (core YIN method, as the lead recommends for section-thickened tones); the spectral peak can lock
    # onto one player's partial. The spectral worst case is reported as info in section 2.
    standard_battery(rep, inst, pitched=["sustain", "legato", "marcato"], sustained=["sustain", "legato"],
                     pitch_method="yin")

    # ---- 2. pitch on a finer grid and at soft/loud dynamics (layers and the two-source gap 61-73)
    worst, worst_sp = 0.0, 0.0
    for v in (40, 120):
        for p in range(41, 78, 2):
            y = inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=21)
            c = measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0, method="yin")["cents"]
            worst_sp = max(worst_sp, abs(measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"]))
            worst = max(worst, abs(c))
            if abs(c) > 5.0:
                rep.check(f"pitch fine grid {midi_to_name(p)} vel{v}", round(c, 2), False, "|c|<=5 (yin)")
    rep.check("pitch fine grid (every 2nd semitone, vel 40/120) worst, yin", round(worst, 2), worst <= 5.0, "|c|<=5")
    rep.info("pitch fine grid worst, spectral peak (info: locks onto one player)", round(worst_sp, 2))
    y = inst.render([N(62, 0.0, 2.0, 96, "sustain", params={"players": 1})], seed=21)
    c1 = measure_f0(y, midi_to_hz(62), t0=0.12, t1=2.0)["cents"]
    rep.check("pitch one player (D4, spectral)", round(c1, 2), abs(c1) <= 5.0, "|c|<=5")

    # ---- 2b. staccato pitch: every take in use (alone, at its root and transposed +-2), the leading player of the
    #          section at every battery probe pitch, and the a4 sum as a sanity bound
    from horns_zones import load_zones
    worst_take = 0.0
    for z in [z for z in inst.zones if z.art == "stac"]:
        for sh in (-2, 0, 2):
            p = z.nominal + sh
            if not (41 <= p <= 77):
                continue
            y, s0 = inst.stac_voice(N(p, 0.0, 2.0, 96, "staccato", params={"spread": 0.0}), 0, z, np.random.default_rng(0))
            c = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]
            worst_take = max(worst_take, abs(c))
    rep.check("pitch staccato: every take alone (root, +-2 st), worst", round(worst_take, 2), worst_take <= 5.0, "|c|<=5")
    worst_lead, worst_sum = 0.0, 0.0
    for p in (41, 46, 51, 56, 61, 66, 71, 76, 77):
        y = inst.render([N(p, 0.0, 2.0, 96, "staccato", params={"players": 1})], seed=1)
        worst_lead = max(worst_lead, abs(measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]))
        for sd in (1, 2, 3):
            y = inst.render([N(p, 0.0, 2.0, 96, "staccato")], seed=sd)
            worst_sum = max(worst_sum, abs(measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]))
    rep.check("pitch staccato: leading player at the probe pitches, worst", round(worst_lead, 2), worst_lead <= 5.0, "|c|<=5")
    rep.check("pitch staccato: a4 section sum (FFT peak of 4 short takes), worst of 3 seeds", round(worst_sum, 2),
              worst_sum <= 15.0, "|c|<=15 (exception, README)")

    # ---- 3. dynamics change timbre: brightness rises much faster than loudness
    rows = []
    mono_ok = True
    for p in (45, 53, 60, 64, 67, 70, 74, 77):
        ms = [timbre(inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=3), midi_to_hz(p)) for v in (30, 64, 96, 120)]
        band = [m["band_1_4k_db"] for m in ms]
        bi = [brass_index(inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=3), midi_to_hz(p)) for v in (30, 64, 96, 120)]
        lu = [m["lufs"] for m in ms]
        rise = band[-1] - band[0]
        loud = lu[-1] - lu[0]
        rows.append((p, rise, loud, bi[0], bi[-1], ms[0]["centroid_hz"], ms[-1]["centroid_hz"]))
        if not all(b2 > b1 - 1.0 for b1, b2 in zip(bi, bi[1:])):
            mono_ok = False
            rep.check(f"brightness monotonic {midi_to_name(p)}", str([round(b, 1) for b in bi]), False, "BI rises with vel")
        rep.check(f"brass index rise vel30->120 {midi_to_name(p)}", round(bi[-1] - bi[0], 1), bi[-1] - bi[0] >= 15.0,
                  ">= 15 dB", f"loudness +{loud:.1f} dB, 1-4 kHz share +{rise:.1f} dB")
        if p <= 70:   # above A#4 the 2nd harmonic sits in 1-4 kHz even at pp: the share can only move ~8 dB
            rep.check(f"1-4 kHz share rise vel30->120 {midi_to_name(p)}", round(rise, 1), rise >= 8.0, ">= 8 dB")
    rep.check("brightness (BI) monotonic in velocity at all probed pitches", mono_ok, mono_ok)
    mid = [r for r in rows if 60 <= r[0] <= 74]
    ratio = float(np.mean([(r[4] - r[3]) / r[2] for r in mid]))
    rep.check("mid register: BI rise / loudness rise (brightens faster than louder)", round(ratio, 2), ratio >= 1.2, ">= 1.2")
    soft_bi = max(r[3] for r in mid)
    rep.check("soft = few upper harmonics: BI at vel 30 (mid register, worst)", round(soft_bi, 1), soft_bi <= -45, "<= -45 dB")
    yff = inst.render([N(67, 0.0, 2.0, 127, "sustain")], seed=3)
    fizz = timbre(yff, midi_to_hz(67))["above_8k_db"]
    rep.check("no fizz at ff: energy above 8 kHz (G4 vel 127)", round(fizz, 1), fizz <= -30, "<= -30 dB re total")

    # ---- 4. section realism: unison vs the power sum of its players (static comb notches)
    worst_c, mean_c = 0.0, []
    for p in (50, 62, 64, 69):
        e = N(p, 0.0, 2.0, 100, "sustain")
        uni = inst.render([e], seed=2)
        roots = inst.choose_roots("sus", p, [0, 1, 2, 3], key=int(round(p * 7)))
        solos = []
        for j in range(4):
            y, s0 = inst.voice(e, "sus", j, roots[j], np.random.default_rng([0, 0, j]))
            buf = np.zeros_like(uni)
            buf[s0:s0 + len(y)] += y[: len(buf) - s0]
            solos.append(buf)
        c = comb_check(uni, solos, midi_to_hz(p))
        worst_c = max(worst_c, c["worst_deficit_db"])
        mean_c.append(c["mean_abs_db"])
    rep.check("unison comb: worst harmonic deficit vs power sum (4 pitches)", round(worst_c, 2), worst_c <= 9.0, "<= 9 dB")
    rep.check("unison comb: mean |deviation| h1..h12", round(float(np.mean(mean_c)), 2), np.mean(mean_c) <= 2.5, "<= 2.5 dB")
    yst = inst.render([N(62, 0.0, 2.0, 100, "sustain")], seed=2)
    corr = float(np.corrcoef(yst[int(0.3 * SR):int(1.8 * SR), 0], yst[int(0.3 * SR):int(1.8 * SR), 1])[0, 1])
    rep.check("section stereo: L/R correlation (wide but not hollow)", round(corr, 3), 0.3 <= corr <= 0.97, "0.3..0.97")

    # ---- 5. divisi: a 4-note chord (one player each) is about as loud as the unison
    lu_uni = lufs_momentary_max(inst.render([N(62, 0.0, 2.0, 96, "sustain")], seed=2))
    lu_ch = lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "sustain") for p in (50, 57, 62, 65)], seed=2))
    rep.check("divisi: 4-note chord vs unison loudness", round(lu_ch - lu_uni, 2), abs(lu_ch - lu_uni) <= 3.0, "|diff| <= 3 dB")

    # ---- 6. swells: crescendo pp -> ff on a held note is smooth, monotonic and click-free
    y = inst.render([N(62, 0.0, 5.0, 127, "sustain", expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]])], seed=8)
    tt, lk = loudness_curve(y, 0.4, 0.05)
    sel = (tt > 0.5) & (tt < 4.6)
    back = float(np.max(np.maximum.accumulate(lk[sel]) - lk[sel]))
    rep.check("crescendo: loudness never falls back", round(back, 2), back <= 1.0, "<= 1 dB")
    span = float(lk[sel].max() - lk[sel].min())
    rep.check("crescendo: loudness span pp->ff", round(span, 1), span >= 18.0, ">= 18 dB")
    b_a = brass_index(y, midi_to_hz(62), 0.6, 1.2)
    b_b = brass_index(y, midi_to_hz(62), 4.2, 4.9)
    rep.check("crescendo: brass index rises", round(b_b - b_a, 1), b_b - b_a >= 15, ">= 15 dB")
    cl = [c for c in find_clicks(y) if c[0] > 0.08]       # the attack itself is not a click
    rep.check("crescendo: clicks found (after the attack)", len(cl), len(cl) == 0, "0")
    y = inst.render([N(55, 0.0, 6.0, 110, "sustain", expr=[[0.0, 1.0], [2.0, 0.25], [4.0, 0.9], [6.0, 0.3]])], seed=8)
    cl = [c for c in find_clicks(y) if c[0] > 0.08]
    rep.check("swell fp<>: clicks found (after the attack)", len(cl), len(cl) == 0, "0")

    # ---- 7. legato = slur: no gap, no double attack, click-free
    seq = [N(62, 0.2, 1.25, 92, "legato"), N(69, 1.45, 0.625, 92, "legato"), N(70, 2.075, 0.3125, 92, "legato"),
           N(69, 2.3875, 0.3125, 92, "legato"), N(67, 2.7, 0.9375, 92, "legato"), N(65, 3.6375, 0.3125, 92, "legato"),
           N(64, 3.95, 0.625, 92, "legato"), N(61, 4.575, 0.625, 92, "legato"), N(62, 5.2, 2.0, 84, "legato")]
    # slur mechanics on one player (20 ms RMS), then the section (50 ms RMS: players slur a few ms apart)
    from dataclasses import replace
    y1 = inst.render([replace(e, params={"players": 1}) for e in seq], seed=9)
    j1 = [junction(y1, e.start) for e in seq[1:]]
    rep.check("legato, one player: worst level dip at a slur (20 ms)", round(max(j["dip_db"] for j in j1), 2),
              max(j["dip_db"] for j in j1) <= 3.0, "<= 3 dB")
    rep.check("legato, one player: worst level bump at a slur (20 ms)", round(max(j["bump_db"] for j in j1), 2),
              max(j["bump_db"] for j in j1) <= 3.0, "<= 3 dB")
    y = inst.render(seq, seed=9)
    dips, bumps, clk = [], [], []
    for e in seq[1:]:
        j = junction(y, e.start, 0.05)
        dips.append(j["dip_db"])
        bumps.append(j["bump_db"])
        clk.append(click_score(y, e.start))
    rep.check("legato leitmotif a4: worst level dip at a slur (50 ms)", round(max(dips), 2), max(dips) <= 4.0, "<= 4 dB")
    rep.check("legato leitmotif a4: worst level bump at a slur (50 ms)", round(max(bumps), 2), max(bumps) <= 4.0, "<= 4 dB")
    rep.check("legato leitmotif: worst click score at a slur", round(max(clk), 2), max(clk) < 12.0, "< 12 dB")
    cl = [c for c in find_clicks(y) if c[0] > seq[0].start + 0.08]
    rep.check("legato leitmotif: clicks found (after the first attack)", len(cl), len(cl) == 0, "0")
    wl = 0.0
    for e in seq:
        f = measure_f0(y, midi_to_hz(e.pitch), t0=e.start + 0.08, t1=e.end - 0.03, method="yin")
        wl = max(wl, abs(f["cents"]))
    rep.check("legato leitmotif: every note's pitch (yin, between the glides), worst", round(wl, 2), wl <= 5.0, "|c|<=5")

    # ---- 8. staccato is short, varied (round robin) and keeps the room
    y = inst.render([N(62, 0.0, 0.5, 100, "staccato")], seed=10)
    tt, e = rms_env_db(y)
    pk = e.max()
    late = float(e[(tt > 0.4) & (tt < 0.6)].max() - pk)
    rep.check("staccato: level 0.4-0.6 s after onset re peak", round(late, 1), late <= -15, "<= -15 dB")
    ya = inst.render([N(62, 0.0, 0.3, 100, "staccato"), N(62, 0.5, 0.3, 100, "staccato")], seed=10)
    a, b = ya[:int(0.4 * SR), 0], ya[int(0.5 * SR):int(0.9 * SR), 0]
    rr = float(np.corrcoef(a, b)[0, 1])
    rep.check("staccato: repeated notes differ (round robin)", round(rr, 3), rr < 0.95, "corr < 0.95")

    # ---- 9. marcato = accent then sustain
    y = inst.render([N(62, 0.0, 2.0, 100, "marcato")], seed=11)
    tt, lk = loudness_curve(y, 0.1, 0.01)
    acc = float(lk[(tt < 0.3)].max())
    sus = float(np.median(lk[(tt > 0.9) & (tt < 1.6)]))
    rep.check("marcato: accent over sustain", round(acc - sus, 1), 3.0 <= acc - sus <= 12.0, "3..12 dB")
    ba = brass_index(y, midi_to_hz(62), 0.0, 0.2)
    bs = brass_index(y, midi_to_hz(62), 0.8, 1.6)
    rep.check("marcato: attack brighter than its sustain", round(ba - bs, 1), ba > bs, "> 0 dB")

    # ---- 10. range: lowest and highest notes, and refusal just outside
    for art in ("sustain", "staccato"):
        for p in (40, 78):
            try:
                inst.render([N(p, 0.0, 0.5, 90, art)])
                rep.check(f"{art} {p} rejected", False, False, "PlayabilityError")
            except PlayabilityError:
                rep.check(f"{art} {p} rejected", True, True, "PlayabilityError")
    try:
        inst.render([N(50 + 3 * k, 0.0, 1.0, 90, "sustain") for k in range(5)])
        rep.check("5-note chord rejected (max_polyphony 4)", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("5-note chord rejected (max_polyphony 4)", True, True, "PlayabilityError")

    # ---- 11. speed: 30 s of dense part-writing (chords + a legato line, a2/a4 changes)
    rng = np.random.default_rng(5)
    ev = []
    t = 0.0
    while t < 30.0:
        base = int(rng.choice([50, 53, 55, 57]))
        for p in (base, base + 3, base + 7):
            ev.append(N(p, t, 2.5, 80, "sustain"))
        for k in range(4):
            ev.append(N(base + 12 + int(rng.integers(-2, 4)), t + k * 0.625, 0.625, 96, "legato"))
        t += 2.5
    t0 = time.time()
    y = inst.render(ev, seed=12)
    dt = time.time() - t0
    rep.check("render speed: 30 s dense passage (s)", round(dt, 1), dt < 15.0, "< 15 s (2 min < 1 min)")
    rep.check("dense passage peak", round(peak_db(y), 1), peak_db(y) < -1.0, "< -1 dBFS")

    # ---- 12. horn_muted
    one_proc.wait()
    if one_rows.exists():
        rep.rows += json.loads(one_rows.read_text(encoding="utf-8"))
        one_rows.unlink()
    else:
        rep.check("horn_muted checks ran (horns_muted_checks.py)", False, False, "rows written", f"exit code {one_proc.returncode}")

    rep.finish(Path(__file__).parent / "test_results.json")


if __name__ == "__main__":
    main()
