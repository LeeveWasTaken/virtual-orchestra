"""synth_audition.py - the audition scores of the songwriter synths (used by make_audition.py).

After core.audition.default_audition (scale, chord, crescendo, leitmotif; the default sound) each id plays
  * every named sound in a short phrase that suits it,
  * a filter sweep (params["cutoff"] as a curve, or rising from note to note),
  * the same figure at three dynamics (velocity 40, 80, 120).
All in D minor at 96 BPM. Sections are marked in the spectrogram.
"""
from __future__ import annotations

import numpy as np

from core import SEC_PER_BAR, SEC_PER_BEAT
from core.events import NoteEvent

B = SEC_PER_BEAT
PROG = [("Dm", [50, 57, 62, 65]), ("Bb", [46, 53, 58, 62]), ("Gm", [43, 50, 55, 58]), ("A", [45, 52, 57, 61])]


def _bar(t: float) -> float:
    return float(SEC_PER_BAR * np.ceil(t / SEC_PER_BAR - 1e-9))


# ---------------------------------------------------------------------------------------------- lead
# (pitch, start beat, beats, velocity, slurred onto the previous note)
LEAD_PHRASE = [(74, 0, 1, 96, 0), (77, 1, 0.5, 92, 1), (76, 1.5, 0.5, 88, 1), (74, 2, 1, 94, 0), (69, 3, 1, 90, 0),
               (70, 4, 1.5, 98, 0), (69, 5.5, 0.5, 86, 1), (67, 6, 1, 90, 1), (65, 7, 0.5, 88, 0), (64, 7.5, 0.5, 84, 1),
               (62, 8, 3, 96, 1)]


def lead(t: float):
    ev, marks = [], []
    for snd, shift in (("saw", 0), ("square", -12), ("soft", 0)):
        marks.append((t, snd))
        for p, sb, lb, v, sl in LEAD_PHRASE:
            ev.append(NoteEvent(p + shift, t + sb * B, lb * B, v, "legato" if sl else "sustain",
                                params={"sound": snd}))
        t = _bar(t + 11 * B + 1.2)
    marks.append((t, "filter sweep (saw)"))
    ev.append(NoteEvent(57, t, 6.0, 100, "sustain", params={"sound": "saw", "vibrato": 0.0, "reso": 0.6,
                                                              "cutoff": [[0.0, 0.12], [3.0, 6.0], [6.0, 0.12]]}))
    t = _bar(t + 6.0 + 1.2)
    marks.append((t, "vel 40 / 80 / 120"))
    for v in (40, 80, 120):
        for p, sb, lb, _, sl in LEAD_PHRASE[:5]:
            ev.append(NoteEvent(p, t + sb * B, lb * B, v, "legato" if sl else "sustain", params={"sound": "saw"}))
        t += 4 * B + 0.9
    return ev, marks


# ---------------------------------------------------------------------------------------------- bass
def bass(t: float):
    ev, marks = [], []
    e8, s16 = B / 2, B / 4
    marks.append((t, "round"))
    for b, root in enumerate((38, 34, 31, 33)):                    # D Bb G A, one bar each
        for k, (off, v) in enumerate(((0, 104), (0, 84), (12, 92), (0, 84), (7, 98), (0, 84), (12, 92), (10, 88))):
            ev.append(NoteEvent(root + off, t + b * SEC_PER_BAR + k * e8, e8 * 0.9, v, "sustain", params={"sound": "round"}))
    t = _bar(t + 4 * SEC_PER_BAR + 0.6)
    marks.append((t, "acid (accents, slides)"))
    pat = [(38, 96, 0), (38, 84, 0), (50, 122, 0), (38, 84, 0), (41, 96, 1), (38, 84, 0), (45, 124, 0), (43, 90, 1),
           (38, 96, 0), (50, 122, 0), (48, 90, 1), (38, 84, 0), (36, 96, 0), (38, 100, 1), (45, 124, 0), (41, 88, 1)]
    for b in range(2):
        for k, (p, v, sl) in enumerate(pat):
            nxt_slur = pat[(k + 1) % 16][2]
            ev.append(NoteEvent(p, t + b * SEC_PER_BAR + k * s16, s16 * (1.0 if nxt_slur else 0.7), v, "legato" if sl else "sustain",
                                params={"sound": "acid"}))
    t = _bar(t + 2 * SEC_PER_BAR + 0.6)
    marks.append((t, "sub"))
    sb = 0.0
    for p, lb in ((38, 2), (41, 2), (33, 2), (26, 2), (38, 4)):
        ev.append(NoteEvent(p, t + sb * B, lb * B * 0.96, 96, "sustain", params={"sound": "sub"}))
        sb += lb
    t = _bar(t + 12 * B + 0.8)
    marks.append((t, "filter sweep (acid 16ths)"))
    for k in range(32):                                              # the cutoff knob turned up and back
        c = 0.5 * 12.0 ** (1.0 - abs(k - 16) / 16.0)
        ev.append(NoteEvent(38 if k % 4 else 50, t + k * s16, s16 * 0.7, 100, "sustain", params={"sound": "acid", "cutoff": float(c)}))
    t = _bar(t + 2 * SEC_PER_BAR + 0.6)
    marks.append((t, "vel 40 / 80 / 120"))
    for v in (40, 80, 120):
        for k, off in enumerate((0, 0, 12, 7)):
            ev.append(NoteEvent(38 + off, t + k * e8, e8 * 0.9, v, "sustain", params={"sound": "round"}))
        t += 2 * B + 0.7
    return ev, marks


