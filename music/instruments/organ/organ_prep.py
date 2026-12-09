"""Organ sample inventory, preparation (denoise, partial retuning, sub-sonic high-pass, tail fade) and analysis.

Inventory (VSCO 2 CE, Keys/Organ, CC0; the VCSL "Pipe Organ" folder holds the same 65 files byte for byte):
  soft   OrganQuiet.sfz       21 files  NT5_Man3Quiet_*   manual 3, quiet registration: a stopped flute 8'
  full   OrganLoud.sfz        21 files  Rode_Man3Open_*   manual 3, open registration: principal chorus + mixture
                                                          (+ a 16' rank from middle C up)
  pedal  OrganLoudPedal.sfz   11 files  Rode_Pedal_*      pedal plenum 16' + 8' + 4' (+ upper work)
Every file holds ~10.3 s of held pipe sound, the key release and ~1.5-2.5 s of the church's own decay.

prepared(zone, prep) -> (n, 2) float32 at 48 kHz, cached on disk (music/.cache/organ/) and in memory:
  * all sets: 2nd-order high-pass at 16 Hz (sub-sonic rumble; -0.25 dB at the 16' C1 fundamental 32.7 Hz) and a
    raised-cosine fade over the last 0.25 s of the file (every tail lands on digital silence).
  * soft set: a static harmonic comb (`comb_denoise`) once the pipe has spoken, and a zero-phase high-pass at
    0.6 f0 over the whole file (the onset too). The quiet set was recorded ~25 dB lower than the loud one and
    carries the room's/blower's broadband noise and rumble; without this, ten soft notes would stack ten copies.
"""
from __future__ import annotations

import hashlib
import os
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.dsp import raised_cosine  # noqa: E402
from core.paths import cache_dir, library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.sfz import parse_sfz  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

PREP_VERSION = "v6"
SETS = {"soft": "OrganQuiet.sfz", "full": "OrganLoud.sfz", "pedal": "OrganLoudPedal.sfz"}
# pedal files are mapped by the SFZ at 8' pitch (low C on key 36); this instrument names a pedal note by the pitch
# of its lowest rank, the 16' (low C = C1 = MIDI 24)
KEY_OFFSET = {"soft": 0, "full": 0, "pedal": -12}


@lru_cache(maxsize=None)
def inventory() -> list[dict]:
    """[{set, file (relative to the vsco2ce root), key (nominal sounding MIDI), path}, ...]"""
    root = library("vsco2ce")
    out = []
    for s, sfz in SETS.items():
        for r in parse_sfz(root / sfz):
            out.append({"set": s, "file": r.sample.relative_to(root).as_posix(), "key": int(r.root) + KEY_OFFSET[s],
                        "path": str(r.sample)})
    return out


# ------------------------------------------------------------------------------------------ envelopes
def env_db(x: np.ndarray, win: float = 0.02, hop: float = 0.005) -> tuple[np.ndarray, np.ndarray]:
    """(times of window starts, RMS dB) of the mono sum."""
    m = x.mean(axis=1).astype(np.float64) if x.ndim == 2 else x.astype(np.float64)
    w, h = int(win * SR), int(hop * SR)
    c = np.concatenate([[0.0], np.cumsum(m * m)])
    st = np.arange(0, len(m) - w, h)
    e = (c[st + w] - c[st]) / w
    return st / SR, 10 * np.log10(e + 1e-20)


def onset_time(x: np.ndarray, below_db: float = 35.0, above_lead_db: float = 12.0) -> float:
    """Energy start: first 2 ms window within `below_db` of the steady level (median 1..8 s) and at least
    `above_lead_db` over the file's lead-in noise (its first 10 ms; matters for the noisy quiet bass files)."""
    t, e = env_db(x, 0.002, 0.0005)
    ref = np.median(e[(t > 1.0) & (t < 8.0)])
    lead = float(np.mean(e[:16]))
    i = int(np.argmax(e > max(ref - below_db, lead + above_lead_db)))
    return float(t[i])


