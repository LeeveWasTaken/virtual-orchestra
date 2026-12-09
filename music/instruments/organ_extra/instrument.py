"""organ_extra: two more organs, family keys.

    organ_drawbar   a tonewheel organ in the manner of a Hammond, by our own synthesis: nine drawbars, 91 tonewheels
                    with the generator's gear ratios, foldback, key click, percussion, scanner vibrato and chorus,
                    a rotary speaker (organ_extra_drawbar.py, organ_extra_tonewheel.py)
    organ_chamber   a small pipe organ for chamber and early music, from the VCSL "Renaissance Organ" recordings
                    (CC0): 8' flute, 4' flute, full organ (organ_extra_chamber.py, organ_extra_prep.py)

    INSTRUMENTS = {"organ_drawbar": ..., "organ_chamber": ...}

See README.md in this folder for ranges, params, registrations, sources, measurements and the self-critique.
The cathedral organ of The Tithe is `music/instruments/organ/` and is not touched by this folder.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _drawbar(**kw):
    from organ_extra_drawbar import OrganDrawbar
    return OrganDrawbar(**kw)


def _chamber(**kw):
    from organ_extra_chamber import OrganChamber
    return OrganChamber(**kw)


INSTRUMENTS = {
    "organ_drawbar": _drawbar,
    "organ_chamber": _chamber,
}
