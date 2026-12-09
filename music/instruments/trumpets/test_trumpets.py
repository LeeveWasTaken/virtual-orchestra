"""Tests for the trumpet section. Run from the repo root:  python music/instruments/trumpets/test_trumpets.py
Exits 1 on any failure; writes test_results.json next to this file."""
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
from core.analysis import (click_score, loudness_curve, lufs_momentary_max, peak_db, release_report,  # noqa: E402
                           spectral_centroid)
from core.events import NoteEvent as N  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

from instrument import Trumpets  # noqa: E402
from trumpets_calib import _frame_cents, f0_energy_weighted  # noqa: E402

rep = Report("trumpets")
inst = Trumpets()

# trumpet_solo and trumpet_muted (one player per note) are checked by trumpets_solo_checks.py in a second process
# while this one tests the section; their rows are added after the section's, at the end of this file
import json  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402

_ONE_ROWS = Path(tempfile.gettempdir()) / f"trumpets_one_player_rows_{os.getpid()}.json"
_ONE_PROC = subprocess.Popen([sys.executable, str(HERE / "trumpets_solo_checks.py"), "--rows", str(_ONE_ROWS)],
                             stdout=subprocess.DEVNULL)

# ---------------------------------------------------------------------------------------------- battery
# Pitch with the core's YIN method (mean pitch over the periodic frames): every note here is a section of
# three slightly detuned players, whose spectral peak the default FFT method can lock onto one player or a
# beat (it scattered +-12 cents on staccato a3 notes whose every frame is in tune). Staccato is checked once
# more below with an energy-weighted frame method that hears the note body, not the tail.
standard_battery(rep, inst, pitched=["sustain", "legato", "marcato", "staccato"], sustained=["sustain", "legato"],
                 reference_art="sustain", pitch_method="yin")


# ---------------------------------------------------------------------------------------------- helpers
def mono(y):
    return np.asarray(y, dtype=np.float64).mean(axis=1)


