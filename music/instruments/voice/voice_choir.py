"""The chamber choir: VocalSet's twenty singers, each singing straight tone, several to a part.

A note of a part is sung by every singer of that part who recorded that vowel within two semitones of the note
(voice_engine.Line, the straight-tone takes only: a choir does not sing with a soloist's semitone of vibrato).
What makes twenty soloists recorded one at a time into a choir here, and what does not (README, "The choir"):
  * every take is on pitch to a fraction of a cent, and a real unison is not: each singer is put off by a few
    cents for each note (a fixed lean of the singer plus a change from note to note, about 5 cents sd together,
    zero mean over the singers of the note), enters within 45 ms of the others and is up to 1 dB louder or softer;
  * each singer stands at a place of their own (their part's side of the stage, 0.7 wide), with the level and
    the time difference (up to 0.6 ms) a pair of microphones would give: the recordings are mono, the choir is
    not;
  * a part is as loud as ONE solo voice at the same velocity however many sing it (the sum is divided by the
    square root of their number) and however it divides: the notes a part sings at once share the part's power
    (two notes: 3 dB less each), as the halves of a divided section do. Twenty singers are twenty singers
    whether they sing four notes or eight, so the whole choir is never louder than its four parts, and velocity
    can raise the level up to 127 the way it does for a solo voice without eight notes at ff leaving full scale.
"""
from __future__ import annotations

import numpy as np

from core import SR
from core.events import NoteEvent
from voice_engine import VOWELS, Line, norm_vowel, singer_takes
from voice_prep import table

PARTS = ("S", "A", "T", "B")
CENTRE = {"S": 71, "A": 66, "T": 58, "B": 53}          # where a part likes to sing (for notes without a part)
SIDE = {"S": -0.30, "A": 0.30, "T": -0.15, "B": 0.15}  # the synthesised choir's seating
SPREAD_CENTS = 4.0        # sd of a singer's change from note to note
LEAN_CENTS = 3.5          # sd of a singer's fixed lean
ONSET_SPREAD = 0.045      # s
ITD = 0.0006              # s between the channels for a singer at the far left or right
FF_DB = 1.5               # gain at velocity 127 relative to 96, as for the solo voices (voice_engine.gain_db)
OVERLAP = 0.040           # s: notes of a part that overlap by no more than this follow each other (CONTRACT 4)


def members(part: str) -> list[str]:
    return list(table()["choir"][part])


def singers_at(part: str, pitch: float, vowel: str, reach: int = 2) -> list[str]:
    """The singers of a part who have a straight-tone take of that vowel within `reach` semitones."""
    key = int(round(pitch))
    return [s for s in members(part)
            if any(abs(t["midi"] - key) <= reach for t in singer_takes(s).get((vowel, "s"), []))]


def part_range(part: str, least: int = 2) -> tuple[int, int]:
    """The longest run of semitones on which at least `least` singers of the part can sing every vowel."""
    ok = [all(len(singers_at(part, p, v)) >= least for v in VOWELS) for p in range(30, 96)]
    best, cur, lo = (0, 0), 0, 0
    for i, v in enumerate(ok + [False]):
        if v:
            if cur == 0:
                lo = i
            cur += 1
        else:
            if cur > best[1] - best[0]:
                best = (lo, i)
            cur = 0
    return 30 + best[0], 30 + best[1] - 1


