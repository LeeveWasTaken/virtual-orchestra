"""The recordings behind the reeds folder and what is measured on each of them.

    inventory("accordion" | "harmonica" | "bagpipe")   every usable source file with its nominal sounding key
    measure_take(t)                                      onset, steady part, pitch, loop, level, partials, release

Sources (README.md has the tables):
  accordion   TinySOL (Ircam, CC BY 4.0) Keyboards/Accordion/ordinario: 689 single notes E1..C#8 at pp, mf, ff
              and up to five alternative takes per note (other reeds of the same pitch). The FreePats button
              accordion (CC0) is measured for its musette tuning (reeds_calibrate.py), not played.
  harmonica   VCSL (CC0) Aerophones/Free Aerophones: Hohner Super 64 (chromatic) and Special 20 in C and in F
              (diatonic). Every file sounds one octave above its name.
  bagpipe     FreePats Bagpipe (CC0): chanter F4..G5 (two takes on most notes), drones G2 and G3.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

from core import SR
from core.analysis import measure_f0, pitch_track_yin
from core.paths import library
from core.samples import load_sample
from core.theory import midi_to_hz, name_to_midi

import reeds_dsp as D

NOTE_RE = re.compile(r"([A-G]#?)(-?\d)")


@dataclass(frozen=True)
class Take:
    id: str            # stable id used in calibration.json
    inst: str          # accordion | harmonica | bagpipe
    lib: str           # library key
    rel: str           # path inside the library (posix)
    key: int           # nominal SOUNDING key (MIDI)
    group: str         # accordion: "mf/alt1"; harmonica: "super64/normal"; bagpipe: "chanter" | "drone"
    rr: int = 0        # take number within the key (bagpipe chanter 0/1)

    @property
    def path(self) -> Path:
        return library(self.lib) / self.rel


def _lib_root(lib: str) -> Path:
    root = library(lib)
    if lib.startswith("freepats"):          # the archive unpacks into one versioned folder
        subs = [d for d in root.iterdir() if d.is_dir()]
        if len(subs) == 1:
            return subs[0]
    return root


@lru_cache(maxsize=None)
def inventory(inst: str) -> tuple[Take, ...]:
    out: list[Take] = []
    if inst == "accordion":
        base = library("tinysol") / "Keyboards" / "Accordion" / "ordinario"
        for p in sorted(base.glob("Acc-ord-*.wav")):
            parts = p.stem.split("-")                       # Acc-ord-C#5-mf-alt2-N
            key = name_to_midi(parts[2])
            grp = f"{parts[3]}/{'n' if parts[4] == 'N' else parts[4]}"
            out.append(Take(id=p.stem, inst=inst, lib="tinysol", rel=p.relative_to(library("tinysol")).as_posix(),
                            key=key, group=grp))
    elif inst == "harmonica":
        base = library("vcsl") / "Aerophones" / "Free Aerophones"
        for folder, model in (("Harmonica-Hohner-Super64", "super64"), ("Harmonica-Hohner-Special20-C", "special20c"),
                              ("Harmonica-Hohner-Special20-F", "special20f")):
            for p in sorted((base / folder / "Sustains").rglob("*.wav")):
                st = p.stem.replace(" ", "")
                n, o = NOTE_RE.findall(st)[-1]
                key = name_to_midi(n + o) + 12              # VCSL names these one octave low (measured)
                rr = int(st[-1]) - 1 if "_rr" in st else 0
                out.append(Take(id=f"{model}/{p.parent.name.lower()}/{n}{int(o) + 1}" + (f"/rr{rr + 1}" if "_rr" in st else ""),
                                inst=inst, lib="vcsl", rel=p.relative_to(library("vcsl")).as_posix(), key=key,
                                group=f"{model}/{p.parent.name.lower()}", rr=rr))
    elif inst == "bagpipe":
        root = _lib_root("freepats_bagpipe")
        for p in sorted((root / "samples").glob("*.flac")):
            rel = p.relative_to(library("freepats_bagpipe")).as_posix()
            if p.stem.startswith("drone"):
                n, o = NOTE_RE.findall(p.stem)[-1]
                out.append(Take(id=p.stem, inst=inst, lib="freepats_bagpipe", rel=rel, key=name_to_midi(n + o),
                                group="drone"))
            else:
                n, o = NOTE_RE.findall(p.stem)[0]
                out.append(Take(id=p.stem, inst=inst, lib="freepats_bagpipe", rel=rel, key=name_to_midi(n + o),
                                group="chanter", rr=int(p.stem[-1]) - 1))
    else:
        raise KeyError(inst)
    return tuple(out)


def hohner_files() -> list[tuple[Path, int]]:
    """The FreePats button accordion's 17 held notes with their sounding key (its names are an octave high)."""
    root = _lib_root("freepats_accordion")
    out = []
    for p in sorted(root.glob("Button Accordion HN *.flac")):
        n, o = NOTE_RE.findall(p.stem)[-1]
        out.append((p, name_to_midi(n + o) - 12))
    return out


