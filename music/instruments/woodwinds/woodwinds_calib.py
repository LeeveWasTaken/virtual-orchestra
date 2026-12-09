"""Per-sample measurement of the VSCO 2 CE woodwind samples (and, v7, of the University of Iowa bass clarinet's)
-> calibration.json.

    python music/instruments/woodwinds/woodwinds_calib.py                      (all sets, ~3 min)
    python music/instruments/woodwinds/woodwinds_calib.py picc_sus picc_stac   (only these; the other lines stay)
    python music/instruments/woodwinds/woodwinds_calib.py bcl_sus eh_sus eh_stac   (v7: bass clarinet, English horn)

For every sample the instruments use, measured on the 48 kHz cached audio:
  f0 / tuning     pitch track (10 ms hop, 4096-pt frames, harmonic-weighted peak picking with parabolic
                  interpolation), mean over the steady part, in cents against the SFZ root
  vibrato         depth (cents, sine amplitude of the 2.5-12 Hz part of the pitch track) and rate (Hz)
  envelope        onset (first 10 ms frame above max-35 dB), attack (onset -> steady-3 dB), sustain end
                  (last frame above steady-6 dB), steady level
  loudness        median momentary loudness over the steady part (LUFS), momentary max
  timbre          spectral centroid of the steady part (Hz)

Run:  python music/instruments/woodwinds/woodwinds_calib.py      (about a minute; writes calibration.json)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import SR  # noqa: E402
from core.analysis import loudness_curve  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.sfz import parse_sfz  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

HERE = Path(__file__).resolve().parent
CAL_PATH = HERE / "calibration.json"

# set name -> (sfz file, kind)
SETS = {
    "flute_nv": ("FluteSusNV.sfz", "sus"), "flute_vib": ("FluteSusVib.sfz", "sus"),
    "flute_exp": ("FluteExpVib.sfz", "sus"), "flute_stac": ("FluteStac.sfz", "stac"),
    "oboe_nv": ("OboeSusNV.sfz", "sus"), "oboe_vib": ("OboeSusVib.sfz", "sus"), "oboe_stac": ("OboeStac.sfz", "stac"),
    "clar_sus": ("ClarinetSus.sfz", "sus"), "clar_stac": ("ClarinetStac.sfz", "stac"),
    "bsn_sus": ("BassoonSus.sfz", "sus"), "bsn_vib": ("BassoonVib.sfz", "sus"), "bsn_stac": ("BassoonStac.sfz", "stac"),
    # piccolo (v6): ten recordings, one dynamic, one take each
    "picc_sus": ("PiccoloSus.sfz", "sus"), "picc_stac": ("PiccoloStac.sfz", "stac"),
    # contrabassoon (v6): the BASSOON's recordings, measured again with more harmonics (they are played an octave
    # down, where 40 harmonics of the lowest notes end at 1.2 kHz); the instrument transposes them, not this file
    "cbsn_sus": ("BassoonSus.sfz", "sus"), "cbsn_stac": ("BassoonStac.sfz", "stac"),
    # English horn (v7): the OBOE's recordings, measured again with 60 harmonics (they are played a fifth down, where
    # 40 harmonics of the lowest note end at 6.6 kHz); the instrument transposes them, not this file
    "eh_sus": ("OboeSusNV.sfz", "sus"), "eh_stac": ("OboeStac.sfz", "stac"),
    # bass clarinet (v7): no SFZ, one file per semitone (FILE_SETS); bcl_att has no files of its own: it is the name
    # under which the sustains' attacks serve as the staccato takes (level_calibration.json keeps them apart)
    "bcl_sus": ("", "sus"), "bcl_att": ("", "sus"),
}
# sets without an SFZ: (library, file-name pattern with note name and octave, SFZ-style velocity range). University
# of Iowa Musical Instrument Samples, bass clarinet: 46 single notes Db2-Bb5, ff only, named by SOUNDING pitch
# (measured: BassClarinet.ff.Db2 sounds 69.2 Hz). The velocity range puts the one recorded dynamic at 117 / 127.
FILE_SETS = {"bcl_sus": ("iowa_bass_clarinet", r"BassClarinet\.ff\.([A-G]b?)(\d)\.stereo\.aif$", (107, 127))}
_NOTE = {"C": 0, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "Gb": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}
# VSCO's piccolo SFZ maps every file an octave BELOW what it sounds: the file names and key centres are the written
# pitch (measured: piccolo_G4_sustain1.wav, key centre 67, sounds 785.9 Hz = G5). The regions are moved to where
# the recordings sound.
KEY_SHIFT = {"picc_sus": 12, "picc_stac": 12}
HARM_KMAX = {"cbsn_sus": 120, "cbsn_stac": 120,      # harmonics measured per sample (default 40)
             "eh_sus": 60, "eh_stac": 60, "bcl_sus": 120}
# sustains the library recorded WITH vibrato and has no straight take of (piccolo: 4-15 cents at 5.2-5.6 Hz): the
# whole pitch curve is stored (vcurve) and the engine removes it when it loads the take (woodwinds_engine.devibrato)
# v7, bass clarinet: no vibrato, but the pitch of a take wanders by 1-14 cents (10th-90th percentile) over its two
# seconds, and a short note reads a short stretch of it
# English horn: the oboe's takes are in tune on average, but 5-11 cents sharp in places just after the attack, where a
# slurred sixteenth reads them (the oboe itself has that; the English horn, a solo instrument, does not keep it)
DEVIB = {"picc_sus", "bcl_sus", "eh_sus"}
LOW_FRAMES = {"bcl_sus"}      # sets whose low notes are tracked with 171 ms frames (the older sets keep 85 ms: their
                              # numbers are in calibration.json and The Tithe's golden hashes rest on them)


def set_regions(set_name: str):
    sfz, _ = SETS[set_name]
    if not sfz:                # a set without an SFZ: one region per file, on its own key
        if set_name not in FILE_SETS:
            return []
        import re
        from core.sfz import Region
        lib, pat, (lov, hiv) = FILE_SETS[set_name]
        out = []
        for f in sorted(library(lib).iterdir()):
            mt = re.match(pat, f.name)
            if mt:
                k = 12 * (int(mt.group(2)) + 1) + _NOTE[mt.group(1)]
                out.append(Region(sample=f, lokey=k, hikey=k, root=k, lovel=lov, hivel=hiv))
        return sorted(out, key=lambda r: r.root)
    regs = parse_sfz(library("vsco2ce") / sfz)
    seen, out = set(), []
    sh = KEY_SHIFT.get(set_name, 0)
    for r in regs:            # the oboe staccato SFZ lists one file twice: keep unique files
        if r.sample.name in seen:
            continue
        seen.add(r.sample.name)
        if sh:
            from dataclasses import replace
            r = replace(r, lokey=r.lokey + sh, hikey=r.hikey + sh, root=r.root + sh)
        out.append(r)
    return out


def mono(x):
    return x.mean(axis=1).astype(np.float64) if x.ndim == 2 else x.astype(np.float64)


def env_db(m: np.ndarray, win: float = 0.01) -> np.ndarray:
    w = int(win * SR)
    n = len(m) // w
    e = np.sqrt((m[: n * w].reshape(n, w) ** 2).mean(axis=1) + 1e-20)
    return 20 * np.log10(e)


def pitch_track(m: np.ndarray, f_exp: float, t0: float, t1: float, hop: float = 0.01, nfr: int = 4096,
                search_cents: float = 70.0, kmax: int = 8) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(times, cents vs f_exp, frame level dB). Harmonic-weighted: each harmonic k (k*f < 6 kHz) gives
    f_k/k; harmonics within 25 dB of the strongest are averaged, weighted by magnitude."""
    h = int(hop * SR)
    i0, i1 = int(t0 * SR), min(len(m) - nfr, int(t1 * SR))
    if i1 <= i0:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    starts = np.arange(i0, i1, h)
    win = np.hanning(nfr)
    nfft = nfr * 4
    freqs = np.fft.rfftfreq(nfft, 1 / SR)
    ks = [k for k in range(1, kmax + 1) if k * f_exp < 6000]
    out_c, out_l = [], []
    for s0 in range(0, len(starts), 200):
        st = starts[s0:s0 + 200]
        fr = np.stack([m[s:s + nfr] for s in st]) * win
        sp = 20 * np.log10(np.abs(np.fft.rfft(fr, nfft, axis=1)) + 1e-12)
        for row in sp:
            ests, mags = [], []
            for k in ks:
                lo, hi = k * f_exp * 2 ** (-search_cents / 1200), k * f_exp * 2 ** (search_cents / 1200)
                a, b = np.searchsorted(freqs, lo), np.searchsorted(freqs, hi)
                if b - a < 3:
                    continue
                i = a + int(np.argmax(row[a:b]))
                if 0 < i < len(row) - 1:
                    y0, y1, y2 = row[i - 1], row[i], row[i + 1]
                    den = y0 - 2 * y1 + y2
                    p = 0.5 * (y0 - y2) / den if den != 0 else 0.0
                else:
                    p = 0.0
                ests.append((i + p) * SR / nfft / k)
                mags.append(y1)
            if not ests:
                out_c.append(np.nan); out_l.append(-200.0); continue
            mags = np.array(mags); ests = np.array(ests)
            sel = mags > mags.max() - 25
            w = 10 ** (mags[sel] / 20)
            f = float((ests[sel] * w).sum() / w.sum())
            out_c.append(1200 * np.log2(f / f_exp))
            out_l.append(float(mags.max()))
    t = (starts + nfr / 2) / SR
    return t, np.array(out_c), np.array(out_l)


