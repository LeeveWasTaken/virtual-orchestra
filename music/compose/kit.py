"""The composition kit: write a piece as code in quarter notes; get Contract-v2 events for the orchestra.

    from compose import Score, ex, swell
    s = Score("vigil", "Vigil", tempo=TempoMap.constant(66).fermata(...), metre=MetreMap.common(3, 4), key="C minor")
    vc = s.part("cellos", "cellos", timing_ms=6)
    vc.line([("C3", 3), ("Eb3", 1.5), ("D3", 1.5)], at=s.at(1), vel=62)
    s.section("A", "Vigil", 1, 8, role="intro")
    s.chord(1, 0, 3, "Cm", bass="C2")
    report = s.check()                    # playability against every instrument's own rules
    s.write(HERE)                         # events.json + score.mid next to the score

Times are quarter notes (qn) from the start; `s.at(bar, beat)` turns a bar and a beat of the metre into qn.
Expression curves are written in qn relative to the note (`ex((0, .6), (2, 1.0))`) and follow the tempo map.
Humanization is seeded by the track name, so the same code always gives the same events (deterministic).

A melody is written as a phrase (phrase.py has the notation), with a feel if it swings:

    sax = s.part("sax", "tenor_sax", mono=True, lean_ms=8, vel_max=110)      # a little behind the beat, capped
    sax.phrase("-:1 C4:1 A4:3 G4:1s E4:1s D4:5s | -:8 |", s.at(9), vel=(66, 74), feel=swing(0.64))
    drums.hits(51, s.at(41), [0, 2, (3, -12), 4, 6, (7, -12)], vel=96, feel=swing(0.64))   # the ride, in eighths

Long notes are shaped (a swell, a taper) only where a player holds the note: held.py measured which those are.
Chords, bass lines and comping come from one chord table (harmony.py); a piece's check step from checks.py.
COMPOSING.md is the guide.
Generalised from the first piece's score and from Lemon Street's (music/pieces/lemon-street/score.py), the first
piece written with the kit.
"""
from __future__ import annotations

import json
import zlib
from dataclasses import replace
from pathlib import Path

from core.events import NoteEvent, humanize, save_events
from core.midi import write_midi
from core.theory import name_to_midi
from core.timemap import MetreMap, TempoMap, events_to_seconds, timeline

from .held import held
from .phrase import EIGHTH, Grid, Phrase, lay, level, tokens


def P(x) -> float:
    """A pitch from a name ('Eb3') or a number."""
    return name_to_midi(x) if isinstance(x, str) else float(x)


def ex(*pts) -> list:
    """Expression curve from (qn offset, level) pairs (converted to seconds through the tempo map on write)."""
    return [[float(t), round(float(lv), 3)] for t, lv in pts]


def swell(d: float, a: float = 0.78, peak: float = 1.0, end: float = 0.86, at: float = 0.55) -> list:
    return ex((0, a), (d * at, peak), (d, end))


def cresc(d: float, a: float = 0.45, b: float = 1.0) -> list:
    return ex((0, a), (d, b))


def dim(d: float, a: float = 1.0, b: float = 0.45, hold: float = 0.15) -> list:
    return ex((0, a), (d * hold, a), (d, b))


def taper(d: float, a: float = 0.84, peak: float = 1.0, end: float = 0.58, at: float = 0.25) -> list:
    """The last long note of a phrase: it blooms, then lets go."""
    return ex((0, a), (d * at, peak), (d, end))


def articulations(inst: str) -> list[str]:
    """What an instrument can play, from the snapshot of every describe() (no sample library needed)."""
    from perform.instruments import describe
    return list(describe(inst)["ranges"])


DETACH = (0.22, 0.12)       # an unslurred held note stops this share of its length early, 0.12 qn at most
SHAPE_FROM = 1.5            # quarter notes: held notes of this length or more are shaped


