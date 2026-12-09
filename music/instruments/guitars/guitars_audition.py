"""Audition content of the guitars folder: what a guitar part is made of, in D minor.

  scale            two octaves of D harmonic minor, up and down
  fingerpicking    Dm - Bb - F - A, the thumb on the bass strings, every string left to ring (params.ring)
  strums           the same chords, down and up strokes (down: all the strings, up: the top ones)
  hammer-ons       the leitmotif with its slurs played as hammer-ons and pull-offs
  mutes            palm-muted eighths on the low strings, staccato chords (acoustic: dead strokes too)
  three dynamics   one phrase (arpeggio, strum, melody) at velocity 40, 80 and 118

guitar_overdrive has its own (overdrive_audition): what a rock band's guitar plays.

  crunch           the Dm - Bb - F - A arpeggio touched (velocity 46: the amplifier stays clean), then the same
                   chords strummed hard (velocity 112: it breaks up)
  power chords     a two-bar riff of root-fifth-octave chords, rhythm sound
  palm mutes       muted sixteenths on the open A string with open power chords on the one
  lead             the leitmotif an octave up with a bend into the A, a pull-off, the leading tone bent into the
                   last D and vibrato on the long notes; a run with hammer-ons; a bend up and back
  three dynamics   the riff at velocity 40, 80 and 118
  one chord        D minor through crunch, rhythm and lead; a power chord with the amplifier's own noise switched on
"""
from __future__ import annotations

from core import SEC_PER_BEAT
from core.events import NoteEvent
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, scale_notes

N = NoteEvent
E8 = SEC_PER_BEAT / 2             # an eighth at 96 bpm

CHORDS = {                        # as a guitarist holds them (sounding pitch, low string first)
    "Dm": [50, 57, 62, 65],
    "Bb": [46, 53, 58, 62, 65],
    "F": [41, 48, 53, 57, 60, 65],
    "A": [45, 52, 57, 61, 64],
}


def _scale(ev, marks, t):
    marks.append((t, "scale"))
    up = scale_notes(50, 74, D_HARMONIC_MINOR)
    seq = up + up[-2::-1]
    for k, p in enumerate(seq):
        ev.append(N(p, t + k * E8 * 0.75, E8 * 0.75, 80 + 10 * (k % 4 == 0), "sustain"))
    return t + len(seq) * E8 * 0.75 + 1.2


def _fingerpicking(ev, marks, t, vel=78, label="fingerpicking"):
    marks.append((t, label))
    for name in ("Dm", "Bb", "F", "A"):
        ch = CHORDS[name]
        bass, top = ch[0], ch[-3:]
        pattern = [bass, top[0], top[2], top[1], ch[1], top[0], top[2], top[1]]
        for k, p in enumerate(pattern):
            ev.append(N(p, t + k * E8, E8, vel + (8 if k in (0, 4) else 0), "sustain", params={"ring": True}))
        t += 8 * E8
    return t + 1.5


def _strums(ev, marks, t, vel=90, label="strums down and up"):
    marks.append((t, label))
    strokes = [(0, "down"), (2, "down"), (3, "up"), (5, "up"), (6, "down"), (7, "up")]     # in eighths
    for name in ("Dm", "Bb", "F", "A"):
        ch = CHORDS[name]
        for i, (k, direction) in enumerate(strokes):
            nxt = strokes[i + 1][0] if i + 1 < len(strokes) else 8
            notes = ch if direction == "down" else ch[-3:]
            v = vel if direction == "down" else vel - 16
            for p in notes:
                ev.append(N(p, t + k * E8, (nxt - k) * E8, v + (6 if k == 0 else 0), "sustain", params={"strum": direction}))
        t += 8 * E8
    for p in CHORDS["Dm"]:
        ev.append(N(p, t, 2.5, vel, "sustain", params={"strum": "down", "strum_ms": 22}))
    return t + 2.5 + 1.2


def _hammers(ev, marks, t, vel=88, label="hammer-ons and pull-offs"):
    marks.append((t, label))
    slurred = {2, 3, 5, 8}                 # A -> Bb (hammer), Bb -> A (pull), G -> F (pull), C# -> D (hammer)
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        ev.append(N(p, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, vel if i not in slurred else vel - 6,
                    "legato" if i in slurred else "sustain"))
    t += 12 * SEC_PER_BEAT + 0.8
    for k, (p, art) in enumerate(((62, "sustain"), (64, "legato"), (65, "legato"), (64, "legato"), (62, "legato"), (60, "sustain"),
                                  (62, "legato"), (57, "sustain"), (58, "legato"), (57, "legato"), (55, "sustain"), (57, "legato"))):
        ev.append(N(p, t + k * E8 * 0.5, E8 * 0.5, vel, art))
    return t + 12 * E8 * 0.5 + 1.2


