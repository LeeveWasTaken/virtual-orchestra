"""Second pass over VocalSet: every held note of the plain techniques, measured finely and given a loop.

    python -I music/instruments/voice/voice_cut.py [procs]     # -> _work/cuts/<singer>.json (about 6 min, 4 procs)

Reads _work/notes.json (voice_survey.py: where the notes are) and, for the notes with a steady core of at least
0.25 s in long tones (forte, pp, straight), slow arpeggios and slow scales (forte, piano, straight), measures
  * the pitch every 5 ms (voice_track.track_near: within 3.5 semitones of the note), the vibrato's rate and width,
  * a loop inside the core: two points with the same pitch, the same direction of the vibrato and the same level,
    as far apart as possible, then moved by less than a period until the waveforms before them lie on each other
    (the correlation is kept as the loop's quality); the note's pitch is the mean over that loop, so that a note
    held on the loop is in tune,
  * the level (K-weighted, the weighting of loudness meters), the file's noise floor, energy in six bands and a
    third-octave spectrum (for comparing vowels and dynamics).
Nothing is written into the library and nothing in it is executed.
"""
from __future__ import annotations

import json
import site
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
site.addsitedir(site.getusersitepackages())
for _p in (str(HERE), str(HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np  # noqa: E402
from scipy import signal  # noqa: E402

from core.dsp import biquad  # noqa: E402
from voice_survey import WORK, load_track, midi_of, read  # noqa: E402
from voice_track import track_near  # noqa: E402

CUTS = WORK / "cuts"
TECHS = {("long_tones", "forte"): "f", ("long_tones", "pp"): "p", ("long_tones", "straight"): "s",
         ("arpeggios", "slow_forte"): "f", ("arpeggios", "slow_piano"): "p", ("arpeggios", "straight"): "s",
         ("scales", "slow_forte"): "f", ("scales", "slow_piano"): "p", ("scales", "straight"): "s"}
CTX = {"long_tones": "long", "arpeggios": "arp", "scales": "scale"}
FH = 0.005                         # hop of the fine pitch track, seconds
BANDS = (0, 500, 1000, 2000, 4000, 8000, 22050)
THIRDS = [200 * 2 ** (k / 3) for k in range(17)]          # 200 Hz .. 8 kHz centres


def kweight(x, sr):
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, sr), biquad("highpass", 38.0, 0.5, 0.0, sr)])
    return signal.sosfilt(sos, x)


def find_loop(m, lv, t, vib_hz: float, vib_c: float):
    """Loop points (frame indices i < j) in a core: same pitch, same pitch slope, same level, far apart.
    m: pitch in cents (lightly smoothed), lv: level in dB, both per fine frame."""
    n = len(m)
    d = np.gradient(m) / FH                                     # cents per second
    dscale = max(60.0, 2 * np.pi * max(vib_hz, 4.0) * max(vib_c, 4.0) * 0.35)
    lo = 8                                                      # 40 ms before the first point: the crossfade
    if n < lo + 30:
        return None
    I = np.arange(lo, n - 4)
    # mismatch of a pair: 1.0 = 3 cents of pitch, or a third of the vibrato's steepest slope, or 0.5 dB of level
    c = (np.abs(m[I][:, None] - m[I][None, :]) / 3.0 + np.abs(d[I][:, None] - d[I][None, :]) / dscale
         + np.abs(lv[I][:, None] - lv[I][None, :]) / 0.5)
    L = (I[None, :] - I[:, None]).astype(float)
    ok = (L >= 24) & (c < 8.0)                                  # at least 120 ms
    if not ok.any():
        return None
    # length counts (as a share of what the core allows), a mismatch costs: 1.0 of mismatch = 8 % of the length
    score = np.where(ok, L / (n - lo) - 0.08 * c, -1e9)
    a, b = np.unravel_index(int(np.argmax(score)), score.shape)
    return int(I[a]), int(I[b]), float(c[a, b])


def refine(x, s: int, e: int, period: float, sr: int):
    """Move e by up to 0.6 period so that the 30 ms before e and before s lie on each other. Returns (e, corr)."""
    L = int(0.030 * sr)
    if s - L < 0:
        return e, 0.0
    a = x[s - L:s]
    r = int(np.ceil(0.6 * period))
    best, bc = e, -2.0
    na = np.sqrt(np.sum(a * a)) + 1e-12
    for k in range(-r, r + 1):
        b = x[e + k - L:e + k]
        if len(b) < L:
            continue
        c = float(np.sum(a * b) / (na * (np.sqrt(np.sum(b * b)) + 1e-12)))
        if c > bc:
            best, bc = e + k, c
    return best, bc


