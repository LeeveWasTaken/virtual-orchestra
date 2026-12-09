"""Calibration of the VSCO 2 CE viola-section samples: per-sample tuning, loudness and sustain landmarks.

    python music/instruments/violas/violas_calib.py      # (re)writes calibration.json next to this file

For every region of the four VSCO 2 CE viola SFZ files (ViolaEnsSusVib, ViolaEnsTrem, ViolaEnsSpic,
ViolaEnsPizz) it measures
  cents        mean pitch error of the recording.
               Sustain: the average of two mean-pitch estimators that weight time differently: f0_centroid
               (energy-weighted mean frequency of harmonics 1-8, i.e. the intensity-weighted mean instantaneous
               frequency) and core.analysis.measure_f0_yin (mean of a YIN pitch track, every frame alike).
               Tremolo: YIN alone (the bow's AM sidebands and noise floor bias the centroid).
               Both on 0.6 x the note-start window (0.12..2.0 s after the play start: what short and medium notes
               play) + 0.4 x the long steady window.
               Spiccato, pizzicato: the centroid alone on 0.03..0.6 s (YIN weights the quiet decay like the stroke).
               cents_centroid / cents_yin keep both readings.
  cents_peak   core.analysis.measure_f0 (spectral peak) on the note-start window, for reference only: on a
               vibrato ensemble it is a noisy mode estimate, and it is fooled by tremolo AM sidebands.
  loudness     sustained: integrated loudness of the body (onset+0.5 s .. min(end of bow - 0.3 s, onset+6 s));
               short: mean of the 400 ms momentary max and the 100 ms max (-4.8 dB) of the stroke.
               gain_db = -20 - loudness, so every sample of every layer plays at the same loudness at unity gain;
               velocity sets the level (instrument.py).
  hf_tilt_db   sustained: brightness (upper partials vs partials 1-2) of the first 3 s, used to even out the
               timbre between neighbouring samples and to keep the soft layer darker than the loud one.
  landmarks    onset, steady_t (first moment the smoothed envelope is within 2 dB of the steady level),
               legato_t (where a legato note enters: after the onset accent has settled), speak_t (first moment
               within 9 dB of steady: soft takes are started shortly before it), sus_end (last moment within 6 dB:
               where the bow stops),
               loop_a / loop_b (region used to extend notes longer than the recording).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402

CAL_PATH = HERE / "calibration.json"
SFZ = {"sustain": "ViolaEnsSusVib.sfz", "tremolo": "ViolaEnsTrem.sfz",
       "staccato": "ViolaEnsSpic.sfz", "pizzicato": "ViolaEnsPizz.sfz"}
SUSTAINED = ("sustain", "tremolo")
NORM_LUFS = -20.0


def f0_centroid(seg: np.ndarray, f_exp: float, n_harm: int = 8, band_cents: float = 60.0, iters: int = 2,
                sr: int = SR) -> float:
    """Mean fundamental of a vibrato / ensemble tone, in cents relative to f_exp.

    For each harmonic k (1..n_harm) take the energy-weighted mean frequency inside +-band_cents of k*f, convert to
    cents, and average the harmonics weighted by their energy. This is the spectral analogue of the mean
    instantaneous frequency, so a vibrato or an ensemble spread is averaged instead of picked at its loudest
    point, and the amplitude-modulation sidebands of a bowed tremolo (symmetric, and outside +-60 cents above
    ~E3) do not pull the estimate. Re-centres and repeats `iters` times."""
    seg = np.asarray(seg, dtype=np.float64)
    if seg.ndim == 2:
        seg = seg.mean(axis=1)
    seg = seg - seg.mean()
    win = np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 4)))
    p = np.abs(np.fft.rfft(seg * win, nfft)) ** 2
    fr = np.fft.rfftfreq(nfft, 1 / sr)
    f = f_exp
    for _ in range(iters):
        num = den = 0.0
        for k in range(1, n_harm + 1):
            fk = k * f
            if fk * 2 ** (band_cents / 1200) > sr / 2 * 0.9:
                break
            i0 = np.searchsorted(fr, fk * 2 ** (-band_cents / 1200))
            i1 = np.searchsorted(fr, fk * 2 ** (band_cents / 1200))
            if i1 - i0 < 3:
                continue
            e = p[i0:i1]
            tot = e.sum()
            if tot <= 0:
                continue
            fm = (fr[i0:i1] * e).sum() / tot
            num += 1200 * np.log2(fm / (k * f)) * tot
            den += tot
        if den <= 0:
            break
        f = f * 2 ** ((num / den) / 1200)
    return float(1200 * np.log2(f / f_exp))


def envelope_db(m: np.ndarray, hop: float = 0.01, smooth: float = 0.2) -> np.ndarray:
    """RMS envelope in dB at `hop` resolution, power-smoothed over `smooth` seconds."""
    w = int(hop * SR)
    nf = len(m) // w
    p = (m[: nf * w].reshape(nf, w) ** 2).mean(axis=1)
    k = max(1, int(smooth / hop))
    if k > 1:
        p = np.convolve(p, np.ones(k) / k, mode="same")
    return 10 * np.log10(p + 1e-20)


def stray_transients(x: np.ndarray, threshold_db: float = 15.0, floor_db: float = -70.0) -> list[tuple[float, float]]:
    """Sample QA: 1 ms frames whose >3 kHz energy exceeds the MEDIAN of the surrounding +-25 ms by threshold_db.
    This is the first version of core.analysis.find_clicks, copied here: the core version now compares with the
    loudest frame nearby (right for judging renders of bright low tones), which no longer sees the knocks and
    ticks in these recordings' decays (verified by eye: pizz B2 v1 rr1 at 0.136 s, E2 v2 rr1 at 0.879 s,
    G2 v2 rr1 at 1.766 s, spic C2 v1 rr2 at 1.668 s). For sample QA a sensitive detector is the safe side: a false
    positive only shortens a decay."""
    from scipy import signal
    from scipy.ndimage import median_filter
    m = np.asarray(x, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    h = signal.sosfilt(signal.butter(4, 3000.0, "high", fs=SR, output="sos"), m)
    w = int(0.001 * SR)
    nf = len(h) // w
    if nf < 60:
        return []
    fr = (h[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20
    med = median_filter(fr, size=51, mode="nearest")
    ex = 10 * np.log10(fr / (med + 1e-20))
    hits = np.nonzero((ex > threshold_db) & (10 * np.log10(fr) > floor_db))[0]
    out, last = [], -10
    for i in hits:
        if i - last > 5:
            out.append((i * w / SR, float(ex[i])))
        last = i
    return out


def hf_tilt_db(x: np.ndarray, f0: float) -> float:
    """Brightness of a tone: energy of the upper partials (2.6 x f0 .. 12 kHz) relative to partials 1-2
    (0.7 .. 2.5 x f0), dB. Defined on harmonic numbers, so it does not jump when a partial crosses a fixed
    frequency band edge (a fixed 1.5 kHz split did, by up to 4 dB between neighbouring semitones above E5)."""
    from scipy import signal
    m = np.asarray(x, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    f, p = signal.welch(m, SR, nperseg=min(8192, len(m)))
    lo = p[(f > f0 * 0.7) & (f < f0 * 2.5)].sum()
    hi = p[(f > f0 * 2.6) & (f < 12000)].sum()
    return float(10 * np.log10((hi + 1e-30) / (lo + 1e-30)))


def measure_region(art: str, r, lib: Path) -> dict:
    from core.analysis import lufs_integrated, lufs_momentary_max, measure_f0, measure_f0_yin
    from core.samples import load_sample
    from core.theory import midi_to_hz
    x = load_sample(r.sample).astype(np.float64)
    m = x.mean(axis=1)
    L = len(m) / SR
    raw = envelope_db(m, 0.01, 0.0)
    pk = raw.max()
    onset = max(0.0, float(np.argmax(raw > pk - 40)) * 0.01 - 0.005)
    f = midi_to_hz(r.root)
    d = {"art": art, "file": r.sample.relative_to(lib).as_posix(), "sfz_root": r.root, "lokey": r.lokey,
         "hikey": r.hikey, "layer": "v1" if r.lovel < 63 else "v2", "rr": r.seq_position - 1 if art != "pizzicato" else
         int(r.sample.stem.endswith("rr2")), "length": round(L, 3), "onset": round(onset, 3)}
    if art in SUSTAINED:
        env = envelope_db(m, 0.01, 0.2)
        t = np.arange(len(env)) * 0.01
        first_guess_end = t[np.nonzero(env > env.max() - 15)[0][-1]]
        body = (t > 1.0) & (t < first_guess_end - 1.0)
        steady = float(np.median(env[body])) if body.any() else float(env.max())
        above = np.nonzero(env > steady - 6)[0]
        sus_end = float(t[above[-1]])
        st = np.nonzero((env > steady - 2) & (t > onset))[0]
        steady_t = float(min(t[st[0]], 1.2)) if len(st) else 0.5
        # onset accent: how far the 50 ms envelope overshoots the steady level in the first 0.8 s, and the
        # legato entry point (after the accent has settled back to within 1.5 dB of the steady level)
        e50 = envelope_db(m, 0.01, 0.05)
        head = (t >= onset) & (t < onset + 0.8)
        i_pk = int(np.argmax(np.where(head, e50, -400)))
        accent = float(e50[i_pk] - steady)
        legato_t = steady_t
        if accent > 1.5:
            after = np.nonzero((t > t[i_pk]) & (env < steady + 1.5))[0]
            legato_t = float(t[after[0]]) if len(after) else steady_t
        legato_t = float(np.clip(legato_t, 0.06, 1.2))
        # speak point: where the onset first comes within 9 dB of the steady level (soft takes swell in slowly;
        # the instrument starts them shortly before this point and reshapes the rise, see violas_engine)
        sp = np.nonzero((e50 > steady - 9) & (t > onset))[0]
        speak_t = float(t[sp[0]]) if len(sp) else onset
        # where a note starts reading this take: soft takes (v1) 0.1 s before their speak point, loud ones at the
        # onset. The pitch windows below are relative to it (what a note actually plays).
        play = max(onset, speak_t - 0.10) if d["layer"] == "v1" else onset
        d["play_start"] = round(play, 3)
        loop_a = max(steady_t + 0.5, 1.5)
        loop_b = sus_end - 0.6
        w0, w1 = play + 0.12, play + 2.0
        l0, l1 = 1.0, min(sus_end - 0.5, 7.0)
        c_win = f0_centroid(m[int(w0 * SR):int(w1 * SR)], f)
        c_long = f0_centroid(m[int(l0 * SR):int(l1 * SR)], f)
        y_win = measure_f0_yin(x, f, t0=w0, t1=w1)["cents"]
        y_long = measure_f0_yin(x, f, t0=l0, t1=l1)["cents"]
        c_cen = 0.6 * c_win + 0.4 * c_long
        c_yin = 0.6 * y_win + 0.4 * y_long
        # two mean-pitch estimators that weight time differently (centroid: by energy; YIN: every frame alike).
        # Sustain: tuned to their average (they agree within 6 cents). Tremolo: YIN alone - the bow's ~8 Hz
        # amplitude modulation and its noise floor pull the centroid (C3: centroid -13, YIN -5, harmonic-sum -6).
        cents = c_yin if art == "tremolo" else 0.5 * (c_cen + c_yin)
        peak = measure_f0(x, f, t0=w0, t1=w1)["cents"]
        b0, b1 = onset + 0.5, min(sus_end - 0.3, onset + 6.0)
        loud = lufs_integrated(x[int(b0 * SR):int(b1 * SR)])
        mmax2 = lufs_momentary_max(x[int(onset * SR):int((onset + 2.0) * SR)])
        d["hf_tilt_db"] = round(hf_tilt_db(x[int((play + 0.3) * SR):int(min(play + 3.0, sus_end) * SR)], f), 2)
        d.update({"steady_t": round(steady_t, 3), "legato_t": round(legato_t, 3), "speak_t": round(speak_t, 3),
                  "accent_db": round(accent, 2),
                  "sus_end": round(sus_end, 3), "loop_a": round(loop_a, 3),
                  "loop_b": round(loop_b, 3), "steady_db": round(steady, 2), "cents_win": round(c_win, 2),
                  "cents_long": round(c_long, 2), "cents_centroid": round(c_cen, 2), "cents_yin": round(c_yin, 2),
                  "mmax2_lufs": round(mmax2, 2)})
    else:
        w0, w1 = onset + 0.03, min(L, onset + 0.6)
        c_cen = f0_centroid(m[int(w0 * SR):int(w1 * SR)], f)
        c_yin = measure_f0_yin(x, f, t0=w0, t1=w1)["cents"]
        # a stroke decays: YIN's frame average gives the quiet, noisy tail as much weight as the stroke (and can
        # be thrown tens of cents off by it), so short samples are tuned on the energy-weighted centroid alone
        cents = c_cen
        d.update({"cents_centroid": round(c_cen, 2), "cents_yin": round(c_yin, 2) if np.isfinite(c_yin) else None})
        peak = measure_f0(x, f, t0=w0, t1=w1)["cents"]
        # stroke loudness: mean of the 400 ms momentary max and the 100 ms max (minus their typical 4.8 dB gap),
        # so a long open-string ring does not count more than the stroke itself
        from core.analysis import loudness_curve
        m400 = lufs_momentary_max(x)
        m100 = float(loudness_curve(x, 0.1, 0.01)[1].max())
        loud = 0.5 * (m400 + m100 - 4.8)
        d.update({"m400_lufs": round(m400, 2), "m100_lufs": round(m100, 2)})
        # stray transients in the decay (a knock, a late pluck, an edit tick): cut the stroke before a late one,
        # drop the take if one sits inside the stroke itself
        late = [tc for tc, ex in stray_transients(x) if tc > onset + 0.05]
        end = L
        if late and late[0] - onset > 0.25:
            end = late[0] - 0.02
        elif late:
            d["exclude"] = f"transient {late[0] - onset:.3f} s after the onset"
        d["end"] = round(end, 3)
    d.update({"cents": round(cents, 2), "cents_peak": round(peak, 2), "loudness": round(loud, 2),
              "gain_db": round(NORM_LUFS - loud, 2)})
    return d


def build(path: Path = CAL_PATH) -> dict:
    from core.paths import library
    from core.sfz import parse_sfz
    lib = library("vsco2ce")
    zones = []
    for art, sfz in SFZ.items():
        for r in sorted(parse_sfz(lib / sfz), key=lambda r: (r.lovel, r.root, r.sample.name)):
            zones.append(measure_region(art, r, lib))
            z = zones[-1]
            print(f"{art:9s} {z['file'].split('/')[-1]:34s} root {z['sfz_root']} {z['layer']} rr{z['rr']} "
                  f"cents {z['cents']:+6.1f} (peak {z['cents_peak']:+6.1f}) loud {z['loudness']:6.1f} gain {z['gain_db']:+5.1f}"
                  + (f" steady_t {z['steady_t']:.2f} loop {z['loop_a']:.1f}-{z['loop_b']:.1f}" if art in SUSTAINED else ""))
    # dud takes: a stroke more than 8 dB quieter than its round-robin sibling (a missed or muffled pluck) would
    # need that much more gain (and its noise floor with it); the sibling plays alone instead
    for z in zones:
        if z["art"] in SUSTAINED or z.get("exclude"):
            continue
        sib = [o for o in zones if o is not z and o["art"] == z["art"] and o["sfz_root"] == z["sfz_root"]
               and o["layer"] == z["layer"] and not o.get("exclude")]
        if sib and max(o["loudness"] for o in sib) - z["loudness"] > 8.0:
            z["exclude"] = f"dud take: {max(o['loudness'] for o in sib) - z['loudness']:.1f} dB below its round robin"
    data = {"_doc": __doc__.strip().splitlines()[0], "library": "vsco2ce", "norm_lufs": NORM_LUFS, "zones": zones}
    path.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    return data


def load(path: Path = CAL_PATH) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"{path} missing: run `python music/instruments/violas/violas_calib.py`")
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    build()
    print(f"wrote {CAL_PATH}")
