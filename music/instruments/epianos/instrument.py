"""epianos: four electric pianos, family keys.

    INSTRUMENTS = {"rhodes": ..., "wurlitzer": ..., "electric_grand": ..., "pianet": ...}

  rhodes          1977 Rhodes Mark I Stage 73 (jRhodes3d, Jeff Learman, CC BY 4.0)
  wurlitzer       Wurlitzer EP200           (Greg Sullivan's E-Pianos, CC BY)
  electric_grand  Yamaha CP80               (Greg Sullivan's E-Pianos, CC BY)
  pianet          Hohner Pianet T           (Greg Sullivan's E-Pianos, CC BY)

See README.md in this folder for ranges, articulations, params (pedal, tremolo), sources and attribution,
measurements and the self-critique; epianos_lib.py for the samples and their cache, epianos_tail.py for the
continued tails, epianos_player.py for the playing.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))


def _make(name):
    def factory(**kw):
        import epianos_player
        return getattr(epianos_player, name)(**kw)
    return factory


INSTRUMENTS = {
    "rhodes": _make("Rhodes"),
    "wurlitzer": _make("Wurlitzer"),
    "electric_grand": _make("ElectricGrand"),
    "pianet": _make("Pianet"),
}
