"""Measurements of the one-player trombones (the numbers in README.md). Run from the repo root:

    python music/instruments/trombones/trombones_solo_measure.py       (about 6 minutes, 2 processes)

Writes solo_measurements.json: for trombone_alto, trombone_tenor and trombone_bass
  velocity_tables   momentary-max loudness (LUFS) at 19 velocities from 20 to 127 in three registers (25 %, 50 %
                    and 75 % of the range), sustain (2 s) and staccato (0.25 s)
  every_semitone    the same 19 velocities at EVERY semitone: the smallest step of loudness between two
                    neighbouring velocities, and where it is
  ff                sustained ff (velocity 121) against the same id's real ff short notes, 3-5 and 5-8 kHz
                    (bands scaled with the formant shift), with and without the shock partials
  formant           the spectral envelope's shift against the tenor (semitones) and the centroid ratio
  attack            time to -3 dB of the body, with and without the tongue
  length, repeats   a 1.2 s note against a 2 s note; the spread of twelve repeated ff quarter notes
  pitch             worst deviation over every semitone
The functions here are also what test_trombones.py measures with. All spectra are per-channel POWER averages:
the two microphones of the recordings are out of phase above about 2 kHz and a mono sum reads 3 to 8 dB low there.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402
from core.analysis import loudness_curve, lufs_momentary_max, measure_f0  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

SOLO_IDS = ("trombone_alto", "trombone_tenor", "trombone_bass")
VELOCITIES = [20, 26, 32, 38, 44, 50, 56, 62, 68, 74, 80, 86, 92, 98, 104, 110, 116, 122, 127]
OUT = HERE / "solo_measurements.json"


# ------------------------------------------------------------------------------------------ spectra
def spectrum(y: np.ndarray, t0: float = 0.3, t1: float = 1.8) -> tuple[np.ndarray, np.ndarray]:
    """(f, P): Welch power spectrum of y[t0:t1], the channels' powers averaged."""
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    seg = y[int(t0 * SR): int(t1 * SR)]
    f, P = signal.welch(seg, SR, nperseg=min(8192, len(seg)), axis=0)
    return f, P.mean(axis=1)


def band_share_db(y, lo, hi, t0=0.3, t1=1.8) -> float:
    f, P = spectrum(y, t0, t1)
    return float(10 * np.log10(P[(f >= lo) & (f < hi)].sum() / (P.sum() + 1e-30) + 1e-30))


def centroid(y, t0=0.3, t1=1.8) -> float:
    f, P = spectrum(y, t0, t1)
    return float((f * P).sum() / (P.sum() + 1e-30))


