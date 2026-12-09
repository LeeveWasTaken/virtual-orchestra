"""Event lists for the auditions and the tests of the small_percussion folder: every sound alone at three
dynamics (with its roll and choke), and one groove per id that uses the sounds together. Seconds, no humanising
(the tests measure the timing)."""
from __future__ import annotations

from core.events import NoteEvent

BPM = 100.0
BEAT = 60.0 / BPM
DYNAMICS = (40, 80, 120)
LONG = {"aux_percussion": {81: 2.6, 46: 1.6, 58: 1.5, 83: 1.0, 68: 1.0, 67: 0.8, 74: 1.0}}   # s after a ringing hit


def demo(inst, t0: float = 0.3) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    """Every key alone: a hit at three dynamics, then its roll (a crescendo and back) and its choke."""
    ev, marks, t = [], [], t0
    gaps = LONG.get(inst.id, {})
    for k in sorted(inst.KEYMAP):
        spec = inst.KEYMAP[k]
        marks.append((t, f"{k} {spec['name'].split(' (')[0]}"))
        gap = gaps.get(k, 0.55)
        for v in DYNAMICS:
            ev.append(NoteEvent(k, t, 0.2, v, "hit"))
            t += gap
        if "choke" in spec["arts"]:
            ev.append(NoteEvent(k, t, 0.35, 100, "choke"))
            t += 0.9
        if "roll" in spec["arts"]:
            ev.append(NoteEvent(k, t, 2.4, 118, "roll", expr=[[0.0, 0.25], [1.5, 1.0], [2.4, 0.45]]))
            t += 2.4 + min(1.6, inst.tail * 0.5)
        t += 0.25
    return ev, marks, t


def _grid(key: int, pattern: str, t0: float, step: float, vel: dict | None = None, art: str = "hit",
          dur: float = 0.1) -> list[NoteEvent]:
    """pattern: one character per step. '.' rest, 'x' medium, 'X' accent, 'o' soft (or the velocities in `vel`)."""
    table = {"x": 82, "X": 104, "o": 56, "g": 36, **(vel or {})}
    return [NoteEvent(key, t0 + i * step, dur, table[c], art) for i, c in enumerate(pattern) if c != "."]


def aux_groove(t0: float = 0.0) -> list[NoteEvent]:
    """12 bars of 4/4 at 100 BPM: a Latin four, an orchestral four, a street four."""
    s16, bar = BEAT / 4, 4 * BEAT
    ev: list[NoteEvent] = []
    # bars 1-4: shaker sixteenths, son clave, cowbell, guiro, agogo, cabasa, maracas
    for b in range(4):
        t = t0 + b * bar
        ev += _grid(82, "XoxoXoxoXoxoXoxo", t, s16)
        ev += _grid(75, "X..X..X...X.X...", t, s16)
        ev += _grid(56, "x...x...x...x.x.", t, s16, vel={"x": 76})
        ev += _grid(74 if b % 2 == 0 else 73, "x.......", t, 2 * s16) + _grid(73, "....x.x.....x.x.", t, s16, vel={"x": 70})
        ev += _grid(67, "..x...x.....x...", t, s16, vel={"x": 80}) + _grid(68, "....x.....x...x.", t, s16, vel={"x": 80})
        if b >= 2:
            ev += _grid(69, "..x...x...x...x.", t, s16, vel={"x": 78}) + _grid(70, "x.x.x.x.x.x.x.x.", t, s16, vel={"x": 60})
    ev.append(NoteEvent(58, t0 + 4 * bar - BEAT, 0.3, 96, "hit"))                       # vibraslap into bar 5
    # bars 5-8: triangle, tambourine, woodblocks, sleigh bells, a ratchet roll and the slapstick
    for b in range(4, 8):
        t = t0 + b * bar
        ev += _grid(79, "x.xx", t, s16, vel={"x": 70}) + _grid(81, "....X...", t, 2 * s16)
        ev += _grid(80, "........x.x.", t, s16, vel={"x": 74}) + _grid(81, "............X...", t, s16, vel={"X": 100})
        ev += _grid(54, "....X.......X...", t, s16) + _grid(55, "..x...x...x...x.", t, s16, vel={"x": 72})
        ev += _grid(76, "x..x..x.", t, s16, vel={"x": 82}) + _grid(77, "........x.x.x..x", t, s16, vel={"x": 82})
        ev += _grid(83, "x.x.x.x.", t, 2 * s16, vel={"x": 66 + 6 * (b - 4)})
    t = t0 + 7 * bar
    ev.append(NoteEvent(54, t + 2 * BEAT, 2 * BEAT, 120, "roll", expr=[[0.0, 0.3], [2 * BEAT, 1.0]]))
    ev.append(NoteEvent(81, t + 2 * BEAT, 2 * BEAT, 110, "roll", expr=[[0.0, 0.3], [2 * BEAT, 1.0]]))
    ev.append(NoteEvent(30, t + 3 * BEAT, BEAT, 110, "roll", expr=[[0.0, 0.5], [BEAT, 1.0]]))
    ev.append(NoteEvent(28, t0 + 8 * bar, 0.2, 120, "hit"))
    # bars 9-12: hi-hat, claps, shaker roll, cowbell; a choked triangle and a ratchet crank to close
    for b in range(8, 12):
        t = t0 + b * bar
        ev += _grid(42, "x.xxx.x.x.xxx.x.", t, s16, vel={"x": 78}) + _grid(44, "..x...x...x...x.", t, s16, vel={"x": 66})
        ev.append(NoteEvent(46, t + 3.5 * BEAT, 0.5 * BEAT, 92, "choke"))
        ev += _grid(39 if b % 2 == 0 else 40, "....X.......X...", t, s16)
        ev += _grid(56, "x.....x...x.....", t, s16, vel={"x": 88}) + _grid(77, "...x.....x...x..", t, s16, vel={"x": 70})
    ev.append(NoteEvent(82, t0 + 11 * bar, 4 * BEAT, 112, "roll", expr=[[0.0, 0.35], [4 * BEAT, 1.0]]))
    ev.append(NoteEvent(83, t0 + 11 * bar, 4 * BEAT, 100, "roll", expr=[[0.0, 0.5], [4 * BEAT, 1.0]]))
    tend = t0 + 12 * bar
    ev += [NoteEvent(81, tend, BEAT, 112, "choke"), NoteEvent(54, tend, 0.2, 116, "hit"),
           NoteEvent(30, tend + BEAT, 0.2, 100, "hit"), NoteEvent(40, tend + 1.5 * BEAT, 0.2, 118, "hit")]
    return sorted(ev, key=lambda e: (e.start, e.pitch))


