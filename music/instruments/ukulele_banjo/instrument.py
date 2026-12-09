"""ukulele_banjo: a tenor ukulele (FreePats, CC0) and a banjo (ganjo, CC0: a six-string guitar-banjo).

    INSTRUMENTS = {"ukulele": ..., "banjo": ...}

Fretted strings, plucked. See README.md in this folder for ranges, articulations (sustain, staccato; ukulele:
chuck, tap), params (strum, strum_ms, let_ring, string, tuning, detune), the sources, the measurements and the
self-critique; ukulele_banjo_takes.py for the recordings, ukulele_banjo_player.py for the playing.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))


def _ukulele(**kw):
    from ukulele_banjo_player import Ukulele
    return Ukulele(**kw)


def _banjo(**kw):
    from ukulele_banjo_player import Banjo
    return Banjo(**kw)


INSTRUMENTS = {
    "ukulele": _ukulele,
    "banjo": _banjo,
}
