"""Audition programmes for the bells folder: core.audition.default_audition (scale, chord, crescendo,
leitmotif) adapted to struck instruments (the held-note crescendo becomes rising velocities), plus extra
sections: the short articulation, let-ring, and the "coin motif" (head cell D A Bb A, high and quiet).
"""
from __future__ import annotations

from core import SEC_PER_BEAT
from core.audition import default_audition
from core.events import NoteEvent
from core.theory import LEITMOTIF_HEAD


def struck_audition(inst, sus: str = "sustain", extra_short: str | None = None, ring: str | None = "hit",
                    coin_octaves=(36, 24), coin_art: str | None = None):
    ev, marks = default_audition(inst, art_sustain=sus, art_short=extra_short)
    out = []
    for e in ev:
        if e.expr:   # held-note crescendo -> repeated strokes with rising velocity, same time slot
            for k in range(12):
                out.append(NoteEvent(e.pitch, e.start + k * 0.32, 0.3, 15 + k * 10, sus))
        else:
            out.append(e)
    t = max(e.end for e in out) + 2.0
    lo, hi = inst.ranges[sus]
    # coin motif: head cell D A Bb A, high and quiet (two octaves if they fit), let ring if possible
    ca = coin_art or (ring if ring in inst.ranges else sus)
    for sh in coin_octaves:
        cell = [(p + sh, sb, lb) for (p, sb, lb) in LEITMOTIF_HEAD]
        if not all(inst.ranges[ca][0] <= p <= inst.ranges[ca][1] for p, _, _ in cell):
            continue
        marks.append((t, f"coin motif +{sh}"))
        for (p, sb, lb) in cell:
            # rhythm of the head: D (half) A (q) Bb A (8ths) -> as written, quiet
            out.append(NoteEvent(p, t + (sb - 0.0) * SEC_PER_BEAT, lb * SEC_PER_BEAT, 52 if p % 12 != 10 else 58, ca))
        t += 4 * SEC_PER_BEAT + 1.5
    # let ring: D minor arpeggio rising through the range
    if ring and ring in inst.ranges:
        marks.append((t, f"{ring} (let ring)"))
        lo2, hi2 = inst.ranges[ring]
        ps = [p for p in range(int(lo2), int(hi2) + 1) if p % 12 in (2, 5, 9)]
        ps = ps[:: max(1, len(ps) // 8)][:8]
        for k, p in enumerate(ps):
            out.append(NoteEvent(p, t + k * SEC_PER_BEAT / 2, SEC_PER_BEAT / 2, 70 + 3 * k, ring))
        t += len(ps) * SEC_PER_BEAT / 2 + 3.0
    return out, marks
