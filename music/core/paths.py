"""Where things live: the music folder, the render cache, and the external CC0 sample libraries.

The libraries are not in the repository (about 15 GB). `music/libraries.json` pins each one to a git commit.
A library is found, in this order:
  1. the environment variable MUSIC_LIB_<NAME> (e.g. MUSIC_LIB_VSCO2CE),
  2. `music/libraries.local.json` (git-ignored; {"vsco2ce": "C:/path/to/VSCO-2-CE", ...}),
  3. `music/vendor/<name>/` (where `python music/tools/fetch_libraries.py` clones them).
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

MUSIC = Path(__file__).resolve().parent.parent          # .../music
ROOT = MUSIC.parent                                      # the repository
# git-ignored: resampled samples, prepared instrument audio. MUSIC_CACHE_DIR lets several worktrees share one cache
# (every entry is keyed by the content it was made from, so sharing is safe).
CACHE = Path(os.environ["MUSIC_CACHE_DIR"]) if os.environ.get("MUSIC_CACHE_DIR") else MUSIC / ".cache"
OUT = MUSIC / "out"                                      # git-ignored: full-length renders
INSTRUMENTS = MUSIC / "instruments"
PIECES = MUSIC / "pieces"
APP_DATA = ROOT / "app" / "public" / "data"


def piece_paths(piece: str) -> dict[str, Path]:
    """Where one piece's sources and outputs live."""
    src = PIECES / piece
    out = OUT / piece
    return {
        "src": src,
        "events": src / "events.json",
        "midi": src / "score.mid",
        "stinger_scores": src / "stingers",
        "tracks": out / "tracks",
        "mix": out / "mix",
        "stingers_out": out / "stingers",
        "shares": out / "app" / "shares",
        "share_mix": out / "app" / "mix",
        "app_work": out / "app",
        "app_data": APP_DATA / piece,
    }


def _manifest() -> dict:
    return json.loads((MUSIC / "libraries.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def library(name: str) -> Path:
    """Root folder of an external sample library ("vsco2ce" or "vcsl"). Raises if it cannot be found."""
    name = name.lower()
    env = os.environ.get("MUSIC_LIB_" + name.upper())
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    local = MUSIC / "libraries.local.json"
    if local.exists():
        data = json.loads(local.read_text(encoding="utf-8"))
        if name in data:
            candidates.append(Path(data[name]))
    candidates.append(MUSIC / "vendor" / name)
    for c in candidates:
        if c.is_dir():
            return c
    man = _manifest().get(name, {})
    raise FileNotFoundError(
        f"Sample library '{name}' not found (tried {[str(c) for c in candidates]}). "
        f"Clone {man.get('repo', '?')} at commit {man.get('commit', '?')} with "
        f"`python music/tools/fetch_libraries.py`, or point MUSIC_LIB_{name.upper()} at it.")


def lib_file(name: str, *parts: str) -> Path:
    """A file inside a library, e.g. lib_file('vsco2ce', 'Strings', 'Violin Section', 'susVib', 'x.wav')."""
    p = library(name).joinpath(*parts)
    if not p.exists():
        raise FileNotFoundError(p)
    return p


def cache_dir(*parts: str) -> Path:
    d = CACHE.joinpath(*parts)
    d.mkdir(parents=True, exist_ok=True)
    return d