def harmonic_levels(y: np.ndarray, f0: float, t0: float, t1: float, fmax: float = 6000.0) -> np.ndarray:
    """Level of every harmonic of f0 up to fmax in y[t0:t1], dB re the segment's total power."""
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    seg = y[int(t0 * SR): int(t1 * SR)]
    n = len(seg)
    S = (np.abs(np.fft.rfft(seg * np.hanning(n)[:, None], 4 * n, axis=0)) ** 2).mean(axis=1)
    f = np.fft.rfftfreq(4 * n, 1 / SR)
    tot = S.sum() + 1e-30
    K = int(fmax // f0)
    return np.asarray([10 * np.log10(S[(f > k * f0 * 0.985) & (f < k * f0 * 1.015)].sum() / tot + 1e-12) for k in range(1, K + 1)])


def hnr_db(y, f0: float, lo: float, hi: float, t0=0.3, t1=1.8) -> float:
    """Energy at the harmonics of f0 (within 4 % of f0, at least 12 Hz) against the energy between them, scaled to
    the same bandwidth, inside lo..hi Hz."""
    y = np.asarray(y, dtype=np.float64)
    seg = y[int(t0 * SR): int(t1 * SR)]
    n = len(seg)
    S = (np.abs(np.fft.rfft(seg * np.hanning(n)[:, None], axis=0)) ** 2).mean(axis=1)
    f = np.fft.rfftfreq(n, 1 / SR)
    sel = (f >= lo) & (f < hi)
    near = np.abs(f - np.round(f / f0) * f0) < max(12.0, 0.04 * f0)
    h = S[sel & near].sum()
    nz = S[sel & ~near].sum() * (near[sel].sum() / max(1, (~near)[sel].sum()))       # noise scaled to the same width
    return float(10 * np.log10((h + 1e-30) / (nz + 1e-30)))


def attack_time(y, down: float = 3.0, body=(0.5, 1.0)) -> tuple[float, float]:
    """(seconds from the note's start to within `down` dB of the body's level, overshoot of the start over the
    body in dB); loudness in 30 ms windows."""
    tt, lk = loudness_curve(y, 0.03, 0.002)
    b = float(np.median(lk[(tt > body[0]) & (tt < body[1])]))
    seg = lk[tt < 0.45]
    hit = seg > b - down
    return (float(tt[np.argmax(hit)]) if hit.any() else 9.0), float(seg.max() - b)


# ------------------------------------------------------------------------------------------ formants
ENV_GRID = np.geomspace(150.0, 6000.0, 33)          # 1/6 octave


def pooled_envelope(inst, pitches, vel: float = 84.0) -> np.ndarray:
    """The instrument's spectral envelope on ENV_GRID: median harmonic level (dB re total) against frequency
    over the given notes (sustain). Harmonics under -65 dB are noise and left out."""
    lf, lv = [], []
    for p in pitches:
        y = inst.render([NE(p, 0.0, 2.0, vel, "sustain")], seed=3)
        f0 = midi_to_hz(p)
        e = harmonic_levels(y, f0, 0.3, 1.8, 6500.0)
        fk = f0 * np.arange(1, len(e) + 1)
        ok = e > -65.0
        lf += list(np.log(fk[ok]))
        lv += list(e[ok])
    lf, lv = np.asarray(lf), np.asarray(lv)
    g = np.log(ENV_GRID)
    half = 0.75 * (g[1] - g[0])
    out = np.full(len(g), np.nan)
    for i, c in enumerate(g):
        sel = np.abs(lf - c) <= half
        if sel.sum() >= 3:
            out[i] = np.median(lv[sel])
    ok = np.isfinite(out)
    out = np.interp(g, g[ok], out[ok])
    return np.convolve(np.pad(out, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")


def envelope_shift(curve: np.ndarray, ref: np.ndarray) -> float:
    """Semitones by which `curve` is `ref` moved along the frequency axis (least squares over -8..+8 in
    steps of 0.25, the mean level removed): +3 means the formants sit a minor third higher."""
    g = np.log2(ENV_GRID)
    best = (1e9, 0.0)
    for s in np.arange(-8.0, 8.01, 0.25):
        moved = np.interp(g - s / 12.0, g, ref, left=np.nan, right=np.nan)
        ok = np.isfinite(moved)
        if ok.sum() < 12:
            continue
        d = (curve - moved)[ok]
        err = float(np.sqrt(np.mean((d - d.mean()) ** 2)))
        if err < best[0]:
            best = (err, float(s))
    return best[1]


# ------------------------------------------------------------------------------------------ ff
def ff_residual(inst, p: int, shift_st: float, vel: float = 121.0) -> list[float]:
    """Sustained ff against the id's own real ff short note at the same pitch: share of 3-5 and 5-8 kHz (both
    bands scaled with the formant shift) in the sustain's body (0.3..1.8 s) minus the same share in the short
    note's body (60..260 ms)."""
    r = 2.0 ** (shift_st / 12.0)
    ys = inst.render([NE(p, 0.0, 2.0, vel, "sustain")], seed=3)
    yk = inst.render([NE(p, 0.0, 0.5, vel, "staccato")], seed=3)
    out = []
    for lo, hi in ((3000, 5000), (5000, 8000)):
        out.append(round(band_share_db(ys, lo * r, hi * r) - band_share_db(yk, lo * r, hi * r, 0.06, 0.26), 1))
    return out


# ------------------------------------------------------------------------------------------ the tables
def loudness(inst, p: int, vel: float, art: str, dur: float) -> float:
    return lufs_momentary_max(inst.render([NE(p, 0.0, dur, vel, art)], seed=1))


def measure_id(sid: str) -> dict:
    sys.path.insert(0, str(HERE.parents[1]))
    from core.registry import create
    inst = create(sid)
    sp = inst.spec
    lo, hi = sp.lo, sp.hi
    res: dict = {"range": [lo, hi], "formant_shift_st": sp.shift}
    # velocity -> loudness, three registers
    reg = sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)})
    tables = {}
    every = {}
    for art, dur in (("sustain", 2.0), ("staccato", 0.25)):
        rows = {p: [round(loudness(inst, p, v, art, dur), 2) for v in VELOCITIES] for p in range(lo, hi + 1)}
        tables[art] = {midi_to_name(p): rows[p] for p in reg}
        steps = [(rows[p][i + 1] - rows[p][i], p, VELOCITIES[i], VELOCITIES[i + 1]) for p in rows for i in range(len(VELOCITIES) - 1)]
        w = min(steps)
        v96 = [loudness(inst, p, 96, art, dur) for p in range(lo, hi + 1)]
        every[art] = {"smallest_step_db": round(w[0], 2), "at": f"{midi_to_name(w[1])} velocity {w[2]} -> {w[3]}",
                      "monotonic": bool(w[0] > 0.0), "semitones": hi - lo + 1,
                      "range_db_v20_v127": [round(min(r[-1] - r[0] for r in rows.values()), 1), round(max(r[-1] - r[0] for r in rows.values()), 1)],
                      "v96_lufs_min_median_max": [round(float(np.min(v96)), 2), round(float(np.median(v96)), 2), round(float(np.max(v96)), 2)]}
        print(f"{sid} {art}: smallest step {w[0]:+.2f} dB at {every[art]['at']}; vel 96 {every[art]['v96_lufs_min_median_max']}", flush=True)
    res["velocity_tables"] = {"velocities": VELOCITIES, **tables}
    res["every_semitone"] = every
    # ff: sustain against the real ff short notes
    ff = {}
    for use in (True, False):
        inst.use_shock = use
        rows = {midi_to_name(p): ff_residual(inst, p, sp.shift) for p in range(lo, hi + 1, 2)}
        v = np.asarray(list(rows.values()))
        ff["with_shock_partials" if use else "without"] = {
            "per_note_3_5k_5_8k_db": rows, "median_db": [round(float(x), 1) for x in np.median(v, axis=0)],
            "worst_db": [round(float(x), 1) for x in v.min(axis=0)]}
    inst.use_shock = True
    res["ff_sustain_minus_ff_short"] = ff
    # brightness against velocity at the 50 % register
    mid = reg[1]
    res["centroid_hz_by_velocity"] = {str(v): round(centroid(inst.render([NE(mid, 0.0, 2.0, v, "sustain")], seed=3)))
                                      for v in (30, 60, 96, 110, 121, 127)}
    res["centroid_note"] = midi_to_name(mid)
    # attack
    att = {}
    for use in (True, False):
        inst.use_tongue = use
        row = {}
        for vel in (60, 96, 121):
            ts, t6 = [], []
            for p in range(lo, hi + 1, 2):
                for rr in (0, 1):
                    inst._force_rr = rr
                    y = inst.render([NE(p, 0.0, 1.2, vel, "sustain")], seed=3)
                    ts.append(attack_time(y)[0])
                    t6.append(attack_time(y, 6.0)[0])
            row[str(vel)] = {"median_ms": round(float(np.median(ts)) * 1000), "max_ms": round(float(np.max(ts)) * 1000),
                             "to_minus_6_db_max_ms": round(float(np.max(t6)) * 1000)}
        att["with_tongue" if use else "without"] = row
    inst.use_tongue = True
    res["attack_to_minus_3_db"] = att
    # does a note's loudness depend on its length? 1.2 s against 2 s, every other semitone, both round robins
    dd = []
    for p in range(lo, hi + 1, 2):
        for vel in (25, 46, 66, 89, 114):
            for rr in (0, 1):
                inst._force_rr = rr
                dd.append(lufs_momentary_max(inst.render([NE(p, 0.0, 1.2, vel, "sustain")], seed=1))
                          - lufs_momentary_max(inst.render([NE(p, 0.0, 2.0, vel, "sustain")], seed=1)))
    inst._force_rr = None
    res["loudness_1p2_s_minus_2_s_db"] = {"median": round(float(np.median(dd)), 2), "min": round(float(np.min(dd)), 2),
                                          "max": round(float(np.max(dd)), 2), "notes": len(dd)}
    # repeated ff quarter notes (the finale's tempo): how even are their peaks over the round robins
    q = 60.0 / 168.0
    sp_db = []
    for p in range(lo + 2, hi + 1, 5):
        ev = [NE(p, 0.2 + k * q, q * 0.92, 121, "sustain") for k in range(12)]
        tt, lk = loudness_curve(inst.render(ev, seed=4), 0.1, 0.01)
        pk = [lk[(tt >= e.start) & (tt < e.end)].max() for e in ev]
        sp_db.append(max(pk) - min(pk))
    res["repeated_ff_quarters_peak_spread_db"] = {"median": round(float(np.median(sp_db)), 2), "max": round(float(np.max(sp_db)), 2),
                                                  "pitches": len(sp_db)}
    # pitch
    worst = {}
    for art in ("sustain", "legato", "marcato", "staccato"):
        cs = []
        for p in range(lo, hi + 1):
            y = inst.render([NE(p, 0.0, 2.0, 96, art)], seed=1)
            t0, t1 = (0.03, 0.6) if art == "staccato" else (0.12, 2.0)
            cs.append(abs(measure_f0(y, midi_to_hz(p), t0=t0, t1=min(t1, len(y) / SR))["cents"]))
        worst[art] = round(float(max(cs)), 2)
    res["pitch_worst_cents_every_semitone"] = worst
    print(sid, "done", flush=True)
    return res


