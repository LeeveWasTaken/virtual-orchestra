"""bells: celesta, glockenspiel, music_box, coins - the slot-machine bells and coin shimmer of GRAVELUCK.

    INSTRUMENTS = {"celesta": ..., "glockenspiel": ..., "music_box": ..., "coins": ...}

See README.md in this folder for ranges, articulations, params, the coins key map, sources and measurements.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))


def _celesta(**kw):
    from bells_celesta import Celesta
    return Celesta(**kw)


def _glockenspiel(**kw):
    from bells_glock import Glockenspiel
    return Glockenspiel(**kw)


def _music_box(**kw):
    from bells_musicbox import MusicBox
    return MusicBox(**kw)


def _coins(**kw):
    from bells_coins import Coins
    return Coins(**kw)


INSTRUMENTS = {
    "celesta": _celesta,
    "glockenspiel": _glockenspiel,
    "music_box": _music_box,
    "coins": _coins,
}
