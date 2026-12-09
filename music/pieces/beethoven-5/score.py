"""Beethoven 5, the score step: each unit's imported score plus interpretation.json -> that unit's events.

    python music/pieces/beethoven-5/score.py [mvt1 mvt2]        (or: python music/vo.py score beethoven-5)

Everything is done by the performance engine (music/perform); this piece only supplies data:
  import.json           how the Mutopia files are read (staff -> part, octaves the notation does not carry)
  units/<u>/score.json  the imported score (re-import: python music/perform/importers/lilypond.py beethoven-5)
  interpretation.json   how it is played (instruments, Beethoven's tempi, fermatas, errata)
Writes units/<u>/events.json and performance.json (git-ignored: regenerated here in seconds, byte for byte) and
units/<u>/score_report.json (committed: every decision and the checks). Exits 1 if a unit is not ok.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))                      # music/

from perform.piece import write_units  # noqa: E402

if __name__ == "__main__":
    reports = write_units(HERE, only=sys.argv[1:] or None)
    sys.exit(0 if all(r["ok"] for r in reports.values()) else 1)
