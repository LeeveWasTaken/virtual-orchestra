"""Audition scores of the reeds folder: for each id a scale, a tune, long notes with a swell, the same phrase
(the leitmotif) at three dynamics, and what the instrument has of its own (chords and musette, bends and vibrato,
drones). The tunes are written here for these auditions; times are seconds at 96 bpm."""
from __future__ import annotations

from core import SEC_PER_BEAT
from core.events import NoteEvent
from core.theory import LEITMOTIF

N = NoteEvent
B = SEC_PER_BEAT                 # one beat
STEP = B / 2                     # eighths


def _run(ev, t, pitches, step, vel, art="sustain", hold=0.95, params=None, first_art=None):
    for k, p in enumerate(pitches):
        ev.append(N(p, t + k * step, step * hold, vel, first_art if (k == 0 and first_art) else art, params=dict(params or {})))
    return t + len(pitches) * step


def _leitmotif(ev, t, sh, vel, art="legato", params=None, first_art="sustain"):
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        ev.append(N(p + sh, t + sb * B, lb * B, vel, first_art if i == 0 else art, params=dict(params or {})))
    return t + 12 * B


def _three_dynamics(ev, marks, t, sh, art="legato", params=None, first_art="sustain"):
    for vel, name in ((40, "pp"), (80, "mf"), (120, "ff")):
        marks.append((t, f"phrase {name} (v{vel})"))
        t = _leitmotif(ev, t, sh, vel, art, params, first_art) + 1.2
    return t


# ------------------------------------------------------------------------------------------------ accordion
def _waltz(ev, t, vel_mel=96, vel_acc=64, musette=False):
    """Eight bars in D minor, 3/4: bass on one, chord on two and three, the tune on top (written for this audition)."""
    beat = 0.5
    bars = [  # (bass, chord, melody [(pitch, beats)])
        (38, (53, 57, 62), [(69, 2), (74, 1)]),
        (45, (52, 57, 61), [(73, 1), (76, 1), (73, 1)]),
        (38, (53, 57, 62), [(74, 1.5), (72, 0.5), (70, 1)]),
        (43, (55, 58, 62), [(69, 2), (67, 1)]),
        (36, (52, 55, 60), [(67, 1), (64, 1), (67, 1)]),
        (41, (53, 57, 60), [(65, 2), (69, 1)]),
        (45, (52, 55, 61), [(67, 1), (64, 1), (61, 1)]),
        (38, (53, 57, 62), [(62, 3)]),
    ]
    mp = {"musette": True} if musette else {}
    for b, (bass, chord, mel) in enumerate(bars):
        t0 = t + b * 3 * beat
        ev.append(N(bass, t0, beat * 0.9, vel_acc + 10))
        for k in (1, 2):
            for p in chord:
                ev.append(N(p, t0 + k * beat, beat * 0.45, vel_acc, "staccato"))
        tm = t0
        for p, ln in mel:
            ev.append(N(p, tm, ln * beat * 0.97, vel_mel, "legato", params=dict(mp)))
            tm += ln * beat
    return t + 8 * 3 * beat


