"""Measurement report for the README (the numbers behind the self-critique and the iteration log).

    python music/instruments/choir/choir_report.py [tag]      # prints a table, writes _work/report_<tag>.json

Measures: long-term spectrum (third-octave, "aah" mf) against the target curves per part, brightness vs
dynamic (alpha ratio), singer's formant level, vowel colour (ooh vs aah), breathiness (HNR 2-5 kHz),
legato glide time and level dip, sustain envelope fluctuation (choral beating), stereo correlation,
loudness consistency, dynamic range, headroom, render speed.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max, peak_db  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

import choir_analysis as CA  # noqa: E402
from instrument import Choir  # noqa: E402

CENT = [3150, 4000, 5000, 6300, 8000, 10000, 12500]
TARGET = {"M": [-22, -32, -39, -45, -52, -60, -68], "F": [-27, -33, -38, -44, -51, -58, -66]}
PITCHES = {"B": (43, 48, 55), "T": (50, 57, 64), "A": (57, 64, 70), "S": (64, 72, 79)}


def thirdoct(y):
    f, L = CA.ltas_db(y, 8192)
    P = 10 ** (L / 10)
    allc = [250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500] + CENT
    out = []
    for c in allc:
        s = (f >= c * 2 ** (-1 / 6)) & (f < c * 2 ** (1 / 6))
        out.append(P[s].mean() * s.sum())
    return np.array(out)


def env_db(m, w):
    n = int(w * SR)
    k = len(m) // n
    return 20 * np.log10(np.sqrt((m[:k * n].reshape(k, n) ** 2).mean(axis=1)) + 1e-12)


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "now"
    c = Choir()
    R: dict = {}
    # long-term spectrum vs target
    for part, ps in PITCHES.items():
        acc = []
        for p in ps:
            y = c.render([NoteEvent(p, 0, 3.0, 80, "aah", params={"part": part})], seed=p)
            acc.append(thirdoct(y[24000:144000]))
        m = 10 * np.log10(np.mean(acc, axis=0))
        m -= m.max()
        hf = m[-len(CENT):]
        tgt = np.array(TARGET["M" if part in "BT" else "F"])
        R[f"ltas_{part}"] = [round(float(v), 1) for v in hf]
        R[f"ltas_err_rms_{part}"] = round(float(np.sqrt(np.mean((hf - tgt) ** 2))), 1)
    # brightness, singer's formant, vowel colour, HNR
    for part, p in (("T", 55), ("A", 64)):
        a = {}
        for vel in (30, 80, 120):
            y = c.render([NoteEvent(p, 0, 2.5, vel, "aah", params={"part": part})], seed=8)[24000:]
            a[vel] = (CA.alpha_ratio(y), CA.singer_formant_db(y))
        yo = c.render([NoteEvent(p, 0, 2.5, 80, "ooh", params={"part": part})], seed=8)[24000:]
        R[f"alpha_pp_mf_ff_{part}"] = [round(a[v][0], 1) for v in (30, 80, 120)]
        R[f"singer_formant_pp_mf_ff_{part}"] = [round(a[v][1], 1) for v in (30, 80, 120)]
        R[f"alpha_ooh_minus_aah_mf_{part}"] = round(CA.alpha_ratio(yo) - a[80][0], 1)
    clean = Choir(singers=1, variation=0, vibrato=0)
    R["hnr_2_5k_pp_mf_ff"] = [round(CA.hnr_db(clean.render([NoteEvent(57, 0, 2.0, v, "aah", params={"part": "T"})], seed=9),
                                              midi_to_hz(57), fmin=2000.0, fmax=5000.0), 1) for v in (30, 80, 120)]
    # legato
    seq = [NoteEvent(57, 0.3, 1.2, 90, "legato"), NoteEvent(62, 1.5, 1.2, 90, "legato")]
    yg = Choir(vibrato=0).render(seq, seed=14)
    t, c1, _ = CA.f0_track(yg, midi_to_hz(57))
    t2, c2, _ = CA.f0_track(yg, midi_to_hz(62))
    track = np.where(t < 1.5, c1, c2 + 500.0)
    sel = (t > 1.2) & (t < 1.8)
    tt, cc = t[sel], np.convolve(track[sel], np.ones(5) / 5, "same")
    try:
        R["legato_glide_10_90_ms"] = round(float((tt[np.nonzero(cc > 450)[0][0]] - tt[np.nonzero(cc > 50)[0][0]]) * 1000), 0)
    except IndexError:
        R["legato_glide_10_90_ms"] = None
    dips = []
    for s in range(4):
        y = c.render(seq, seed=14 + s)
        e = env_db(y.mean(axis=1), 0.05)
        j = int(1.5 / 0.05)
        dips.append(float(np.median(np.concatenate([e[j - 8:j - 3], e[j + 3:j + 8]])) - e[j - 2:j + 3].min()))
    R["legato_dip_db_mean_max"] = [round(float(np.mean(dips)), 2), round(float(np.max(dips)), 2)]
    # sustain envelope fluctuation (choral beating)
    for art, p in (("aah", 48), ("aah", 67), ("mmm", 60), ("ooh", 72)):
        sd10, sd50 = [], []
        for s in range(3):
            y = c.render([NoteEvent(p, 0, 3.0, 90, art)], seed=s)[int(0.8 * SR):int(2.9 * SR), 0]
            sd10.append(np.std(env_db(y, 0.01)))
            sd50.append(np.std(env_db(y, 0.05)))
        R[f"env_std_10ms_50ms_{art}{p}"] = [round(float(np.mean(sd10)), 2), round(float(np.mean(sd50)), 2)]
    # stereo
    y = c.render([NoteEvent(p, 0.0, 3.0, 90, "aah") for p in (45, 57, 62, 69)], seed=13)[24000:144000]
    ic = CA.icc(y)
    R["icc_full_low_mid_high"] = [round(ic[k], 2) for k in ("full", "100-500", "500-2000", "2000-8000")]
    # loudness consistency / dynamics / headroom
    for art in ("aah", "ooh", "mmm"):
        top = 79 if art == "mmm" else 83
        v = [lufs_momentary_max(c.render([NoteEvent(p, 0, 2.0, 96, art)], seed=2)) for p in range(40, top + 1, 3)]
        R[f"loudness_{art}_median_spread"] = [round(float(np.median(v)), 1), round(float(np.ptp(v)), 1)]
    ys = c.render([NoteEvent(62, 0, 2.0, 30, "aah")], seed=3)
    yl = c.render([NoteEvent(62, 0, 2.0, 120, "aah")], seed=3)
    R["dyn_range_30_120_db"] = round(lufs_momentary_max(yl) - lufs_momentary_max(ys), 1)
    chord = [NoteEvent(p, 0.0, 2.0, 127, "aah") for p in (50, 57, 62, 66, 69, 74, 78, 81)]
    R["peak_8_voice_ff_dbfs"] = round(peak_db(c.render(chord, seed=4)), 2)
    # speed: 20 s of 8 sustained voices
    evs = [NoteEvent(45 + 4 * k, 0.0, 20.0, 80, "aah", expr=[[0, 0.5], [20, 1.0]]) for k in range(8)]
    t0 = time.time()
    c.render(evs, seed=1)
    R["render_s_per_min_8_voices"] = round((time.time() - t0) * 3.0, 1)
    (HERE / "_work").mkdir(exist_ok=True)
    (HERE / "_work" / f"report_{tag}.json").write_text(json.dumps(R, indent=1), encoding="utf-8", newline="\n")
    for k, v in R.items():
        print(f"{k:36s} {v}")


if __name__ == "__main__":
    main()
