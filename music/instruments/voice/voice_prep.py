"""Prepared takes: one sung note cut from its exercise, put on pitch, levelled and given a seamless loop.

    p = prepared(take)        # take: one row of takes.json
    u = p.stream(n, slurred)  # n samples of the note at 48 kHz: its beginning, then the loop for as long as needed

What happens to a recording (all of it measured, none of it by ear):
  * the note's samples are read from the exercise (VocalSet, 44.1 kHz mono), a zero-phase high-pass at 0.6 x the
    fundamental takes the room's rumble away,
  * it is resampled to 48 kHz and by the take's measured error to its semitone in one step (at most 50 cents, which
    moves the vowel's formants by at most 3 %),
  * the loop: the 30 ms before the loop's end are crossfaded into the 30 ms before its start (the two places were
    chosen with the same pitch, vibrato direction and level, and moved until the waveforms lie on each other); the
    level difference that is left between the two places is taken out by a ramp over the loop,
  * every take is scaled to the same K-weighted level over its loop, so velocity 96 is -20 LUFS on every note,
  * the pitch curve of the prepared note is measured and kept (its first four seconds, every 5 ms): the take is
    read a second time so that its loop averages on its semitone, and the engine puts every note on ITS mean.
The result is cached in music/.cache/voice/<key>/, the key being a hash of this file, voice_dsp.py, voice_track.py and the
take's row: change the code or the table and the cache follows.
"""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from core import SR
from core.paths import cache_dir, library
from voice_dsp import best_lag, highpass, k_level, kweight, raised, read_const, shelf_split
from voice_track import track_near

HERE = Path(__file__).resolve().parent
K_REF = -22.32             # K-weighted mean power (dB) that reads -20 LUFS when the mono take is on both channels
XF = 0.030                 # s, crossfade of the loop
PRE_ONSET = 0.06           # s kept before a recorded onset's first voiced frame
SHELF_HZ = 1500.0          # corner of the dynamic tilt (voice_engine)
HEAD_HOP = 0.005
HEAD_S = 4.0


