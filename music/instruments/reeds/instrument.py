"""reeds: accordion, harmonica and bagpipe: reeds that sound as long as the air moves.

    INSTRUMENTS = {"accordion": ..., "harmonica": ..., "bagpipe": ...}

Samples: TinySOL (Ircam, CC BY 4.0) for the accordion, VCSL (CC0) for the harmonica, FreePats (CC0) for the bagpipe
and for the accordion's musette tuning. See README.md in this folder for ranges, articulations, params, sources,
measurements and the self-critique; reeds_takes.py for the recordings, reeds_engine.py for the playing,
reeds_calibrate.py for what calibration.json holds.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))


def _accordion(**kw):
    from reeds_accordion import Accordion
    return Accordion(**kw)


def _harmonica(**kw):
    from reeds_harmonica import Harmonica
    return Harmonica(**kw)


def _bagpipe(**kw):
    from reeds_bagpipe import Bagpipe
    return Bagpipe(**kw)


INSTRUMENTS = {
    "accordion": _accordion,
    "harmonica": _harmonica,
    "bagpipe": _bagpipe,
}
