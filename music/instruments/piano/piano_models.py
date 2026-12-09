"""The sample sets of the newer pianos: what is in them, their calibration files and their cached audio.

  kawai     VCSL "Chordophones/Zithers/Grand Piano, Kawai" (CC0): a Kawai grand from the player's seat, 16-bit
            44.1 kHz stereo, key held with the pedal UP, recorded at its natural level (not normalised).
            Sustains v1..v4 on 38 keys (minor thirds A0..C3 and C6..C8, whole tones C3..B5), Releases v2..v4 on 30.
            v1 (ppp) is not used: it peaks at -44 dBFS (8 bits of a 16-bit file) with the noise 30 dB under the note.
            The file named A#-1 sounds A0 (measured 109 cents under A#0).
  upright   A Knight upright sampled by Simon Dalzell (Ivy Audio), 24-bit 44.1 kHz stereo, pedal up, natural level.
            VCSL "Upright Piano, Knight" (CC0): Sustains vl1 and vl2 on 45 keys (every whole tone A0..B7, and C8),
            a release for each of them. VSCO 2 CE "Keys/Upright Piano" (CC0) is the same session on every OTHER of
            those keys in three dynamics: its dyn2 and dyn3 are the VCSL vl1 and vl2 files, its dyn1 is a softer
            layer VCSL does not have. Here: layer 1 = VSCO dyn1 (23 keys), 2 = VCSL vl1, 3 = VCSL vl2.

File names in both sets are an octave under the standard (C4 = 60) names; the keys below are sounding MIDI keys.
Sample id: "<set>/<key>/vl<layer>", set = sus | rel. Calibration: calibration_<model>.json (piano_calib2.py).
"""
from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core.paths import library  # noqa: E402
from core.theory import name_to_midi  # noqa: E402

import piano_cache as PC  # noqa: E402

HERE = Path(__file__).resolve().parent
_Z = "Chordophones/Zithers"

MODELS = {
    "kawai": {
        "source": "VCSL Grand Piano, Kawai (CC0)",
        "layers": [2, 3, 4],
        # the string bank of the pedal ring: inharmonicity as measured on this piano, open-string decay of a grand
        "ring": {"seed": 21, "B": [[21, 1.9e-4], [33, 1.5e-4], [45, 1.2e-4], [57, 2.2e-4], [69, 5e-4], [81, 1.4e-3],
                                   [93, 4.5e-3], [108, 1.5e-2]],
                 "t60": [[21, 9.0], [45, 7.0], [69, 4.0], [93, 1.5], [108, 0.8]],
                 "fmax": 7000.0, "tilt": 1.0, "mistune_cents": 3.0},
    },
    "upright": {
        "source": "Knight upright by Simon Dalzell: VCSL Upright Piano, Knight + VSCO 2 CE Keys/Upright Piano (CC0)",
        "layers": [1, 2, 3],
        # C8: its three strings are 19..36 cents apart from each other in every layer (four peaks within 6 dB of
        # each other around the first partial). There is no pitch to tune; the key is played from B7.
        "exclude": ["sus/108/vl1", "sus/108/vl2", "sus/108/vl3"],
        "ring": {"seed": 22, "B": [[21, 7e-4], [25, 4.1e-4], [37, 2.2e-4], [49, 1.9e-4], [57, 3.4e-4], [69, 6.8e-4],
                                   [81, 1.8e-3], [93, 6.5e-3], [108, 2e-2]],
                 "t60": [[21, 6.0], [45, 4.5], [69, 2.5], [93, 1.0], [108, 0.6]],
                 "fmax": 7000.0, "tilt": 1.0, "mistune_cents": 5.0},
    },
}


def sample_id(s: dict) -> str:
    return f"{s['set']}/{s['key']}/vl{s['vl']}"


