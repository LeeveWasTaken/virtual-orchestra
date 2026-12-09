"""Solo strings: every recording prepared for playback ("conditioned"), cached on disk.

A take is a dict from calibration.json (lib, file, key, ...). Three kinds:

  sustain   a held note (bigcat `sus`, TinySOL `ordinario`): rumble filter, then its whole pitch movement is
            measured and read out (devibrato): vibrato, drift and mistuning become a steady tone exactly on its key.
            TinySOL was played with vibrato, so each harmonic's level also swings at the vibrato rate; that is
            levelled per harmonic (harmonic_flatten). Then the slow level drift is flattened. What is left is a
            straight tone the engine's own vibrato works on. `comb`: a take with a wolf note has what lies
            between its harmonics turned down (harmonic_comb).
  stroke    the cello's short strokes (bigcat `staccato`): rumble filter only; tuning is one number per take.
  pizz      plucks (bigcat `pizzcato`); `shift` 12 plays them an octave up through an EQ (the viola's derived
            pizzicato, see solo_strings_calib.pizz_formant).

Every bowed take also gets a "speak" point and a boost curve (speak): where the tone has formed and how to bring
it up to level within a few tens of milliseconds, for short notes.

The cache (`music/.cache/solo_strings/`) is keyed by the source of every function that shapes the audio, by the
take's own numbers and by the size of its file: change the code and the entries are rebuilt.
"""
from __future__ import annotations

import hashlib
import inspect
import os
import zlib
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

import numpy as np

from core import SR
from core.paths import cache_dir, library
from core.samples import load_sample
import solo_strings_dsp as D

LIB_SUB = {"bigcat_cello": ("Karoryfer_Bigcat_cello", "Samples"), "tinysol": ("Strings",)}
PRE = 0.002                # s of pre-roll kept before the measured onset
DROP_DB = 13.0             # a short note starts where the build-up is this far under the tone
RISE = {"p": 0.060, "pp": 0.060, "mp": 0.045, "mf": 0.038, "f": 0.030, "ff": 0.030}   # s to the tone, short notes
MAX_BOOST = 10.0           # dB, on tonal material
MAX_BOOST_NOISY = 3.0      # dB where the onset is still bow noise (aperiodicity above 0.6)


def src_path(take: dict) -> Path:
    return library(take["lib"]).joinpath(*LIB_SUB[take["lib"]], *take["file"].split("/"))


def _raw(take: dict) -> np.ndarray:
    return np.array(load_sample(src_path(take))[:, 0], dtype=np.float64)


# ------------------------------------------------------------------------------------------ the three kinds
def speak(x: np.ndarray, f0: float, ref_db: float, layer: str, t_from: float = 0.0) -> tuple[float, np.ndarray]:
    """Where a short note starts reading and how its attack is lifted: (t_s seconds, boost curve (k, 2) of
    [seconds from t_s, dB]). The envelope (window of 2.5 periods, 10..40 ms) is compared with a target that rises
    from DROP_DB under the tone to 1 dB under it within RISE[layer]; the difference, at most MAX_BOOST (and
    MAX_BOOST_NOISY while the take is still aperiodic), is the boost. It ends where the take arrives by itself."""
    win = float(np.clip(2.5 / f0, 0.010, 0.040))
    seg = x[int(t_from * SR): int((t_from + 1.2) * SR)]
    t, e = D.env_db(seg, win, 0.0025)
    t = t + t_from
    above = np.nonzero(e >= ref_db - DROP_DB)[0]
    i_s = int(above[0]) if len(above) else 0
    t_s = max(t_from, float(t[i_s]) - win / 2)
    rise = RISE.get(layer, 0.04)
    u = (t - t_s) / rise
    target = ref_db - 1.0 - (DROP_DB - 1.0) * (1.0 - D.smoothstep(u))
    arrived = np.nonzero((e >= ref_db - 1.5) & (t > t_s))[0]
    t_arr = float(t[arrived[0]]) if len(arrived) else float(t[-1])
    ts, fs, ap, en = D.yin_track(x, f0, max(0.0, t_s - 0.01), min(len(x) / SR - 0.05, t_arr + 0.1), 150.0, 0.005)
    apc = np.interp(t, ts, ap) if len(ts) > 1 else np.zeros_like(t)
    cap = np.where(apc > 0.6, MAX_BOOST_NOISY, np.where(apc < 0.25, MAX_BOOST, MAX_BOOST_NOISY +
                   (MAX_BOOST - MAX_BOOST_NOISY) * (0.6 - apc) / 0.35))
    g = np.clip(target - e, 0.0, cap)
    g = np.where((t < t_s) | (t > t_arr), 0.0, g)
    g = D.hann_smooth(g, 9)
    sel = (t >= t_s) & (t <= t_arr + 0.05)
    step = max(1, int(np.ceil(sel.sum() / 16)))                # at most 16 points
    pts = np.stack([t[sel][::step] - t_s, g[sel][::step]], axis=1)
    if len(pts) == 0 or pts[-1, 1] > 0.05:
        pts = np.concatenate([pts.reshape(-1, 2), [[(pts[-1, 0] if len(pts) else 0.0) + 0.03, 0.0]]])
    return float(t_s), np.round(pts, 3)


