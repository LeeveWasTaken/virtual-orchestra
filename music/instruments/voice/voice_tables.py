"""Builds takes.json (committed): the cut points, labels and measurements of every note the voices play.

    python -I music/instruments/voice/voice_tables.py

Reads _work/cuts/<singer>.json (voice_cut.py) for the singers in SOLO and CHOIR and keeps the takes that pass the
gates below. A build never needs the analysis again: the engine reads takes.json and the library's WAV files.
"""
from __future__ import annotations

import json
import site
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
site.addsitedir(site.getusersitepackages())
for _p in (str(HERE), str(HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SOLO = {"f3": "soprano", "f5": "mezzo-soprano", "m3": "tenor", "m8": "bass"}
# the chamber choir: every singer whose straight-tone takes pass the gates sings in the part of their voice type
CHOIR = {"S": ["f1", "f2", "f3", "f4", "f6", "f7", "f9"], "A": ["f5", "f8", "m9"],
         "T": ["m2", "m3", "m7", "m11"], "B": ["m1", "m4", "m5", "m6", "m8", "m10"]}
MIN_SNR = 20.0          # dB between a take's level and its file's noise floor
MIN_CORR = 0.70         # how well the waveforms at the two loop points lie on each other
MAX_LOOP_STEP = 3.0     # dB of level between the loop points (the engine levels what is left)
KEEP = ("id", "file", "singer", "vowel", "ctx", "layer", "midi", "cents", "cents_core", "n0", "c0", "c1", "ls", "le",
        "lcorr", "lcost", "lstep_db", "lk", "raw", "floor", "vib_hz", "vib_cents", "half_range", "onset", "bands")


def passes(t: dict) -> bool:
    return (t["raw"] - t["floor"] >= MIN_SNR and t["lcorr"] >= MIN_CORR and abs(t["lstep_db"]) <= MAX_LOOP_STEP
            and abs(t["cents"]) <= 50.0 and t["le"] - t["ls"] >= 0.11 * 44100)


def main() -> None:
    work = HERE / "_work" / "cuts"
    choir_singers = sorted({s for part in CHOIR.values() for s in part})
    takes, counts = [], {}
    for sg in sorted(set(SOLO) | set(choir_singers), key=lambda s: (s[0], int(s[1:]))):
        rows = json.loads((work / f"{sg}.json").read_text(encoding="utf-8"))
        kept = [t for t in rows if passes(t) and (sg in SOLO or t["layer"] == "s")]
        counts[sg] = {"measured": len(rows), "kept": len(kept),
                      "by_layer": {l: sum(1 for t in kept if t["layer"] == l) for l in "fps"}}
        takes += [{k: t[k] for k in KEEP} for t in kept]
    out = {"format": 1, "source_sr": 44100,
           "about": "VocalSet 1.1 (CC BY 4.0): notes found by pitch tracking. n0: the note's first sample in the file, "
                    "c0..c1: its steady core, ls..le: the loop; midi and cents: the mean pitch over the loop; lk: "
                    "K-weighted level of the core (dB), raw: unweighted, floor: the file's noise floor; layer f, p, s: "
                    "sung forte, piano, straight tone; ctx: long tone, arpeggio or scale; bands: energy below 500 Hz, "
                    "to 1, 2, 4, 8 kHz and above (dB of the core's power).",
           "gates": {"min_snr_db": MIN_SNR, "min_loop_corr": MIN_CORR, "max_loop_step_db": MAX_LOOP_STEP},
           "solo": SOLO, "choir": CHOIR, "counts": counts, "takes": takes}
    (HERE / "takes.json").write_text(json.dumps(out, separators=(",", ":")).replace('},{"id"', '},\n{"id"'),
                                     encoding="utf-8", newline="\n")
    print(len(takes), "takes;", {k: v["kept"] for k, v in counts.items()})


if __name__ == "__main__":
    main()
