"""The composition kit (see kit.py and music/compose/COMPOSING.md)."""
from .harmony import BOSSA, TWO_FEEL, Changes, Chord, chord, voicing, voicings
from .held import held
from .kit import P, Part, Score, articulations, cresc, dim, ex, humanized, load_meta, swell, taper
from .phrase import Grid, Phrase, PNote, lay, level, straight, swing

__all__ = ["BOSSA", "Changes", "Chord", "Grid", "P", "PNote", "Part", "Phrase", "Score", "TWO_FEEL",
           "articulations", "chord", "cresc", "dim", "ex", "held", "humanized", "lay", "level", "load_meta",
           "straight", "swell", "swing", "taper", "voicing", "voicings"]
