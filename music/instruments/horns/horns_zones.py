"""Horn sample zones: which files, how they are measured (calibration) and how they are prepared for play.

Sources (CC0): VSCO 2 CE, Versilian Studios. SFZ FHornSus.sfz / FHornStac.sfz / FHornMute.sfz, WAVs in
`Brass/F Horn/{sus,stac,mute}/`. One player ("MOHorn"). File names are an octave low; we trust the SFZ keys.

Measurement per file (python music/instruments/horns/horns_calib.py writes calibration.json):
  onset      first 2 ms frame within 30 dB of the attack peak (all layers are aligned on it, so layer
             crossfades never flam)
  cents      tuning over onset+0.12..2.0 s (sus/mute) or 0.03..0.6 s (stac, the contract's window).
  pitch_curve (sus/mute) the take's pitch over its whole held part (0.2 s windows, 0.1 s hop, median-smoothed):
             prepared() reads the take along it, so every stretch sounds at the nominal key (the players
             continue in different stretches; the takes drift by up to ~8 cents). Stac: static correction.
  lk_db      K-weighted level of the steady part (sus/mute) or of the loudest 150 ms (stac). Every zone is
             normalised to the same level, so velocity alone sets the level and layers only change timbre.
  steady     where the held tone is steady (for loops); loop points chosen on whole periods with the best
             waveform correlation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

from core import SR
from core.analysis import _kweight, measure_f0
from core.paths import library
from core.samples import load_sample
from core.sfz import parse_sfz
from core.theory import midi_to_hz

HERE = Path(__file__).resolve().parent
CAL_PATH = HERE / "calibration.json"
SFZ = {"sus": "FHornSus.sfz", "stac": "FHornStac.sfz", "mute": "FHornMute.sfz"}
MIN_ROOT = {"sus": 43, "stac": 43, "mute": 46}
PREROLL = 0.003          # s kept before the measured onset
TARGET_LK = -20.0        # every zone is normalised to this K-weighted level (dB)
FLAT_START = 0.35        # s after onset where slow level flattening begins


def _frames_db(m: np.ndarray, w: int) -> np.ndarray:
    nf = len(m) // w
    return 10 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)


def zone_files() -> list[dict]:
    """Every (articulation, file) we use, with nominal root, layer index and count, round robin."""
    lib = library("vsco2ce")
    out = []
    for art, sfz in SFZ.items():
        regs = parse_sfz(lib / sfz)
        seen = set()
        for r in regs:
            if r.sample in seen or r.root < MIN_ROOT[art]:
                continue
            seen.add(r.sample)
            name = r.sample.name
            v = int(name.split("_v")[1].split("_")[0])
            rr = int(name.split("_rr")[1].split(".")[0]) if "_rr" in name else 1
            out.append({"art": art, "file": str(r.sample.relative_to(lib)).replace("\\", "/"),
                        "nominal": int(r.root), "v": v, "rr": rr})
    # layer counts per (art, root)
    for z in out:
        z["n_layers"] = max(q["v"] for q in out if q["art"] == z["art"] and q["nominal"] == z["nominal"])
    return sorted(out, key=lambda z: (z["art"], z["nominal"], z["v"], z["rr"]))


def measure_zone(z: dict) -> dict:
    x = load_sample(library("vsco2ce") / z["file"]).astype(np.float64)
    m = x.mean(axis=1)
    f_nom = midi_to_hz(z["nominal"])
    w2 = int(0.002 * SR)
    e2 = _frames_db(m, w2)
    pk = e2[: int(1.0 * SR) // w2].max()
    on = max(0.0, np.nonzero(e2 > pk - 30)[0][0] * w2 / SR - 0.002)
    L = len(m) / SR
    res = {"onset": round(on, 4), "length": round(L, 3)}
    k = _kweight(m)
    if z["art"] == "stac":
        t0, t1 = on + 0.03, min(L, on + 0.6)
        f = measure_f0(m, f_nom, t0=t0, t1=t1, search_cents=150)
        res["cents"] = round(f["cents"], 2)
        win = int(0.15 * SR)
        ms = np.convolve(k ** 2, np.ones(win) / win, mode="valid")
        res["lk_db"] = round(float(-0.691 + 10 * np.log10(ms.max() + 1e-20)), 2)
        res["steady"] = [round(on, 3), round(on + 0.2, 3)]
        seg = m[int((on + 0.03) * SR): int((on + 0.2) * SR)]

    else:
        w50 = int(0.05 * SR)
        e50 = _frames_db(m, w50)
        t50 = (np.arange(len(e50)) + 0.5) * 0.05
        sel = (t50 > on + 0.4) & (t50 < L - 0.3)
        med = float(np.median(e50[sel])) if sel.any() else float(e50.max())
        ok = np.nonzero((e50 > med - 6) & (t50 > on + 0.4))[0]
        s_end = float(t50[ok[-1]] - 0.2) if len(ok) else L - 0.5
        s_end = max(on + 0.8, min(s_end, L - 0.3))
        res["steady"] = [round(on + FLAT_START, 3), round(s_end, 3)]
        # tuning: median of a short-window f0 track
        cs = []
        t = on + 0.35
        while t + 0.2 <= min(s_end, on + 4.5):
            r = measure_f0(m[int(t * SR):int((t + 0.2) * SR)], f_nom, t0=0.0, t1=0.2, search_cents=150)
            cs.append(r["cents"] if r["method"] == "fundamental" else r["cents_harmonic"])
            t += 0.1
        cs = np.array([c for c in cs if np.isfinite(c)])
        # the tuning that matters is the average over the first ~2 s (typical note length; the samples
        # drift by a few cents later on): same window and estimator as the contract's pitch test
        whole = measure_f0(m, f_nom, t0=on + 0.12, t1=min(s_end, on + 2.0), search_cents=150)
        res["cents"] = round(whole["cents"], 2)
        res["cents_track_median"] = round(float(np.median(cs)), 2) if len(cs) else None
        # pitch curve over the whole held part (players continue in different stretches of the take, and
        # the takes drift by several cents): 0.2 s windows every 0.1 s, median-smoothed
        tc, cc = [], []
        t = on + 0.12
        while t + 0.2 <= L - 0.1:
            seg_ = m[int(t * SR):int((t + 0.2) * SR)]
            if np.sqrt(np.mean(seg_ ** 2)) < 10 ** (med / 20) * 0.1:   # faded out: stop
                break
            r = measure_f0(seg_, f_nom, t0=0.0, t1=0.2, search_cents=150)
            c = r["cents"] if r["method"] == "fundamental" else r["cents_harmonic"]
            if np.isfinite(c):
                tc.append(t + 0.1)
                cc.append(c)
            t += 0.1
        if len(cc) >= 3:
            from scipy.ndimage import median_filter
            cc = median_filter(np.array(cc), size=5, mode="nearest")
            cc = np.convolve(np.pad(cc, (1, 1), mode="edge"), np.ones(3) / 3, mode="valid")
            res["pitch_curve"] = [[round(a, 3), round(float(b), 2)] for a, b in zip(tc, cc)]
        res["cents_track_std"] = round(float(np.std(cs)), 2) if len(cs) else None
        a, b = int((on + 0.3) * SR), int(min(s_end, on + 2.3) * SR)
        res["lk_db"] = round(float(-0.691 + 10 * np.log10(np.mean(k[a:b] ** 2) + 1e-20)), 2)
        seg = m[int((on + 0.4) * SR): int(min(s_end, on + 2.4) * SR)]
    # harmonic spectrum (dB re strongest of the first 16) and harmonic centroid
    f0 = f_nom * 2 ** (res["cents"] / 1200)
    h = harmonics_db(seg, f0)
    res["harm_db"] = [round(v, 1) for v in h]
    p = 10 ** (h / 10)
    res["harm_centroid"] = round(float((np.arange(1, len(h) + 1) * p).sum() / p.sum()), 3)
    return res


def harmonics_db(seg: np.ndarray, f0: float, K: int = 16) -> np.ndarray:
    seg = seg - seg.mean()
    w = np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 4)))
    S = np.abs(np.fft.rfft(seg * w, nfft))
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    out = []
    for kk in range(1, K + 1):
        f = kk * f0
        if f > SR / 2 - 200:
            out.append(-120.0)
            continue
        i0, i1 = np.searchsorted(fr, f * 0.97), np.searchsorted(fr, f * 1.03)
        out.append(20 * np.log10(S[i0:i1].max() + 1e-12))
    out = np.array(out)
    return out - out.max()


# ------------------------------------------------------------------------------------------ zones at play time
LAYER_POS = {1: [0.35], 2: [0.3, 0.75], 3: [0.2, 0.52, 0.84], 4: [0.18, 0.42, 0.64, 0.84]}


@dataclass(eq=False)   # identity hash: zones are loaded once, cached by identity
class HZone:
    art: str
    file: str
    nominal: int
    v: int
    rr: int
    n_layers: int
    root: float              # sounding pitch after the tuning correction in prepared() (= nominal)
    layer: float             # dynamic position 0..1
    onset: float
    gain_db: float           # normalisation to TARGET_LK
    steady: tuple
    lk_db: float
    harm_centroid: float
    meta: dict = field(default_factory=dict)

    @property
    def path(self) -> Path:
        return library("vsco2ce") / self.file


@lru_cache(maxsize=1)
def load_zones() -> tuple:
    data = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    zs = []
    for d in data["zones"]:
        if d.get("exclude"):
            continue
        lay = LAYER_POS[d["n_layers"]][d["v"] - 1]
        zs.append(HZone(art=d["art"], file=d["file"], nominal=d["nominal"], v=d["v"], rr=d["rr"],
                        n_layers=d["n_layers"], root=float(d["nominal"]), layer=lay,
                        onset=d["onset"], gain_db=TARGET_LK - d["lk_db"], steady=tuple(d["steady"]),
                        lk_db=d["lk_db"], harm_centroid=d["harm_centroid"], meta=d))
    return tuple(zs)


def calibration_extra() -> dict:
    data = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    return data.get("extra", {})


@lru_cache(maxsize=256)
def prepared(z: HZone) -> tuple[np.ndarray, int, int, int]:
    """(audio float32 (n, 2) trimmed to PREROLL before the onset, flattened and normalised; loop_a, loop_b,
    loop_xf in samples; loop_a = loop_b = 0 when the zone must not loop)."""
    x = load_sample(z.path).astype(np.float64)
    s0 = max(0, int(round((z.onset - PREROLL) * SR)))
    x = x[s0:]
    t_on = z.onset - s0 / SR
    g = 10 ** (z.gain_db / 20)
    cents = float(z.meta.get("cents", 0.0))
    curve = z.meta.get("pitch_curve")
    if curve:
        # pitch flattening: read the take along its measured pitch curve so that every stretch of it sounds
        # exactly at the nominal key (the attack before the first point keeps the first value)
        from horns_dsp import var_resample
        pc = np.array(curve)
        tt = np.arange(len(x)) / SR + s0 / SR
        c = np.interp(tt, pc[:, 0], pc[:, 1])
        st = 2.0 ** (-c / 1200.0)
        pos = np.concatenate([[0.0], np.cumsum(st[:-1])])
        n_ok = int(np.searchsorted(pos, len(x) - 40))
        x = var_resample(x, pos[:n_ok], st[:n_ok])
    elif abs(cents) > 0.05:   # tuning correction once, so every zone sounds exactly at its nominal key
        from core.resample import resample
        x = resample(x.astype(np.float32), 2.0 ** (-cents / 1200.0)).astype(np.float64)
    # DC / rumble block (zero-phase, 20 Hz): quiet layers are normalised by up to +30 dB, which would
    # otherwise lift a residual offset of the recording above the contract's DC limit
    x = signal.sosfiltfilt(signal.butter(2, 20.0, "high", fs=SR, output="sos"), x, axis=0)
    if z.art == "stac":
        return (x * g).astype(np.float32), 0, 0, 0
    st0, st1 = z.steady[0] - s0 / SR, z.steady[1] - s0 / SR
    # slow level flattening after the attack (the player's unintended swells/decays, within +-6 dB)
    m = x.mean(axis=1)
    w = int(0.05 * SR)
    e = _frames_db(m, w)
    tf = (np.arange(len(e)) + 0.5) * 0.05
    sm = np.convolve(np.pad(e, (5, 5), mode="edge"), np.ones(11) / 11, mode="valid")
    sel = (tf >= st0) & (tf <= st1)
    ref = float(np.median(sm[sel])) if sel.any() else float(np.median(sm))
    gdb = np.clip(ref - sm, -6.0, 6.0)
    ramp = np.clip((tf - (t_on + FLAT_START - 0.1)) / 0.2, 0.0, 1.0)
    gdb = gdb * ramp
    # past the steady end, hold the gain (the tail is never reached thanks to the loop)
    if sel.any():
        last = np.nonzero(sel)[0][-1]
        gdb[last:] = gdb[last]
    gs = 10 ** (np.interp(np.arange(len(x)) / SR, tf, gdb) / 20)
    x = x * gs[:, None] * g
    # loop points: a after the attack, b near the steady end, b refined to the best-correlating period
    f0 = 440.0 * 2 ** ((z.root - 69) / 12)
    per = SR / f0
    xf = int(0.12 * SR)
    a = int((st0 + 0.25) * SR)
    b = int((st1 - 0.05) * SR)
    if b - a < int(0.9 * SR) or a < xf:
        return x.astype(np.float32), 0, 0, 0
    mm = x.mean(axis=1)
    ref_w = mm[a - xf // 2: a + xf // 2]
    best, bb = -2.0, b
    for k in range(-int(3 * per), int(3 * per) + 1):
        c = b + k
        seg = mm[c - xf // 2: c + xf // 2]
        if len(seg) != len(ref_w):
            continue
        r = float(np.dot(seg, ref_w) / (np.linalg.norm(seg) * np.linalg.norm(ref_w) + 1e-12))
        if r > best:
            best, bb = r, c
    return x.astype(np.float32), a, bb, xf


@lru_cache(maxsize=256)
def loop_quality(z: HZone) -> float:
    x, a, b, xf = prepared(z)
    if b <= a:
        return float("nan")
    mm = x.mean(axis=1).astype(np.float64)
    s1, s2 = mm[a - xf // 2: a + xf // 2], mm[b - xf // 2: b + xf // 2]
    return float(np.dot(s1, s2) / (np.linalg.norm(s1) * np.linalg.norm(s2) + 1e-12))


SPLICE_AT = 0.25      # s after the onset where a player may jump forward in the take
SPLICE_XF = 0.08


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


@lru_cache(maxsize=1024)
def spliced(z: HZone, jump: float) -> tuple[np.ndarray, int, int, int, float]:
    """The prepared zone with the part between SPLICE_AT and SPLICE_AT + jump cut out (a different player
    keeps the same attack but continues in another stretch of the sustained take, so four 'players' made from
    one recording do not share their micro-fluctuations and harmonic phases). The jump is refined by up to
    one period for the best waveform match and crossfaded (equal-gain if it matches well, else equal-power).
    Returns (x, loop_a, loop_b, loop_xf, loop_quality)."""
    x, a, b, xf = prepared(z)
    if jump <= 0 or b <= a:
        return x, a, b, xf, (loop_quality(z) if b > a else float("nan"))
    T = int((PREROLL + SPLICE_AT) * SR)
    xs = int(SPLICE_XF * SR)
    J = min(int(jump * SR), (b - a) - int(1.2 * SR))
    if J < int(0.2 * SR) or T + J + xs >= b:
        return x, a, b, xf, loop_quality(z)
    mm = x.mean(axis=1).astype(np.float64)
    per = int(SR / (440.0 * 2 ** ((z.root - 69) / 12)))
    ref = mm[T: T + xs]
    best, bj = -2.0, J
    for k in range(-per, per + 1):
        c = _corr(ref, mm[T + J + k: T + J + k + xs])
        if c > best:
            best, bj = c, J + k
    t = (np.arange(xs) + 0.5) / xs
    fin, fout = (t, 1 - t) if best > 0.8 else (np.sqrt(t), np.sqrt(1 - t))
    seam = x[T:T + xs].astype(np.float64) * fout[:, None] + x[T + bj:T + bj + xs].astype(np.float64) * fin[:, None]
    y = np.concatenate([x[:T].astype(np.float64), seam, x[T + bj + xs:].astype(np.float64)]).astype(np.float32)
    a2, b2 = max(a - bj, T + xs + xf), b - bj
    if b2 - a2 < int(0.9 * SR):
        return x, a, b, xf, loop_quality(z)
    yy = y.mean(axis=1).astype(np.float64)
    q = _corr(yy[a2 - xf // 2: a2 + xf // 2], yy[b2 - xf // 2: b2 + xf // 2])
    return y, a2, b2, xf, q


def extended(z: HZone, need: int, jump: float = 0.0) -> np.ndarray:
    """The (spliced) prepared zone, at least `need` samples long: loops [a, b) with an xf crossfade at each
    seam (equal-gain when the seam correlates well, equal-power otherwise). One-shots are zero-padded."""
    x, a, b, xf, q = spliced(z, round(float(jump), 3))
    if len(x) >= need:
        return x
    if b <= a:
        return np.concatenate([x, np.zeros((need - len(x), 2), dtype=np.float32)])
    t = (np.arange(xf) + 0.5) / xf
    if q > 0.8:
        fin, fout = t, 1 - t
    else:
        fin, fout = np.sqrt(t), np.sqrt(1 - t)
    fin, fout = fin[:, None], fout[:, None]
    body = x[a:b].astype(np.float64)        # one loop period, seam at its start
    pre = x[a - xf:a].astype(np.float64)
    first_seam = x[b - xf:b].astype(np.float64) * fout + pre * fin
    loop = np.concatenate([first_seam, body[: len(body) - xf]])  # from b-xf: fade into a, then a..b-xf
    # the loop unit (length b-a) starts at sample b-xf; repeat it
    out = [x[: b - xf].astype(np.float64)]
    n = b - xf
    while n < need:
        out.append(loop)
        n += len(loop)
    return np.concatenate(out)[:need].astype(np.float32)
