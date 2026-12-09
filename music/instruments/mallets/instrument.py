"""mallets: xylophone, marimba and vibraphone (VCSL samples, CC0), keyboard percussion played with mallets, and
three more tuned percussion instruments: steel pan (jSteelDrum v2, public domain), hand chimes and rubbed wine
glasses (VCSL).

    INSTRUMENTS = {"xylophone": ..., "marimba": ..., "vibraphone": ..., "steel_pan": ..., "hand_chimes": ...,
                   "wine_glasses": ...}

See README.md in this folder for ranges, articulations, params (mallet, rate, damp, motor, waver, finger), sources,
measurements and the self-critique; mallets_takes.py for the samples of the first three and mallets_player.py for
their playing; mallets_pan.py, mallets_chimes.py and mallets_glass.py each hold one of the other three.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))


def _xylophone(**kw):
    from mallets_player import Xylophone
    return Xylophone(**kw)


def _marimba(**kw):
    from mallets_player import Marimba
    return Marimba(**kw)


def _vibraphone(**kw):
    from mallets_player import Vibraphone
    return Vibraphone(**kw)


def _steel_pan(**kw):
    from mallets_pan import SteelPan
    return SteelPan(**kw)


def _hand_chimes(**kw):
    from mallets_chimes import HandChimes
    return HandChimes(**kw)


def _wine_glasses(**kw):
    from mallets_glass import WineGlasses
    return WineGlasses(**kw)


INSTRUMENTS = {
    "xylophone": _xylophone,
    "marimba": _marimba,
    "vibraphone": _vibraphone,
    "steel_pan": _steel_pan,
    "hand_chimes": _hand_chimes,
    "wine_glasses": _wine_glasses,
}
