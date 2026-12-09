"""Event lists for the drumkit auditions and tests. Times in seconds; `bpm` sets the grid."""
from __future__ import annotations

from core.events import NoteEvent, humanize


def _ev(key, t, vel, art="hit", dur=0.1, expr=None, params=None):
    return NoteEvent(key, t, dur, vel, art, expr=expr, params=params or {}, track="drumkit")


def every_sound(keymap: dict, t0: float = 0.3, vels=(40, 80, 118), gap: float = 0.9) -> tuple[list, list, float]:
    """Every key alone at three dynamics (soft, medium, loud); long-ringing keys get more room."""
    ev, marks, t = [], [], t0
    for k, spec in keymap.items():
        marks.append((t, f"{k} {spec['name'][:20]}"))
        ring = 2.2 if any(w in spec["name"] for w in ("crash", "ride", "china", "open", "splash", "stack")) else gap
        for v in vels:
            ev.append(_ev(k, t, v))
            t += ring
        t += 0.3
    return ev, marks, t


def rock_beat(t0: float = 0.0, bars: int = 4, bpm: float = 104.0, seed: int = 3) -> list[NoteEvent]:
    """Eighth notes on the closed hi-hat (accent on the beat), kick on 1 and the 'and' of 2 and on 3, snare with a
    ghost note on 2 and 4, an open hat on the last 'and' closed by the next downbeat, a crash on bar 1."""
    b = 60.0 / bpm
    ev = []
    for bar in range(bars):
        tb = t0 + bar * 4 * b
        for i in range(8):
            last = i == 7
            ev.append(_ev(46 if last else 42, tb + i * b / 2, 78 if last else (96 if i % 2 == 0 else 70)))
        for beat, v in ((0.0, 112), (1.5, 96), (2.0, 108)):
            ev.append(_ev(36, tb + beat * b, v))
        for beat, v in ((1.0, 112), (3.0, 114), (1.75, 34), (3.75, 30)):
            ev.append(_ev(38, tb + beat * b, v))
        if bar == 0:
            ev.append(_ev(49, tb, 112))
    ev.append(_ev(49, t0 + bars * 4 * b, 118, "choke", dur=1.2))
    ev.append(_ev(36, t0 + bars * 4 * b, 116))
    return humanize(ev, seed=seed, timing_ms=3.0, velocity=3.0)


def swing_ride(t0: float = 0.0, bars: int = 4, bpm: float = 138.0, seed: int = 5) -> list[NoteEvent]:
    """Sticks: 'ding, ding-a ding' on the ride (triplet swing), hi-hat pedal on 2 and 4, a feathered kick on every
    beat, snare comping on some off-beats, a bell on the last bar."""
    b = 60.0 / bpm
    ev = []
    for bar in range(bars):
        tb = t0 + bar * 4 * b
        for beat in range(4):
            ev.append(_ev(53 if (bar == bars - 1 and beat == 0) else 51, tb + beat * b, 92 if beat % 2 == 0 else 100))
            if beat % 2 == 1:
                ev.append(_ev(51, tb + (beat + 2 / 3) * b, 74))
                ev.append(_ev(44, tb + beat * b, 84))
            ev.append(_ev(36, tb + beat * b, 44))
        for beat, v in (((2 + 2 / 3), 58), ((0 + 2 / 3), 46)) if bar % 2 == 0 else (((1 + 2 / 3), 62), (3.0, 40)):
            ev.append(_ev(38, tb + beat * b, v))
    return humanize(ev, seed=seed, timing_ms=4.0, velocity=4.0)


