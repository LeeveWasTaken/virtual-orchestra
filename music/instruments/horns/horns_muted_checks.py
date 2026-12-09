"""Checks for horn_muted. test_horns.py runs this file in a second process while it tests the section, then adds
its rows to the report.

    python music/instruments/horns/horns_muted_checks.py [--rows FILE]

Writes muted_measurements.json (the tables the README quotes).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR  # noqa: E402
from core.events import NoteEvent as N  # noqa: E402
from core.testkit import Report  # noqa: E402

from horns_muted import MUTED_RANGE, HornMuted, colour  # noqa: E402
from horns_voice_checks import Prefixed, band_share, body, voice_checks  # noqa: E402

MEAS_PATH = HERE / "muted_measurements.json"
# what the mute does to the spectrum against the section's open horn (one player) at the same pitch and velocity:
# the muted recordings carry 5 to 30 dB more above 1 kHz than the same player's open ones at equal loudness, and
# about as much below (muted_calibration.json, "against_open_same_player")
MUTE_BANDS = [(1000.0, 8000.0, 4.0, 45.0)]


class OpenHorn:
    """The section id `horns` with one player: the same player's open horn, as a reference for the mute's colour."""

    def __init__(self):
        from instrument import Horns
        self.inst = Horns()

    def render(self, notes, seed=0):
        return self.inst.render([N(e.pitch, e.start, e.duration, e.velocity, e.articulation, params={"players": 1})
                                 for e in notes], seed=seed)


def own_colour(P: Prefixed, limit: float) -> dict:
    """A recording played at its own key and its own dynamic keeps its colour: band shares of the note against the
    prepared recording (six bands), and the largest per-partial gain the timbre filter applies there. (The filter
    removes 1 - keep = 15 % of the recording's deviation from the model.)"""
    col = colour("mute")
    inst = HornMuted()
    edges = [0, 250, 500, 1000, 2000, 4000, 24000]
    worst, gmax = 0.0, 0.0
    n_used = 0
    for t in col.takes:
        if col.choose(t.key, t.s) is not t:
            continue                # (two recordings of one note at the same effort: only the second is ever played)
        n_used += 1
        y = inst.render([N(t.key, 0.0, 1.6, float(np.clip(t.s * 127, 1, 127)), "sustain")], seed=1)
        x = col.prepared(t).x
        a = body(y, 0.4, 1.5)
        b = x[int(0.5 * SR):int(1.6 * SR)].astype(np.float64)
        for lo, hi in zip(edges[:-1], edges[1:]):
            sa, sb = band_share(a, lo, hi), band_share(b, lo, hi)
            if max(sa, sb) > -25.0:                       # bands that carry something
                worst = max(worst, abs(sa - sb))
        g = col.gains(t, t.key, t.s)
        gmax = max(gmax, float(np.abs(g[t.valid[: len(g)] & (t.rel[: len(g)] > -40)]).max()))
    P.check("a recording at its own key and dynamic keeps its colour: largest band difference", round(worst, 2), worst <= limit,
            f"<= {limit:g} dB", f"six bands, {n_used} recordings; largest gain on a strong partial {gmax:.1f} dB")
    return {"band_difference_db": round(worst, 2), "largest_partial_gain_db": round(gmax, 1)}


def run(rep: Report) -> dict:
    m = voice_checks(rep, HornMuted, "horn_muted", *MUTED_RANGE, desks=4, open_ref=OpenHorn(), colour_bands=MUTE_BANDS,
                     firm_ms=55.0, jump_oct=0.7, hf_split=1500.0, vib_rate=5.0)
    m["own_colour"] = own_colour(Prefixed(rep, "horn_muted"), 4.0)
    out = {"horn_muted": m}
    MEAS_PATH.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    argv = sys.argv[1:]
    rep = Report("horn_muted")
    run(rep)
    if "--rows" in argv:
        Path(argv[argv.index("--rows") + 1]).write_text(json.dumps(rep.rows, default=str), encoding="utf-8", newline="\n")
        ok = rep.finish(None, exit=False)
        sys.exit(0 if ok else 1)
    rep.finish(None)