def cond_sustain(take: dict) -> tuple[np.ndarray, dict]:
    x = _raw(take)
    key = take["key"]
    f0 = D.hz(key)
    a = max(0, int((take["onset"] - PRE) * SR))
    x = x[a:]
    on = take["onset"] - a / SR                       # the onset in the cut file
    end = take["end"] - a / SR                        # the note stops here (bow stop, or the file's cut)
    x = D.highpass_zero(x, 0.55 * D.hz(key - 1.5))
    ts, c, good = D.pitch_curve(x, f0, on + 0.02, len(x) / SR - 0.03)
    raw_cents = float(np.mean(c[(ts > on + 0.3) & (ts < end - 0.1)])) if len(ts) > 8 else 0.0
    y, out_at = D.devibrato(x, ts, c)

    def moved(t: float) -> float:                     # a time mark of the cut file, in the steadied take
        return float(np.interp(t * SR, np.arange(len(out_at)) * 48.0, out_at)) / SR
    on2, end2 = moved(on), moved(end)
    entry = on2 + float(np.clip(take["attack"] + 0.12, 0.20, 0.90))
    sus_end = end2 - (0.12 if take["lib"] == "tinysol" else 0.04)
    if take.get("comb"):
        y = D.harmonic_comb(y, f0, float(take["comb"]))
    if take.get("hflat"):
        y = D.harmonic_flatten(y, f0, entry - 0.05, sus_end)
    y = D.level_flatten(y, entry, sus_end)
    k = min(len(y), 48)
    y[:k] *= np.linspace(0, 1, k)
    steady = y[int((entry + 0.1) * SR): int(min(sus_end, entry + 2.6) * SR)]
    level = D.lufs_like(steady)
    h = D.harmonic_levels(steady[: int(1.5 * SR)], f0)
    tc, e = D.env_db(steady, float(np.clip(2.5 / f0, 0.01, 0.04)), 0.005)
    ref_db = float(np.median(e))
    t_s, boost = speak(y, f0, ref_db, take["layer"], on2)
    ts2, c2, _ = D.pitch_curve(y, f0, entry, sus_end)
    meta = {"n": len(y), "entry": round(entry, 4), "sus_end": round(sus_end, 4), "level": round(level, 2),
            "ref_db": round(ref_db, 2), "t_s": round(t_s, 4), "boost": boost.tolist(),
            "h": [round(float(v - h.max()), 1) for v in h], "raw_cents": round(raw_cents, 2),
            "track_good": round(good, 3), "left_cents": round(float(np.mean(c2)), 2) if len(c2) else 0.0,
            "left_std": round(float(np.std(c2)), 2) if len(c2) else 0.0,
            "crest_db": round(float(20 * np.log10(np.abs(steady).max() / (np.sqrt(np.mean(steady ** 2)) + 1e-12))), 1)}
    return y.astype(np.float32), meta


def cond_stroke(take: dict) -> tuple[np.ndarray, dict]:
    x = _raw(take)
    key = take["key"]
    f0 = D.hz(key)
    x = D.highpass_zero(x, 0.55 * D.hz(key - 1.5))
    k = min(len(x), 96)
    x[:k] *= D.raised((np.arange(k) + 0.5) / k)
    k = min(len(x), 480)
    x[-k:] *= D.raised((np.arange(k) + 0.5) / k)[::-1]
    win = float(np.clip(2.5 / f0, 0.010, 0.040))
    t, e = D.env_db(x, win, 0.0025)
    es = D.hann_smooth(e, 13)
    i_pk = int(np.argmax(es))
    ref_db = float(es[i_pk])
    t_s, boost = speak(x, f0, ref_db, take["layer"], 0.0)
    # the stroke's body ends where the bow leaves: the last point within 4 dB of the peak
    near = np.nonzero(es >= ref_db - 4.0)[0]
    t_leave = float(t[near[-1]])
    cents = D.gated_cents(x, f0, t_s + 0.03, min(len(x) / SR - 0.02, t_s + 0.45))
    a, b = int((t_s + 0.06) * SR), int(min(t_leave, t_s + 0.30) * SR)
    seg = x[a:b] if b - a > 2048 else x[a: a + 4096]
    fm = f0 * 2 ** ((cents if np.isfinite(cents) else 0.0) / 1200)
    h = D.harmonic_levels(seg, fm)
    meta = {"n": len(x), "ref_db": round(ref_db, 2), "t_s": round(t_s, 4), "boost": boost.tolist(),
            "t_leave": round(t_leave, 4), "cents": round(float(cents), 2) if np.isfinite(cents) else 0.0,
            "level": round(D.lufs_like(seg), 2), "h": [round(float(v - h.max()), 1) for v in h]}
    return x.astype(np.float32), meta