# --------------------------------------------------------------------------------------------- measurement
def audio(t: Take | Path) -> np.ndarray:
    return load_sample(t.path if isinstance(t, Take) else t)


def steady_part(m: np.ndarray, cut_ends: bool = False) -> dict:
    """Onset, the time the tone is fully there, and the end of the held part (before the player stops), s."""
    t, e = D.env_db(m, 0.03, 0.005)
    n = len(e)
    plateau = float(np.median(np.sort(e)[int(0.55 * n): int(0.95 * n)]))      # level of the loud 40 % of the file
    above = np.nonzero(e > plateau - 30.0)[0]
    onset = float(t[above[0]])
    near = np.nonzero(e > plateau - 3.0)[0]
    full = float(t[near[0]])
    # end of the held part: the last time the level is within 3 dB of the plateau, minus a guard
    held_end = float(t[near[-1]]) + 0.03
    if cut_ends:                              # recordings cut while sounding (FreePats): the file end is the end
        held_end = len(m) / SR
    return {"onset": onset, "full": full, "held_end": held_end, "plateau_db": plateau, "seconds": len(m) / SR}


def harmonics(m: np.ndarray, f0: float, t0: float, t1: float, kmax: int = 40, fmax: float = 16000.0) -> list:
    """Level (dB re the strongest) of partials 1..kmax of f0 on [t0, t1]."""
    seg = m[int(t0 * SR): int(t1 * SR)].astype(np.float64)
    if len(seg) < 4096:
        seg = m.astype(np.float64)
    nf = 1 << int(np.ceil(np.log2(len(seg) * 2)))
    sp = 20 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nf)) + 1e-12)
    fr = np.fft.rfftfreq(nf, 1 / SR)
    hs = []
    for k in range(1, kmax + 1):
        if f0 * k > min(fmax, SR / 2 - 600):
            break
        i0, i1 = np.searchsorted(fr, f0 * k * 0.975), np.searchsorted(fr, f0 * k * 1.025)
        hs.append(float(sp[i0:max(i1, i0 + 1)].max()))
    hs = np.array(hs)
    return [round(float(v), 2) for v in hs - hs.max()]


def between_partials(m: np.ndarray, f0: float, t0: float, t1: float) -> tuple[float, float]:
    """What is NOT the tone, in dB relative to the whole (60 Hz .. 16 kHz) on [t0, t1]: (everything between the
    partials k * f0, the part of it above 4 kHz). Air noise, the recording's hiss, a second reed sounding along."""
    seg = m[int(t0 * SR): int(t1 * SR)].astype(np.float64)
    if len(seg) < 4096:
        return 0.0, 0.0
    seg = (seg - seg.mean()) * np.hanning(len(seg))
    n = 1 << int(np.ceil(np.log2(len(seg) * 2)))
    pw = np.abs(np.fft.rfft(seg, n)) ** 2
    f = np.fft.rfftfreq(n, 1 / SR)
    k = np.round(f / f0)
    near = (np.abs(f - k * f0) <= np.maximum(12.0, 0.006 * f)) & (k >= 1)     # +-10 cents: a wandering partial is tone
    sel = (f > 60) & (f < 16000)
    tot = pw[sel].sum() + 1e-30
    return (float(10 * np.log10(pw[sel & ~near].sum() / tot + 1e-30)),
            float(10 * np.log10(pw[sel & ~near & (f > 4000)].sum() / tot + 1e-30)))