def vibrato_stats(t: np.ndarray, c: np.ndarray) -> tuple[float, float]:
    """(depth cents as sine amplitude, rate Hz) of the 2.5-12 Hz component of a 100 Hz-sampled track."""
    ok = np.isfinite(c)
    if ok.sum() < 60:
        return 0.0, 0.0
    c = np.interp(np.arange(len(c)), np.nonzero(ok)[0], c[ok])
    from scipy import signal
    sos = signal.butter(2, [2.5, 12.0], "band", fs=100.0, output="sos")
    v = signal.sosfiltfilt(sos, c - c.mean())
    v = v[25:-25] if len(v) > 80 else v
    depth = float(np.sqrt(2) * v.std())
    spec = np.abs(np.fft.rfft(v * np.hanning(len(v)), 4096))
    fq = np.fft.rfftfreq(4096, 0.01)
    band = (fq >= 3) & (fq <= 9)
    rate = float(fq[band][np.argmax(spec[band])])
    return depth, rate


def centroid(m: np.ndarray) -> float:
    from scipy import signal
    f, p = signal.welch(m, SR, nperseg=8192)
    return float((f * p).sum() / (p.sum() + 1e-30))


def measure_sustain(path: Path, root: float, kmax: int = 40, nfr: int = 4096) -> dict:
    x = load_sample(path)
    m = mono(x)
    e = env_db(m)
    emax = e.max()
    on_i = int(np.argmax(e > emax - 35))
    onset = on_i * 0.01
    # steady level: median over the loud body (frames within 12 dB of max, after onset)
    body = e[on_i:]
    loud = body[body > emax - 12]
    steady = float(np.median(loud)) if len(loud) else emax
    att_i = int(np.argmax(body > steady - 3))
    attack = att_i * 0.01
    above = np.nonzero(body > steady - 6)[0]
    sus_end = onset + (above[-1] * 0.01 if len(above) else len(body) * 0.01)
    # steady region for pitch / loudness: from attack+0.25 s to sus_end-0.3 s (at least 0.5 s)
    s0 = onset + attack + 0.25
    s1 = max(s0 + 0.5, sus_end - 0.3)
    t, c, lv = pitch_track(m, midi_to_hz(root), s0, s1, nfr=nfr)
    good = np.isfinite(c) & (lv > lv.max() - 20) if len(lv) else np.zeros(0, bool)
    cents = float(np.mean(c[good])) if good.sum() else float("nan")
    cents_med = float(np.median(c[good])) if good.sum() else float("nan")
    drift = float(np.percentile(c[good], 90) - np.percentile(c[good], 10)) if good.sum() > 10 else 0.0
    vd, vr = vibrato_stats(t, c)
    tl, lk = loudness_curve(x, 0.4, 0.05)
    sel = (tl >= s0) & (tl <= s1)
    lufs_steady = float(np.median(lk[sel])) if sel.any() else float(lk.max())
    # amplitude modulation depth (dB) in the vibrato band
    es = e[int(s0 * 100):int(s1 * 100)]
    am = 0.0
    if len(es) > 60:
        from scipy import signal
        sos = signal.butter(2, [2.5, 12.0], "band", fs=100.0, output="sos")
        am = float(np.sqrt(2) * signal.sosfiltfilt(sos, es - es.mean()).std())
    seg = m[int(s0 * SR):int(s1 * SR)]
    noise = float(np.percentile(e[: max(1, on_i)], 50)) if on_i > 2 else float(e[-5:].min())
    # perceptual onset: first 10 ms frame within 20 dB of the steady level (where the note "starts"),
    # end of attack: first frame within 3 dB of it; early loudness: median momentary loudness over the
    # 2 s after the onset (what a typical note plays - used for the loudness normalisation)
    t20 = float(np.argmax(e > steady - 20) * 0.01)
    t3 = float(np.argmax(e > steady - 3) * 0.01)
    sel_e = (tl >= t20 + 0.25) & (tl <= min(t20 + 2.25, max(t20 + 0.8, sus_end)))
    lufs_early = float(np.median(lk[sel_e])) if sel_e.any() else lufs_steady
    return {"t20_s": round(t20, 3), "t3_s": round(t3, 3), "lufs_early": round(lufs_early, 2),
            "hbright_db": round(harmonic_brightness(seg[: int(1.0 * SR)], midi_to_hz(root + cents / 100)), 2),
            "harm_db": harmonic_levels(seg[: int(1.0 * SR)], midi_to_hz(root + cents / 100), kmax=kmax),
            "noise_db": round(noise, 1), "len_s": round(len(m) / SR, 3), "onset_s": round(onset, 3), "attack_s": round(attack, 3),
            "sus_end_s": round(sus_end, 3), "steady_db": round(steady, 2), "peak_db": round(float(emax), 2),
            "cents": round(cents, 2), "cents_median": round(cents_med, 2), "drift_cents": round(drift, 2),
            "vib_depth_cents": round(vd, 2), "vib_rate_hz": round(vr, 2), "am_depth_db": round(am, 2),
            "lufs_steady": round(lufs_steady, 2), "lufs_mmax": round(float(lk.max()), 2),
            "centroid_hz": round(centroid(seg), 1), "end_db": round(float(e[-1]), 1)}