def cond_pizz(take: dict) -> tuple[np.ndarray, dict]:
    x = _raw(take)
    shift = float(take.get("shift", 0.0))
    key = take["key"]                                  # the key the conditioned take sounds at
    a = max(0, int((take["onset"] - PRE) * SR))
    x = x[a:]
    if shift:
        x = D.vresample(x, np.arange(0.0, len(x) - 1, 2.0 ** (shift / 12.0)))
        if take.get("eq"):
            f, db = np.asarray(take["eq"]["f"], dtype=float), np.asarray(take["eq"]["db"], dtype=float)
            x = D.apply_kernel(x, D.eq_kernel(f, db))
    f0 = D.hz(key)
    x = D.highpass_zero(x, 0.55 * D.hz(key - 1.5))
    k = min(len(x), 48)
    x[:k] *= np.linspace(0, 1, k)
    t, e = D.env_db(x, 0.02, 0.005)
    i_pk = int(np.argmax(e))
    low = np.nonzero(e[i_pk:] < e[i_pk] - 50.0)[0]
    n_end = int((t[i_pk + low[0]] + 0.02) * SR) if len(low) else len(x)
    x = x[:n_end]
    k = min(len(x), int(0.05 * SR))
    x[-k:] *= D.raised((np.arange(k) + 0.5) / k)[::-1]
    cents = D.gated_cents(x, f0, 0.03, min(0.6, len(x) / SR - 0.02))
    d20 = np.nonzero(e[i_pk:] < e[i_pk] - 20.0)[0]
    tl, lk = _momentary(x)
    meta = {"n": len(x), "cents": round(float(cents), 2) if np.isfinite(cents) else 0.0,
            "level": round(lk, 2), "peak_s": round(float(t[i_pk]), 4),
            "t20": round(float(t[i_pk + d20[0]] - t[i_pk]), 3) if len(d20) else None,
            "peak_db": round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 2)}
    return x.astype(np.float32), meta


def _momentary(x: np.ndarray) -> tuple[float, float]:
    from core.analysis import loudness_curve
    t, lk = loudness_curve(np.stack([x, x], axis=1), 0.4, 0.02)
    i = int(np.argmax(lk))
    return float(t[i]), float(lk[i])


KINDS = {"sus": cond_sustain, "stac": cond_stroke, "pizz": cond_pizz}


# ------------------------------------------------------------------------------------------ the cache
@lru_cache(maxsize=1)
def code_key() -> str:
    """Hash of everything that shapes a conditioned take."""
    fns = [cond_sustain, cond_stroke, cond_pizz, speak, _raw, D._vcore.py_func, D.vresample, D.yin_track,
           D.gated_cents, D.pitch_curve, D.devibrato, D.harmonic_flatten, D.harmonic_comb, D.level_flatten, D.highpass_zero,
           D.hann_smooth, D.env_db, D.kweighted, D._kweight_sos, D.eq_kernel, D.apply_kernel, D.smoothstep, D.raised]
    h = hashlib.sha1()
    for f in fns:
        h.update(inspect.getsource(f).replace("\r\n", "\n").encode())
    h.update(repr((PRE, DROP_DB, sorted(RISE.items()), MAX_BOOST, MAX_BOOST_NOISY, SR)).encode())
    return h.hexdigest()[:12]


RAW_FIELDS = ("lib", "file", "key", "layer", "onset", "end", "attack", "hflat", "comb", "shift", "eq")


def take_key(kind: str, take: dict) -> str:
    raw = {k: take[k] for k in RAW_FIELDS if k in take}
    size = src_path(take).stat().st_size
    return hashlib.sha1(f"{code_key()}|{kind}|{sorted(raw.items())!r}|{size}".encode()).hexdigest()[:16]


def condition(kind: str, take: dict) -> tuple[np.ndarray, dict]:
    """(audio, measurements) of a take, computed now (the calibration uses this and fills the cache)."""
    y, meta = KINDS[kind](take)
    _store(kind, take, y)
    return y, meta


def _file(kind: str, take: dict) -> Path:
    safe = "".join(ch if ch.isalnum() else "_" for ch in take["name"])
    return cache_dir("solo_strings") / f"{kind}_{safe}_{take_key(kind, take)}.npy"


def _store(kind: str, take: dict, y: np.ndarray) -> None:
    path = _file(kind, take)
    tmp = path.with_suffix(f".{os.getpid()}.tmp.npy")
    np.save(tmp, y)
    try:
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


_MEM: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
_MEM_BUDGET = 320e6        # bytes of conditioned takes kept in memory (least recently used go first)


def audio(kind: str, take: dict) -> np.ndarray:
    """The conditioned take (mono float32, read-only): from memory, the disk cache, or computed and stored."""
    k = (kind, take["name"])
    if k in _MEM:
        _MEM.move_to_end(k)
        return _MEM[k]
    path = _file(kind, take)
    y = None
    if path.exists():
        try:
            y = np.load(path)
        except Exception:
            y = None
    if y is None:
        y, _ = condition(kind, take)
    y.flags.writeable = False
    _MEM[k] = y
    total = sum(v.nbytes for v in _MEM.values())
    while total > _MEM_BUDGET and len(_MEM) > 1:
        _, old = _MEM.popitem(last=False)
        total -= old.nbytes
    return y


def crc(*parts) -> int:
    return zlib.crc32("|".join(str(p) for p in parts).encode())
