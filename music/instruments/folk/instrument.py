"""The folk folder: plucked and struck folk instruments from the CC0 VCSL library.

    from core.registry import create
    kalimba = create("kalimba")
    audio = kalimba.render([NoteEvent(71, 0.0, 0.5, 90, "hit"), ...])

Ids: kalimba (models kenya, tanzania), mbira (models nyamaropa, mavembe, nyunga), dan_tranh, folk_harp, psaltery
(bowed, spiccato, plucked), strumstick, balafon (mallets trad, hard, soft). All chromatic at A4 = 440, equal
temperament; kalimba and mbira also offer their own tuning (params.tuning = "own"). See README.md.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parents[1]), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from folk_player import Balafon, DanTranh, FolkHarp, Kalimba, Mbira, Psaltery, Strumstick

INSTRUMENTS = {
    "kalimba": lambda **kw: Kalimba(**kw),
    "mbira": lambda **kw: Mbira(**kw),
    "dan_tranh": lambda **kw: DanTranh(**kw),
    "folk_harp": lambda **kw: FolkHarp(**kw),
    "psaltery": lambda **kw: Psaltery(**kw),
    "strumstick": lambda **kw: Strumstick(**kw),
    "balafon": lambda **kw: Balafon(**kw),
}
