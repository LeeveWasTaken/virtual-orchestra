"""Saxophones: soprano, alto, tenor and baritone saxophone and a saxello (a curved soprano), one player each.

Sources (saxophones_calib.py measures every recording into calibration.json; README.md says what each holds):
    tenor_sax, saxello   VCSL (Versilian Community Sample Library, CC0), `Aerophones/Reed Aerophones`: the
                         non-vibrato sustains and the staccatos (the vibrato takes are the measured model of the
                         engine's vibrato and are never played)
    alto_sax             Karoryfer Weresax (CC0): sustains at p and f, two takes each, the condenser microphone.
                         Its staccato is DERIVED: the tongued attack of a sustain, cut short
    baritone_sax         Karoryfer Bear Sax (CC0), a 1926 Conn: sustains at p and f, short notes in four dynamics
                         with three or four takes each, and for its low notes a subtone (its growl is left out)
    soprano_sax          MTG Solo Saxophones (Music Technology Group, Universitat Pompeu Fabra; trimmed and looped
                         by kinwie; CC BY 4.0): two takes per note at ONE dynamic. How its colour follows the
                         dynamic is the saxello's measured tilt; its staccato is derived like the alto's
Every take is re-tuned and loudness-normalised from calibration.json; the playing is the engine's
(saxophones_engine.py): one line, tongued and slurred notes, vibrato, velocity as loudness and colour
(saxophones_timbre.py).

Pitches are SOUNDING pitch. Written above sounding: soprano and saxello a major second (2 semitones), alto a major
sixth (9), tenor a major ninth (14), baritone an octave and a major sixth (21). A part copied from a transposed
score must be moved down by that much first.

    from core.registry import create
    sax = create("tenor_sax")
    audio = sax.render([NoteEvent(58, 0.0, 1.2, 90, "legato"), NoteEvent(61, 1.2, 1.8, 90, "legato")])

Articulations: sustain (tongued), legato (slurred to the previous note of the line when it starts within 40 ms of
that note's end; otherwise tongued), marcato (tongued with an accent), staccato. Baritone only: subtone (the soft,
breathy low register), held; `params.legato` slurs it.
Params (NoteEvent.params):
    vib        vibrato amount 0..1.5 (default 1 = the VCSL vibrato takes; 0 = straight tone). Whatever the amount,
               notes under 0.25 s carry none and it blooms over the first 0.75 s of a note.
    vib_rate   Hz (default tenor and baritone 4.9, alto 5.1, soprano and saxello 5.2).
    vib_delay  seconds before the vibrato begins on a note (default 0.15).
    attack     seconds: a breath entry - no tongue, the tone fades in over this time.
    accent     dB of the marcato accent (default 4).
    detune     cents.
    legato     True = same as articulation "legato".
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(_HERE.parents[1]))
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from saxophones_calib import CAL, resolve  # noqa: E402
from saxophones_engine import SaxEngine, Vibrato  # noqa: E402
from saxophones_timbre import Colour, Take  # noqa: E402

LEVEL_CAL = _HERE / "level_calibration.json"     # measured residuals per take, pitch and colour (saxophones_levelcal.py)
FLIP_MAX = 6.0            # dB: a held take whose strongest harmonic's share moves further than this cracks between two
                          # partials and is left out (calibration.json `flip_db`: the tenor's soft A#5, 14.6 dB;
                          # every other take 0.2-5.7). Its key then plays the loud take at every dynamic.
CRACK_DB = -15.0          # dB: a staccato with this much at HALF its pitch speaks an octave low before it settles
                          # (calibration.json `sub_db`; ten of the baritone's 448, at G#3-C4) and is left out


@lru_cache(maxsize=None)
def _cal() -> dict:
    return json.loads(CAL.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _level_cal() -> dict:
    if not LEVEL_CAL.exists():
        return {}
    return json.loads(LEVEL_CAL.read_text(encoding="utf-8"))


def load_takes(inst: str, style: str, layer_s: dict | None = None, flip_max: float | None = FLIP_MAX,
               crack_db: float | None = None) -> list[Take]:
    """The recordings of one instrument and style ("nv" sustains, "stac", the baritone's "sub" and "growl") as the
    engine's takes. `s` names the layer: 0 for the softer of two recorded dynamics, 1 for the louder (a key with
    one dynamic: by its layer number), or what layer_s says ({layer: s}). Where a take really stands in colour is
    measured (saxophones_timbre.Colour.place). flip_max, crack_db: takes left out (see above; None = none)."""
    lc, tc, ac = (_level_cal().get(k, {}) for k in ("takes", "tune", "att"))
    rows = {k: r for k, r in _cal()["samples"].items() if r["inst"] == inst and r["style"] == style}
    loud_layer = max(r["layer"] for r in rows.values())
    out = []
    for rel, r in sorted(rows.items(), key=lambda kv: (kv[1]["key"], kv[1]["layer"], kv[1]["rr"])):
        if flip_max is not None and r.get("flip_db", 0.0) > flip_max:
            continue
        if crack_db is not None and r["sub_db"] > crack_db:
            continue
        t = Take(rel=rel, path=resolve(rel), style=style, key=int(r["key"]), layer=int(r["layer"]),
                 root=r["key"] + r["cents"] / 100.0, ch=int(r["ch"]), t20=r["t20_s"], t3=r["t3_s"],
                 sus_end=r["sus_end_s"], body_end=r["body_end_s"], length=r["len_s"],
                 harm=np.asarray(r["harm_ch"], dtype=float), snr=np.asarray(r["hsnr_ch"], dtype=float),
                 harm_both=np.asarray(r["harm_db"], dtype=float), k_ch=float(r["k_ch"]),
                 pcurve=np.asarray(r.get("pcurve") or [], dtype=float),
                 pslow=np.asarray(r.get("pslow") or [], dtype=float),
                 s=float(layer_s[r["layer"]]) if layer_s else (1.0 if r["layer"] == loud_layer else 0.0),
                 rr=int(r["rr"]))
        t.resid = {int(p): np.asarray(v, dtype=float) for p, v in lc.get(rel, {}).items()}
        t.tune = {int(p): np.asarray(v, dtype=float) for p, v in tc.get(rel, {}).items()}
        t.att = {int(p): np.asarray(v, dtype=float) for p, v in ac.get(rel, {}).items()}
        t.pfix = np.asarray(_level_cal().get("scoop", {}).get(rel, []), dtype=float)
        out.append(t)
    return out


class _Sax(SaxEngine):
    source = ""                   # the instrument's name in calibration.json
    tilt_from = ""                # the instrument whose measured tilt is used, if not its own
    layer_s: dict | None = None   # {layer: place on the colour axis} of the sustains (None: soft 0, loud 1)
    stac_layer_s: dict | None = None
    crack_db: float | None = None
    extra: tuple = ()             # (articulation, style, s of its one layer, flip_max, reach): sets of their own

    def __init__(self, **options):
        super().__init__(**options)
        tilt = _cal()["tilt"][self.tilt_from or self.source]
        kw = (tilt["amp_db"], tilt["pivot_hz"], tilt["width_oct"])
        self.takes_sus = load_takes(self.source, "nv", self.layer_s)
        self.takes_stac = load_takes(self.source, "stac", self.stac_layer_s or self.layer_s, crack_db=self.crack_db)
        bright = _level_cal().get("bright") if self.bright_cal else None
        self.colour_sus = Colour(self.takes_sus, *kw, bright=bright if self.bright_held else None)
        self.colour_stac = Colour(self.takes_stac, *kw, bright=bright)
        self.sets = {}
        for art, style, s, flip_max, reach in self.extra:
            takes = load_takes(self.source, style, {1: s}, flip_max)
            self.sets[art] = (takes, Colour(takes, *kw, reach=reach))


class TenorSax(_Sax):
    """Sounding Ab2-E6: the keyed range Ab2-E5 (written Bb3-F#6) and the altissimo octave above it, which the
    library's player recorded too. Recordings every whole tone: no note is more than a semitone from its recording."""
    id = "tenor_sax"
    name = "Tenor saxophone (VCSL non-vibrato + staccato), sounding pitch: a major ninth below written"
    source = "tenor"
    ranges = {"sustain": (44, 88), "legato": (44, 88), "marcato": (44, 88), "staccato": (44, 88)}
    # the library's vibrato takes (calibration.json): 4.93 Hz, 9.3 cents in the median (low 8.2, middle 7.9,
    # high 10.0); half depth 0.49 s and 90 % of it 0.77 s after the start; level 0.9 dB, brightness 1.3 dB
    vibrato = Vibrato(amount=1.0, rate=4.93, depth=((44, 8.5), (58, 8.5), (70, 9.0), (80, 10.5), (88, 11.0)),
                      am_db=0.9, bright=0.3, delay=0.15, ramp=0.6)


class Saxello(_Sax):
    """Sounding Ab3-E6 (written Bb3-F#6). Recordings every major third (Bb3 .. Bb5, E6): a note is up to two
    semitones from its recording (C#6: three)."""
    id = "saxello"
    name = "Saxello, a curved soprano saxophone (VCSL non-vibrato + staccato), sounding pitch: a major second below written"
    source = "saxello"
    ranges = {"sustain": (56, 88), "legato": (56, 88), "marcato": (56, 88), "staccato": (56, 88)}
    # its vibrato takes: 5.21 Hz, 11.1 cents in the median (4-20); level 0.55 dB, brightness 1.0 dB
    vibrato = Vibrato(amount=1.0, rate=5.21, depth=((56, 10.0), (70, 10.0), (82, 12.0), (88, 13.0)),
                      am_db=0.55, bright=0.2, delay=0.15, ramp=0.6)
    rr_reach = 4                  # recordings lie four semitones apart: the neighbours are the other takes


class AltoSax(_Sax):
    """Sounding Db3-Ab5 (written Bb3-F6), every note its own recording: p and f, two takes each (Weresax, the
    condenser microphone). No recorded staccato and no vibrato takes: the staccato is the sustain's tongued attack
    cut short, the vibrato the VCSL saxophones' (between the tenor's and the saxello's numbers)."""
    id = "alto_sax"
    name = "Alto saxophone (Karoryfer Weresax), sounding pitch: a major sixth below written"
    source = "alto"
    ranges = {"sustain": (49, 80), "legato": (49, 80), "marcato": (49, 80), "staccato": (49, 80)}
    vibrato = Vibrato(amount=1.0, rate=5.1, depth=((49, 9.0), (62, 9.0), (72, 10.0), (80, 11.0)),
                      am_db=0.7, bright=0.25, delay=0.15, ramp=0.6)
    rr_reach = 0                  # two real takes per key and dynamic: no neighbour is borrowed
    borrow_layer = 1              # Db3 has no steady f take (both crack): it plays D3's
    bright_cal = steady_cal = True


class BaritoneSax(_Sax):
    """Sounding Db2-Ab4 (written Bb3-F6), every note its own recording (Bear Sax, a 1926 Conn). Sustains: one take
    at p and one at f, 7.5 dB apart. Short notes: four recorded dynamics, three or four takes each. Subtone
    (recorded Eb2-E3; Db2 and D2 are the Eb2 take played down): one dynamic, two takes each. The library's growl
    takes are NOT played: they sound a fifth and more above the keys they are mapped to, 20-65 cents from any
    note, and move by 10-45 cents inside a take (saxophones_calib.growl_report, README)."""
    id = "baritone_sax"
    name = "Baritone saxophone (Karoryfer Bear Sax), sounding pitch: an octave and a major sixth below written"
    source = "baritone"
    ranges = {"sustain": (37, 68), "legato": (37, 68), "marcato": (37, 68), "staccato": (37, 68),
              "subtone": (37, 52)}
    SUSTAINED = ("sustain", "legato", "marcato", "subtone")
    vibrato = Vibrato(amount=1.0, rate=4.9, depth=((37, 8.0), (49, 8.5), (61, 9.0), (68, 10.0)),
                      am_db=0.9, bright=0.3, delay=0.15, ramp=0.6)
    rr_reach = 1                  # one take per key and dynamic: the semitone neighbours' are the other takes (the
                                  # key's other dynamic, filtered across a whole layer, kept the attack of its own
                                  # dynamic: a forte tongue on a piano note, and a pitch to match)
    borrow_layer = 1              # F3's f take and F4's p take crack: they play the neighbour's
    d_soft = 0.425                # its two sustain layers are 7.5 dB apart (the tenor's 5): p sits at velocity 54
    disperse = 1.0                # recorded close: its waveform is spread over one period (engine: _disperse)
    bright_cal = bright_held = steady_cal = scoop_cal = True
    nearest = ("staccato",)
    stac_layer_s = {1: -0.5, 2: 0.17, 3: 0.83, 4: 1.5}      # four dynamics, spread evenly about the middle
    crack_db = CRACK_DB
    # the subtone is a soft colour: its one dynamic sits where the soft layer does
    # (a take is moved at most half a layer towards the common colour: Colour.reach)
    extra = (("subtone", "sub", 0.0, FLIP_MAX, 0.5),)

    def reach_of(self, takes):
        return 0.0 if takes[0].style == "sub" else self.rr_reach       # the subtone has two takes of every note

    def fits(self, takes, t, pitch):
        # a neighbour that would have to be moved by more than two recorded dynamics to reach the key's colour is not
        # borrowed (F3's soft take at E3: its second and third harmonics, below the tilt's pivot, are stronger than
        # the whole of E3's tone is bright; so placed it lost 30 dB above 1.5 kHz and no longer moved with velocity)
        if takes is not self.takes_sus or abs(t.key - pitch) < 0.5:
            return True
        return abs(self.colour_sus.place(t, pitch) - t.s) <= 2.0


class SopranoSax(_Sax):
    """Sounding Ab3-E6 (written Bb3-F#6), every note its own recording (MTG Solo Saxophones). The library's "p" and
    "f" are 0.6 dB apart and spectrally alike: they are two takes of ONE dynamic, placed half way between the
    saxello's two layers (where their brightness puts them on its axis), and the colour moves with the dynamic by
    the saxello's measured tilt. Staccato: derived, as on the alto. Vibrato: the saxello's."""
    id = "soprano_sax"
    name = "Soprano saxophone (MTG Solo Saxophones, CC BY 4.0), sounding pitch: a major second below written"
    source = "soprano"
    tilt_from = "saxello"
    layer_s = {1: 0.5, 2: 0.5}
    ranges = {"sustain": (56, 88), "legato": (56, 88), "marcato": (56, 88), "staccato": (56, 88)}
    vibrato = Vibrato(amount=1.0, rate=5.21, depth=((56, 10.0), (70, 10.0), (82, 12.0), (88, 13.0)),
                      am_db=0.55, bright=0.2, delay=0.15, ramp=0.6)
    rr_reach = 1                  # its two takes, then the semitone neighbours'
    bright_cal = steady_cal = True


INSTRUMENTS = {
    "tenor_sax": lambda **kw: TenorSax(**kw),
    "saxello": lambda **kw: Saxello(**kw),
    "alto_sax": lambda **kw: AltoSax(**kw),
    "baritone_sax": lambda **kw: BaritoneSax(**kw),
    "soprano_sax": lambda **kw: SopranoSax(**kw),
}
