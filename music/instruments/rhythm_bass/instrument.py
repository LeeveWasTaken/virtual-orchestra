"""rhythm_bass: the rhythm section's basses (Karoryfer samples, CC0).

    INSTRUMENTS = {"bass_electric": ..., "bass_electric_pick": ..., "bass_upright": ...}

bass_electric       a five-string electric bass played with the fingers (sustain, legato, staccato, ghost)
bass_electric_pick  a five-string electric bass played with a pick (sustain, legato, staccato, ghost)
bass_upright        a jazz double bass: pizzicato (and ghost), bowed sustain and legato

See README.md in this folder for ranges, articulations, params, sources, measurements and the self-critique;
rhythm_bass_takes.py for the samples, rhythm_bass_player.py for the playing.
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
    from rhythm_bass_player import BassElectric
    return BassElectric(**kw)


def _pick(**kw):
    from rhythm_bass_player import BassElectricPick
    return BassElectricPick(**kw)


def _upright(**kw):
    from rhythm_bass_player import BassUpright
    return BassUpright(**kw)


INSTRUMENTS = {
    "bass_electric": _electric,
    "bass_electric_pick": _pick,
    "bass_upright": _upright,
}