def release_point(x: np.ndarray) -> float:
    """Key release: the last 20 ms window (after 8.5 s) at or above (steady - 3 dB), steady = median 2..8 s, before
    the level falls below steady - 12 dB for good (never back above steady - 9). Use on clean (prepared) audio."""
    t, e = env_db(x, 0.02, 0.005)
    ref = np.median(e[(t > 2.0) & (t < 8.0)])
    late = np.nonzero((t > 8.5) & (e < ref - 12))[0]
    i12 = None
    for i in late:
        if np.all(e[i:] < ref - 9):
            i12 = i
            break
    if i12 is None:
        i12 = len(e) - 1
    j = i12
    while j > 0 and e[j] < ref - 3:
        j -= 1
    return float(t[j] + 0.02)


def tail_end(x: np.ndarray, rel: float, floor_below_db: float = 66.0) -> float:
    """Where the recorded release has done its work: the first time after the key release that the 50 ms level is
    `floor_below_db` under the held level, else the quietest point before anything rises again (a few files catch
    the start of the next recording at their very end). The engine fades the tail out over the 0.15 s before it."""
    t, e = env_db(x, 0.05, 0.01)
    ref = np.median(e[(t > 2.0) & (t < 8.0)])
    sel = np.nonzero((t > rel) & (t < len(x) / SR - 0.3))[0]
    below = sel[e[sel] < ref - floor_below_db]
    if len(below):
        return float(t[below[0]] + 0.05)
    i = sel[int(np.argmin(e[sel]))]
    return float(t[i] + 0.05)