# ---------------------------------------------------------------------------------------------- keys
def struck_crescendo(events: list, marks: list) -> list:
    """default_audition writes its crescendo for a sustaining instrument: one held note with a rising
    expression curve. The keys decay, so that note was nearly inaudible (-35 LUFS and falling in audition v1).
    Replace it by what the default audition gives struck instruments: 12 strokes with rising velocity."""
    t = dict((name, tm) for tm, name in marks)["crescendo"]
    held = [e for e in events if abs(e.start - t) < 1e-6 and e.expr]
    out = [e for e in events if e not in held]
    for k in range(12):
        out.append(NoteEvent(held[0].pitch, t + k * 0.32, 0.3, 15 + k * 10, "sustain"))
    return out


def keys(t: float):
    ev, marks = [], []
    e8 = B / 2
    marks.append((t, "pluck"))
    for b, (_, ch) in enumerate(PROG):                              # broken chords, 8ths
        tones = [ch[0], ch[1], ch[2], ch[3], ch[2] + 12, ch[3], ch[2], ch[1]]
        for k, p in enumerate(tones):
            ev.append(NoteEvent(p + 12, t + b * SEC_PER_BAR + k * e8, e8 * 1.8, 96 if k % 4 == 0 else 82, "sustain", params={"sound": "pluck"}))
    t = _bar(t + 4 * SEC_PER_BAR + 1.0)
    marks.append((t, "epiano"))
    mel = [(69, 0, 1.5), (72, 1.5, 0.5), (74, 2, 2), (72, 4, 1), (70, 5, 1), (69, 6, 2), (67, 8, 1), (65, 9, 1), (64, 10, 1), (61, 11, 1), (62, 12, 4)]
    for b, (_, ch) in enumerate(PROG):
        for p in ch:
            ev.append(NoteEvent(p, t + b * SEC_PER_BAR, SEC_PER_BAR * 0.97, 78, "sustain", params={"sound": "epiano"}))
    for p, sb, lb in mel:
        ev.append(NoteEvent(p + 12, t + sb * B, lb * B * 0.95, 104, "sustain", params={"sound": "epiano"}))
    t = _bar(t + 4 * SEC_PER_BAR + 1.2)
    marks.append((t, "bell"))
    for k, (p, sb, lb) in enumerate(((86, 0, 2), (93, 2, 1), (94, 3, 0.5), (93, 3.5, 0.5), (91, 4, 1.5), (89, 5.5, 0.5), (88, 6, 1), (85, 7, 1), (86, 8, 4))):
        ev.append(NoteEvent(p - 12, t + sb * B, lb * B, 92, "sustain", params={"sound": "bell"}))
        if k in (0, 8):
            ev.append(NoteEvent(p - 24, t + sb * B, lb * B, 76, "sustain", params={"sound": "bell"}))
    t = _bar(t + 12 * B + 1.6)
    marks.append((t, "filter sweep (pluck)"))
    for k in range(16):                                              # the same chord, the filter opening
        for p in (62, 65, 69):
            ev.append(NoteEvent(p, t + k * e8, e8 * 0.9, 92, "sustain", params={"sound": "pluck", "cutoff": float(0.25 * 16.0 ** (k / 15.0))}))
    t = _bar(t + 16 * e8 + 0.8)
    marks.append((t, "FM index sweep (epiano)"))
    for k in range(8):
        ev.append(NoteEvent(57, t + k * B, B * 0.9, 96, "sustain", params={"sound": "epiano", "bright": float(0.25 + 1.75 * k / 7.0)}))
    t = _bar(t + 8 * B + 0.8)
    for snd in ("pluck", "epiano", "bell"):
        marks.append((t, f"{snd} vel 40/80/120"))
        for v in (40, 80, 120):
            for p in (50, 57, 62, 65, 69):
                ev.append(NoteEvent(p + (12 if snd == "bell" else 0), t, 1.3, v, "sustain", params={"sound": snd}))
            t += 1.3 + 0.8
        t = _bar(t + 0.6)
    return ev, marks


# ---------------------------------------------------------------------------------------------- strings
def strings(t: float):
    ev, marks = [], []
    marks.append((t, "progression"))
    voicings = ([38, 50, 57, 62, 65, 69], [34, 46, 53, 58, 62, 65], [31, 43, 50, 55, 58, 62], [33, 45, 52, 57, 61, 64])
    for b, ch in enumerate(voicings):
        for p in ch:
            ev.append(NoteEvent(p + 12, t + b * 2 * SEC_PER_BAR, 2 * SEC_PER_BAR * 0.98, 86, "sustain",
                                expr=[[0.0, 0.7], [2.5, 1.0], [5.0, 0.8]]))
    t = _bar(t + 8 * SEC_PER_BAR + 2.0)
    marks.append((t, "filter sweep"))
    for p in (50, 57, 62, 65, 69, 74):
        ev.append(NoteEvent(p, t, 8.0, 96, "sustain", params={"cutoff": [[0.0, 0.15], [4.0, 3.0], [8.0, 0.15]]}))
    t = _bar(t + 8.0 + 2.0)
    marks.append((t, "vel 40 / 80 / 120"))
    for v in (40, 80, 120):
        for p in (50, 57, 62, 65, 69, 74):
            ev.append(NoteEvent(p, t, 2.6, v, "sustain"))
        t += 2.6 + 1.9
    t = _bar(t)
    marks.append((t, "short notes, then a swell"))
    for k, p in enumerate((62, 65, 69, 74, 77, 74, 69, 65)):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2 * 0.9, 96, "sustain"))
    t += 4 * B + 1.0
    for p in (38, 50, 57, 62, 65, 69, 74, 77):
        ev.append(NoteEvent(p, t, 7.0, 118, "sustain", expr=[[0.0, 0.2], [5.5, 1.0], [7.0, 0.9]]))
    return ev, marks


BUILD = {"synth_lead": lead, "synth_bass": bass, "synth_keys": keys, "synth_strings": strings}
