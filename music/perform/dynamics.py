"""Dynamics by loudness: marked dynamics -> a level in dB -> the velocity that gives that loudness on THIS instrument.

Two pieces:

LoudnessModel   the measured velocity-to-loudness tables of spike S7 (music/tools/dynamic_tables.json: momentary-max
                LUFS of one dry note per instrument, articulation, register and velocity) turned into a MONOTONIC
                curve per (instrument, articulation, pitch) and its inverse. Registers are interpolated in pitch,
                each curve is made non-decreasing by isotonic regression (pool adjacent violators), and the inverse
                returns the LOWEST velocity that reaches a level. Outside the measured range the velocity is
                clamped and the shortfall is reported, never hidden.
DynamicLine     one part's level over score time: absolute marks (pp .. ff) are steps, hairpins and cresc./dim.
                are ramps towards the next mark (or one step when nothing follows).

A level is dB relative to the engine's reference, the loudness every instrument is calibrated to at velocity 92..96
(-20 LUFS for a held note, CONTRACT section 5). For the reference articulation (sustain, hit) the target is
ABSOLUTE: reference + level, so a marked dynamic gives the same loudness on a flute and on the violins. One short
note reads lower on a 400 ms meter by an amount that depends on the sample, so the staccato table is taken relative
to its own reference and then shifted by a measured offset (perform.response: where a run of staccato notes really
lands), which makes it absolute too. Pizzicato borrows the staccato curve without an offset of its own.
"""
from __future__ import annotations

import bisect
import json
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import numpy as np

MUSIC = Path(__file__).resolve().parents[1]
TABLES = MUSIC / "tools" / "dynamic_tables.json"

# which measured table an articulation uses when it has none of its own
TABLE_FOR = {"legato": "sustain", "marcato": "sustain", "tremolo": "sustain", "pizzicato": "staccato",
             "roll": "hit", "swell": "hit", "choke": "hit"}
ABSOLUTE = {"sustain", "hit"}            # tables whose level is an absolute loudness target
REF_VELOCITY = 92                        # the table's velocity nearest the calibration reference


def isotonic(y: np.ndarray) -> np.ndarray:
    """Non-decreasing least-squares fit (pool adjacent violators)."""
    vals, wts, cnt = [], [], []
    for v in map(float, y):
        vals.append(v)
        wts.append(1.0)
        cnt.append(1)
        while len(vals) > 1 and vals[-2] > vals[-1]:
            w = wts[-2] + wts[-1]
            vals[-2] = (vals[-2] * wts[-2] + vals[-1] * wts[-1]) / w
            wts[-2] = w
            cnt[-2] += cnt[-1]
            vals.pop(), wts.pop(), cnt.pop()
    return np.repeat(vals, cnt)