def accordion_audition(inst):
    ev, marks = [], []
    t = 0.3
    marks.append((t, "scale C3-C6"))
    up = [48, 50, 52, 53, 55, 57, 59, 60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84]
    t = _run(ev, t, up + up[-2::-1], STEP / 2, 88) + 1.0
    marks.append((t, "bass scale E1-E2"))
    t = _run(ev, t, [28, 30, 31, 33, 35, 36, 38, 40], STEP, 92) + 1.0
    marks.append((t, "chords"))
    for i, ch in enumerate(((50, 57, 62, 65, 69), (43, 55, 58, 62, 67), (45, 57, 61, 64, 67, 73), (38, 50, 57, 62, 65, 69, 74))):
        for p in ch:
            ev.append(N(p, t + i * 1.6, 1.5, 84))
    t += 4 * 1.6 + 0.8
    marks.append((t, "chord swell"))
    for p in (38, 50, 57, 62, 65, 69):
        ev.append(N(p, t, 6.0, 118, expr=[[0.0, 0.12], [3.0, 1.0], [6.0, 0.15]]))
    t += 6.0 + 1.2
    marks.append((t, "long note swell"))
    ev.append(N(69, t, 5.0, 122, expr=[[0.0, 0.10], [4.2, 1.0], [5.0, 1.0]]))
    t += 5.0 + 1.2
    marks.append((t, "waltz (dry)"))
    t = _waltz(ev, t) + 1.2
    marks.append((t, "waltz (musette)"))
    t = _waltz(ev, t, musette=True) + 1.2
    marks.append((t, "musette / tremolo / swing"))
    for i, m in enumerate(("musette", "tremolo", "swing")):
        for p in (62, 69, 74):
            ev.append(N(p, t + i * 2.4, 2.2, 88, params={"musette": m}))
    t += 3 * 2.4 + 0.8
    t = _three_dynamics(ev, marks, t, 12, art="legato")
    marks.append((t, "marcato, staccato"))
    t = _run(ev, t, [62, 65, 69, 74], B, 100, "marcato", hold=0.9)
    t = _run(ev, t, [74, 72, 70, 69, 67, 65, 64, 62], STEP, 96, "staccato") + 0.8
    return ev, marks


# ------------------------------------------------------------------------------------------------ harmonica
def _blues(ev, t, model, vel=92):
    """A slow tune with slurs, dips and a held note (written for this audition)."""
    p = {"model": model}
    line = [  # (pitch, beats, articulation, params)
        (67, 1.0, "sustain", {"bend": [[0.0, -1.0], [0.18, 0.0]]}),
        (70, 0.5, "legato", {}), (72, 1.5, "legato", {}),
        (72, 0.5, "sustain", {}), (74, 0.5, "legato", {}), (72, 0.5, "legato", {}), (70, 0.5, "legato", {}),
        (67, 3.0, "legato", {"vibrato": 1.0}),
        (65, 0.5, "sustain", {}), (67, 0.5, "legato", {}), (70, 1.0, "sustain", {"bend": [[0.0, -0.7], [0.15, 0.0]]}),
        (72, 0.5, "legato", {}), (70, 0.5, "legato", {}),
        (67, 0.5, "sustain", {}), (65, 0.5, "legato", {}), (62, 1.0, "sustain", {"bend": [[0.0, 0.0], [0.35, 0.0], [0.6, -1.0]]}),
        (60, 4.0, "sustain", {"vibrato": 1.0}),
    ]
    for pitch, beats, art, prm in line:
        ev.append(N(pitch, t, beats * B * (1.0 if art == "legato" else 0.97), vel, art, params={**p, **prm}))
        t += beats * B
    return t


def harmonica_audition(inst):
    ev, marks = [], []
    t = 0.3
    marks.append((t, "scale C4-C6 tongued"))
    up = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84]
    t = _run(ev, t, up + up[-2::-1], STEP, 88) + 0.8
    marks.append((t, "chromatic C3-C4 slurred"))
    t = _run(ev, t, list(range(48, 61)), STEP, 86, "legato", hold=1.0, first_art="sustain") + 0.8
    marks.append((t, "top C6-D7"))
    t = _run(ev, t, [84, 86, 88, 89, 91, 93, 95, 96, 98], STEP, 84) + 0.8
    marks.append((t, "long notes: no vibrato / vibrato 0.6 / 1.0"))
    for i, v in enumerate((0.0, 0.6, 1.0)):
        ev.append(N(72, t + i * 3.4, 3.0, 92, params={"vibrato": v}))
    t += 3 * 3.4 + 0.5
    marks.append((t, "swell"))
    ev.append(N(67, t, 5.0, 122, expr=[[0.0, 0.10], [3.6, 1.0], [5.0, 0.3]]))
    t += 5.0 + 1.0
    marks.append((t, "tune (chromatic)"))
    t = _blues(ev, t, "chromatic") + 1.2
    marks.append((t, "tune (diatonic)"))
    t = _blues(ev, t, "diatonic") + 1.2
    marks.append((t, "bends"))
    for i, depth in enumerate((-0.5, -1.0, -2.0)):
        ev.append(N(69, t + i * 1.8, 1.5, 96, params={"vibrato": 0, "bend": [[0.0, 0.0], [0.3, 0.0], [0.6, depth], [1.0, depth], [1.3, 0.0]]}))
    t += 3 * 1.8 + 0.8
    t = _three_dynamics(ev, marks, t, 12)
    marks.append((t, "marcato, staccato"))
    t = _run(ev, t, [62, 65, 69, 74], B, 100, "marcato", hold=0.9)
    t = _run(ev, t, [74, 72, 70, 69, 67, 65, 64, 62], STEP, 96, "staccato") + 0.8
    return ev, marks


