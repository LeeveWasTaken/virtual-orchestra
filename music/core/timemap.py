"""Musical time for pieces of any shape: quarter notes (qn) <-> seconds, and bars and beats.

Time in a score is measured in QUARTER NOTES from the start of the unit (a movement): qn = 0 is the first downbeat
(or the start of a pickup). Two maps turn it into seconds and into bar:beat:

TempoMap
    tempo(qn, bpm, unit=1.0, ramp=False)   tempo from qn on: `bpm` beats of `unit` quarter notes per minute
                                           (Beethoven's "half note = 108" is tempo(q, 108, unit=2)). ramp=True: the
                                           tempo changes linearly (in qn) from this event to the next one.
    stretch(qn0, qn1, factor)              the span [qn0, qn1) takes `factor` times as long (a fermata, a breath)
    pause(qn, seconds)                     silence inserted at qn: notes STARTING at qn start after it, notes
                                           ENDING at qn end before it (a caesura)
    fermata(qn, length, factor=2.0, pause=0.25)   stretch over the held note + a short pause after it
    seconds(qn, side="start"|"end")        the time of a position (side only matters exactly at a pause)
    qn_at(seconds)                         the inverse (positions inside a pause map to its qn)
MetreMap
    MetreMap([(bar, numerator, denominator), ...], pickup_qn=0)   time signatures from a bar on; an optional
                                           pickup (anacrusis) is bar 0 of that length
    bars(total_qn) -> [Bar(n, qn, length_qn, num, den, beat_qn)]
    bar_beat(qn) -> (bar, beat, fraction)  beat counts in the metre's beat unit: x/4 in quarters, x/2 in halves,
                                           3/8 in eighths, compound 6/8 9/8 12/8 in dotted quarters

Everything is deterministic and pure; The Tithe's constant 96 BPM 4/4 is TempoMap.constant(96) with
MetreMap.common(4, 4). `timeline(...)` exports the bar and beat start times in seconds for the app.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field, replace
from typing import Iterable

EPS = 1e-9


@dataclass(frozen=True)
class _Seg:
    q0: float        # segment start (qn)
    q1: float        # segment end (qn); math.inf for the last
    s0: float        # seconds at q0 (after any pause at q0)
    qpm0: float      # quarter notes per minute at q0
    slope: float     # d(qpm)/d(qn) inside the segment (0 = constant tempo)
    factor: float    # stretch factor inside the segment

    def dt(self, q: float) -> float:
        """Seconds from q0 to q (q inside the segment)."""
        dq = q - self.q0
        if dq <= 0:
            return 0.0
        if abs(self.slope) < 1e-12:
            return self.factor * 60.0 * dq / self.qpm0
        return self.factor * 60.0 / self.slope * math.log((self.qpm0 + self.slope * dq) / self.qpm0)

    def dq(self, ds: float) -> float:
        """Inverse of dt: quarter notes after q0 that take `ds` seconds."""
        if ds <= 0:
            return 0.0
        if abs(self.slope) < 1e-12:
            return ds * self.qpm0 / (60.0 * self.factor)
        return self.qpm0 * (math.exp(ds * self.slope / (60.0 * self.factor)) - 1.0) / self.slope


@dataclass
class TempoMap:
    events: list[tuple[float, float, bool]] = field(default_factory=list)    # (qn, qpm, ramp)
    stretches: list[tuple[float, float, float]] = field(default_factory=list)  # (qn0, qn1, factor)
    pauses: list[tuple[float, float]] = field(default_factory=list)          # (qn, seconds)
    _segs: list[_Seg] | None = field(default=None, repr=False, compare=False)

    # ---- building
    @staticmethod
    def constant(bpm: float, unit: float = 1.0) -> "TempoMap":
        return TempoMap().tempo(0.0, bpm, unit)

    def tempo(self, qn: float, bpm: float, unit: float = 1.0, ramp: bool = False) -> "TempoMap":
        if bpm <= 0 or unit <= 0:
            raise ValueError("tempo must be positive")
        self.events = [e for e in self.events if abs(e[0] - qn) > EPS] + [(float(qn), float(bpm * unit), bool(ramp))]
        self.events.sort()
        self._segs = None
        return self

    def stretch(self, qn0: float, qn1: float, factor: float) -> "TempoMap":
        if qn1 <= qn0 or factor <= 0:
            raise ValueError("stretch needs qn1 > qn0 and factor > 0")
        self.stretches.append((float(qn0), float(qn1), float(factor)))
        self._segs = None
        return self

    def pause(self, qn: float, seconds: float) -> "TempoMap":
        if seconds < 0:
            raise ValueError("pause must be >= 0")
        self.pauses.append((float(qn), float(seconds)))
        self.pauses.sort()
        return self

    def fermata(self, qn: float, length: float, factor: float = 2.0, pause: float = 0.25) -> "TempoMap":
        """A fermata over a note at qn lasting `length` qn: held `factor` times as long, then `pause` s of air."""
        self.stretch(qn, qn + length, factor)
        if pause > 0:
            self.pause(qn + length, pause)
        return self

    # ---- the piecewise model
    def _build(self) -> list[_Seg]:
        if self._segs is not None:
            return self._segs
        if not self.events or self.events[0][0] > EPS:
            raise ValueError("a TempoMap needs a tempo at qn 0")
        cuts = {e[0] for e in self.events} | {s[0] for s in self.stretches} | {s[1] for s in self.stretches}
        cuts = sorted(c for c in cuts if c >= 0)
        segs: list[_Seg] = []
        s = 0.0
        for i, q0 in enumerate(cuts):
            q1 = cuts[i + 1] if i + 1 < len(cuts) else math.inf
            qpm0, slope = self._tempo_at(q0)
            factor = 1.0
            for a, b, f in self.stretches:
                if a <= q0 + EPS and q0 < b - EPS:
                    factor *= f
            seg = _Seg(q0, q1, s, qpm0, slope, factor)
            segs.append(seg)
            if q1 != math.inf:
                s += seg.dt(q1)
        self._segs = segs
        return segs

    def _tempo_at(self, q: float) -> tuple[float, float]:
        """(qpm at q, slope from q to the next tempo event) from the tempo events."""
        ev = self.events
        i = max(0, bisect.bisect_right([e[0] for e in ev], q + EPS) - 1)
        q0, qpm0, ramp = ev[i]
        if ramp and i + 1 < len(ev):
            q1, qpm1, _ = ev[i + 1]
            slope = (qpm1 - qpm0) / (q1 - q0)
            return qpm0 + slope * (q - q0), slope
        return qpm0, 0.0

    def qpm_at(self, qn: float) -> float:
        """Quarter notes per minute at qn (the written tempo, before stretches)."""
        return self._tempo_at(qn)[0]

    def _pause_before(self, qn: float, side: str) -> float:
        total = 0.0
        for p, sec in self.pauses:
            if p < qn - EPS or (side == "start" and abs(p - qn) <= EPS):
                total += sec
        return total

    # ---- queries
    def seconds(self, qn: float, side: str = "start") -> float:
        segs = self._build()
        i = max(0, bisect.bisect_right([g.q0 for g in segs], qn + EPS) - 1)
        g = segs[i]
        return g.s0 + g.dt(qn) + self._pause_before(qn, side)

    def qn_at(self, seconds: float) -> float:
        """Position at a time (bisection on the monotone seconds(qn), refined analytically in its segment)."""
        if seconds <= 0:
            return 0.0
        lo, hi = 0.0, 1.0
        while self.seconds(hi) < seconds:
            hi *= 2.0
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if self.seconds(mid) < seconds:
                lo = mid
            else:
                hi = mid
            if hi - lo < 1e-12:
                break
        return 0.5 * (lo + hi)

    def to_dict(self) -> dict:
        return {"events": [list(e) for e in self.events], "stretches": [list(s) for s in self.stretches],
                "pauses": [list(p) for p in self.pauses]}

    @staticmethod
    def from_dict(d: dict) -> "TempoMap":
        t = TempoMap()
        for q, qpm, ramp in d["events"]:
            t.tempo(q, qpm, 1.0, ramp)
        for a, b, f in d.get("stretches", []):
            t.stretch(a, b, f)
        for q, s in d.get("pauses", []):
            t.pause(q, s)
        return t


@dataclass(frozen=True)
class Bar:
    n: int              # bar number (0 = pickup)
    qn: float           # start
    length_qn: float
    num: int
    den: int
    beat_qn: float      # length of one counted beat

    @property
    def beats(self) -> int:
        return max(1, int(round(self.length_qn / self.beat_qn)))


def default_beat_qn(num: int, den: int) -> float:
    """The counted beat: compound metres (6/8, 9/8, 12/8, 6/4 ...) in dotted units, others in 1/den."""
    unit = 4.0 / den
    if num % 3 == 0 and num > 3:
        return 3 * unit
    return unit


@dataclass
class MetreMap:
    changes: list[tuple[int, int, int]] = field(default_factory=lambda: [(1, 4, 4)])   # (bar, num, den)
    pickup_qn: float = 0.0
    beat_qn: dict[int, float] = field(default_factory=dict)   # bar -> explicit beat length from that bar on

    @staticmethod
    def common(num: int = 4, den: int = 4, pickup_qn: float = 0.0) -> "MetreMap":
        return MetreMap([(1, num, den)], pickup_qn)

    def _metre(self, bar: int) -> tuple[int, int, float]:
        num, den = self.changes[0][1], self.changes[0][2]
        beat = None
        for b, n, d in sorted(self.changes):
            if b <= bar:
                num, den = n, d
        for b in sorted(self.beat_qn):
            if b <= bar:
                beat = self.beat_qn[b]
        return num, den, beat if beat else default_beat_qn(num, den)

    def bars(self, total_qn: float) -> list[Bar]:
        out: list[Bar] = []
        q = 0.0
        if self.pickup_qn > EPS:
            num, den, beat = self._metre(1)
            out.append(Bar(0, 0.0, self.pickup_qn, num, den, beat))
            q = self.pickup_qn
        n = 1
        while q < total_qn - EPS:
            num, den, beat = self._metre(n)
            length = num * 4.0 / den
            out.append(Bar(n, q, length, num, den, beat))
            q += length
            n += 1
        return out

    def bar_beat(self, qn: float, bars: list[Bar] | None = None) -> tuple[int, int, float]:
        """(bar number, beat 1-based, fraction of the beat) at qn."""
        bars = bars or self.bars(qn + 64.0)
        i = max(0, bisect.bisect_right([b.qn for b in bars], qn + EPS) - 1)
        b = bars[i]
        into = max(0.0, qn - b.qn)
        if b.n == 0:            # a pickup counts as the END of a full bar
            full = self._metre(1)[0] * 4.0 / self._metre(1)[1]
            into += full - b.length_qn
        beat = int(into // b.beat_qn + EPS)
        frac = into / b.beat_qn - beat
        return b.n, beat + 1, max(0.0, min(1.0, frac))


def timeline(tempo: TempoMap, metre: MetreMap, total_qn: float) -> dict:
    """Bar and beat start times in seconds (what the app reads: it only binary-searches these tables)."""
    bars = metre.bars(total_qn)
    bar_n, bar_t, bar_qpm, bar_sig, beat_t, beat_bar = [], [], [], [], [], []
    for b in bars:
        bar_n.append(b.n)
        bar_t.append(round(tempo.seconds(b.qn), 6))
        bar_qpm.append(round(tempo.qpm_at(b.qn), 3))
        bar_sig.append(f"{b.num}/{b.den}")
        for k in range(b.beats):
            beat_t.append(round(tempo.seconds(b.qn + k * b.beat_qn), 6))
            beat_bar.append(len(bar_n) - 1)
    return {"bars": {"n": bar_n, "t": bar_t, "qpm": bar_qpm, "sig": bar_sig}, "beats": {"t": beat_t, "bar": beat_bar},
            "end": round(tempo.seconds(total_qn, "end"), 6)}


def events_to_seconds(events: Iterable, tempo: TempoMap, expr_in_qn: bool = True) -> list:
    """NoteEvents with start/duration in qn -> seconds. Expression curve times (relative to the note start) are
    converted too when given in qn, so a swell follows the tempo (and a fermata) exactly."""
    out = []
    for e in events:
        s0 = tempo.seconds(e.start, "start")
        s1 = tempo.seconds(e.start + e.duration, "end")
        expr = e.expr
        if expr and expr_in_qn:
            expr = [[round(tempo.seconds(e.start + t, "end") - s0, 6), v] for t, v in expr]
        out.append(replace(e, start=s0, duration=max(1e-4, s1 - s0), expr=expr))
    return out