def assign_parts(notes: list[NoteEvent], ranges: dict) -> list[str]:
    """A part for every note: the one given (params.part), else chosen once for a whole slurred phrase. Phrases
    that begin together (a chord) are shared out from the top: no lower part above a higher one, every note of a
    phrase in its part's range if that can be had, as many different parts as the chord has notes (up to four),
    and each as near to where it likes to sing as that allows."""
    from itertools import combinations_with_replacement
    order = sorted(range(len(notes)), key=lambda i: (notes[i].start, notes[i].pitch))
    part = [""] * len(notes)
    used: set = set()
    chains = []
    for i in order:
        if i in used:
            continue
        chain = [i]
        used.add(i)
        while True:                                        # the notes slurred on from this one
            last = notes[chain[-1]]
            nxt = [j for j in order if j not in used and (notes[j].articulation == "legato" or notes[j].params.get("legato"))
                   and abs(notes[j].start - last.end) <= 0.040 + 1e-9 and notes[j].start > last.start]
            if not nxt:
                break
            j = min(nxt, key=lambda j: abs(notes[j].pitch - last.pitch))
            chain.append(j)
            used.add(j)
        chains.append(chain)
    low_to_high = ("B", "T", "A", "S")
    k = 0
    while k < len(chains):
        t0 = notes[chains[k][0]].start
        group = [c for c in chains[k:] if notes[c[0]].start - t0 <= 0.030]
        k += len(group)
        group.sort(key=lambda c: float(np.median([notes[j].pitch for j in c])))
        given = [next((str(notes[j].params["part"]).upper()[:1] for j in c if notes[j].params.get("part")), None) for c in group]
        best, best_cost = None, 1e18
        for combo in combinations_with_replacement(range(4), len(group)):          # from the lowest phrase up
            cost = 0.0
            for c, g, q in zip(group, given, combo):
                name = low_to_high[q]
                ps = [notes[j].pitch for j in c]
                if g in PARTS and g != name:
                    cost += 1e6
                out_of = max(0.0, ranges[name][0] - min(ps)) + max(0.0, max(ps) - ranges[name][1])
                cost += 1000.0 * out_of + abs(CENTRE[name] - float(np.median(ps)))
            cost += 8.0 * (len(combo) - len(set(combo)))                           # a part taken twice
            if cost < best_cost:
                best, best_cost = combo, cost
        for c, q in zip(group, best):
            for j in c:
                part[j] = low_to_high[q]
    return part


def lines_of(notes: list[NoteEvent]) -> list[list[NoteEvent]]:
    """Notes of one part split into lines without overlaps (a part that divides): a note goes to the line it is
    slurred from, else to the first line that is free."""
    lines: list[list[NoteEvent]] = []
    for e in sorted(notes, key=lambda e: (e.start, e.pitch)):
        slur = e.articulation == "legato" or e.params.get("legato")
        free = [ln for ln in lines if ln[-1].end <= e.start + 0.040 + 1e-9]
        pick = None
        if slur:
            pick = next((ln for ln in free if abs(ln[-1].end - e.start) <= 0.040 + 1e-9), None)
        if pick is None:
            pick = next((ln for ln in free if e.start - ln[-1].end > 0.040 or not slur), None)
        if pick is None:
            lines.append([e])
        else:
            pick.append(e)
    return lines


def together(notes: list[NoteEvent]) -> dict:
    """For every note of a part (by id): how many of the part's notes sound at once at that note's fullest moment.
    A note that is alone counts 1. Overlaps of up to 40 ms (a slur, a late release) are not singing at once."""
    out = {}
    for e in notes:
        cuts = []
        for f in notes:
            if f is e:
                continue
            a, b = max(e.start, f.start), min(e.end, f.end)
            if b - a > OVERLAP:
                cuts += [(a, 1), (b, -1)]
        cur = most = 0
        for _, d in sorted(cuts):                          # at one instant an ending comes before a beginning
            cur += d
            most = max(most, cur)
        out[id(e)] = 1 + most
    return out


