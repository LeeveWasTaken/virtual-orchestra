"""Pitch names, scales, and the game's leitmotif (the one place it is defined).

Pitch convention everywhere: MIDI note numbers, 69 = A4 = 440 Hz, 60 = C4 (middle C). Equal temperament.
Note: VSCO 2 CE file names are one octave LOW against this (its "A2" sample sits on key 57 = A3).
Always trust the key mapping / a measurement, not a file name.
"""
from __future__ import annotations

import re

NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def midi_to_hz(m: float) -> float:
    return 440.0 * 2.0 ** ((m - 69.0) / 12.0)


def hz_to_midi(f: float) -> float:
    import math
    return 69.0 + 12.0 * math.log2(f / 440.0)


def name_to_midi(name: str) -> int:
    """'D4' -> 62, 'Bb3' -> 58, 'C#5' -> 73, 'A0' -> 21. Flats with 'b', sharps with '#'."""
    m = re.fullmatch(r"([A-Ga-g])([#b]*)(-?\d+)", name.strip())
    if not m:
        raise ValueError(f"bad note name {name!r}")
    pc = _PC[m.group(1).upper()] + m.group(2).count("#") - m.group(2).count("b")
    return 12 * (int(m.group(3)) + 1) + pc


def midi_to_name(m: int) -> str:
    return f"{NAMES_SHARP[m % 12]}{m // 12 - 1}"


# D natural minor and D harmonic minor, as pitch classes
D_NATURAL_MINOR = [2, 4, 5, 7, 9, 10, 0]
D_HARMONIC_MINOR = [2, 4, 5, 7, 9, 10, 1]


def scale_notes(low: int, high: int, pcs=D_NATURAL_MINOR) -> list[int]:
    return [n for n in range(low, high + 1) if n % 12 in pcs]


# ---------------------------------------------------------------------------------------------------------
# THE LEITMOTIF: "The Tithe".  D minor, 4/4, three bars.  Every instrument's legato audition plays it
# (transposed by octaves into its range) and the composer builds the main theme on it.
#
#   | D4 ------- A4 --- Bb4 A4 | G4 ---- F4 E4 --- C#4 --- | D4 ---------------- |
#     half       qtr    8th 8th  dotted-q 8th qtr    qtr       whole
#
# Head "D A Bb A" (rise a fifth, lean on the minor sixth, fall back) is the hook; the tail falls through
# the scale to the raised leading tone C# and lands on D. Implied harmony: i | iv  i6/4-V | i  (Dm | Gm Dm/A A | Dm)
# ---------------------------------------------------------------------------------------------------------
LEITMOTIF = [  # (pitch, start_beat, length_beats)
    (62, 0.0, 2.0),   # D4
    (69, 2.0, 1.0),   # A4
    (70, 3.0, 0.5),   # Bb4
    (69, 3.5, 0.5),   # A4
    (67, 4.0, 1.5),   # G4
    (65, 5.5, 0.5),   # F4
    (64, 6.0, 1.0),   # E4
    (61, 7.0, 1.0),   # C#4
    (62, 8.0, 4.0),   # D4 (landing)
]
LEITMOTIF_HEAD = LEITMOTIF[:4]          # the 4-note cell "D A Bb A" - use for fragments, bells, stingers
LEITMOTIF_LOW, LEITMOTIF_HIGH = 61, 70  # its compass (C#4..Bb4)


def leitmotif_in_range(low: int, high: int) -> int:
    """Octave shift (in semitones, a multiple of 12) that puts the whole leitmotif inside [low, high],
    preferring the shift whose centre is closest to the middle of the range. Raises if it cannot fit."""
    best = None
    mid = (low + high) / 2.0
    for octv in range(-4, 5):
        s = 12 * octv
        if LEITMOTIF_LOW + s >= low and LEITMOTIF_HIGH + s <= high:
            d = abs((LEITMOTIF_LOW + LEITMOTIF_HIGH) / 2.0 + s - mid)
            if best is None or d < best[0]:
                best = (d, s)
    if best is None:
        raise ValueError(f"leitmotif does not fit in {low}..{high}")
    return best[1]
