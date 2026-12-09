"""The recordings of the recorders folder: inventory, and the measurements every take carries (calibration.json).

Source (CC0): VCSL "Aerophones/Edge-blown Aerophones/Baroque <Soprano|Alto|Tenor|Bass> Recorder/<Sustain|SusVib|
Staccato>/<Sop|Alt|Ten|Bass>Recorder_<Sus|SusVib|Stac>_<note>_rr1_Main.wav": 48 kHz, 16 bit, stereo, ONE dynamic and
ONE take per note, a note every whole tone (roughly).

Measured (recorders_calib.py, README "What the recordings are"):
  * every file sounds ONE OCTAVE ABOVE ITS NAME (soprano "C4" is C5 = 523 Hz, bass "F2" is F3 = 175 Hz);
  * the consort is at A = 440, not 415: averaged over the whole note every sustain lies within -0.6 .. +1.9 cents of
    equal temperament at 440, the staccatos within -5 .. +22;
  * inside a note the pitch follows the breath: it starts up to 55 cents flat and wanders 3 cents (sd, median);
  * the two channels are NOT one stereo picture: their correlation runs from -0.89 to +0.98 and their levels differ
    by up to 16 dB from note to note (a nearly pure tone in a room: each microphone sits in its own pattern of
    nodes). The instrument uses ONE channel of every file (calibration.json "ch"): for a sustain the channel of its
    steadiest window, for a short note the louder one.

The SusVib takes are not played: they are measured for the optional vibrato (rate, depth, how level follows pitch).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.paths import library
from core.theory import name_to_midi

HERE = Path(__file__).resolve().parent
CAL = HERE / "calibration.json"
DIR = ("Aerophones", "Edge-blown Aerophones")
OCTAVE = 12                      # sounding = file name + 12 (measured on every file)
SETS = {                         # size -> (folder, file prefix)
    "soprano": ("Baroque Soprano Recorder", "SopRecorder"),
    "alto": ("Baroque Alto Recorder", "AltRecorder"),
    "tenor": ("Baroque Tenor Recorder", "TenRecorder"),
    "bass": ("Baroque Bass Recorder", "BassRecorder"),
}
ARTS = {"sus": ("Sustain", "Sus"), "stac": ("Staccato", "Stac"), "vib": ("SusVib", "SusVib")}


@dataclass(frozen=True)
class Take:
    key: str          # "tenor/sus/TenRecorder_Sus_C3_rr1_Main"
    path: str
    size: str         # soprano | alto | tenor | bass
    art: str          # sus | stac | vib
    pitch: int        # nominal sounding MIDI note (file name + 12)


def _note(name: str) -> int:
    return name_to_midi(re.search(r"_([A-G]#?\d)_rr", name).group(1)) + OCTAVE


@lru_cache(maxsize=1)
def all_takes() -> tuple[Take, ...]:
    root = library("vcsl").joinpath(*DIR)
    out: list[Take] = []
    for size, (folder, prefix) in SETS.items():
        for art, (sub, tag) in ARTS.items():
            d = root / folder / sub
            if not d.is_dir():          # the soprano has no SusVib
                continue
            for p in sorted(d.glob(f"{prefix}_{tag}_*_rr1_Main.wav"), key=lambda p: (_note(p.name), p.name)):
                out.append(Take(f"{size}/{art}/{p.stem}", str(p), size, art, _note(p.name)))
    return tuple(out)


def takes(size: str, art: str) -> list[Take]:
    return [t for t in all_takes() if t.size == size and t.art == art]


@lru_cache(maxsize=1)
def calibration() -> dict:
    return json.loads(CAL.read_text(encoding="utf-8"))


def cal(take: Take) -> dict:
    return calibration()["takes"][take.key]