class LoudnessModel:
    def __init__(self, path: Path | str = TABLES, reference_lufs: float = -20.0, staccato_offsets: bool = True):
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        self.staccato_offsets = staccato_offsets
        self.velocities = np.asarray(d["velocities"], dtype=float)
        self.instruments = d["instruments"]
        self.reference = float(reference_lufs)
        self.path = Path(path)
        self._curve = lru_cache(maxsize=None)(self._curve_uncached)

    def table_name(self, inst: str, art: str) -> str:
        arts = self.instruments[inst]["articulations"]
        if art in arts:
            return art
        alt = TABLE_FOR.get(art)
        if alt in arts:
            return alt
        if alt == "staccato" and "sustain" in arts:
            return "sustain"
        return next(iter(arts))

    def _curve_uncached(self, inst: str, table: str, pitch: int) -> tuple[np.ndarray, np.ndarray]:
        """(velocities, level in dB) with the level non-decreasing in velocity."""
        a = self.instruments[inst]["articulations"][table]
        pitches = sorted(int(p) for p in a["lufs"])
        curves = np.asarray([a["lufs"][str(p)] for p in pitches], dtype=float)
        if len(pitches) == 1 or pitch <= pitches[0]:
            y = curves[0]
        elif pitch >= pitches[-1]:
            y = curves[-1]
        else:
            i = bisect.bisect_right(pitches, pitch) - 1
            w = (pitch - pitches[i]) / (pitches[i + 1] - pitches[i])
            y = (1 - w) * curves[i] + w * curves[i + 1]
        if table in ABSOLUTE:
            zero = self.reference
        else:                                   # relative to the articulation's own reference, pooled over registers
            k = int(np.argmin(np.abs(self.velocities - REF_VELOCITY)))
            zero = float(np.mean(curves[:, k]))
        return self.velocities, isotonic(y - zero)

    def curve(self, inst: str, art: str, pitch: float) -> tuple[np.ndarray, np.ndarray]:
        v, lv = self._curve(inst, self.table_name(inst, art), int(round(pitch)))
        if art == "staccato" and self.staccato_offsets:
            # ... moved to where a RUN of staccato notes really lands (perform.response, measured)
            from .response import staccato_offset
            lv = lv + staccato_offset(inst)
        return v, lv

    def level(self, inst: str, art: str, pitch: float, velocity: float) -> float:
        v, lv = self.curve(inst, art, pitch)
        return float(np.interp(velocity, v, lv))

    def velocity(self, inst: str, art: str, pitch: float, level_db: float) -> tuple[float, float]:
        """(velocity, clamp): the lowest velocity whose loudness reaches the level. clamp = the dB the level had to
        give up because the instrument cannot play that soft (negative) or that loud (positive); 0 inside."""
        v, lv = self.curve(inst, art, pitch)
        if level_db <= lv[0]:
            return float(v[0]), float(level_db - lv[0])
        if level_db >= lv[-1]:
            top = int(np.argmax(lv >= lv[-1] - 1e-9))        # the first velocity of the loudest plateau
            return float(v[top]), float(level_db - lv[-1])
        j = int(np.searchsorted(lv, level_db, side="left"))    # the first measured velocity that reaches the level
        if j == 0 or lv[j] - level_db < 1e-12:
            return float(v[j]), 0.0
        i = j - 1                                            # ... and the last one below it (the end of a plateau)
        return float(v[i] + (v[j] - v[i]) * (level_db - lv[i]) / (lv[j] - lv[i])), 0.0

    def span(self, inst: str, art: str, pitch: float) -> tuple[float, float]:
        _, lv = self.curve(inst, art, pitch)
        return float(lv[0]), float(lv[-1])


# ---------------------------------------------------------------------------------------------- the dynamic line
ABSOLUTE_MARKS = ("ppp", "pp", "p", "mp", "mf", "f", "ff", "fff")
ACCENT_MARKS = ("sf", "sfz", "fz", "rfz", "sfp", "fp")


class DynamicLine:
    """A part's level (dB) over score time: steps at absolute marks, linear ramps (in dB over qn) in hairpins."""

    def __init__(self, start_level: float):
        self.segments: list[tuple[Fraction, Fraction, float, float]] = []   # (q0, q1, level0, level1), contiguous
        self.start_level = start_level
        self.notes: list[str] = []          # how each ramp found its target, for the report

    def level(self, q) -> float:
        segs = self.segments
        if not segs or q < segs[0][0]:
            return self.start_level
        i = bisect.bisect_right([s[0] for s in segs], q) - 1
        q0, q1, a, b = segs[i]
        if q >= q1 or a == b:
            return b if q >= q1 else a
        return a + (b - a) * float((Fraction(q) - q0) / (q1 - q0))

    def pieces(self, q0, q1) -> list[tuple[Fraction, Fraction, float, float]]:
        """The line over [q0, q1) as pieces (qa, qb, level at qa, level just before qb): flat or a ramp each.
        A step between two pieces is a subito change."""
        out = []
        for a, b, la, lb in self.segments:
            if b <= q0 or a >= q1:
                continue
            qa, qb = max(a, q0), min(b, q1)
            if la == lb:
                out.append((qa, qb, la, lb))
            else:
                f = lambda x: la + (lb - la) * float((Fraction(x) - a) / (b - a))  # noqa: E731
                out.append((qa, qb, f(qa), f(qb)))
        if not out:
            lv = self.level(q0)
            out.append((Fraction(q0), Fraction(q1), lv, lv))
        return out

    def changes_in(self, q0, q1) -> list[Fraction]:
        """The segment boundaries strictly inside (q0, q1): where a curve over that span needs a point."""
        out = set()
        for a, b, _, _ in self.segments:
            for x in (a, b):
                if q0 < x < q1:
                    out.add(x)
        return sorted(out)

    def is_flat(self, q0, q1, tol: float = 0.4) -> bool:
        pts = [q0, *self.changes_in(q0, q1), q1]
        lv = [self.level(p) for p in pts]
        return max(lv) - min(lv) <= tol