def _mutes(ev, marks, t, inst):
    marks.append((t, "palm mutes"))
    for bar, p in enumerate((50, 46, 41, 45)):
        for k in range(8):
            ev.append(N(p, t + (bar * 8 + k) * E8 * 0.5, E8 * 0.5, 104 if k % 4 == 0 else 84, "mute"))
            if k % 4 == 0:
                ev.append(N(p + 7, t + (bar * 8 + k) * E8 * 0.5, E8 * 0.5, 96, "mute"))
    t += 32 * E8 * 0.5 + 0.8
    marks.append((t, "staccato"))
    for k, name in enumerate(("Dm", "Dm", "Bb", "Bb", "F", "F", "A", "A")):
        for p in CHORDS[name][-4:]:
            ev.append(N(p, t + k * E8, E8, 96 if k % 2 == 0 else 80, "staccato", params={"strum": "down" if k % 2 == 0 else "up", "strum_ms": 5}))
    t += 8 * E8 + 0.8
    if "dead" in inst.ranges:
        marks.append((t, "dead strokes"))
        for k in range(16):
            down = k % 2 == 0
            for p in (CHORDS["Dm"] if down else CHORDS["Dm"][-3:]):
                ev.append(N(p, t + k * E8 * 0.5, E8 * 0.5, 96 if k % 4 == 0 else 78, "dead", params={"strum": "down" if down else "up", "strum_ms": 4}))
        t += 16 * E8 * 0.5 + 0.8
    return t


def _dynamics(ev, marks, t):
    for vel, name in ((40, "p"), (80, "mf"), (118, "ff")):
        marks.append((t, f"phrase {name} (vel {vel})"))
        ch = CHORDS["Dm"]
        for k, p in enumerate((50, 57, 62, 65, 62, 57)):
            ev.append(N(p, t + k * E8, E8, vel, "sustain", params={"ring": True}))
        t += 6 * E8
        for p in ch:
            ev.append(N(p, t, 2 * E8, vel, "sustain", params={"strum": "down"}))
        for p in ch[-3:]:
            ev.append(N(p, t + 2 * E8, E8, max(1, vel - 14), "sustain", params={"strum": "up"}))
        t += 3 * E8
        for k, (p, art) in enumerate(((69, "sustain"), (70, "legato"), (69, "legato"), (65, "sustain"), (62, "sustain"))):
            ev.append(N(p, t + k * E8, E8 if k < 4 else 4 * E8, vel, art))
        t += 8 * E8 + 0.8
    return t


def guitar_audition(inst):
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    t = _scale(ev, marks, t)
    t = _fingerpicking(ev, marks, t)
    t = _strums(ev, marks, t)
    t = _hammers(ev, marks, t)
    t = _mutes(ev, marks, t, inst)
    t = _dynamics(ev, marks, t)
    return ev, marks


# ------------------------------------------------------------------------------------------ guitar_overdrive
POWER = {"D5": [50, 57, 62], "F5": [41, 48, 53], "G5": [43, 50, 55], "A5": [45, 52, 57], "Bb5": [46, 53, 58], "C5": [48, 55, 60]}
E16 = SEC_PER_BEAT / 4


def _riff(ev, t, vel, sound="rhythm"):
    """Two bars: power chords on the beats, palm-muted eighths on the open A string between them."""
    bar = [("D5", 0, 3), ("D5", 3, 3), ("F5", 6, 2), ("G5", 8, 4), ("Bb5", 12, 2), ("A5", 14, 2)]      # (chord, sixteenth, length)
    for b in range(2):
        for name, k, ln in bar:
            for p in POWER[name]:
                ev.append(N(p, t + (16 * b + k) * E16, ln * E16 * 0.92, vel, "sustain", params={"strum": "down", "strum_ms": 3, "sound": sound}))
    return t + 32 * E16


def _crunch(ev, marks, t):
    marks.append((t, "crunch: touched (vel 46)"))
    for name in ("Dm", "Bb", "F", "A"):
        ch = CHORDS[name]
        bass, top = ch[0], ch[-3:]
        for k, p in enumerate([bass, top[0], top[2], top[1], ch[1], top[0], top[2], top[1]]):
            ev.append(N(p, t + k * E8, E8, 46 + (6 if k in (0, 4) else 0), "sustain", params={"ring": True, "sound": "crunch"}))
        t += 8 * E8
    t += 1.0
    marks.append((t, "crunch: hit (vel 112)"))
    strokes = [(0, "down"), (2, "down"), (3, "up"), (5, "up"), (6, "down"), (7, "up")]
    for name in ("Dm", "Bb", "F", "A"):
        ch = CHORDS[name]
        for i, (k, direction) in enumerate(strokes):
            nxt = strokes[i + 1][0] if i + 1 < len(strokes) else 8
            for p in (ch if direction == "down" else ch[-3:]):
                ev.append(N(p, t + k * E8, (nxt - k) * E8, 112 if direction == "down" else 96, "sustain", params={"strum": direction, "sound": "crunch"}))
        t += 8 * E8
    for p in CHORDS["Dm"]:
        ev.append(N(p, t, 2.5, 108, "sustain", params={"strum": "down", "strum_ms": 18, "sound": "crunch"}))
    return t + 2.5 + 1.0


def _power(ev, marks, t):
    marks.append((t, "rhythm: power chords"))
    t = _riff(ev, t, 108)
    for p in POWER["D5"]:
        ev.append(N(p, t, 2.5, 110, "sustain", params={"strum": "down", "strum_ms": 3, "sound": "rhythm"}))
    return t + 2.5 + 1.0


