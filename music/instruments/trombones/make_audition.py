"""Render the trombone auditions (CONTRACT section 7). Run from the repo root:

    python music/instruments/trombones/make_audition.py              the one-player ids and the trio (tag v1)
    python music/instruments/trombones/make_audition.py trombones    the section id (tag v3)
    python music/instruments/trombones/make_audition.py all

The section id `trombones`: core.audition.default_audition (scale, staccato run, D minor chord, crescendo pp->ff on
one note, the leitmotif legato) followed by the trombone writing The Tithe asks for:
  chorale pp    dark three-voice chorale (i - iv6 - V - i), voice-led legato, vel 38..46
  low marcato   menacing D2/D3 octave accents (bass trombone + tenor), vel 112
  heroic a3     the leitmotif head ff in unison a3 (params.players = 3), vel 118
  ff chord      D minor ff with a swell (expr) into the release

trombone_alto, trombone_tenor, trombone_bass (one player each): the default audition, then what the finale of
Beethoven's Fifth asks of that player, on the part's own notes:
  ff tongued    repeated quarter notes at the finale's tempo (half note = 84), ff
  accents       marcato half notes, ff
  part range    the part's range from its lowest to its highest note, ff: every register, the transposed top
  soft line     the same notes p, legato

trombone_trio (the three ids together, dry sum, each centred): written for this audition in the finale's key and style
  chorale       eight chords in C major, three parts, p rising to mf and back, legato
  swell         one C major chord, pp to ff and back
  fanfare       ff: three rising chords, a dotted fanfare, accented chords, a held last chord
  octaves       C in three octaves, ff, then a scale in octaves

Writes audition/<id>_<tag>.wav, _dry.wav (git-ignored), .png, .json.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from core.registry import create  # noqa: E402
from core.theory import LEITMOTIF_HEAD  # noqa: E402

VERSION = "v3"            # the section id
SOLO_VERSION = "v1"       # the one-player ids and the trio
SOLO_IDS = ("trombone_alto", "trombone_tenor", "trombone_bass")
Q = 60.0 / 168.0          # a quarter note in the finale (half note = 84)
# lowest and highest note of each part in the finale (music/pieces/beethoven-5/source/musescore-7878515)
FINALE_RANGE = {"trombone_alto": (56, 77), "trombone_tenor": (48, 69), "trombone_bass": (41, 60)}
C_MAJOR = (0, 2, 4, 5, 7, 9, 11)


def build(inst):
    ev, marks = default_audition(inst, art_short="staccato")
    t = max(e.end for e in ev) + 2.0
    B = SEC_PER_BEAT
    # chorale pp: i - iv6 - V - i in D minor, low close voicing, each voice legato into the next chord
    marks.append((t, "chorale pp"))
    chords = [(50, 57, 65), (50, 58, 67), (49, 57, 64), (50, 57, 62)]
    for k, ch in enumerate(chords):
        for p in ch:
            ev.append(NE(p, t + k * 4 * B, 4 * B, 40 + 3 * (k % 2), "legato", track="chorale"))
    t += 16 * B + 2.0
    # low marcato accents: D2+D3 octaves (bass trombone + 2nd tenor), quarter, rest, quarter, quarter...
    marks.append((t, "low marcato"))
    for k, beat in enumerate((0, 2, 3, 4, 6, 7, 8)):
        ev.append(NE(38, t + beat * B, 0.9 * B, 112, "marcato"))
        ev.append(NE(50, t + beat * B, 0.9 * B, 108, "marcato"))
    t += 10 * B + 1.5
    # heroic a3: the leitmotif head in unison, ff, legato
    marks.append((t, "heroic a3"))
    for (p, sb, lb) in LEITMOTIF_HEAD:
        ev.append(NE(p, t + sb * B, lb * B, 118, "legato", params={"players": 3}))
    ev.append(NE(62, t + 4 * B, 4 * B, 118, "legato", params={"players": 3}))
    t += 8 * B + 1.5
    # ff chord with a swell into the cut-off
    marks.append((t, "ff chord swell"))
    for p in (50, 57, 65):
        ev.append(NE(p, t, 8 * B, 127, "sustain", expr=[[0.0, 0.8], [3.5, 0.95], [4.6, 1.0], [5.0, 1.0]]))
    return ev, marks


def build_solo(inst):
    """One player: the default audition, then the finale's writing on the part's own notes."""
    ev, marks = default_audition(inst, art_short="staccato")
    t = max(e.end for e in ev) + 1.5
    lo, hi = FINALE_RANGE[inst.id]
    notes = [p for p in range(lo, hi + 1) if (p - 60) % 12 in C_MAJOR]
    tonic = min((p for p in notes if p % 12 == 0), key=lambda p: abs(p - (lo + hi) / 2))
    # ff tongued: repeated quarters and a dotted figure on the tonic and the fifth
    marks.append((t, "ff tongued"))
    for p in (tonic, tonic + 7 if tonic + 7 <= hi else tonic - 5):
        for dur in (1, 1, 1, 1, 1.5, 0.5, 1, 1):
            ev.append(NE(p, t, dur * Q * 0.92, 121, "sustain" if dur > 0.5 else "staccato"))
            t += dur * Q
    t += 1.2
    # accents: marcato half notes
    marks.append((t, "accents"))
    for p in (tonic, tonic + 4, tonic + 7 if tonic + 7 <= hi else tonic - 5, tonic):
        ev.append(NE(p, t, 2 * Q * 0.95, 124, "marcato"))
        t += 2 * Q
    t += 1.2
    # the part's range, ff: half notes from the lowest to the highest note of the part
    marks.append((t, "part range ff"))
    for p in notes:
        ev.append(NE(p, t, 2 * Q * 0.95, 121, "sustain"))
        t += 2 * Q
    t += 1.2
    # the same notes p, slurred in groups of four
    marks.append((t, "soft line"))
    for k, p in enumerate(notes):
        ev.append(NE(p, t, 2 * Q if k % 4 != 3 else 2 * Q * 0.9, 56, "legato"))
        t += 2 * Q
    return ev, marks


class Trio:
    """The three one-player ids as one thing to audition: every event names its player (`instrument`); the
    result is the plain sum of the three dry renders (each centred, no seats)."""
    id = "trombone_trio"

    def __init__(self):
        self.players = {sid: create(sid) for sid in SOLO_IDS}

    def render(self, events, seed: int = 0):
        parts = [self.players[sid].render([e for e in events if e.instrument == sid], seed=seed + k)
                 for k, sid in enumerate(SOLO_IDS)]
        n = max(len(p) for p in parts)
        out = np.zeros((n, 2), dtype=np.float64)
        for p in parts:
            out[: len(p)] += p
        return out.astype(np.float32)


def build_trio():
    A, T, Bs = SOLO_IDS
    ev, marks = [], []

    def chord(t, dur, pitches, vel, art, **kw):
        for sid, p in zip((A, T, Bs), pitches):
            ev.append(NE(p, t, dur, vel, art, instrument=sid, **kw))

    t = 0.3
    # chorale: I - IV6 - I - V6 - vi6 - V6 - V7 - I in C major (alto, tenor, bass), half notes at 60
    marks.append((t, "chorale"))
    prog = [(64, 60, 48), (65, 60, 45), (67, 64, 48), (67, 62, 47), (69, 64, 48), (67, 62, 47), (65, 59, 43), (64, 60, 48)]
    vels = [56, 60, 66, 70, 78, 72, 64, 58]
    for k, (ch, v) in enumerate(zip(prog, vels)):
        chord(t + 2.0 * k, 2.0 if k < len(prog) - 1 else 3.0, ch, v, "legato")
    t += 2.0 * len(prog) + 1.0 + 1.5
    # swell: one chord pp -> ff -> pp
    marks.append((t, "swell"))
    chord(t, 6.0, (67, 64, 48), 127, "sustain", expr=[[0.0, 0.15], [3.2, 1.0], [3.8, 1.0], [6.0, 0.2]])
    t += 6.0 + 2.0
    # fanfare, ff, half note = 84
    marks.append((t, "fanfare"))
    for ch in ((64, 60, 48), (67, 64, 52), (72, 67, 55)):                     # three rising chords, half notes
        chord(t, 2 * Q * 0.95, ch, 121, "marcato")
        t += 2 * Q
    t += 2 * Q                                                                   # half rest
    for _bar in range(2):                                                        # the dotted fanfare on C major
        for dur, ch in ((1.5, (72, 67, 55)), (0.5, (72, 67, 55)), (1.0, (72, 64, 48)), (1.0, (67, 64, 48))):
            chord(t, dur * Q * 0.92, ch, 121, "sustain" if dur > 0.5 else "staccato")
            t += dur * Q
    for ch in ((71, 67, 50), (71, 65, 43)):                                      # V, V7: accented halves
        chord(t, 2 * Q * 0.95, ch, 124, "marcato")
        t += 2 * Q
    chord(t, 8 * Q, (72, 64, 48), 127, "marcato")                                # the held last chord
    t += 8 * Q + 2.0
    # octaves: C5 / C4 / C3 held, then a scale in octaves, ff
    marks.append((t, "octaves"))
    chord(t, 3.0, (72, 60, 48), 121, "sustain")
    t += 3.4
    for k, st in enumerate((0, 2, 4, 5, 7, 5, 4, 2, 0)):
        chord(t, Q * 2 * 0.95 if k < 8 else 4 * Q, (60 + st, 48 + st, 36 + st), 121, "sustain")
        t += 2 * Q
    return ev, marks


def report(name, tag, meas):
    d = meas["dry"]
    print(f"{name}_{tag}: {meas['seconds']:.1f} s, dry LUFS-I {d['lufs_integrated']:.1f}, M-max {d['lufs_momentary_max']:.1f}, "
          f"peak {d['peak_dbfs']:.1f} dBFS, TP {d['true_peak_dbtp']:.1f}, centroid {d['centroid_hz']:.0f} Hz, "
          f"find_clicks {len(d['clicks'])}, wet trim {meas['wet_trim_db']:.1f} dB")


def main():
    what = [a for a in sys.argv[1:]] or ["solo"]
    if "all" in what:
        what = ["trombones", "solo"]
    if "trombones" in what:
        inst = create("trombones")
        ev, marks = build(inst)
        report("trombones", VERSION, render_audition(inst, ev, marks, HERE / "audition", tag=VERSION))
    names = list(SOLO_IDS) + ["trombone_trio"] if "solo" in what else [w for w in what if w in SOLO_IDS + ("trombone_trio",)]
    for name in names:
        if name == "trombone_trio":
            inst = Trio()
            ev, marks = build_trio()
        else:
            inst = create(name)
            ev, marks = build_solo(inst)
        report(name, SOLO_VERSION, render_audition(inst, ev, marks, HERE / "audition", tag=SOLO_VERSION))


if __name__ == "__main__":
    main()
