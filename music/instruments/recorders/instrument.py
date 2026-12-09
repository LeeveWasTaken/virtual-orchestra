"""A recorder consort: soprano, alto, tenor and bass recorder, one player each.

Source: VCSL (Versilian Community Sample Library, CC0), "Aerophones/Edge-blown Aerophones/Baroque <size> Recorder":
the Sustain and Staccato takes, one dynamic and one take per note, a note every whole tone. Every file sounds an
octave above its name and the consort is at A = 440 (recorders_takes.py, README). recorders_engine.py does the playing.

    from core.registry import create
    alto = create("recorder_alto")
    audio = alto.render([NoteEvent(77, 0.0, 1.0, 80, "sustain"), NoteEvent(79, 1.0, 1.0, 80, "legato")])

Sounding pitch everywhere (MIDI 60 = C4): the soprano's written C5 is note 72, the bass's low F is note 53.

Articulations: sustain (tongued), legato (slurred to the previous note when it starts within 40 ms of its end,
otherwise a soft tongue), staccato (a short note; the written length does not lengthen it).
Params (NoteEvent.params):
    vib     0..1.5, default 0 (a consort plays straight). 1 = a light breath vibrato: 6 cents at 5.42 Hz, the level
            following the pitch by 1.6 dB, after 0.15 s, blooming over 0.35 s; notes under 0.16 s carry none.
    attack  seconds: a breath entry, the tone fades in over this time instead of being tongued.
    detune  cents.
    legato  True = same as articulation "legato".
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from recorders_engine import Recorder  # noqa: E402


def _ranges(lo: int, hi: int) -> dict:
    return {"sustain": (lo, hi), "legato": (lo, hi), "staccato": (lo, hi)}


class Soprano(Recorder):
    id = "recorder_soprano"
    name = "Soprano recorder in C (VCSL Baroque Soprano Recorder), sounding pitch"
    size = "soprano"
    ranges = _ranges(72, 96)             # C5-C7


class Alto(Recorder):
    id = "recorder_alto"
    name = "Alto recorder in F (VCSL Baroque Alto Recorder), sounding pitch"
    size = "alto"
    ranges = _ranges(65, 90)             # F4-F#6


class Tenor(Recorder):
    id = "recorder_tenor"
    name = "Tenor recorder in C (VCSL Baroque Tenor Recorder), sounding pitch"
    size = "tenor"
    ranges = _ranges(60, 86)             # C4-D6


class Bass(Recorder):
    id = "recorder_bass"
    name = "Bass recorder in F (VCSL Baroque Bass Recorder), sounding pitch"
    size = "bass"
    ranges = _ranges(53, 77)             # F3-F5


INSTRUMENTS = {
    "recorder_soprano": lambda **kw: Soprano(**kw),
    "recorder_alto": lambda **kw: Alto(**kw),
    "recorder_tenor": lambda **kw: Tenor(**kw),
    "recorder_bass": lambda **kw: Bass(**kw),
}