def measure_file(row: dict) -> list[dict]:
    layer = TECHS[(row["context"], row["technique"])]
    notes = [n for n in row["notes"] if n["c1"] - n["c0"] >= 0.25]
    if not notes:
        return []
    x, sr = read(row["path"])
    f0c, apc, rmsc, tc, _, _ = load_track(row)
    floor = float(20 * np.log10(np.percentile(rmsc, 5) + 1e-9))
    xk = kweight(x, sr)
    out = []
    for k, n in enumerate(notes):
        key0 = n["midi"] + n["cents"] / 100.0
        fexp = 440.0 * 2 ** ((key0 - 69) / 12)
        a = max(0, int((n["c0"] - 0.10) * sr))
        b = min(len(x), int((n["c1"] + 0.10) * sr))
        f, ap, rms, t = track_near(x[a:b], sr, fexp, 3.5, FH)
        if len(f) < 40:
            continue
        t = t + a / sr
        sel = (t >= n["c0"] + 0.02) & (t <= n["c1"] - 0.02) & (ap < 0.4) & (f > 0)
        if sel.sum() < 36:
            continue
        idx = np.nonzero(sel)[0]
        i0, i1 = idx[0], idx[-1] + 1
        if (~sel[i0:i1]).mean() > 0.05:                         # holes in the core: not a clean note
            continue
        mc = 100 * midi_of(f[i0:i1])                            # cents (absolute, 6900 = A4)
        mc = np.convolve(np.pad(mc, 1, mode="edge"), np.ones(3) / 3, mode="valid")
        tt = t[i0:i1]
        lv = 20 * np.log10(rms[i0:i1] + 1e-12)
        lv = np.convolve(np.pad(lv, 3, mode="edge"), np.ones(7) / 7, mode="valid")
        # vibrato over the core
        y = mc - np.polyval(np.polyfit(np.arange(len(mc)), mc, 1), np.arange(len(mc)))
        w = np.hanning(len(y))
        sp = np.abs(np.fft.rfft(y * w, 8192)) / (w.sum() / 2)
        fr = np.fft.rfftfreq(8192, FH)
        band = (fr >= 3.5) & (fr <= 9.0)
        kk = int(np.argmax(sp * band))
        vib_hz, vib_c = float(fr[kk]), float(sp[kk])
        lp = find_loop(mc, lv, tt, vib_hz, vib_c)
        if lp is None:
            continue
        ia, ib, lcost = lp
        s, e = int(round(tt[ia] * sr)), int(round(tt[ib] * sr))
        mean_loop = float(np.mean(mc[ia:ib]))
        period = sr / (440.0 * 2 ** ((mean_loop / 100 - 69) / 12))
        e, corr = refine(x, s, e, period, sr)
        key = int(round(mean_loop / 100))
        c_s, c_e = int(round(tt[0] * sr)), int(round(tt[-1] * sr))
        seg = xk[c_s:c_e]
        lk = float(10 * np.log10(np.mean(seg ** 2) + 1e-20))
        lk_loop = float(10 * np.log10(np.mean(xk[s:e] ** 2) + 1e-20))
        raw = float(10 * np.log10(np.mean(x[c_s:c_e] ** 2) + 1e-20))
        # spectrum of the core: six wide bands and third octaves (dB re the core's power)
        fw, pw = signal.welch(x[c_s:c_e], sr, nperseg=min(4096, c_e - c_s))
        tot = pw.sum() + 1e-30
        bands = [round(float(10 * np.log10(pw[(fw >= lo) & (fw < hi)].sum() / tot + 1e-12)), 1)
                 for lo, hi in zip(BANDS[:-1], BANDS[1:])]
        thirds = [round(float(10 * np.log10(pw[(fw >= c * 2 ** (-1 / 6)) & (fw < c * 2 ** (1 / 6))].sum() / tot + 1e-12)), 1)
                  for c in THIRDS]
        out.append({
            "file": row["path"], "singer": row["singer"], "vowel": row["vowel"], "ctx": CTX[row["context"]],
            "layer": layer, "midi": key, "cents": round(mean_loop - 100 * key, 1),
            "cents_core": round(float(np.mean(mc)) - 100 * key, 1),
            "n0": int(round(n["t0"] * sr)), "n1": int(round(n["t1"] * sr)), "c0": c_s, "c1": c_e, "ls": s, "le": e,
            "lcost": round(lcost, 2), "lcorr": round(corr, 3),
            "lstep_cents": round(float(mc[ib] - mc[ia]), 1), "lstep_db": round(float(lv[ib] - lv[ia]), 2),
            "lk": round(lk, 2), "lk_loop": round(lk_loop, 2), "raw": round(raw, 2), "floor": round(floor, 1),
            "vib_hz": round(vib_hz, 2), "vib_cents": round(vib_c, 1),
            "half_range": round(float((np.percentile(y, 95) - np.percentile(y, 5)) / 2), 1),
            "drift": round(float(np.polyfit(tt, mc, 1)[0]), 1), "ap": round(float(np.mean(ap[i0:i1])), 3),
            "onset": bool(n["gap_before"] > 0.15), "ending": bool(n["gap_after"] > 0.15),
            "bands": bands, "thirds": thirds})
    return out


def _singer(args) -> str:
    singer, rows = args
    out = []
    for r in rows:
        out += measure_file(r)
    for k, tk in enumerate(out):
        tk["id"] = f"{singer}.{k}"
    (CUTS / f"{singer}.json").write_text(json.dumps(out), encoding="utf-8", newline="\n")
    return f"{singer}: {len(out)} takes from {len(rows)} files"


def main(procs: int = 4) -> None:
    from multiprocessing import Pool
    CUTS.mkdir(parents=True, exist_ok=True)
    rows = json.loads((WORK / "notes.json").read_text(encoding="utf-8"))
    rows = [r for r in rows if r["vowel"] and not r["dup"] and (r["context"], r["technique"]) in TECHS]
    by = {}
    for r in rows:
        by.setdefault(r["singer"], []).append(r)
    with Pool(procs) as pool:
        for msg in pool.imap_unordered(_singer, sorted(by.items())):
            print(msg, flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 4)
