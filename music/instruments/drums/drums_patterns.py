"""Event lists for the drums auditions and tests: key/articulation demos, velocity ramps, and grooves at
96 BPM (taiko ensemble ostinato in a D-minor-epic style, a military snare pattern with a roll crescendo,
bass drum accents with a roll swell into a hit). Times in seconds (beats converted with core.SEC_PER_BEAT)."""
from __future__ import annotations

from core import SEC_PER_BEAT
from core.events import NoteEvent, humanize

B = SEC_PER_BEAT            # 0.625 s
S16 = B / 4                 # 0.15625 s
BAR = 4 * B                 # 2.5 s


def _ev(key, t, vel, art="hit", dur=None, expr=None, track="drums"):
    return NoteEvent(key, t, dur if dur is not None else S16, vel, art, expr=expr, track=track)


def demo(keymap: dict, t0: float = 0.3) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    """Every key and articulation: two hits (mf, f), a 2-bar-ish roll with a crescendo (if the key rolls),
    a choke (if it chokes)."""
    ev, marks, t = [], [], t0
    for k, spec in keymap.items():
        marks.append((t, f"{k} {spec['name'][:22]}"))
        ev += [_ev(k, t, 80), _ev(k, t + 1.25, 112)]
        t += 2.6
        if "roll" in spec["arts"]:
            ev.append(_ev(k, t, 112, "roll", dur=3.0, expr=[[0.0, 0.25], [2.8, 1.0], [3.0, 1.0]]))
            t += 3.0 + 2.0
        if "choke" in spec["arts"]:
            ev += [_ev(k, t, 112, "choke", dur=0.4), _ev(k, t + 1.25, 112, "choke", dur=0.15)]
            t += 2.5 + 0.8
    return ev, marks, t


def velocity_ramp(keys: list[int], t0: float, step: float = 0.32, gap: float = 1.6) -> tuple[list, list, float]:
    ev, marks, t = [], [], t0
    for k in keys:
        marks.append((t, f"{k} velocity ramp"))
        for i in range(12):
            ev.append(_ev(k, t + i * step, 15 + i * 10))
        t += 12 * step + gap
    return ev, marks, t


# --------------------------------------------------------------------------------------------- taiko
def taiko_groove(t0: float = 0.0, seed: int = 3) -> list[NoteEvent]:
    """8 bars. Bars 1-4: ostinato (o-daiko on 1 and 3, chu-daiko 'don doko don' pattern, ka fills, shime 8ths).
    Bars 5-6: o-daiko roll crescendo + shime roll + chu-daiko 8ths rising. Bar 7: ensemble hit, o-daiko
    answers, bar 8: chu-daiko 16ths fill into the final ensemble hit on the next downbeat."""
    ev = []
    chu = [(0, 112), (3, 78), (4, 96), (6, 84), (8, 106), (10, 76), (11, 88), (12, 100), (14, 90)]
    ka = [(2, 92), (7, 84), (13, 96)]
    for bar in range(4):
        tb = t0 + bar * BAR
        ev.append(_ev(36, tb, 118 if bar % 2 == 0 else 108))
        ev.append(_ev(36, tb + 2 * B, 98))
        for s, v in chu:
            ev.append(_ev(38, tb + s * S16, v))
        for s, v in ka:
            ev.append(_ev(39, tb + s * S16, v))
        for s in range(0, 16, 2):
            ev.append(_ev(41, tb + s * S16, 92 if s % 4 == 0 else 70))
    tb = t0 + 4 * BAR
    ev.append(_ev(36, tb, 70, "roll", dur=2 * BAR - S16, expr=[[0.0, 0.35], [2 * BAR - 0.3, 1.0], [2 * BAR, 1.0]]))
    ev.append(_ev(41, tb + BAR, 60, "roll", dur=BAR - S16, expr=[[0.0, 0.4], [BAR - 0.2, 1.0], [BAR, 1.0]]))
    for s in range(0, 32, 2):
        ev.append(_ev(38, tb + s * S16, 60 + 2 * s))
    tb = t0 + 6 * BAR
    ev.append(_ev(43, tb, 124))
    ev += [_ev(36, tb + 2 * B, 110), _ev(36, tb + 3 * B, 100), _ev(39, tb + 3.5 * B, 100)]
    tb = t0 + 7 * BAR
    ev.append(_ev(36, tb, 116))
    for s in range(4, 16):
        ev.append(_ev(38, tb + s * S16, 70 + 4 * s))
    ev.append(_ev(39, tb + 3 * S16, 96))
    ev.append(_ev(43, t0 + 8 * BAR, 127))
    return humanize(ev, seed=seed, timing_ms=4.0, velocity=4.0)


# --------------------------------------------------------------------------------------------- snare
def snare_groove(t0: float = 0.0, seed: int = 5) -> list[NoteEvent]:
    """2 bars of a military-ish pattern (accents, diddles, ghost notes), 2 bars of roll crescendo pp -> ff
    into a rimshot on the downbeat, a snares-off answer, a final short roll into a rimshot."""
    ev = []
    pat = [(0, 112), (2, 58), (3, 66), (4, 104), (6, 58), (7, 66), (8, 112), (9, 50), (10, 70), (11, 74),
           (12, 116), (14, 60), (15, 72)]
    for bar in range(2):
        tb = t0 + bar * BAR
        for s, v in pat:
            ev.append(_ev(38, tb + s * S16, v))
    tb = t0 + 2 * BAR
    ev.append(_ev(38, tb, 40, "roll", dur=2 * BAR - S16, expr=[[0.0, 0.3], [2 * BAR - 0.25, 1.0], [2 * BAR, 1.0]]))
    tb = t0 + 4 * BAR
    ev.append(_ev(40, tb, 124))
    for s, v in [(4, 96), (6, 70), (7, 76), (8, 104), (12, 96), (14, 70), (15, 80)]:
        ev.append(_ev(37, tb + s * S16, v))
    tb = t0 + 5 * BAR
    ev.append(_ev(37, tb, 50, "roll", dur=BAR - S16, expr=[[0.0, 0.5], [BAR - 0.2, 1.0], [BAR, 1.0]]))
    ev.append(_ev(40, t0 + 6 * BAR, 118))
    return humanize(ev, seed=seed, timing_ms=3.0, velocity=3.0)


# --------------------------------------------------------------------------------------------- bass drum
def bass_drum_groove(t0: float = 0.0, seed: int = 7) -> list[NoteEvent]:
    """Downbeat accents (bars 1-4), a choked hit, a 2-bar roll swell into a fortissimo hit, a soft roll."""
    ev = [_ev(35, t0 + i * BAR, v) for i, v in enumerate((110, 84, 100, 122))]
    ev.append(_ev(35, t0 + 3 * BAR + 2 * B, 104, "choke", dur=0.3))
    tb = t0 + 4 * BAR
    ev.append(_ev(35, tb, 127, "roll", dur=2 * BAR, expr=[[0.0, 0.12], [2 * BAR - 0.1, 1.0], [2 * BAR, 1.0]]))
    ev.append(_ev(35, tb + 2 * BAR, 124))
    ev.append(_ev(35, tb + 3 * BAR, 40, "roll", dur=2 * BAR))
    return humanize(ev, seed=seed, timing_ms=3.0, velocity=2.0)


GROOVES = {"taiko": taiko_groove, "snare": snare_groove, "bass_drum": bass_drum_groove}