# ------------------------------------------------------------------------------------------------ bagpipe
def _reel(ev, t, vel=96, scale="equal"):
    """A tune in G with a held last note and cut notes between repeated ones (written for this audition)."""
    prm = {"scale": scale} if scale != "equal" else {}
    s = STEP
    line = [(67, 2), (71, 1), (74, 1), (79, 2), (78, 1), (76, 1), (74, 2), (72, 1), (71, 1), (69, 2), (67, 2),
            (71, 1), (74, 1), (79, 1), (81, 1), (79, 2), (76, 2), (74, 1), (72, 1), (71, 1), (69, 1), (67, 0.75), (69, 0.25),
            (67, 3), (65, 1), (67, 8)]
    for p, ln in line:
        ev.append(N(p, t, ln * s, vel, params=dict(prm)))
        t += ln * s
    return t


def bagpipe_audition(inst):
    ev, marks = [], []
    t = 0.3
    marks.append((t, "chanter scale F4-A5"))
    up = [65, 67, 69, 71, 72, 74, 76, 78, 79, 81]
    t = _run(ev, t, up + up[-2::-1], STEP, 90, hold=1.0) + 1.0
    marks.append((t, "chromatic F4-A5"))
    t = _run(ev, t, list(range(65, 82)), STEP, 90, hold=1.0) + 1.0
    marks.append((t, "separate notes (the takes alternate)"))
    t = _run(ev, t, [67, 67, 67, 67, 74, 74, 74, 74], B, 92, hold=0.7) + 0.8
    marks.append((t, "drones alone"))
    ev.append(N(43, t, 4.0, 90, "drone"))
    ev.append(N(55, t + 1.0, 3.0, 90, "drone"))
    t += 4.0 + 1.0
    marks.append((t, "tune over the drones"))
    t_end = _reel(ev, t + 1.5)
    ev.append(N(43, t, t_end - t + 0.6, 84, "drone"))
    ev.append(N(55, t + 0.6, t_end - t, 84, "drone"))
    t = t_end + 0.6 + 1.2
    marks.append((t, "the same in its own scale"))
    t_end = _reel(ev, t + 1.5, scale="own")
    ev.append(N(43, t, t_end - t + 0.6, 84, "drone"))
    ev.append(N(55, t + 0.6, t_end - t, 84, "drone"))
    t = t_end + 0.6 + 1.2
    marks.append((t, "long note, swell (level only)"))
    ev.append(N(74, t, 5.0, 122, expr=[[0.0, 0.10], [4.0, 1.0], [5.0, 1.0]]))
    t += 5.0 + 1.0
    marks.append((t, "drones a fifth down (transposed)"))
    ev.append(N(38, t, 3.0, 90, "drone"))
    ev.append(N(50, t, 3.0, 90, "drone"))
    t += 3.0 + 1.0
    t = _three_dynamics(ev, marks, t, 5, art="sustain")
    return ev, marks