@lru_cache(maxsize=1)
def code_key() -> str:
    h = hashlib.sha1()
    for name in ("voice_prep.py", "voice_dsp.py", "voice_track.py"):
        h.update((HERE / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


@lru_cache(maxsize=1)
def table() -> dict:
    return json.loads((HERE / "takes.json").read_text(encoding="utf-8"))


class Prepared:
    __slots__ = ("pre", "body", "core_off", "onset", "kc_up", "kc_dn", "peak", "head", "head_core", "loop_cents",
                 "loop_corr")

    def stream(self, n: int, from_core: bool = False, offset: int = 0) -> np.ndarray:
        """n samples: the note from its beginning (or, for a slurred entry, from its steady core, `offset` samples
        into it), then the loop."""
        off = (self.core_off if from_core else 0) + offset
        if off >= len(self.pre):
            o2 = (off - len(self.pre)) % len(self.body)
            reps = int(np.ceil((o2 + n) / len(self.body)))
            return np.concatenate([self.body] * reps)[o2:o2 + n].astype(np.float64)
        m = len(self.pre) - off
        if n <= m:
            return self.pre[off:off + n].astype(np.float64)
        reps = int(np.ceil((n - m) / len(self.body)))
        return np.concatenate([self.pre[off:]] + [self.body] * reps)[:n].astype(np.float64)

    def still(self, seconds: float, at: float | None = None) -> tuple[float, float, float]:
        """Where in the note's core the pitch stands stillest for `seconds`: (offset in seconds, the mean pitch of
        that stretch in cents from the semitone, its highest less its lowest pitch). A short note is cut there.
        With `at`: the same numbers for the stretch that begins at that offset."""
        h = self.head_core
        k = max(4, int(round(seconds / HEAD_HOP)))
        if at is not None:
            o = int(round(at / HEAD_HOP))
            seg = h[o:o + k]
            seg = seg[np.isfinite(seg)]
            if len(seg) < 3:
                return at, self.loop_cents, 999.0
            return at, float(seg.mean()), float(seg.max() - seg.min())
        first = (len(self.pre) - self.core_off + len(self.body)) / SR          # one pass: the core and the loop
        last = int(min(len(h) - k, max(0.0, min(first, 2.0) - seconds) / HEAD_HOP))
        best = (0.0, self.loop_cents, 1e9)
        for o in range(0, max(1, last + 1), 2):
            seg = h[o:o + k]
            if not np.all(np.isfinite(seg)):
                continue
            r = float(seg.max() - seg.min())
            if r < best[2]:
                best = (o * HEAD_HOP, float(seg.mean()), r)
        if best[2] > 1e8:
            seg = h[:k][np.isfinite(h[:k])]
            best = (0.0, float(seg.mean()) if len(seg) else self.loop_cents, 999.0)
        return best

    def curve(self, at: float, seconds: float) -> np.ndarray:
        """The pitch curve of the core from `at` on, every 5 ms, in cents from the semitone (gaps filled)."""
        o = int(round(at / HEAD_HOP))
        seg = np.array(self.head_core[o:o + max(4, int(np.ceil(seconds / HEAD_HOP)))], dtype=np.float64)
        ok = np.isfinite(seg)
        if ok.sum() < 2:
            return np.full(len(seg), self.loop_cents)
        return np.interp(np.arange(len(seg)), np.nonzero(ok)[0], seg[ok])

    def head_cents(self, seconds: float, from_core: bool = False, skip: float = 0.0) -> float:
        """Mean pitch of the stream between `skip` and `seconds`, in cents from the take's semitone. Beyond the
        measured four seconds the note is on its loop, whose mean is `loop_cents` (a fraction of a cent)."""
        h = self.head_core if from_core else self.head
        k = int(np.clip(round(seconds / HEAD_HOP), 4, len(h)))
        k0 = min(int(round(skip / HEAD_HOP)), max(0, k - 4))
        seg = h[k0:k]
        seg = seg[np.isfinite(seg)]
        if len(seg) < 3:
            return self.loop_cents
        m = float(np.mean(seg))
        if seconds > HEAD_S:
            m = (m * (HEAD_S - skip) + self.loop_cents * (seconds - HEAD_S)) / (seconds - skip)
        return m


def _cents(x: np.ndarray, f0: float) -> tuple[np.ndarray, np.ndarray]:
    """Pitch of x every 5 ms in cents from f0 (NaN where it is not periodic or nearly silent), and frame times."""
    fs, ap, rms, tf = track_near(x, SR, f0, 3.5, HEAD_HOP)
    ok = (ap < 0.35) & (fs > 0) & (rms > rms.max(initial=1e-9) * 10 ** (-30 / 20))
    return np.where(ok, 1200 * np.log2(np.maximum(fs, 1e-6) / f0), np.nan), tf


def _make(take: dict, cents: float) -> tuple[dict, float]:
    src_sr = 44100
    path = library("vocalset") / "FULL" / take["file"]
    pad = int(0.25 * src_sr)
    first = take["n0"] - int(PRE_ONSET * src_sr) if take["onset"] else take["c0"]
    a = max(0, first - pad)
    with sf.SoundFile(str(path)) as f:
        b = min(f.frames, take["le"] + pad)
        f.seek(a)
        x = f.read(b - a, dtype="float64", always_2d=True).mean(axis=1)
    f0t = 440.0 * 2 ** ((take["midi"] - 69) / 12)
    x = highpass(x, 0.6 * f0t, src_sr)
    step = (src_sr / SR) * 2 ** (-cents / 1200.0)
    y = read_const(x, step, int((len(x) - 2) / step))

    def idx(s: int) -> int:
        return int(round((s - a) / step))
    i_c0, i_ls, i_le = idx(take["c0"]), idx(take["ls"]), idx(take["le"])
    i_on = max(0, idx(first)) if take["onset"] else i_c0
    xf = int(min(XF * SR, i_ls - i_c0))
    # the rounding to 48 kHz samples: put the loop's end back on the waveform of its start (within 3 samples)
    lag, corr = best_lag(y[i_ls - xf:i_ls], y[i_le - xf - 3:i_le + 3], 3)
    i_le += lag
    # level the loop: what the end is louder than the start comes out as a ramp over the loop
    ra = np.sqrt(np.mean(y[i_ls - xf:i_ls] ** 2) + 1e-20)
    rb = np.sqrt(np.mean(y[i_le - xf:i_le] ** 2) + 1e-20)
    d = float(np.clip(20 * np.log10(rb / ra), -4.0, 4.0))
    body = y[i_ls:i_le] * 10 ** (-d * np.arange(i_le - i_ls) / (i_le - i_ls) / 20)
    w = raised(xf, True)
    body[-xf:] = body[-xf:] * (1 - w) + y[i_ls - xf:i_ls] * w
    pre = y[i_on:i_ls].copy()
    if take["onset"]:
        k = min(len(pre), int(0.008 * SR))
        pre[:k] *= raised(k, True)
    # one loudness for every take: the K-weighted level of its steady part (the core once through, loop included);
    # a take whose loudest 400 ms (what CONTRACT 5 measures) lie more than 1.5 dB above that (a swelling long
    # tone) is set by those instead
    k_loop = k_level(np.concatenate([pre[i_c0 - i_on:], body]))
    whole = np.concatenate([pre, body, body])
    kw = kweight(whole) ** 2
    win = int(0.4 * SR)
    if len(kw) > win:
        c = np.concatenate([[0.0], np.cumsum(kw)])
        k_max = float(10 * np.log10(np.max(c[win::2400] - c[:-win:2400]) / win + 1e-20))
    else:
        k_max = k_loop
    g = 10 ** ((K_REF - max(k_loop, k_max - 1.5)) / 20)
    pre *= g
    body *= g
    # what a tilt of +-6 dB above SHELF_HZ does to the K-weighted level (the engine takes it out again)
    hp = shelf_split(body, SHELF_HZ)
    k0 = k_level(body)
    kc_up = (k_level(body + (10 ** (6 / 20) - 1) * hp) - k0) / 6.0
    kc_dn = (k0 - k_level(body + (10 ** (-6 / 20) - 1) * hp)) / 6.0
    # the pitch of the note as it will be played (cents from its semitone, every 5 ms): the beginning and one
    # pass of the loop are measured, the following passes repeat the loop's curve
    nb = len(body)
    cents_t, tf = _cents(np.concatenate([pre, body, body[: int(0.25 * SR)], body[: int(0.25 * SR)]]), f0t)
    nh = int(HEAD_S / HEAD_HOP)
    n_first = len(pre) + nb
    grid_n = int(np.ceil(n_first / (HEAD_HOP * SR)))
    j = np.round(((np.arange(grid_n) + 0.5) * HEAD_HOP - (tf[0] if len(tf) else 0.0)) / HEAD_HOP).astype(int)
    first_pass = np.full(grid_n, np.nan)
    good = (j >= 0) & (j < len(cents_t))
    first_pass[good] = cents_t[j[good]]
    k_pre = int(round(len(pre) / (HEAD_HOP * SR)))
    loop_curve = first_pass[k_pre:]
    loop_curve = loop_curve[np.isfinite(loop_curve)] if np.isfinite(loop_curve).sum() >= 3 else np.zeros(1)
    loop_mean = float(np.mean(loop_curve))
    # beyond the first pass the loop's curve repeats, at the loop's exact length (not a whole number of frames)
    tg = (np.arange(max(nh, grid_n) + int(0.5 / HEAD_HOP)) + 0.5) * HEAD_HOP
    t_first = (np.arange(grid_n) + 0.5) * HEAD_HOP
    okf = np.isfinite(first_pass) & (t_first >= len(pre) / SR)
    full = np.full(len(tg), np.nan)
    full[:grid_n] = first_pass
    later = tg >= n_first / SR
    if okf.sum() >= 2:
        t_loop = len(pre) / SR + (tg[later] - len(pre) / SR) % (nb / SR)
        full[later] = np.interp(t_loop, t_first[okf], first_pass[okf])
    else:
        full[later] = loop_mean
    off = i_c0 - i_on
    k_off = int(round(off / (HEAD_HOP * SR)))
    d = {"pre": pre.astype(np.float32), "body": body.astype(np.float32), "core_off": np.int64(off),
         "onset": np.bool_(take["onset"]), "kc_up": np.float64(kc_up), "kc_dn": np.float64(kc_dn),
         "peak": np.float64(max(np.abs(pre).max(initial=0.0), np.abs(body).max())),
         "head": full[:nh].astype(np.float32), "head_core": full[k_off:k_off + nh].astype(np.float32),
         "loop_corr": np.float64(corr)}
    return d, loop_mean


def _build(take: dict) -> dict:
    """Two passes: the take is read at its measured pitch error, the loop's mean pitch is measured on the result
    (the crossfade and the tracker's window move it by a few cents), and the take is read again with that taken
    out. The loop then averages on its semitone to a fraction of a cent."""
    d, resid = _make(take, take["cents"])
    if abs(resid) > 0.3:
        d, resid2 = _make(take, take["cents"] + resid)
        resid = resid2
    d["loop_cents"] = np.float64(resid)
    return d


_MEM: dict[str, Prepared] = {}


def prepared(take: dict) -> Prepared:
    tid = take["id"]
    if tid in _MEM:
        return _MEM[tid]
    row = hashlib.sha1(json.dumps(take, sort_keys=True).encode()).hexdigest()[:10]
    path = cache_dir("voice", code_key()) / f"{tid}.{row}.npz"
    d = None
    if path.exists():
        try:
            with np.load(path) as z:
                d = {k: z[k] for k in z.files}
        except Exception:
            d = None
    if d is None:
        d = _build(take)
        tmp = path.with_suffix(f".{os.getpid()}.tmp.npz")
        np.savez(tmp, **d)
        try:
            os.replace(tmp, path)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
    p = Prepared()
    p.pre, p.body = d["pre"], d["body"]
    p.core_off, p.onset = int(d["core_off"]), bool(d["onset"])
    p.kc_up, p.kc_dn, p.peak = float(d["kc_up"]), float(d["kc_dn"]), float(d["peak"])
    p.head, p.head_core = d["head"], d["head_core"]
    p.loop_cents, p.loop_corr = float(d["loop_cents"]), float(d["loop_corr"])
    _MEM[tid] = p
    return p