def inventory(model: str) -> list[dict]:
    """Every recording used: {"set": sus|rel, "key", "vl", "lib", "file" (relative to the library root)}."""
    out = []

    def add(sset, key, vl, lib, rel):
        out.append({"set": sset, "key": int(key), "vl": int(vl), "lib": lib, "file": rel})
    if model == "kawai":
        root = library("vcsl") / _Z / "Grand Piano, Kawai"
        for sub, tag, sset in (("Sustains", "sus", "sus"), ("Releases", "rel", "rel")):
            for f in sorted((root / sub).glob("*.wav")):
                m = re.match(rf"GPiano_{tag}_([A-G]#?-?\d)_v(\d)_rr1_Player\.wav$", f.name)
                if not m or int(m.group(2)) not in MODELS[model]["layers"]:
                    continue
                key = 21 if m.group(1) == "A#-1" else name_to_midi(m.group(1)) + 12
                add(sset, key, m.group(2), "vcsl", f"{_Z}/Grand Piano, Kawai/{sub}/{f.name}")
    elif model == "upright":
        root = library("vcsl") / _Z / "Upright Piano, Knight"
        for f in sorted((root / "Sustains").glob("*.wav")):
            m = re.match(r"Player_vl(\d)_rr1_([A-G]#?-?\d)\.wav$", f.name)
            if m:
                add("sus", name_to_midi(m.group(2)) + 12, int(m.group(1)) + 1, "vcsl",
                    f"{_Z}/Upright Piano, Knight/Sustains/{f.name}")
        for f in sorted((root / "Releases").glob("*.wav")):
            m = re.match(r"Player_rel_rr1_([A-G]#?-?\d)\.wav$", f.name)
            if m:
                add("rel", name_to_midi(m.group(1)) + 12, 0, "vcsl", f"{_Z}/Upright Piano, Knight/Releases/{f.name}")
        root = library("vsco2ce") / "Keys" / "Upright Piano"
        chart = {}
        for line in (root / "MappingChart.txt").read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"(\d+)=(\d+)", line.strip())
            if m:
                chart[int(m.group(1))] = int(m.group(2))
        for f in sorted(root.glob("Player_dyn1_rr1_*.wav")):
            add("sus", chart[int(f.stem[-3:])], 1, "vsco2ce", f"Keys/Upright Piano/{f.name}")
    else:
        raise KeyError(model)
    return out


def calib_path(model: str) -> Path:
    return HERE / f"calibration_{model}.json"


@lru_cache(maxsize=None)
def calibration(model: str) -> dict:
    p = calib_path(model)
    if not p.exists():
        raise FileNotFoundError(f"{p} missing: run python music/instruments/piano/piano_calib2.py {model}")
    return json.loads(p.read_text(encoding="utf-8"))


_MM: dict[tuple[str, str], np.ndarray] = {}
SPEC_KEYS = ("set", "key", "vl", "lib", "file", "tune_cents", "onset", "side_gain", "fund_fix", "noise_fc", "hp")   # what a cache file is made from


def _spec(model: str, sid: str) -> dict:
    c = calibration(model)["samples"][sid]
    return {k: c[k] for k in SPEC_KEYS}


def load(model: str, sid: str) -> np.ndarray:
    """Memory-mapped, pre-tuned 48 kHz stereo float32 recording for a sample id (e.g. 'sus/60/vl3')."""
    a = _MM.get((model, sid))
    if a is None:
        a = _MM[(model, sid)] = np.load(PC.build_sample(model, _spec(model, sid)), mmap_mode="r")
    return a


def load_ring(model: str, sid: str) -> np.ndarray:
    """Memory-mapped sympathetic ring of a sustain recording (float16 stereo at piano_cache.RING_SR)."""
    a = _MM.get((model, "ring:" + sid))
    if a is None:
        a = _MM[(model, "ring:" + sid)] = np.load(PC.build_ring(model, _spec(model, sid), MODELS[model]["ring"]),
                                                  mmap_mode="r")
    return a