def _chug(ev, marks, t):
    marks.append((t, "rhythm: palm mutes"))
    for b, name in enumerate(("A5", "A5", "Bb5", "C5")):
        t0 = t + b * 16 * E16
        for p in POWER[name]:                                      # the accent: an open power chord on the one
            ev.append(N(p, t0, 2 * E16 * 0.9, 112, "sustain", params={"strum": "down", "strum_ms": 3, "sound": "rhythm"}))
        for k in range(2, 16):                                     # then sixteenths on the muted A string, accents on the beats
            ev.append(N(45, t0 + k * E16, E16, 106 if k % 4 == 0 else 90, "mute", params={"sound": "rhythm"}))
            if k % 4 == 0:
                ev.append(N(52, t0 + k * E16, E16, 100, "mute", params={"sound": "rhythm"}))
    t += 64 * E16
    for p in POWER["D5"]:
        ev.append(N(p, t, 1.6, 112, "sustain", params={"strum": "down", "strum_ms": 3, "sound": "rhythm"}))
    return t + 1.6 + 1.0


def _lead(ev, marks, t):
    """The leitmotif an octave up: the A reached by a bend from G, Bb to A a pull-off, the leading tone bent into
    the last D, the long notes with vibrato."""
    marks.append((t, "lead: leitmotif, bends and vibrato"))
    B = SEC_PER_BEAT
    L = {"sound": "lead"}
    ev.append(N(74, t, 2 * B, 104, "sustain", params={**L, "vibrato": {"depth": 35, "delay": 0.45}}))                 # D5
    ev.append(N(79, t + 2 * B, B, 108, "sustain", params={**L, "bend": [[0.0, 0.0], [0.16, 2.0], [B, 2.0]]}))         # G5 bent to A5
    ev.append(N(82, t + 3 * B, B / 2, 100, "sustain", params=L))                                                        # Bb5
    ev.append(N(81, t + 3.5 * B, B / 2, 94, "legato", params=L))                                                        # A5, pulled off
    ev.append(N(79, t + 4 * B, 1.5 * B, 104, "sustain", params={**L, "vibrato": {"depth": 30, "delay": 0.3}}))        # G5
    ev.append(N(77, t + 5.5 * B, B / 2, 96, "sustain", params=L))                                                       # F5
    ev.append(N(76, t + 6 * B, B, 100, "sustain", params=L))                                                            # E5
    ev.append(N(73, t + 7 * B, B, 104, "sustain", params={**L, "bend": [[0.0, 0.0], [0.55 * B, 0.0], [0.95 * B, 1.0]]}))  # C#5, bent up at its end
    ev.append(N(74, t + 8 * B, 4 * B, 110, "sustain", params={**L, "ring": True, "vibrato": {"depth": 45, "delay": 0.6}}))   # D5, held
    t += 12 * B + 2.0
    marks.append((t, "lead: run with hammer-ons"))
    run = ((62, "sustain"), (64, "legato"), (65, "legato"), (67, "sustain"), (69, "legato"), (70, "legato"), (72, "sustain"), (74, "legato"),
           (76, "legato"), (77, "sustain"), (76, "legato"), (74, "legato"), (72, "sustain"), (70, "legato"), (69, "legato"), (65, "sustain"))
    for k, (p, art) in enumerate(run):
        ev.append(N(p, t + k * E16, E16, 100 if art == "sustain" else 92, art, params=L))
    t += 16 * E16
    ev.append(N(69, t, 3.0, 112, "sustain", params={**L, "bend": [[0.0, 0.0], [0.3, 1.0], [0.9, 1.0], [1.2, 0.0]], "vibrato": {"depth": 40, "delay": 1.5}}))
    return t + 3.0 + 1.2


def _velocities(ev, marks, t):
    for vel, name in ((40, "p"), (80, "mf"), (118, "ff")):
        marks.append((t, f"riff {name} (vel {vel})"))
        t = _riff(ev, t, vel) + 0.6
    return t + 0.4


def _one_chord(ev, marks, t):
    for snd in ("crunch", "rhythm", "lead"):
        marks.append((t, f"Dm chord: {snd}"))
        for p in CHORDS["Dm"]:
            ev.append(N(p, t, 2.2, 100, "sustain", params={"strum": "down", "strum_ms": 10, "sound": snd}))
        t += 2.2 + 0.8
    marks.append((t, "D5: lead + noise"))
    for p in POWER["D5"]:
        ev.append(N(p, t, 1.5, 104, "sustain", params={"strum": "down", "strum_ms": 3, "sound": "lead", "noise": 1.0}))
    return t + 1.5 + 0.5


def overdrive_audition(inst):
    """What a rock band's guitar plays: each of the three sounds in a riff that suits it."""
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    t = _crunch(ev, marks, t)
    t = _power(ev, marks, t)
    t = _chug(ev, marks, t)
    t = _lead(ev, marks, t)
    t = _velocities(ev, marks, t)
    t = _one_chord(ev, marks, t)
    return ev, marks
