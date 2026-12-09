"""Tuba calibration: measures every VSCO 2 CE tuba sample once and writes calibration.json.

    python music/instruments/tuba/tuba_calib.py

Per sample: onset, pitch (core.analysis.measure_f0 - both its fundamental and harmonic estimates - plus our
own harmonic-sum estimator over partials 1..8), steady loudness (momentary-max LUFS), peak, spectral
centroid; for sustain samples also the end of the sustain, a phase-aligned loop region, the legato skip
(time to reach the steady level) and the seam correlation. instrument.py reads only this file at runtime.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_momentary_max, measure_f0, spectral_centroid
from core.dsp import to_mono
from core.paths import library
from core.samples import load_sample
from core.sfz import parse_sfz
from core.theory import midi_to_hz

CAL_PATH = HERE / "calibration.json"
PITCH_AGREE_CENTS = 14.0
SHIFT_SPREAD_CENTS = 4.0

# our key map (sounding MIDI keys each recorded root serves). SFZ keys are trusted for the roots.
SUS_MAP = {29: (26, 31), 34: (32, 36), 39: (37, 39), 41: (40, 43), 46: (44, 47), 50: (48, 51),
           53: (52, 55), 58: (56, 59), 62: (60, 65)}
STAC_MAP = {34: (31, 36), 39: (37, 39), 41: (40, 43), 46: (44, 47), 50: (48, 51), 53: (52, 55),
            58: (56, 59), 62: (60, 65)}


def harmonic_sum_f0(m: np.ndarray, f_exp: float, t0: float, t1: float, n_harm: int = 8) -> float:
    """f0 that maximises the summed magnitude of partials 1..n_harm (+-100 cents grid, 0.25 c steps).
    Robust when the fundamental is weak (pedal register)."""
    seg = m[int(t0 * SR):int(t1 * SR)]
    seg = (seg - seg.mean()) * np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 8)))
    sp = np.abs(np.fft.rfft(seg, nfft))
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    grid = f_exp * 2 ** (np.arange(-100, 100.25, 0.25) / 1200)
    score = np.zeros(len(grid))
    for k in range(1, n_harm + 1):
        score += np.sqrt(np.interp(k * grid, fr, sp))
    return float(grid[int(np.argmax(score))])


def env_db(m: np.ndarray, win: float) -> np.ndarray:
    w = max(1, int(win * SR))
    nf = len(m) // w
    e = np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    return 20 * np.log10(e)


def onset_of(m: np.ndarray) -> float:
    e = env_db(m, 0.001)
    i = int(np.argmax(e > e.max() - 40))
    return max(0.0, i * 0.001 - 0.002)


def drift_track(m: np.ndarray, f_exp: float, t_from: float, t_to: float, win: float, hop: float, smooth: int = 5):
    """Pitch track of a take: harmonic-sum f0 (partials 1..8) on `win` windows every `hop`, median and
    moving-average smoothed, in cents vs f_exp. Returns (time of the first window centre, hop, cents[])."""
    ts = np.arange(t_from, max(t_from + hop, t_to - win), hop)
    cs = np.array([1200 * np.log2(harmonic_sum_f0(m, f_exp, t, t + win) / f_exp) for t in ts])
    from scipy.ndimage import median_filter, uniform_filter1d
    cs = uniform_filter1d(median_filter(cs, smooth, mode="nearest"), smooth, mode="nearest")
    return float(ts[0] + win / 2), hop, cs


def acf_track(m: np.ndarray, f_exp: float, t_from: float, t_to: float, win: float = 0.3, hop: float = 0.025,
              smooth: int = 5):
    """Pitch track from the waveform period: normalised autocorrelation of `win` windows every `hop`, lag
    searched within +-150 cents of the expected period, parabolic refinement; median + moving-average
    smoothed. Precise for a periodic tone even when its fundamental is weak (pedal register).
    Returns (time of the first window centre, hop, cents[] vs f_exp)."""
    T0 = SR / f_exp
    lo, hi = int(T0 * 2 ** (-150 / 1200)), int(T0 * 2 ** (150 / 1200)) + 2
    n = int(win * SR)
    ts = np.arange(t_from, max(t_from + hop, t_to - win - hi / SR), hop)
    cs = []
    for t in ts:
        s0 = int(t * SR)
        a = m[s0:s0 + n]
        ext = m[s0 + lo:s0 + n + hi]
        c = signal.correlate(ext, a, mode="valid", method="fft")
        e2 = np.cumsum(np.concatenate([[0.0], ext ** 2]))
        k = np.arange(hi - lo + 1)
        eb = e2[k + n] - e2[k]
        r = c / np.sqrt(np.sum(a * a) * eb + 1e-20)
        i = int(np.argmax(r[1:-1])) + 1
        den = r[i - 1] - 2 * r[i] + r[i + 1]
        p = 0.5 * (r[i - 1] - r[i + 1]) / den if den != 0 else 0.0
        cs.append(1200 * np.log2(T0 / (lo + i + p)))
    from scipy.ndimage import median_filter, uniform_filter1d
    cs = uniform_filter1d(median_filter(np.array(cs), smooth, mode="nearest"), smooth, mode="nearest")
    return float(ts[0] + win / 2), hop, cs


def flatten(x: np.ndarray, t0: float, hop: float, cents: np.ndarray) -> np.ndarray:
    """The take with its pitch track removed (what the instrument plays)."""
    from tuba_dsp import flatten_pitch
    return flatten_pitch(x, t0, hop, cents)


def _seam(m: np.ndarray, a: float, b0: float, xs: int):
    """Best b within +-30 ms of b0: the xs samples before b correlate best with the xs samples from a."""
    ia = int(a * SR)
    tmpl = m[ia:ia + xs]
    lo, hi = int(b0 * SR) - xs - int(0.03 * SR), int(b0 * SR) - xs + int(0.03 * SR)
    lo = max(lo, ia + 2 * xs)
    region = m[lo:hi + xs]
    c = signal.correlate(region, tmpl, mode="valid", method="fft")
    e2 = np.cumsum(np.concatenate([[0.0], region ** 2]))
    en = e2[xs:] - e2[:-xs]
    r = c / np.sqrt(en[: len(c)] * np.sum(tmpl ** 2) + 1e-20)
    k = int(np.argmax(r))
    return (lo + k + xs) / SR, float(r[k])


def loop_points(x: np.ndarray, m: np.ndarray, on: float, sus_end: float, xf: float = 0.2):
    """Loop region for sustain extension, chosen on the (flattened) take: inside the dip-free sustained
    part, among regions of 1.2..4 s, the one whose seam joins best (waveform correlation of the crossfaded
    segments, equal level at both ends), preferring long loops. b is refined to the best-correlating lag."""
    e = env_db(m, 0.05)
    t = (np.arange(len(e)) + 0.5) * 0.05
    steady = (t > on + 0.35) & (t < sus_end - 0.15)
    med = float(np.median(e[steady]))
    # the loop may start only once the attack bloom has reached the steady level (no level jump at the seam)
    full = np.nonzero((t > on + 0.3) & (e > med - 1.5))[0]
    a_min = max(on + 0.35, float(t[full[0]]) if len(full) else on + 0.35)
    # first dip below med - 4 dB after that ends the usable region
    bad = np.nonzero(steady & (t > a_min) & (e < med - 4.0))[0]
    b_max = sus_end - 0.15 if not len(bad) else t[bad[0]] - 0.1
    b_max = max(b_max, a_min + 1.2)
    xs = int(xf * SR)
    e2 = env_db(m, 0.2)

    def lvl(tc):
        return float(e2[min(len(e2) - 1, max(0, int(tc / 0.2)))])

    best = None
    for L in (4.0, 3.0, 2.0, 1.5, 1.2):
        for a in np.arange(a_min, b_max - L + 1e-6, 0.25):
            b, r = _seam(m, a, a + L, xs)
            score = 10.0 * (1.0 - r) + abs(lvl(a + 0.1) - lvl(b - 0.1)) + 0.3 * (4.0 - L)
            if best is None or score < best[0]:
                best = (score, float(a), float(b), r)
    if best is None:
        b, r = _seam(m, a_min, b_max, xs)
        best = (0.0, float(a_min), b, r)
    return best[1], best[2], best[3], med


def legato_skip_of(m: np.ndarray, on: float, med: float) -> float:
    e = env_db(m, 0.01)
    t = (np.arange(len(e)) + 0.5) * 0.01
    ok = np.nonzero((t > on) & (e > med - 3.0))[0]
    s = (t[ok[0]] - on) if len(ok) else 0.12
    return float(np.clip(s, 0.06, 0.25))


STAC_RELEASE = 0.12          # these three must match instrument.py
LOW_STAC_BODY = 0.32
LOW_STAC_RELEASE = 0.18


def body_end_of(m: np.ndarray, on: float) -> float:
    """Seconds after onset where the staccato body has decayed 20 dB under its peak (10 ms RMS)."""
    e = env_db(m, 0.01)
    ip = int(np.argmax(e))
    below = np.nonzero(e[ip:] < e[ip] - 20.0)[0]
    end = (ip + (below[0] if len(below) else len(e) - ip)) * 0.01
    return float(np.clip(end - on, 0.15, 0.6))


def gate_staccato(x: np.ndarray, on: float, body: float, release: float | None = None) -> np.ndarray:
    """What the instrument plays for a staccato note: the sample from its onset, held for `body` seconds,
    then a release curve (STAC_RELEASE), then silence (0.8 s total)."""
    from core.dsp import release_curve
    rel = STAC_RELEASE if release is None else release
    y = np.zeros((int(0.8 * SR), 2))
    seg = x[int(on * SR): int(on * SR) + int((body + rel) * SR)]
    y[: len(seg)] = seg
    g = int(body * SR)
    r = int(rel * SR)
    y[g:g + r] *= release_curve(r, 5.0)[:, None]
    y[g + r:] = 0.0
    return y


def measure_zone(r, art: str) -> dict:
    lib = library("vsco2ce")
    x = load_sample(r.sample).astype(np.float64)
    m = to_mono(x)
    dur = len(m) / SR
    on = onset_of(m)
    f_key = midi_to_hz(r.root)
    d = {"file": r.sample.relative_to(lib).as_posix(), "key": r.root, "lovel": r.lovel, "hivel": r.hivel,
         "rr": r.seq_position - 1, "sfz_volume_db": r.volume_db, "seconds": round(dur, 3), "start": round(on, 4)}
    if art == "sustain":
        e = env_db(m, 0.05)
        t = (np.arange(len(e)) + 0.5) * 0.05
        med0 = float(np.median(e[(t > on + 0.3) & (t < on + 2.0)]))
        above = np.nonzero(e > med0 - 6.0)[0]
        sus_end = float(t[above[-1]])
        t0, t1 = on + 0.12, min(on + 2.0, sus_end - 0.05)
        # slow drift (autocorrelation track, 0.3 s windows): the instrument plays the take flattened. Stored
        # relative to its mean over the tuning window (the constant part is the tuning measured below on the
        # flattened take); loop points are chosen on the flattened take, so seams join equal pitches.
        dt0, dh, dc = acf_track(m, f_key, on + 0.12, sus_end)
        tt = dt0 + dh * np.arange(len(dc))
        w = (tt >= t0) & (tt <= t1)
        dc = dc - (dc[w].mean() if w.any() else dc.mean())
        d["drift"] = {"t0": round(dt0, 3), "dt": dh, "cents": [round(float(v), 2) for v in dc]}
        d["drift_range_cents"] = round(float(dc.max() - dc.min()), 1)
        x = flatten(x, dt0, dh, dc)
        m = to_mono(x)
        # residual wander after flattening, independent estimator (harmonic sum, 0.5 s windows)
        rt0, rh, rc = drift_track(m, f_key, on + 0.15, sus_end, win=0.5, hop=0.25, smooth=1)
        d["residual_wander_cents"] = round(float(rc.max() - rc.min()), 1)
        a, b, corr, med = loop_points(x, m, on, sus_end)
        d.update({"sus_end": round(sus_end, 3), "loop_a": round(a, 4), "loop_b": round(b, 5), "loop_corr": round(corr, 3),
                  "legato_skip": round(legato_skip_of(m, on, med), 3)})
        seg = x[int(on * SR): int(sus_end * SR)]
    else:
        # staccato is rendered gated at the end of the note body (level 20 dB under its peak) with a short
        # release; tuned below from renders at every shift of its key range (see stac_shift_tuning)
        body = body_end_of(m, on)
        d["body_end"] = round(body, 3)
        x0 = x[int(on * SR):]
        x = gate_staccato(x, on, body)
        m = to_mono(x)
        on = 0.0
        t0, t1 = 0.03, min(0.6, len(m) / SR)
        seg = x[: int(0.6 * SR)]
    f = measure_f0(x, f_key, t0=t0, t1=t1)
    hs = harmonic_sum_f0(m, f_key, t0, t1)
    d.update({
        "f0_window": [round(t0, 3), round(t1, 3)],
        "cents_measure_f0": round(f["cents"], 2), "method": f["method"],
        "cents_harmonic": None if not np.isfinite(f["cents_harmonic"]) else round(f["cents_harmonic"], 2),
        "fundamental_rel_db": round(f["fundamental_rel_db"], 1),
        "cents_harmsum": round(1200 * np.log2(hs / f_key), 2),
        "lufs_max": round(lufs_momentary_max(seg), 2),
        "peak_db": round(float(20 * np.log10(np.abs(seg).max())), 2),
        "centroid_hz": round(spectral_centroid(seg), 1),
    })
    # the tuning we apply. Sustain: measure_f0's fundamental estimate on the drift-flattened take (what the
    # contract measures; all estimators agree within 4 c on 2 s of steady tone). Staccato: measure_f0's harmonic estimate (partials
    # 2-4): on a 0.3 s low note the fundamental is smeared by the recording room's low modes (it reads
    # 20-50 c off while partials 2..8 agree), and the ear takes the pitch of such notes from the partials.
    tune = d["cents_measure_f0"] if art == "sustain" else d["cents_harmonic"]
    if tune is None:
        tune = d["cents_harmsum"]
    if art == "sustain":
        # the waveform period of the flattened take (autocorrelation, 1 s windows) is the physical pitch;
        # when the fundamental-peak estimate disagrees (weak pedal fundamental), tune to the midpoint
        _, _, pc = acf_track(m, f_key, t0, t1, win=min(1.0, t1 - t0 - 0.05), hop=0.25, smooth=1)
        d["cents_period"] = round(float(np.mean(pc)), 2)
        if abs(tune - d["cents_period"]) > 2.0:
            tune = 0.5 * (tune + d["cents_period"])
    d["pitch_disagree_cents"] = round(abs(tune - d["cents_harmsum"]), 2)
    use = d["pitch_disagree_cents"] <= PITCH_AGREE_CENTS
    if art == "staccato":
        lo, hi = STAC_MAP[r.root]
        per = stac_shift_tuning(x0, f_key, body, range(lo - r.root, hi - r.root + 1))
        tune = float(np.mean(per))
        d["shift_tuning_cents"] = [round(v, 2) for v in per]
        d["shift_spread_cents"] = round(float(np.max(np.abs(np.array(per) - tune))), 2)
        # a take whose pitch reads differently when shifted / between estimators has no clear pitch
        use = use and d["shift_spread_cents"] <= SHIFT_SPREAD_CENTS
    d["tuning_cents"] = round(tune, 2)
    d["root"] = round(r.root + tune / 100.0, 4)
    d["use"] = bool(use)
    if art == "sustain" and SUS_MAP[r.root][0] < min(lo for lo, _ in STAC_MAP.values()):
        # this take also plays the lowest staccato (gated after LOW_STAC_BODY s): its attack portion is
        # tuned on its own (the drift track starts after the attack)
        lo = SUS_MAP[r.root][0]
        hi = min(lo for lo, _ in STAC_MAP.values()) - 1
        per = stac_shift_tuning(x[int(on * SR):], f_key, LOW_STAC_BODY, range(lo - r.root, hi - r.root + 1),
                                fixed_gate=True, release=LOW_STAC_RELEASE)
        d["low_stac_offsets"] = {str(k): round(v - tune, 2) for k, v in zip(range(lo, hi + 1), per)}
    return d


def stac_shift_tuning(x0: np.ndarray, f_key: float, body: float, shifts, fixed_gate: bool = False,
                      release: float | None = None) -> list[float]:
    """measure_f0 harmonic estimate (cents vs the shifted key) of the take rendered as the instrument
    renders a staccato: resampled by `shift` semitones, gated at body/step (or at `body` if fixed_gate),
    then a release (STAC_RELEASE by default)."""
    from core.resample import resample
    out = []
    for sh in shifts:
        step = 2.0 ** (sh / 12.0)
        y = resample(x0.astype(np.float32), step, out_len=int(0.8 * SR)).astype(np.float64)
        g = gate_staccato(y, 0.0, body if fixed_gate else body / step, release)
        f = measure_f0(g, f_key * step, t0=0.03, t1=0.6)
        c = f["cents_harmonic"] if np.isfinite(f["cents_harmonic"]) else f["cents"]
        out.append(float(c))
    return out


def main() -> None:
    lib = library("vsco2ce")
    out = {"meta": {"library": "vsco2ce (VS Chamber Orchestra 2 Community Edition, CC0)",
                    "sfz": ["TubaSus.sfz", "TubaStac.sfz"], "folders": ["Brass/Tuba/sus", "Brass/Tuba/stac"],
                    "pitch": "root = SFZ key + measure_f0 cents (sustain: onset+0.12..+2.0 s; staccato: onset+0.03..+0.6 s)",
                    "loudness": "lufs_max = momentary-max LUFS of the first 3 s (sustain) / 0.6 s (staccato) at file level"},
           "sustain": [], "staccato": []}
    for sfz, art, kmap in (("TubaSus.sfz", "sustain", SUS_MAP), ("TubaStac.sfz", "staccato", STAC_MAP)):
        regs = sorted(parse_sfz(lib / sfz), key=lambda r: (r.root, r.lovel, r.seq_position))
        for r in regs:
            if r.root not in kmap:
                continue
            z = measure_zone(r, art)
            z["lokey"], z["hikey"] = kmap[r.root]
            out[art].append(z)
            print(f"{art:8s} {Path(z['file']).name:34s} root {z['root']:7.3f} mf0 {z['cents_measure_f0']:+6.1f} h {z['cents_harmonic'] if z['cents_harmonic'] is not None else float('nan'):+6.1f} "
                  f"hs {z['cents_harmsum']:+6.1f} ({z['method'][:4]} {z['fundamental_rel_db']:+5.1f}dB) "
                  f"L {z['lufs_max']:6.1f} pk {z['peak_db']:6.1f} cen {z['centroid_hz']:5.0f}"
                  + (f" loop {z['loop_a']:.2f}-{z['loop_b']:.2f} r={z['loop_corr']:.3f} skip {z['legato_skip']:.2f}" if art == "sustain" else f" body {z['body_end']:.2f}") + (f" drift {z['drift_range_cents']:.1f}c resid {z['residual_wander_cents']:.1f}c period {z['cents_period']:+.1f} tune {z['tuning_cents']:+.1f}" if art == "sustain" else f" shiftspread {z['shift_spread_cents']:.1f}c")
                  + ("" if z["use"] else "  [DROP]"))
    CAL_PATH.write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")
    print("wrote", CAL_PATH)


if __name__ == "__main__":
    main()