def harmonic_brightness(m: np.ndarray, f0: float) -> float:
    """dB of the energy in the harmonics at or above max(3.5 f0, 1200 Hz) relative to those below (peaks
    only: noise between the harmonics does not count). A timbre measure independent of level and noise
    floor; the 1.2 kHz floor keeps the low bassoon's formant (300-600 Hz) on the 'body' side."""
    n = len(m)
    if n < 4096:
        return float("nan")
    split = max(3.5 * f0, 1200.0)
    nfft = 1 << int(np.ceil(np.log2(n)))
    sp = np.abs(np.fft.rfft(m * np.hanning(n), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / SR)
    lo = hi = 0.0
    for k in range(1, 80):
        f = k * f0
        if f > 12000:
            break
        a, b = np.searchsorted(fq, f * 0.97), np.searchsorted(fq, f * 1.03)
        e = sp[a:b].max() if b > a else 0.0
        if f < split:
            lo += e
        else:
            hi += e
    return float(10 * np.log10((hi + 1e-30) / (lo + 1e-30)))


def harmonic_levels(m: np.ndarray, f0: float, fmax: float = 14000.0, kmax: int = 40) -> list:
    """Peak level (dB re the strongest) of harmonics 1..K (K f0 <= fmax): the note's spectral envelope.
    The instrument uses it to compute, for any pitch shift and shelf gain, the harmonic centroid and the
    K-weighted loudness of a recording without rendering it."""
    n = len(m)
    if n < 2048:
        return []
    nfft = 1 << int(np.ceil(np.log2(n)) + 1)
    sp = np.abs(np.fft.rfft(m * np.hanning(n), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / SR)
    out = []
    for k in range(1, kmax + 1):
        f = k * f0
        if f > fmax:
            break
        a, b = np.searchsorted(fq, f * 0.97), np.searchsorted(fq, f * 1.03)
        out.append(float(sp[a:b].max()) if b > a else 1e-30)
    v = 10 * np.log10(np.array(out) + 1e-30)
    return [round(float(x), 1) for x in v - v.max()]


def _vtrack(m: np.ndarray, root: float) -> np.ndarray:
    """Pitch (cents vs root) of a whole sustain at 10 ms steps from 0 s: 43 ms frames every 5 ms, frames within
    35 dB of the loudest, median-5 (25 ms: a 5.5 Hz vibrato keeps 99 % of its depth), held flat outside them.
    Low notes (bass clarinet): the frame holds at least six periods (43 ms does from 139 Hz up; 85 ms from 70 Hz,
    171 ms below), or neighbouring harmonics are not resolved."""
    from scipy.ndimage import median_filter
    nfr = max(2048, 1 << int(np.ceil(np.log2(6.0 * SR / midi_to_hz(root)))))
    tt, cc, ll = pitch_track(m, midi_to_hz(root), 0.0, len(m) / SR - 0.05, hop=0.005, nfr=nfr, search_cents=100)
    ok = np.isfinite(cc) & (ll > ll.max() - 35)
    idx = np.nonzero(ok)[0]
    cf = np.interp(np.arange(len(cc)), idx, cc[idx])
    cf[: idx[0]] = cf[idx[0]]
    cf[idx[-1]:] = cf[idx[-1]]
    cf = median_filter(cf, 5, mode="nearest")
    return np.interp(np.arange(0.0, len(m) / SR, 0.01), tt, cf)


def measure_vcurve(path: Path, root: float, d: dict, nfr: int = 4096) -> dict:
    """The pitch curve of a sustain recorded with vibrato, and what is left of the vibrato once the engine has
    removed it (two passes: the second measures the flattened take and adds what the first one missed)."""
    from woodwinds_engine import devibrato
    x = load_sample(path)
    s0, s1 = d["onset_s"] + d["attack_s"] + 0.25, max(d["onset_s"] + d["attack_s"] + 0.75, d["sus_end_s"] - 0.3)
    cur = _vtrack(mono(x), root)
    tg = np.arange(len(cur)) * 0.01
    for _ in range(2):
        y = devibrato(x, np.stack([tg, cur - d["cents"]], axis=1))
        res = _vtrack(mono(y), root)                       # the flattened take: what is left, on ITS time axis
        res = res - float(np.mean(res[int(s0 * 100):int(s1 * 100)]))
        n = min(len(cur), len(res))
        cur[:n] = cur[:n] + res[:n]
    y = devibrato(x, np.stack([tg, cur - d["cents"]], axis=1))
    t, c, lv = pitch_track(mono(y), midi_to_hz(root), s0, s1, nfr=nfr)
    good = np.isfinite(c) & (lv > lv.max() - 20)
    vd, _ = vibrato_stats(t, c)
    return {"vcurve": [round(float(v), 2) for v in cur], "vib_resid_cents": round(vd, 2),
            "cents_flat": round(float(np.mean(c[good])), 2),
            "drift_flat_cents": round(float(np.percentile(c[good], 90) - np.percentile(c[good], 10)), 2)}


def measure_stac(path: Path, root: float, kmax: int = 40) -> dict:
    x = load_sample(path)
    m = mono(x)
    e = env_db(m)
    emax = e.max()
    on_i = int(np.argmax(e > emax - 35))
    pk_i = int(np.argmax(e))
    after = e[pk_i:]
    d20 = int(np.argmax(after < emax - 20)) * 0.01 if (after < emax - 20).any() else len(after) * 0.01
    d40 = int(np.argmax(after < emax - 40)) * 0.01 if (after < emax - 40).any() else len(after) * 0.01
    # pitch: energy-weighted mean of a 43 ms / 5 ms-hop track over the note (frames within 20 dB of the
    # loudest) - what the ear integrates for a short note whose pitch moves during the tongued attack
    t, c, lv = pitch_track(m, midi_to_hz(root), on_i * 0.01, on_i * 0.01 + 0.5, hop=0.005,
                           nfr=2048 if root > 55 else 4096, search_cents=100)
    good = np.isfinite(c) & (lv > lv.max() - 20) if len(lv) else np.zeros(0, bool)
    if good.sum():
        w = 10 ** (lv[good] / 10)
        cents = float((c[good] * w).sum() / w.sum())
        spread = float(np.sqrt((((c[good] - cents) ** 2) * w).sum() / w.sum()))
    else:
        cents, spread = float("nan"), 0.0
    tl, lk = loudness_curve(x, 0.4, 0.05)
    seg = m[on_i * 480: on_i * 480 + int(0.15 * SR)]
    t20 = float(np.argmax(e > emax - 20) * 0.01)          # perceptual onset (20 dB under the peak)
    # pitch curve over the note (for time-varying correction: tongued staccato notes scoop by up to
    # +-50 cents) and the recorded room tail after it: 5 ms track, frames within 40 dB of the loudest,
    # median-7 + mean-9 smoothed, held flat
    # before the first and after the last reliable frame; stored at 10 ms steps (file time, s)
    nfr = 2048 if root > 55 else 4096
    tt, cc, ll = pitch_track(m, midi_to_hz(root), max(0.0, t20 - 0.02), t20 + 0.6, hop=0.005, nfr=nfr,
                             search_cents=100)
    curve = []
    if len(cc):
        ok = np.isfinite(cc) & (ll > ll.max() - 40)
        if ok.sum() >= 3:
            from scipy.ndimage import median_filter, uniform_filter1d
            idx = np.nonzero(ok)[0]
            cf = np.interp(np.arange(len(cc)), idx, cc[idx])
            cf[: idx[0]] = cf[idx[0]]
            cf[idx[-1]:] = cf[idx[-1]]
            cf = uniform_filter1d(median_filter(cf, 7, mode="nearest"), 9, mode="nearest")
            grid = np.arange(0.0, max(tt[-1], t20 + 0.6) + 0.01, 0.01)
            curve = [[round(float(g), 3), round(float(v), 2)] for g, v in zip(grid, np.interp(grid, tt, cf))]
    pk_rel = np.nonzero(e[pk_i:] < emax - 15)[0]
    body_end = (pk_i + pk_rel[0]) * 0.01 if len(pk_rel) else len(e) * 0.01
    t3 = float(np.argmax(e > emax - 3) * 0.01)            # first frame within 3 dB of the peak (v7: where a short note
                                                          # has spoken; sets added since carry it)
    return {"t20_s": round(t20, 3), "t3_s": round(t3, 3), "pcurve": curve, "body_end_s": round(float(body_end), 3), "len_s": round(len(m) / SR, 3), "onset_s": round(on_i * 0.01, 3), "peak_t_s": round(pk_i * 0.01, 3),
            "decay20_s": round(d20, 3), "decay40_s": round(d40, 3), "peak_db": round(float(emax), 2),
            "cents": round(cents, 2), "pitch_spread_cents": round(spread, 2),
            "lufs_mmax": round(float(lk.max()), 2), "centroid_hz": round(centroid(seg), 1),
            "hbright_db": round(harmonic_brightness(seg, midi_to_hz(root + cents / 100)), 2),
            "harm_db": harmonic_levels(seg, midi_to_hz(root + cents / 100), kmax=kmax),
            "end_db": round(float(e[-1]), 1)}


def run(sets=None) -> dict:
    data = json.loads(CAL_PATH.read_text(encoding="utf-8")) if CAL_PATH.exists() else {"samples": {}}
    data.setdefault("samples", {})
    for sn in (sets or SETS):
        kind = SETS[sn][1]
        for r in set_regions(sn):
            key = f"{sn}/{r.sample.name}"
            fn = measure_sustain if kind == "sus" else measure_stac
            kw = {}
            if sn in LOW_FRAMES and r.root_pitch < 46:      # under 117 Hz a 85 ms frame does not resolve the harmonics
                kw["nfr"] = 8192
            d = fn(r.sample, r.root_pitch, HARM_KMAX.get(sn, 40), **kw)
            if sn in DEVIB:
                d.update(measure_vcurve(r.sample, r.root_pitch, d, **kw))
                print(f"   vibrato {d['vib_depth_cents']:.1f} c -> {d['vib_resid_cents']:.2f} c after removal; pitch "
                      f"{d['cents']:+.2f} -> {d['cents_flat']:+.2f} c; p10-p90 {d['drift_cents']:.1f} -> {d['drift_flat_cents']:.1f} c")
            d["sfz_root"] = r.root_pitch
            data["samples"][key] = d
            print(f"{key:50s} root {r.root_pitch:5.1f} cents {d['cents']:7.2f} "
                  + (f"vib {d['vib_depth_cents']:5.1f}c@{d['vib_rate_hz']:.1f} am {d['am_depth_db']:.1f} on {d['onset_s']:.2f} att {d['attack_s']:.2f} end {d['sus_end_s']:.1f}/{d['len_s']:.1f} lufs {d['lufs_steady']:.1f} cen {d['centroid_hz']:.0f}"
                     if kind == "sus" else f"on {d['onset_s']:.2f} d20 {d['decay20_s']:.2f} d40 {d['decay40_s']:.2f} lufs {d['lufs_mmax']:.1f} cen {d['centroid_hz']:.0f} end {d['end_db']:.0f}"), flush=True)
    data["doc"] = ("Per-sample measurements of the VSCO 2 CE woodwind samples (48 kHz cache), written by "
                   "woodwinds_calib.py. cents = pitch vs the SFZ root (the piccolo's: the SFZ root + 12, where the "
                   "files sound; cbsn_* = the bassoon's files again with 120 harmonics, for the contrabassoon; "
                   "eh_* = the oboe's files again with 60 harmonics, for the English horn; bcl_sus = the University "
                   "of Iowa bass clarinet, 46 notes at ff, cents vs the pitch in the file name) "
                   "(sustain: mean of the steady part; staccato: "
                   "energy-weighted) - the instrument plays every sample at root + cents; pcurve = staccato pitch "
                   "curve [file s, cents] (flattened at render); t20/t3 = perceptual onset / end of attack; "
                   "lufs_early (sustain) / lufs_mmax (staccato) = loudness normalisation; harm_db = harmonic levels "
                   "(timbre normalisation, woodwinds_timbre.py); body_end_s = end of a staccato's tone; vcurve (piccolo "
                   "sustains, recorded with vibrato; bass clarinet: its pitch drift) = the file's pitch in cents at "
                   "10 ms steps from 0 s, removed "
                   "when the take is loaded; vib_resid_cents = the vibrato left after that.")
    write_cal(data)
    return data


def write_cal(data: dict) -> None:
    """One line per sample (diff-friendly, compact)."""
    lines = ["{", f' "doc": {json.dumps(data.get("doc", ""))},', ' "samples": {']
    keys = sorted(data["samples"])
    for i, k in enumerate(keys):
        lines.append(f"  {json.dumps(k)}: {json.dumps(data['samples'][k], sort_keys=True, separators=(',', ':'))}"
                     + ("," if i < len(keys) - 1 else ""))
    lines += [" }", "}"]
    CAL_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    run(sys.argv[1:] or None)