def brush_swing(t0: float = 0.0, bars: int = 4, bpm: float = 120.0, seed: int = 7) -> list[NoteEvent]:
    """Brushes: the left hand sweeps the snare once a beat, the right taps 'ding, ding-a ding' on the same head,
    hi-hat pedal on 2 and 4, a feathered kick, a ride stroke with the brush to end the phrase."""
    b = 60.0 / bpm
    ev = []
    for bar in range(bars):
        tb = t0 + bar * 4 * b
        for beat in range(4):
            ev.append(_ev(38, tb + beat * b, 100 if beat % 2 == 1 else 88, "swish", dur=b * 0.96))
            ev.append(_ev(38, tb + beat * b, 66 if beat % 2 == 0 else 78))
            if beat % 2 == 1:
                ev.append(_ev(38, tb + (beat + 2 / 3) * b, 54))
                ev.append(_ev(44, tb + beat * b, 60))
            ev.append(_ev(36, tb + beat * b, 36))
    ev.append(_ev(51, t0 + bars * 4 * b, 104))
    return humanize(ev, seed=seed, timing_ms=4.0, velocity=4.0)


def tom_fill(t0: float = 0.0, bpm: float = 104.0, seed: int = 9) -> list[NoteEvent]:
    """One bar of sixteenths round the kit: snare, 14, 15, 18, 22 in, into a crash with the kick."""
    s = 60.0 / bpm / 4
    order = [38, 38, 38, 38, 48, 48, 50, 48, 45, 45, 47, 45, 43, 43, 41, 41]
    ev = [_ev(k, t0 + i * s, 84 + 2 * i + (10 if i % 4 == 0 else 0)) for i, k in enumerate(order)]
    ev += [_ev(49, t0 + 16 * s, 120), _ev(36, t0 + 16 * s, 118)]
    return humanize(ev, seed=seed, timing_ms=2.5, velocity=3.0)


def snare_roll(t0: float = 0.0, length: float = 4.0) -> list[NoteEvent]:
    """A closed roll from pp to ff that ends in a rimshot with the kick and the crash."""
    return [_ev(38, t0, 120, "roll", dur=length, expr=[[0.0, 0.14], [length - 0.15, 1.0], [length, 1.0]]),
            _ev(40, t0 + length, 122), _ev(36, t0 + length, 118), _ev(49, t0 + length, 116)]


def sixteenths(key: int, t0: float = 0.0, n: int = 16, bpm: float = 100.0, vel: float = 92) -> list[NoteEvent]:
    """A bare run of equal sixteenths: the machine-gun test."""
    s = 60.0 / bpm / 4
    return [_ev(key, t0 + i * s, vel) for i in range(n)]


# ================================================================================================ the jazz kit
def jazz_swing(t0: float = 0.0, bars: int = 4, bpm: float = 132.0, seed: int = 21) -> list[NoteEvent]:
    """drumkit_jazz: 'ding, ding-a ding' on the ride with a hand that breathes (beats 2 and 4 lean in, the skip
    note is lighter, and the phrase swells a little), the hi-hat closes with the foot on 2 and 4, the kick is
    feathered on every beat (velocity 14 to 18: the softest recorded dynamic, 12 dB under the ride), the snare
    comps (ghost notes, a few accents off the beat, a buzz stroke), and the last bar ends in a press roll into the
    crash."""
    b = 60.0 / bpm
    comp = {0: (((0 + 2 / 3), 16), ((2 + 2 / 3), 50)),
            1: (((1 + 2 / 3), 44), (3.0, 18), ((3 + 2 / 3), 24)),
            2: (((0 + 2 / 3), 18), ((1 + 2 / 3), 22), ((2 + 2 / 3), 56)),
            3: (((1 + 2 / 3), 46),)}
    ev = []
    for bar in range(bars):
        tb = t0 + bar * 4 * b
        swell = 4.0 * (bar % 4) / 3.0                       # the four-bar phrase grows by a few steps
        for beat in range(4):
            ev.append(_ev(51, tb + beat * b, (100 if beat % 2 == 1 else 88) + swell))
            if beat % 2 == 1:
                ev.append(_ev(51, tb + (beat + 2 / 3) * b, 70 + swell))
                ev.append(_ev(44, tb + beat * b, 96))
            ev.append(_ev(36, tb + beat * b, 16 if beat else 18))
        for beat, v in comp[bar % 4]:
            ev.append(_ev(38, tb + beat * b, v))
        if bar % 4 == 2:
            ev.append(_ev(68, tb + (3 + 2 / 3) * b, 40))
        if bar % 4 == 3:                                    # the press roll over beat 4, swelling into the downbeat
            ev.append(_ev(38, tb + 3 * b, 88, "roll", dur=0.96 * b, expr=[[0.0, 0.4], [0.96 * b, 1.0]]))
    end = t0 + bars * 4 * b
    ev += [_ev(49, end, 104), _ev(36, end, 78), _ev(38, end, 92)]
    out = humanize(ev, seed=seed, timing_ms=4.0, velocity=4.0)
    for e in out:                                           # a feathering foot is even: its strokes stay inside 14 to 18
        if e.pitch == 36 and e.start < end - 0.1:
            e.velocity = float(min(18.0, max(14.0, e.velocity)))
    return out


