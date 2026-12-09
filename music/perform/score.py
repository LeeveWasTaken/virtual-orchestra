"""The score representation of the performance engine: what an engraved score SAYS, before anyone plays it.

Every importer (LilyPond now; MusicXML and MIDI later) produces a `Score`; the interpreter (perform.interpret)
turns it into the engine's NoteEvents. Nothing here is a performance decision: no seconds, no velocities, no gate.

Time      exact quarter notes (qn) as `fractions.Fraction`, from the start of the unit (a movement); with a
          pickup, qn 0 is the start of the pickup. A grace note sits ON the beat it decorates (`onset`) and
          carries a negative `grace` offset in its notated value (how early it sounds is the interpreter's choice).
Pitch     `written` is what the page shows (spelling kept: step, alteration, octave, MIDI number);
          `sounding` is the MIDI number that sounds: the staff's transposition and the instrument's octave
          (`Part.octave_shift`: a double bass sounds an octave below its notation) applied.
Marks     on the note: articulations, stem tremolo, the dynamic sign, texts. Not on a note (on a rest or a skip):
          `Part.marks`. Global: tempo marks and tempo texts, rehearsal marks, fermatas, the bar map.
Spanners  slurs, hairpins, text crescendi, trill lines: voice, start, end, the notes at both ends. Ties are
          links between notes (`tie_to` / `tie_from`); `Part.chains()` merges them into sounding notes.
Ids       `Note.id` is stable: part:file:line:column of the note in the source, `/pN` for the N-th pass of a
          repeat, `#k` for a k-th note from the same source position.

The JSON form (`save` / `load`) keeps one note per line (rows under `note_columns`), so a re-import diffs well.
"""
from __future__ import annotations

import bisect
import json
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

FORMAT = "vo-score/1"
STEPS = "CDEFGAB"
STEP_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
SHARP_ORDER = "FCGDAEB"            # the order in which a key signature adds sharps (flats: reversed)


def F(x) -> Fraction:
    return x if isinstance(x, Fraction) else Fraction(x)


def fs(x) -> str | None:
    return None if x is None else str(x)


@dataclass(frozen=True)
class Pitch:
    step: str          # C D E F G A B
    alter: int         # semitones: -1 flat, +1 sharp
    octave: int        # scientific: middle C = C4
    midi: int

    @property
    def name(self) -> str:
        return f"{self.step}{ {-2: 'bb', -1: 'b', 0: '', 1: '#', 2: '##'}.get(self.alter, '?')}{self.octave}"

    def to_json(self) -> str:
        return f"{self.name}={self.midi}"

    @staticmethod
    def from_json(s: str) -> "Pitch":
        name, midi = s.split("=")
        step, rest = name[0], name[1:]
        acc = rest.rstrip("-0123456789")
        octave = int(rest[len(acc):])
        return Pitch(step, {"bb": -2, "b": -1, "": 0, "#": 1, "##": 2}[acc], octave, int(midi))

    @staticmethod
    def spelled(step: str, alter: int, octave: int) -> "Pitch":
        return Pitch(step, alter, octave, 12 * (octave + 1) + STEP_SEMITONES[step] + alter)


@dataclass
class Note:
    id: str
    voice: str
    onset: Fraction
    duration: Fraction
    written: Pitch
    sounding: int
    grace: Fraction = Fraction(0)
    bar: int = 0                    # bar number in this (unfolded) unit
    source_bar: int = 0             # bar number in the printed score
    rep: int | None = None          # which pass of a repeat this note belongs to (1, 2), None outside repeats
    notated: str = ""               # the written value, e.g. "8." or "16*2/3"
    tie_to: str | None = None
    tie_from: str | None = None
    articulations: list[str] = field(default_factory=list)
    tremolo: int | None = None      # stem tremolo: the stroke value (8, 16, 32)
    dynamic: str | None = None
    texts: list[str] = field(default_factory=list)
    chord: list[str] = field(default_factory=list)   # the other notes struck with it in the same voice
    tie_dangling: bool = False      # a tie sign with no continuation (the source's own inconsistency)

    @property
    def start(self) -> Fraction:
        """Where the note is notated to begin: the beat, or before it for a grace note."""
        return self.onset + self.grace

    @property
    def end(self) -> Fraction:
        return self.start + self.duration


