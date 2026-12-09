"""Measure every VSCO 2 CE trumpet sample we use and write calibration.json.

Per sample:
  root      sounding pitch (MIDI, fractional): SFZ pitch_keycenter corrected by the measured f0
  start     seconds to skip so that every attack reaches -20 dB (re. its first-300-ms peak) ONSET_LAT after
            the note-on, and -12 dB no later than LAT12: crisp, on-time attacks whatever silence, breath or
            slow swell the recording has in front
  gain_db   trim that brings the sample to the same loudness (sustain: momentary max over the first 2 s;
            staccato: max loudness of a 100 ms window) -> velocity alone sets the level
  loop_a/b  (sustain) a steady stretch, used only when a note outlasts the recording
  sus_end   (sustain) where the player stops in the recording (the sample's own release starts)
  tilt_db   high-shelf gain (at 2.5 x f0) that moves the zone's brightness 80 % of the way to a smooth
            fit across the key map (one recording session's per-note timbre jumps become gentle)
  c_t, cmap the zone's target brightness (log2 of centroid / f0) and its brightness under every shelf gain
            in cmap_g: the renderer morphs one recorded layer towards the next with that shelf instead of
            mixing two recordings of the same pitch (which phase-cancel: up to 0.8 octave of centroid
            difference between neighbouring semitones at mf)
  track_long (sustain) the take's intonation over its whole length (20 ms steps), most of it is removed
  att_gain  (sustain) dB that turn the recording's slow bloom into a firm attack (applied at f..ff only)
  track     pitch track of the attack (cents re. root, every 5 ms from `start`, frame centres +12.5 ms):
            the renderer flattens most of the attack scoop with it (low staccatos swoop -90 -> +50 cents)

Run:  python music/instruments/trumpets/trumpets_calib.py      (rewrites calibration.json; ~20 s)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import numpy as np  # noqa: E402
from scipy import signal  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import loudness_curve, measure_f0, spectral_centroid  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.sfz import parse_sfz  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

sys.path.insert(0, str(HERE))
from trumpets_dsp import svf_highshelf  # noqa: E402

CAL_PATH = HERE / "calibration.json"
ONSET_LAT = 0.006            # s from note-on to the -20 dB point of the attack (all samples)
LAT12 = {"sus": 0.014, "stac": 0.010}   # s, latest -12 dB point (perceived attack) after note-on
SUS_TARGET = -16.0           # LUFS momentary max (first 2 s) of every sustain sample after trim
STAC_TARGET = -16.0          # LUFS max of 100 ms windows of every staccato sample after trim
SOURCES = {                  # articulation family -> SFZ file, layer name -> dynamic position (0..1)
    "sus": ("TrumpetSus.sfz", {"v1": 0.30, "v3": 0.72}),
    "stac": ("TrumpetStac.sfz", {"v1": 0.25, "v2": 0.52, "v3": 0.80}),
}


def env_db(m: np.ndarray, w: float = 0.001) -> np.ndarray:
    k = int(w * SR)
    nf = len(m) // k
    e = np.sqrt((m[: nf * k].reshape(nf, k) ** 2).mean(axis=1) + 1e-20)
    return 20 * np.log10(e)


def f0_harmonic_sum(m: np.ndarray, f_nom: float, t0: float, t1: float, nh: int = 8, search: float = 100.0) -> float:
    """Cents re f_nom. Every harmonic's magnitude (normalised per harmonic) is summed along a fine grid of
    candidate f0s: the higher harmonics sharpen the estimate, so it works on 130 ms staccato notes too."""
    seg = m[int(t0 * SR):int(t1 * SR)]
    seg = (seg - seg.mean()) * np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 16)))
    S = np.abs(np.fft.rfft(seg, nfft))
    df = SR / nfft
    grid = np.arange(-search, search + 0.01, 0.2)
    score = np.zeros_like(grid)
    for k in range(1, nh + 1):
        f = k * f_nom * 2 ** (grid / 1200)
        if f[-1] > 12000:
            break
        v = np.interp(f / df, np.arange(len(S)), S)
        if v.max() <= 0:
            continue
        score += v / v.max()
    return float(grid[int(np.argmax(score))])


def _frame_cents(m: np.ndarray, f_nom: float, t: float, win: float = 0.025) -> tuple[float, float]:
    """One YIN-style frame: lag of the smallest normalised squared difference within +-1 semitone of the
    nominal period (parabolic interpolation). Returns (cents, aperiodicity 0..2)."""
    T = SR / f_nom
    W = int(win * SR)
    seg = m[int(t * SR):int(t * SR) + W + int(T * 1.07) + 2]
    lags = np.arange(int(T * 0.94), int(T * 1.06) + 2)
    if len(seg) < W + lags[-1] + 1:
        return 0.0, 2.0
    d = np.array([np.sum((seg[:W] - seg[l:l + W]) ** 2) for l in lags]) / (np.sum(seg[:W] ** 2) + 1e-20)
    i = int(np.argmin(d))
    p = 0.0
    if 0 < i < len(d) - 1:
        a, b, c = d[i - 1], d[i], d[i + 1]
        if a - 2 * b + c != 0:
            p = 0.5 * (a - c) / (a - 2 * b + c)
    return float(1200 * np.log2((SR / (lags[i] + p)) / f_nom)), float(d[i])


def f0_energy_weighted(m: np.ndarray, f_nom: float, t0: float, t1: float) -> float:
    """Cents re f_nom of a short note whose pitch moves (brass staccato starts flat and rises): 25 ms frames
    every 5 ms, each frame's pitch weighted by its energy (periodic frames only, frames > -20 dB). This is
    what the ear hears as the note's pitch; an FFT over the whole note smears the glide and the room tail."""
    cs, ws = [], []
    for t in np.arange(t0, t1, 0.005):
        c, ap = _frame_cents(m, f_nom, t)
        e = float(np.mean(m[int(t * SR):int((t + 0.025) * SR)] ** 2))
        cs.append(c)
        ws.append(e if ap < 0.2 else 0.0)
    cs, ws = np.array(cs), np.array(ws)
    ws[ws < ws.max() * 0.01] = 0.0
    return float(np.sum(cs * ws) / np.sum(ws))