def onset_ms(y, t_note=0.0, thr=20.0):
    """ms from the written start to the point where the 1 ms envelope first comes within `thr` dB of the
    peak of the first 400 ms."""
    m = mono(y)[int(t_note * SR):int((t_note + 0.45) * SR)]
    k = SR // 1000
    e = 20 * np.log10(np.sqrt((m[: len(m) // k * k].reshape(-1, k) ** 2).mean(axis=1)) + 1e-12)
    return float(np.argmax(e > e[:400].max() - thr))


def attack_ms(y, t_note):
    """ms from the written start to the attack of a note that may follow another: from the quietest 1 ms
    frame in -25..+3 ms (the gap the tongue makes), the first frame within 10 dB of the note's peak
    (max over the next 80 ms)."""
    m = mono(y)
    k = SR // 1000
    a = int((t_note - 0.025) * SR)
    seg = m[a:a + int(0.105 * SR)]
    e = 20 * np.log10(np.sqrt((seg[: len(seg) // k * k].reshape(-1, k) ** 2).mean(axis=1)) + 1e-9)
    i0 = int(np.argmin(e[:28]))
    pk = e[25:].max()
    i = i0 + int(np.argmax(e[i0:] > pk - 10))
    return float(i - 25)


def band_share(y, lo, hi):
    f, p = signal.welch(mono(y), SR, nperseg=4096)
    return float(10 * np.log10(p[(f >= lo) & (f < hi)].sum() / p.sum() + 1e-12))


def inharmonic_ratio_bands(y, f0, bands=((300, 1000), (1000, 2000), (2000, 4000), (4000, 8000))):
    """Per band: energy away from the harmonics (outside +-35 cents of k*f0) over the energy at them, dB.
    A linear EQ leaves it unchanged; aliasing or noise x tone intermodulation raises it."""
    m = mono(y)
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2
    f = np.fft.rfftfreq(len(m), 1 / SR)
    k = np.maximum(1, np.round(f / f0))
    near = np.abs(1200 * np.log2(np.maximum(f, 1) / (k * f0))) < 35
    out = []
    for lo, hi in bands:
        b = (f >= lo) & (f < hi)
        out.append(10 * np.log10((S[b & ~near].sum() + 1e-20) / (S[b & near].sum() + 1e-20)))
    return np.array(out)


def third_oct_db(y, lo=200.0, hi=8000.0, frac=6):
    f, p = signal.welch(mono(y), SR, nperseg=8192)
    edges = lo * 2 ** (np.arange(0, int(frac * np.log2(hi / lo)) + 1) / frac)
    return np.array([10 * np.log10(p[(f >= a) & (f < b)].sum() + 1e-30) for a, b in zip(edges[:-1], edges[1:])])


PROBES = [54, 57, 61, 64, 69, 74, 79, 84, 86]

# ---------------------------------------------------------------------------------------------- 1 staccato pitch
worst = 0.0
for p in [54, 59, 64, 69, 74, 79, 84, 86]:
    y = inst.render([N(p, 0.0, 0.5, 96, "staccato")], seed=1)
    c = f0_energy_weighted(mono(y), midi_to_hz(p), 0.02, 0.4)
    worst = max(worst, abs(c))
    rep.check(f"pitch staccato {midi_to_name(p)} (energy-weighted frames)", round(c, 2), abs(c) <= 5.0, "|c|<=5")
rep.info("pitch staccato worst |cents|", round(worst, 2))

# ---------------------------------------------------------------------------------------------- 2 staccato level
vals = {}
for p in range(54, 87, 3):
    y = inst.render([N(p, 0.0, 0.3, 96, "staccato")], seed=2)
    vals[p] = float(loudness_curve(y, 0.1, 0.005)[1].max())
v = np.array(list(vals.values()))
rep.check("loudness spread staccato (100 ms max)", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0, "<= 6 dB",
          f"min {midi_to_name(min(vals, key=vals.get))} / max {midi_to_name(max(vals, key=vals.get))}")
ys = inst.render([N(69, 0.0, 1.0, 96, "sustain")], seed=2)
d_ss = float(np.median(v) - loudness_curve(ys[: int(0.5 * SR)], 0.1, 0.005)[1].max())
rep.check("staccato vs sustain attack (100 ms max, A4)", round(d_ss, 2), abs(d_ss) <= 3.0, "+-3 dB")

# ---------------------------------------------------------------------------------------------- 3 timbre vs dynamic
cen_oct, level_db = [], []
mono_ok = True
brass120, brass30, fizz120 = [], [], []
for p in [57, 64, 69, 74, 81]:
    cs, ls = [], []
    for vel in (30, 64, 96, 120):
        y = inst.render([N(p, 0.0, 1.6, vel, "sustain")], seed=3)
        seg = y[int(0.3 * SR):int(1.5 * SR)]
        cs.append(spectral_centroid(seg))
        ls.append(lufs_momentary_max(y))
        if vel == 120:
            brass120.append(band_share(seg, 1500, 5000))
            fizz120.append(band_share(seg, 5000, 12000))
        if vel == 30:
            brass30.append(band_share(seg, 1500, 5000))
    mono_ok &= bool(np.all(np.diff(cs) > 0))
    cen_oct.append(np.log2(cs[-1] / cs[0]))
    level_db.append(ls[-1] - ls[0])
    rep.info(f"centroid {midi_to_name(p)} v30/64/96/120 (Hz)", " / ".join(f"{c:.0f}" for c in cs))
rep.check("centroid rises with every dynamic step", mono_ok, mono_ok)
rep.check("centroid rise v30->v120 (octaves, mean)", round(float(np.mean(cen_oct)), 2), np.mean(cen_oct) >= 1.0, ">= 1.0 oct",
          f"min {min(cen_oct):.2f} oct; level rise {np.mean(level_db):.1f} dB")
rep.check("centroid rise v30->v120 (octaves, min)", round(float(np.min(cen_oct)), 2), np.min(cen_oct) >= 0.5, ">= 0.5 oct")
rep.check("brass band 1.5-5 kHz share at v120 (mean)", round(float(np.mean(brass120)), 2), np.mean(brass120) >= -6.0, ">= -6 dB",
          "real ff staccato: -1..-4 dB")
rep.check("brass band 1.5-5 kHz share at v30 (mean)", round(float(np.mean(brass30)), 2), np.mean(brass30) <= -12.0, "<= -12 dB (veiled)")
rep.check("fizz 5-12 kHz share at v120 (max)", round(float(np.max(fizz120)), 2), np.max(fizz120) <= -10.0, "<= -10 dB")

# timbre continuity across the key map: brightness (centroid in harmonic numbers) of neighbouring semitones
solo = Trumpets(players=1)
for vel in (64, 110):
    cs = []
    for p in range(54, 87):
        y = solo.render([N(p, 0.0, 1.0, vel, "sustain")], seed=1)
        cs.append(spectral_centroid(y[int(0.3 * SR):int(0.95 * SR)]))
    j = np.abs(np.diff(np.log2(cs)))
    rep.check(f"timbre continuity v{vel}: max centroid jump between semitones", round(float(j.max()), 2), j.max() <= 0.4,
              "<= 0.4 oct", f"at {midi_to_name(54 + int(np.argmax(j)))}; mean {j.mean():.3f} oct")

# expression crescendo: the timbre follows expr continuously
y = inst.render([N(69, 0.0, 4.0, 127, "sustain", expr=[[0.0, 0.2], [3.5, 1.0], [4.0, 1.0]])], seed=3)
c0 = spectral_centroid(y[int(0.2 * SR):int(0.7 * SR)])
c1 = spectral_centroid(y[int(3.4 * SR):int(3.9 * SR)])
rep.check("crescendo (expr) centroid end/start", round(c1 / c0, 2), c1 / c0 >= 1.8, ">= 1.8", f"{c0:.0f} -> {c1:.0f} Hz")

# ---------------------------------------------------------------------------------------------- 4 no aliasing / fizz
# The steepening's added signal, judged on its own: (a) on a clean synthetic harmonic tone at D6 with every
# harmonic up to 20 kHz, energy away from the harmonics (aliasing would land there) stays numerically tiny;
# (b) on real recordings (breath, room noise), its inharmonic/harmonic ratio is no worse than the source's:
# the pitch-synchronous comb keeps noise x tone intermodulation (grit) out.
from trumpets_dsp import steepen  # noqa: E402

f0 = midi_to_hz(86)
tt = np.arange(int(1.0 * SR)) / SR
tone = sum(np.sin(2 * np.pi * k * f0 * tt + 0.7 * k) / k for k in range(1, int(20000 / f0) + 1))
x = np.stack([tone, tone], axis=1) * 0.1
add = steepen(x, np.ones(len(x)), 1.0, f0, period=np.full(len(x), SR / f0)) - x
r_clean = float(np.max(inharmonic_ratio_bands(add[int(0.1 * SR):int(0.9 * SR)], f0, ((1000, 4000), (4000, 12000), (12000, 23000)))))
rep.check("steepening of a clean D6 tone: no aliasing (inharm/harm)", round(r_clean, 1), r_clean <= -60.0, "<= -60 dB",
          "products of a band-limited square stay below Nyquist")
dif = []
for p in (54, 62, 69, 81, 86):
    e = [N(p, 0.0, 1.2, 120, "sustain", params={"players": 1})]
    xin = Trumpets(brighten=False).render(e, seed=4)[int(0.2 * SR):int(1.2 * SR)].astype(np.float64)
    f0 = midi_to_hz(p)
    add = steepen(xin, np.ones(len(xin)), 1.0, f0, period=np.full(len(xin), SR / f0)) - xin
    bands = [(lo, hi) for lo, hi in ((300, 1000), (1000, 2000), (2000, 4000), (4000, 8000)) if hi > 1.5 * f0]
    ra = inharmonic_ratio_bands(add, f0, bands)
    rb = inharmonic_ratio_bands(xin, f0, bands)
    dif.append(float(np.max(ra - rb)))
rep.check("steepening products: no grit (inharm/harm vs source, max)", round(max(dif), 2), max(dif) <= 1.5, "<= +1.5 dB",
          "per band 0.3-8 kHz, real recordings F#3..D6: " + " ".join(f"{d:+.1f}" for d in dif))

# ---------------------------------------------------------------------------------------------- 5 onset alignment
ons = []
for fam, art, vels in (("sus", "sustain", (50, 100)), ("stac", "staccato", (30, 70, 110))):
    for key in sorted({z.key for z in inst.zones[fam]}):
        p = int(np.clip(key, 54, 86))
        for vel in vels:
            y = Trumpets(players=1).render([N(p, 0.0, 0.6, vel, art)], seed=5)
            ons.append(onset_ms(y))
ons = np.array(ons)
rep.check("onset (-20 dB) latency, every zone and layer: max", float(ons.max()), ons.max() <= 18, "<= 18 ms",
          f"median {np.median(ons):.0f} ms")
rep.check("onset latency spread (p90 - p10)", float(np.percentile(ons, 90) - np.percentile(ons, 10)),
          np.percentile(ons, 90) - np.percentile(ons, 10) <= 10, "<= 10 ms")

# firm attacks at f/ff: time from -20 dB to -3 dB of the first 500 ms (single player, every semitone)
def rise_ms(y):
    m = mono(y)
    k = SR // 1000
    e = 20 * np.log10(np.sqrt((m[: len(m) // k * k].reshape(-1, k) ** 2).mean(axis=1)) + 1e-12)
    pk = e[:500].max()
    return float(np.argmax(e > pk - 3) - np.argmax(e > pk - 20))


rises = np.array([rise_ms(solo.render([N(p, 0.0, 0.8, 110, "sustain")], seed=1)) for p in range(54, 87)])
rep.check("sustain v110 attack rise -20 -> -3 dB (max over the range)", float(rises.max()), rises.max() <= 60, "<= 60 ms",
          f"median {np.median(rises):.0f} ms (the takes bloom up to 258 ms without the firming)")

# vibrato param (off by default): depth and rate
y = Trumpets(players=1).render([N(69, 0.0, 2.5, 96, "sustain", params={"vibrato": 1.0})], seed=1)
m = mono(y)
tr = np.array([_frame_cents(m, midi_to_hz(69), t, 0.03)[0] for t in np.arange(1.0, 2.2, 0.01)])
spec = np.abs(np.fft.rfft((tr - tr.mean()) * np.hanning(len(tr)), 1024))
rate = float(np.fft.rfftfreq(1024, 0.01)[int(np.argmax(spec[5:])) + 5])
depth = float((np.percentile(tr, 95) - np.percentile(tr, 5)) / 2)
rep.check("params.vibrato=1: rate and depth", round(rate, 2), 4.5 <= rate <= 6.0 and 8 <= depth <= 20, "4.5..6 Hz, 8..20 cents",
          f"depth +-{depth:.1f} cents")

# ---------------------------------------------------------------------------------------------- 6 repeated staccato
step = 0.15625                                   # 16ths at 96 bpm
seq = [N(69, 0.5 + k * step, step, 100, "staccato") for k in range(8)]
y = inst.render(seq, seed=6)
m = mono(y)
lat = np.array([attack_ms(y, e.start) for e in seq])
rep.check("repeated 16ths: onset jitter (max - min)", float(lat.max() - lat.min()), lat.max() - lat.min() <= 8, "<= 8 ms",
          f"latencies {lat.astype(int).tolist()} ms")
segs = [m[int((e.start) * SR):int((e.start + 0.06) * SR)] for e in seq]
cors = [float(np.max(signal.correlate(a, b, mode="full")) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))
        for a, b in zip(segs[:-1], segs[1:])]
rep.check("repeated 16ths: consecutive attacks differ (max xcorr)", round(max(cors), 3), max(cors) < 0.97, "< 0.97",
          "round robin + players + jitter: no machine gun")
pk = np.array([20 * np.log10(np.abs(s).max()) for s in segs])
rep.check("repeated 16ths: attack level variation (std)", round(float(pk.std()), 2), 0.15 <= pk.std() <= 2.0, "0.15..2 dB")
y4 = inst.render([N(69, 0.0, 0.625, 100, "staccato")], seed=6)
y16 = inst.render([N(69, 0.0, 0.156, 100, "staccato")], seed=6)
e4 = float(np.sum(mono(y4)[int(0.2 * SR):int(0.5 * SR)] ** 2))
e16 = float(np.sum(mono(y16)[int(0.2 * SR):int(0.5 * SR)] ** 2))
rep.check("staccato 16th is shorter than staccato quarter", round(10 * np.log10((e16 + 1e-20) / e4), 1), e16 < e4 * 0.5, "< -3 dB after 0.2 s")

# ---------------------------------------------------------------------------------------------- 7 a3 section
for p in (62, 69, 74):
    e = [N(p, 0.0, 2.0, 96, "sustain")]
    full = inst.render(e, seed=7)[int(0.2 * SR):int(1.9 * SR)]
    solos = [Trumpets(only_player=j).render(e, seed=7)[int(0.2 * SR):int(1.9 * SR)] for j in range(3)]
    s_db = third_oct_db(full)
    p_db = 10 * np.log10(sum(10 ** (third_oct_db(s) / 10) for s in solos))
    dev = s_db - p_db
    rep.check(f"a3 comb filtering {midi_to_name(p)}: max |sum - power sum| (1/6 oct)", round(float(np.abs(dev).max()), 2),
              np.abs(dev).max() <= 3.0, "<= 3 dB", f"rms {np.sqrt(np.mean(dev ** 2)):.2f} dB")
    x = np.corrcoef(mono(solos[0]), mono(solos[1]))[0, 1]
    rep.info(f"a3 {midi_to_name(p)}: player 1/2 waveform correlation", round(float(x), 3))
# section intonation: the three players' pitch spread over a long a3 note (median over 5 s) and its beat rate
for p, vel in ((64, 50), (74, 100)):
    e = [N(p, 0.0, 6.0, vel, "sustain")]
    trs = np.array([[_frame_cents(mono(Trumpets(only_player=j).render(e, seed=0)), midi_to_hz(p), t, 0.04)[0]
                     for t in np.arange(0.5, 5.5, 0.1)] for j in range(3)])
    spread = float(np.median(trs.max(axis=0) - trs.min(axis=0)))
    rep.check(f"a3 intonation {midi_to_name(p)} v{vel}: players' pitch spread (median)", round(spread, 2), spread <= 6.0,
              "<= 6 cents", "each take's own drift is 85 % removed; personal detune +-1.5..3 c, drift +-1.2 c")
l_a3 = lufs_momentary_max(inst.render([N(69, 0.0, 2.0, 96, "sustain")], seed=7))
l_chord = lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "sustain") for p in (62, 65, 69)], seed=7))
l_solo = lufs_momentary_max(Trumpets(players=1).render([N(69, 0.0, 2.0, 96, "sustain")], seed=7))
rep.check("3-note chord vs a3 unison loudness (section power)", round(l_chord - l_a3, 2), abs(l_chord - l_a3) <= 2.0, "+-2 dB")
rep.check("solo player vs a3 unison", round(l_solo - l_a3, 2), -6.5 <= l_solo - l_a3 <= -3.0, "-6.5..-3 dB (3 players = +4.8 dB)")

# ---------------------------------------------------------------------------------------------- 8 legato
seq = [N(69, 0.2, 0.6, 96, "legato"), N(72, 0.8, 0.6, 96, "legato"), N(74, 1.4, 1.0, 96, "legato")]
y = inst.render(seq, seed=8)
tt, lk = loudness_curve(y, 0.05, 0.005)
for t_j in (0.8, 1.4):
    around = lk[(tt > t_j - 0.12) & (tt < t_j + 0.12)]
    before = lk[(tt > t_j - 0.25) & (tt < t_j - 0.12)].mean()
    dip = float(before - around.min())
    rep.check(f"legato junction t={t_j}: level dip (no gap)", round(dip, 2), dip <= 6.0, "<= 6 dB")
m = mono(y)
c_after = [_frame_cents(m, midi_to_hz(72), t)[0] for t in (0.86, 0.9, 1.0)]
rep.check("legato: new pitch reached within 60 ms", round(float(abs(c_after[0])), 1), abs(c_after[0]) <= 15, "<= 15 cents at +60 ms",
          f"+60/+100/+200 ms: {c_after[0]:+.0f}/{c_after[1]:+.0f}/{c_after[2]:+.0f} c")
leg_c = [click_score(y, t) for t in (0.8, 1.4)]
rep.info("legato junction click scores (dB)", " / ".join(f"{c:.1f}" for c in leg_c))

# ---------------------------------------------------------------------------------------------- 9 marcato
ym = inst.render([N(69, 0.0, 1.5, 100, "marcato")], seed=9)
ysu = inst.render([N(69, 0.0, 1.5, 100, "sustain")], seed=9)
tt, lm = loudness_curve(ym, 0.05, 0.005)
_, ls = loudness_curve(ysu, 0.05, 0.005)
acc = float(lm[tt < 0.15].max() - np.median(lm[(tt > 0.6) & (tt < 1.3)]))
acc_s = float(ls[tt < 0.15].max() - np.median(ls[(tt > 0.6) & (tt < 1.3)]))
rep.check("marcato accent: attack over its own sustain", round(acc, 2), acc >= acc_s + 3.0, f">= sustain's + 3 dB ({acc_s:.1f})")
ca = spectral_centroid(ym[: int(0.12 * SR)])
cs_ = spectral_centroid(ysu[: int(0.12 * SR)])
rep.check("marcato attack brighter than sustain attack", round(ca / cs_, 2), ca / cs_ >= 1.1, ">= 1.1x", f"{cs_:.0f} -> {ca:.0f} Hz")

# ---------------------------------------------------------------------------------------------- 10 release of one-shots
for art in ("staccato", "marcato"):
    y = inst.render([N(69, 0.0, 0.4, 110, art)], seed=10)
    r = release_report(y, 0.4)
    rep.check(f"release {art}: tail reaches silence", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "end < -70 dBFS")
    rep.check(f"release {art}: no re-swell", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "rise < 4 dB")

# ---------------------------------------------------------------------------------------------- 11 playability
for bad, why in (([N(p, 0.0, 1.0, 90, "sustain") for p in (62, 65, 69, 74)], "4-note chord rejected (3 players)"),
                 ([N(53, 0.0, 1.0, 90, "sustain")], "F3 (53) rejected"),
                 ([N(87, 0.0, 1.0, 90, "staccato")], "D#6 (87) rejected"),
                 ([N(69, 0.0, 1.0, 90, "pizzicato")], "pizzicato rejected")):
    try:
        inst.render(bad)
        rep.check(why, False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(why, True, True, "PlayabilityError")
okall = True
for art in inst.ranges:
    for p in (54, 86):
        try:
            inst.render([N(p, 0.0, 0.3, 90, art)])
        except PlayabilityError:
            okall = False
rep.check("every articulation plays F#3 and D6", okall, okall)
y = inst.render([N(69, 0.0, 1.0, 90, "sustain")], seed=1)
y2 = inst.render([N(69, 0.0, 1.0, 90, "sustain")], seed=2)
rep.check("different seed -> different performance", not np.array_equal(y, y2), not np.array_equal(y, y2))

# ---------------------------------------------------------------------------------------------- 12 speed
rng = np.random.default_rng(12)
evs = []
t = 0.0
chords = [(62, 65, 69), (62, 67, 70), (61, 64, 69), (62, 65, 74), (65, 69, 72), (64, 67, 73)]
while t < 30.0:
    ch = chords[int(rng.integers(0, len(chords)))]
    kind = int(rng.integers(0, 3))
    if kind == 0:      # held chord, 1 bar
        evs += [N(p + 3, t, 2.4, 100, "sustain") for p in ch]
        t += 2.5
    elif kind == 1:    # fanfare: repeated staccato triads, 8ths
        for k in range(8):
            evs += [N(p + 3, t + k * 0.3125, 0.3, 105, "staccato") for p in ch]
        t += 2.5
    else:              # a3 legato line
        for k, p in enumerate((74, 77, 76, 74, 73, 74, 81, 79)):
            evs.append(N(p, t + k * 0.3125, 0.3125, 100, "legato"))
        t += 2.5
t0 = time.time()
yy = inst.render(evs, seed=12)
dt = time.time() - t0
rep.check("render speed: 30 s of dense 3-part writing", round(dt, 2), dt < 15.0, "< 15 s (2 min < 60 s)",
          f"{len(evs)} notes, peak {peak_db(yy):.1f} dBFS")

# ---------------------------------------------------------------------------------------------- the one-player ids
_ONE_PROC.wait()
if _ONE_ROWS.exists():
    rep.rows += json.loads(_ONE_ROWS.read_text(encoding="utf-8"))
    _ONE_ROWS.unlink()
else:
    rep.check("trumpet_solo / trumpet_muted checks ran (trumpets_solo_checks.py)", False, False, "rows written",
              f"exit code {_ONE_PROC.returncode}")

rep.finish(HERE / "test_results.json")