def whistles(m: np.ndarray, f0: float, t0: float, t1: float, over_db: float = -30.0) -> list:
    """Steady peaks that are not partials of the tone (more than 6 % of f0 away from every k * f0) and stronger
    than `over_db` against the strongest partial: [[Hz, dB], ...]. A reed whistling along, a valve."""
    seg = m[int(t0 * SR): int(t1 * SR)].astype(np.float64)
    if len(seg) < 8192:
        return []
    nf = 1 << 18
    sp = 20 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nf)) + 1e-12)
    fr = np.fft.rfftfreq(nf, 1 / SR)
    top = float(sp.max())
    pk, _ = signal.find_peaks(sp, height=top + over_db, distance=int(40 * nf / SR))
    return [[round(float(fr[p]), 1), round(float(sp[p] - top), 1)] for p in pk
            if 1000.0 < fr[p] < 0.47 * SR and abs(fr[p] / f0 - round(fr[p] / f0)) > 0.06]


def band_env(hl: list, f0: float, edges: np.ndarray) -> np.ndarray:
    """Partial levels -> power per fixed frequency band (dB, relative to the total; nan where no partial falls)."""
    p = 10 ** (np.asarray(hl, dtype=float) / 10.0)
    f = f0 * np.arange(1, len(p) + 1)
    tot = p.sum()
    out = np.full(len(edges) - 1, np.nan)
    for i in range(len(edges) - 1):
        sel = (f >= edges[i]) & (f < edges[i + 1])
        if sel.any():
            out[i] = 10 * np.log10(p[sel].sum() / tot + 1e-12)
    return out


def release_time(m: np.ndarray, held_end: float) -> float | None:
    """Seconds the recording takes to fall from 6 dB to 36 dB under its plateau after the held part (x2 = T60)."""
    t, e = D.env_db(m, 0.02, 0.002)
    ref = float(np.median(e[(t > max(0.0, held_end - 0.5)) & (t < held_end)])) if held_end > 0.1 else float(e.max())
    after = t >= held_end - 0.05
    ta, ea = t[after], e[after]
    a = np.nonzero(ea < ref - 6.0)[0]
    b = np.nonzero(ea < ref - 36.0)[0]
    if not len(a) or not len(b):
        return None
    return float(ta[b[0]] - ta[a[0]])


