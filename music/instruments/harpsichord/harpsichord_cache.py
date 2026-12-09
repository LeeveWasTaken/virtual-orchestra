"""The harpsichord's disk cache (music/.cache/harpsichord/, git-ignored): every recording prepared ONCE.

One windowed-sinc pass (core.resample) converts the source rate to 48 kHz AND re-tunes the string to equal
temperament at A4 = 440 (the cents come from calibration.json). Then, for a sustain: DC removed, rumble below the
string high-passed where the model has any (`hp_hz`), the stereo image conditioned (`condition`), the length
capped with a fade. Arrays are float32 .npy, memory-mapped at render time,
so a note reads only the part it sounds.

THE KEY FOLLOWS THE CODE: a cache file's name carries a hash of the recording's path and size, of every number
that shaped it, and of THIS MODULE'S SOURCE plus core/resample.py. Change anything here and every file is rebuilt
under a new name; nothing stale can be read.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import SR  # noqa: E402
from core.paths import cache_dir  # noqa: E402
from core.resample import resample  # noqa: E402

import harpsichord_lib as HL  # noqa: E402

CAP = {"sus": 14.0, "rel": 1.2}            # seconds kept (a harpsichord note held beyond 14 s has died away)
CAP_FADE = {"sus": 3.0, "rel": 0.25}       # fade over the last seconds when the cap cuts a recording
END_FADE = 0.02                            # every file ends in a 20 ms cosine to exactly zero


@lru_cache(maxsize=1)
def code_tag() -> str:
    """Hash of the code that fills the cache (line endings normalised, so a checkout cannot change it)."""
    h = hashlib.sha1()
    for p in (Path(__file__).resolve(), _MUSIC / "core" / "resample.py"):
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


def condition(y: np.ndarray, bal_db: float, flip: bool, side: float) -> np.ndarray:
    """Stereo conditioning of one string's recording (all three are plain gains, fixed per recording):
      bal_db  the left channel is turned by -bal_db / 2 and the right by +bal_db / 2: both carry the same energy
              and the string sits in the centre (the spaced microphones heard single strings up to 7 dB to one
              side, with no order from bass to treble);
      flip    the right channel's polarity is inverted where the channels were anti-correlated: the mono sum then
              keeps the strong partials instead of cancelling them;
      side    the side signal (L - R) is turned down where the channels were less correlated than the floor, so a
              narrower seat in a mix (or mono) takes the same share of every key's level."""
    g = 10 ** (bal_db / 40.0)
    l, r = y[:, 0] / g, y[:, 1] * g * (-1.0 if flip else 1.0)
    m, s = 0.5 * (l + r), 0.5 * (l - r) * side
    return np.stack([m + s, m - s], axis=1)


def cache_path(rec: dict) -> Path:
    src = HL.lib_root(rec["model"]) / rec["file"]
    key = json.dumps([rec["file"], src.stat().st_size, round(float(rec["tune_cents"]), 3), round(float(rec.get("bal_db", 0.0)), 3),
                      bool(rec.get("flip", False)), round(float(rec.get("side", 1.0)), 4), round(float(rec.get("hp_hz", 0.0)), 2),
                      CAP, CAP_FADE, END_FADE, code_tag()])
    h = hashlib.sha1(key.encode()).hexdigest()[:16]
    return cache_dir("harpsichord") / f"{rec['model']}_{rec['choir']}_{rec['kind']}_{rec['sound']}_{h}.npy"


def build(rec: dict) -> Path:
    """Prepare one recording (see the module text). `rec` is its calibration record. Returns the cache path."""
    cp = cache_path(rec)
    if cp.exists():
        return cp
    x, sr = HL.read_src(HL.lib_root(rec["model"]) / rec["file"])
    kind = rec["kind"]
    step = (sr / SR) * 2.0 ** (float(rec["tune_cents"]) / 1200.0)        # +cents raises the pitch
    n_all = int(np.floor((len(x) - 1) / step))
    n_out = int(min(CAP[kind] * SR, n_all))
    y = resample(x, step, out_len=n_out, start=0.0).astype(np.float64)
    dc = y.mean(axis=0, keepdims=True)
    y -= dc * (np.abs(dc) > 1e-5)
    if kind == "sus" and float(rec.get("hp_hz", 0.0)) > 0.0:
        y = signal.sosfilt(signal.butter(2, float(rec["hp_hz"]), "high", fs=SR, output="sos"), y, axis=0)
    if kind == "sus":
        y = condition(y, float(rec.get("bal_db", 0.0)), bool(rec.get("flip", False)), float(rec.get("side", 1.0)))
    if n_out < n_all:                      # cut by the cap: a -30 dB exponential fade over the last seconds
        nf = min(len(y), int(CAP_FADE[kind] * SR))
        y[-nf:] *= (10 ** (-30 * np.linspace(0.0, 1.0, nf) / 20))[:, None]
    z = min(len(y), int(END_FADE * SR))
    y[-z:] *= (0.5 + 0.5 * np.cos(np.pi * (np.arange(z) + 0.5) / z))[:, None]
    tmp = cp.with_name(cp.stem + f".{os.getpid()}.tmp.npy")
    np.save(tmp, y.astype(np.float32))
    tmp.replace(cp)
    return cp


_MM: dict[str, np.ndarray] = {}


def load(sid: str, samples: dict | None = None) -> np.ndarray:
    """Memory-mapped, tuned 48 kHz stereo float32 audio of a sample id (e.g. 'main/8/sus/69')."""
    a = _MM.get(sid)
    if a is None:
        rec = (samples if samples is not None else HL.calibration()["samples"])[sid]
        a = _MM[sid] = np.load(build(rec), mmap_mode="r")
    return a


def forget() -> None:
    """Drop the memory maps (calibration re-tunes recordings between its passes)."""
    _MM.clear()


def prune(samples: dict) -> int:
    """Delete this folder's cache files that no current recording uses (older tunings, older code). Returns how
    many were removed. Only music/.cache/harpsichord/ is touched."""
    keep = {cache_path(rec).name for rec in samples.values()}
    gone = 0
    for f in cache_dir("harpsichord").glob("*.npy"):
        if f.name not in keep:
            try:
                f.unlink()
                gone += 1
            except OSError:
                pass
    return gone
