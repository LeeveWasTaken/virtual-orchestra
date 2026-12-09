"""The check step of a composed piece: what holds for every score written with the kit, ready to call.

A piece's check.py (the `check` step of its piece.toml) builds the score, runs the general checks, adds the rules
the piece sets itself, and writes check_report.json:

    from compose.checks import Check
    import score as score_mod

    c = Check(HERE, score_mod.build)
    c.general(bars=64, seconds=(150, 200), plays={"cello": "ABCD", "horn": "BD"})     # see general()
    c.pitch_range("horn", "F2", "F5")                 # a rule of this piece: stay out of the horn's weak top
    c.breath("horn", 9.0)                             # a wind player gets a rest of 0.2 s every 9 s at least
    c.check("the horn waits for letter B", c.count("horn", "A") == 0, c.count("horn", "A"))    # anything else
    sys.exit(c.finish())

Every check is one line in the report: {"check": name, "pass": true, "value": ...}. Each method takes `name=` to
say it in the piece's own words. Nobody hears the piece, so the check is where a score's intent is written down as
something that can fail. Grown from Lemon Street's check (music/pieces/lemon-street/check.py).
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from collections import defaultdict
from pathlib import Path

import numpy as np

from core.events import load_events
from core.theory import name_to_midi


def digest(events) -> str:
    """A fingerprint of a list of events (everything an instrument reads)."""
    rows = [[e.track, e.instrument, round(e.pitch, 4), round(e.start, 6), round(e.duration, 6), round(e.velocity, 3),
             e.articulation, e.expr, sorted((e.params or {}).items())] for e in events]
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def _midi(p) -> float:
    return float(name_to_midi(p)) if isinstance(p, str) else float(p)


class Check:
    """One piece's check: the score built now (`build()` returns a compose.Score), its events and meta, a report."""

    def __init__(self, folder, build, events_file: str = "events.json", report_file: str = "check_report.json"):
        self.folder, self.build = Path(folder), build
        self.events_file, self.report_file = self.folder / events_file, self.folder / report_file
        self.bad: list[str] = []
        self.rep: dict = {"problems": self.bad}
        self.score = build()
        self.events = self.score.events()
        self.meta = self.score.meta()
        self.sections = self.meta["sections"]
        self.by: dict[str, list] = defaultdict(list)
        for e in self.events:
            self.by[e.track].append(e)
        self.table: dict[str, dict[str, int]] = {}

    # ------------------------------------------------------------------------------------------ the report
    def check(self, name: str, ok, value) -> bool:
        self.rep.setdefault("checks", []).append({"check": name, "pass": bool(ok), "value": value})
        print(f"  {'ok  ' if ok else 'FAIL'} {name}: {value}")
        if not ok:
            self.bad.append(f"{name}: {value}")
        return bool(ok)

    def note(self, key: str, value) -> None:
        """Something for the report that is not a check (a table, a measurement)."""
        self.rep[key] = value

    def finish(self) -> int:
        """Write the report; 0 if every check passed, else 1 (the exit code of the check step)."""
        self.rep["length_seconds"], self.rep["bars"] = self.meta["length_seconds"], self.meta["bars"]
        self.rep["notes"] = len(self.events)
        self.rep["sections"] = [{k: sec[k] for k in ("letter", "title", "start_bar", "end_bar", "start_s", "end_s",
                                                      "role")} for sec in self.sections]
        self.rep["ok"] = not self.bad
        self.report_file.write_text(json.dumps(self.rep, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                    newline="\n")
        for b in self.bad:
            print("FAILED:", b)
        print("check: ok" if not self.bad else f"check: {len(self.bad)} problems")
        return 0 if not self.bad else 1

    # ------------------------------------------------------------------------------------------ what to look at
    def track(self, track: str) -> list:
        """A track's events, in time."""
        return sorted(self.by[track], key=lambda e: e.start)

    def section(self, letter: str) -> dict:
        return {sec["letter"]: sec for sec in self.sections}[letter]

    def within(self, track: str, letter: str) -> list:
        """A track's events that start in a section (50 ms of grace for a humanized downbeat)."""
        sec = self.section(letter)
        return [e for e in self.by[track] if sec["start_s"] - 0.05 <= e.start < sec["end_s"] - 0.05]

    def count(self, track: str, letter: str) -> int:
        return len(self.within(track, letter))

    def mean_velocity(self, tracks, letter: str):
        """The dynamics as written: mean velocity of some tracks in a section (None if they rest there). Velocity
        is not loudness across instruments; compare a track with itself, or instruments of one kind."""
        tracks = [tracks] if isinstance(tracks, str) else tracks
        v = [e.velocity for t in tracks for e in self.within(t, letter)]
        return round(float(np.mean(v)), 1) if v else None

    # ------------------------------------------------------------------------------------------ general checks
    def general(self, bars: int | None = None, seconds: tuple | None = None, plays: dict | None = None) -> None:
        """What holds for any composed piece: the files, determinism, playability, the form, piece.toml's length,
        who plays where (if `plays` is given), humanization."""
        self.files()
        self.playable()
        if bars is not None:
            self.bars(bars)
        if seconds is not None:
            self.length(*seconds)
        self.sections_cover()
        if self.meta["harmony"]:
            self.harmony_covers()
        self.piece_toml_length()
        if plays:
            self.plays(plays)
        self.humanization()

    def files(self, written: str = "events.json is what score.py writes",
              twice: str = "the score written twice gives the same events") -> None:
        """events.json on disk is what the score writes now, and building the score again gives the same events."""
        if not self.events_file.exists():
            self.check(written, False, f"no {self.events_file.name}: run the score step first")
        else:
            on_disk, _ = load_events(self.events_file)
            self.check(written, digest(on_disk) == digest(self.events), len(on_disk))
        self.check(twice, digest(self.build().events()) == digest(self.events), True)
        if self.events_file.exists():
            self.rep["events_sha256"] = hashlib.sha256(self.events_file.read_bytes()).hexdigest()

    def playable(self, name: str = "playability errors (every instrument's own problems())") -> None:
        """Every track against its instrument's own rules: ranges, articulations, polyphony, velocity."""
        try:
            r = self.score.check()
        except FileNotFoundError as e:
            self.check("playability (needs the sample libraries)", False, str(e)[:100])
            return
        self.rep["playability"] = {"notes": r["notes"], "tracks": r["tracks"], "problems": r["problems"]}
        if r.get("capped"):
            self.rep["playability"]["written_outside_velocity_range"] = r["capped"]
        self.check(name, r["ok"], sum(len(v) for v in r["problems"].values()))
        for track, found in r["problems"].items():
            for p in found[:5]:
                print(f"       {track}: {p}")

    def bars(self, n: int, name: str = "bars") -> None:
        self.check(name, self.meta["bars"] == n, self.meta["bars"])

    def length(self, lo: float, hi: float, name: str | None = None) -> None:
        """The music's length in seconds (the unit is longer by the last notes' ring and the room)."""
        self.check(name or f"length of the music is {lo:g} to {hi:g} s", lo <= self.meta["length_seconds"] <= hi,
                   self.meta["length_seconds"])

    def sections_cover(self, name: str = "the sections cover every bar once") -> None:
        got = [b for sec in self.sections for b in range(sec["start_bar"], sec["end_bar"] + 1)]
        self.check(name, got == list(range(1, self.meta["bars"] + 1)), len(self.sections))

    def keys(self, expected: list[str], name: str = "keys") -> None:
        self.check(name, [k["key"] for k in self.meta["key_changes"]] == list(expected),
                   [(k["bar"], k["key"]) for k in self.meta["key_changes"]])

    def metre(self, expected: list, name: str = "metre") -> None:
        """expected: [[bar, numerator, denominator], ...] as the score's metre map has them."""
        self.check(name, self.meta["metre"]["changes"] == [list(c) for c in expected], self.meta["metre"]["changes"])

    def tempi(self, expected: list[int], name: str = "tempo map") -> None:
        """The tempi the map moves between, as whole numbers in rising order."""
        got = sorted({round(e[1]) for e in self.meta["tempo_map"]["events"]})
        self.check(name, got == sorted(expected), got)

    def harmony_covers(self, name: str = "harmony: a chord for every bar") -> None:
        self.check(name, sorted({h["bar"] for h in self.meta["harmony"]}) == list(range(1, self.meta["bars"] + 1)),
                   len(self.meta["harmony"]))

    def piece_toml_length(self, name: str = "piece.toml length_seconds is the music's length",
                          tolerance: float = 0.06) -> None:
        """piece.toml's length_seconds is typed by hand: here it is held against the score (the value to type is
        the second number in the report)."""
        f = self.folder / "piece.toml"
        got = tomllib.loads(f.read_text(encoding="utf-8")).get("length_seconds") if f.exists() else None
        got = float(got) if got is not None else None
        self.check(name, got is not None and abs(got - self.meta["length_seconds"]) < tolerance,
                   [got, self.meta["length_seconds"]])

    def plays(self, table: dict[str, str], pickup: int = 3,
              name: str = "every track plays in its sections and rests in the others") -> dict:
        """table: track -> the letters of the sections it plays in. A track must sound in each of them and rest in
        the others (up to `pickup` notes there are a pick-up or an ending). The counts go to the report."""
        misfits = 0
        for track, letters in table.items():
            row = {}
            for sec in self.sections:
                n = self.count(track, sec["letter"])
                row[sec["letter"]] = n
                want = sec["letter"] in letters
                if (want and n == 0) or (not want and n > pickup):
                    misfits += 1
                    self.bad.append(f"{track} in section {sec['letter']}: {n} notes, meant to "
                                    f"{'play' if want else 'rest'}")
            self.table[track] = row
        self.rep["notes_per_section"] = self.table
        print("  notes per section      " + " ".join(f"{sec['letter']:>4}" for sec in self.sections))
        for track, row in self.table.items():
            print(f"    {track:<20} " + " ".join(f"{row[sec['letter']]:>4}" for sec in self.sections))
        self.check(name, misfits == 0, misfits)
        return self.table

    def humanization(self, lo_ms: float = 0.5, hi_ms: float = 12.0, name: str | None = None) -> dict:
        """The kit moves onsets a few milliseconds, never by a wrong note's worth: mean distance of each track's
        onsets from the same score without scatter (a part's lean is not scatter and stays in both)."""
        clean = self.build()
        for p in clean.parts.values():
            p.timing, p.vel_sd = 0.0, 0.0
            for n in p.notes:
                n[2] = None
        grid = defaultdict(list)
        for e in clean.events():
            grid[e.track].append(e.start)
        dev = {}
        for track, starts in grid.items():
            mine = sorted(e.start for e in self.by[track])
            dev[track] = round(1000.0 * float(np.mean(np.abs(np.array(mine) - np.array(sorted(starts))))), 2)
        self.rep["humanization_mean_ms"] = dev
        self.check(name or f"humanization present and under {hi_ms:g} ms on average, per track",
                   all(lo_ms < d < hi_ms for d in dev.values()), dev)
        return dev

    # ------------------------------------------------------------------------------------------ a piece's rules
    def pitch_range(self, track: str, lo, hi, name: str | None = None) -> None:
        """A track stays inside lo..hi (names or numbers): tighter than the instrument's own range, where the
        piece keeps out of a weak register."""
        ps = [e.pitch for e in self.by[track]]
        self.check(name or f"{track} stays within {lo}-{hi}", bool(ps) and all(_midi(lo) <= p <= _midi(hi) for p in ps),
                   [min(ps), max(ps)] if ps else None)

    def lowest(self, track: str, lo, name: str | None = None) -> None:
        ps = [e.pitch for e in self.by[track]]
        self.check(name or f"{track} never below {lo}", bool(ps) and min(ps) >= _midi(lo), min(ps) if ps else None)

    def highest(self, track: str, hi, name: str | None = None) -> None:
        ps = [e.pitch for e in self.by[track]]
        self.check(name or f"{track} never above {hi}", bool(ps) and max(ps) <= _midi(hi), max(ps) if ps else None)

    def loudest(self, track: str, below: float, name: str | None = None, where=None) -> None:
        """No velocity of a track (of the notes `where(event)` picks) reaches `below`."""
        vs = [e.velocity for e in self.by[track] if where is None or where(e)]
        self.check(name or f"{track} under velocity {below:g}", bool(vs) and max(vs) < below, max(vs) if vs else None)

    def softest(self, track: str, above: float, name: str | None = None, where=None) -> None:
        vs = [e.velocity for e in self.by[track] if where is None or where(e)]
        self.check(name or f"{track} above velocity {above:g}", bool(vs) and min(vs) > above, min(vs) if vs else None)

    def one_at_a_time(self, track: str, name: str | None = None) -> None:
        """A melody instrument never sounds two notes at once (the longest overlap, in seconds)."""
        ev = self.track(track)
        overlap = max((a.end - b.start for a, b in zip(ev, ev[1:])), default=0.0)
        self.check(name or f"{track}: one note at a time", overlap <= 1e-6, round(overlap, 6))

    def polyphony(self, track: str, most: int, name: str | None = None) -> None:
        """Never more than `most` notes of a track sounding together (10 ms of grace where one takes over)."""
        marks = sorted([(e.start, 1) for e in self.by[track]] + [(e.end - 0.01, -1) for e in self.by[track]])
        now = worst = 0
        for _, step in marks:
            now += step
            worst = max(worst, now)
        self.check(name or f"{track}: {most} notes at once at most", worst <= most, worst)

    def breath(self, track: str, most_s: float, rest_s: float = 0.2, name: str | None = None) -> None:
        """A wind player or a singer breathes: the longest stretch without a rest of `rest_s` seconds."""
        ev = self.track(track)
        if not ev:
            self.check(name or f"{track}: room to breathe", False, None)
            return
        longest, start = 0.0, ev[0].start
        for a, b in zip(ev, ev[1:]):
            if b.start - a.end >= rest_s:
                longest, start = max(longest, a.end - start), b.start
        longest = max(longest, ev[-1].end - start)
        self.check(name or f"{track}: never more than {most_s:g} s without a breath (a rest of {rest_s:g} s or more)",
                   longest <= most_s, round(longest, 2))

    def changeover(self, track_a: str, track_b: str, least_s: float, name: str | None = None, ignore=()) -> None:
        """Two tracks that are one player (brushes and sticks, bow and pizzicato on two ids, two mallet sets): the
        time between the last note of the one and the first of the other, every time they change. `ignore`: keys
        that do not need the hands (a drummer's feet)."""
        hands = sorted([(e.start, track_a) for e in self.by[track_a] if round(e.pitch) not in ignore]
                       + [(e.start, track_b) for e in self.by[track_b] if round(e.pitch) not in ignore])
        swaps = [round(b[0] - a[0], 2) for a, b in zip(hands, hands[1:]) if a[1] != b[1]]
        self.check(name or f"one player: {least_s:g} s or more to change between {track_a} and {track_b}",
                   bool(swaps) and min(swaps) >= least_s, swaps)