def jazz_bossa(t0: float = 0.0, bars: int = 4, bpm: float = 126.0, seed: int = 23) -> list[NoteEvent]:
    """drumkit_jazz: straight eighths on the closed hi-hat (a half-open stroke closes every second bar), the
    cross-stick on the two-bar bossa figure, the kick soft on 1, the 'and' of 2, 3 and the 'and' of 4; it ends
    on the flat ride."""
    e8 = 60.0 / bpm / 2
    ev = []
    for bar in range(bars):
        tb = t0 + bar * 8 * e8
        for i in range(8):
            last = i == 7 and bar % 2 == 1
            ev.append(_ev(62 if last else 42, tb + i * e8, 66 if last else (74 if i % 2 == 0 else 58)))
        for i, v in ((0, 58), (3, 42), (4, 56), (7, 40)):
            ev.append(_ev(36, tb + i * e8, v))
        for i in ((0, 3, 6) if bar % 2 == 0 else (2, 5)):
            ev.append(_ev(37, tb + i * e8, 90 if i in (0, 2) else 84))
    end = t0 + bars * 8 * e8
    ev += [_ev(65, end, 100), _ev(36, end, 60)]
    return humanize(ev, seed=seed, timing_ms=3.0, velocity=3.0)


def jazz_fill(t0: float = 0.0, bpm: float = 132.0, seed: int = 25) -> list[NoteEvent]:
    """drumkit_jazz: one bar of eighth-note triplets round the kit, opened by a flam: snare, rack tom, floor tom,
    growing, into the crash with the kick."""
    s = 60.0 / bpm / 3
    order = [67, 38, 38, 48, 48, 38, 48, 48, 41, 48, 41, 41]
    ev = [_ev(k, t0 + i * s, 72 + 3 * i + (8 if i % 3 == 0 else 0)) for i, k in enumerate(order)]
    ev += [_ev(49, t0 + 12 * s, 112), _ev(36, t0 + 12 * s, 100)]
    return humanize(ev, seed=seed, timing_ms=2.5, velocity=3.0)


def jazz_press_rolls(t0: float = 0.0, bpm: float = 132.0) -> list[NoteEvent]:
    """drumkit_jazz: two buzz strokes, then a press roll one beat long and one two beats long, each swelling into
    the stroke on the next beat (the second with the kick)."""
    b = 60.0 / bpm
    return [_ev(68, t0, 64), _ev(68, t0 + b, 84),
            _ev(38, t0 + 2 * b, 92, "roll", dur=0.96 * b, expr=[[0.0, 0.4], [0.96 * b, 1.0]]), _ev(38, t0 + 3 * b, 98),
            _ev(38, t0 + 4 * b, 108, "roll", dur=1.96 * b, expr=[[0.0, 0.3], [1.96 * b, 1.0]]), _ev(38, t0 + 6 * b, 110),
            _ev(36, t0 + 6 * b, 84)]
