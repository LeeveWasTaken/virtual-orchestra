"""Loading library samples: read once, convert to 48 kHz float32 stereo, cache on disk as .npy.

    x = load_sample(path)            # (n, 2) float32 at core.SR, DC removed
"""
from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from . import SR
from .paths import cache_dir
from .resample import convert_rate


def _key(path: Path) -> str:
    st = path.stat()
    h = hashlib.sha1(f"{path.resolve()}|{st.st_size}|{int(st.st_mtime)}|{SR}|v1".encode()).hexdigest()[:20]
    return h


@lru_cache(maxsize=4096)
def load_sample(path: str | Path) -> np.ndarray:
    """Sample as (n, 2) float32 at SR. Mono files are duplicated to both channels. A tiny DC offset is
    removed (mean of the first 2 ms, which in these libraries is pre-attack silence, is subtracted only if
    the file's overall mean is non-negligible). Read-only array: copy before modifying."""
    path = Path(path)
    cpath = cache_dir("samples") / (_key(path) + ".npy")
    if cpath.exists():
        try:
            arr = np.load(cpath, mmap_mode=None)
            arr.flags.writeable = False
            return arr
        except Exception:
            pass
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    elif x.shape[1] > 2:
        x = x[:, :2]
    x = convert_rate(x, sr, SR)
    m = x.mean(axis=0)
    if np.any(np.abs(m) > 1e-4):
        x = x - m[None, :]
    x = np.ascontiguousarray(x, dtype=np.float32)
    tmp = cpath.with_suffix(f".{os.getpid()}.tmp.npy")
    np.save(tmp, x)
    try:
        os.replace(tmp, cpath)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
    x.flags.writeable = False
    return x


def sample_info(path: str | Path) -> dict:
    i = sf.info(str(path))
    return {"samplerate": i.samplerate, "channels": i.channels, "frames": i.frames, "subtype": i.subtype,
            "seconds": i.duration}