def render(notes: list[NoteEvent], n: int, rng: np.random.Generator, ranges: dict, level_db: float = 0.0,
           report: list | None = None) -> np.ndarray:
    out = np.zeros((n, 2))
    parts = assign_parts(notes, ranges)
    seed = int(rng.integers(0, 2 ** 31))
    for pi, part in enumerate(PARTS):
        mine = [e for e, p in zip(notes, parts) if p == part]
        if not mine:
            continue
        lines = lines_of(mine)
        at_once = together(mine)
        who = members(part)
        # every singer is a little louder or softer than the others and leans a few cents one way; the part as a
        # whole does not lean (the mean is weighted by the singers' power, as the ear and a pitch meter weigh it)
        rp = np.random.default_rng([seed, pi])
        louder = rp.uniform(-1.0, 1.0, len(who))
        power = 10 ** (louder / 10)
        leans = np.clip(rp.normal(0.0, LEAN_CENTS, len(who)), -2 * LEAN_CENTS, 2 * LEAN_CENTS)
        leans -= np.sum(leans * power) / power.sum()
        for li, line in enumerate(lines):
            # a divided part shares its singers out: line k gets every len(lines)-th singer
            group = who[li % len(who)::len(lines)] if len(lines) <= len(who) else [who[li % len(who)]]
            # each note's own scatter, zero over the singers who sing it
            rl = np.random.default_rng([seed, pi, li])
            scatter = np.clip(rl.normal(0.0, SPREAD_CENTS, (len(line), len(group))), -2 * SPREAD_CENTS, 2 * SPREAD_CENTS)
            sings = np.array([[s in singers_at(part, e.pitch, norm_vowel(e.params.get("vowel"), e.articulation), 2)
                               for s in group] for e in line])
            pw = np.array([power[who.index(s)] for s in group])
            for k in range(len(line)):
                if sings[k].any():
                    m = sings[k]
                    scatter[k] -= (np.sum((scatter[k] + leans[[who.index(s) for s in group]])[m] * pw[m]) / pw[m].sum()
                                   - 0.0)
            for si, singer in enumerate(group):
                r = np.random.default_rng([seed, pi, li, who.index(singer)])
                lean = float(leans[who.index(singer)])
                seat = SIDE[part] + 0.7 * ((who.index(singer) + 0.5) / len(who) - 0.5)
                evs, cents, shares = [], [], []
                dt, lean_now = 0.0, lean
                for k, e in enumerate(line):
                    v = norm_vowel(e.params.get("vowel"), e.articulation)
                    if not sings[k, si]:
                        continue                           # this singer has no such note: silent on it
                    slurred = (bool(evs) and (e.articulation == "legato" or e.params.get("legato"))
                               and abs(e.start - (evs[-1].start - dt + evs[-1].duration)) <= 0.040 + 1e-9)
                    if not slurred:                        # a new entry: its own lateness and its own pitch
                        dt = float(r.uniform(0.0, ONSET_SPREAD))
                        lean_now = lean + float(scatter[k, si])
                    art = "staccato" if e.articulation == "staccato" else ("legato" if slurred else "sustain")
                    evs.append(NoteEvent(e.pitch, e.start + dt, e.duration, e.velocity, art, expr=e.expr,
                                         params={"vowel": v, "tone": "straight"}))
                    cents.append(lean_now)
                    shares.append(at_once[id(e)])
                if not evs:
                    continue
                # how many of the line sing each of its notes, and how many notes the part sings at once: the
                # line's singers sum to one voice, the part's notes share that one voice
                counts = [max(1, sum(1 for s in group if s in singers_at(part, e.pitch, norm_vowel(e.params.get("vowel"), e.articulation), 2)))
                          for e in evs]
                for e, c, k, m in zip(evs, cents, counts, shares):
                    e.params["_cents"] = c
                    e.params["_gain"] = -10 * np.log10(k) - 10 * np.log10(m) + float(louder[who.index(singer)])
                y = _line(singer, evs, n, r, level_db)
                th = (np.clip(seat, -1, 1) + 1.0) * np.pi / 4.0
                lag = int(round(abs(seat) * ITD * SR))                 # the far channel hears the singer later
                gl, gr = np.cos(th) * np.sqrt(2.0), np.sin(th) * np.sqrt(2.0)
                near, far = (0, 1) if seat < 0 else (1, 0)
                out[:, near] += y * (gl if near == 0 else gr)
                out[lag:, far] += y[:n - lag] * (gr if far == 1 else gl)
                if report is not None:
                    report.append({"part": part, "line": li, "singer": singer, "notes": len(evs), "seat": round(seat, 2)})
    return out


def _line(singer: str, evs: list[NoteEvent], n: int, r: np.random.Generator, level_db: float) -> np.ndarray:
    """One singer's line, each note with its own detune and gain."""
    y = np.zeros(n)
    # notes that are slurred together must be rendered together; detune and gain (its share of the part too) are
    # the phrase's first note's
    phrases: list[list[NoteEvent]] = []
    for e in evs:
        if phrases and e.articulation == "legato" and abs(e.start - phrases[-1][-1].end) <= 0.09:
            phrases[-1].append(e)
        else:
            phrases.append([e])
    for ph in phrases:
        ln = Line(singer, gain_db_offset=level_db + ph[0].params["_gain"], detune_cents=ph[0].params["_cents"],
                  ff_db=FF_DB)
        y += ln.render(ph, n, r, force_core=False)
    return y