def build_line(absolute: list[tuple[Fraction, float]], ramps: list[dict], end: Fraction, cfg: dict,
               where=str, relative: list[tuple[Fraction, float]] = ()) -> DynamicLine:
    """absolute: (qn, level) steps. ramps: {start, end (None = open: until the next absolute mark), direction (+1
    cresc, -1 dim), kind (hairpin | text)}. relative: (qn, dB) steps from the level reached ("più f").
    cfg: default_level_db, hairpin_step_db, text_step_db, lookahead_qn, open_max_qn, open_default_qn."""
    absolute = sorted(absolute)
    ramps = sorted(ramps, key=lambda r: r["start"])
    abs_q = [a[0] for a in absolute]
    first = absolute[0][1] if absolute else cfg["default_level_db"]
    line = DynamicLine(first)
    segs = line.segments
    t, lv = Fraction(0), first
    events = ([(q, 0, ("abs", level)) for q, level in absolute] + [(q, 1, ("rel", x)) for q, x in relative]
              + [(r["start"], 2, ("ramp", r)) for r in ramps])
    events.sort(key=lambda e: (e[0], e[1]))

    def hold_until(q):
        nonlocal t
        if q > t:
            segs.append((t, q, lv, lv))
            t = q

    def cut_at(q):
        """A ramp still running at q is cut there (a new mark overrides it)."""
        nonlocal t, lv
        if q < t and segs:
            q0, q1, a, b = segs[-1]
            if q0 < q:
                mid = a + (b - a) * float((q - q0) / (q1 - q0))
                segs[-1] = (q0, q, a, mid)
                lv = mid
            else:
                segs.pop()
                lv = a
            t = q

    for q, _, (kind, x) in events:
        cut_at(q)
        hold_until(q)
        if kind == "abs":
            lv = x
            continue
        if kind == "rel":
            lv = lv + x
            continue
        r = x
        d = r["direction"]
        step = cfg["hairpin_step_db"] if r["kind"] == "hairpin" else cfg["text_step_db"]
        i = bisect.bisect_right(abs_q, q)                    # the first absolute mark after the ramp starts
        nxt = absolute[i] if i < len(absolute) else None
        q1 = r["end"]
        ahead = nxt is not None and (nxt[1] - lv) * d > 0.25 and nxt[0] - q <= cfg["open_max_qn"]
        if r["kind"] == "text" and ahead and (q1 is None or nxt[0] >= q1):
            # "cresc." means: keep growing until the next mark. Where the word's dashes end is the engraver's
            # choice, so a text ramp runs on to the next mark in its direction when that mark is near enough
            q1 = nxt[0]
        elif q1 is None:                                     # open, and nothing to aim at: one step
            q1 = min(end, q + cfg["open_default_qn"], nxt[0] if nxt else end)
            nxt = None
        elif nxt and nxt[0] < q1:                            # an absolute mark inside the span ends the ramp
            q1 = nxt[0]
        elif nxt and nxt[0] - q1 > cfg["lookahead_qn"]:
            nxt = None
        if q1 <= q:
            continue
        if nxt and (nxt[1] - lv) * d > 0.25:
            target, how = nxt[1], "to the next mark"
        else:
            target, how = lv + d * step, f"one step ({step:g} dB): no mark in that direction follows"
        line.notes.append(f"{'cresc' if d > 0 else 'dim'} ({r['kind']}) {where(q)} -> {where(q1)}: "
                          f"{lv:+.1f} -> {target:+.1f} dB, {how}")
        segs.append((q, q1, lv, target))
        t, lv = q1, target
    hold_until(max(end, t) + 1)
    return line