def pitch_track(m: np.ndarray, f_nom: float, start: float, length: float, dt: float = 0.005) -> np.ndarray:
    """Cents re f_nom every dt from `start` (frame centres at start + k*dt + 12.5 ms). Aperiodic or quiet
    frames (> 30 dB under the loudest) are filled from their reliable neighbours; 5-frame median."""
    ts = start + np.arange(int(length / dt)) * dt
    cs, ok, es = [], [], []
    for t in ts:
        c, ap = _frame_cents(m, f_nom, t)
        cs.append(c)
        es.append(float(np.mean(m[int(t * SR):int((t + 0.025) * SR)] ** 2)) + 1e-20)
        ok.append(ap < 0.25)
    cs, ok, es = np.array(cs), np.array(ok), np.array(es)
    ok &= es > es.max() * 1e-3
    if ok.sum() < 3:
        return np.zeros(len(ts))
    idx = np.arange(len(ts))
    filled = np.interp(idx, idx[ok], cs[ok])
    from scipy.ndimage import median_filter
    return median_filter(filled, size=5, mode="nearest")


def long_track(m: np.ndarray, f_nom: float, start: float, end: float, cents: float, dt: float = 0.02) -> list[float]:
    """The take's intonation over its whole length (cents re. the calibrated root, every 20 ms from `start`,
    frame centres +20 ms): 40 ms frames, 5-frame median, 7-frame mean. Players drift 5-10 cents over a long
    note and soft takes wobble; the renderer removes most of it (a section tunes to itself)."""
    ts = np.arange(start, max(start + 0.1, end - 0.06), dt)
    cs, ok = [], []
    for t in ts:
        c, ap = _frame_cents(m, f_nom, t, 0.04)
        cs.append(c)
        ok.append(ap < 0.3)
    cs, ok = np.array(cs), np.array(ok)
    if ok.sum() < 3:
        return [0.0] * len(ts)
    idx = np.arange(len(ts))
    filled = np.interp(idx, idx[ok], cs[ok])
    from scipy.ndimage import median_filter, uniform_filter1d
    sm = uniform_filter1d(median_filter(filled, size=5, mode="nearest"), 7, mode="nearest")
    return [round(float(v - cents), 1) for v in sm]