class Part:
    """One track: notes in qn plus what humanization needs (voice ids keep slurred lines joined)."""

    def __init__(self, track: str, inst: str, timing_ms: float = 8.0, vel_sd: float = 3.5, mono: bool = False,
                 params: dict | None = None, lean_ms: float = 0.0, vel_min: float = 1.0, vel_max: float = 127.0,
                 phrase: dict | None = None):
        """lean_ms: the whole part sits this many milliseconds behind the beat (negative: ahead of it).
        vel_min, vel_max: no velocity of this part leaves the range, written or after humanization.
        phrase: this part's own defaults for phrase() (accent, ghost, short, detach, under, contour, ring ...)."""
        self.track, self.inst, self.timing, self.vel_sd, self.mono = track, inst, timing_ms, vel_sd, mono
        self.params = dict(params or {})
        self.lean, self.vel_min, self.vel_max = float(lean_ms), float(vel_min), float(vel_max)
        if not 1.0 <= self.vel_min <= self.vel_max <= 127.0:
            raise ValueError(f"{track}: velocities from {vel_min} to {vel_max}")
        self.style = dict(phrase or {})
        self.score: "Score | None" = None    # set by Score.part(): where phrase() finds the metre and the unit
        self.capped = 0                      # notes written outside vel_min..vel_max (and brought inside)
        self.notes: list[list] = []          # [NoteEvent in qn, voice, timing_ms or None]

    def add(self, pitch, at: float, dur: float, vel: float, art: str = "sustain", expr=None, voice=0,
            tight: float | None = None, **params) -> NoteEvent:
        prm = dict(self.params)
        prm.update(params)
        v = float(max(1, min(127, round(vel))))
        if not self.vel_min <= v <= self.vel_max:
            self.capped += 1
            v = min(self.vel_max, max(self.vel_min, v))
        e = NoteEvent(pitch=P(pitch), start=float(at), duration=float(dur),
                      velocity=v, articulation=art, expr=expr, params=prm,
                      track=self.track, instrument=self.inst)
        self.notes.append([e, voice, tight])
        return e

    def line(self, notes, at: float, vel, first: str = "sustain", rest: str = "legato", voice=0, shape=None,
             **params) -> float:
        """Consecutive notes [(pitch, qn[, vel])] from `at`: the first articulated, the rest slurred; notes of
        1.5 qn or more get a gentle swell where the player holds the note (a bowed, blown or sung one: held.py).
        A struck or plucked note is left alone: it reads the curve at its attack, so the swell, which starts at
        0.78, would only make it softer. shape=True swells every long note anyway, shape=False none.
        Returns the end (qn)."""
        t = float(at)
        for i, n in enumerate(notes):
            pitch, d = n[0], float(n[1])
            v = n[2] if len(n) > 2 else (vel(i) if callable(vel) else vel)
            art = first if i == 0 else rest
            do = held(self.inst, art) if shape is None else bool(shape)
            e = swell(d) if (do and d >= SHAPE_FROM) else None
            self.add(pitch, t, d, v, art, expr=e, voice=voice, **params)
            t += d
        return t

    # ---- phrases
    def _grid(self, at: float, feel=None, unit=None, reach: float = 64.0) -> Grid:
        if self.score is not None:
            return self.score.grid(at, feel, unit, reach)
        return Grid(at, None, unit or EIGHTH, feel, reach)

    def phrase(self, text: str, at: float, vel, feel=None, tr: float = 0, unit=None, voice=0,
               tight: float | None = None, art: str | None = None, accent: float | None = None,
               ghost: float | None = None, short: float | None = None, detach=None, under: float | None = None,
               contour: float | None = None, shape=None, ring: dict | None = None, each=None, **params) -> Phrase:
        """A phrase in the kit's notation (phrase.py) from quarter note `at`, written into this part.

        vel       a velocity, a hairpin (from, to) over the phrase, or a function of the place in it (0..1)
        feel      None (straight) or swing(ratio); tr transposes; unit: the length of a 1 (the score's: an eighth)
        art       the articulation of an ordinary note (default: sustain, or the instrument's first). With
                  another one (art="pizzicato") every note keeps it: s . > then change lengths and velocities only
        s  slur   legato where the instrument has it; the note before keeps its full length
        .  short  staccato where the instrument has it; never longer than `short` qn (0.3)
        >  accent `accent` more velocity (8), and marcato where the instrument has it
        ,  ghost  `ghost` less velocity (14)
        ^  ring   the note keeps its full length and gets what `ring` says: ring={"art": "hit"} (a vibraphone
                  bar left to ring), ring={"ring": True} (a guitar string)
        detach    (share, most): an unslurred note stops that share of its length early, `most` qn at most.
                  Default: (0.22, 0.12) for held notes (a bow change, a tongue), nothing for struck ones
        under     velocity taken off the notes under the top note of a chord (0)
        contour   velocity per semitone above or below the phrase's middle note, 5 at most (0)
        shape     None: held notes of 1.5 qn or more swell if they go on into a slur, and taper if they end one
                  (held.py says which notes are held); True: every long note, held or not; False: no curves;
                  a function (note, qn) -> curve or None
        each      a function (note, kw) called before a note is written; it may change kw ("at", "dur", "vel",
                  "art", "expr", "params"), for what only this piece knows (a breath, a late vibrato)
        Everything else goes to the instrument as params. A part's own defaults: Part(phrase={...}).
        Returns the Phrase (its notes, and .end: where the next one may start)."""
        st = self.style

        def opt(given, name, default):
            return given if given is not None else st.get(name, default)

        art, ring, each = opt(art, "art", None), opt(ring, "ring", None), opt(each, "each", None)
        accent, ghost, short = opt(accent, "accent", 8.0), opt(ghost, "ghost", 14.0), opt(short, "short", 0.3)
        under, contour = opt(under, "under", 0.0), opt(contour, "contour", 0.0)
        detach, shape = opt(detach, "detach", None), opt(shape, "shape", None)
        if self.score is not None:
            ph = self.score.lay(text, at, feel, unit, tr)
        else:
            ph = lay(text, at, None, unit or EIGHTH, feel, tr)
        if not ph.notes:
            return ph
        arts = articulations(self.inst)
        plain = art or ("sustain" if "sustain" in arts else arts[0])
        mid = sorted(n.pitches[-1] for n in ph)[len(ph) // 2]
        for n in ph:
            full = n.length
            v = level(vel, n.frac)
            if contour:
                v += max(-5.0, min(5.0, contour * (n.pitches[-1] - mid)))
            a = "legato" if (n.slur and plain == "sustain" and "legato" in arts) else plain
            if n.accent:
                v += accent
                if a == "sustain" and "marcato" in arts:
                    a = "marcato"
            if n.ghost:
                v -= ghost
            gap = detach if detach is not None else (DETACH if held(self.inst, a) else None)
            d = full if (n.joined or n.ring or not gap) else full - min(gap[1], gap[0] * full)
            if n.short:
                if plain == "sustain" and "staccato" in arts:
                    a = "staccato"
                d = min(full, short)
            if callable(shape):
                expr = shape(n, d)
            elif shape is False or a == "staccato" or d < SHAPE_FROM or not (shape or held(self.inst, a)):
                expr = None
            else:
                expr = swell(d) if n.joined else taper(d)
            kw = {"at": n.q0, "dur": d, "vel": v, "art": a, "expr": expr, "params": dict(params)}
            if n.ring and ring:
                extra = dict(ring)
                kw["art"] = extra.pop("art", kw["art"])
                kw["params"].update(extra)
            if each:
                each(n, kw)
            for k, p in enumerate(n.pitches):
                self.add(p, kw["at"], kw["dur"], kw["vel"] - (under if k < len(n.pitches) - 1 else 0), kw["art"],
                         expr=kw["expr"], voice=voice + k, tight=tight, **kw["params"])
        return ph

    def hits(self, pitch, at: float, hits, vel: float, feel=None, unit=None, art: str | None = None,
             dur: float = 0.05, tight: float | None = None, **params) -> None:
        """One key (or pitch) struck at several places: `hits` are positions in units from `at`, or
        (position, velocity offset). A drum figure, a ride pattern, a clave:
            kit.hits(42, s.at(bar), [(0, 5), 1, 2, 3, (4, 5), 5, 6, 7], vel=84)"""
        g = self._grid(at, feel, unit)
        if art is None:
            arts = articulations(self.inst)
            art = "hit" if "hit" in arts else arts[0]
        for h in hits:
            pos, dv = h if isinstance(h, tuple) else (h, 0)
            self.add(pitch, g(pos), dur, vel + dv, art, tight=tight, **params)

    def chord(self, pitches, at: float, dur: float, vel: float, art: str = "sustain", expr=None, **params) -> None:
        """Several notes at once, one voice each (so slurs into the next chord join voice by voice)."""
        for k, p in enumerate(pitches):
            self.add(p, at, dur, vel, art, expr=expr, voice=k, **params)


def humanized(parts: dict[str, Part], tempo: TempoMap) -> list[NoteEvent]:
    """qn -> seconds through the tempo map, humanize per track (seeded by the track name), then re-join slurred
    lines (a slurred note starts exactly where its predecessor ends) and keep mono parts mono. Last, a part's
    lean (Part.lean, milliseconds behind the beat) and its velocity range (Part.vel_min, vel_max)."""
    out: list[NoteEvent] = []
    for name, part in parts.items():
        if not part.notes:
            continue
        seed = zlib.crc32(name.encode()) & 0xFFFF
        sec = [[events_to_seconds([e], tempo)[0], v, tight] for e, v, tight in part.notes]
        qn_start = {i: e.start for i, (e, v, tight) in enumerate(part.notes)}
        qn_end = {i: e.start + e.duration for i, (e, v, tight) in enumerate(part.notes)}
        groups: dict[float, list[int]] = {}
        for i, (e, v, tight) in enumerate(sec):
            groups.setdefault(tight if tight is not None else part.timing, []).append(i)
        hum: list[NoteEvent | None] = [None] * len(sec)
        for gi, (ms, idx) in enumerate(sorted(groups.items())):
            res = humanize([sec[i][0] for i in idx], seed=seed + 97 * gi, timing_ms=ms, velocity=part.vel_sd)
            for i, e in zip(idx, res):
                hum[i] = e
        starts: dict[float, list[int]] = {}
        for i in range(len(sec)):
            starts.setdefault(round(qn_start[i], 6), []).append(i)
        for i in range(len(sec)):
            nxt = starts.get(round(qn_end[i], 6))
            if not nxt:
                continue
            h = hum[i]
            same = [j for j in nxt if sec[j][1] == sec[i][1]]
            if same and hum[same[0]].start > h.start + 0.02:
                h = replace(h, duration=hum[same[0]].start - h.start)
            first = min(hum[j].start for j in nxt)
            if h.end > first and first > h.start + 0.02:
                h = replace(h, duration=first - h.start - 0.001)
            hum[i] = h
        if part.mono:
            order = sorted(range(len(hum)), key=lambda i: hum[i].start)
            for a_, b_ in zip(order, order[1:]):
                if hum[a_].end > hum[b_].start and hum[b_].start > hum[a_].start + 0.02:
                    hum[a_] = replace(hum[a_], duration=hum[b_].start - hum[a_].start)
        lean = getattr(part, "lean", 0.0) / 1000.0
        if lean:                             # the whole part behind (or ahead of) the beat
            hum = [replace(h, start=max(0.0, h.start + lean)) for h in hum]
        lo, hi = getattr(part, "vel_min", 1.0), getattr(part, "vel_max", 127.0)
        if lo > 1.0 or hi < 127.0:           # the scatter never carries a velocity out of the part's range
            hum = [replace(h, velocity=min(hi, max(lo, h.velocity))) for h in hum]
        out.extend(hum)
    out.sort(key=lambda e: (e.start, e.track, e.pitch))
    return out


class Score:
    """A whole piece (one unit): parts, tempo and metre, sections, harmony, keys, motifs, stems, then write()."""

    def __init__(self, piece_id: str, title: str, tempo: TempoMap, metre: MetreMap, key: str = "",
                 length_bars: int | None = None, loop: bool = False, version: str = "v1", source: str = "",
                 unit=EIGHTH):
        """unit: what a length of 1 means in a phrase, in quarter notes (0.5: an eighth; 1: a quarter)."""
        self.id, self.title, self.tempo, self.metre, self.key = piece_id, title, tempo, metre, key
        self.length_bars, self.loop, self.version, self.source = length_bars, loop, version, source
        self.unit = unit
        self._bars: list = []
        self._bars_to = -1.0
        self.parts: dict[str, Part] = {}
        self.sections: list[dict] = []
        self.harmony: list[dict] = []
        self.keys: list[dict] = []
        self.motifs: list[dict] = []
        self.stems: dict[str, str] = {}

    # ---- writing
    def part(self, track: str, inst: str, stem: str = "", **kw) -> Part:
        p = Part(track, inst, **kw)
        p.score = self
        self.parts[track] = p
        if stem:
            self.stems[track] = stem
        return p

    def at(self, bar: int, beat: float = 0.0) -> float:
        """qn of a bar (1-based; 0 = pickup) plus `beat` counted beats of that bar's metre (0-based)."""
        for b in self.metre.bars(self.at_bar_limit(bar)):
            if b.n == bar:
                return b.qn + beat * b.beat_qn
        raise ValueError(f"bar {bar} is beyond the metre map")

    def at_bar_limit(self, bar: int) -> float:
        return 8.0 * (bar + 2) + self.metre.pickup_qn + 64.0

    def bars(self, upto: float) -> list:
        """The metre map's bars up to quarter note `upto` at least (kept: phrases ask often)."""
        if upto > self._bars_to:
            self._bars_to = upto + 512.0
            self._bars = self.metre.bars(self._bars_to)
        return self._bars

    def grid(self, at: float, feel=None, unit=None, reach: float = 64.0) -> Grid:
        """Positions counted in units from `at`, with a feel: grid(pos) -> qn, grid.span(pos, length) -> (qn, qn).
        For what is not a phrase: a chord on the 'and' of two, a comping figure, a walking bass."""
        return Grid(at, self.metre, unit or self.unit, feel, reach, bars=self.bars(float(at) + reach + 64.0))

    def lay(self, text: str, at: float, feel=None, unit=None, tr: float = 0) -> Phrase:
        """A phrase's notes with their places (phrase.lay) on this score's metre map, without writing them."""
        unit = unit or self.unit
        reach = float(sum((t[1] for t in tokens(text) if t[0] != "|"), 0)) * float(unit)
        return lay(text, at, self.metre, unit, feel, tr, bars=self.bars(float(at) + reach + 64.0))

    def section(self, letter: str, title: str, bar0: int, bar1: int, role: str | None = None) -> None:
        self.sections.append({"letter": letter, "title": title, "start_bar": bar0, "end_bar": bar1, "role": role})

    def chord(self, bar: int, beat: float, beats: float, chord: str, bass: str = "", pcs: list | None = None) -> None:
        self.harmony.append({"bar": bar, "beat": beat, "beats": beats, "chord": chord, "bass": bass, "pcs": pcs or []})

    def key_change(self, bar: int, key: str) -> None:
        self.keys.append({"bar": bar, "key": key})

    def motif(self, bar: int, tracks: list[str], form: str, key: str = "") -> None:
        self.motifs.append({"bar": bar, "tracks": tracks, "form": form, "key": key or self.key})

    # ---- output
    def length_qn(self) -> float:
        if self.length_bars:
            bars = self.metre.bars(self.at_bar_limit(self.length_bars))
            last = [b for b in bars if b.n == self.length_bars][0]
            return last.qn + last.length_qn
        return max((e.start + e.duration for p in self.parts.values() for e, _, _ in p.notes), default=0.0)

    def events(self) -> list[NoteEvent]:
        return humanized(self.parts, self.tempo)

    def meta(self) -> dict:
        L = self.length_qn()
        sec = lambda q, side="start": round(self.tempo.seconds(q, side), 4)  # noqa: E731
        bar_len = {b.n: b for b in self.metre.bars(L + 64.0)}

        def bar_end(n: int) -> float:
            b = bar_len[n]
            return b.qn + b.length_qn
        sections = [{"name": f"{s['letter']} {s['title']}".strip(), **s,
                     "start_s": sec(self.at(s["start_bar"])), "end_s": sec(bar_end(s["end_bar"]), "end")}
                    for s in self.sections]
        harmony = []
        for h in self.harmony:
            q0 = self.at(h["bar"], 0) + h["beat"] * bar_len[h["bar"]].beat_qn
            q1 = q0 + h["beats"] * bar_len[h["bar"]].beat_qn
            harmony.append({**h, "start_s": sec(q0), "end_s": sec(q1, "end")})
        keys = [{**k, "start_s": sec(self.at(k["bar"]))} for k in self.keys]
        return {
            "title": self.title, "version": self.version, "format": "contract-v2", "loop": self.loop,
            "key": self.key, "length_qn": L, "length_seconds": sec(L, "end"),
            "tempo_map": self.tempo.to_dict(),
            "metre": {"changes": [list(c) for c in self.metre.changes], "pickup_qn": self.metre.pickup_qn,
                      "beat_qn": {str(k): v for k, v in self.metre.beat_qn.items()}},
            "bars": len([b for b in self.metre.bars(L) if b.n >= 1]),
            "sections": sections, "harmony": harmony, "key_changes": keys, "leitmotif": self.motifs,
            "stems": self.stems, "instruments": {n: p.inst for n, p in self.parts.items() if p.notes},
            "source": self.source,
            "timeline": timeline(self.tempo, self.metre, L),
        }

    def check(self) -> dict:
        """Every note against its instrument's own rules (ranges, articulations, polyphony, velocity)."""
        from core.registry import create
        events = self.events()
        by_inst: dict[str, list[NoteEvent]] = {}
        for e in events:
            by_inst.setdefault((e.track, e.instrument), []).append(e)
        problems = {}
        for (track, inst), evs in sorted(by_inst.items()):
            found = create(inst).problems(evs)
            if found:
                problems[track] = found[:10]
        capped = {p.track: p.capped for p in self.parts.values() if p.capped}
        return {"ok": not problems, "notes": len(events), "tracks": len(by_inst), "problems": problems,
                "capped": capped}

    def write(self, folder) -> dict:
        """events.json (seconds, Contract v2 meta) + score.mid (qn at the opening tempo) into `folder`."""
        folder = Path(folder)
        events = self.events()
        meta = self.meta()
        save_events(folder / "events.json", events, meta)
        tracks: dict[str, list[NoteEvent]] = {}
        for p in self.parts.values():
            for e, _, _ in p.notes:
                tracks.setdefault(p.track, []).append(replace(e, expr=None))
        write_midi(folder / "score.mid", tracks, bpm=self.tempo.qpm_at(0.0))
        return {"notes": len(events), "length_seconds": meta["length_seconds"], "bars": meta["bars"]}


def load_meta(folder) -> dict:
    return json.loads((Path(folder) / "events.json").read_text(encoding="utf-8"))["meta"]
