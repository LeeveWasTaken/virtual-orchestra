"""guitars: a clean electric, a steel-string acoustic and a nylon-string classical guitar, and the electric one
through an amplifier.

    INSTRUMENTS = {"guitar_electric": ..., "guitar_acoustic": ..., "guitar_classical": ..., "guitar_overdrive": ...}

See README.md in this folder for ranges, articulations, params (ring, strum, strum_ms, string, detune), sources,
measurements and the self-critique; guitars_takes.py for the recordings, guitars_iowa.py for cutting the Iowa
runs, guitars_fingering.py for strings and frets, guitars_player.py for the playing. guitar_overdrive:
guitars_overdrive.py (the instrument; params sound, gain, tone, noise, bend, vibrato) and guitars_amp.py (the
amplifier, our own signal processing).
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))


def _electric(**kw):
    from guitars_player import ElectricGuitar
    return ElectricGuitar(**kw)


def _acoustic(**kw):
    from guitars_player import AcousticGuitar
    return AcousticGuitar(**kw)


def _classical(**kw):
    from guitars_player import ClassicalGuitar
    return ClassicalGuitar(**kw)


def _overdrive(**kw):
    from guitars_overdrive import OverdriveGuitar
    return OverdriveGuitar(**kw)


INSTRUMENTS = {
    "guitar_electric": _electric,
    "guitar_acoustic": _acoustic,
    "guitar_classical": _classical,
    "guitar_overdrive": _overdrive,
}