def attack_gain(m: np.ndarray, start: float, dt: float = 0.005, length: float = 0.6) -> list[float]:
    """dB to add over the first `length` s (every dt from `start`) so the attack reaches the note's steady
    level like a firm f/ff tongued attack: target = steady - 18 dB * exp(-t / 10 ms) (within 1 dB after
    30 ms), never cutting, at most +8 dB, smoothed. Recordings that bloom for 100-250 ms (sustain takes
    played with a soft start) are filled in; the renderer applies it in proportion to the dynamic (f..ff)."""
    k = int(0.01 * SR)
    x = m[int(start * SR):]
    e2 = np.convolve(x ** 2, np.ones(k) / k, mode="same")
    env = 10 * np.log10(e2 + 1e-20)
    steady = float(np.median(env[int(0.4 * SR):int(1.2 * SR)]))
    ts = np.arange(int(length / dt)) * dt
    ev = env[(ts * SR).astype(int)]
    tgt = steady - 18.0 * np.exp(-ts / 0.010)
    g = np.clip(tgt - ev, 0.0, 8.0)
    g = np.convolve(np.pad(g, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    return [round(float(v), 2) for v in g]


def measure_file(path: Path, key: int, fam: str) -> dict:
    x = load_sample(path).astype(np.float64)
    m = x.mean(axis=1)
    e = env_db(m)                                   # 1 ms frames
    floor = float(np.median(e[:3]))
    rough = int(np.argmax(e > max(floor + 15, e.max() - 45)))
    pk = float(e[rough:rough + 300].max())
    t36 = int(np.argmax(e[rough:] > pk - 36)) + rough
    t20 = int(np.argmax(e[rough:] > pk - 20)) + rough
    t12 = int(np.argmax(e[rough:] > pk - 12)) + rough
    t3 = int(np.argmax(e[rough:] > pk - 3)) + rough
    # -20 dB at ONSET_LAT, but a slow swell is trimmed so that -12 dB comes no later than LAT12[fam]
    start = max(0.0, t20 / 1000.0 - ONSET_LAT, t12 / 1000.0 - LAT12[fam])
    f_nom = midi_to_hz(key)
    if fam == "sus":
        t0, t1 = t20 / 1000 + 0.35, t20 / 1000 + 1.6
        mf = measure_f0(x, f_nom, t0=t0, t1=t1)
        cents = mf["cents"]
        cents_h = f0_harmonic_sum(m, f_nom, t0, t1)
    else:
        t0, t1 = t20 / 1000 + 0.025, t20 / 1000 + 0.16
        cents_h = f0_harmonic_sum(m, f_nom, t0, t1)
        cents = f0_energy_weighted(m, f_nom, t20 / 1000 + 0.015, t20 / 1000 + 0.4)
    y = x[int(start * SR):]
    if fam == "sus":
        loud = float(loudness_curve(y[: int(2.0 * SR)], 0.4, 0.02)[1].max())
        target = SUS_TARGET
    else:
        loud = float(loudness_curve(y[: int(0.6 * SR)], 0.1, 0.005)[1].max())
        target = STAC_TARGET
    rec = {"start": round(start, 4), "t36_ms": t36 - t20, "t12_ms": t12 - t20, "rise_ms": t3 - t20, "cents": round(cents, 2),
           "cents_h": round(cents_h, 2), "loud": round(loud, 2), "gain_db": round(target - loud, 2),
           "len": round(len(x) / SR, 3),
           "centroid": round(spectral_centroid(x[int((t20 / 1000 + 0.05) * SR):int((t20 / 1000 + (1.0 if fam == 'sus' else 0.2)) * SR)]), 0)}
    trk = pitch_track(m, f_nom, start, 0.6 if fam == "sus" else 0.5) - cents
    rec["track"] = [round(float(v), 1) for v in trk]
    if fam == "sus":
        # steady level: median of 50 ms frames between 0.5 s and the end of the sustain
        e50 = env_db(m, 0.05)
        i0 = int((start + 0.5) / 0.05)
        body = e50[i0:]
        lvl = float(np.median(body[: max(4, int(len(body) * 0.6))]))
        above = np.nonzero(e50 > lvl - 8)[0]
        sus_end = float(above[-1] * 0.05) if len(above) else len(x) / SR
        a = start + 0.6
        b = max(a + 0.8, sus_end - 0.35)
        rec.update({"sus_end": round(sus_end, 3), "loop_a": round(a, 3), "loop_b": round(b, 3)})
        rec["att_gain"] = attack_gain(m, start)
        rec["track_long"] = long_track(m, f_nom, start, min(len(x) / SR, sus_end + 0.2), cents)
    return rec


def _steady(x: np.ndarray, z: dict, fam: str) -> np.ndarray:
    a = z["start"] + (0.4 if fam == "sus" else 0.02)
    b = z["start"] + (1.6 if fam == "sus" else 0.2)
    seg = x[int(a * SR):int(b * SR)].astype(np.float64)
    f0 = midi_to_hz(z["root"])
    return signal.sosfilt(signal.butter(4, 0.65 * f0, "high", fs=SR, output="sos"), seg, axis=0)


def _cen_harm(seg: np.ndarray, f0: float) -> float:
    """Spectral centroid in harmonic numbers (log2), the measure of brightness that is fair across pitch."""
    return float(np.log2(spectral_centroid(seg) / f0))


CMAP_G = np.arange(-18.0, 18.01, 1.5)      # shelf gains of the stored centroid maps (dB)


def tilt_match(cal: dict, alpha: float = 0.8) -> None:
    """Timbre continuity across the key map: per family and layer, fit log2(centroid/f0) of the zones'
    steady parts with a quadratic in pitch and give every zone a high shelf (at 2.5 x f0) that moves it
    `alpha` of the way to the fit. Stored as zone['tilt_db']."""
    lib = library(cal["library"])
    for fam, zs in cal["zones"].items():
        for lay in sorted({z["layer"] for z in zs}):
            group = [z for z in zs if z["layer"] == lay]
            segs = [_steady(load_sample(lib / z["file"]), z, fam) for z in group]
            cs = np.array([_cen_harm(s, midi_to_hz(z["root"])) for s, z in zip(segs, group)])
            keys = np.array([z["key"] for z in group], dtype=float)
            fit = np.polyval(np.polyfit(keys, cs, 2), keys)
            for z, seg, c, tgt in zip(group, segs, cs, fit):
                want = c + alpha * (tgt - c)
                f0 = midi_to_hz(z["root"])
                cmap = []
                for g in CMAP_G:
                    sh = svf_highshelf(seg, 2.5 * f0, np.full(len(seg), float(g)))
                    cmap.append(_cen_harm(sh, f0))
                cmap = np.maximum.accumulate(np.array(cmap))
                z["tilt_db"] = round(float(np.interp(want, cmap, CMAP_G)), 2)
                z["cen_harm"] = round(float(2 ** c), 2)
                z["cen_harm_target"] = round(float(2 ** want), 2)
                z["c_t"] = round(float(want), 4)
                z["cmap"] = [round(float(v), 4) for v in cmap]


def build() -> dict:
    lib = library("vsco2ce")
    cal: dict = {"onset_latency_s": ONSET_LAT, "sus_target_lufs": SUS_TARGET, "stac_target_lufs": STAC_TARGET,
                 "library": "vsco2ce", "zones": {}}
    for fam, (sfz, layers) in SOURCES.items():
        regs = parse_sfz(lib / sfz)
        zs = []
        for r in regs:
            name = r.sample.name
            lay = name.split("_")[-2]
            rr = int(name.split("_rr")[-1].split(".")[0]) - 1
            meas = measure_file(r.sample, r.root, fam)
            rel = r.sample.relative_to(lib).as_posix()
            zs.append({"file": rel, "key": r.root, "lokey": r.lokey, "hikey": r.hikey, "layer_name": lay,
                       "layer": layers[lay], "rr": rr, "root": round(r.root + meas["cents"] / 100.0, 4), **meas})
            print(f"{fam:4} {name:40} key {r.root} start {meas['start']*1000:6.1f}ms rise {meas['rise_ms']:4d}ms "
                  f"cents {meas['cents']:+6.1f} (h {meas['cents_h']:+6.1f}) loud {meas['loud']:6.1f} gain {meas['gain_db']:+6.1f} "
                  f"cen {meas['centroid']:5.0f}" + (f" sus_end {meas['sus_end']:5.2f}" if fam == "sus" else ""))
        zs.sort(key=lambda z: (z["key"], z["layer"], z["rr"]))
        cal["zones"][fam] = zs
    tilt_match(cal)
    cal["cmap_g"] = [float(g) for g in CMAP_G]
    for fam, zs in cal["zones"].items():
        print(fam, "tilt dB:", " ".join(f'{z["key"]}/{z["layer_name"]}{z["rr"] + 1}:{z["tilt_db"]:+.1f}' for z in zs))
    return cal


def ff_match(cal: dict, alpha: float = 0.8) -> None:
    """Second pass, with the instrument itself: the ff colour (steepening + brass-band lift) brightens each
    recorded note by a different amount. Render every recorded key at velocity 127 (one player, own zone),
    fit log2(centroid/f0) across the keys with a quadratic and store per key the shelf (applied in
    proportion to the ff amount) that moves it `alpha` of the way to the fit: zone['ff_tilt_db']."""
    import importlib
    import instrument as inst_mod
    from core.events import NoteEvent
    inst_mod._calibration.cache_clear()
    importlib.reload(inst_mod)
    grid = np.arange(-9.0, 9.01, 1.5)
    for fam, art, (a, b) in (("sus", "sustain", (0.3, 1.4)), ("stac", "staccato", (0.015, 0.2))):
        keys = sorted({z["key"] for z in cal["zones"][fam]})
        cmaps, cs = [], []
        for k in keys:
            p = int(np.clip(k, 54, 86))
            row = []
            for g in grid:
                t = inst_mod.Trumpets(players=1, ff_tilt_override=float(g))
                y = t.render([NoteEvent(p, 0.0, 1.5 if fam == "sus" else 0.4, 127, art)], seed=3).astype(np.float64)
                row.append(_cen_harm(y[int(a * SR):int(b * SR)], midi_to_hz(p)))
            row = np.maximum.accumulate(np.array(row))
            cmaps.append(row)
            cs.append(float(np.interp(0.0, grid, row)))
        cs = np.array(cs)
        fit = np.polyval(np.polyfit(np.array(keys, dtype=float), cs, 2), np.array(keys, dtype=float))
        for k, row, c, tgt in zip(keys, cmaps, cs, fit):
            g = float(np.interp(c + alpha * (tgt - c), row, grid))
            for z in cal["zones"][fam]:
                if z["key"] == k:
                    z["ff_tilt_db"] = round(g, 2)
            print(f"ff {fam} key {k}: centroid/f0 {2 ** c:5.2f} -> target {2 ** (c + alpha * (tgt - c)):5.2f}  shelf {g:+5.1f} dB")


def dumps(cal: dict) -> str:
    """JSON with one line per number list (diff-friendly and ~3x smaller than one number per line)."""
    import re
    text = json.dumps(cal, indent=1)
    return re.sub(r"\[\s*(-?[\d.eE+-]+(?:,\s*-?[\d.eE+-]+)*)\s*\]",
                  lambda m: "[" + ",".join(v.strip() for v in m.group(1).split(",")) + "]", text)


if __name__ == "__main__":
    cal = build()
    CAL_PATH.write_text(dumps(cal), encoding="utf-8", newline="\n")
    ff_match(cal)
    CAL_PATH.write_text(dumps(cal), encoding="utf-8", newline="\n")
    print("wrote", CAL_PATH)
