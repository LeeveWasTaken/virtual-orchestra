"""Violins: sample inventory (from the VSCO 2 CE SFZ files) and per-sample calibration.

    python music/instruments/violins/violins_calib.py      # measures every sample, writes calibration.json

For every sample it measures: where the sound really starts (onset), the true pitch (f0 -> cents error
against the SFZ key), the loudness (momentary LUFS of the steady part, and the momentary max of the first
2 s), the attack time, the spectral centroid, and for sustained samples the slow level drift and the
vibrato (rate, depth). instrument.py turns these into per-zone tuning corrections and gain trims.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import loudness_curve, measure_f0, spectral_centroid  # noqa: E402
from core.dsp import to_mono  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.sfz import parse_sfz  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

CAL_PATH = HERE / "calibration.json"

# articulation -> SFZ file (VSCO 2 CE root). The -Quiet SFZ only re-maps the v1 (soft) sustain samples to
# all velocities, i.e. it adds no new recordings; it is read for the inventory but contributes nothing new.
SOURCES = {
    "sus": "ViolinEnsSusVib.sfz",
    "spic": "ViolinEnsSpic.sfz",
    "pizz": "ViolinEnsPizz.sfz",
    "trem": "ViolinEnsTrem.sfz",
}
SUSTAINED = ("sus", "trem")

# sample conditioning (violins_engine.conditioned) per (art, layer): (t_attack s, keep_s s, accent_db)
#   t_attack: by when the recorded slow swell is levelled to the steady median; keep_s: how much of the
#   recorded onset stays untouched (the loud tremolo keeps a short natural bite); accent_db: how far a
#   recorded attack bump may stand above the steady level (the loud tremolo takes start 3-8 dB hot)
COND = {("sus", "v1"): (0.40, 0.0, 3.0), ("sus", "v2"): (0.22, 0.0, 3.0),
        ("trem", "v1"): (0.30, 0.0, 1.5), ("trem", "v2"): (0.30, 0.04, 1.5)}


def inventory() -> list[dict]:
    """One dict per sample: art, file (relative to the library root), key (SFZ pitch_keycenter),
    lokey, hikey, layer ('v1' soft / 'v2' loud, from lovel/hivel), rr (0-based)."""
    lib = library("vsco2ce")
    out = []
    for art, sfz in SOURCES.items():
        for r in parse_sfz(lib / sfz):
            name = r.sample.name
            layer = "v2" if r.lovel >= 63 else "v1"
            rr = 0
            if "_rr2" in name:
                rr = 1
            out.append({"art": art, "file": str(r.sample.relative_to(lib)).replace("\\", "/"), "key": r.root,
                        "lokey": r.lokey, "hikey": r.hikey, "layer": layer, "rr": rr,
                        "sfz_volume_db": r.volume_db})
    out.sort(key=lambda d: (d["art"], d["key"], d["layer"], d["rr"]))
    return out


# ------------------------------------------------------------------------------------------ measurements
def env_db(m: np.ndarray, win: float) -> np.ndarray:
    w = max(1, int(win * SR))
    nf = len(m) // w
    e = np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    return 20 * np.log10(e)


def onset_time(m: np.ndarray, below_peak_db: float = 40.0) -> float:
    e = env_db(m, 0.001)
    pk = e.max()
    i = int(np.nonzero(e > pk - below_peak_db)[0][0])
    return max(0.0, i * 0.001 - 0.002)


def attack_time(m: np.ndarray, on: float, horizon: float = 1.5) -> float:
    """Seconds from onset to the point where the 20 ms envelope first reaches -3 dB of its maximum within
    `horizon` seconds."""
    seg = m[int(on * SR): int((on + horizon) * SR)]
    e = env_db(seg, 0.02)
    if len(e) == 0:
        return 0.0
    i = int(np.nonzero(e >= e.max() - 3.0)[0][0])
    return i * 0.02


def vibrato(m: np.ndarray, f0: float, t0: float, t1: float) -> dict:
    """Track the pitch of the strongest of the first three harmonics with a short-time FFT (43 ms window,
    5 ms hop, parabolic peak); report the modulation rate (3-9 Hz peak) and depth (RMS of the band-passed
    pitch trace, cents) and the slow drift (cents p-p of the 1 s smoothed trace)."""
    seg = m[int(t0 * SR): int(t1 * SR)]
    nw, hop = 4096, 240
    if len(seg) < nw * 4:
        return {}
    win = np.hanning(nw)
    frames = np.lib.stride_tricks.sliding_window_view(seg, nw)[::hop] * win
    S = np.abs(np.fft.rfft(frames, n=nw * 2, axis=1))
    fr = np.fft.rfftfreq(nw * 2, 1 / SR)
    # strongest harmonic on average
    avg = S.mean(axis=0)
    best_h, best_v = 1, -1
    for h in (1, 2, 3):
        k = np.searchsorted(fr, f0 * h)
        v = avg[max(0, k - 3): k + 4].max()
        if v > best_v:
            best_h, best_v = h, v
    fc = f0 * best_h
    lo, hi = np.searchsorted(fr, fc * 2 ** (-1 / 12)), np.searchsorted(fr, fc * 2 ** (1 / 12))
    L = 20 * np.log10(S[:, lo:hi] + 1e-12)
    i = np.argmax(L, axis=1)
    i = np.clip(i, 1, L.shape[1] - 2)
    a, b, c = L[np.arange(len(i)), i - 1], L[np.arange(len(i)), i], L[np.arange(len(i)), i + 1]
    den = a - 2 * b + c
    p = np.where(np.abs(den) > 1e-9, 0.5 * (a - c) / den, 0.0)
    f = fr[lo + i] + p * (fr[1] - fr[0])
    cents = 1200 * np.log2(f / fc)
    fs = SR / hop
    from scipy import signal
    sos = signal.butter(2, [3.0, 9.0], "band", fs=fs, output="sos")
    vib = signal.sosfiltfilt(sos, cents - cents.mean())
    sl = signal.sosfiltfilt(signal.butter(2, 1.0, "low", fs=fs, output="sos"), cents - cents.mean())
    spec = np.abs(np.fft.rfft(vib * np.hanning(len(vib))))
    ff = np.fft.rfftfreq(len(vib), 1 / fs)
    band = (ff >= 3) & (ff <= 9)
    rate = float(ff[band][np.argmax(spec[band])]) if band.any() else 0.0
    return {"vib_rate_hz": round(rate, 2), "vib_depth_cents_rms": round(float(np.std(vib)), 2),
            "drift_cents_pp": round(float(sl.max() - sl.min()), 1), "harmonic_tracked": best_h}


def yin_pitch(x: np.ndarray, f0: float, t0: float, t1: float, gate_db: float = 30.0) -> float:
    """Mean pitch (cents vs f0) through vibrato, tremolo and ensemble spread: the core YIN track
    (core.analysis.pitch_track_yin, 5 ms hop) averaged in log frequency over the frames that are periodic
    (aperiodicity < 0.35) AND loud (within gate_db of the loudest frame). The energy gate is our addition:
    the one-shots end in digital silence, where YIN reports arbitrary 'periodic' lags (a pizzicato then
    measures +80 cents); with the gate a synthetic plucked section measures within 2 cents (test)."""
    from core.analysis import pitch_track_yin
    fs, ap = pitch_track_yin(x, f0, t0, t1, 150.0)
    if len(fs) == 0:
        return float("nan")
    m = to_mono(np.asarray(x, dtype=np.float64))
    hop = int(0.005 * SR)
    W = max(2 * int(np.ceil(SR / (f0 * 2 ** (-150 / 1200)))), int(0.025 * SR))
    st = int(t0 * SR) + hop * np.arange(len(fs))
    en = np.array([np.mean(m[a: a + W] ** 2) + 1e-30 for a in st])
    edb = 10 * np.log10(en)
    ok = (ap < 0.35) & (edb > edb.max() - gate_db)
    if ok.sum() < 3:
        ok = edb > edb.max() - gate_db
    return float(np.mean(1200 * np.log2(fs[ok] / f0)))


def lobe_pitch(x: np.ndarray, f0: float, t0: float, t1: float, span_cents: float = 70.0) -> float:
    """Perceived pitch of an ensemble note, cents vs f0: the power-weighted centroid of the spectral lobes
    of harmonics 1..4 (within +-span_cents, background-subtracted), from a Welch power spectrum of [t0, t1].
    An ensemble's partials are broad humps (many players, vibrato); the arg-max of such a hump wanders by
    tens of cents, its centroid does not."""
    from scipy import signal
    m = to_mono(np.asarray(x, dtype=np.float64))[int(t0 * SR): int(t1 * SR)]
    m = m - m.mean()
    nper = min(len(m), 32768)
    f, P = signal.welch(m, SR, window="hann", nperseg=nper, noverlap=nper * 3 // 4, nfft=max(nper * 4, 65536))
    num = den = 0.0
    for h in (1, 2, 3, 4):
        fc = f0 * h
        sel = (f >= fc * 2 ** (-span_cents / 1200)) & (f <= fc * 2 ** (span_cents / 1200))
        bg = np.median(P[(f >= fc * 0.8) & (f <= fc * 1.2)])
        p = np.maximum(P[sel] - bg, 0.0)
        w = p.sum()
        if w > 0:
            c = (f[sel] * p).sum() / w
            num += w * 1200 * np.log2(c / fc)
            den += w
    return float(num / den) if den > 0 else 0.0


def usable_end(lk_t: np.ndarray, lk: np.ndarray, steady: float, dur: float) -> float:
    """End of the sustained part: the last momentary-loudness point >= steady - 4 dB, minus 0.25 s."""
    ok = np.nonzero(lk >= steady - 4.0)[0]
    t = float(lk_t[ok[-1]]) if len(ok) else dur * 0.8
    return round(min(dur, t) - 0.25, 3)


def hi_share(x: np.ndarray, t0: float, t1: float) -> float:
    """Share of the energy above the 1.8 kHz complementary split (the one violins_engine.tilt uses), as a
    linear fraction 0..1, over [t0, t1]."""
    from violins_engine import _LP
    from scipy import signal
    m = to_mono(np.asarray(x, dtype=np.float64))[int(t0 * SR): int(t1 * SR)]
    lo = signal.sosfilt(_LP, m)
    hi = m - lo
    return float(np.sum(hi ** 2) / (np.sum(m ** 2) + 1e-30))


def brightness_fit(samples: list[dict], max_db: float = 6.0) -> None:
    """Per (articulation, layer): fit the upper-band share (dB) against pitch with a straight line and give
    every sample the static high-band gain (hi_db) that moves it onto the line. The library's takes jump
    by +-5 dB in brightness from one zone to the next (and the soft/loud layers of tremolo, spiccato and
    pizzicato differ in level, hardly in timbre); after this the timbre runs evenly across the keyboard
    and the dynamic brightness is set by instrument.py, consistently."""
    groups: dict = {}
    for d in samples:
        # sustain: one line per layer (the loud takes are consistently brighter: keep that); tremolo,
        # spiccato, pizzicato: one line for both layers (their layer difference is random from zone to zone)
        groups.setdefault((d["art"], d["layer"] if d["art"] == "sus" else "*"), []).append(d)
    for g in groups.values():
        k = np.array([d["key"] for d in g], dtype=float)
        sh = np.array([10 * np.log10(max(d["hi_share"], 1e-9)) for d in g])
        coef = np.polyfit(k, sh, 1)
        for d in g:
            t = 10 ** (np.polyval(coef, d["key"]) / 10)
            s0 = max(d["hi_share"], 1e-9)
            t = min(max(t, 1e-6), 0.999)
            gain = (t / (1 - t)) * ((1 - s0) / s0)
            d["hi_db"] = round(float(np.clip(10 * np.log10(gain), -max_db, max_db)), 2)
            d["hi_share_fit_db"] = round(float(np.polyval(coef, d["key"])), 2)


def measure(item: dict) -> dict:
    lib = library("vsco2ce")
    x = load_sample(lib / item["file"])
    m = to_mono(x.astype(np.float64))
    dur = len(m) / SR
    on = onset_time(m)
    hz = midi_to_hz(item["key"])
    sustained = item["art"] in SUSTAINED
    if sustained:     # pitch window: from the end of the attack over the first 4 s (what most notes play)
        t0, t1 = on + 0.12, min(dur - 0.3, on + 4.0)
    else:             # one-shots: the same window the contract test uses on a rendered note
        t0, t1 = on + 0.03, min(dur, on + 0.6)
    f = measure_f0(x, hz, t0=t0, t1=t1)
    lobe = lobe_pitch(x, hz, t0, t1)
    tt, lk = loudness_curve(x, 0.4, 0.05)
    after = tt >= on
    first2 = after & (tt <= on + 2.0 + 0.2)
    mmax2 = float(lk[first2].max())
    steady = (tt >= on + 0.5) & (tt <= on + 3.0)
    lufs_steady = float(np.median(lk[steady])) if (sustained and steady.any()) else mmax2
    seg = x[int(t0 * SR): int(t1 * SR)]
    from violins_engine import oneshot_end
    d = {**item, "seconds": round(dur, 3), "onset_s": round(on, 4),
         "hi_share": hi_share(x, t0, t1),
         "cents": round(lobe, 2), "cents_argmax": round(f["cents"], 2), "f0_method": f["method"],
         "lufs_mmax_2s": round(mmax2, 2), "lufs_steady": round(lufs_steady, 2),
         "peak_db": round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 2),
         "attack_s": round(attack_time(m, on), 3),
         "centroid_hz": round(spectral_centroid(seg), 1)}
    if not sustained:
        d["end_s"] = round(on + oneshot_end(m[int(on * SR):]), 3)
    if sustained:
        # slow level profile, 0.5 s steps from onset (dB rel. the steady median)
        prof = []
        for k in range(int((dur - on) / 0.5)):
            sel = (tt >= on + k * 0.5) & (tt < on + (k + 1) * 0.5)
            if sel.any():
                prof.append(round(float(np.median(lk[sel]) - lufs_steady), 1))
        d["level_profile_db"] = prof
        d["usable_end_s"] = usable_end(tt, lk, lufs_steady, dur)
        d.update(vibrato(m, f["hz"], on + 0.5, min(dur - 0.3, on + 6.0)))

    return d


def conditioned_loudness(d: dict) -> None:
    """Pass 2: loudness and tuning of the sample as instrument.py will play it (onset-trimmed,
    brightness-corrected, levelled / cut / shaped): steady median loudness for sustained samples, momentary
    max for one-shots; pitch (gated YIN mean, the tuning instrument.py uses; lobe centroid kept for
    comparison) over the same windows as pass 1."""
    from violins_engine import conditioned
    sustained = d["art"] in SUSTAINED
    ta, keep, acc = COND.get((d["art"], d["layer"]), (0.0, 0.0, 3.0))
    end = d["usable_end_s"] if sustained else d["end_s"]
    xc = conditioned(d["file"], d["onset_s"], end, ta, keep, sustained, d["hi_db"], accent_db=acc,
                     shape=None if sustained else d["art"])
    t2, l2 = loudness_curve(xc, 0.4, 0.05)
    # tuning measured on the sample as it is played (the one-shots' transient shaping re-weights the
    # attack, where an ensemble's pitch differs from its ring), windows as in measure()
    d["cents_raw"] = d["cents"]
    w = (0.12, min(len(xc) / SR - 0.3, 4.0)) if sustained else (0.03, min(len(xc) / SR, 0.6))
    d["cents_lobe"] = round(lobe_pitch(xc, midi_to_hz(d["key"]), *w), 2)
    d["cents"] = round(yin_pitch(xc, midi_to_hz(d["key"]), *w), 2)
    if sustained:
        sel = (t2 >= ta + 0.3) & (t2 <= 4.0)
        d["lufs_cond"] = round(float(np.median(l2[sel])), 2)
    else:
        d["lufs_cond"] = round(float(l2.max()), 2)
    d["cond_len_s"] = round(len(xc) / SR, 3)


def main() -> None:
    items = inventory()
    out = []
    for it in items:
        d = measure(it)
        out.append(d)
    brightness_fit(out)
    for d in out:
        conditioned_loudness(d)
        print(f"   {d['art']:5s} {midi_to_name(d['key']):4s} {d['layer']} rr{d['rr']}  hi_db {d['hi_db']:+5.1f}  "
              f"lufs_cond {d['lufs_cond']:6.1f}  end {d.get('end_s', d.get('usable_end_s'))}")
        print(f"{d['art']:5s} {midi_to_name(d['key']):4s} {d['layer']} rr{d['rr']}  {d['cents']:+6.1f}c ({d['cents_argmax']:+6.1f})  "
              f"on {d['onset_s']:.3f}s  att {d['attack_s']:.2f}s  L2 {d['lufs_mmax_2s']:6.1f}  Ls {d['lufs_steady']:6.1f}  "
              f"pk {d['peak_db']:6.1f}  cen {d['centroid_hz']:6.0f}  {d.get('vib_rate_hz', '')} {d.get('vib_depth_cents_rms', '')} "
              f"{d.get('drift_cents_pp', '')}")
    CAL_PATH.write_text(json.dumps({"library": "vsco2ce", "sr": SR, "samples": out}, indent=1), encoding="utf-8", newline="\n")
    print("wrote", CAL_PATH)


if __name__ == "__main__":
    main()