NOTE_COLUMNS = ["id", "voice", "onset", "duration", "written", "sounding", "grace", "bar", "source_bar", "rep",
                "notated", "tie_to", "tie_from", "articulations", "tremolo", "dynamic", "texts", "chord",
                "tie_dangling"]


@dataclass
class Mark:
    """A sign that is not (only) a property of one note: a dynamic, a text, an articulation or tremolo on a rest."""
    at: Fraction
    kind: str                       # dynamic | text | articulation | tremolo
    value: str
    voice: str = ""
    on: str = "note"                # note | rest | skip: what carries the sign
    notes: list[str] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)      # text only: tempo, cresc, dim, technique, qualifier, ...
    dynamics: list[str] = field(default_factory=list)   # text only: dynamic words inside it ("p" in "sempre più p")
    grace: Fraction = Fraction(0)


@dataclass
class Spanner:
    kind: str                       # slur | phrasing_slur | hairpin | text_hairpin | trill | glissando | text_span
    voice: str
    start: Fraction | None
    end: Fraction | None
    from_notes: list[str] = field(default_factory=list)
    to_notes: list[str] = field(default_factory=list)
    direction: str = ""             # hairpins: cresc | dim
    text: str = ""                  # text hairpins: "cresc.", "piu f" ...
    killed: bool = False            # LilyPond suicided the grob (kept for the record)


@dataclass
class Key:
    at: Fraction
    fifths: int                     # sharps (+) or flats (-) of the WRITTEN key signature of this staff
    tonic: str
    mode: str


@dataclass
class Voice:
    id: str
    context: str                    # the importer's voice name ("1" / "2" for the two halves of << {} \\ {} >>)
    created: Fraction


@dataclass
class Part:
    id: str
    staff: str
    name: str
    players: int | None             # 2 for a pair of winds on one staff, None for a string section
    transposition: int              # semitones from the staff's transposition (clarinet in B flat: -2)
    octave_shift: int               # instrument knowledge the notation does not carry (double bass: -12)
    source_names: list[str] = field(default_factory=list)
    keys: list[Key] = field(default_factory=list)
    voices: list[Voice] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    marks: list[Mark] = field(default_factory=list)
    spanners: list[Spanner] = field(default_factory=list)
    # where the transposition changes inside the part (horns changing crooks): {at, semitones, why, ...}.
    # Every note already carries its own written and sounding pitch; this is the record of why they differ.
    transposition_changes: list[dict] = field(default_factory=list)

    def by_id(self) -> dict[str, Note]:
        return {n.id: n for n in self.notes}

    def chains(self) -> list[list[Note]]:
        """Tied notes merged: each chain is one sounding note (its first note carries the attack)."""
        by = self.by_id()
        out = []
        for n in self.notes:
            if n.tie_from:
                continue
            chain = [n]
            while chain[-1].tie_to:
                chain.append(by[chain[-1].tie_to])
            out.append(chain)
        return out

    def key_at(self, q: Fraction) -> Key | None:
        cur = None
        for k in self.keys:
            if k.at <= q:
                cur = k
        return cur


@dataclass
class Bar:
    number: int
    start: Fraction
    length: Fraction
    time: str                       # "2/4"
    cadenza: bool = False
    source_bar: int = 0
    rep: int | None = None
    pickup: bool = False
    movement: str = ""              # a unit of several movements (played attacca): which one; printed bar
                                    # numbers restart with each, so a bar is named by movement + source_bar


@dataclass
class Fermata:
    start: Fraction                 # where the earliest held note or rest under the sign begins
    end: Fraction                   # where they all end (signs are grouped by this moment)
    bar: int
    source_bar: int
    rep: int | None
    parts: list[str]
    signs: list[dict]               # {at, part, voice, on: note|rest|skip, length}