def slow_pitch_curve(m: np.ndarray, f_est: float, t0: float, t1: float, strength: float, sigma: float = 0.12,
                     hop: float = 0.01) -> list | None:
    """The slow part of a held note's pitch (YIN track, Gaussian-smoothed over `sigma` s), as cents around its
    median on [t0, t1], scaled by `strength`: what D.depitch removes. [[t, cents], ...] every 50 ms, or None when
    the track is not usable (dropped frames, an unsteady reading)."""
    from scipy.ndimage import gaussian_filter1d
    fs, ap = pitch_track_yin(m, f_est, t0, t1, search_cents=150.0, hop=hop)
    tau_hi = int(np.ceil(SR / (f_est * 2 ** (-150.0 / 1200)))) + 1
    W = max(2 * tau_hi, int(0.025 * SR))
    n_exp = len(np.arange(int(t0 * SR), max(int(t0 * SR) + 1, int(t1 * SR) - W - tau_hi), int(hop * SR)))
    if len(fs) < 20 or len(fs) != n_exp:
        return None
    c = 1200 * np.log2(fs / f_est)
    c = c - np.median(c[len(c) // 4:])
    if np.percentile(np.abs(c), 95) > 60.0:
        return None
    c = signal.medfilt(c, 5)
    c = gaussian_filter1d(c, sigma / hop, mode="nearest") * strength
    tc = t0 + np.arange(len(c)) * hop + 0.5 * W / SR
    grid = np.arange(tc[0], tc[-1], 0.05)
    return [[round(float(a), 3), round(float(b), 2)] for a, b in zip(grid, np.interp(grid, tc, c))]


def measure_take(t: Take, loop_min: float = 0.8, xfade: float = 0.12, cut_ends: bool | None = None,
                 pitch_flatten: float = 0.0, tries: int = 12) -> dict:
    """Everything the player needs to know about one recording (times in seconds of the 48 kHz take).
    pitch_flatten > 0: the slow pitch curve is measured and removed FIRST (that share of it); every time below
    then refers to the flattened take, which the player rebuilds from the stored curve."""
    x = audio(t)
    m = x.mean(axis=1).astype(np.float64)
    cut = (t.inst == "bagpipe") if cut_ends is None else cut_ends
    f_key = midi_to_hz(t.key)
    pcurve = None
    if pitch_flatten > 0:
        sp0 = steady_part(m, cut_ends=cut)
        a0, b0 = sp0["onset"] + 0.02, sp0["held_end"] - (0.0 if cut else 0.05)
        c0 = measure_f0(x, f_key, t0=sp0["full"] + 0.1, t1=b0 - 0.1)
        pcurve = slow_pitch_curve(m, f_key * 2 ** (c0["cents"] / 1200), a0, b0, pitch_flatten)
        if pcurve:
            m = D.depitch(m, pcurve).astype(np.float64)
            x = np.stack([m, m], axis=1)
    sp = steady_part(m, cut_ends=cut)
    # the steady part proper: after the tone is fully there, before the player lets go
    a = sp["full"] + 0.10
    b = sp["held_end"] - (0.02 if cut else 0.12)
    if b - a < 0.6:
        a = sp["full"] + 0.03
    mf = measure_f0(x, f_key, t0=a, t1=b)
    cents = mf["cents"] if mf["method"] == "fundamental" else mf["cents_harmonic"]
    span = b - a
    lmin = min(loop_min, max(0.25, 0.45 * span))
    xf = min(xfade, 0.25 * span)
    loop = D.find_loop(m, a, b, xf, lmin, tries=tries)
    # level of the steady part (plain RMS; the played level is calibrated in closed loop later)
    seg = m[int(a * SR): int(b * SR)]
    rms = float(10 * np.log10(np.mean(seg ** 2) + 1e-20))
    te, ee = D.env_db(m, 0.05, 0.01)
    sel = (te >= a) & (te <= b)
    hl = harmonics(m, f_key * 2 ** (cents / 1200), a, b)
    nz, hiss = between_partials(m, f_key * 2 ** (cents / 1200), a, b)
    wh = whistles(m, f_key * 2 ** (cents / 1200), a, b)
    t2, e2 = D.env_db(m, 0.02, 0.002)
    i10 = np.nonzero((t2 >= sp["onset"]) & (e2 > float(np.median(e2[(t2 >= a) & (t2 <= b)])) - 10.0))[0]
    speak10 = float(t2[i10[0]] + 0.01 - sp["onset"]) if len(i10) else 0.0
    out = {"key": t.key, "group": t.group, "rr": t.rr, "rel": t.rel, "lib": t.lib,
           "onset": round(sp["onset"], 4), "full": round(sp["full"], 4), "held_end": round(sp["held_end"], 4),
           "seconds": round(sp["seconds"], 3), "cents": round(float(cents), 2), "pitch_method": mf["method"],
           "loop": loop, "rms_db": round(rms, 2),
           "level_p2p_db": round(float(np.percentile(ee[sel], 97) - np.percentile(ee[sel], 3)), 2) if sel.sum() > 5 else 0.0,
           "harm_db": hl, "noise_db": round(nz, 1), "hiss_db": round(hiss, 1), "speak10": round(max(speak10, 0.0), 3)}
    if wh:
        out["whistles"] = wh
    if pcurve:
        out["pcurve"] = pcurve
        out["pcurve_range_cents"] = round(float(np.ptp([p[1] for p in pcurve])), 1)
    if not cut:
        rt = release_time(m, sp["held_end"])
        out["release_30db_s"] = None if rt is None else round(rt, 3)
    # noise floor before the onset (where the file has a lead-in)
    if sp["onset"] > 0.06:
        pre = m[: int((sp["onset"] - 0.03) * SR)]
        out["pre_db"] = round(float(10 * np.log10(np.mean(pre ** 2) + 1e-20)), 1)
    return out


def two_reeds(m: np.ndarray, f_key: float, t0: float, t1: float) -> tuple[float, float, float] | None:
    """The two strongest peaks near the fundamental of a musette pair: (cents low, cents high, level of the
    weaker re the stronger dB). None if there is only one."""
    seg = m[int(t0 * SR): int(t1 * SR)].astype(np.float64)
    nf = 1 << 21
    sp = 20 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nf)) + 1e-12)
    fr = np.fft.rfftfreq(nf, 1 / SR)
    i0, i1 = np.searchsorted(fr, f_key * 2 ** (-60 / 1200)), np.searchsorted(fr, f_key * 2 ** (60 / 1200))
    s = sp[i0:i1]
    pk, _ = signal.find_peaks(s, height=s.max() - 12.0, distance=max(1, int(0.7 * nf / len(seg))))
    if len(pk) < 2:
        return None
    top = sorted(pk, key=lambda p: -s[p])[:2]
    c = sorted(float(1200 * np.log2(fr[i0 + p] / f_key)) for p in top)
    lv = sorted(float(s[p]) for p in top)
    return c[0], c[1], lv[0] - lv[1]