# ------------------------------------------------------------------------------------------ denoise
def harmonic_mask(x: np.ndarray, f0: float, t0: float, t1: float, nfft: int, keep_snr_db: float = 9.0,
                  floor_db: float = -32.0) -> tuple[np.ndarray, dict]:
    """Static spectral mask (rfft bins of size nfft): Gaussian pass bands on the harmonics k*f0 that stand at least
    keep_snr_db above the local noise floor of the held sound [t0, t1]; floor_db elsewhere."""
    m = x.mean(axis=1).astype(np.float64)[int(t0 * SR): int(t1 * SR)]
    f, p = signal.welch(m, SR, nperseg=1 << 15)
    k_max = int(min(20000, SR / 2 - 100) // f0)
    kept = []
    for k in range(1, k_max + 1):
        fk = k * f0
        band = (f > fk - 0.5 * f0) & (f < fk + 0.5 * f0)
        near = np.abs(f - fk) < max(6.0, 0.012 * fk)
        if not near.any() or not (band & ~near).any():
            continue
        pk = p[near].max()
        nf = np.median(p[band & ~near])
        if 10 * np.log10(pk / (nf + 1e-30)) >= keep_snr_db:
            kept.append(k)
    ff = np.fft.rfftfreq(nfft, 1 / SR)
    h = np.zeros_like(ff)
    for k in kept:
        fk = k * f0
        sig = 1.6 + 0.0025 * fk                     # Hz: wide enough for the pipe's small wind wobble
        sel = np.abs(ff - fk) < 5 * sig
        h[sel] = np.maximum(h[sel], np.exp(-0.5 * ((ff[sel] - fk) / sig) ** 2))
    fl = 10 ** (floor_db / 20)
    h = fl + (1 - fl) * h
    return h, {"kept": kept, "n_kept": len(kept)}


def comb_denoise(x: np.ndarray, f0: float, onset: float, start_after: float = 0.22,
                 xfade: float = 0.20) -> tuple[np.ndarray, dict]:
    """Zero-phase static harmonic comb (whole-file FFT), applied once the pipe has spoken: the raw signal is kept
    for the first `start_after` s after the onset (the chiff and the speech transient stay untouched), then a
    `xfade` s raised-cosine crossfade into the combed signal, which covers the rest of the held sound and the
    room's decay (itself harmonic). The mask is measured on 1.0..9.4 s (every file holds its key past 9.9 s)."""
    n = len(x)
    nfft = 1 << int(np.ceil(np.log2(n + int(0.6 * SR))))
    h, info = harmonic_mask(x, f0, max(1.0, onset + 0.8), 9.4, nfft)
    y = np.fft.irfft(np.fft.rfft(x.astype(np.float64), nfft, axis=0) * h[:, None], nfft, axis=0)[:n]
    a = int((onset + start_after) * SR)
    b = a + int(xfade * SR)
    c = np.zeros(n)
    c[a:b] = raised_cosine(b - a, True)
    c[b:] = 1.0
    out = x * (1 - c[:, None]) + y * c[:, None]
    return out, info


# ------------------------------------------------------------------------------------------ tuning of the ranks
def partial_table(x: np.ndarray, fb: float, t0: float, t1: float, kmax: int = 16, fmax: float = 6000.0) -> list:
    """[[k, cents vs k*fb, level dB re the strongest], ...] for partials k*fb (peak within +-60 cents, Hann
    window, 8x zero padding, parabolic interpolation) of the held sound [t0, t1]."""
    m = x.mean(axis=1).astype(np.float64)[int(t0 * SR): int(t1 * SR)]
    m = m * np.hanning(len(m))
    n = 1 << int(np.ceil(np.log2(len(m) * 8)))
    lg = 20 * np.log10(np.abs(np.fft.rfft(m, n)) + 1e-20)
    out = []
    for k in range(1, kmax + 1):
        fk = k * fb
        if fk > fmax:
            break
        i0 = int(np.floor(fk * 2 ** (-60 / 1200) * n / SR))
        i1 = int(np.ceil(fk * 2 ** (60 / 1200) * n / SR))
        j = i0 + int(np.argmax(lg[i0:i1]))
        a, b, c = lg[j - 1], lg[j], lg[j + 1]
        den = a - 2 * b + c
        p = 0.5 * (a - c) / den if den != 0 else 0.0
        out.append([k, float(1200 * np.log2((j + p) * SR / n / fk)), float(b)])
    mx = max(o[2] for o in out)
    return [[k, round(c, 2), round(lv - mx, 2)] for k, c, lv in out]


def rank_tuning(x: np.ndarray, f_key: float, t0: float, t1: float, has_sub: bool) -> dict:
    """Tuning of all the ranks that sound: amplitude-weighted mean of the partial deviations (partials within
    24 dB of the strongest), measured against the nominal key. `has_sub`: a 16' rank sounds under the 8' (the loud
    manual from middle C up): partials are then counted on f_key/2."""
    fb = f_key / 2 if has_sub else f_key
    tab = partial_table(x, fb, t0, t1)
    w = np.array([10 ** (lv / 20) if lv > -24 else 0.0 for _, _, lv in tab])
    c = np.array([cc for _, cc, _ in tab])
    cw = float((w * c).sum() / w.sum())
    k1 = tab[0]
    return {"cents_weighted": round(cw, 2), "cents_lowest": k1[1], "lowest_rel_db": k1[2], "base_hz": fb,
            "partials": tab}


def sub_octave_level(x: np.ndarray, f_key: float, t0: float = 1.0, t1: float = 9.0) -> float:
    """Level (dB re the strongest of the partials of f_key/2 up to 6 kHz) of the component an octave below."""
    tab = partial_table(x, f_key / 2, t0, t1, kmax=16)
    return float(tab[0][2])


# ------------------------------------------------------------------------------------------ prepared samples
def _hp(x: np.ndarray) -> np.ndarray:
    sos = signal.butter(2, 16.0, "high", fs=SR, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def _fade_end(x: np.ndarray, sec: float = 0.25) -> np.ndarray:
    k = int(sec * SR)
    x = x.copy()
    x[-k:] *= raised_cosine(k, False)[:, None]
    return x


def prepare_raw(z: dict, prep: dict) -> tuple[np.ndarray, dict]:
    """Prepared sample (float32 (n, 2)) and info. prep: {"f0_hz": measured fundamental (soft-set comb)}."""
    x = load_sample(Path(z["path"])).astype(np.float64)
    x = _hp(x)
    info = {}
    if z["set"] == "soft":
        on = onset_time(x)
        f0 = prep.get("f0_hz") or midi_to_hz(z["key"])
        x, info = comb_denoise(x, f0, on)
        # under the fundamental of a soft pipe there is only the room's rumble; the comb starts after the speech,
        # so the onset still carries it: a zero-phase 4th-order high-pass at 0.6 f0 removes it there too
        # (-0.1 dB at f0; the chiff lives far above)
        sos = signal.butter(4, 0.6 * f0, "high", fs=SR, output="sos")
        x = signal.sosfiltfilt(sos, x, axis=0)
    x = _fade_end(x)
    return np.ascontiguousarray(x, dtype=np.float32), info


def _prep_tag(z: dict, prep: dict) -> str:
    return f"{prep.get('f0_hz', 0):.3f}" if z["set"] == "soft" else "-"


_TAGS: dict = {}


@lru_cache(maxsize=128)
def _prepared_cached(file: str, tag: str) -> np.ndarray:
    z = next(q for q in inventory() if q["file"] == file)
    prep = _TAGS[(file, tag)]
    h = hashlib.sha1(f"{file}|{tag}|{PREP_VERSION}|{SR}".encode()).hexdigest()[:20]
    cp = cache_dir("organ") / f"{z['set']}_{z['key']}_{h}.npy"
    if cp.exists():
        try:
            a = np.load(cp)
            a.flags.writeable = False
            return a
        except Exception:
            pass
    a, _ = prepare_raw(z, prep)
    tmp = cp.with_suffix(f".{os.getpid()}.tmp.npy")
    np.save(tmp, a)
    try:
        os.replace(tmp, cp)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
    a.flags.writeable = False
    return a


def prepared(z: dict, prep: dict) -> np.ndarray:
    """Disk- and memory-cached prepare_raw, keyed by file and the preparation parameters. Read-only array."""
    tag = _prep_tag(z, prep)
    _TAGS[(z["file"], tag)] = dict(prep)
    return _prepared_cached(z["file"], tag)


# ------------------------------------------------------------------------------------------ correlation search
def best_match(template: np.ndarray, x: np.ndarray, lo: int, hi: int) -> tuple[int, float]:
    """Index i in [lo, hi] maximising the normalised correlation of x[i - len(t): i] with template (mono arrays):
    the END of the matching window is returned. Returns (i, rho)."""
    t = template.astype(np.float64)
    L = len(t)
    a0 = max(0, lo - L)
    seg = x[a0:hi].astype(np.float64)
    if len(seg) < L + 1:
        return hi, 0.0
    corr = signal.fftconvolve(seg, t[::-1], mode="valid")          # corr[j] = sum seg[j:j+L] * t
    c = np.concatenate([[0.0], np.cumsum(seg * seg)])
    en = c[L:] - c[:-L]
    rho = corr / np.sqrt(en * float(t @ t) + 1e-30)
    ends = a0 + np.arange(len(rho)) + L
    ok = (ends >= lo) & (ends <= hi)
    rho = np.where(ok, rho, -2)
    j = int(np.argmax(rho))
    return int(ends[j]), float(rho[j])


def find_loop(x: np.ndarray, onset: float, rel: float, xfade: float = 0.25) -> dict:
    """Loop [ls, le) for sustain extension. The crossfade blends x[le - X: le] into x[ls - X: ls]; both windows
    should be the same wave (phase and level). ls is tried at nine points 1.6..3.2 s after the onset, le is
    searched in [rel - 1.6, rel - 0.5]; the pair with the best correlation (minus 0.05 per dB of level mismatch)
    over the crossfade window wins."""
    m = x.mean(axis=1).astype(np.float64)
    X = int(xfade * SR)
    best = None
    le_lo, le_hi = int((rel - 1.6) * SR), int((rel - 0.5) * SR)
    for ls_t in np.linspace(onset + 1.6, onset + 3.2, 9):
        ls = int(ls_t * SR)
        tmpl = m[ls - X: ls]
        le, rho = best_match(tmpl, m, le_lo, le_hi)
        l1 = 10 * np.log10(np.mean(m[ls - X: ls] ** 2) + 1e-20)
        l2 = 10 * np.log10(np.mean(m[le - X: le] ** 2) + 1e-20)
        score = rho - 0.05 * abs(l1 - l2)
        if best is None or score > best["score"]:
            best = {"ls": ls / SR, "le": le / SR, "rho": round(rho, 4), "level_diff_db": round(l2 - l1, 2),
                    "score": score, "xfade": xfade}
    best.pop("score")
    return best
