"""Checks for trumpet_solo and trumpet_muted (both mutes). test_trumpets.py runs this file in a second process
while it tests the section, then adds its rows to the report.

    python music/instruments/trumpets/trumpets_solo_checks.py [--rows FILE] [--only solo straight harmon]

Writes solo_measurements.json (the tables the README quotes) when all three run.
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
from core.analysis import measure_f0  # noqa: E402
from core.events import NoteEvent as N  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

from trumpets_solo import MUTED_RANGE, SOLO_RANGE, TrumpetMuted, TrumpetSolo, colour  # noqa: E402
from trumpets_voice_checks import Prefixed, band_share, body, voice_checks  # noqa: E402

MEAS_PATH = HERE / "solo_measurements.json"
# what a mute does to the spectrum, against the open trumpet at the same pitch and velocity (dB, band share)
STRAIGHT_BANDS = [(0.0, 1000.0, -30.0, -3.0), (2000.0, 8000.0, 3.0, 25.0)]
HARMON_BANDS = [(600.0, 1600.0, -40.0, -8.0), (2000.0, 8000.0, 2.0, 30.0)]


def own_colour(P: Prefixed, name: str, limit: float) -> dict:
    """A recording played at its own key and its own dynamic keeps its colour: band shares of the note against the
    prepared recording (six bands), and the largest per-partial gain the timbre filter applies there. (The filter
    removes 1 - keep of the recording's deviation from the model: 70 % on the open trumpet, 15 % on the mutes; and
    where the recording swells, the timbre is levelled with the level.)"""
    col = colour(name)
    inst = TrumpetSolo() if name == "open" else TrumpetMuted(mute=name)
    edges = [0, 500, 1000, 2000, 4000, 8000, 24000]
    worst, gmax = 0.0, 0.0
    n_used = 0
    for t in col.takes:
        if (name == "open" and t.key % 4) or col.choose(t.key, t.s) is not t:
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


def run(rep: Report, only: tuple = ("solo", "straight", "harmon")) -> dict:
    out = {}
    solo = TrumpetSolo()
    if "solo" in only:
        # like_max: the open trumpet has one recording per note and dynamic. Repeated short notes take turns between
        # the recordings of neighbouring semitones, all moved onto the same spectrum: they are not one recording
        # twice (1.00), but they are very alike (0.97 to 0.98 measured; a section's real round robins: 0.75)
        m = voice_checks(rep, TrumpetSolo, "trumpet_solo", *SOLO_RANGE, desks=1, firm_ms=40.0, jump_oct=0.45, like_max=0.99)
        m["own_colour"] = own_colour(Prefixed(rep, "trumpet_solo"), "open", 6.0)
        out["trumpet_solo"] = m
    for mute, bands, jump in (("straight", STRAIGHT_BANDS, 0.45), ("harmon", HARMON_BANDS, 0.75)):
        if mute not in only:
            continue
        tag = f"trumpet_muted {mute}"
        m = voice_checks(rep, TrumpetMuted, tag, *MUTED_RANGE, params={"mute": mute}, options={"mute": mute}, desks=3,
                         open_ref=solo, colour_bands=bands, firm_ms=45.0, jump_oct=jump)
        m["own_colour"] = own_colour(Prefixed(rep, tag), mute, 4.0)
        out[tag] = m
    if "straight" in only:
        P = Prefixed(rep, "trumpet_muted")
        inst = TrumpetMuted()
        try:
            inst.render([N(70, 0.0, 0.5, 90, "sustain", params={"mute": "cup"})])
            P.check("params.mute = 'cup' is refused (straight and harmon exist)", False, False, "PlayabilityError")
        except PlayabilityError:
            P.check("params.mute = 'cup' is refused (straight and harmon exist)", True, True, "PlayabilityError")
        a = inst.render([N(70, 0.0, 1.0, 90, "sustain")], seed=1)
        b = inst.render([N(70, 0.0, 1.0, 90, "sustain", params={"mute": "straight"})], seed=1)
        c = inst.render([N(70, 0.0, 1.0, 90, "sustain", params={"mute": "harmon"})], seed=1)
        P.check("the straight mute is the default", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
        P.check("the harmon mute is another sound", not np.array_equal(a, c), not np.array_equal(a, c))
        # both mutes in one line, note by note
        y = inst.render([N(70, 0.0, 0.5, 90, "sustain"), N(72, 0.5, 0.5, 90, "sustain", params={"mute": "harmon"})], seed=1)
        ok = abs(measure_f0(y, midi_to_hz(72), t0=0.6, t1=0.95)["cents"]) <= 5.0
        P.check("the mute may change from note to note", ok, ok)
    if set(only) >= {"solo", "straight", "harmon"}:
        MEAS_PATH.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    argv = sys.argv[1:]
    only = tuple(argv[argv.index("--only") + 1:]) if "--only" in argv else ("solo", "straight", "harmon")
    only = tuple(o for o in only if not o.startswith("--"))
    rep = Report("trumpet_solo, trumpet_muted")
    run(rep, only)
    if "--rows" in argv:
        Path(argv[argv.index("--rows") + 1]).write_text(json.dumps(rep.rows, default=str), encoding="utf-8", newline="\n")
        ok = rep.finish(None, exit=False)
        sys.exit(0 if ok else 1)
    rep.finish(None)
