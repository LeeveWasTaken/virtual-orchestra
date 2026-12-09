"""The note-event format shared by the score, every instrument, the MIDI export and the tests.

A NoteEvent is one note (or one percussion stroke, one riser, one choir syllable). Times are SECONDS at
the instrument interface. The score is written in beats and converted with `beats_to_seconds` (tempo is
constant, see core.BPM). JSON form (one object per event):

  {"track": "violins1", "instrument": "violins", "pitch": 62, "start": 1.25, "duration": 0.5,
   "velocity": 96, "articulation": "staccato", "expr": [[0.0, 0.6], [1.0, 1.0]], "params": {}}

Fields
  pitch        MIDI note number (69 = A4 = 440 Hz). Float allowed (microtonal); unpitched percussion uses the
               key map documented by that instrument.
  start        seconds from the beginning of the piece (>= 0).
  duration     seconds the note is held (note-on to note-off). The release tail comes after it.
  velocity     1..127, MIDI-style attack strength / dynamic.
  articulation one of ARTICULATIONS (or an instrument-specific one it documents).
  expr         optional expression curve (MIDI CC11 / CC1 style): [[t_seconds_from_note_start, level 0..1], ...].
               The instrument's dynamic at time t is velocity/127 * expr(t) (linear interpolation, held
               flat outside the points). Used for swells, crescendi and diminuendi on held notes.
  params       optional dict of instrument-specific extras (e.g. {"vowel": "o"} for the choir,
               {"bend": [[t, semitones], ...]} for the synth). Instruments ignore keys they do not know.
  track        free label for the part ("violins1", "horns_a2" ...). Not used by the instrument.
  instrument   instrument id from the registry (see core.registry).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from typing import Iterable

import numpy as np

from . import SEC_PER_BEAT

ARTICULATIONS = {
    # sustained families
    "sustain": "default held note, natural attack",
    "legato": "connected to the previous note of the same line: soft/transition attack (no re-articulation)",
    "marcato": "accented sustain: strong attack, then sustain",
    "staccato": "short detached note (strings: spiccato). duration is the written length; sound is short",
    "pizzicato": "plucked strings",
    "tremolo": "bowed tremolo (strings)",
    # struck / plucked / percussion
    "hit": "single stroke (percussion)",
    "roll": "roll for the note's duration (timpani, snare, cymbal)",
    "swell": "crescendo into the note end (cymbal swell, riser): the event END is the peak",
    "choke": "hit then damped",
    # voice
    "aah": "choir open vowel", "ooh": "choir closed vowel", "mmm": "choir hum",
    # synth
    "pad": "synth pad", "arp": "synth arpeggiated pluck", "sub": "synth sub bass",
}


@dataclass
class NoteEvent:
    pitch: float
    start: float
    duration: float
    velocity: float = 96
    articulation: str = "sustain"
    expr: list | None = None
    params: dict = field(default_factory=dict)
    track: str = ""
    instrument: str = ""

    @property
    def end(self) -> float:
        return self.start + self.duration

    def dynamic_at(self, t_rel: np.ndarray | float) -> np.ndarray | float:
        """Dynamic 0..1 at times relative to note start: velocity/127 * expr(t)."""
        base = float(self.velocity) / 127.0
        if not self.expr:
            return base if np.isscalar(t_rel) else np.full(np.shape(t_rel), base)
        pts = np.asarray(self.expr, dtype=float)
        return base * np.interp(t_rel, pts[:, 0], pts[:, 1])

    def to_dict(self) -> dict:
        d = asdict(self)
        if not d["expr"]:
            d.pop("expr")
        if not d["params"]:
            d.pop("params")
        return d

    @staticmethod
    def from_dict(d: dict) -> "NoteEvent":
        keys = {"pitch", "start", "duration", "velocity", "articulation", "expr", "params", "track", "instrument"}
        return NoteEvent(**{k: v for k, v in d.items() if k in keys})


def N(pitch, start, duration, velocity=96, articulation="sustain", **kw) -> NoteEvent:
    """Short constructor. `pitch` may be a name ('D4') or a number."""
    if isinstance(pitch, str):
        from .theory import name_to_midi
        pitch = name_to_midi(pitch)
    return NoteEvent(pitch=pitch, start=start, duration=duration, velocity=velocity,
                     articulation=articulation, **kw)


def beats_to_seconds(events: Iterable[NoteEvent], sec_per_beat: float = SEC_PER_BEAT) -> list[NoteEvent]:
    """Events whose start/duration are in beats -> seconds (returns new objects; expr times stay as given
    if they were already seconds - write expr in seconds)."""
    return [replace(e, start=e.start * sec_per_beat, duration=e.duration * sec_per_beat) for e in events]


def humanize(events: list[NoteEvent], seed: int = 0, timing_ms: float = 8.0, velocity: float = 4.0,
             duration_ms: float = 0.0) -> list[NoteEvent]:
    """Small deterministic random offsets (Gaussian, clipped at 2 sigma). Events starting at exactly the
    same time on the same track move together (chords stay chords). Starts never go below 0."""
    rng = np.random.default_rng(seed)
    out: list[NoteEvent] = []
    groups: dict[tuple, tuple[float, float]] = {}
    for e in events:
        key = (e.track, round(e.start, 4))
        if key not in groups:
            dt = float(np.clip(rng.normal(0, timing_ms / 1000.0), -2 * timing_ms / 1000.0, 2 * timing_ms / 1000.0))
            dv = float(np.clip(rng.normal(0, velocity), -2 * velocity, 2 * velocity))
            groups[key] = (dt, dv)
        dt, dv = groups[key]
        dd = float(np.clip(rng.normal(0, duration_ms / 1000.0), -2 * duration_ms / 1000.0, 2 * duration_ms / 1000.0)) if duration_ms else 0.0
        out.append(replace(e, start=max(0.0, e.start + dt), duration=max(0.01, e.duration + dd),
                           velocity=float(np.clip(e.velocity + dv, 1, 127))))
    return out


def save_events(path, events: list[NoteEvent], meta: dict | None = None) -> None:
    data = {"meta": meta or {}, "events": [e.to_dict() for e in events]}
    with open(path, "w", encoding="utf-8", newline="\n") as f:   # LF on every OS: the repo is LF-only
        json.dump(data, f, indent=0)


def load_events(path) -> tuple[list[NoteEvent], dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return [NoteEvent.from_dict(d) for d in data["events"]], data.get("meta", {})