def main() -> None:
    sys.path.insert(0, str(HERE.parents[1]))
    from core.registry import create
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = dict(zip(SOLO_IDS, ex.map(measure_id, SOLO_IDS)))
    # formants: all three on the pitches they share
    insts = {sid: create(sid) for sid in SOLO_IDS}
    lo = max(i.spec.lo for i in insts.values())
    hi = min(i.spec.hi for i in insts.values())
    ps = list(range(lo, hi + 1, 2))
    env = {sid: pooled_envelope(insts[sid], ps) for sid in SOLO_IDS}
    cen = {sid: np.asarray([centroid(insts[sid].render([NE(p, 0.0, 2.0, 96, "sustain")], seed=3)) for p in ps]) for sid in SOLO_IDS}
    form = {"notes": f"{midi_to_name(lo)}..{midi_to_name(hi)} every 2 semitones, velocity 84 (envelope) and 96 (centroid)"}
    for sid in SOLO_IDS:
        form[sid] = {"envelope_shift_vs_tenor_st": envelope_shift(env[sid], env["trombone_tenor"]),
                     "centroid_ratio_vs_tenor_median": round(float(np.median(cen[sid] / cen["trombone_tenor"])), 3)}
    out = {"about": "written by trombones_solo_measure.py; loudness = momentary-max LUFS of one dry note",
           "formant": form, **res}
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")
    print("wrote", OUT)
    print(json.dumps(form, indent=1))


if __name__ == "__main__":
    main()
