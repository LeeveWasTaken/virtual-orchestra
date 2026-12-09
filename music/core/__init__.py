"""Shared core of the GRAVELUCK virtual orchestra.

Everything an instrument, the score, the mixer or a test needs in common lives here. Instrument folders
(music/instruments/<name>/) import from this package and never from each other. See music/CONTRACT.md.
"""

SR = 48000          # internal sample rate, Hz. Every render, every cached sample, every file we write.
BPM = 96.0          # the theme's tempo (constant: the stems must stay bar-aligned for adaptive layering)
BEATS_PER_BAR = 4
SEC_PER_BEAT = 60.0 / BPM
SEC_PER_BAR = SEC_PER_BEAT * BEATS_PER_BAR
KEY = "D minor"
TONIC_MIDI = 62     # D4

__all__ = ["SR", "BPM", "BEATS_PER_BAR", "SEC_PER_BEAT", "SEC_PER_BAR", "KEY", "TONIC_MIDI"]
