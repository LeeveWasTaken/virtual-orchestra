"""tower_bells: tubular_bells (orchestral chimes, VCSL samples) and church_bell (a large tolling cathedral bell,
modal synthesis) - the slot machine's bell turned into a funeral toll.

    INSTRUMENTS = {"tubular_bells": ..., "church_bell": ...}

See README.md in this folder for ranges, articulations, params, how pitch is defined and measured, sources,
measurements and the self-critique.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))


def _tubular_bells(**kw):
    from tower_bells_chimes import TubularBells
    return TubularBells(**kw)


def _church_bell(**kw):
    from tower_bells_church import ChurchBell
    return ChurchBell(**kw)


INSTRUMENTS = {
    "tubular_bells": _tubular_bells,
    "church_bell": _church_bell,
}