def hand_groove(t0: float = 0.0) -> list[NoteEvent]:
    """12 bars at 100 BPM: bongos (martillo), congas (tumbao), darbuka (maqsum) with frame drums, cajon."""
    s16, bar = BEAT / 4, 4 * BEAT
    ev: list[NoteEvent] = []
    for b in range(4):                                        # bongos over congas
        t = t0 + b * bar
        ev += _grid(60, "X.x.o.x.X.x.o.x.", t, s16) + _grid(57, ".o...o...o...o..", t, s16) + _grid(61, "......x.......x.", t, s16)
        ev += _grid(62, "x.......x.......", t, s16, vel={"x": 70}) + _grid(63, "......x.......xx", t, s16)
        ev += _grid(66, "....x.......x...", t, s16, vel={"x": 76}) + _grid(64, "..........x.x...", t, s16) + _grid(65, "..x.............", t, s16)
        if b == 3:
            ev.append(NoteEvent(60, t + 3 * BEAT, BEAT, 112, "roll", expr=[[0.0, 0.4], [BEAT, 1.0]]))
    for b in range(4, 8):                                     # darbuka: dum tek . tek dum . tek . ; frame drums under it
        t = t0 + b * bar
        ev += _grid(68, "X.......X.......", t, s16) + _grid(69, "..x...x.....x...", t, s16) + _grid(70, "....o.....o...oo", t, s16)
        ev += _grid(71, "X.......x.......", t, s16, vel={"X": 96, "x": 78}) + _grid(72, "....x.......x...", t, s16, vel={"x": 70})
        ev += _grid(73, "......x.......x.", t, s16, vel={"x": 76}) + _grid(74, "..x.......x.....", t, s16, vel={"x": 64})
        if b == 7:
            ev.append(NoteEvent(69, t + 3 * BEAT, BEAT, 108, "roll", expr=[[0.0, 0.4], [BEAT, 1.0]]))
    for b in range(8, 12):                                    # cajon, with the congas and a frame-drum roll to close
        t = t0 + b * bar
        ev += _grid(75, "X.....x...X.....", t, s16) + _grid(76, "....X..o.o..X..o", t, s16)
        ev += _grid(59, "..x...........x.", t, s16, vel={"x": 66}) + _grid(67, "........x.......", t, s16, vel={"x": 80})
        ev += _grid(66, "..............x.", t, s16) + _grid(64, "......x.........", t, s16, vel={"x": 80})
    ev.append(NoteEvent(71, t0 + 11 * bar + 2 * BEAT, 2 * BEAT, 116, "roll", expr=[[0.0, 0.3], [2 * BEAT, 1.0]]))
    tend = t0 + 12 * bar
    ev += [NoteEvent(75, tend, 0.2, 120, "hit"), NoteEvent(68, tend, 0.2, 116, "hit"), NoteEvent(63, tend, 0.2, 112, "hit")]
    return sorted(ev, key=lambda e: (e.start, e.pitch))


def toms_groove(t0: float = 0.0) -> list[NoteEvent]:
    """8 bars at 100 BPM: a pattern across the four toms, fills high to low, a crescendo roll into the last hit."""
    s16, bar = BEAT / 4, 4 * BEAT
    ev: list[NoteEvent] = []
    for b in range(6):
        t = t0 + b * bar
        ev += _grid(41, "X.....x...X.....", t, s16) + _grid(45, "...x.....x...x..", t, s16, vel={"x": 78})
        ev += _grid(47, "....x.......x...", t, s16, vel={"x": 92}) + _grid(50, "......o.x.....o.", t, s16)
        if b % 2 == 1:                                        # fill: 50 50 47 47 45 45 41 41 in sixteenths, crescendo
            for i, k in enumerate((50, 50, 47, 47, 45, 45, 41, 41)):
                ev.append(NoteEvent(k, t + 2 * BEAT + i * s16, 0.1, 70 + 6 * i, "hit"))
    t = t0 + 6 * bar
    ev.append(NoteEvent(47, t, 4 * BEAT, 110, "roll", expr=[[0.0, 0.2], [4 * BEAT, 0.7]]))
    ev.append(NoteEvent(41, t + 4 * BEAT, 4 * BEAT, 124, "roll", expr=[[0.0, 0.3], [4 * BEAT, 1.0]]))
    tend = t0 + 8 * bar
    ev += [NoteEvent(41, tend, 0.2, 124, "hit"), NoteEvent(47, tend, 0.2, 120, "hit"), NoteEvent(50, tend + 0.5 * BEAT, 0.2, 110, "hit")]
    return sorted(ev, key=lambda e: (e.start, e.pitch))


GROOVES = {"aux_percussion": aux_groove, "hand_drums": hand_groove, "toms": toms_groove}
