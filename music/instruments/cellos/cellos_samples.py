"""Inventory of the VSCO 2 CE cello-section samples used by the `cellos` instrument.

The key mapping comes from the library's own SFZ files (pitch_keycenter); the dynamic layer and round robin
come from the file names (`_v1_` = soft, `_v2_`/`_v3_` = loud, `_RR1/_RR2` or `_1/_2` = round robin).
File names are one octave LOW against MIDI (susvib_C1 sounds C2 = 36): we never use the names for pitch.

    for s in inventory(): print(s.art, s.path.name, s.root, s.layer, s.rr)
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.paths import library  # noqa: E402
from core.sfz import parse_sfz  # noqa: E402

# articulation family -> SFZ file (the KS file CelloEns-KS.sfz lists the same four folders:
# susvib, trem, spic, pizzT; CelloEnsSusVib-Quiet.sfz is the susvib v1 subset)
SFZ = {
    "sus": "CelloEnsSusVib.sfz",
    "trem": "CelloEnsTrem.sfz",
    "spic": "CelloEnsSpic.sfz",
    "pizz": "CelloEnsPizz.sfz",
}
SUBFOLDER = {"sus": "susvib", "trem": "trem", "spic": "spic", "pizz": "pizzT"}


@dataclass(frozen=True)
class SampleInfo:
    fam: str          # sus | trem | spic | pizz
    path: Path
    root: int         # MIDI key the sample sounds on (SFZ pitch_keycenter)
    layer: str        # "p" (soft recording) or "f" (loud recording)
    rr: int           # round-robin index, 0-based

    @property
    def key(self) -> str:
        """Stable id used in calibration.json: '<fam>/<file name>'."""
        return f"{self.fam}/{self.path.name}"


def _layer_rr(name: str) -> tuple[str, int]:
    m = re.search(r"_v(\d)_(?:RR)?(\d)\.wav$", name, re.IGNORECASE)
    if not m:
        raise ValueError(f"unexpected sample name {name}")
    v, r = int(m.group(1)), int(m.group(2))
    return ("p" if v == 1 else "f"), r - 1


@lru_cache(maxsize=1)
def inventory() -> tuple[SampleInfo, ...]:
    lib = library("vsco2ce")
    out: dict[str, SampleInfo] = {}
    for fam, sfz in SFZ.items():
        for r in parse_sfz(lib / sfz):
            layer, rr = _layer_rr(r.sample.name)
            s = SampleInfo(fam, r.sample, int(r.root), layer, rr)
            out.setdefault(s.key, s)    # each file once (the SFZ lists every file once anyway)
    return tuple(sorted(out.values(), key=lambda s: (s.fam, s.root, s.layer, s.rr)))


if __name__ == "__main__":
    for s in inventory():
        print(f"{s.fam:5s} {s.root:3d} {s.layer} rr{s.rr} {s.path.name}  exists={s.path.exists()}")
