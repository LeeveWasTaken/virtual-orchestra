"""The interpretation's settings: defaults here, a piece's own choices in its interpretation.json (deep-merged over
these). Every number that shapes the performance is a setting, so a piece can change it without touching code.
See README.md for what each one does.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

DEFAULTS: dict = {
    "seed": 0,
    "reference_lufs": -20.0,                 # the loudness of the engine's calibration reference (CONTRACT 5)
    # a marked dynamic as dB relative to that reference. The spread is what all eleven Beethoven instruments can
    # reach between velocity 20 and 127 (music/tools/dynamic_tables.json): about -15 .. +3 dB
    "levels_db": {"ppp": -17.0, "pp": -14.5, "p": -11.0, "mp": -8.0, "mf": -5.0, "f": -1.0, "ff": 3.0, "fff": 5.0},
    "dynamics": {
        "default_level": "mf",               # a part with no dynamic mark at all
        "hairpin_step_db": 3.0,              # a hairpin that leads to no mark changes the level by this much
        "text_step_db": 4.0,                 # the same for "cresc." / "dimin."
        "lookahead_qn": 2.0,                 # a mark this soon after a hairpin's end is its target
        "open_max_qn": 32.0,                 # "cresc." / "dim." (the words) run on to the next mark in their
                                             # direction when it is at most this far from where they begin ...
        "open_default_qn": 8.0,              # ... else one step, over the written span or this long
        "piu_step_db": 2.0,                  # "più f" / "più p": a step from the current level
        # an entry after this much rest with no dynamic of its own takes the ensemble's level (the median of the
        # other sounding parts) when that differs from its stale level by more than the tolerance; null = off
        "entry": {"rest_qn": 8.0, "tolerance_db": 3.0, "min_parts": 2},
        "accent_db": {"sf": 5.0, "sfz": 6.0, "fz": 5.0, "rfz": 4.0, "fp": 0.0, "sfp": 5.0,
                      "accent": 3.0, "marcato": 4.5, "staccatissimo": 1.0, "tenuto": 0.5},
        "fp_attack": "f", "fp_after": "p",   # fp: the attack at f (or louder if the passage already is), then p
        "accent_hold_s": 0.10,               # sf / fp on a held note: the level is held this long (the attack speaks)
        "accent_fall_s": 0.18,               # ... then falls back over this time
        "accent_long_s": 0.30,               # notes shorter than this take the accent as plain velocity
        "expr_min_s": 0.35,                  # a held note this long follows a hairpin with its expression curve
        "expr_step_qn": 1.0,                 # spacing of the curve's points inside a ramp
        "expr_max_points": 12,
        "grace_db": -1.5,                    # grace notes are a little lighter than their main note
        # a short stroke whose short samples (staccato / spiccato) stay this far under its level even at their
        # loudest is played marcato instead, when the instrument has one and it comes at least marcato_gain_min_db
        # closer. The violins' spiccato ends 3.5 dB under ff: their loud short notes fell behind the violas'.
        "marcato_above_db": 1.0,
        "marcato_gain_min_db": 0.5,
    },
    "articulation": {
        "gate": 0.88,                        # an unslurred note sounds for this share of its written length ...
        "max_gap_s": 0.12,                   # ... but the silence after it is never longer than this
        "staccato_gate": 0.5,
        "portato_gate": 0.6,                 # a staccato dot under a slur: connected, then short
        "tenuto_gate": 1.0,
        # short unslurred notes: soft sustain samples bloom too slowly to reach their mark (perform/response.json,
        # measured). A note that sounds for less than the instrument's measured limit, and at most `short_max_s`,
        # is played with the short articulation; a longer one keeps its sustain and is raised by the measured
        # shortfall, at most `short_boost_max_db`.
        "short_max_s": 0.25,
        "short_boost_max_db": 6.0,
    },
    "tremolo": {"measured_max_hz": 14.0},    # stem tremolo slower than this many strokes per second is written out
    "trill": {"rate_hz": 11.0, "start": "main", "min_notes": 3},
    "grace": {"max_s": 0.09, "share_of_previous": 0.5, "slur_to_main": True},
    "chords": {"break_s": 0.07, "keep_top": 2},     # a chord beyond the section's polyphony: low notes before the beat
    "fermata": {"factor": 2.0, "pause_s": 0.25},
    # a tempo word with no metronome mark: rit. / rall. slow to this share of the tempo ("poco rit." to less),
    # accel. speeds up to it, over the word's dashes or until the next tempo entry
    "tempo_rules": {"rit_to": 0.8, "poco_rit_to": 0.88, "accel_to": 1.2, "ramp_default_qn": 8.0},
    "unnotated": "skip",                     # spans no voice notates take no time
    "humanize": {"timing_ms": 6.0, "level_db": 0.5, "share_of_gap": 0.08,
                 "by_family": {"percussion": {"timing_ms": 4.0}, "woodwinds": {"timing_ms": 5.0}}},
    # how a family's two-player staff and its overflow are played (a part may override any of these)
    "families": {
        "woodwinds": {"a2": "double"},       # a2 = two events (the engine gives each player his own take)
        "brass": {"a2": "players"},          # a2 = one event with params.players = 2 (the section model)
        "strings": {"chords": "break", "overflow": "drop_octave_double"},
        "percussion": {},
    },
    "parts": {},
    "units": {},
}


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load(path: Path | str | None = None, over: dict | None = None) -> dict:
    s = copy.deepcopy(DEFAULTS)
    if path:
        s = merge(s, json.loads(Path(path).read_text(encoding="utf-8")))
    if over:
        s = merge(s, over)
    return s