@dataclass
class Score:
    length: Fraction
    unfolded: bool
    bars: list[Bar]
    parts: list[Part]
    tempo_marks: list[dict] = field(default_factory=list)       # {at, unit (qn), per_minute, text}: as encoded
    tempo_texts: list[dict] = field(default_factory=list)       # {at, bar, source_bar, rep, text, scope, [until]}
    rehearsal_marks: list[dict] = field(default_factory=list)   # {at, label, bar, source_bar}
    fermatas: list[Fermata] = field(default_factory=list)
    repeats: list[dict] = field(default_factory=list)           # {kind, start, length, bars, times, unfolded}
    unnotated: list[dict] = field(default_factory=list)         # spans no voice notates (neither note nor rest)
    silences: list[dict] = field(default_factory=list)          # spans where no note sounds
    movements: list[dict] = field(default_factory=list)         # {id, title, key, start}: only for a unit of several
    source: dict = field(default_factory=dict)
    diagnostics: dict = field(default_factory=dict)

    # ---- lookups
    def part(self, pid: str) -> Part:
        for p in self.parts:
            if p.id == pid:
                return p
        raise KeyError(pid)

    def bar_at(self, q) -> Bar:
        starts = getattr(self, "_starts", None)
        if starts is None or len(starts) != len(self.bars):
            starts = self._starts = [b.start for b in self.bars]
        return self.bars[max(0, bisect.bisect_right(starts, q) - 1)]

    def bars_of_source(self, source_bar: int, rep: int | None = None, movement: str | None = None) -> list[Bar]:
        """Every bar of this unit that plays printed bar `source_bar` (two inside an unfolded repeat)."""
        return [b for b in self.bars if b.source_bar == source_bar and (rep is None or b.rep == rep)
                and (movement is None or b.movement == movement)]

    def where(self, q) -> str:
        """A position for reports: 'bar 137 (score bar 13, pass 2) +1/2', or 'IV bar 13, pass 2 (unit bar 137)'."""
        b = self.bar_at(q)
        off = F(q) - b.start
        if b.movement:
            return (f"{b.movement} bar {b.source_bar}" + (f", pass {b.rep}" if b.rep else "")
                    + f" (unit bar {b.number})" + (f" +{off}" if off else ""))
        s = f"bar {b.number}"
        if b.source_bar != b.number or b.rep:
            s += f" (score bar {b.source_bar}" + (f", pass {b.rep}" if b.rep else "") + ")"
        return s + (f" +{off}" if off else "")

    def note_count(self) -> int:
        return sum(len(p.notes) for p in self.parts)

    # ---- JSON
    def to_json(self) -> dict:
        def note_row(n: Note) -> list:
            return [n.id, n.voice, fs(n.onset), fs(n.duration), n.written.to_json(), n.sounding,
                    fs(n.grace) if n.grace else 0, n.bar, n.source_bar, n.rep, n.notated, n.tie_to, n.tie_from,
                    n.articulations, n.tremolo, n.dynamic, n.texts, n.chord, 1 if n.tie_dangling else 0]

        parts = []
        for p in self.parts:
            parts.append({
                "id": p.id, "staff": p.staff, "name": p.name, "players": p.players,
                "transposition": p.transposition, "octave_shift": p.octave_shift, "source_names": p.source_names,
                "keys": [{"at": fs(k.at), "fifths": k.fifths, "tonic": k.tonic, "mode": k.mode} for k in p.keys],
                "voices": [{"id": v.id, "context": v.context, "created": fs(v.created)} for v in p.voices],
                "notes": [note_row(n) for n in p.notes],
                "marks": [{"at": fs(m.at), "kind": m.kind, "value": m.value, "voice": m.voice, "on": m.on,
                           "notes": m.notes, **({"kinds": m.kinds, "dynamics": m.dynamics} if m.kind == "text" else {}),
                           **({"grace": fs(m.grace)} if m.grace else {})} for m in p.marks],
                "spanners": [{"kind": s.kind, "voice": s.voice, "start": fs(s.start), "end": fs(s.end),
                              "from": s.from_notes, "to": s.to_notes,
                              **({"direction": s.direction} if s.direction else {}),
                              **({"text": s.text} if s.text else {}),
                              **({"killed": True} if s.killed else {})} for s in p.spanners],
                **({"transposition_changes": p.transposition_changes} if p.transposition_changes else {}),
            })
        return {
            "format": FORMAT, "unit": "quarter", "length": fs(self.length), "unfolded": self.unfolded,
            "source": self.source,
            "global": {
                "bars": [[b.number, fs(b.start), fs(b.length), b.time, b.source_bar, b.rep,
                          ("c" if b.cadenza else "") + ("p" if b.pickup else ""), *([b.movement] if b.movement else [])]
                         for b in self.bars],
                **({"movements": [{**m, "start": fs(m["start"])} for m in self.movements]} if self.movements else {}),
                "tempo_marks": [{**t, "at": fs(t["at"]), "unit": fs(t["unit"])} for t in self.tempo_marks],
                "tempo_texts": [{**t, "at": fs(t["at"]), **({"until": fs(t["until"])} if "until" in t else {})}
                                for t in self.tempo_texts],
                "rehearsal_marks": [{**t, "at": fs(t["at"])} for t in self.rehearsal_marks],
                "fermatas": [{"start": fs(f.start), "end": fs(f.end), "bar": f.bar, "source_bar": f.source_bar,
                              "rep": f.rep, "parts": f.parts,
                              "signs": [{**s, "at": fs(s["at"]), "length": fs(s["length"])} for s in f.signs]}
                             for f in self.fermatas],
                "repeats": [{**r, "start": fs(r["start"]), "length": fs(r["length"])} for r in self.repeats],
                "unnotated": [{**u, "start": fs(u["start"]), "end": fs(u["end"])} for u in self.unnotated],
                "silences": [{**u, "start": fs(u["start"]), "end": fs(u["end"])} for u in self.silences],
            },
            "note_columns": NOTE_COLUMNS,
            "parts": parts,
            "diagnostics": self.diagnostics,
        }

    @staticmethod
    def from_json(d: dict) -> "Score":
        if d.get("format") != FORMAT:
            raise ValueError(f"not a {FORMAT} score: {d.get('format')!r}")
        cols = d["note_columns"]
        ix = {c: i for i, c in enumerate(cols)}
        g = d["global"]

        def note(r: list) -> Note:
            return Note(id=r[ix["id"]], voice=r[ix["voice"]], onset=F(r[ix["onset"]]), duration=F(r[ix["duration"]]),
                        written=Pitch.from_json(r[ix["written"]]), sounding=r[ix["sounding"]],
                        grace=F(r[ix["grace"]]), bar=r[ix["bar"]], source_bar=r[ix["source_bar"]], rep=r[ix["rep"]],
                        notated=r[ix["notated"]], tie_to=r[ix["tie_to"]], tie_from=r[ix["tie_from"]],
                        articulations=list(r[ix["articulations"]]), tremolo=r[ix["tremolo"]],
                        dynamic=r[ix["dynamic"]], texts=list(r[ix["texts"]]), chord=list(r[ix["chord"]]),
                        tie_dangling=bool(r[ix["tie_dangling"]]))

        parts = []
        for p in d["parts"]:
            parts.append(Part(
                id=p["id"], staff=p["staff"], name=p["name"], players=p["players"],
                transposition=p["transposition"], octave_shift=p["octave_shift"], source_names=p["source_names"],
                keys=[Key(F(k["at"]), k["fifths"], k["tonic"], k["mode"]) for k in p["keys"]],
                voices=[Voice(v["id"], v["context"], F(v["created"])) for v in p["voices"]],
                notes=[note(r) for r in p["notes"]],
                marks=[Mark(at=F(m["at"]), kind=m["kind"], value=m["value"], voice=m["voice"], on=m["on"],
                            notes=list(m["notes"]), kinds=list(m.get("kinds", [])),
                            dynamics=list(m.get("dynamics", [])), grace=F(m.get("grace", 0))) for m in p["marks"]],
                spanners=[Spanner(kind=s["kind"], voice=s["voice"],
                                  start=None if s["start"] is None else F(s["start"]),
                                  end=None if s["end"] is None else F(s["end"]),
                                  from_notes=list(s["from"]), to_notes=list(s["to"]),
                                  direction=s.get("direction", ""), text=s.get("text", ""),
                                  killed=bool(s.get("killed"))) for s in p["spanners"]],
                transposition_changes=list(p.get("transposition_changes", []))))
        return Score(
            length=F(d["length"]), unfolded=d["unfolded"], source=d.get("source", {}),
            bars=[Bar(number=b[0], start=F(b[1]), length=F(b[2]), time=b[3], source_bar=b[4], rep=b[5],
                      cadenza="c" in b[6], pickup="p" in b[6], movement=b[7] if len(b) > 7 else "")
                  for b in g["bars"]],
            movements=[{**m, "start": F(m["start"])} for m in g.get("movements", [])],
            parts=parts,
            tempo_marks=[{**t, "at": F(t["at"]), "unit": F(t["unit"])} for t in g["tempo_marks"]],
            tempo_texts=[{**t, "at": F(t["at"]), **({"until": F(t["until"])} if "until" in t else {})}
                         for t in g["tempo_texts"]],
            rehearsal_marks=[{**t, "at": F(t["at"])} for t in g["rehearsal_marks"]],
            fermatas=[Fermata(start=F(f["start"]), end=F(f["end"]), bar=f["bar"], source_bar=f["source_bar"],
                              rep=f["rep"], parts=f["parts"],
                              signs=[{**s, "at": F(s["at"]), "length": F(s["length"])} for s in f["signs"]])
                      for f in g["fermatas"]],
            repeats=[{**r, "start": F(r["start"]), "length": F(r["length"])} for r in g["repeats"]],
            unnotated=[{**u, "start": F(u["start"]), "end": F(u["end"])} for u in g["unnotated"]],
            silences=[{**u, "start": F(u["start"]), "end": F(u["end"])} for u in g["silences"]],
            diagnostics=d.get("diagnostics", {}))

    def save(self, path) -> None:
        """Plain JSON with one bar / note / mark / spanner per line (small diffs after a re-import), LF."""
        d = self.to_json()

        def one(x) -> str:
            return json.dumps(x, ensure_ascii=False, separators=(",", ":"))

        def lst(items: list, ind: str) -> str:
            if not items:
                return "[]"
            return "[\n" + ",\n".join(ind + one(i) for i in items) + "\n" + ind[:-1] + "]"

        blocks = []
        for k, v in d.items():
            if k == "global":
                inner = [f'  "{gk}": ' + lst(gv, "   ") for gk, gv in v.items()]
                blocks.append(' "global": {\n' + ",\n".join(inner) + "\n }")
            elif k == "parts":
                ps = []
                for p in v:
                    fields = [f'   "{pk}": ' + (lst(pv, "    ") if pk in ("notes", "marks", "spanners") else one(pv))
                              for pk, pv in p.items()]
                    ps.append("  {\n" + ",\n".join(fields) + "\n  }")
                blocks.append(' "parts": [\n' + ",\n".join(ps) + "\n ]")
            else:
                blocks.append(f' "{k}": {one(v)}')
        text = "{\n" + ",\n".join(blocks) + "\n}\n"
        json.loads(text)                                   # must stay valid JSON
        Path(path).write_text(text, encoding="utf-8", newline="\n")

    @staticmethod
    def load(path) -> "Score":
        return Score.from_json(json.loads(Path(path).read_text(encoding="utf-8")))


# ---- pitch helpers the interpreter needs ---------------------------------------------------------------------
def key_alter(step: str, fifths: int) -> int:
    """The alteration a key signature of `fifths` sharps (+) or flats (-) gives to a step."""
    if fifths > 0:
        return 1 if step in SHARP_ORDER[:fifths] else 0
    if fifths < 0:
        return -1 if step in SHARP_ORDER[::-1][:-fifths] else 0
    return 0


def upper_neighbour(p: Pitch, fifths: int) -> Pitch:
    """The next scale step above a written pitch in a key signature (the auxiliary note of a trill)."""
    i = STEPS.index(p.step)
    step = STEPS[(i + 1) % 7]
    octave = p.octave + (1 if i == 6 else 0)
    return Pitch.spelled(step, key_alter(step, fifths), octave)
